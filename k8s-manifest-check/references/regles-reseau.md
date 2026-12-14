# Règles réseau : Service, Ingress, Gateway API, NetworkPolicy, DNS

## Sommaire
1. Service
2. Ingress
3. Gateway API
4. NetworkPolicy
5. DNS côté pod

## 1. Service
- `selector` = labels du **template de pod** (pas les labels du Deployment). Aucune correspondance →
  aucun endpoint → `connection refused` sur la ClusterIP, 503 derrière un Ingress. L'API l'accepte sans
  rien dire. Vérifier : `kubectl get endpointslice -l kubernetes.io/service-name=<svc>`.
- `port` = port du Service ; `targetPort` = port du **conteneur** (nombre ou nom de `ports[].name`). Absent,
  targetPort = port. Un targetPort où rien n'écoute → endpoints présents mais connexions refusées.
- Un port nommé dans targetPort doit exister dans le pod, sinon l'endpoint n'a pas de port.
- Plusieurs ports → chacun doit avoir un `name`.
- `type: NodePort` 30000–32767 ; `LoadBalancer` sans fournisseur cloud reste `<pending>`.
- Headless (`clusterIP: None`) : pas d'IP virtuelle, un nom DNS par pod (StatefulSet). `clusterIP` est
  immuable.
- `kubectl get endpoints` est déprécié : utiliser `endpointslice`.

## 2. Ingress
- **Un Ingress sans contrôleur est accepté et n'a aucun effet**, sans avertissement :
  `kubectl get ingressclass` doit lister une classe. Écrire **`ingressClassName`** explicitement.
- `apiVersion: networking.k8s.io/v1` ; **`pathType` obligatoire** (Prefix, Exact, ImplementationSpecific).
- `backend.service.port.number` = **port du Service** (pas le targetPort). Le Service doit exister dans le
  **même namespace** et avoir des endpoints.
- TLS : le Secret `kubernetes.io/tls` doit être **dans le namespace de l'Ingress** (`ns/nom` est refusé par
  l'API). S'il manque, le contrôleur sert son certificat par défaut avec un **200** ; l'erreur n'est que
  dans les logs du contrôleur. Vérifier le sujet du certificat (`openssl s_client`), pas le code HTTP.
- Le bloc `tls` n'interdit pas HTTP : la redirection est un réglage du contrôleur.
- **Annotations propres à un contrôleur** (`nginx.ingress.kubernetes.io/*`, `traefik.ingress...`) :
  ignorées en silence par un autre contrôleur — piège de migration. **ingress-nginx est archivé depuis le
  24/03/2026** (plus de correctifs) : ne pas le choisir pour un nouveau cluster.
- Le chemin est transmis tel quel au backend (`/a/` → l'app doit servir `/a`) ; un 301 sans barre finale
  vient du backend.
- Codes : 404 en texte brut du contrôleur = aucune règle ne correspond (hôte, chemin, classe) ; 404 HTML =
  l'application ; 503 = Service sans endpoint prêt.
- La colonne ADDRESS ne prouve pas que l'Ingress est servi : seule une vraie requête le prouve.
- Un Ingress par application (un Ingress partagé supprimé coupe toutes les équipes).

## 3. Gateway API (gateway.networking.k8s.io/v1)
- Ressources : GatewayClass (controllerName) → Gateway (listeners : port, protocole, `allowedRoutes`) →
  HTTPRoute (`parentRefs`, `hostnames`, `rules[].matches`, `backendRefs`) ; ReferenceGrant pour viser un
  backend d'un autre namespace (créé dans le namespace **cible**).
- CRD absentes : `the server doesn't have a resource type "gatewayclass"` → installer le canal Standard
  avant le contrôleur. Vérifier version/canal via les annotations des CRD.
- Le port d'un listener doit correspondre à un point d'entrée du contrôleur, sinon pas `Programmed`.
- `allowedRoutes.namespaces.from: Same` (défaut) : une route d'un autre namespace → `NotAllowedByListeners`.
- Backend inexistant → `ResolvedRefs=False BackendNotFound` et **HTTP 500** ; autre namespace sans grant →
  `RefNotPermitted`.
- Toujours lire `status.parents[].conditions` et comparer `observedGeneration` à `metadata.generation`
  (statut périmé sinon).
- Avantages sur Ingress : en-têtes, poids (`backendRefs[].weight`), redirection (`RequestRedirect`) sont des
  champs de l'API, pas des annotations.

## 4. NetworkPolicy
- **Le CNI doit les appliquer** (Calico, Cilium, Antrea, kindnet : oui ; Flannel seul : non). Sinon
  l'API accepte et rien n'est filtré.
- Sans policy, tout passe, même entre namespaces. Dès qu'une policy sélectionne un pod pour une direction,
  tout ce qui n'est pas autorisé dans cette direction est refusé. Les règles s'**additionnent** (pas de
  priorité, pas de refus explicite).
- `podSelector` agit dans le namespace de la policy ; `{}` = tous les pods ; un sélecteur qui ne vise rien
  = aucun effet, sans erreur.
- **Toujours écrire `policyTypes`** : ajouter une section egress à une policy `[Ingress]` n'active pas
  l'egress.
- **`ports[].port` = port du CONTENEUR (targetPort), pas celui du Service** — l'erreur bloque tout sans
  aucun message.
- **ET / OU** : `namespaceSelector` et `podSelector` dans **le même élément** (un seul tiret) = ET ; sur
  **deux tirets** = OU (ouvre tout le namespace). Relire l'indentation de chaque `from`/`to`.
- `namespaceSelector` sélectionne des **labels** ; `kubernetes.io/metadata.name: <ns>` est posé
  automatiquement sur chaque namespace.
- **Egress restreint = DNS coupé** (`bad address`, `connection timed out; no servers could be reached`) :
  ouvrir UDP **et** TCP 53 vers `namespaceSelector kubernetes.io/metadata.name: kube-system` +
  `podSelector k8s-app: kube-dns`.
- Source et destination restreintes → l'egress de la source ET l'ingress de la destination doivent
  autoriser le flux.
- `ipBlock` pour l'extérieur du cluster (pas pour les IP de pods) ; exclure `169.254.169.254/32`
  (métadonnées cloud) avec `except`.
- Namespace déjà en service : inventorier les flux → poser les autorisations → vérifier (DNS compris) →
  poser le refus par défaut **en dernier**.
- Documenter par annotations (`description`, `owner`) : une policy n'a pas de champ description.

## 5. DNS côté pod
- `dnsPolicy: ClusterFirst` (défaut). `hostNetwork: true` exige `dnsPolicy: ClusterFirstWithHostNet` pour
  résoudre les Services.
- `dnsPolicy: None` exige `dnsConfig` ; sans kube-dns dans les nameservers, aucun nom de Service ne résout.
- `ndots:5` : un nom externe court génère plusieurs requêtes ; un FQDN terminé par `.` les évite.
- Noms : `<svc>.<ns>.svc.cluster.local` ; StatefulSet : `<pod>.<svc-headless>.<ns>.svc.cluster.local`.
