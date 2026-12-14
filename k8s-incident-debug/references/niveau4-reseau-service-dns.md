# Niveau 4 : réseau (Service, Endpoints, DNS, NetworkPolicy)

On arrive ici quand le pod est **Running** mais que l'application est injoignable, que la connexion est refusée, ou que des timeouts apparaissent de façon intermittente. La plupart des pannes réseau sont des erreurs de **configuration**, et Kubernetes ne les signale **par aucune erreur**.

## Les 4 étapes, dans l'ordre

### 1. Les Endpoints sont-ils vides ?

```bash
kubectl get svc <svc> -n <ns> -o wide                       # TYPE, CLUSTER-IP, PORT, SELECTOR
kubectl get endpointslices -n <ns> -l kubernetes.io/service-name=<svc>
kubectl describe svc <svc> -n <ns> | grep -i endpoints      # <none> = Service inutile
kubectl get pods -n <ns> --show-labels
```

Si les Endpoints sont vides, il y a 3 causes possibles :
- **Le selector du Service ne correspond aux labels d'aucun pod.** C'est la cause la plus fréquente : faute de frappe, ou label ajouté sur les pods mais pas dans le selector (piège de Kustomize sans `includeSelectors: true`).
- **Les pods ne sont pas Ready** (`0/1`) parce que leur readinessProbe échoue. Un pod non Ready ne reçoit **jamais** de trafic. Retour au niveau 3 pour lire les events `Unhealthy`.
- **Les pods sont dans un autre namespace** : le selector d'un Service ne cherche que dans son propre namespace.

### 2. Le targetPort est-il bon ?

`port` est le port exposé par le Service, `targetPort` est le port **sur lequel le conteneur écoute vraiment**. Si on les inverse ou qu'on se trompe, les Endpoints sont remplis mais la connexion est refusée. Vérifie le port d'écoute depuis l'intérieur du conteneur (`ss -tlnp` ou `netstat`). Un `containerPort` déclaré n'est qu'informatif.

### 3. Le DNS répond-il ?

```bash
kubectl run dnstest --image=busybox:1.37 --rm -it --restart=Never -- \
  nslookup <svc>.<ns>.svc.cluster.local
kubectl get pods -n kube-system -l k8s-app=kube-dns
kubectl logs -n kube-system -l k8s-app=kube-dns --tail=20
```
- Format du nom : `<service>.<namespace>.svc.cluster.local`. Le nom court fonctionne seulement **dans le même namespace**. Depuis un autre namespace, il faut au minimum `<svc>.<ns>`.
- `nslookup` affiche parfois des `NXDOMAIN` à la fin, à cause des suffixes de recherche : c'est un **faux négatif**. Confirme avec curl ou wget.
- Dans le code, on utilise toujours le nom DNS, jamais la ClusterIP.

### 4. Tester de bout en bout depuis un pod client

```bash
kubectl run curltest --image=curlimages/curl --rm -it --restart=Never -- \
  curl -v http://<svc>.<ns>.svc.cluster.local:<port>/
# outillage réseau complet (tcpdump, dig, ss…)
kubectl run debug --image=nicolaka/netshoot --rm -it -- bash
```

Si le DNS fonctionne mais que la connexion échoue : vérifie le targetPort, puis les NetworkPolicies, puis kube-proxy.

## Le suspect discret : les NetworkPolicies

Elles bloquent le trafic **sans aucun message**, ni chez l'émetteur ni chez le destinataire. Une connexion qui expire sans explication dans un namespace qui contient des policies doit faire vérifier :
```bash
kubectl get networkpolicies -n <ns>
kubectl describe networkpolicy <np> -n <ns>     # lire ingress ET egress (egress DNS sur le port 53 souvent oublié)
```
À l'inverse, une NetworkPolicy n'a **aucun effet** si le CNI ne les applique pas (Flannel, par exemple) : elle donne un faux sentiment de sécurité. Il faut toujours tester la connexion réelle.

## kube-proxy

```bash
kubectl get pods -n kube-system -l k8s-app=kube-proxy -o wide   # un par nœud (DaemonSet)
kubectl logs -n kube-system -l k8s-app=kube-proxy --tail=30
```
kube-proxy ne fait pas passer le trafic lui-même : il programme iptables ou nftables. Si un seul nœud pose problème, vérifie le kube-proxy de ce nœud.

## Points d'attention selon le type de Service

| Type | Piège |
|---|---|
| ClusterIP | Accessible uniquement depuis l'intérieur du cluster : pour tester depuis le poste, utiliser `kubectl port-forward svc/<svc> 8080:<port>` |
| NodePort | Plage 30000-32767, deux Services ne peuvent pas utiliser le même nodePort |
| LoadBalancer | `<pending>` est **normal** en local (kind, minikube) sans MetalLB ou équivalent |
| ExternalName | Simple alias DNS (CNAME), ne route vers aucun pod |
| Headless (`clusterIP: None`) | Pas de load balancing : le DNS renvoie l'IP de chaque pod (StatefulSets) |

Un Service travaille en L4 (TCP/UDP). Le routage HTTP par path, le TLS et la sécurité relèvent d'un Ingress, de cert-manager et des NetworkPolicies.
