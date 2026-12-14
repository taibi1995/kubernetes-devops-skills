# Niveau 3 : ImagePullBackOff, ErrImagePull et cas voisins

`ErrImagePull` est l'échec du pull à l'instant même. `ImagePullBackOff` est l'attente avant la tentative suivante. Les deux alternent. Le pod a déjà un nœud : ce n'est pas un problème de scheduling.

Le kubelet **recopie mot pour mot la réponse du registre** dans les Events : le diagnostic se fait en lisant le message.

## Méthode

```bash
kubectl get pods -A | grep -E 'ImagePull|ErrImage|InvalidImageName'
kubectl describe pod <pod> -n <ns>       # Events → lignes Failed : lire le message EN ENTIER
kubectl get pod <pod> -n <ns> -o jsonpath='{.spec.containers[*].image}{"\n"}{.spec.imagePullSecrets}'
```

## Les 7 causes, classées par message

| # | Message | Cause | Correctif |
|---|---|---|---|
| 1 | `manifest unknown`, `not found` | Tag ou nom faux (faute de frappe, mauvais registre) : **la cause n°1** | Corriger la référence après vérification dans le registre |
| 2 | `pull access denied`, `unauthorized`, `authentication required`, `insufficient_scope` | Registre privé sans identifiants | Créer un Secret `docker-registry` et le référencer dans `imagePullSecrets` |
| 3 | `no basic auth credentials`, `unauthorized` alors qu'un secret existe | Secret absent du namespace, mal référencé, expiré, ou `--docker-server` qui ne correspond pas à l'hôte de l'image | Vérifier le secret dans **le même namespace** et que l'hôte correspond exactement |
| 4 | `dial tcp: i/o timeout`, `no such host` | Registre inaccessible depuis le nœud (DNS, firewall, proxy) | Tester depuis le nœud (voir plus bas). L'authentification n'est jamais atteinte : ce n'est pas un problème d'identifiants. |
| 5 | `toomanyrequests`, `rate limit` | Limite de Docker Hub sur 6 h (100 pulls anonymes par IP, 200 en compte gratuit). Les nœuds derrière une même IP publique partagent la limite. | Authentifier les pulls, mettre un miroir (Harbor, Nexus), utiliser `IfNotPresent` |
| 6 | `manifest unknown` | Tag **supprimé** du registre. Même message que la cause 1 : c'est l'historique de la CI qui permet de trancher. | Republier l'image ou corriger le tag |
| 7 | `no matching manifest for linux/arm64` (ou amd64) | Aucune variante pour l'architecture du nœud (parc mixte) | Construire une image multi-arch, ou contraindre le pod à la bonne architecture |

## Statuts voisins

- **`InvalidImageName`** : la référence est mal formée (espace, `::`). Elle est rejetée avant tout appel au registre, avec l'event `invalid reference format`. C'est une faute de frappe dans le manifeste : inutile de chercher du côté du registre.
- **`ErrImageNeverPull`** : `imagePullPolicy: Never` et l'image n'est pas sur le nœud. Rien n'a été tenté : inutile de vérifier le registre ou le réseau.

## Vérifications

```bash
# Secret présent dans le namespace du pod ?
kubectl get secret -n <ns> --field-selector type=kubernetes.io/dockerconfigjson
# Test depuis le contexte réseau du nœud
kubectl debug node/<n> -it --image=busybox -- sh -c 'nslookup <registre>; wget -q --spider https://<registre>/v2/ && echo OK'
# Sur le nœud
sudo crictl pull <image>
sudo crictl images | grep <image>
```

## Créer le secret de registre proprement

```bash
read -rsp 'Jeton du registre : ' REGISTRY_TOKEN && echo
kubectl create secret docker-registry regcred -n <ns> \
  --docker-server=<hôte exact de l'image> --docker-username=<user> --docker-password="$REGISTRY_TOKEN"
unset REGISTRY_TOKEN
```
- Utilise un jeton d'accès révocable plutôt qu'un mot de passe. `read -s` évite que le jeton apparaisse dans l'historique du shell et dans `ps`.
- `imagePullSecrets` se déclare au niveau du **pod** et couvre aussi les init containers. Kubernetes ne signale **aucune erreur** si le secret référencé n'existe pas : le pull échoue simplement comme sans authentification.
- Pour l'appliquer à tout un namespace : `kubectl patch serviceaccount default -n <ns> -p '{"imagePullSecrets":[{"name":"regcred"}]}'`.
- Un secret appartient à un seul namespace : il faut le créer dans chaque namespace qui en a besoin.

## Cas particuliers

- **Un seul nœud en échec** alors que d'autres réussissent le pull : problème local au nœud (DNS, proxy, disque plein, runtime). Utilise `kubectl debug node/` et `crictl info`.
- **Piège du `:latest`** (ou d'une image sans tag) : les pods existants continuent de tourner grâce au cache du nœud, mais les nouveaux échouent si l'image a disparu ou changé. En prévention, épingler un tag explicite, ou mieux un digest `@sha256:`.
- **Après un upgrade** qui change de runtime, le cache est perdu et tous les pods font un pull en même temps. Pré-télécharger les images avant l'upgrade.
- `imagePullPolicy` est calculée **une seule fois, à la création du pod** : `Always` pour `:latest` ou sans tag, `IfNotPresent` pour un tag explicite.

## Après correction

Le kubelet réessaie tout seul. Pour forcer une tentative immédiate, on supprime le pod et son contrôleur en recrée un : demande confirmation avant. Vérifie que le pod est Running et que l'application répond.
