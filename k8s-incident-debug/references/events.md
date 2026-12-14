# Lire les Events Kubernetes

Les Events disent **ce que Kubernetes a fait ou tenté de faire** : scheduling, pull d'image, kill par une probe, éviction. Lis-les **avant** les logs. Il en existe deux types : `Normal` (opération attendue) et `Warning` (anomalie).

**Rétention d'environ 1 h** (`--event-ttl`). Les Events ne forment pas un historique : pour un incident plus ancien, une liste vide ne veut pas dire qu'il n'y a pas eu de problème. Il faut alors les logs centralisés (Loki, Elasticsearch…). Allonger le TTL n'est pas la bonne solution, car les Events sont stockés dans etcd.

## Commandes

```bash
kubectl events -A --types=Warning                      # toutes les anomalies du cluster
kubectl events -n <ns> --types=Warning
kubectl events -n <ns> --for pod/<p>                   # aussi node/<n>, deployment/<d>
kubectl events -A --types=Warning --watch              # en direct pendant un déploiement
kubectl get events -n <ns> --sort-by='.lastTimestamp'  # chronologie, pour trouver le PREMIER Warning
kubectl get events -A --field-selector type=Warning,reason=FailedScheduling
```
`kubectl events` n'existe qu'à partir de kubectl 1.26. Sur une version plus ancienne, utilise `kubectl get events`.

## Séquence normale d'un pod

`Scheduled` → `Pulling` → `Pulled` → `Created` → `Started`. **L'étape où la séquence s'arrête désigne l'étape en échec.**

## Warnings fréquents

| Reason | Source | Signification | Piste |
|---|---|---|---|
| FailedScheduling | scheduler | Aucun nœud acceptable | `niveau3-pending.md` |
| BackOff | kubelet | Le conteneur plante, le kubelet attend avant de relancer | `logs --previous` |
| Failed (pull) | kubelet | Échec du pull d'image | `niveau3-imagepullbackoff.md` |
| FailedMount / FailedAttachVolume | kubelet / attachdetach | Volume impossible à monter ou à attacher | PVC, StorageClass, nom du ConfigMap ou du Secret, droits |
| Unhealthy | kubelet | Probe en échec | Config de la probe et état de l'application |
| Killing (après Unhealthy) | kubelet | Liveness en échec, le conteneur est redémarré | Revoir la liveness, ajouter une startupProbe |
| Evicted | kubelet | Pression mémoire ou disque sur le nœud | Conditions du nœud (niveau 2) |
| NodeNotReady | node-controller | Le nœud ne donne plus de signe de vie | Niveau 2 |
| FailedCreate | replicaset-controller | Le ReplicaSet ne peut pas créer de pod | Quota, RBAC, admission |

## Bien lire les Events

- **C'est la répétition qui compte, pas une occurrence isolée.** Un `Unhealthy` isolé suivi d'un retour à Ready est normal. Une mention comme `(x1321 over 73m)` signale un problème persistant. Le compteur ne fait que mesurer la répétition : il faut traiter la cause.
- **Remonter la chaîne causale.** Un pod d'API en BackOff avec `connection refused` vers la base conduit à regarder les events du pod de la base, où l'on peut trouver `Evicted` pour pression mémoire. La cause racine est alors au nœud, pas dans l'API.
- **Trouver la première application touchée :** trier par timestamp et prendre le premier Warning.
- **Deux formats d'API :** `v1` (`involvedObject`, `message`, `source`) et `events.k8s.io/v1` (`regarding`, `note`, `reportingController`). Un jsonpath écrit pour l'un ne fonctionne pas sur l'autre.
- `kubectl describe` affiche en bas les events récents de la ressource : c'est souvent suffisant pour une ressource précise.
