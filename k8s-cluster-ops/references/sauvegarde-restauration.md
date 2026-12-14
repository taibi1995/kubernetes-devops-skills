# Sauvegarder et restaurer un cluster

## Sommaire
1. Ce qu'il faut protéger
2. Snapshot etcd : prendre et vérifier
3. Restaurer etcd (kubeadm, un seul control plane)
4. Prouver que la restauration a eu lieu
5. Les objets d'un namespace : pourquoi l'export kubectl ne suffit pas
6. Volumes et stratégie

## 1. Ce qu'il faut protéger
| Élément | Outil | Remarque |
|---|---|---|
| État du cluster (etcd) | snapshot etcdctl | contient tous les objets, **Secrets compris** ; aucune donnée de volume |
| Manifestes | Git (GitOps) | la source de vérité, à redéployer |
| Données des PV | outil de stockage, snapshots CSI, Velero, Kasten | **restaurer etcd seul ramène des applications vides** |
| Configurations (ConfigMap, Secret) | etcd, Git (Secrets chiffrés) | sans elles, l'application ne démarre pas |

Deux questions fixent la stratégie : combien de temps peut-on rester sans le cluster, et quelle quantité de données peut-on perdre ?

## 2. Snapshot etcd
Lire les paramètres dans le manifeste plutôt que de mémoire :
```bash
sudo grep -E -- '--(data-dir|name|initial-cluster|initial-advertise-peer-urls|listen-client-urls|cert-file|key-file|trusted-ca-file)=' /etc/kubernetes/manifests/etcd.yaml
sudo grep -B1 -A2 hostPath /etc/kubernetes/manifests/etcd.yaml      # dossier des données sur le nœud
```
Prendre le snapshot :
```bash
sudo install -d -m 0700 /var/backups/etcd
sudo etcdctl --endpoints=https://127.0.0.1:2379 --cacert=… --cert=… --key=… \
  snapshot save /var/backups/etcd/etcd-$(date +%Y%m%d-%H%M%S).db
sudo etcdutl snapshot status /var/backups/etcd/<fichier>.db -w table   # TOTAL KEYS > 0
```
- Le fichier est d'abord écrit en `.part`. Un `.part` qui traîne signale une sauvegarde interrompue : ce n'est **pas** une sauvegarde valide.
- **Vérifier avec `etcdutl`, jamais avec `etcdctl`.** `etcdctl snapshot status` et `etcdctl snapshot restore` ont été retirés en 3.6 : la commande affiche l'aide et **sort en 0**. Un script qui s'y fie croit avoir vérifié ou restauré alors qu'il n'a rien fait.
- Le fichier contient les Secrets : permissions 0600 et dossier 0700. Le copier **chiffré, hors du nœud**. Un snapshot resté sur le nœud disparaît avec lui.
- Le snapshot se prend sur un seul membre, sans coupure de service.
- Script prêt à planifier : `assets/etcd-backup.sh`.

## 3. Restaurer etcd
C'est une opération de **dernier recours**. Tout ce qui a été écrit après le snapshot est perdu. La répéter d'abord sur un cluster de test, et demander l'accord explicite de l'utilisateur.

0. **Prendre une sauvegarde fraîche de l'état actuel**, dans un autre fichier. On ne restaure jamais sans avoir copié ce qu'on s'apprête à écraser.
1. Sortir les 4 manifestes des pods statiques :
   `sudo mkdir -p /root/manifestes-arretes && sudo sh -c 'mv /etc/kubernetes/manifests/*.yaml /root/manifestes-arretes/'`.
   Le joker doit passer par `sh -c` : avec un simple `sudo mv`, c'est votre shell qui développe le motif, et il ne voit pas les fichiers.
2. Attendre que `sudo crictl ps --name etcd` et `sudo crictl ps --name kube-apiserver` ne listent plus aucun conteneur (environ 30 s ; le kubelet relit le dossier toutes les 20 s). **Ne pas restaurer tant qu'un API server tourne.** kubectl ne répond plus à ce stade : c'est normal, on travaille avec crictl.
3. Restaurer dans un dossier **neuf** :
   ```bash
   sudo etcdutl snapshot restore <snapshot>.db --name <name> \
     --initial-cluster <name>=https://<ip>:2380 --initial-advertise-peer-urls https://<ip>:2380 \
     --data-dir /var/lib/etcd-restaure
   ```
   Les trois options sont obligatoires en pratique. Sans elles, le membre prend l'URL de pair `http://localhost:2380` et un autre identifiant, et les options `--initial-*` sont ignorées ensuite (`server has already been initialized`).
4. Dans la copie d'`etcd.yaml`, modifier **uniquement le `hostPath`** du volume de données (`path: /var/lib/etcd-restaure`). Si on modifie `--data-dir` à la place, etcd démarre **vide**.
5. Remettre les manifestes (`sudo sh -c 'mv /root/manifestes-arretes/*.yaml /etc/kubernetes/manifests/'`), puis `sudo systemctl restart kubelet`.
6. Attendre que `kubectl get --raw /readyz` réponde `ok`, puis vérifier `kubectl get nodes`. Des pods statiques en `0/1 Running` pendant quelques secondes, c'est un redémarrage normal.
7. Une fois la restauration validée, reporter le nouveau dossier dans la ConfigMap `kube-system/kubeadm-config` (`dataDir:`). Sinon, kubeadm régénérera `etcd.yaml` sur l'ancien dossier à la prochaine montée de version. Garder l'ancien `/var/lib/etcd` jusqu'à validation complète.

Avec plusieurs control planes : chaque membre est restauré depuis le **même** snapshot, avec son propre `--name` et ses propres URLs, et `--initial-cluster` liste tous les membres.

Compatibilité : la restauration n'est garantie qu'avec la même version majeure.mineure d'etcd (seul le numéro de patch peut différer). Noter les versions de Kubernetes, d'etcd et des plugins au moment de la sauvegarde.

## 4. Prouver la restauration
- Les objets revenus ont leur **UID d'origine** (un objet recréé à la main aurait un UID neuf) : `kubectl get ns X -o jsonpath='{.metadata.uid}'`.
- Un objet créé **après** le snapshot a disparu (`NotFound`).
- `RAFT TERM` et `RAFT INDEX` sont redevenus très bas : le journal Raft est reparti de zéro.
- L'identifiant du membre **ne change pas** : il ne prouve rien.

## 5. Export kubectl ≠ sauvegarde
`kubectl get all,configmap,secret -n X -o yaml > f.yaml` ne se restaure pas correctement :
- le fichier contient `uid`, `resourceVersion` et `creationTimestamp` → rejoué, il produit `Conflict` (par exemple sur `kube-root-ca.crt`, recréé automatiquement) ;
- il embarque les Pods et ReplicaSets générés → `AlreadyExists`, puis ils sont remplacés par ceux du Deployment ;
- la commande sort en code 1, même si l'application finit par tourner ;
- il ne contient que les types cités : les Roles, ServiceAccounts, NetworkPolicies et CR oubliés ne sont pas sauvegardés, et **aucune donnée de volume** ;
- un Secret exporté est seulement encodé en base64, donc lisible en clair.

En production, il y a deux voies réalistes : **GitOps** (rien à sauvegarder, tout se redéploie) ou **Velero** (nettoie les champs d'identité, respecte l'ordre de restauration, couvre les volumes). L'export kubectl sert uniquement à inspecter un état avant une manipulation risquée.

Ordre d'une restauration objet par objet (celui de Velero) : CRD → namespaces → StorageClass, PV, PVC → RBAC et ServiceAccounts → Secrets et ConfigMaps → Pods, puis le reste → Services. Après une restauration etcd, aucun ordre n'est nécessaire : tous les objets reviennent d'un coup, seules les données des volumes restent à ramener.

## 6. Volumes et stratégie
- Snapshots CSI : vérifier qu'ils existent avec `kubectl get volumesnapshotclass`. Si la ressource est inconnue, les CRD de snapshot ne sont pas installées. Un provisionneur local (local-path) ne fait pas de snapshots.
- Base de données : sauvegarder les volumes sans les objets ne suffit pas, et l'inverse non plus. Un outil applicatif (Velero, Kasten) capture l'ensemble en un seul flux.

| Élément | Recommandation de départ |
|---|---|
| Fréquence etcd | au moins toutes les heures, toutes les 15 min si le cluster est critique |
| Rétention | 7 jours au minimum, 30 recommandés |
| Stockage | hors du cluster (S3, GCS, NFS externe), accès restreint |
| Chiffrement | avant l'envoi (GPG ou équivalent) |
| Test | restauration mensuelle sur un cluster de test |
| Échec | alerte si la sauvegarde échoue ou si TOTAL KEYS vaut 0 |

Contraintes réglementaires (RGPD art. 32 : pouvoir rétablir la disponibilité des données, localisation, durée de conservation) : impliquer le service conformité.

**Une sauvegarde jamais restaurée n'est pas une sauvegarde.**
