# Certificats du cluster (PKI kubeadm) et accès humains

## Sommaire
1. Qui signe quoi
2. Lire les échéances
3. Renouveler et faire recharger
4. Certificat expiré : reprendre la main
5. Donner un accès à une personne (CSR + RBAC)

## 1. Qui signe quoi (`/etc/kubernetes/pki`)
| Autorité (10 ans) | Signe |
|---|---|
| `ca` | certificat de service de l'apiserver, `apiserver-kubelet-client`, certificats clients des composants (admin, controller-manager, scheduler, kubelet) et des humains |
| `etcd-ca` | `etcd/server`, `etcd/peer`, `etcd/healthcheck-client`, `apiserver-etcd-client` |
| `front-proxy-ca` | `front-proxy-client` (API agrégées, par exemple metrics-server) |
- `sa.key` et `sa.pub` signent les jetons des ServiceAccounts. Ce sont des clés, pas des certificats : `check-expiration` ne les liste pas.
- **`ca.key` est le secret le plus sensible du nœud** : avec elle, on peut signer n'importe quelle identité. Elle ne doit jamais quitter le nœud.
- Les certificats clients des composants sont intégrés dans `admin.conf`, `controller-manager.conf` et `scheduler.conf` (champ `client-certificate-data`, encodé en base64).

## 2. Lire les échéances
```bash
sudo kubeadm certs check-expiration          # composants (1 an) + autorités (10 ans)
sudo openssl x509 -in /etc/kubernetes/pki/apiserver.crt -noout -subject -issuer -serial -dates -ext subjectAltName
sudo grep client-certificate-data /etc/kubernetes/admin.conf | awk '{print $2}' | base64 -d | openssl x509 -noout -subject -enddate
```
- Règle : **renouveler quand il reste moins de 30 jours** (colonne RESIDUAL TIME). Faire cet audit chaque mois.
- `EXTERNALLY MANAGED = yes` : kubeadm ne renouvelle pas ce certificat.
- Le **numéro de série** change à chaque renouvellement : c'est la preuve qu'un certificat a bien été remplacé.
- `subjectAltName` : un client qui joint l'API par un nom absent de cette liste refuse la connexion.
- `kubeadm upgrade` renouvelle aussi les certificats, sauf avec `--certificate-renewal=false`. Un cluster mis à jour au moins une fois par an ne voit donc pas ses certificats expirer.
- Le kubelet fait tourner **tout seul** son certificat client : inutile de le surveiller.
- Depuis un poste, la date du certificat servi par l'apiserver se lit avec `openssl s_client` (fait par `scripts/bulletin_sante.sh`).

## 3. Renouveler et faire recharger (avec l'accord de l'utilisateur, à prévoir dans une fenêtre de maintenance)
1. Lancer `sudo kubeadm certs renew all` **sur chaque control plane**. La commande renouvelle 11 certificats, mais pas les autorités.
2. Redémarrer les 4 pods statiques **un par un**, dans l'ordre etcd → kube-apiserver → kube-controller-manager → kube-scheduler. Pour chacun :
   ```bash
   sudo mkdir -p /etc/kubernetes/manifests-pause
   sudo mv /etc/kubernetes/manifests/etcd.yaml /etc/kubernetes/manifests-pause/
   sudo crictl ps --name '^etcd$'        # répéter jusqu'à ne voir que l'en-tête
   sudo mv /etc/kubernetes/manifests-pause/etcd.yaml /etc/kubernetes/manifests/
   sudo crictl ps --name '^etcd$'        # Running
   ```
   `kubectl delete pod` ne redémarre **pas** un pod statique : il ne supprime que le pod miroir.

   Prévoir une coupure de l'API d'environ 40 s au total. L'apiserver et etcd rechargent seuls leur certificat de service, mais ce n'est pas garanti pour les certificats clients : on suit donc la consigne de kubeadm et on redémarre les 4 pods.
3. `sudo rmdir /etc/kubernetes/manifests-pause`, puis `kubectl get --raw /readyz` doit répondre `ok`.
4. **Recopier `admin.conf`** : `sudo cp /etc/kubernetes/admin.conf ~/.kube/config && sudo chown $(id -u):$(id -g) ~/.kube/config`. C'est l'oubli le plus fréquent : sans cette copie, kubectl continue d'échouer.
5. Relancer `kubeadm certs check-expiration` : chaque certificat renouvelé doit de nouveau afficher environ 1 an de validité.

Renouvellement ciblé, par exemple pour etcd : `kubeadm certs renew etcd-server`, `etcd-peer` et `apiserver-etcd-client`, puis les redémarrages correspondants.

## 4. Certificat expiré : reprendre la main
- Symptômes :
  - `certificate has expired` dans kubectl, si c'est le kubeconfig qui a expiré ;
  - le même message dans `crictl logs` ou `journalctl -u kubelet`, si c'est un certificat entre composants ;
  - `transport: authentication handshake failed` vers etcd.
- La reprise se fait **depuis le nœud du control plane**, car kubectl ne marche plus. Appliquer la section 3. En attendant la copie, utiliser `sudo kubectl --kubeconfig /etc/kubernetes/admin.conf`.
- Les autorités (10 ans) ne se renouvellent pas avec `kubeadm certs renew`. Leur remplacement est une opération à part, à préparer longtemps à l'avance.

## 5. Accès d'une personne : CSR + RBAC
Kubernetes n'a pas d'objet User. Une personne est reconnue par le **CN** de son certificat client signé par `ca`, et son groupe par le champ **O**.
1. La personne génère sa clé et sa demande. **La clé reste chez elle** :
   `openssl genrsa -out alice.key 2048 && openssl req -new -key alice.key -subj "/CN=alice/O=equipe-web" -out alice.csr`.
2. L'administrateur dépose une CertificateSigningRequest (`certificates.k8s.io/v1`) :
   - `request: $(base64 -w0 < alice.csr)` ;
   - `signerName: kubernetes.io/kube-apiserver-client` ;
   - `usages: [client auth]`.
3. Puis l'approuve et récupère le certificat :
   `kubectl certificate approve alice` puis `kubectl get csr alice -o jsonpath='{.status.certificate}' | base64 -d > alice.crt`.
   La demande passe de `Pending` à `Approved,Issued`.
4. Construire le kubeconfig avec `kubectl config set-cluster` (`--certificate-authority=ca.crt --embed-certs`), `set-credentials` et `set-context`.
5. Donner les droits **minimaux** :
   `kubectl create rolebinding alice-lecture --clusterrole=view --user=alice -n equipe-web`.
   Le ClusterRole `view` ne donne pas accès aux Secrets. Lier plutôt le groupe (`--group`) que chaque personne.
6. Vérifier sous son identité :
   - `kubectl --kubeconfig alice.kubeconfig auth whoami` ;
   - `auth can-i list pods -n equipe-web` doit répondre yes ;
   - `get secrets`, `delete pods`, un autre namespace : la réponse doit être no.
- Ne jamais signer à la main avec `ca.key` : il faudrait sortir la clé du nœud.
- **Un certificat client ne se révoque pas.** Il reste valable jusqu'à son échéance, même volé. Pour retirer l'accès, supprimer le RoleBinding : la personne s'authentifie encore, mais ne peut plus rien faire. Noter l'échéance de chaque certificat délivré.
