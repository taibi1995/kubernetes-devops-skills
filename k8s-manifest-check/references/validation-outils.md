# Outils de validation : ce que chacun voit, et comment lire un refus

## Sommaire
1. Trouver le bon apiVersion/kind et les champs
2. dry-run client vs server
3. kubectl diff et ses codes
4. Lire un refus de l'API
5. Helm : rendre, linter, valider
6. Kustomize : rendre et valider
7. kubeconform en CI
8. Tableau de correspondance message → cause

## 1. Trouver le bon apiVersion/kind et les champs
- `kubectl api-resources` est l'annuaire du cluster : recopier APIVERSION et KIND tels quels. Filtres :
  `--api-group=apps`, `--namespaced=false`. Une CRD y apparaît comme un type natif.
- `kubectl explain deployment.spec.template.spec.containers.livenessProbe` lit l'OpenAPI **du cluster
  visé** (sa version, ses CRD) : plus fiable qu'un tutoriel (apiVersion retirée, champ récent).
  `-required-` = obligatoire, `ENUM:` = seules valeurs acceptées, `--recursive` pour tout l'arbre,
  `--api-version=` si plusieurs versions sont servies.
- Versions retirées qu'on trouve encore dans les vieux dépôts : `extensions/v1beta1` et
  `networking.k8s.io/v1beta1` (Ingress), `apps/v1beta1|v1beta2`, `batch/v1beta1` (CronJob),
  `policy/v1beta1` (PodDisruptionBudget, PodSecurityPolicy supprimé), `autoscaling/v2beta2`.
  Symptôme : `no matches for kind "X" in version "Y"` + `ensure CRDs are installed first`. Le message parle
  de CRD, mais la vraie cause est l'apiVersion.
- Une migration demande parfois plus qu'un changement d'apiVersion :
  - `apps/v1` : `selector` obligatoire et immuable ;
  - Ingress v1 : `service.name`/`port.number` + `pathType` ;
  - **PDB `policy/v1` : `selector: {}` = TOUS les pods** ;
  - HPA v2 : `target.averageUtilization` ;
  - EndpointSlice : `topology` → `nodeName`/`zone` ;
  - PodSecurityPolicy : aucun remplaçant (Pod Security Admission, Kyverno).

  Une migration change l'API, pas l'intention : relire l'hôte, le port, les cibles et les sélecteurs.
- Scanner un dépôt entier : `pluto detect-files -d manifests/ --target-versions k8s=v1.X.0` (codes : 2 = déprécié,
  3 = supprimé, 4 = sans remplaçant) ; pour un chart, `helm template … | pluto detect -`. Préparer une montée de
  version complète → skill k8s-cluster-ops.
- Un fichier qui contient `uid`, `resourceVersion`, `creationTimestamp`, `status` ou `ownerReferences` est un **export**
  `kubectl get -o yaml`, pas un manifeste : rejoué, il produit `AlreadyExists` et `Conflict` (règle EXPORT-BRUT).

## 2. dry-run client vs server
| | `--dry-run=client` | `--dry-run=server` |
|---|---|---|
| YAML illisible, kind inconnu | oui | oui |
| Champ inconnu (`replicass`) | **non** (code 0) | `strict decoding error: unknown field "spec.replicass"` |
| Type faux (`value: 8080`) | non | `json: cannot unmarshal number into Go struct field EnvVar...value of type string` |
| requests > limits, successThreshold ≠ 1, selector ≠ labels | non | oui (`is invalid` + liste à puces) |
| Champ immuable sur un objet existant | non | `field is immutable` |
| Admission (Pod Security, webhooks, quotas d'objets) | non | oui |
| Quota de pods (`pods: 0`) | non | **non** (vérifié quand le ReplicaSet crée les pods → event FailedCreate) |
| Service sans endpoints, targetPort faux, clé de ConfigMap absente, NetworkPolicy sur le mauvais port | non | **non** |

- Le serveur s'arrête à la **première erreur de décodage** d'un objet (type faux, champ inconnu) : les
  erreurs de validation du même objet n'apparaissent qu'après correction. Toujours relancer jusqu'au
  `created (server dry run)` pour chaque objet.
- `dry-run=server` exige que le namespace existe et les droits RBAC de création.
- `--validate=false` ne « répare » rien : un champ inconnu est **supprimé en silence** par le serveur.

## 3. kubectl diff et ses codes
- `kubectl diff -f x.yaml` (ou `-R -f dossier`, `-k overlay`) = dry-run server + diff unifié.
- Codes : **0 = aucune différence, 1 = des différences (objet nouveau compris), ≥ 2 = erreur** (chemin,
  Forbidden, refus serveur). `kubectl diff ... && kubectl apply ...` est donc **à l'envers**. Sous `set -e` :
  `code=0; kubectl diff -f x.yaml || code=$?`.
- Bruit normal : `generation` +1, annotation `last-applied-configuration`, valeurs par défaut que l'API
  remplit (progressDeadlineSeconds 600, revisionHistoryLimit 10, strategy 25 %/25 %, imagePullPolicy).
  Les vrais changements sont dans `spec`.
- Un diff permanent sans changement réel = valeur non normalisée (`cpu: "0.1"` stocké `100m`) : écrire la
  forme normalisée.
- diff demande les mêmes droits qu'apply (get, patch, create) : un compte en lecture seule reçoit Forbidden.

## 4. Lire un refus de l'API
Ordre de lecture : **objet** (`The Deployment "api" is invalid`) → **chemin du champ**
(`spec.template.spec.containers[0].resources.requests`, index à partir de 0) → **valeur** → **règle**.
- `Error from server (...)` = l'API refuse ; `error: ...` = kubectl lui-même (fichier, ligne de commande,
  cache de découverte).
- `the namespace from the provided object "a" does not match the namespace "b"` : le fichier et `-n` se
  contredisent (ou `helm template` rendu sans `-n` → namespace default).

## 5. Helm : rendre, linter, valider
- `helm lint --strict` : sans `--strict`, les WARNING laissent un code 0.
- `helm template <rel> <chart> -n <ns> -f values.yaml` : rendu côté client, ne voit ni l'API ni `lookup`.
- **`helm install/upgrade --dry-run=server` ne valide PAS le schéma** (un `replicaz` ou `"deux"` passent
  avec le code 0). Pour valider : `helm template ... | kubectl apply --dry-run=server -f -`.
- Prévisualiser un upgrade : `helm template ... -n prod -f v.yaml | kubectl diff -n prod -f -`
  (`-n` des deux côtés ; un objet retiré du rendu n'apparaît pas dans le diff).
- **values** : une clé mal orthographiée (`replicaCont`, `ui.Color`) est **ignorée sans erreur** (seul un
  `values.schema.json` avec `additionalProperties: false` la refuse). Comparer avec `helm show values` puis
  vérifier dans le rendu que la valeur apparaît. `helm get values` montre la clé telle qu'écrite : ça ne prouve rien.
- **Typage** : dans un fichier, `tag: 1.10` devient `1.1` → guillemets. `--set image.tag=2` donne un nombre
  → `--set-string`. `--set` : la virgule sépare (`\,`), le point descend (`\.` dans une clé d'annotation).
- Précédence : values.yaml du chart < `-f` (dans l'ordre, le dernier gagne clé par clé) < `--set*`.
- **Upgrade** : dès qu'un `-f` ou `--set` est passé, Helm repart des défauts du chart — les anciennes
  surcharges disparaissent (replicaCount retombe à 1, release `deployed` sans erreur). `--reuse-values`
  garde aussi les anciens défauts (ancien image.tag après une montée de chart). Toujours passer les fichiers
  de values explicitement ; comparer `helm get values` avant et après.
- Erreur de schéma : `values don't meet the specifications of the schema(s)` → lire `- at '/replicaCount':
  got string, want integer`.
- Une install refusée par le serveur laisse une release `failed` qui garde le nom → `helm uninstall` avant de
  réinstaller (ou `upgrade --install`). `nil pointer evaluating` = une value attendue par le template manque.
- Checklist prod des values : versionnées, pas de `--set` en CI, secrets externalisés, requests/limits
  explicites, ≥ 2 réplicas.

## 6. Kustomize : rendre et valider
- `kubectl kustomize overlays/x` (lire le rendu AVANT tout apply) → `kubectl diff -k overlays/x` →
  `kubectl apply -k overlays/x`.
- Le champ `namespace:` du kustomization **ne crée pas** le namespace.
- `labels` avec `includeSelectors: true` réécrit les sélecteurs : changer ensuite la valeur → Deployment
  refusé (`field is immutable`) MAIS le Service, appliqué d'abord, est déjà réécrit → plus aucun endpoint.
  Toujours `diff -k` quand un label de sélecteur bouge. Ne plus utiliser `commonLabels`.
- `configMapGenerator` ajoute un suffixe de hash → nouvelle ConfigMap à chaque changement → rollout
  automatique (voulu). Les anciennes restent (apply ne supprime pas ce qui sort du rendu).
- `images:` avec `digest` seul supprime le tag (version illisible) : mettre aussi `newTag`.
- `secretGenerator` avec des valeurs en clair dans Git = secret publié.

## 7. kubeconform en CI
- `kubeconform -strict -summary -kubernetes-version 1.37.0 <fichiers>` : validation hors cluster contre les
  schémas OpenAPI (kubeval n'est plus maintenu). `-strict` refuse les champs inconnus. Pour les CRD, fournir
  `-schema-location` vers un catalogue de schémas. À combiner avec `check_manifests.py` (cohérence) car
  kubeconform ne compare pas les objets entre eux.

## 8. Message → cause
| Message | Cause | Où regarder |
|---|---|---|
| `found character '\t' that cannot start any token` | tabulation | ligne indiquée |
| `mapping values are not allowed in this context` | `:` mal placé, indentation | ligne indiquée et précédente |
| `no matches for kind "X" in version "Y"` | apiVersion faux ou CRD absente | `kubectl api-resources` |
| `the server doesn't have a resource type "deploymnet"` | faute de frappe dans la commande | |
| `strict decoding error: unknown field "a.b"` | champ mal nommé ou mal indenté | `kubectl explain` |
| `cannot unmarshal number/bool into ... of type string` | valeur non quotée | guillemets |
| `selector does not match template labels` | selector ≠ template.labels | aligner |
| `field is immutable` | modification d'un champ figé | supprimer/recréer (évaluer l'impact) |
| `Required value` | champ obligatoire absent | explain → `-required-` |
| `Unsupported value: "X": supported values: ...` | valeur hors enum | la liste est dans le message |
| `must be less than or equal to memory limit` | requests > limits | |
| `exceeded quota` / `forbidden: ... violates PodSecurity` | admission | `kubectl describe quota`, label du namespace |
| `Forbidden: User ... cannot create resource` | RBAC | `kubectl auth can-i create X -n ns` |
| `configured` à chaque apply sans changement | valeur non normalisée | écrire la forme stockée |
