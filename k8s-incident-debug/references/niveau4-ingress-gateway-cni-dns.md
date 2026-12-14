# Niveau 4 (suite) : CNI, CoreDNS, Ingress, Gateway API, NetworkPolicy

À lire quand les 4 étapes de `niveau4-reseau-service-dns.md` (endpoints, targetPort, DNS, test de bout en
bout) n'ont pas suffi, ou quand le symptôme vient de l'entrée HTTP (404, 503, certificat) ou d'une policy.

## Sommaire
1. Le réseau des pods (CNI)
2. CoreDNS en panne
3. Ingress : lire le code HTTP
4. Gateway API : lire les conditions
5. NetworkPolicy : flux bloqué ou trop ouvert

## 1. Le réseau des pods (CNI)
- Pods bloqués en **`ContainerCreating`** avec `network plugin is not ready: cni plugin not initialized` /
  `failed to setup network for sandbox` : le CNI du nœud est absent ou en panne. Trouver lequel :
  `ls /etc/cni/net.d` sur le nœud et `kubectl -n kube-system get ds` (kindnet, calico-node, cilium…).
  Regarder le pod CNI du nœud concerné (logs, état). Sur kind, supprimer le pod kindnet du nœud le fait
  recréer. Nœud `NotReady` avec `NetworkPluginNotReady` = même cause (niveau 2).
- Pods d'un même nœud se joignent mais pas entre nœuds : routes (`ip route get <ip-pod>` sur le nœud),
  podCIDR du nœud (`kubectl get node -o jsonpath='{.spec.podCIDR}'`), pare-feu entre nœuds (VXLAN/BGP).
- `connection refused` = un hôte répond mais rien n'écoute (mauvais port, app pas démarrée) ;
  `timeout` = paquet perdu (NetworkPolicy, routage, pare-feu). Ce n'est pas la même enquête.
- kube-proxy : `kubectl -n kube-system get ds kube-proxy`, son mode (iptables/ipvs/nftables) dans la
  ConfigMap ; absent ou en échec → les ClusterIP ne routent plus (sauf CNI qui le remplace, ex. Cilium).

## 2. CoreDNS en panne
- Chaîne : pod → `/etc/resolv.conf` (nameserver = ClusterIP du Service `kube-dns`) → pods CoreDNS (label
  `k8s-app=kube-dns`) → plugins du Corefile.
- Arbre : (a) les pods CoreDNS sont-ils Running/Ready ? `kubectl -n kube-system get pods -l
  k8s-app=kube-dns` ; (b) le Service kube-dns a-t-il des endpoints ? (c) logs CoreDNS ; (d) test depuis un pod
  client avec un **FQDN** (`nslookup kubernetes.default.svc.cluster.local`).
- **Faute dans le Corefile** (ConfigMap `coredns`) : les pods déjà lancés gardent l'ancienne configuration,
  les nouveaux partent en CrashLoopBackOff (`plugin/... unknown directive`). Le DNS semble marcher jusqu'au
  prochain redémarrage. Restaurer la ConfigMap depuis une sauvegarde (retirer `resourceVersion` avant
  `replace`), puis `kubectl -n kube-system rollout restart deploy/coredns`. Toujours sauvegarder la
  ConfigMap avant de la modifier.
- `NXDOMAIN` = le nom n'existe pas (faute, mauvais namespace, Service absent) ; `SERVFAIL` = le serveur n'a
  pas pu répondre (forward en panne, boucle). Le `nslookup` de busybox n'applique pas la liste `search` :
  un nom court en NXDOMAIN avec busybox ne prouve rien, tester le FQDN.
- Pod en `hostNetwork` qui ne résout pas les Services : `dnsPolicy: ClusterFirstWithHostNet` manquant.
  `dnsPolicy: None` sans kube-dns dans `dnsConfig` : plus aucun nom du cluster.
- StatefulSet : pods Ready mais `<pod>.<svc>` en NXDOMAIN → le Service headless nommé par `serviceName`
  n'existe pas (ou n'a pas `clusterIP: None`).
- Lenteur DNS : `ndots:5` multiplie les requêtes pour les noms externes ; métriques CoreDNS sur le port 9153.

## 3. Ingress : lire le code HTTP
D'abord : `kubectl get ingressclass` (une classe ?), `kubectl get ingress -A`, et les **logs du contrôleur**
(`kubectl -n <ns-controleur> logs deploy/<controleur>`) : les erreurs de configuration d'un Ingress n'y sont
pas dans ses events.
| Réponse | Signification | Cause probable |
|---|---|---|
| Aucune réponse / curl (7) | rien n'écoute sur ce port du poste | mauvais port (kind : 8080 mappé, pas 80), contrôleur absent |
| curl (56) / connexion reset | port relié mais pas de contrôleur derrière | pod du contrôleur absent/hors du nœud mappé |
| 404 texte brut (court) | 404 **du contrôleur** : aucune règle ne correspond | hôte (`-H 'Host: …'`), chemin, `ingressClassName` faux ou absent |
| 404 HTML de l'application | la règle marche, l'app ne sert pas ce chemin | le chemin est transmis tel quel au backend |
| 503 `no available server` | règle trouvée, Service sans endpoint prêt | selector, readiness (retour niveau 4 étape 1) |
| 200 mais mauvais certificat (`TRAEFIK DEFAULT CERT`, `Fake Certificate`) | Secret TLS introuvable | Secret pas dans le namespace de l'Ingress, mauvais nom ; log `secret ... does not exist` |
| comportement attendu absent (redirection, réécriture) | annotation ignorée | annotation d'un autre contrôleur (`nginx.ingress.kubernetes.io/*` sous Traefik) |
- **ADDRESS renseignée ne prouve rien** : un Ingress avec une classe fausse garde son ADDRESS et n'a aucun
  event. Seule une vraie requête prouve qu'il est servi.
- Tester sans DNS : `curl -H 'Host: app.exemple' http://<ip>:<port>/chemin` ou `--resolve`.
- Vérifier le certificat servi : `openssl s_client -connect <ip>:443 -servername <hôte> </dev/null |
  openssl x509 -noout -subject -dates`.
- ingress-nginx est archivé depuis le 24/03/2026 : ne pas le recommander pour un nouveau cluster.

## 4. Gateway API : lire les conditions
- `the server doesn't have a resource type "gatewayclass"` → CRD Gateway API non installées.
- GatewayClass `ACCEPTED Unknown` (`Waiting for controller`) → aucun contrôleur ne porte ce controllerName.
- Gateway non `Programmed` → le port du listener ne correspond à aucun point d'entrée du contrôleur.
  ADDRESS vide n'est pas forcément une panne (Traefik).
- HTTPRoute (l'état n'est PAS dans `kubectl get`) :
  `kubectl get httproute X -o jsonpath='{range .status.parents[*].conditions[*]}{.type}={.status} ({.reason}) {.message}{"\n"}{end}'`
  - `observedGeneration` < `metadata.generation` → **statut périmé**, il décrit l'ancienne version.
  - `Accepted=False NotAllowedByListeners` → route d'un autre namespace, listener en `from: Same`.
  - `ResolvedRefs=False BackendNotFound` → Service absent → **HTTP 500** corps vide.
  - `ResolvedRefs=False RefNotPermitted` → backend d'un autre namespace sans ReferenceGrant (à créer dans le
    namespace **cible**).
- Codes : 404 = aucune règle ; 503 = Service sans pod ; 500 = backend introuvable ou non autorisé.

## 5. NetworkPolicy : flux bloqué ou trop ouvert
1. `kubectl -n <ns> get netpol` ; 2. `describe netpol` : PodSelector, `Allowing ingress/egress traffic` ;
3. `get pods --show-labels` dans les DEUX namespaces ; 4. test réel des deux côtés (egress de la source ET
ingress de la destination).
| Symptôme | Cause probable |
|---|---|
| `download timed out` vers un pod isolé | aucune règle ingress n'autorise la source |
| `bad address` / `no servers could be reached` (~20 s) | egress fermé sans exception DNS (UDP+TCP 53 vers kube-dns) |
| tout est refusé alors que la règle semble juste | `port` du Service écrit au lieu du port du conteneur — aucun message |
| un pod d'un autre namespace passe | namespaceSelector et podSelector sur deux tirets (OU) |
| un pod qui devrait être refusé passe | une autre policy l'autorise (union), ou CNI qui n'applique pas les policies (Flannel seul) |
| le pod de debug passe toujours | `kubectl run` sans les labels de l'app, ou test dans les premières secondes → `kubectl debug` sur le vrai pod |
- Un refus se manifeste souvent par un **timeout**, pas un refus de connexion (dépend du CNI).
- Corriger en ajoutant une autorisation, jamais en supprimant la policy de refus par défaut.
