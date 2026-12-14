# Niveau 3 : pod Pending

`Pending` est une phase officielle : le pod a été accepté par l'API, mais au moins un de ses conteneurs n'est pas encore créé. Le cas le plus fréquent est un problème de **scheduling** : aucun nœud ne passe tous les filtres. Un pod Pending ne consomme ni CPU ni mémoire, mais ses requests **comptent** dans le ResourceQuota.

`ContainerCreating` est différent : le pod a déjà un nœud, et le kubelet télécharge l'image ou monte les volumes. Le problème n'est alors plus au scheduler : regarde l'image ou les volumes (events `FailedMount`, `FailedAttachVolume`).

## Méthode

```bash
kubectl get pods -A --field-selector=status.phase=Pending
kubectl describe pod <pod> -n <ns>       # Events → FailedScheduling : LIRE LE MESSAGE EN ENTIER
kubectl get events -A --field-selector reason=FailedScheduling --sort-by='.lastTimestamp'
```

### Lire un message FailedScheduling

`0/3 nodes are available: 1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }, 2 Insufficient memory.`

Ce message dit : 3 nœuds évalués, 1 écarté par une taint, 2 écartés par manque de mémoire. La taint du control-plane est **du bruit de fond**, présente sur tout cluster kubeadm à plusieurs nœuds. **La vraie cause est le manque de mémoire.** Additionne les motifs nœud par nœud et ignore la taint du control-plane, sauf si le pod devait justement y tourner.

## Les 7 causes

| # | Message typique | Cause | Vérifier | Correctif (en gardant l'intention) |
|---|---|---|---|---|
| 1 | `Insufficient cpu` / `Insufficient memory` | Les requests ne tiennent sur aucun nœud | `kubectl describe node <n> \| grep -A10 "Allocated resources"`, `kubectl top nodes` | Ramener les requests à une valeur réaliste, ou ajouter de la capacité. La request doit tenir **sur un seul nœud** : deux moitiés libres sur deux nœuds ne s'additionnent pas. |
| 2 | `had untolerated taint` | Taint sans toleration correspondante | `kubectl get nodes -o custom-columns=NAME:.metadata.name,TAINTS:.spec.taints` | Ajouter la **toleration** au pod si le nœud lui est destiné. Ne retire pas une taint posée volontairement. |
| 3 | `didn't match Pod's node affinity/selector` | Aucun nœud ne porte le label demandé | `kubectl get nodes --show-labels`, `kubectl get nodes -l k=v` | Corriger la faute dans le selector, ou poser le label sur le **bon** nœud. Garder l'exigence (disque NVMe, nœud dédié…). |
| 4 | `pod has unbound immediate PersistentVolumeClaims` | Le PVC est Pending | `kubectl get pvc -n <ns>`, `kubectl describe pvc` | Corriger la StorageClass ou la zone, ou créer le PV. Résoudre le PVC d'abord. |
| 5 | Contrainte d'anti-affinity ou de topology spread | Règles impossibles à satisfaire | Events, spec du pod | Passer en `preferredDuringScheduling...` ou en `whenUnsatisfiable: ScheduleAnyway` si c'est acceptable |
| 6 | `exceeded quota` (event **FailedCreate sur le ReplicaSet**) | Quota ou refus d'admission : le pod **n'est jamais créé**, ce n'est donc pas un Pending | `kubectl describe deploy` (ReplicaFailure), `kubectl get events --field-selector reason=FailedCreate`, `kubectl describe resourcequota -n <ns>` | Ajuster le quota, ou réduire la consommation. Si le quota impose des limits, il faut un **LimitRange** qui fournisse des valeurs par défaut, sinon les pods sans limits sont refusés. |
| 7 | Préemption impossible | Priorité trop basse | Events, PriorityClass | Augmenter la PriorityClass, ou libérer de la capacité |

## Cas particuliers

- **Pending sans aucun événement** (ni Scheduled ni FailedScheduling) : le scheduler est à l'arrêt. Vérifie `kubectl get pods -n kube-system -l component=kube-scheduler` et voir le niveau 1.
- **Le pod disparaît au lieu de rester Pending** : un webhook d'admission ou une policy le supprime ou le refuse. Lis les events triés par date.
- **Pending après un scale-up** : le cluster est saturé, les premiers pods sont placés et les derniers restent en attente. Si un autoscaler de nœuds est en place, le délai dépend de l'infrastructure. Un nœud ajouté à la main ne sert à rien tant qu'il n'est pas Ready.
- **Pending pendant un drain** : un PDB bloque l'éviction, et les remplaçants manquent de place.
- **Pending après la panne d'un nœud** : le pod a un `nodeSelector` vers ce nœud et n'a nulle part où aller. Il faut réparer le nœud (niveau 2).
- Une taint `NoSchedule` n'évince pas les pods déjà en cours d'exécution : seul `NoExecute` le fait.

## Prévention

Mettre en place une alerte sur les Pending prolongés, par exemple `kube_pod_status_phase{phase="Pending"} == 1` avec `for: 5m` dans une règle Prometheus.

## Vérification

`kubectl get pods -n <ns> -w` doit montrer la séquence Pending → ContainerCreating → Running, sur un nœud conforme aux contraintes voulues.
