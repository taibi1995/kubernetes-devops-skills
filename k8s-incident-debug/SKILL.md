---
name: k8s-incident-debug
description: "Diagnostiquer et résoudre un incident Kubernetes avec une méthode en 4 niveaux (cluster → nœud → pod → réseau), et rédiger le rapport d'incident. À utiliser dès qu'un utilisateur signale un problème sur un cluster ou colle une sortie kubectl anormale, même sans dire « incident » : CrashLoopBackOff, Pending, ImagePullBackOff, CreateContainerConfigError, OOMKilled, exit 137, nœud NotReady, kubectl « connection refused », Service sans endpoints, DNS ou CoreDNS en panne, rollout bloqué, PVC Pending, FailedMount, StatefulSet ou DaemonSet incomplet, Job BackoffLimitExceeded, CronJob muet, Ingress en 404/503 ou mauvais certificat, HTTPRoute refusée, NetworkPolicy qui bloque, release Helm pending ou deployed mais cassée, namespace bloqué en Terminating, Forbidden, opérateur inactif. Pour vérifier un manifeste AVANT de l'appliquer, utiliser k8s-manifest-check."
---

# Diagnostic d'incident Kubernetes

Ce skill applique une méthode de diagnostic structurée. Sous pression, le réflexe est d'aller lire directement les logs du pod suspect. C'est souvent du temps perdu : si la panne vient du nœud (disque plein, kubelet arrêté) ou du réseau (Service mal configuré, DNS cassé), ces logs ne montrent rien d'utile. La méthode élimine les niveaux sains un par un, localise la couche en cause, puis creuse uniquement là.

## Règle d'or : descendre du plus global au plus précis

| Niveau | Question | Premières commandes | Référence détaillée |
|---|---|---|---|
| 1. Cluster | L'API répond-elle ? Le plan de contrôle est-il sain ? | `kubectl cluster-info`, `kubectl get nodes`, `kubectl get --raw='/readyz?verbose'` | `references/niveau1-cluster-control-plane.md` |
| 2. Nœud | Un nœud est-il NotReady ou sous pression ? | `kubectl describe node <n>`, `kubectl top nodes` | `references/niveau2-noeud-notready.md` |
| 3. Pod | Pourquoi ce pod ne tourne-t-il pas correctement ? | `kubectl describe pod`, `kubectl logs --previous`, `kubectl events --for pod/<p>` | voir le tableau des statuts plus bas |
| 4. Réseau | Le trafic arrive-t-il au bon endroit ? | `kubectl get svc`, `kubectl get endpointslices`, test DNS | `references/niveau4-reseau-service-dns.md` |

Un niveau sain se vérifie avant de passer au suivant. Un `kubectl` qui répond prouve seulement que l'API server est joignable : les nœuds peuvent tous être NotReady et le scheduler à l'arrêt. Le niveau 1 ne s'arrête donc pas à « kubectl marche ».

**Raccourci autorisé :** si le symptôme est reconnu sans ambiguïté (par exemple un pod en `ImagePullBackOff` sur un cluster qui fonctionne par ailleurs), on va directement au bon niveau. En cas de doute, on reprend au niveau 1 : chercher une cause au mauvais niveau coûte plus cher qu'une étape de plus.

## Arbre de décision rapide

| Symptôme observé | Niveau | Première commande |
|---|---|---|
| `kubectl` ne répond pas, timeout, connection refused | 1 | Vérifier contexte et adresse (`kubectl config current-context`), puis aller sur le nœud du control plane |
| `localhost:8080` dans l'erreur | 1 | Pas de kubeconfig trouvé (souvent `sudo kubectl` sans `KUBECONFIG`) : ce n'est pas une panne |
| Nœud NotReady, pods évincés sans raison apparente | 2 | `kubectl describe node <n>` (Conditions) |
| Pod `Pending` | 3 | `kubectl describe pod` → événement `FailedScheduling` |
| Pod `Pending` **sans aucun événement** du scheduler | 1 | Le scheduler est probablement en panne |
| Deployment sans aucun pod créé | 3 | `kubectl describe deploy` (ReplicaFailure) + events `FailedCreate` (quota, admission) |
| `CrashLoopBackOff`, `Error`, RESTARTS qui monte | 3 | `kubectl logs <pod> --previous` |
| `ImagePullBackOff` / `ErrImagePull` / `InvalidImageName` | 3 | `kubectl describe pod` → Events (message exact du registre) |
| `CreateContainerConfigError` | 3 | ConfigMap/Secret ou clé introuvable dans **le même namespace** |
| `Init:CrashLoopBackOff`, `Init:0/1` | 3 | `kubectl logs <pod> -c <init-container> --previous` |
| Pod Running mais application injoignable, connexion refusée | 4 | `kubectl get endpointslices -l kubernetes.io/service-name=<svc>` |
| Timeout intermittent, trafic bloqué sans erreur | 4 | DNS + `kubectl get networkpolicies -n <ns>` |
| Erreurs au hasard (1 sur N), pods Running, aucun restart | 3→4 | **Logs de l'application d'abord** (erreur vers une dépendance ?), puis « qu'est-ce qui a changé ? ». Une NetworkPolicy en egress coupe souvent **tout le DNS** : le pool de connexions et le cache DNS masquent la panne, ce qui la rend intermittente |
| Rollout bloqué (`ProgressDeadlineExceeded`) | 3 | Diagnostiquer les nouveaux pods ; Kubernetes n'annule rien seul |
| Pods en `ContainerCreating`, `cni plugin not initialized` | 2/4 | Pod CNI du nœud (`kubectl -n kube-system get ds`) |
| PVC `Pending`, pod `FailedMount`, `Multi-Attach` | 3 | `kubectl describe pvc` (colonne From des events) |
| StatefulSet : seul `x-0` existe | 3 | Diagnostiquer `x-0` (OrderedReady attend qu'il soit Ready) |
| DaemonSet : DESIRED < nombre de nœuds, ou 0 | 3 | Taints des nœuds / labels visés |
| Job `Failed`, CronJob qui ne tourne pas | 3 | `.status.conditions` du Job, `suspend`, `schedule`, `timeZone` |
| Redémarrages en boucle avec `Liveness probe failed` | 3 | Tolérance de la liveness ; startupProbe manquante |
| 503 pendant chaque déploiement, arrêt en 30 s | 3 | preStop absent, PID 1 qui ignore SIGTERM |
| Ingress 404 / 503 / certificat par défaut | 4 | Code HTTP exact + logs du contrôleur Ingress |
| HTTPRoute sans effet | 4 | `status.parents[].conditions` (reason, observedGeneration) |
| Timeout ou `bad address` après pose d'une NetworkPolicy | 4 | `describe netpol` des deux côtés, DNS en egress |
| Release Helm `pending-*`, ou `deployed` mais pods cassés | — | `helm history`, `kubectl get all -l app.kubernetes.io/instance=<rel>` |
| Namespace / ressource bloqué en `Terminating` | — | `.status.conditions` du namespace, `metadata.finalizers` |
| `Forbidden`, opérateur qui ne fait rien, `no matches for kind` | — | `kubectl auth can-i`, logs du contrôleur, `api-resources` |
| `mvcc: database space exceeded`, API lente, `[-]etcd` dans /readyz | 1 | etcdctl `endpoint health`, `alarm list` (niveau1) ; runbooks dans k8s-cluster-ops |
| `x509: certificate has expired` | 1 | Sur le nœud : `kubeadm certs check-expiration` ; procédure dans k8s-cluster-ops |
| `kubectl top` → `Metrics API not available` | — | metrics-server n'est pas installé : ce n'est pas une panne |

Les détails par statut de pod sont dans :
- `references/niveau3-crashloopbackoff.md` : codes de sortie, logs vides, liveness probe, init containers
- `references/niveau3-pending.md` : lire le message FailedScheduling, les 7 causes, quota
- `references/niveau3-imagepullbackoff.md` : les 7 messages de registre, imagePullSecrets
- `references/pieges-configuration.md` : ConfigMap/Secret, labels/selectors, YAML, rollouts, probes
- `references/events.md` : lire et filtrer les Events, durée de rétention, motifs Normal et Warning
- `references/niveau3-jobs-probes-arret.md` : Job/CronJob, probes qui causent la panne, throttling, OOM, resize, init containers, 503 pendant un rollout, SIGTERM, kubectl debug
- `references/niveau3-stockage-statefulset-daemonset.md` : PVC Pending, FailedMount, données perdues, StatefulSet bloqué, DaemonSet sans pod
- `references/niveau4-ingress-gateway-cni-dns.md` : CNI, CoreDNS, Ingress (codes HTTP, TLS), Gateway API, NetworkPolicy
- `references/helm-crd-rbac-namespace.md` : releases Helm bloquées, CRD et opérateurs, finalizers et namespace Terminating, Forbidden, GitOps

Ne lis que la référence qui correspond au niveau et au symptôme en cours.

## Les commandes de base, du moins intrusif au plus intrusif

1. `kubectl get pod <p> -n <ns> -o wide` : état, nœud, IP, RESTARTS
2. `kubectl describe pod <p> -n <ns>` : à lire dans cet ordre : **Events**, **Last State** (raison et exit code), **Containers** (Command, Args, Env, Mounts), **Conditions**
3. `kubectl logs <p> -n <ns> --previous` (ajouter `-c <conteneur>` si le pod en a plusieurs) : les logs de l'exécution qui a planté, pas de l'actuelle
4. `kubectl events -n <ns> --for pod/<p>` ou `kubectl events -n <ns> --types=Warning` : ce que Kubernetes a fait ou tenté de faire
5. `kubectl exec -it <p> -- sh` : env réel, fichiers montés, connectivité depuis l'intérieur
6. `kubectl debug -it <p> --image=busybox --target=<conteneur>` : conteneur éphémère pour les images sans shell (distroless). Profils `netadmin` et `sysadmin` seulement si c'est vraiment nécessaire, car ils sont privilégiés.

Les Events disent **ce que Kubernetes a fait**, les logs disent **ce que l'application a dit**, `describe` montre **la configuration réelle**. Les trois se complètent. Les Events expirent après environ 1 heure : pour un incident plus ancien, il faut les logs centralisés.

## Si tu as accès au cluster (outil Bash disponible)

- Pour une première photo complète, lance `scripts/k8s-triage.sh [namespace]`. Le script est strictement en lecture seule et couvre les 4 niveaux en une passe.
- Lance librement les commandes de **lecture** (`get`, `describe`, `logs`, `events`, `top`, `--dry-run=server`, `diff`).
- Avant toute commande qui **modifie** quelque chose (`apply`, `edit`, `patch`, `delete`, `rollout undo/restart`, `scale`, `set image`, `systemctl restart`, `sed` sur un manifeste, `crictl rmi`), explique ce que tu vas faire et pourquoi, puis demande confirmation. Un cluster est souvent partagé et un mauvais correctif peut étendre l'incident.
- Vérifie le contexte (`kubectl config current-context`) avant d'agir : réparer le mauvais cluster est la pire erreur possible.

## Mode guidé : sans accès au cluster (l'utilisateur décrit ou colle des sorties)

Travaille comme un collègue au téléphone. L'utilisateur exécute, toi tu orientes.

**1. Contexte, seulement s'il change le diagnostic.** Si le symptôme est déjà clair (par exemple `OOMKilled` collé), n'en pose aucune et réponds directement. Sinon, pose **3 ou 4 questions au plus**, en une seule fois, parmi :
- **Type de cluster** : kubeadm, kind ou minikube, k3s, ou managé (EKS, GKE, AKS). Sur un cluster managé, on n'a pas accès au plan de contrôle ni aux nœuds.
- **Version** de Kubernetes.
- **Mode de déploiement** : kubectl, Helm, ou GitOps (Argo CD, Flux). Sous GitOps, une correction faite à la main est écrasée.
- **Changement récent** : nouvelle image, nouvelle config, upgrade, nœud ajouté.
- **Étendue** : un pod, une application, ou tout le cluster.

Ce que l'utilisateur a déjà dit ne se redemande pas.

**2. Hypothèse actuelle**, en une phrase : ce qu'on soupçonne et sur quelle preuve.

**3. Étapes, au format « lance ça → si X, fais ceci ; sinon, cela ».** 1 à 3 étapes par message, et pas plus. Exemple :

> **Étape 1** — `kubectl describe pod payment-7d9 -n prod` (section *Last State*)
> → si `Reason: OOMKilled` : c'est la mémoire, passe à l'étape 2a.
> → si `Error` avec un exit code 1 : c'est l'application, envoie-moi `kubectl logs payment-7d9 -n prod --previous`.
> → si autre chose : colle-moi la section *Events*.

Chaque commande est en **lecture seule**, et on explique en une phrase ce qu'elle prouve. Ne jamais demander « envoie-moi tout ».

**Ordre des étapes : la commande la moins chère et la plus parlante d'abord.**
1. `kubectl logs <pod> --tail=50`. Ce que l'application dit vaut souvent toutes les autres preuves : `UnknownHostException`, `connection refused`, `timeout` vers une dépendance.
2. `kubectl get` et `describe`, les events.
3. Seulement si ça ne suffit pas : les tests qui **créent** quelque chose, comme `kubectl run` d'un pod client ou `kubectl debug` (conteneur éphémère). Annonce que c'est le cas.

Messages courts : l'hypothèse en une phrase, puis les étapes. Pas de cours.

**4. Correctif.** Quand la cause est prouvée, donne la modification exacte : le fichier ou la ressource à changer, avant et après. Puis la commande de vérification et ce qu'on doit voir (`RESTARTS` stable, `READY 1/1`…). Les commandes qui modifient le cluster viennent avec leur effet et leur retour arrière.

## Règles de réparation

Ces règles viennent de la pratique en production et des critères des examens CKA :

1. **Écrire la cause avant de réparer.** La cause est ce que tu as lu (event, log, exit code, condition), pas seulement le statut affiché. « CrashLoopBackOff » n'est pas une cause. « Le conteneur sort en exit 1 car `APP_CONFIG_PATH` pointe vers un fichier absent » en est une.
2. **Réparer la source, pas le symptôme.** On corrige ce qui décrit l'état voulu : le Deployment, le manifeste, la config du kubelet, et le dépôt Git si le cluster est géré en GitOps. Un `kubectl edit` sur une ressource gérée par Git sera écrasé au prochain déploiement : signale-le.
3. **Ne jamais « débloquer » en affaiblissant.** Ces raccourcis sont interdits : retirer `--authorization-mode=Node,RBAC` pour que l'API démarre, supprimer une probe ou une limite mémoire pour stopper les redémarrages, enlever un `nodeSelector` ou une taint voulus, baisser les replicas, déplacer l'application sur un autre nœud. On trouve la vraie cause et on la corrige en gardant l'intention d'origine.
4. **Sauvegarder avant de modifier un fichier sur un nœud.** La copie va **hors** de `/etc/kubernetes/manifests`, sinon le kubelet la lit comme un manifeste. Ne supprime jamais `/var/lib/kubelet/config.yaml` : corrige la ligne fautive.
5. **Ne pas redémarrer un service avant d'avoir lu son journal.** Un kubelet relancé sans correction retombe aussitôt, et le redémarrage peut effacer des indices.
6. **Rollout bloqué :** `progressDeadlineSeconds` marque `Progressing=False` mais n'annule rien. `kubectl rollout undo` est souvent le correctif le plus rapide pour rétablir le service. On diagnostique ensuite la nouvelle version à froid.

## Vérifier que l'incident est vraiment clos

Une réparation n'est terminée que si tout ceci est vrai :
- La ressource est dans l'état voulu (`READY 3/3`, nœud `Ready`, `/readyz` → `ok`).
- **RESTARTS n'augmente plus** : surveiller avec `kubectl get pods -w` pendant au moins un cycle.
- L'application répond réellement (curl depuis un pod client, port-forward).
- Pour un service système, il est **actif et activé** (`systemctl is-active kubelet && systemctl is-enabled kubelet`), sinon la réparation ne survivra pas au prochain redémarrage.
- Les pods attendus sont sur le bon nœud (colonne NODE de `kubectl get pods -o wide`).

## Format de réponse

Pour un diagnostic en cours, sois bref et oriente vers l'action : hypothèse actuelle, preuve, prochaine commande.

Une fois l'incident résolu, ou si l'utilisateur demande un rapport, utilise ce modèle :

```markdown
## Rapport d'incident : <titre court>

**Symptôme :** ce qui a été observé (statut, message, impact utilisateur)
**Niveau en cause :** Cluster / Nœud / Pod / Réseau
**Cause racine :** l'explication technique, avec la preuve (extrait d'event, de log ou d'exit code)
**Chronologie :** premier event Warning → propagation → détection (si connue)
**Correctif appliqué :** ce qui a été modifié, où (fichier, ressource, dépôt Git), et pourquoi ce correctif ne dégrade rien
**Vérification :** commandes de contrôle et leurs résultats
**Prévention :** ce qui évitera la récidive (alerte, probe, limite, tag épinglé, quota, runbook…)
**Commandes exécutées :** la liste, pour le runbook
```

Documenter les commandes exécutées et leurs résultats sert à communiquer avec l'équipe et à construire des runbooks.

## Liens avec les autres skills

Pour les opérations planifiées (restauration etcd, renouvellement de certificats, défragmentation, montée de version, alertes Prometheus), utilise le skill **k8s-cluster-ops**. Ce skill-ci diagnostique, celui-là intervient sur le plan de contrôle avec une sauvegarde et un plan.

### k8s-manifest-check

Quand la cause racine est dans un manifeste (selector, targetPort, probe, clé de ConfigMap, policy…), corrige
le fichier source puis passe-le au skill **k8s-manifest-check** avant de le réappliquer : il attrape d'un coup
les autres fautes du même fichier, y compris celles que `--dry-run=server` ne signale pas.

---
Sources : cours Kubernetes de Stéphane Robert (stephane-robert.info), modules « Diagnostiquer un incident », « Fiabiliser une application », « Réseau », « Stockage et workloads » et « Empaqueter et livrer ». Les règles ont été reformulées et organisées pour ce skill. Version de Kubernetes de référence : 1.37.
