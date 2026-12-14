# Règles pour les workloads (Pod, Deployment, StatefulSet, DaemonSet, Job, CronJob)

## Sommaire
1. Checklist « manifeste robuste »
2. Image
3. Resources (requests / limits)
4. Probes
5. Init containers et sidecars
6. Volumes
7. Configuration (env, envFrom, ConfigMap)
8. Arrêt propre (SIGTERM, preStop)
9. Deployment
10. StatefulSet
11. DaemonSet
12. Job
13. CronJob
14. Champs immuables

## 1. Checklist « manifeste robuste »
Image épinglée par tag + digest · requests ET limits.memory sur chaque conteneur · readiness + liveness
(+ startup si démarrage lent) sur le bon port · labels de selector cohérents · configuration hors de l'image
(ConfigMap/Secret) · arrêt propre (SIGTERM, preStop) · ≥ 2 réplicas si exposé · namespace écrit ·
pour un Job : restartPolicy, backoffLimit, TTL suffisant · pour un CronJob : concurrencyPolicy,
startingDeadlineSeconds, historique, timeZone.

## 2. Image
- Sans tag ou `:latest` : non reproductible ; un rollback ne fait pas redescendre la version ;
  `imagePullPolicy` passe à Always. → tag explicite.
- Un tag peut être déplacé : épingler `nom:tag@sha256:<digest>` (le tag reste lisible, le runtime ne tire
  que le digest). Vérifier après déploiement : `.status.containerStatuses[].imageID`.
- Registre privé : `imagePullSecrets` dans le même namespace, sinon ImagePullBackOff (401/403).

## 3. Resources
- **request** = placement et garantie ; **limit** = plafond. requests ≤ limits (sinon refus serveur).
- Dépasser la limite CPU = **throttling** (lenteur, aucun event, aucun redémarrage). Dépasser la limite
  mémoire = **OOMKilled, code 137**.
- QoS : Guaranteed (requests = limits CPU et mémoire dans chaque conteneur), Burstable, BestEffort
  (rien → évincé en premier sous pression). Recommandation courante : requests cpu+mémoire, limits.memory ;
  une limite CPU est un choix (throttling) à justifier.
- Pending `Insufficient cpu/memory` dépend des **requests**, pas de la consommation : des requests
  gonflées bloquent le placement même sur un nœud vide.
- `cpu: "0.5"` est stocké `500m` → diff permanent. Écrire `500m`. Mémoire : `Mi`/`Gi` (binaire) ≠ `M`/`G`.
- emptyDir `medium: Memory` compte dans la mémoire du conteneur → `sizeLimit`.
- Un quota de namespace peut exiger requests/limits (`must specify limits.memory`) — visible au dry-run
  server ; un quota de nombre de pods ne l'est pas (FailedCreate sur le ReplicaSet).

## 4. Probes
- **startup** (démarrage ; tant qu'elle n'a pas réussi, les deux autres ne tournent pas) → **liveness**
  (blocage → redémarrage) et **readiness** (trafic, jamais de redémarrage) en parallèle.
- Sans readiness, le pod est Ready dès que le processus démarre : du trafic part vers une application qui
  n'écoute pas encore. Un pod non prêt reste dans l'EndpointSlice avec `ready: false`.
- **Tolérance = initialDelaySeconds + failureThreshold × periodSeconds.** Une liveness plus courte que le
  démarrage → redémarrages en boucle d'une app « lente, pas morte » (`Liveness probe failed ... connection
  refused` puis `Killing`). Correctif : startupProbe (ex. 30 × 5 s), **pas** supprimer la liveness.
- Défauts : period 10, timeout **1 s** (souvent trop court), success 1, failure 3.
- `successThreshold` doit valoir 1 pour liveness et startup (`must be 1`).
- **La liveness ne doit pas tester une dépendance externe** (base, API tierce) : une panne de la base
  redémarre tous les pods en cascade. Les dépendances vont dans la readiness.
- Le port sondé doit être celui où l'application écoute ; un port nommé doit exister dans `ports[].name`.
  `connection refused` = rien n'écoute ; `statuscode: 404/500` = l'application répond mal (chemin).
- `httpGet` 200–399 = succès ; `tcpSocket` = port ouvert seulement ; `exec` = code 0 (la commande doit
  exister dans l'image) ; `grpc`. Le kubelet sonde l'IP du pod depuis le nœud.

## 5. Init containers et sidecars
- Init containers : un par un, dans l'ordre, chacun doit sortir en 0. **Ils refusent les probes et
  lifecycle** (`may not be set for init containers without restartPolicy=Always`).
- Une attente (`until nc -z db 5432`) doit être **bornée** (N essais puis `exit 1`), sinon le pod reste
  `Init:0/1` indéfiniment sans signaler la cause.
- **Sidecar natif** = init container avec `restartPolicy: Always` : démarre avant l'app, s'arrête après,
  accepte les probes, compte dans READY.
- Les conteneurs d'un pod partagent le réseau (localhost) et les volumes déclarés (s'ils les montent), pas
  le système de fichiers → emptyDir pour échanger.
- On ne peut pas ajouter/retirer un conteneur d'un Pod existant (`pod updates may not add or remove
  containers`) → passer par un Deployment ou recréer.
- Avant un init container `chown`/`chmod` : regarder d'abord `securityContext.fsGroup`.

## 6. Volumes
- Un volume se déclare dans `spec.volumes` et se monte dans **chaque** conteneur qui en a besoin
  (`volumeMounts[].name` doit exister : `Not found`).
- **Un volume masque ce que l'image avait à cet emplacement** : monter sur `/etc/nginx` ou
  `/usr/share/nginx/html` vide le dossier ; un emptyDir sur `/var/log/nginx` coupe les logs vers stdout.
  → autre chemin, ou `subPath` pour un seul fichier.
- `subPath` sur une ConfigMap/Secret : **jamais mis à jour**. Un montage complet se met à jour en ~1 min.
- Fichiers de ConfigMap/Secret = root ; un pod non root avec `defaultMode` 0440 → Permission denied →
  `securityContext.fsGroup`.
- `hostPath` : accès au disque du nœud, interdit en Pod Security baseline/restricted ; éviter.
- Donnée qui doit survivre au pod → PVC (voir regles-stockage-crd.md), pas emptyDir.
- `readOnly: true` par montage → `Read-only file system` si l'app y écrit.

## 7. Configuration
- `env` / `envFrom` sont **figés à la création du conteneur** : modifier la ConfigMap ne change rien tant
  qu'il n'y a pas de rollout (`kubectl rollout restart`). Avec Kustomize, `configMapGenerator` (hash)
  déclenche le rollout et rend l'undo cohérent. Un `rollout undo` ne restaure pas une ConfigMap patchée.
- ConfigMap/Secret référencé inexistant → **CreateContainerConfigError** (env/envFrom) ou
  **ContainerCreating + FailedMount** (volume). Clé absente → `couldn't find key X`. `optional: true` si
  l'absence est voulue.
- Une configuration écrite en dur dans `command`/`args` échappe à la ConfigMap : anti-pattern.
- Les variables de Service injectées (`<SVC>_SERVICE_HOST`…) peuvent entrer en collision avec des
  variables de l'application → `enableServiceLinks: false`.
- Un service externe se désigne par une variable (nom DNS du Service), pas par une IP.

## 8. Arrêt propre
- Un PID 1 qui ignore SIGTERM (`sh -c`, `sleep`) → chaque arrêt attend `terminationGracePeriodSeconds`
  (30 s) puis SIGKILL : requêtes coupées, rollouts lents (DaemonSet : nœud sans agent pendant 30 s).
  → `exec` dans le script de démarrage, ou un init (tini).
- Sans preStop, pendant un rolling update, le retrait de l'endpoint et le SIGTERM sont simultanés →
  quelques 503. → `lifecycle.preStop.sleep.seconds: 5` (natif, fonctionne sans shell). Le délai de grâce
  **inclut** le preStop.

## 9. Deployment
- `restartPolicy` : Always seulement. `selector` obligatoire et **immuable**.
- 1 réplica = indisponible pendant chaque redémarrage/drain. Exposé → ≥ 2 (+ PodDisruptionBudget).
- `replicas` absent du fichier si un HPA pilote (voir pieges-yaml-et-apply.md).
- Stratégie par défaut RollingUpdate 25 %/25 % ; `Recreate` coupe le service (justifié pour un volume RWO
  partagé). `progressDeadlineSeconds` 600 par défaut.

## 10. StatefulSet
- Il faut un Service **headless** (`clusterIP: None`) nommé par `serviceName`, avec le même selector. Sans
  lui : pods Ready mais `NXDOMAIN` sur `<pod>.<svc>.<ns>.svc.cluster.local`, aucune erreur au déploiement.
- `volumeClaimTemplates` → un PVC par réplica `<gabarit>-<pod>` ; classe inexistante → pod-0 Pending
  (`pod has unbound immediate PersistentVolumeClaims`) et **les suivants ne sont jamais créés**
  (OrderedReady).
- Défauts : podManagementPolicy OrderedReady (immuable), RollingUpdate du plus grand index au plus petit,
  `partition` pour un canari, PVC conservés au scale down et à la suppression (Retain).
  `whenDeleted/whenScaled: Delete` = perte de données sans confirmation.
- Champs immuables : selector, serviceName, volumeClaimTemplates, podManagementPolicy.

## 11. DaemonSet
- Pas de `replicas`. Le control plane est exclu par son taint `node-role.kubernetes.io/control-plane:
  NoSchedule` → tolérance si l'agent doit y tourner (sans retirer le taint).
- nodeSelector/affinity qui ne correspond à aucun nœud → DESIRED 0, **aucune erreur ni event**.
- Tolérance universelle `- operator: Exists` : survit aussi aux taints de maintenance (NoExecute) → la
  réserver aux agents réseau/logs.
- Mise à jour : maxUnavailable 1, maxSurge 0 → le nœud reste sans agent pendant l'arrêt de l'ancien pod.

## 12. Job
- `restartPolicy` **Never ou OnFailure** obligatoire (absent → `Required value`, Always → refus). Never
  garde un pod en Error par tentative (diagnostic).
- `backoffLimit` (défaut 6) : backoffLimit+1 échecs puis Failed `BackoffLimitExceeded`.
  `activeDeadlineSeconds` = délai global (`DeadlineExceeded`).
- `ttlSecondsAfterFinished` trop court supprime le Job **et ses logs** avant qu'on puisse diagnostiquer.
- La tâche doit être **idempotente** : Kubernetes la relance sans savoir si c'est sans danger.
- Le template d'un Job est **immuable** et un Job Failed ne repart jamais : supprimer puis recréer depuis
  le fichier (un export `-o yaml` contient `selector` et `controller-uid` à retirer). Jamais
  `replace --force` (supprime puis échoue → Job perdu).

## 13. CronJob
- `apiVersion: batch/v1` (v1beta1 retiré). Deux niveaux de spec : `spec.jobTemplate.spec.template.spec`.
- `schedule` à 5 champs ; une expression valide mais fausse passe sans avertissement → relire.
- Défauts dangereux : `concurrencyPolicy: Allow` (exécutions qui se chevauchent) → **Forbid** pour une
  sauvegarde ou une migration ; pas de `startingDeadlineSeconds` ; `timeZone` = celui du contrôleur
  (souvent UTC) → `timeZone: Europe/Paris` (un fuseau faux est refusé : `unknown time zone`).
- Historique : successfulJobsHistoryLimit 3, failedJobsHistoryLimit 1 ; un TTL plus court que l'intervalle
  annule cet historique.
- Tester sans attendre : `kubectl create job test-1 --from=cronjob/<nom>`.
- `suspend: true` n'interrompt pas un Job en cours.

## 14. Champs immuables (apply refusé sur un objet existant : `field is immutable`)
Deployment/ReplicaSet/DaemonSet `spec.selector` · StatefulSet `selector`, `serviceName`,
`volumeClaimTemplates`, `podManagementPolicy` · Job `spec.template`, `selector` · Pod : la plupart des
champs (conteneurs ajoutés/retirés, ports, env… seules l'image et quelques champs bougent) · PVC
`storageClassName`, `accessModes` (taille : agrandissement seulement si la classe le permet) ·
StorageClass `provisioner`, `parameters`, `reclaimPolicy`, `volumeBindingMode` · Service `clusterIP` ·
Secret/ConfigMap marqués `immutable: true`.
→ Supprimer puis recréer : évaluer l'impact (coupure, données des PVC, ordre) et prévenir l'utilisateur.
