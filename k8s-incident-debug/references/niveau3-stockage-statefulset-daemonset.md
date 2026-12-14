# Niveau 3 (suite) : stockage, StatefulSet, DaemonSet

## Sommaire
1. PVC Pending
2. Pod bloqué à cause d'un volume
3. Données perdues ou retrouvées « par erreur »
4. StatefulSet bloqué
5. DaemonSet : un nœud sans agent

## 1. PVC Pending — lire `kubectl describe pvc` (colonne From des events)
| Event | Cause | Action |
|---|---|---|
| `Normal WaitForFirstConsumer` | classe en WaitForFirstConsumer, aucun pod ne monte le PVC | **normal** : créer le pod |
| `Warning ProvisioningFailed storageclass ... "x" not found` | classe inexistante | corriger le nom (immuable sur un PVC → recréer) ou créer la classe |
| `Normal ExternalProvisioning` qui dure, aucun Warning | provisionneur absent ou en panne | vérifier qu'il tourne (kind : `kubectl -n local-path-storage get deploy`) |
| `Normal FailedBinding no storage class is set` | aucune classe par défaut, aucune nommée | marquer une classe par défaut (le PVC la récupère ensuite) |
| `ProvisioningFailed configuration error, no node was specified` | Immediate avec un provisionneur local | classe en WaitForFirstConsumer |
| `failed to provision ... connection refused` | le provisionneur ne joint pas son stockage | réseau/identifiants du stockage, pas la classe |
- Deux classes marquées par défaut ne donnent aucune erreur : la plus récente gagne
  (`kubectl get sc -o jsonpath='{range .items[*]}{.metadata.name} {.metadata.annotations.storageclass\.kubernetes\.io/is-default-class}{"\n"}{end}'`).
- PVC qui veut un PV `Released` (Retain) : reste Pending, le PV garde `claimRef` → retirer `claimRef` du PV
  seulement après avoir accepté que le nouveau consommateur lise les anciennes données.

## 2. Pod bloqué à cause d'un volume
- `Pending` + `FailedScheduling ... didn't match PersistentVolume's node affinity` : volume local lié à un
  nœud ; le pod est forcé ailleurs (nodeSelector) ou le nœud est cordonné/perdu (`were unschedulable`).
  Rendre le nœud disponible (`uncordon`) ou restaurer les données ailleurs ; ne pas supprimer le PVC.
- `Pending` + `pod has unbound immediate PersistentVolumeClaims` → lire le PVC (section 1).
- `ContainerCreating` + `FailedMount` :
  - `path "/mnt/x" does not exist` : PV `local` dont le dossier n'existe pas sur le nœud.
  - `configmap "x" not found` / `secret "x" not found` monté en volume.
  - `Multi-Attach error` : volume RWO déjà attaché à un autre nœud (ancien pod pas encore détaché) ;
    RWO = un **nœud**, pas un pod.
  - RWOP : `... ReadWriteOncePod access mode already in-use by another pod`.
- `Permission denied` en écriture pour un pod non root → `securityContext.fsGroup` (attention : le groupe du
  dossier change sur le nœud et y reste).
- Application qui « perd sa configuration » ou ses logs après ajout d'un volume : le volume masque le
  contenu de l'image à cet emplacement.

## 3. Données perdues ou retrouvées
- Reclaim **Delete** (défaut des classes dynamiques) : supprimer le PVC efface les données en quelques
  secondes, sans retour. Pour garder : patcher le PV en `Retain` **avant**.
- Un StatefulSet supprimé ou réduit **garde** ses PVC (Retain par défaut) : un StatefulSet recréé sous le
  même nom les retrouve avec leurs anciennes données (souvent la cause de « données fantômes »).
- `persistentVolumeClaimRetentionPolicy: Delete` supprime les volumes au scale down.
- Un opérateur supprimé (sa CR) laisse généralement les PVC : les données ne sont pas perdues.

## 4. StatefulSet bloqué
- Seul `x-0` existe, en Pending/CrashLoop, et `x-1` n'apparaît jamais : **normal en OrderedReady**, le
  suivant attend que le précédent soit Ready. Diagnostiquer `x-0` (souvent PVC, section 1).
- Rollout figé : en `OnDelete`, rien ne bouge tant qu'on ne supprime pas les pods (comparer
  `.status.currentRevision` et `.status.updateRevision`, label `controller-revision-hash`) ; une
  `partition` > 0 retient les pods d'index inférieur.
- Pods Ready mais noms `<pod>.<svc>` introuvables : Service headless absent (niveau 4).
- `volumeClaimTemplates`, `serviceName`, `podManagementPolicy` sont immuables : corriger = supprimer le
  StatefulSet avec `--cascade=orphan` (les pods restent) puis réappliquer, ou recréer — avec accord.

## 5. DaemonSet : un nœud sans agent
| `kubectl get ds` | Signification | Où chercher |
|---|---|---|
| DESIRED < nombre de nœuds | des nœuds sont écartés (taint) | `kubectl describe node <n> \| grep -A3 Taints` vs `tolerations` du template |
| DESIRED 0, `Events: <none>` | nodeSelector/affinity ne correspond à aucun nœud — aucune erreur | `kubectl get nodes --show-labels` |
| DESIRED correct, READY inférieur | le pod existe mais ne démarre pas | describe/logs du pod de ce nœud (`--field-selector spec.nodeName=<n>`) |
- `NoSchedule` n'évince pas un pod en place ; `NoExecute` l'évince (sauf tolérance). Le contrôleur ajoute
  des tolérances (not-ready, unreachable, unschedulable, pressions) : un nœud cordonné garde son agent.
- Mise à jour lente (~30 s par nœud) et nœud sans agent pendant ce temps : maxSurge 0 + un PID 1 qui ignore
  SIGTERM. Un `rollout status` qui expire n'annule pas la mise à jour.
