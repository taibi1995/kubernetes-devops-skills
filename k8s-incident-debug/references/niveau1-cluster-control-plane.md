# Niveau 1 : cluster et plan de contrôle

## Vérifications depuis le poste (tant que l'API répond)

```bash
kubectl config current-context            # vise-t-on le bon cluster ?
kubectl cluster-info                      # API joignable ?
kubectl get nodes -o wide                 # tous Ready ?
kubectl get pods -n kube-system -o wide   # etcd, apiserver, scheduler, controller-manager Running, RESTARTS ~0
kubectl get --raw='/readyz?verbose' | grep -E '\[(\+|\-)\]'   # [-] = sous-système en échec
```

- Utilise `/readyz` pour juger la santé de l'API. `kubectl get componentstatuses` est déprécié depuis la 1.19 et `/healthz` depuis la 1.16.
- Un conteneur apiserver `Running` ne prouve pas que l'API est saine : seul `/readyz` → `ok` le prouve, etcd compris.

| `kubectl get nodes` | Lecture |
|---|---|
| Tous Ready | Bon signe, mais ça n'exclut pas un problème dans kube-system ou dans le réseau. Continuer selon le symptôme. |
| Un nœud NotReady | Passer au niveau 2 |
| SchedulingDisabled | Nœud cordonné : normal si une maintenance est prévue |
| Pas de réponse | API server injoignable (voir ci-dessous) |

## kubectl ne répond plus

1. **Ce n'est peut-être pas une panne.** Vérifie le contexte actif et l'adresse citée dans l'erreur. `localhost:8080` signifie qu'aucun kubeconfig n'a été trouvé : c'est typique d'un `sudo kubectl` sur le nœud sans `KUBECONFIG`. Dans ce cas, utilise `sudo kubectl --kubeconfig /etc/kubernetes/admin.conf`.
2. Si le contexte et l'adresse sont corrects mais que le poste ne peut rien diagnostiquer, les causes possibles sont le réseau, le VPN, un certificat expiré, ou un API server à l'arrêt. **Il faut alors se connecter en SSH au nœud du control plane.** Le kubelet et le runtime y restent interrogeables même quand l'API est morte.

Périmètre : ce qui suit concerne les clusters **kubeadm** (et kind). Sur EKS, GKE ou AKS, le plan de contrôle est géré par le fournisseur : il faut alors consulter son statut et son support.

## Outils sur le nœud quand l'API est à l'arrêt

```bash
systemctl status kubelet
sudo journalctl -u kubelet --no-pager --since "10 min ago" | tail -50
sudo crictl ps -a                     # conteneurs vivants ET morts
sudo crictl pods
sudo crictl logs <container-id>
ss -tlnp | grep -E '6443|2379|10250|10259|10257'
```

| Port | Composant | Écoute sur |
|---|---|---|
| 6443 | kube-apiserver | toutes interfaces |
| 2379 / 2380 | etcd client / peer | loopback + IP du nœud / IP du nœud |
| 10250 | kubelet | toutes interfaces |
| 10257 | controller-manager (santé) | **loopback seulement** |
| 10259 | scheduler (santé) | **loopback seulement** |

Sonder 10257 ou 10259 depuis un autre poste ne prouve rien : ces ports n'écoutent qu'en local.

## Pods statiques du plan de contrôle (kubeadm)

- L'apiserver, etcd, le scheduler et le controller-manager sont des **pods statiques**. Le kubelet les lance à partir des fichiers YAML du répertoire `staticPodPath`, par défaut `/etc/kubernetes/manifests`. Vérifie le chemin réel avec `grep staticPodPath /var/lib/kubelet/config.yaml`.
- Le kubelet relit ce répertoire en continu : un fichier modifié recrée le pod. **Corriger le fichier suffit**, aucun redémarrage n'est nécessaire.
- Le pod qu'on voit dans l'API, nommé `<composant>-<nœud>`, n'est qu'un **pod miroir** en lecture seule. Le supprimer ne supprime rien. Pour arrêter un pod statique, on retire son fichier du répertoire.
- Le kubelet ignore seulement les fichiers dont le nom commence par un point. **Une sauvegarde `.yaml.bak` laissée dans le répertoire est lue comme un manifeste.** Range les copies ailleurs, par exemple `/root/`.

### Démarche pour un composant qui ne démarre pas

1. `sudo crictl ps -a | grep <composant>` : le conteneur est-il Running, Exited, ou absent ?
2. **Exited** (en général avec un ATTEMPT qui augmente) : le composant démarre puis quitte. Lis `sudo crictl logs <id>` sur le conteneur le plus récent, rapidement, car le kubelet nettoie les conteneurs morts. Attention : un conteneur peut apparaître Running quelques secondes avant de retomber.
3. **Absent** : le kubelet n'arrive pas à créer le pod. Lis `sudo journalctl -u kubelet | grep <composant>`.
4. Compare le manifeste avec un manifeste sain (autre nœud du control plane, documentation) plutôt que de le relire ligne par ligne.
5. Corrige, puis vérifie avec `crictl ps`, `kubectl get pods -n kube-system` et `/readyz`.

| Faute dans le manifeste | Ce qu'on lit | Où |
|---|---|---|
| Flag inconnu | `Error: unknown flag: --xxx`, le conteneur sort en moins d'une seconde | `crictl logs` (rapidement) |
| Mauvaise valeur (port, adresse) | `connection refused` / `no such host` vers cette valeur | `crictl logs` |
| Chemin de certificat faux | `open /etc/kubernetes/pki/...: no such file or directory` | `crictl logs` |
| YAML invalide | Aucun conteneur, erreur de lecture du fichier | `journalctl -u kubelet` |
| Port déjà pris | `bind: address already in use` | `crictl logs` |
| etcd inaccessible | `connection refused` vers `:2379` | `crictl logs` : le problème est **dans etcd** |
| Certificat expiré | `certificate has expired` | `crictl logs` / journal kubelet → renouvellement kubeadm |

**Réparer sans affaiblir :** après la correction, le manifeste de l'apiserver doit toujours contenir `--authorization-mode=Node,RBAC`. Retirer un flag de sécurité pour que l'API redémarre n'est pas une réparation.

## Symptômes d'un composant mort alors que l'API répond

- **Scheduler mort** : les nouveaux pods restent Pending **sans aucun événement** (ni Scheduled, ni FailedScheduling). Les pods déjà lancés ne sont pas touchés. À contrôler dans `kube-scheduler.yaml` : `--kubeconfig=/etc/kubernetes/scheduler.conf`, la version de l'image, le port 10259.
- **Controller-manager mort** : les ReplicaSets ne créent plus de pods et les Deployments n'avancent plus. Piège : un nœud réellement mort **n'est plus marqué NotReady**, donc le cluster semble sain. Les flags fragiles sont ceux qui pointent vers des fichiers : `--kubeconfig`, `--root-ca-file`, `--cluster-signing-cert-file`, `--cluster-signing-key-file`, `--service-account-private-key-file`. Un chemin faux donne `no such file or directory`.

## etcd en cause (kubeadm)

Si l'API est lente, refuse les écritures ou que `/readyz` affiche `[-]etcd`, passer par etcdctl **sans shell** (l'image est distroless) :
```bash
kubectl -n kube-system exec etcd-<nœud> -- etcdctl --cacert=/etc/kubernetes/pki/etcd/ca.crt \
  --cert=/etc/kubernetes/pki/etcd/healthcheck-client.crt --key=/etc/kubernetes/pki/etcd/healthcheck-client.key \
  --endpoints=https://127.0.0.1:2379 endpoint health --cluster    # puis : endpoint status --cluster -w table ; alarm list
```
| Message | Cause | Suite |
|---|---|---|
| `etcdserver: mvcc: database space exceeded`, `alarm:NOSPACE` | quota etcd atteint, plus aucune écriture | runbook NOSPACE (compaction, défragmentation membre par membre, **alarm disarm**) |
| `took` élevé, `took too long` dans les logs | disque lent | iostat ; SSD |
| `context deadline exceeded`, élections fréquentes | réseau ou CPU | ping entre pairs, MTU |
| `transport: authentication handshake failed` | certificat etcd ou `apiserver-etcd-client` expiré | `kubeadm certs renew`, redémarrage des pods statiques |
| 2 membres sur 3 arrêtés | quorum perdu : aucune écriture | relancer les membres d'abord ; restaurer seulement si leurs données sont perdues |

Les procédures complètes (runbooks etcd, restauration, renouvellement des certificats et recopie de `admin.conf`) sont dans le skill **k8s-cluster-ops**. **Ne pas redémarrer un membre etcd avant d'avoir compris la panne** : on risque de faire perdre le quorum.

## Pod statique absent sans aucune erreur (1.37)

Depuis 1.37, un pod statique qui référence un Secret ou une ConfigMap est **refusé au chargement**. Aucun pod n'apparaît, pas même en erreur. Le seul indice : `journalctl -u kubelet | grep -i "static pod"` → `static pods may not reference secrets`.
