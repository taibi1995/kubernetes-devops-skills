# Niveau 2 : nœud NotReady ou sous pression

## Ce que signifie NotReady

Le kubelet renouvelle le Lease de son nœud toutes les **10 s** (le heartbeat). Après **50 s** sans signe de vie (`node-monitor-grace-period`), le plan de contrôle passe les conditions du nœud à `Unknown` et lui pose les taints `node.kubernetes.io/unreachable`. Les pods sont évincés après **300 s**, délai fixé par la tolérance `tolerationSeconds` qui est ajoutée automatiquement sur chaque pod. Ce délai peut se régler par workload.

Un pod attaché à ce nœud par un `nodeSelector` n'a nulle part où aller : il reste Pending tant que le nœud n'est pas revenu.

## Lire les conditions

```bash
kubectl describe node <n> | grep -A8 Conditions
kubectl events --for node/<n> --types=Warning
kubectl top nodes
kubectl get lease <n> -n kube-node-lease -o jsonpath='{.spec.renewTime}'   # vrai dernier signe de vie
```

| Condition | Valeur anormale | Lecture |
|---|---|---|
| Ready + MemoryPressure + DiskPressure + PIDPressure | **toutes `Unknown`**, message `Kubelet stopped posting node status` | Le kubelet s'est tu : aller **sur le nœud** |
| Ready | `False` | Le kubelet répond mais le nœud n'est pas prêt. Lire le message (souvent le CNI : `container runtime network not ready`) |
| MemoryPressure | True | Mémoire insuffisante, évictions en cours |
| DiskPressure | True | nodefs, imagefs ou inodes pleins |
| PIDPressure | True | Trop de processus |
| NetworkUnavailable | True | Le plugin CNI ne fonctionne pas |

Pièges de lecture :
- `LastHeartbeatTime` n'est mis à jour qu'en cas de changement, ou toutes les 5 min : il peut être ancien sur un nœud sain. Le vrai signe de vie est le `renewTime` du Lease.
- `NetworkUnavailable` est posé par le CNI, pas par le kubelet. Sa valeur reste figée quand le kubelet meurt, elle ne dit donc rien de la panne.

## Sur le nœud : le service tient-il, puis que dit son journal ?

```bash
ssh <nœud>
sudo systemctl status kubelet
sudo journalctl -u kubelet --no-pager -n 30
```

- `Active: activating (auto-restart)` ou `failed` : le kubelet démarre puis plante en boucle. **La première ligne d'erreur du journal donne la cause.** Les lignes systemd qui suivent (`Main process exited`, `Scheduled restart job`) ne font que constater le plantage.
- `Active: inactive (dead)` : le service est arrêté. Vérifie aussi `systemctl is-enabled kubelet`.
- `Active: active (running)` alors que le nœud est NotReady : lis le journal pour chercher un problème d'API, de certificat ou de réseau.

**Ne redémarre pas le service avant d'avoir lu le journal.**

| Message (journal du kubelet ou describe node) | Cause | Correctif |
|---|---|---|
| `failed to load kubelet config file ... cannot unmarshal ...` | `/var/lib/kubelet/config.yaml` invalide (type ou champ) | Corriger **la ligne** indiquée. Ne jamais supprimer le fichier : il contient les réglages écrits par kubeadm. Si une valeur doit être réécrite, la reprendre d'une copie saine plutôt que la deviner. |
| `dial unix /var/run/containerd/containerd.sock: connect: no such file or directory` | containerd est arrêté | Réparer le runtime d'abord : relancer le kubelet ne sert à rien tant que containerd est à l'arrêt |
| `certificate has expired` | Certificat du kubelet expiré | Renouvellement des certificats avec kubeadm |
| `dial tcp <ip>:6443: connect: connection refused` | Mauvaise adresse d'API, ou API à l'arrêt | Vérifier le champ `server` de `/etc/kubernetes/kubelet.conf`, ou passer au niveau 1 |
| `NetworkReady=false reason:NetworkPluginNotReady` | CNI absent ou en panne | Vérifier les pods du plugin réseau (Calico, Cilium, Flannel) |

Le texte exact des messages varie selon les versions : cherche le mot-clé plutôt que la phrase entière.

## Arrêté ou désactivé : deux états distincts

- `systemctl is-active` répond à : le service tourne-t-il maintenant ?
- `systemctl is-enabled` répond à : repartira-t-il au prochain redémarrage ?
- `systemctl start` règle seulement le premier état. **`systemctl enable --now <service>` règle les deux.** Applique-le au kubelet comme à containerd.

## Nœud à court de ressources

Les seuils d'éviction par défaut sont `memory.available<100Mi`, `nodefs.available<10%` et `imagefs.available<15%`.

```bash
df -h /var/lib/kubelet ; df -i
free -m
sudo crictl rmi --prune          # supprime les images inutilisées sans toucher aux pods actifs (demander confirmation)
```

Après un nettoyage, la condition reste à True pendant environ 5 min (`evictionPressureTransitionPeriod`). Ce délai est normal et ne signifie pas que le nettoyage a échoué.

## Nœud injoignable même en SSH

La cause est probablement matérielle ou réseau : machine virtuelle arrêtée, noyau figé, réseau coupé. Les pods seront replanifiés après le délai de tolérance. Il faut agir sur l'infrastructure (hyperviseur, console du cloud).

## Maintenance (pour mémoire)

`kubectl cordon <n>` → `kubectl drain <n> --ignore-daemonsets` → maintenance → `kubectl uncordon <n>`. Un PodDisruptionBudget peut bloquer le drain, et les pods de remplacement peuvent alors rester Pending faute de place.

## Vérifier que le nœud est revenu pour de bon

```bash
kubectl get nodes                                    # Ready (laisser quelques secondes)
kubectl get deploy -n <ns> <app>                     # READY n/n, AVAILABLE n
kubectl get pods -n <ns> -l <label> -o wide          # sur le bon nœud
ssh <nœud> 'systemctl is-active kubelet && systemctl is-enabled kubelet'   # active + enabled
```
