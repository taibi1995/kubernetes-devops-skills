# etcd : santé, maintenance, incidents

Les commandes ci-dessous supposent le cas kubeadm et kind (etcd en pod statique, certificats dans `/etc/kubernetes/pki/etcd`). Sur un cluster managé, etcd n'est pas accessible : il faut passer par le fournisseur.

## Sommaire
1. Ce qu'il faut savoir avant de toucher à etcd
2. Accéder à etcdctl
3. Contrôle en 2 minutes (sans effet de bord)
4. Diagnostic : API lente, timeouts, leader instable
5. Maintenance : compaction, défragmentation, quota
6. Runbooks d'incident
7. Supervision

## 1. Ce qu'il faut savoir
- etcd est la **seule mémoire** du cluster : l'API server n'a pas d'état propre.
  - etcd lent → API lente.
  - etcd arrêté ou sans quorum → **aucune écriture possible**, mais les pods déjà en marche continuent de tourner, car c'est le kubelet qui les maintient.
- **Quorum** = majorité des membres. 1 membre ne tolère aucune panne, 3 en tolèrent 1, 5 en tolèrent 2.
  - Un nombre pair n'apporte rien. Au-delà de 5 membres, chaque écriture ralentit.
  - Trois membres protègent contre la panne d'**une machine**, pas contre un disque lent, un réseau instable ou un quota plein : ces causes touchent tous les membres à la fois. D'où l'exigence de SSD et d'un réseau à faible latence.
- Chaque modification crée une révision (MVCC).
  - La **compaction** supprime l'ancien historique. L'apiserver la déclenche déjà toutes les 5 min.
  - La **défragmentation** rend l'espace au disque. **C'est à l'administrateur de la faire**, sans quoi le fichier garde sa taille maximale.
- **Quota** de 2 Gio par défaut (`--quota-backend-bytes`). Une fois atteint, l'**alarme NOSPACE** se déclenche : seules la lecture et la suppression restent possibles, le cluster est bloqué.
- Topologie *stacked* (kubeadm, RKE2) : un membre par control plane, donc perdre un control plane, c'est perdre un membre. k3s utilise SQLite par défaut.
- Quiconque accède à etcd lit tout le cluster, Secrets compris. Toujours en mTLS (2379 pour les clients, 2380 entre pairs). **Ne jamais écrire dans etcd à la main.** Lire des clés (`get /registry/...`) contourne le RBAC et l'audit : à réserver au debug.

## 2. Accéder à etcdctl
L'image etcd est **distroless** : elle n'a pas de `sh`, donc pas de `sh -c` ni de variables d'environnement. On passe les flags directement :
```bash
kubectl -n kube-system exec etcd-<noeud> -- etcdctl \
  --cacert=/etc/kubernetes/pki/etcd/ca.crt \
  --cert=/etc/kubernetes/pki/etcd/healthcheck-client.crt \
  --key=/etc/kubernetes/pki/etcd/healthcheck-client.key \
  --endpoints=https://127.0.0.1:2379 <commande>
```
- Le certificat `server.crt` fonctionne aussi comme certificat client.
- Ne pas ajouter `ETCDCTL_API=3` : c'est inutile depuis la 3.4, et en 3.7 cela provoque l'avertissement `unrecognized environment variable`.
- Sur le nœud, installer etcdctl et etcdutl de la **même version** que le cluster, depuis l'archive officielle, en vérifiant `sha256sum -c` avec SHA256SUMS.
- `etcdctl` parle au serveur en marche. `etcdutl` travaille sur les fichiers, hors ligne (status et restauration de snapshot, défragmentation hors ligne).

## 3. Contrôle en 2 minutes (lecture seule, sans risque en production)
1. `endpoint health --cluster` : tous les membres doivent être `healthy`. Ce test soumet une vraie proposition Raft ; noter le temps `took`.
2. `endpoint status --cluster -w table` :
   - un seul `IS LEADER=true` ;
   - `RAFT INDEX` et `RAFT APPLIED INDEX` identiques partout ;
   - `DB SIZE` comparable d'un membre à l'autre et loin du `QUOTA` ;
   - `ERRORS` vide ;
   - `PERCENTAGE NOT IN USE` = ce que rendrait une défragmentation.
3. `alarm list` : la sortie doit être vide.
4. `member list -w table` : composition **déclarée**. Un membre peut y figurer tout en étant injoignable ; c'est l'écart avec `endpoint status` qui révèle la panne.

Un membre arrêté sur trois : les écritures passent encore, mais `endpoint status --cluster` sort en code 1 (`context deadline exceeded`).

**Avant de redémarrer un membre, comprendre la panne.** Un redémarrage hâtif peut faire perdre le quorum.

## 4. Diagnostic
| Symptôme côté Kubernetes | Hypothèse etcd | Vérification | Action |
|---|---|---|---|
| Écritures refusées, pods Pending, `etcdserver: mvcc: database space exceeded` | alarme NOSPACE (**à traiter en premier**) | `alarm list` | runbook NOSPACE |
| kubectl lent | disque lent ou surcharge | `took` élevé dans `endpoint health` ; `iostat -x 1 5` | SSD/NVMe, réduire la charge |
| `context deadline exceeded` | réseau entre l'apiserver et etcd, ou entre membres | logs `took too long` / `slow` ; `ping` entre pairs, MTU | corriger le réseau |
| API qui répond par à-coups | élections fréquentes | `kubectl logs etcd-x \| grep -c "elected leader"` (à rapporter à l'âge du pod) | latence réseau, CPU, disque |
| `transport: authentication handshake failed` | certificat etcd ou `apiserver-etcd-client` expiré | `openssl x509 -noout -dates` | voir certificats-pki-acces.md |

Filtre de logs utile : `kubectl -n kube-system logs etcd-x --tail=200 | grep -E "took too long|compact|alarm|elected leader"`.

## 5. Maintenance
- **Compaction** manuelle (rarement nécessaire sous Kubernetes) :
  ```bash
  REV=$(etcdctl … endpoint status -w json | grep -o '"revision":[0-9]*' | head -1 | cut -d: -f2)
  etcdctl … compact $REV
  ```
  Elle est irréversible et coupe les watches plus anciens (les contrôleurs se resynchronisent seuls).
- **Défragmentation** : `etcdctl defrag --endpoints=https://<IP>:2379`, **un membre à la fois**.
  - Ordre : les followers d'abord, avec `endpoint health` entre chaque, **le leader en dernier**. Ne jamais lancer sur tout le cluster d'un coup.
  - Elle bloque les écritures du membre pendant quelques secondes.
  - Ne la faire que si `PERCENTAGE NOT IN USE` atteint plusieurs dizaines de %. En dessous de quelques %, elle ne rapporte rien.
  - Hors ligne : `etcdutl defrag --data-dir /var/lib/etcd`, etcd arrêté.
  - Une défragmentation agit membre par membre : tant que tous les membres n'ont pas été traités, les tailles restent déséquilibrées.

## 6. Runbooks d'incident
**Alarme NOSPACE.** Le cluster refuse toute écriture tant que l'alarme est armée, et elle **ne se lève pas toute seule**.
1. `alarm list` → `alarm:NOSPACE`.
2. Compaction jusqu'à la révision courante (voir section 5).
3. Défragmentation de chaque membre, followers d'abord, leader en dernier.
4. `alarm disarm`. **Étape obligatoire**, même une fois l'espace libéré.
5. `alarm list` doit être vide et `DB SIZE` doit avoir diminué.
6. Chercher la cause de la croissance : un contrôleur qui écrit en boucle, beaucoup d'Events, de très gros objets. Seulement après, et si c'est justifié, relever `--quota-backend-bytes` (8 Gio est le maximum conseillé par etcd).

**Perte de quorum** (2 membres sur 3 arrêtés).
- `member list` pour identifier les membres arrêtés.
- Les relancer d'abord (machine, disque, réseau). Si leurs données sont intactes, le quorum revient **sans restauration**.
- Seulement si les données sont perdues : restaurer depuis un snapshot (voir sauvegarde-restauration.md).

**etcd lent.** Relever `took` par membre, lire les logs `slow` / `took too long`, mesurer le disque (`iostat -x 1`) et le réseau (`ping` vers les pairs), puis corriger la couche en cause.

## 7. Supervision (seuils de départ, à ajuster après 7 à 30 jours d'observation)
| Métrique | Alerte |
|---|---|
| `etcd_server_has_leader` | `== 0` pendant 1 min → critique |
| `etcd_server_leader_changes_seen_total` | plus de 3 par heure |
| `etcd_disk_backend_commit_duration_seconds` | p99 > 25 ms (`histogram_quantile(0.99, rate(..._bucket[5m]))`) |
| `etcd_network_peer_round_trip_time_seconds` | p99 > 50 ms |
| `etcd_mvcc_db_total_size_in_bytes / etcd_server_quota_backend_bytes` | > 0,8 = warning, > 0,95 = critique |
| `etcd_server_proposals_failed_total` | augmente → enquêter |

Checklist avant la production :
- sauvegarde automatisée **et restauration testée** ;
- alertes sur le leader, la latence et l'espace disque ;
- SSD et réseau stable ;
- mTLS pour les clients et les pairs ;
- quota surveillé ;
- défragmentation planifiée ;
- runbooks accessibles **en dehors du cluster**.
