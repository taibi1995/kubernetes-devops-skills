# Dépréciations d'API et préparation d'une montée de version

## Sommaire
1. Règles de montée de version
2. Cycle de vie des API
3. Retraits qui demandent plus qu'un changement d'apiVersion
4. Détecter : fichiers, charts, cluster, clients
5. Migrer
6. Automatiser en CI
7. Ce que les outils ne voient pas

## 1. Règles de montée de version
- **Ne jamais sauter de version mineure** : 1.34 → 1.35 → 1.36. Sauter une version n'est pas seulement « risqué », c'est hors du périmètre garanti par kubeadm. Kubernetes publie environ 3 versions mineures par an.
- Ordre :
  1. scanner les manifestes et les charts en visant la version cible ;
  2. **migrer** (un manifeste migré fonctionne déjà sur l'ancien cluster) ;
  3. tester en staging ;
  4. mettre à jour les charts ;
  5. sauvegarder etcd ;
  6. monter le control plane ;
  7. monter les workers **un par un** (drain + PodDisruptionBudget).

  L'erreur classique est l'ordre inverse : monter le cluster, puis découvrir les manifestes cassés.
- Toujours passer par le staging avant la production, et suivre les annonces de sécurité.

## 2. Cycle de vie
| Phase | Garantie |
|---|---|
| alpha (`v1alpha1`) | peut disparaître sans préavis |
| beta (`v1beta1`) | désactivée par défaut pour les nouvelles API depuis 1.24 ; une fois dépréciée, reste servie **au moins 9 mois ou 3 versions** (le plus long des deux) |
| stable (`v1`) | **jamais retirée** au sein de la 1.x |
| dépréciée | fonctionne encore, avec un `Warning: ... is deprecated in v1.X+, unavailable in v1.Y+` |
| retirée | `no matches for kind "X" in version "Y"` + `ensure CRDs are installed first` : le message parle de CRD, mais la vraie cause est l'apiVersion |

Ce qui casse lors d'un retrait, c'est le **client** qui appelle l'ancienne version : manifeste, chart, opérateur ou script. Les objets déjà stockés continuent d'être servis dans la nouvelle version.

## 3. Retraits qui demandent de relire des champs
| Ressource | Ancienne → nouvelle API | En plus de l'apiVersion |
|---|---|---|
| Deployment, DaemonSet, ReplicaSet, StatefulSet | `extensions/v1beta1`, `apps/v1beta1/2` → `apps/v1` (1.16) | `spec.selector` **obligatoire et immuable** |
| NetworkPolicy | `extensions/v1beta1` → `networking.k8s.io/v1` (1.16) | — |
| Ingress | `extensions/v1beta1`, `networking.k8s.io/v1beta1` → `networking.k8s.io/v1` (1.22) | backend `service: {name, port: {number}}` et **`pathType` obligatoire** |
| RBAC, PriorityClass, CSR, webhooks | `*/v1beta1` → `*/v1` (1.22) | — |
| PodDisruptionBudget | `policy/v1beta1` → `policy/v1` (1.25) | **`selector: {}` sélectionne désormais TOUS les pods** (aucun avant) |
| EndpointSlice | `discovery.k8s.io/v1beta1` → `v1` (1.25) | `topology` disparaît : `kubernetes.io/hostname` → `nodeName`, zone → `zone` |
| CronJob | `batch/v1beta1` → `batch/v1` (1.25) | — |
| HPA | `autoscaling/v2beta1` (1.25), `v2beta2` (1.26) → `autoscaling/v2` | `targetAverageUtilization` → `target: {type: Utilization, averageUtilization}` |
| PodSecurityPolicy | `policy/v1beta1` (1.25) | **aucun remplaçant** : Pod Security Admission (labels de namespace) ou Kyverno / Gatekeeper |

## 4. Détecter
| Méthode | Lit | Commande |
|---|---|---|
| dry-run serveur | un fichier, sans rien créer | `for f in manifests/*.yaml; do kubectl apply --dry-run=server -f "$f" >/dev/null 2>&1 \|\| echo "$f"; done` |
| API servies | le cluster | `kubectl api-versions`, `kubectl api-resources \| grep -i ingress` |
| **Pluto** | fichiers et releases Helm | `pluto detect-files -d ./manifests --target-versions k8s=v1.X.0` ; `helm template … \| pluto detect -` ; `pluto detect-helm -owide` |
| **kubent** | objets du cluster (annotation `last-applied-configuration`, releases Helm) | `kubent` ; ne voit pas les objets créés par un opérateur ou par `kubectl create` |
| métrique apiserver | les **appels** récents | `kubectl get --raw /metrics \| grep apiserver_requested_deprecated_apis` (1 = appelée depuis le démarrage ; `removed_release` = version qui la retire) |
| audit apiserver | **qui** appelle | événements annotés `"k8s.io/deprecated":"true"` |
- Codes de retour de Pluto :
  - 0 = rien trouvé ;
  - 2 = API dépréciées ;
  - 3 = API supprimées ;
  - 4 = supprimées sans remplaçant.

  Le passage de 2 à 3 dépend de `--target-versions`.
- La base de Pluto ne connaît aucun retrait après 1.36 : pour une cible 1.37, compléter avec le Deprecated API Migration Guide officiel.
- Installer les outils en **vérifiant l'empreinte** (`sha256sum -c`) ; pour kubent, utiliser l'image épinglée par digest.

## 5. Migrer
- Sauvegarder d'abord l'objet vivant : `kubectl get ingress x -o yaml > backup-ingress.yaml`.
- `kubectl convert -f old.yaml --output-version networking.k8s.io/v1`. C'est un plugin séparé (`kubectl-convert`), à vérifier par sha256. Il renomme les champs mais met `pathType: ImplementationSpecific` : à choisir soi-même (Prefix ou Exact).
- Utiliser `kubectl explain <type>.<chemin>` sur le cluster cible pour connaître les champs attendus.
- **Une migration change l'API, pas l'intention** : après coup, relire l'hôte, le chemin, le Service, le port et les sélecteurs face à la sauvegarde. Un fichier se migre, il ne se supprime pas.
- Appliquer, puis `kubectl diff` doit ne montrer aucun écart.

## 6. CI
- À chaque PR sur `manifests/**` et `charts/**` : Pluto avec version figée et vérifiée, et `--target-versions` = la version **visée**.
- Le job doit échouer sur un code ≥ 3. Avec `set -e`, capturer le code dans la même commande : `pluto … || code=$?`.
- GitLab : sortie `-o markdown` en artefact avec **`when: always`**, sinon le rapport disparaît justement quand le job échoue.
- Scan mensuel de tout le dépôt contre la version actuelle + 2.

## 7. Ce que les outils ne voient pas (1.37)
- **Les pods statiques ne peuvent plus référencer un Secret ou une ConfigMap.** Le kubelet refuse le fichier et **aucun pod n'apparaît**, même pas en erreur. Seul indice : `journalctl -u kubelet | grep -i "static pod"` → `static pods may not reference secrets`.
- `kubectl run --filename/-f` est déprécié et ignoré, avec un simple avertissement : ce n'est pas une panne.
- Une montée de version peut changer le comportement du kubelet ou les flags acceptés sans toucher aucun apiVersion : lire les notes de version (sections « Urgent Upgrade Notes » et « Deprecation »).
- Les noms de métriques changent aussi (exemples en 1.36 : `volume_operation_errors_total`, `etcd_bookmark_total`) : relire les dashboards et les alertes après la montée.
