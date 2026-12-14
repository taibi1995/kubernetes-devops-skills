# Santé, métriques et alertes d'un cluster

## Sommaire
1. Bulletin de santé : lire les 5 vues
2. Les 3 sources de métriques
3. Les 5 signaux clés et les 8 alertes de base
4. PromQL : les erreurs qui donnent une courbe fausse sans message
5. Cardinalité et voisins bruyants
6. Logs

## 1. Bulletin de santé
Lire du plus large au plus précis. Chaque étape écarte une famille de causes.
| Vue | Sain | Piège de lecture |
|---|---|---|
| `get nodes` | tous Ready | `SchedulingDisabled` = cordon, normal en maintenance |
| `describe node` → Conditions | Ready=True, MemoryPressure, DiskPressure, PIDPressure et NetworkUnavailable à **False** | Ready=Unknown + `Kubelet stopped posting node status` = nœud injoignable (marqué au bout d'environ 40 s, éviction après 5 min) |
| `describe node` → Allocated resources | requests < ~80 % de l'allocatable | **des limits > 100 % sont normales** (overcommit) ; ce qui bloque le placement, ce sont les requests |
| `get --raw='/readyz?verbose'` | que des `[+]` | `/healthz` et `componentstatuses` sont dépréciés : ils répondent encore, mais sans garantie |
| `top nodes / top pods` | — | `Metrics API not available` = metrics-server absent (normal sur kind), ce n'est pas une panne ; résolution de 60 s → un pod récent peut manquer ; MEMORY = working set ; les pourcentages sont calculés sur l'allocatable (peut dépasser 100 %) |
| `events -A --types=Warning` | rien d'inattendu | rétention d'**1 h** : l'absence d'événement ne prouve rien |

Si ces 5 vues sont saines, l'infrastructure l'est probablement : chercher côté application.

Métriques brutes sans Prometheus :
- apiserver : `kubectl get --raw /metrics` ;
- kubelet : `/api/v1/nodes/<n>/proxy/metrics` ;
- conteneurs : `.../proxy/metrics/cadvisor`.

Une métrique introuvable vient souvent du **mauvais composant** (`volume_operation_*` est exposée par le kube-controller-manager, pas par l'apiserver) ou d'un **nom changé** en 1.36 :
- `volume_operation_total_errors` → `volume_operation_errors_total` ;
- `etcd_bookmark_counts` → `etcd_bookmark_total`.

Après une montée de version, des dashboards ou des alertes peuvent rester vides en silence. PSI (GA 1.36) : un `rate` croissant de `container_pressure_*_stalled_seconds_total` indique une tension sur la ressource, pas une prédiction d'OOM.

## 2. Les 3 sources de métriques
| Source | Installée par | Donne | Sans elle |
|---|---|---|---|
| kube-state-metrics | **vous** | état des objets : Pending, OOMKilled, replicas, PVC, limits déclarées | 4 des 5 signaux clés sont invisibles |
| cAdvisor (dans le kubelet, :10250) | Kubernetes | consommation CPU, mémoire, I/O, throttling | — |
| kubelet | Kubernetes | démarrage des pods, `kubelet_volume_stats_available_bytes` | — |
- Dimensionner avec `container_memory_working_set_bytes` (sans le cache inactif), pas `usage_bytes`.
- Filtrer `container!=""` sur cAdvisor : sinon la série agrégée du pod est comptée deux fois.
- En production, scraper le kubelet via des ServiceMonitor ou PodMonitor (RBAC et TLS gérés). Sur un cluster managé, utiliser l'intégration du fournisseur.
- La couche application (taux, erreurs, durée : méthode RED) est à instrumenter dans votre code.

## 3. Signaux clés et alertes de base
Chaque alerte : `for:` adapté, sévérité, **`runbook_url`**. Une alerte sans procédure finit par être ignorée. Seul NodeNotReady est `critical`.
| Alerte | Expression | for |
|---|---|---|
| OOM récent | `increase(kube_pod_container_status_restarts_total[15m]) > 0 and on(namespace,pod,container) kube_pod_container_status_last_terminated_reason{reason="OOMKilled"} == 1` | 0m |
| Crash loop | `rate(kube_pod_container_status_restarts_total[15m]) > 0` | 5m |
| Pending durable | `sum by(namespace,pod)(kube_pod_status_phase{phase="Pending"}) > 0` | 5m |
| Nœud NotReady | `sum by(node)(kube_node_status_condition{condition="Ready",status="true"}) == 0` | 2m |
| Throttling CPU | `rate(container_cpu_cfs_throttled_periods_total{container!=""}[5m]) / rate(container_cpu_cfs_periods_total{container!=""}[5m]) > 0.2` | 5m |
| Mémoire proche de la limite | `container_memory_working_set_bytes{container!=""} / (container_spec_memory_limit_bytes{container!=""} > 0) > 0.9` | 5m |
| Replicas manquants | `kube_deployment_spec_replicas != kube_deployment_status_replicas_available` | 5m |
| PVC Pending | `kube_persistentvolumeclaim_status_phase{phase="Pending"} == 1` | 5m |

Pièges de ces règles :
- `last_terminated_reason` seul reste à 1 pendant des jours : il faut le croiser avec les redémarrages.
- Un nœud supprimé disparaît des séries, donc aucune alerte ne part → ajouter une règle `absent()`.
- Le throttling n'existe que si une limite CPU est posée. Un conteneur inactif donne NaN (pas d'alerte).
- Ne jamais diviser par `container_cpu_usage_seconds_total` : son label `cpu` empêche toute correspondance.
- **Une limite absente ne vaut pas 0** : la série `kube_pod_container_resource_limits` n'existe pas pour ce conteneur. Pour trouver les conteneurs sans limite CPU : `count by(namespace,pod,container)(kube_pod_container_info) unless on(namespace,pod,container) kube_pod_container_resource_limits{resource="cpu"}`.
- Une règle n'est prise en compte qu'après le rechargement de Prometheus, puis reste `pending` pendant la durée de `for:` avant de passer à `firing`.

## 4. PromQL : résultats faux sans erreur
- **Labels différents de part et d'autre = résultat vide**. Relâcher la correspondance avec `on(...)`, `ignoring(...)`, `group_left`. `hour()` n'a aucun label → écrire `and on() hour() >= 9`, et l'heure est en **UTC**.
- `rate()` est réservé aux counters (il gère les remises à zéro). Sur une gauge, utiliser `deriv()`. `irate` sert à explorer, pas à alerter. `increase` donne un nombre d'événements.
- Agréger sans `by` fait perdre tous les labels. `without` résiste mieux à l'arrivée de nouveaux labels.
- `histogram_quantile(0.95, sum by(le, …)(rate(x_bucket[5m])))` : **garder `le`**.
- Les regex sont ancrées : `job=~"node"` ne capture pas `node-exporter`.
- Un ratio (taux d'erreur) exige `sum()` des deux côtés. Protéger toute division contre zéro avec `(x > 0)`.
- `topk(5, x)` classe des conteneurs. Pour classer des pods : `topk(5, sum by(namespace,pod)(x))`.
- Mémoire d'un nœud : `MemAvailable`, pas `MemFree` (sinon alertes permanentes).
- Disque : `node_filesystem_avail_bytes / -deriv(node_filesystem_avail_bytes[6h])` donne le nombre de secondes avant saturation (fenêtre large).
- `offset 1w` renvoie un résultat vide si la rétention est trop courte.
- Unités de base (secondes, octets). Utiliser des recording rules pour les requêtes lourdes et éviter `.*`.
- Tester chaque requête dans Prometheus avant d'en faire une alerte.

## 5. Cardinalité et voisins bruyants
- Le danger, c'est le **churn** : des labels qui changent à chaque pod recréé (`pod`, `uid`, `container_id`, `id`, `name`, `image`). Les séries mortes restent jusqu'à la fin de la rétention. Un label stable comme `node` ou `namespace` ne pose pas de problème.
- Dans `metric_relabel_configs` :
  1. d'abord `drop` des séries où container et pod sont vides (`source_labels: [container, pod]`, `regex: ';'`) ;
  2. **ensuite** `labeldrop` (`id|name|image|container_id|uid`).

  L'ordre inverse fusionne des séries → `duplicate sample for timestamp`. Ne jamais supprimer une métrique entière sans avoir vérifié qui l'utilise. Le filtre ne supprime rien de ce qui est déjà stocké.
- Surveiller : `topk(10, count by(__name__)({__name__!=""}))`. Agréger par deployment ou service plutôt que par pod.
- Voisin bruyant : latence qui se dégrade sans nouvelle version ni hausse de trafic → regarder les autres pods du **même nœud**.
- Protections : **LimitRange** (valeurs par défaut posées à l'admission, traite la cause), puis ResourceQuota, puis PriorityClass. Un PDB ne protège pas d'une éviction pour cause de pression sur le nœud.

## 6. Logs
- Les logs sont la sortie stdout/stderr, écrite dans `/var/log/pods` et lue par un collecteur en DaemonSet (Grafana Alloy, Fluent Bit, Vector).
- **Promtail est en fin de vie depuis le 2/03/2026** : migrer vers Alloy, qui fournit un convertisseur de configuration.
- Format JSON ; ajouter namespace, pod et container à la collecte ; pas de niveau debug en production ; rétention de 7 à 30 jours.
- Logs du control plane : `kubectl logs -n kube-system` ou journald. Sur un cluster managé, il faut souvent passer par l'export du fournisseur.
