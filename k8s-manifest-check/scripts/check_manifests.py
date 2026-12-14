#!/usr/bin/env python3
"""
check_manifests.py — analyse STATIQUE de manifestes Kubernetes, sans cluster, en lecture seule.

Usage :
  python3 check_manifests.py fichier.yaml [dossier/ ...]      # fichiers ou dossiers (récursif)
  helm template r ./chart -f v.yaml | python3 check_manifests.py -   # lire un rendu sur stdin
  kubectl kustomize overlays/prod | python3 check_manifests.py -
  options : --json (sortie machine), --sans-info (masque les suggestions INFO)

Ce que le script trouve : syntaxe YAML (tabulations, clés dupliquées), types YAML piégeux
(8080 / true / 1.10 non quotés là où l'API attend une chaîne), apiVersion/kind, champs inconnus
(fautes de frappe), cohérence entre objets du même lot (selector/labels, Service → Pods,
targetPort, ConfigMap/Secret référencés, volumes, Ingress → Service, NetworkPolicy, HPA,
StatefulSet → Service headless) et les bonnes pratiques de fiabilité (probes, resources,
image, Job/CronJob).

Ce qu'il ne peut PAS voir : ce qui existe déjà dans le cluster, les quotas, les admissions,
les CRD. C'est le rôle de `kubectl apply --dry-run=server` (voir scripts/server_check.sh).

Code retour : 2 = au moins une ERREUR, 1 = au moins une ATTENTION, 0 = rien de bloquant.
"""
import sys, os, re, json, difflib

try:
    import yaml
except ImportError:
    print("PyYAML manquant : pip install pyyaml", file=sys.stderr)
    sys.exit(3)

ERREUR, ATTENTION, INFO = "ERREUR", "ATTENTION", "INFO"
ORDRE = {ERREUR: 0, ATTENTION: 1, INFO: 2}

# --------------------------------------------------------------------------- référentiels
API = {
    "Pod": "v1", "Service": "v1", "ConfigMap": "v1", "Secret": "v1", "Namespace": "v1",
    "PersistentVolumeClaim": "v1", "PersistentVolume": "v1", "ServiceAccount": "v1",
    "ResourceQuota": "v1", "LimitRange": "v1", "Endpoints": "v1",
    "Deployment": "apps/v1", "StatefulSet": "apps/v1", "DaemonSet": "apps/v1", "ReplicaSet": "apps/v1",
    "Job": "batch/v1", "CronJob": "batch/v1",
    "Ingress": "networking.k8s.io/v1", "IngressClass": "networking.k8s.io/v1",
    "NetworkPolicy": "networking.k8s.io/v1",
    "Role": "rbac.authorization.k8s.io/v1", "RoleBinding": "rbac.authorization.k8s.io/v1",
    "ClusterRole": "rbac.authorization.k8s.io/v1", "ClusterRoleBinding": "rbac.authorization.k8s.io/v1",
    "StorageClass": "storage.k8s.io/v1", "HorizontalPodAutoscaler": "autoscaling/v2",
    "PodDisruptionBudget": "policy/v1", "PriorityClass": "scheduling.k8s.io/v1",
    "CustomResourceDefinition": "apiextensions.k8s.io/v1",
    "GatewayClass": "gateway.networking.k8s.io/v1", "Gateway": "gateway.networking.k8s.io/v1",
    "HTTPRoute": "gateway.networking.k8s.io/v1", "GRPCRoute": "gateway.networking.k8s.io/v1",
    "ReferenceGrant": "gateway.networking.k8s.io/v1",
    "EndpointSlice": "discovery.k8s.io/v1", "CertificateSigningRequest": "certificates.k8s.io/v1",
    "ValidatingWebhookConfiguration": "admissionregistration.k8s.io/v1",
    "MutatingWebhookConfiguration": "admissionregistration.k8s.io/v1",
}
# types retirés sans remplaçant direct
RETIRES = {"PodSecurityPolicy": "retiré en 1.25 sans équivalent : Pod Security Admission (label "
           "`pod-security.kubernetes.io/enforce` sur le namespace) ou un moteur d'admission (Kyverno, Gatekeeper)"}
# ce qui change EN PLUS de l'apiVersion lors d'une migration
MIGRATION = {
    "Ingress": "en v1 le backend devient `service: {name, port: {number}}` (plus de serviceName/servicePort) "
               "et `pathType` devient obligatoire",
    "Deployment": "en apps/v1 `spec.selector` est obligatoire et immuable (v1beta le déduisait des labels)",
    "DaemonSet": "en apps/v1 `spec.selector` est obligatoire et immuable",
    "ReplicaSet": "en apps/v1 `spec.selector` est obligatoire et immuable",
    "StatefulSet": "en apps/v1 `spec.selector` est obligatoire et immuable",
    "PodDisruptionBudget": "ATTENTION au sens : en policy/v1 un `selector: {}` sélectionne TOUS les pods du "
                           "namespace (aucun en v1beta1)",
    "HorizontalPodAutoscaler": "en autoscaling/v2 `targetAverageUtilization` devient "
                               "`target: {type: Utilization, averageUtilization: N}`",
    "EndpointSlice": "en v1 `topology` disparaît : `kubernetes.io/hostname` → `nodeName`, zone → `zone`",
}
# champs posés par le serveur : leur présence trahit un export `kubectl get -o yaml`
CHAMPS_SERVEUR = ("uid", "resourceVersion", "creationTimestamp", "managedFields", "selfLink", "generation")
API_ALTERNATIVES = {"ReferenceGrant": {"gateway.networking.k8s.io/v1beta1"}}
NON_NAMESPACED = {"Namespace", "PersistentVolume", "StorageClass", "ClusterRole", "ClusterRoleBinding",
                  "IngressClass", "PriorityClass", "CustomResourceDefinition", "GatewayClass",
                  "CertificateSigningRequest", "ValidatingWebhookConfiguration", "MutatingWebhookConfiguration"}
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod"}

METADATA = {"name", "generateName", "namespace", "labels", "annotations", "finalizers", "ownerReferences",
            "uid", "resourceVersion", "generation", "creationTimestamp", "deletionTimestamp",
            "deletionGracePeriodSeconds", "managedFields", "selfLink"}
SPEC_CHAMPS = {
    "Deployment": {"replicas", "selector", "template", "strategy", "minReadySeconds", "revisionHistoryLimit",
                   "paused", "progressDeadlineSeconds"},
    "StatefulSet": {"replicas", "selector", "template", "serviceName", "volumeClaimTemplates",
                    "podManagementPolicy", "updateStrategy", "revisionHistoryLimit", "minReadySeconds",
                    "persistentVolumeClaimRetentionPolicy", "ordinals"},
    "DaemonSet": {"selector", "template", "updateStrategy", "minReadySeconds", "revisionHistoryLimit"},
    "Job": {"parallelism", "completions", "activeDeadlineSeconds", "podFailurePolicy", "successPolicy",
            "backoffLimit", "backoffLimitPerIndex", "maxFailedIndexes", "selector", "manualSelector",
            "template", "ttlSecondsAfterFinished", "completionMode", "suspend", "podReplacementPolicy",
            "managedBy"},
    "CronJob": {"schedule", "timeZone", "startingDeadlineSeconds", "concurrencyPolicy", "suspend",
                "jobTemplate", "successfulJobsHistoryLimit", "failedJobsHistoryLimit"},
    "Service": {"ports", "selector", "clusterIP", "clusterIPs", "type", "externalIPs", "sessionAffinity",
                "loadBalancerIP", "loadBalancerSourceRanges", "externalName", "externalTrafficPolicy",
                "healthCheckNodePort", "publishNotReadyAddresses", "sessionAffinityConfig", "ipFamilies",
                "ipFamilyPolicy", "allocateLoadBalancerNodePorts", "loadBalancerClass",
                "internalTrafficPolicy", "trafficDistribution"},
}
POD_SPEC = {"volumes", "initContainers", "containers", "ephemeralContainers", "restartPolicy",
            "terminationGracePeriodSeconds", "activeDeadlineSeconds", "dnsPolicy", "nodeSelector",
            "serviceAccountName", "serviceAccount", "automountServiceAccountToken", "nodeName", "hostNetwork",
            "hostPID", "hostIPC", "shareProcessNamespace", "securityContext", "imagePullSecrets", "hostname",
            "subdomain", "affinity", "schedulerName", "tolerations", "hostAliases", "priorityClassName",
            "priority", "dnsConfig", "readinessGates", "runtimeClassName", "enableServiceLinks",
            "preemptionPolicy", "overhead", "topologySpreadConstraints", "setHostnameAsFQDN", "os",
            "hostUsers", "schedulingGates", "resourceClaims", "resources", "hostnameOverride"}
CONTAINER = {"name", "image", "command", "args", "workingDir", "ports", "envFrom", "env", "resources",
             "resizePolicy", "restartPolicy", "restartPolicyRules", "volumeMounts", "volumeDevices",
             "livenessProbe", "readinessProbe", "startupProbe", "lifecycle", "terminationMessagePath",
             "terminationMessagePolicy", "imagePullPolicy", "securityContext", "stdin", "stdinOnce", "tty"}
PROBE = {"exec", "httpGet", "tcpSocket", "grpc", "initialDelaySeconds", "timeoutSeconds", "periodSeconds",
         "successThreshold", "failureThreshold", "terminationGracePeriodSeconds"}
SVC_PORT = {"name", "protocol", "appProtocol", "port", "targetPort", "nodePort"}
def port_num(v):
    """Un port écrit "8080" (erreur signalée à part) se compare comme 8080."""
    return int(v) if isinstance(v, str) and v.isdigit() else v


CONTAINER_PORT = {"name", "containerPort", "hostPort", "hostIP", "protocol"}
RESOURCES = {"requests", "limits", "claims"}

DNS1123 = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
LABEL_VAL = re.compile(r"^(([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9])?$")


# --------------------------------------------------------------------------- chargement YAML avec lignes
class Map(dict):
    line = 0
    klines = None
    vnodes = None


class Seq(list):
    line = 0
    vnodes = None


_cons = yaml.constructor.SafeConstructor()


def construire(node, signaler):
    if isinstance(node, yaml.MappingNode):
        m = Map()
        m.line, m.klines, m.vnodes = node.start_mark.line + 1, {}, {}
        for knode, vnode in node.value:
            if knode.tag == "tag:yaml.org,2002:merge":
                continue
            k = knode.value
            if k in m:
                signaler(ERREUR, knode.start_mark.line + 1, "YAML-CLE-DUPLIQUEE",
                         f"clé `{k}` écrite deux fois dans le même bloc : seule la dernière est gardée "
                         f"(l'autre est perdue sans message)",
                         "supprimer ou fusionner le doublon")
            m[k] = construire(vnode, signaler)
            m.klines[k] = knode.start_mark.line + 1
            m.vnodes[k] = vnode
        return m
    if isinstance(node, yaml.SequenceNode):
        s = Seq(construire(v, signaler) for v in node.value)
        s.line, s.vnodes = node.start_mark.line + 1, list(node.value)
        return s
    try:
        return _cons.construct_object(node, deep=True)
    except Exception:
        return node.value


def ligne(m, k=None):
    if isinstance(m, Map) and k is not None and m.klines and k in m.klines:
        return m.klines[k]
    return getattr(m, "line", 0) or 0


# --------------------------------------------------------------------------- utilitaires
def qty(v, cpu=False):
    """Convertit une quantité K8s en nombre (cœurs ou octets). None si illisible."""
    if v is None:
        return None
    s = str(v).strip()
    suff = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "Pi": 2**50, "Ei": 2**60,
            "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15, "E": 1e18, "m": 1e-3}
    for sfx in sorted(suff, key=len, reverse=True):
        if s.endswith(sfx):
            try:
                return float(s[: -len(sfx)]) * suff[sfx]
            except ValueError:
                return None
    try:
        return float(s)
    except ValueError:
        return None


def get(d, *chemin):
    for c in chemin:
        if isinstance(d, dict):
            d = d.get(c)
        elif isinstance(d, list) and isinstance(c, int) and c < len(d):
            d = d[c]
        else:
            return None
    return d


def sous_ensemble(sel, labels):
    return isinstance(sel, dict) and isinstance(labels, dict) and all(
        str(labels.get(k)) == str(v) for k, v in sel.items())


def fmt_labels(d):
    return ",".join(f"{k}={v}" for k, v in (d or {}).items()) or "(aucun)"


def proche(cle, connus):
    p = difflib.get_close_matches(cle, connus, n=1, cutoff=0.75)
    return f" (vouliez-vous `{p[0]}` ?)" if p else ""


# --------------------------------------------------------------------------- analyse
class Analyse:
    def __init__(self):
        self.constats = []
        self.objets = []  # (fichier, doc)

    def ajouter(self, fichier, sev, ln, regle, objet, msg, fix=""):
        self.constats.append({"fichier": fichier, "ligne": ln, "gravite": sev, "regle": regle,
                              "objet": objet, "message": msg, "correctif": fix})

    # ---- étape 1 : texte brut et parsing
    def charger(self, fichier, texte):
        for i, l in enumerate(texte.splitlines(), 1):
            m = re.match(r"^([ \t]*)", l)
            if "\t" in m.group(1):
                self.ajouter(fichier, ERREUR, i, "YAML-TABULATION", "-",
                             "tabulation dans l'indentation : YAML n'accepte que des espaces "
                             "(`found character '\\t' that cannot start any token`)",
                             "remplacer les tabulations par des espaces (2 par niveau)")
        if "{{" in texte and "}}" in texte:
            self.ajouter(fichier, INFO, 1, "HELM-TEMPLATE", "-",
                         "ce fichier est un template Helm : il ne s'analyse pas tel quel",
                         "rendre d'abord : `helm template <release> <chart> -n <ns> -f values.yaml | "
                         "python3 check_manifests.py -`")
            return
        try:
            noeuds = list(yaml.compose_all(texte))
        except yaml.YAMLError as e:
            mk = getattr(e, "problem_mark", None)
            ln = mk.line + 1 if mk else 0
            self.ajouter(fichier, ERREUR, ln, "YAML-SYNTAXE", "-",
                         f"YAML illisible : {getattr(e, 'problem', e)} "
                         f"({getattr(e, 'context', '') or ''})".replace(" ()", ""),
                         "vérifier l'indentation autour de cette ligne (les `-` de liste, les `:` "
                         "suivis d'un espace, les guillemets non fermés)")
            return
        base = os.path.basename(fichier)
        for n in noeuds:
            if n is None:
                continue
            sig = lambda sev, ln, r, msg, fix="": self.ajouter(fichier, sev, ln, r, "-", msg, fix)
            doc = construire(n, sig)
            if not isinstance(doc, dict):
                continue
            if base.startswith("values") or base == "Chart.yaml":
                self.valeurs_helm(fichier, doc)
                continue
            if base.startswith("kustomization"):
                self.ajouter(fichier, INFO, 1, "KUSTOMIZE", "-",
                             "fichier kustomization : analyser le rendu, pas la base seule",
                             "`kubectl kustomize <dossier> | python3 check_manifests.py -`")
                continue
            if doc.get("kind") == "List" and isinstance(doc.get("items"), list):
                for it in doc["items"]:
                    if isinstance(it, dict):
                        self.objets.append((fichier, it))
                continue
            self.objets.append((fichier, doc))

    # ---- values.yaml de Helm : typage
    def valeurs_helm(self, fichier, doc, chemin=""):
        if not isinstance(doc, Map):
            return
        for k, v in doc.items():
            vn = doc.vnodes.get(k)
            c = f"{chemin}.{k}" if chemin else k
            if isinstance(v, Map):
                self.valeurs_helm(fichier, v, c)
            elif isinstance(vn, yaml.ScalarNode) and vn.style is None and isinstance(v, float) \
                    and re.match(r"^\d+\.\d*0$", vn.value):
                self.ajouter(fichier, ERREUR, ligne(doc, k), "TYPE-VERSION", c,
                             f"`{k}: {vn.value}` est lu comme le nombre {v} : la version devient `{v}`",
                             f"mettre des guillemets : `{k}: \"{vn.value}\"`")
            elif isinstance(vn, yaml.ScalarNode) and vn.style is None and k.lower() in ("tag", "version", "apptag") \
                    and isinstance(v, (int, float)):
                self.ajouter(fichier, ATTENTION, ligne(doc, k), "TYPE-VERSION", c,
                             f"`{k}: {vn.value}` est un nombre, pas une chaîne",
                             f"mettre des guillemets : `{k}: \"{vn.value}\"`")

    # ---- types attendus « chaîne »
    def chaines(self, f, obj, m, cles, contexte):
        if not isinstance(m, Map):
            return
        for k in cles if cles is not None else list(m.keys()):
            if k not in m:
                continue
            v, vn = m[k], m.vnodes.get(k)
            if isinstance(vn, yaml.ScalarNode) and not isinstance(v, str) and v is not None:
                t = "bool" if isinstance(v, bool) else ("number" if isinstance(v, (int, float)) else type(v).__name__)
                extra = f" — et `{vn.value}` deviendrait `{v}`" if str(v) != vn.value else ""
                self.ajouter(f, ERREUR, ligne(m, k), "TYPE-CHAINE", obj,
                             f"{contexte} `{k}: {vn.value}` est lu comme un {t}, l'API attend une chaîne "
                             f"(`json: cannot unmarshal {t} into Go struct field ... of type string`). Le serveur "
                             f"s'arrête sur cette erreur et ne montre pas les suivantes du même objet{extra}",
                             f"mettre des guillemets : `{k}: \"{vn.value}\"`")

    # ---- champs inconnus
    def champs(self, f, obj, m, connus, chemin):
        if not isinstance(m, Map):
            return
        for k in m:
            if k not in connus:
                self.ajouter(f, ERREUR, ligne(m, k), "CHAMP-INCONNU", obj,
                             f"champ inconnu `{chemin}.{k}`{proche(k, connus)} : l'API refusera "
                             f"(`strict decoding error: unknown field \"{chemin}.{k}\"`). "
                             f"Avec --validate=false il serait supprimé EN SILENCE",
                             "corriger le nom (vérifier avec `kubectl explain <type>." + chemin + "`)")

    # ---- étape 2 : chaque objet
    def objet(self, f, d):
        kind, av = d.get("kind"), d.get("apiVersion")
        md = d.get("metadata") if isinstance(d.get("metadata"), dict) else {}
        nom = md.get("name")
        o = f"{kind or '?'}/{nom or '?'}"
        if not kind or not av:
            self.ajouter(f, ERREUR, ligne(d), "STRUCTURE", o,
                         "apiVersion ou kind manquant : `Object 'Kind' is missing` / `apiVersion not set`",
                         "ajouter apiVersion et kind (`kubectl api-resources` donne les valeurs exactes)")
            return
        if not nom and not md.get("generateName"):
            self.ajouter(f, ERREUR, ligne(d, "metadata"), "STRUCTURE", o, "metadata.name manquant",
                         "ajouter `metadata.name`")
        if kind in RETIRES:
            self.ajouter(f, ERREUR, ligne(d, "kind"), "API-RETIREE", o,
                         f"`{kind}` ({av}) n'existe plus : {RETIRES[kind]}",
                         "réécrire la politique ; un simple changement d'apiVersion ne suffit pas")
        elif kind in API and av != API[kind] and av not in API_ALTERNATIVES.get(kind, set()):
            extra = f". Migration : {MIGRATION[kind]}" if kind in MIGRATION else ""
            self.ajouter(f, ERREUR, ligne(d, "apiVersion"), "API-VERSION", o,
                         f"`{kind}` se déclare en `{API[kind]}`, pas `{av}` : "
                         f"`no matches for kind \"{kind}\" in version \"{av}\"` (version retirée ou faute){extra}",
                         f"apiVersion: {API[kind]} (puis relire valeurs et cibles : une migration change l'API, "
                         f"pas l'intention ; `kubectl convert` ou Pluto aident)")
        elif kind not in API:
            self.ajouter(f, INFO, ligne(d, "kind"), "TYPE-CRD", o,
                         f"type `{kind}` non natif (CRD ?) : il n'existe que si sa CRD est installée et Established",
                         f"`kubectl api-resources | grep -i {kind}` puis comparer APIVERSION avec `{av}`")
        self.champs(f, o, md if isinstance(md, Map) else None, METADATA, "metadata")
        traces = [c for c in CHAMPS_SERVEUR if c in md] + (["status"] if "status" in d else [])
        if md.get("ownerReferences"):
            traces.append("ownerReferences")
        if traces or (kind == "ConfigMap" and nom == "kube-root-ca.crt"):
            self.ajouter(f, ATTENTION, ligne(d, "metadata"), "EXPORT-BRUT", o,
                         "ressemble à un export `kubectl get -o yaml` (" + (", ".join(traces) or "kube-root-ca.crt")
                         + ") : rejoué, il échoue (`AlreadyExists`, `Conflict ... object has been modified`) et les "
                         "Pods/ReplicaSets possédés par un contrôleur sont remplacés. Ce n'est pas une sauvegarde",
                         "ne garder que les objets déclarés (pas Pod/ReplicaSet générés, pas kube-root-ca.crt) et "
                         "retirer uid, resourceVersion, creationTimestamp, managedFields, ownerReferences, status ; "
                         "pour sauvegarder : GitOps ou Velero")
        if isinstance(nom, str) and not DNS1123.match(nom):
            self.ajouter(f, ERREUR, ligne(md, "name"), "NOM-INVALIDE", o,
                         f"nom `{nom}` invalide (minuscules, chiffres, `-` et `.` seulement, RFC 1123)",
                         f"name: {re.sub(r'[^a-z0-9.-]', '-', nom.lower()).strip('-')}")
        for zone in ("labels", "annotations"):
            self.chaines(f, o, md.get(zone), None, f"metadata.{zone}")
        for k, v in (md.get("labels") or {}).items():
            if isinstance(v, str) and (len(v) > 63 or not LABEL_VAL.match(v)):
                self.ajouter(f, ERREUR, ligne(md.get("labels"), k), "LABEL-INVALIDE", o,
                             f"valeur de label `{k}: {v}` invalide (63 caractères max, alphanumérique, `-_.`)",
                             "raccourcir ou nettoyer la valeur")
        if kind not in NON_NAMESPACED and not md.get("namespace"):
            self.ajouter(f, INFO, ligne(d, "metadata"), "NAMESPACE-IMPLICITE", o,
                         "pas de metadata.namespace : l'objet ira dans le namespace de `-n` ou du contexte courant",
                         "écrire le namespace dans le fichier (le plus sûr ; un -n contradictoire est alors refusé)")
        spec = d.get("spec")
        if kind in SPEC_CHAMPS and isinstance(spec, Map):
            self.champs(f, o, spec, SPEC_CHAMPS[kind], "spec")
        meth = getattr(self, "k_" + kind, None)
        if meth:
            meth(f, o, d, spec if isinstance(spec, dict) else {})
        tpl = self.template(d)
        if tpl is not None:
            self.pod(f, o, kind, tpl)

    def template(self, d):
        k = d.get("kind")
        if k == "Pod":
            return d
        if k in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job"):
            return get(d, "spec", "template")
        if k == "CronJob":
            return get(d, "spec", "jobTemplate", "spec", "template")
        return None

    # ---- workloads : selector
    def selecteur(self, f, o, d, spec, kind):
        sel = get(spec, "selector", "matchLabels")
        labels = get(spec, "template", "metadata", "labels")
        if kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet") and not spec.get("selector"):
            self.ajouter(f, ERREUR, ligne(spec), "SELECTOR", o,
                         "spec.selector manquant (`spec.selector: Required value`)",
                         "ajouter `selector.matchLabels` identique aux labels du template")
            return
        if sel and not sous_ensemble(sel, labels):
            self.ajouter(f, ERREUR, ligne(spec, "selector"), "SELECTOR-LABELS", o,
                         f"le selector ({fmt_labels(sel)}) ne correspond pas aux labels du template "
                         f"({fmt_labels(labels)}) : `selector does not match template labels`",
                         "aligner selector.matchLabels et template.metadata.labels. Si l'objet existe déjà, "
                         "le selector est IMMUABLE : supprimer puis recréer")

    def k_Deployment(self, f, o, d, spec):
        self.selecteur(f, o, d, spec, "Deployment")
        rp = get(spec, "template", "spec", "restartPolicy")
        if rp and rp != "Always":
            self.ajouter(f, ERREUR, ligne(get(spec, "template", "spec"), "restartPolicy"), "RESTART-POLICY", o,
                         f"restartPolicy `{rp}` refusé pour un Deployment (`Unsupported value`, seul Always)",
                         "supprimer la ligne restartPolicy")
        if spec.get("replicas") == 1:
            self.ajouter(f, INFO, ligne(spec, "replicas"), "REPLICAS", o,
                         "1 seul réplica : aucune disponibilité pendant un redémarrage ou un drain",
                         "≥ 2 réplicas pour un service exposé")

    k_ReplicaSet = k_Deployment

    def k_DaemonSet(self, f, o, d, spec):
        self.selecteur(f, o, d, spec, "DaemonSet")
        if get(spec, "template", "spec", "nodeSelector") or get(spec, "template", "spec", "affinity"):
            self.ajouter(f, INFO, ligne(get(spec, "template", "spec")), "DS-CIBLAGE", o,
                         "DaemonSet ciblé (nodeSelector/affinity) : si aucun nœud n'a le label, DESIRED=0 SANS "
                         "erreur ni event",
                         "vérifier `kubectl get nodes --show-labels`")

    def k_StatefulSet(self, f, o, d, spec):
        self.selecteur(f, o, d, spec, "StatefulSet")
        if not spec.get("serviceName"):
            self.ajouter(f, ATTENTION, ligne(spec), "STS-SERVICE", o,
                         "pas de serviceName : les pods n'auront pas de nom DNS stable",
                         "créer un Service headless (clusterIP: None) et le nommer dans serviceName")
        for vct in spec.get("volumeClaimTemplates") or []:
            sc = get(vct, "spec", "storageClassName")
            if sc:
                self.ajouter(f, INFO, ligne(vct), "STS-STORAGECLASS", o,
                             f"volumeClaimTemplates demande la classe `{sc}` : si elle n'existe pas, pod-0 reste "
                             f"Pending (`pod has unbound immediate PersistentVolumeClaims`) et les suivants ne "
                             f"sont jamais créés. Ce champ est IMMUABLE",
                             "vérifier `kubectl get storageclass` avant d'appliquer")
        if get(spec, "persistentVolumeClaimRetentionPolicy", "whenDeleted") == "Delete" or \
                get(spec, "persistentVolumeClaimRetentionPolicy", "whenScaled") == "Delete":
            self.ajouter(f, ATTENTION, ligne(spec, "persistentVolumeClaimRetentionPolicy"), "STS-RETENTION", o,
                         "persistentVolumeClaimRetentionPolicy Delete : les volumes (données) seront supprimés "
                         "sans confirmation au scale down ou à la suppression",
                         "garder Retain (défaut) pour des données non reconstructibles")

    def k_Job(self, f, o, d, spec, prefixe="spec.template.spec"):
        ps = get(spec, "template", "spec") or {}
        rp = ps.get("restartPolicy")
        if rp not in ("Never", "OnFailure"):
            self.ajouter(f, ERREUR, ligne(ps, "restartPolicy") if rp else ligne(ps), "JOB-RESTART", o,
                         f"restartPolicy {'absent' if rp is None else '`' + str(rp) + '`'} : un Job exige Never ou "
                         f"OnFailure (`{prefixe}.restartPolicy: " +
                         ("Required value`)" if rp is None else "Unsupported value`)"),
                         "restartPolicy: Never (garde un pod par tentative, utile au diagnostic)")
        ttl = spec.get("ttlSecondsAfterFinished")
        if isinstance(ttl, int) and ttl < 600:
            self.ajouter(f, INFO, ligne(spec, "ttlSecondsAfterFinished"), "JOB-TTL", o,
                         f"ttlSecondsAfterFinished={ttl}s : le Job ET ses logs disparaissent vite",
                         "laisser le temps de diagnostiquer un échec (≥ 1 h)")
        if "backoffLimit" not in spec:
            self.ajouter(f, INFO, ligne(spec), "JOB-BACKOFF", o,
                         "backoffLimit absent : 6 par défaut (7 pods en échec avant Failed)",
                         "fixer backoffLimit explicitement ; la tâche doit être idempotente")

    def k_CronJob(self, f, o, d, spec):
        sch = spec.get("schedule")
        if not sch:
            self.ajouter(f, ERREUR, ligne(spec), "CRON-SCHEDULE", o, "schedule manquant", "ajouter schedule")
        elif isinstance(sch, str) and not sch.startswith("@") and len(sch.split()) != 5:
            self.ajouter(f, ERREUR, ligne(spec, "schedule"), "CRON-SCHEDULE", o,
                         f"schedule `{sch}` : 5 champs attendus (min heure jour mois jour-semaine)",
                         "ex. `0 2 * * *` = tous les jours à 2 h")
        if "concurrencyPolicy" not in spec:
            self.ajouter(f, ATTENTION, ligne(spec), "CRON-CONCURRENCE", o,
                         "concurrencyPolicy absent = Allow : deux exécutions peuvent se chevaucher",
                         "concurrencyPolicy: Forbid (sauvegarde, migration) ou Replace")
        if "startingDeadlineSeconds" not in spec:
            self.ajouter(f, INFO, ligne(spec), "CRON-DEADLINE", o,
                         "startingDeadlineSeconds absent : pas de borne pour une exécution en retard",
                         "ex. startingDeadlineSeconds: 300")
        if "timeZone" not in spec:
            self.ajouter(f, INFO, ligne(spec), "CRON-TZ", o,
                         "timeZone absent : l'heure est celle du contrôleur (souvent UTC)",
                         "ex. timeZone: Europe/Paris")
        js = get(spec, "jobTemplate", "spec") or {}
        self.k_Job(f, o, d, js, "spec.jobTemplate.spec.template.spec")

    # ---- pod template : conteneurs, probes, resources, volumes
    def pod(self, f, o, kind, tpl):
        ps = tpl.get("spec") if isinstance(tpl, dict) else None
        if not isinstance(ps, dict):
            self.ajouter(f, ERREUR, ligne(tpl), "TEMPLATE", o, "template sans spec", "")
            return
        self.champs(f, o, ps if isinstance(ps, Map) else None, POD_SPEC, "spec.template.spec"
                    if kind != "Pod" else "spec")
        conts = ps.get("containers")
        if not conts:
            self.ajouter(f, ERREUR, ligne(ps), "CONTENEURS", o, "aucun conteneur (`containers: Required value`)", "")
            return
        vols = {v.get("name"): v for v in (ps.get("volumes") or []) if isinstance(v, dict)}
        montes = set()
        long_terme = kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Pod")
        for i, c in enumerate(ps.get("initContainers") or []):
            if not isinstance(c, dict):
                continue
            sidecar = c.get("restartPolicy") == "Always"
            self.conteneur(f, o, c, vols, montes, init=True, sidecar=sidecar, long_terme=False)
        for c in conts:
            if isinstance(c, dict):
                self.conteneur(f, o, c, vols, montes, init=False, sidecar=False, long_terme=long_terme)
        for n, v in vols.items():
            if n not in montes:
                self.ajouter(f, INFO, ligne(v), "VOLUME-NON-MONTE", o,
                             f"volume `{n}` déclaré mais monté par aucun conteneur (un volume se monte dans CHAQUE "
                             f"conteneur qui en a besoin)", "ajouter un volumeMounts ou retirer le volume")
            ed = v.get("emptyDir")
            if isinstance(ed, dict) and ed.get("medium") == "Memory" and not ed.get("sizeLimit"):
                self.ajouter(f, ATTENTION, ligne(v), "EMPTYDIR-MEMOIRE", o,
                             f"emptyDir `{n}` en mémoire sans sizeLimit : il consomme la mémoire du conteneur "
                             f"(OOMKilled possible)", "ajouter sizeLimit")
            if "hostPath" in v:
                self.ajouter(f, ATTENTION, ligne(v), "HOSTPATH", o,
                             f"volume hostPath `{n}` : accès au disque du nœud, lien au nœud, interdit en Pod "
                             f"Security baseline/restricted", "PVC ou emptyDir selon le besoin")
        if ps.get("hostNetwork") and ps.get("dnsPolicy") != "ClusterFirstWithHostNet":
            self.ajouter(f, ATTENTION, ligne(ps, "hostNetwork"), "DNS-HOSTNETWORK", o,
                         "hostNetwork sans dnsPolicy ClusterFirstWithHostNet : les noms de Service ne résolvent pas",
                         "dnsPolicy: ClusterFirstWithHostNet")
        if ps.get("dnsPolicy") == "None" and not ps.get("dnsConfig"):
            self.ajouter(f, ERREUR, ligne(ps, "dnsPolicy"), "DNS-NONE", o,
                         "dnsPolicy None sans dnsConfig", "ajouter dnsConfig (nameservers…)")

    def conteneur(self, f, o, c, vols, montes, init, sidecar, long_terme):
        nom = c.get("name", "?")
        oc = f"{o}[{nom}]"
        if isinstance(c, Map):
            self.champs(f, oc, c, CONTAINER, "containers[]" if not init else "initContainers[]")
        img = c.get("image")
        if not img:
            self.ajouter(f, ERREUR, ligne(c), "IMAGE", oc, "image manquante (`image: Required value`)", "")
        elif isinstance(img, str):
            ref = img.split("@")[0]
            dernier = ref.rsplit("/", 1)[-1]
            if "@sha256:" not in img and (":" not in dernier or dernier.endswith(":latest")):
                self.ajouter(f, ATTENTION, ligne(c, "image"), "IMAGE-TAG", oc,
                             f"image `{img}` sans version fixe (latest implicite ou explicite) : "
                             f"non reproductible, un rollback ne fait pas redescendre la version",
                             "tag explicite, idéalement épinglé : `nom:1.2.3@sha256:...`")
            elif "@sha256:" not in img:
                self.ajouter(f, INFO, ligne(c, "image"), "IMAGE-DIGEST", oc,
                             f"image `{img}` par tag seul (un tag peut être déplacé)",
                             "épingler par digest : `nom:tag@sha256:...`")
        # chaînes attendues
        for e in c.get("env") or []:
            if isinstance(e, Map):
                self.chaines(f, oc, e, ["value", "name"], "env")
        for zone in ("command", "args"):
            seq = c.get(zone)
            if isinstance(seq, Seq):
                for v, vn in zip(seq, seq.vnodes):
                    if isinstance(vn, yaml.ScalarNode) and not isinstance(v, str):
                        self.ajouter(f, ERREUR, vn.start_mark.line + 1, "TYPE-CHAINE", oc,
                                     f"{zone} contient `{vn.value}` lu comme {type(v).__name__} "
                                     f"(l'API attend des chaînes)", f"`\"{vn.value}\"`")
        # ports
        ports = c.get("ports") or []
        for p in ports:
            if isinstance(p, Map):
                self.champs(f, oc, p, CONTAINER_PORT, "ports[]")
                for k in ("containerPort", "hostPort"):
                    v = p.get(k)
                    if isinstance(v, str) or isinstance(v, bool):
                        self.ajouter(f, ERREUR, ligne(p, k), "TYPE-ENTIER", oc,
                                     f"`{k}: \"{v}\"` est une chaîne, l'API attend un entier "
                                     f"(`json: cannot unmarshal string into Go struct field ContainerPort.{k} of type int32`)",
                                     f"retirer les guillemets : `{k}: {v}`")
        # resources
        res = c.get("resources") or {}
        if isinstance(res, Map):
            self.champs(f, oc, res, RESOURCES, "resources")
        rq, lm = res.get("requests") or {}, res.get("limits") or {}
        if not init or sidecar:
            if not rq or not lm or "memory" not in lm:
                manque = [x for x, ok in (("requests", bool(rq)), ("limits", bool(lm)),
                                          ("limits.memory", "memory" in lm)) if not ok]
                self.ajouter(f, ATTENTION, ligne(c, "resources") if res else ligne(c), "RESOURCES", oc,
                             f"resources incomplètes ({', '.join(manque)}) : sans requests le placement est "
                             f"aveugle (QoS BestEffort, évincé en premier) ; sans limits.memory un débordement "
                             f"touche tout le nœud",
                             "requests cpu/memory + limits.memory sur CHAQUE conteneur")
        for r in ("cpu", "memory"):
            a, b = qty(rq.get(r), r == "cpu"), qty(lm.get(r), r == "cpu")
            if a is not None and b is not None and a > b:
                self.ajouter(f, ERREUR, ligne(rq, r), "REQUESTS-LIMITS", oc,
                             f"requests.{r} ({rq.get(r)}) > limits.{r} ({lm.get(r)}) : `must be less than or "
                             f"equal to {r} limit` (vu seulement par --dry-run=server)",
                             "requests ≤ limits")
        cpu = rq.get("cpu", lm.get("cpu"))
        for zone in (rq, lm):
            v = zone.get("cpu") if isinstance(zone, dict) else None
            if v is not None and re.match(r"^0?\.\d+$", str(v)):
                self.ajouter(f, INFO, ligne(zone, "cpu"), "CPU-NORMALISATION", oc,
                             f"cpu `{v}` est stocké `{int(float(v) * 1000)}m` : apply répondra `configured` à "
                             f"chaque passage (diff permanent)", f"écrire `{int(float(v) * 1000)}m`")
        # volumeMounts
        for vm in c.get("volumeMounts") or []:
            if not isinstance(vm, dict):
                continue
            n = vm.get("name")
            montes.add(n)
            if n not in vols:
                self.ajouter(f, ERREUR, ligne(vm), "VOLUME-INCONNU", oc,
                             f"volumeMounts `{n}` ne correspond à aucun volume de spec.volumes "
                             f"(`volumeMounts[].name: Not found`)", "déclarer le volume ou corriger le nom")
            elif vm.get("subPath") and any(k in vols[n] for k in ("configMap", "secret", "projected")):
                self.ajouter(f, INFO, ligne(vm, "subPath"), "SUBPATH", oc,
                             f"subPath sur `{n}` : le fichier ne sera JAMAIS mis à jour si la ConfigMap/Secret change",
                             "monter le dossier entier si la mise à jour à chaud compte")
        # probes
        self.probes(f, oc, c, init, sidecar, long_terme)
        # securité
        sc = c.get("securityContext") or {}
        if sc.get("privileged"):
            self.ajouter(f, ATTENTION, ligne(sc, "privileged"), "PRIVILEGIE", oc,
                         "conteneur privileged : accès complet au nœud", "retirer sauf agent système justifié")
        if long_terme and not init and not get(c, "lifecycle", "preStop"):
            self.ajouter(f, INFO, ligne(c), "PRESTOP", oc,
                         "pas de preStop : pendant un rolling update, le retrait de l'endpoint et le SIGTERM sont "
                         "simultanés → quelques 503 possibles", "lifecycle.preStop.sleep.seconds: 5")

    def probes(self, f, oc, c, init, sidecar, long_terme):
        noms = [p for p in ("livenessProbe", "readinessProbe", "startupProbe") if p in c]
        if init and not sidecar and noms:
            self.ajouter(f, ERREUR, ligne(c, noms[0]), "PROBE-INIT", oc,
                         f"{noms[0]} sur un init container : refusé (`may not be set for init containers "
                         f"without restartPolicy=Always`)", "retirer la probe ou en faire un sidecar natif")
            return
        ports_num = {port_num(p.get("containerPort")) for p in (c.get("ports") or []) if isinstance(p, dict)}
        ports_nom = {p.get("name") for p in (c.get("ports") or []) if isinstance(p, dict) and p.get("name")}
        for pn in noms:
            p = c.get(pn) or {}
            if isinstance(p, Map):
                self.champs(f, oc, p, PROBE, pn)
            if pn in ("livenessProbe", "startupProbe") and p.get("successThreshold", 1) != 1:
                self.ajouter(f, ERREUR, ligne(p, "successThreshold"), "PROBE-SUCCESS", oc,
                             f"{pn}.successThreshold doit valoir 1 (`must be 1`)", "successThreshold: 1")
            for t in ("httpGet", "tcpSocket", "grpc"):
                port = get(p, t, "port")
                if port is None:
                    continue
                if isinstance(port, str) and port not in ports_nom:
                    self.ajouter(f, ERREUR, ligne(p.get(t), "port"), "PROBE-PORT", oc,
                                 f"{pn} vise le port nommé `{port}` qu'aucun ports[].name ne déclare", "")
                elif isinstance(port, int) and ports_num and port not in ports_num:
                    self.ajouter(f, ATTENTION, ligne(p.get(t), "port"), "PROBE-PORT", oc,
                                 f"{pn} sonde le port {port} mais le conteneur déclare {sorted(ports_num)} : "
                                 f"`connection refused` → pod jamais Ready / redémarrages",
                                 "sonder le port où l'application écoute vraiment")
        if not long_terme or init:
            return
        if not noms:
            self.ajouter(f, ATTENTION, ligne(c), "PROBES-ABSENTES", oc,
                         "aucune probe : le pod est Ready dès que le processus démarre (trafic envoyé trop tôt), "
                         "et un blocage n'est jamais détecté",
                         "readinessProbe (trafic) + livenessProbe (blocage) + startupProbe si démarrage lent")
            return
        if "readinessProbe" in c and "livenessProbe" not in c:
            self.ajouter(f, INFO, ligne(c, "readinessProbe"), "LIVENESS-ABSENTE", oc,
                         "pas de livenessProbe : un processus bloqué (mais vivant) ne sera jamais redémarré",
                         "livenessProbe légère, qui ne teste PAS une dépendance externe")
        if "livenessProbe" in c and "readinessProbe" not in c:
            self.ajouter(f, ATTENTION, ligne(c, "livenessProbe"), "READINESS-ABSENTE", oc,
                         "liveness sans readiness : le trafic arrive avant que l'application soit prête",
                         "ajouter readinessProbe")
        lp = c.get("livenessProbe")
        if isinstance(lp, dict) and "startupProbe" not in c:
            tol = lp.get("initialDelaySeconds", 0) + lp.get("failureThreshold", 3) * lp.get("periodSeconds", 10)
            if tol < 60:
                self.ajouter(f, INFO, ligne(c, "livenessProbe"), "LIVENESS-TOLERANCE", oc,
                             f"liveness sans startupProbe : redémarrage si l'app n'a pas démarré en ~{tol}s "
                             f"(initialDelay + failureThreshold×periodSeconds) → CrashLoop « lente, pas morte »",
                             "ajouter une startupProbe (ex. failureThreshold 30 × periodSeconds 5)")
        for pn in noms:
            p = c.get(pn) or {}
            if "timeoutSeconds" not in p and "exec" not in p:
                self.ajouter(f, INFO, ligne(c, pn), "PROBE-TIMEOUT", oc,
                             f"{pn} sans timeoutSeconds : 1 s par défaut, souvent trop court sous charge",
                             "timeoutSeconds: 2 à 5")
                break

    # ---- Service
    def k_Service(self, f, o, d, spec):
        for p in spec.get("ports") or []:
            if isinstance(p, Map):
                self.champs(f, o, p, SVC_PORT, "spec.ports[]")
        if spec.get("type") == "ExternalName":
            return
        if not spec.get("ports"):
            self.ajouter(f, ERREUR, ligne(spec), "SERVICE-PORTS", o, "Service sans ports", "")
        if spec.get("selector") is None:
            self.ajouter(f, INFO, ligne(spec), "SERVICE-SANS-SELECTOR", o,
                         "Service sans selector : aucun endpoint automatique (normal seulement si EndpointSlice manuel)",
                         "")

    # ---- Ingress
    def k_Ingress(self, f, o, d, spec):
        if not spec.get("ingressClassName"):
            self.ajouter(f, ATTENTION, ligne(spec), "INGRESS-CLASSE", o,
                         "pas d'ingressClassName : dépend d'une classe par défaut ; sans contrôleur l'Ingress est "
                         "accepté et n'a AUCUN effet", "ingressClassName: <classe> (`kubectl get ingressclass`)")
        for k in (get(d, "metadata", "annotations") or {}):
            if str(k).startswith("nginx.ingress.kubernetes.io/"):
                self.ajouter(f, INFO, ligne(get(d, "metadata", "annotations"), k), "INGRESS-ANNOTATION", o,
                             f"annotation `{k}` : ignorée EN SILENCE par tout autre contrôleur que ingress-nginx "
                             f"(archivé depuis le 24/03/2026)",
                             "vérifier le contrôleur réel ; Gateway API pour redirections/poids/en-têtes")
                break
        for t in spec.get("tls") or []:
            sn = t.get("secretName") if isinstance(t, dict) else None
            if isinstance(sn, str) and "/" in sn:
                self.ajouter(f, ERREUR, ligne(t, "secretName"), "INGRESS-TLS", o,
                             f"secretName `{sn}` : la forme ns/nom est refusée, le Secret doit être dans le "
                             f"namespace de l'Ingress", "copier le Secret TLS dans ce namespace")
        for r in spec.get("rules") or []:
            for p in get(r, "http", "paths") or []:
                if isinstance(p, dict) and not p.get("pathType"):
                    self.ajouter(f, ERREUR, ligne(p), "INGRESS-PATHTYPE", o,
                                 f"path `{p.get('path')}` sans pathType (`pathType: Required value` en v1)",
                                 "pathType: Prefix (ou Exact)")

    # ---- NetworkPolicy
    def k_NetworkPolicy(self, f, o, d, spec):
        pt = spec.get("policyTypes")
        if not pt:
            self.ajouter(f, ATTENTION, ligne(spec), "NETPOL-POLICYTYPES", o,
                         "policyTypes absent : déduit par l'API ; ajouter plus tard une section egress n'activera "
                         "pas l'egress", "déclarer policyTypes explicitement")
        if pt and "Egress" in pt:
            dns = False
            for r in spec.get("egress") or []:
                for p in (r.get("ports") or []) if isinstance(r, dict) else []:
                    if isinstance(p, dict) and p.get("port") in (53, "53", "dns"):
                        dns = True
            if not dns:
                self.ajouter(f, ATTENTION, ligne(spec, "policyTypes"), "NETPOL-DNS", o,
                             "Egress restreint sans règle vers le port 53 : la résolution DNS est COUPÉE "
                             "(`bad address`, `no servers could be reached`)",
                             "autoriser UDP+TCP 53 vers namespace kube-system, pods k8s-app=kube-dns")
        for dirn, cle in (("ingress", "from"), ("egress", "to")):
            for r in spec.get(dirn) or []:
                peers = r.get(cle) if isinstance(r, dict) else None
                if not isinstance(peers, list):
                    continue
                ns_seuls = [p for p in peers if isinstance(p, dict) and "namespaceSelector" in p
                            and "podSelector" not in p]
                pod_seuls = [p for p in peers if isinstance(p, dict) and "podSelector" in p
                             and "namespaceSelector" not in p]
                if ns_seuls and pod_seuls:
                    self.ajouter(f, ATTENTION, ligne(r, cle), "NETPOL-ET-OU", o,
                                 f"`{cle}` contient namespaceSelector et podSelector sur DEUX tirets = OU : tout le "
                                 f"namespace est autorisé, en plus des pods. Pour un ET, un seul tiret",
                                 "mettre namespaceSelector et podSelector dans le même élément si un ET est voulu")

    # ---- HTTPRoute
    def k_HTTPRoute(self, f, o, d, spec):
        if not spec.get("parentRefs"):
            self.ajouter(f, ERREUR, ligne(spec), "ROUTE-PARENT", o,
                         "HTTPRoute sans parentRefs : attachée à aucune Gateway", "parentRefs: [{name: <gateway>}]")

    # ---- Secret
    def k_Secret(self, f, o, d, spec):
        if d.get("data") or d.get("stringData"):
            self.ajouter(f, ATTENTION, ligne(d, "data" if "data" in d else "stringData"), "SECRET-EN-CLAIR", o,
                         "Secret avec ses valeurs dans le fichier : base64 n'est PAS un chiffrement ; versionné, "
                         "il reste dans l'historique Git", "Sealed Secrets, SOPS ou External Secrets")
        if isinstance(d.get("stringData"), Map):
            self.chaines(f, o, d["stringData"], None, "stringData")

    def k_ConfigMap(self, f, o, d, spec):
        if isinstance(d.get("data"), Map):
            self.chaines(f, o, d["data"], None, "data")

    def k_PersistentVolumeClaim(self, f, o, d, spec):
        sc = spec.get("storageClassName")
        if sc == "":
            self.ajouter(f, INFO, ligne(spec, "storageClassName"), "PVC-CLASSE-VIDE", o,
                         "storageClassName \"\" : pas de provisionnement dynamique, il faut un PV statique",
                         "retirer le champ pour la classe par défaut")
        elif sc:
            self.ajouter(f, INFO, ligne(spec, "storageClassName"), "PVC-CLASSE", o,
                         f"classe `{sc}` : si elle n'existe pas → `ProvisioningFailed ... not found`",
                         "vérifier `kubectl get storageclass`")
        if "ReadWriteMany" in (spec.get("accessModes") or []):
            self.ajouter(f, INFO, ligne(spec, "accessModes"), "PVC-RWX", o,
                         "ReadWriteMany exige un stockage partagé (NFS, CephFS…) ; RWO = un seul NŒUD, pas un pod",
                         "")

    # ---- étape 3 : cohérence entre objets du lot
    def coherence(self):
        idx = {}
        for f, d in self.objets:
            k = (d.get("kind"), get(d, "metadata", "namespace") or "", get(d, "metadata", "name"))
            if k in idx:
                self.ajouter(f, ATTENTION, ligne(d), "DOUBLON", f"{k[0]}/{k[2]}",
                             f"objet défini deux fois ({idx[k][0]}) : le dernier appliqué gagne", "")
            idx[k] = (f, d)

        def trouve(kind, ns, nom):
            return idx.get((kind, ns or "", nom))

        pods = []  # (f, objet, ns, labels, containers, podspec)
        for f, d in self.objets:
            tpl = self.template(d)
            if tpl is None:
                continue
            ns = get(d, "metadata", "namespace") or ""
            pods.append((f, d, ns, get(tpl, "metadata", "labels") or {}, get(tpl, "spec", "containers") or [],
                         get(tpl, "spec") or {}))
        svcs = [(f, d) for f, d in self.objets if d.get("kind") == "Service"]

        # Service → pods, targetPort
        for f, s in svcs:
            ns = get(s, "metadata", "namespace") or ""
            sel = get(s, "spec", "selector")
            o = f"Service/{get(s, 'metadata', 'name')}"
            if not sel:
                continue
            memes_ns = [p for p in pods if p[2] == ns]
            cibles = [p for p in memes_ns if sous_ensemble(sel, p[3])]
            if memes_ns and not cibles:
                homonymes = [p for p in memes_ns if get(p[1], "metadata", "name") == get(s, "metadata", "name")]
                proches = "; ".join(f"{p[1].get('kind')}/{get(p[1], 'metadata', 'name')} a {fmt_labels(p[3])}"
                                    for p in memes_ns[:3])
                self.ajouter(f, ERREUR, ligne(get(s, "spec"), "selector"), "SERVICE-SELECTOR", o,
                             f"le selector ({fmt_labels(sel)}) ne correspond à AUCUN pod du lot ({proches}) : "
                             f"Service sans endpoints, `connection refused` sur la ClusterIP, 503 côté Ingress",
                             "aligner le selector du Service sur les labels du template")
                if not homonymes:
                    continue
                cibles = homonymes  # vérifier quand même targetPort contre le workload du même nom
            for p in get(s, "spec", "ports") or []:
                if not isinstance(p, dict):
                    continue
                tp = p.get("targetPort", p.get("port"))
                for (pf, pd, _, _, conts, _) in cibles:
                    nums = {port_num(cp.get("containerPort")) for c in conts for cp in (c.get("ports") or [])}
                    noms = {cp.get("name") for c in conts for cp in (c.get("ports") or []) if cp.get("name")}
                    po = f"{pd.get('kind')}/{get(pd, 'metadata', 'name')}"
                    if isinstance(tp, str) and tp not in noms:
                        self.ajouter(f, ERREUR, ligne(p, "targetPort"), "SERVICE-TARGETPORT", o,
                                     f"targetPort nommé `{tp}` introuvable dans {po} (ports nommés : "
                                     f"{sorted(noms) or 'aucun'})", "")
                    elif isinstance(tp, int) and nums and tp not in nums:
                        self.ajouter(f, ERREUR, ligne(p, "targetPort" if "targetPort" in p else "port"),
                                     "SERVICE-TARGETPORT", o,
                                     f"targetPort {tp} alors que {po} déclare containerPort {sorted(nums)} : le "
                                     f"trafic part vers un port où rien n'écoute (`connection refused`)",
                                     f"targetPort: {sorted(nums)[0]} (le port du CONTENEUR)")

        # références ConfigMap / Secret / PVC / ServiceAccount
        for (f, d, ns, _, conts, ps) in pods:
            o = f"{d.get('kind')}/{get(d, 'metadata', 'name')}"
            refs = []
            for c in list(conts) + list(ps.get("initContainers") or []):
                if not isinstance(c, dict):
                    continue
                for ef in c.get("envFrom") or []:
                    for t, kd in (("configMapRef", "ConfigMap"), ("secretRef", "Secret")):
                        r = ef.get(t) if isinstance(ef, dict) else None
                        if isinstance(r, dict):
                            refs.append((kd, r.get("name"), None, r.get("optional"), ligne(r), "envFrom"))
                for e in c.get("env") or []:
                    vf = e.get("valueFrom") if isinstance(e, dict) else None
                    for t, kd in (("configMapKeyRef", "ConfigMap"), ("secretKeyRef", "Secret")):
                        r = vf.get(t) if isinstance(vf, dict) else None
                        if isinstance(r, dict):
                            refs.append((kd, r.get("name"), r.get("key"), r.get("optional"), ligne(r), "env"))
            for v in ps.get("volumes") or []:
                if not isinstance(v, dict):
                    continue
                if isinstance(v.get("configMap"), dict):
                    refs.append(("ConfigMap", v["configMap"].get("name"), None, v["configMap"].get("optional"),
                                 ligne(v), "volume"))
                if isinstance(v.get("secret"), dict):
                    refs.append(("Secret", v["secret"].get("secretName"), None, v["secret"].get("optional"),
                                 ligne(v), "volume"))
                if isinstance(v.get("persistentVolumeClaim"), dict):
                    refs.append(("PersistentVolumeClaim", v["persistentVolumeClaim"].get("claimName"), None,
                                 False, ligne(v), "volume"))
            for kd, nom, cle, opt, ln, ou in refs:
                cible = trouve(kd, ns, nom)
                if cible is None:
                    if not opt:
                        effet = {"env": "CreateContainerConfigError", "envFrom": "CreateContainerConfigError",
                                 "volume": "ContainerCreating + FailedMount"}[ou]
                        if kd == "PersistentVolumeClaim":
                            effet = "pod Pending (`persistentvolumeclaim not found`)"
                        self.ajouter(f, INFO, ln, "REFERENCE-EXTERNE", o,
                                     f"{kd} `{nom}` référencé ({ou}) mais absent de ce lot : il doit déjà exister "
                                     f"dans le namespace, sinon {effet}",
                                     f"`kubectl get {kd.lower()} {nom} -n {ns or '<ns>'}` avant d'appliquer")
                elif cle:
                    donnees = dict(cible[1].get("data") or {})
                    donnees.update(cible[1].get("stringData") or {})
                    if cle not in donnees:
                        self.ajouter(f, ERREUR, ln, "REFERENCE-CLE", o,
                                     f"clé `{cle}` absente du {kd} `{nom}` (clés : {sorted(donnees)}) : "
                                     f"CreateContainerConfigError (`couldn't find key {cle}`)",
                                     "corriger le nom de la clé ou l'ajouter")
            sa = ps.get("serviceAccountName")
            if sa and sa != "default" and not trouve("ServiceAccount", ns, sa):
                self.ajouter(f, INFO, ligne(ps, "serviceAccountName"), "REFERENCE-EXTERNE", o,
                             f"ServiceAccount `{sa}` absent du lot : sans lui, le ReplicaSet ne crée aucun pod "
                             f"(`FailedCreate ... serviceaccount not found`)", "")

        # StatefulSet → Service headless
        for f, d in self.objets:
            if d.get("kind") != "StatefulSet":
                continue
            sn, ns = get(d, "spec", "serviceName"), get(d, "metadata", "namespace") or ""
            o = f"StatefulSet/{get(d, 'metadata', 'name')}"
            if not sn:
                continue
            s = trouve("Service", ns, sn)
            if s is None:
                self.ajouter(f, ATTENTION, ligne(get(d, "spec"), "serviceName"), "STS-HEADLESS", o,
                             f"Service `{sn}` absent du lot : sans lui, pods Ready mais NXDOMAIN sur "
                             f"`<pod>.{sn}...` (aucune erreur au déploiement)", "créer le Service headless")
            elif get(s[1], "spec", "clusterIP") != "None":
                self.ajouter(s[0], ATTENTION, ligne(get(s[1], "spec")), "STS-HEADLESS", f"Service/{sn}",
                             "Service nommé par un StatefulSet sans `clusterIP: None` : pas de nom DNS par pod",
                             "clusterIP: None")

        # Ingress → Service
        for f, d in self.objets:
            if d.get("kind") != "Ingress":
                continue
            ns = get(d, "metadata", "namespace") or ""
            o = f"Ingress/{get(d, 'metadata', 'name')}"
            for t in get(d, "spec", "tls") or []:
                sn = t.get("secretName") if isinstance(t, dict) else None
                if sn and "/" not in str(sn):
                    autres = [x for x in self.objets if x[1].get("kind") == "Secret"
                              and get(x[1], "metadata", "name") == sn
                              and (get(x[1], "metadata", "namespace") or "") != ns]
                    if autres and not trouve("Secret", ns, sn):
                        self.ajouter(f, ERREUR, ligne(t, "secretName"), "INGRESS-TLS-NS", o,
                                     f"Secret TLS `{sn}` présent dans un AUTRE namespace : le contrôleur servira son "
                                     f"certificat par défaut avec un 200 (erreur visible seulement dans ses logs)",
                                     "créer le Secret kubernetes.io/tls dans le namespace de l'Ingress")
            backs = []
            for r in get(d, "spec", "rules") or []:
                for p in get(r, "http", "paths") or []:
                    b = get(p, "backend", "service")
                    if isinstance(b, dict):
                        backs.append((b, p))
            db = get(d, "spec", "defaultBackend", "service")
            if isinstance(db, dict):
                backs.append((db, d.get("spec")))
            for b, p in backs:
                s = trouve("Service", ns, b.get("name"))
                if s is None:
                    if any(x[1].get("kind") == "Service" for x in self.objets):
                        self.ajouter(f, ATTENTION, ligne(p), "INGRESS-BACKEND", o,
                                     f"backend Service `{b.get('name')}` introuvable dans ce lot (namespace "
                                     f"`{ns}`) : 503/404 si il n'existe pas dans le cluster", "")
                    continue
                num = get(b, "port", "number")
                nom = get(b, "port", "name")
                sports = get(s[1], "spec", "ports") or []
                if num is not None and num not in {sp.get("port") for sp in sports}:
                    tps = {sp.get("targetPort") for sp in sports}
                    plus = " (c'est le targetPort : l'Ingress vise le port du SERVICE)" if num in tps else ""
                    self.ajouter(f, ERREUR, ligne(b.get("port")), "INGRESS-PORT", o,
                                 f"port {num} absent du Service `{b.get('name')}` (ports : "
                                 f"{sorted(sp.get('port') for sp in sports)}){plus}",
                                 "backend.service.port.number = spec.ports[].port du Service")
                if nom is not None and nom not in {sp.get("name") for sp in sports}:
                    self.ajouter(f, ERREUR, ligne(b.get("port")), "INGRESS-PORT", o,
                                 f"port nommé `{nom}` absent du Service `{b.get('name')}`", "")

        # NetworkPolicy : port du Service au lieu du port conteneur ; selector qui ne vise rien
        for f, d in self.objets:
            if d.get("kind") != "NetworkPolicy":
                continue
            ns = get(d, "metadata", "namespace") or ""
            o = f"NetworkPolicy/{get(d, 'metadata', 'name')}"
            sel = get(d, "spec", "podSelector", "matchLabels")
            visés = [p for p in pods if p[2] == ns and (sel is None or sel == {} or sous_ensemble(sel, p[3]))]
            if sel and not visés and any(p[2] == ns for p in pods):
                self.ajouter(f, ATTENTION, ligne(get(d, "spec"), "podSelector"), "NETPOL-CIBLE", o,
                             f"podSelector ({fmt_labels(sel)}) ne vise aucun pod du lot : la policy n'aura aucun "
                             f"effet, sans erreur", "")
            ports_cont = {port_num(cp.get("containerPort")) for p in visés for c in p[4] for cp in (c.get("ports") or [])}
            for r in get(d, "spec", "ingress") or []:
                for pr in (r.get("ports") or []) if isinstance(r, dict) else []:
                    port = pr.get("port") if isinstance(pr, dict) else None
                    if not isinstance(port, int) or not ports_cont or port in ports_cont:
                        continue
                    svc_port = [sp for _, s in svcs if (get(s, "metadata", "namespace") or "") == ns
                                for sp in (get(s, "spec", "ports") or []) if sp.get("port") == port]
                    plus = (" — c'est le port du SERVICE ; une policy filtre le port du CONTENEUR (targetPort)"
                            if svc_port else "")
                    self.ajouter(f, ERREUR, ligne(pr, "port"), "NETPOL-PORT", o,
                                 f"ingress autorise le port {port}, mais les pods visés écoutent sur "
                                 f"{sorted(ports_cont)}{plus} : flux bloqué SANS aucun message",
                                 f"port: {sorted(ports_cont)[0]}")

        # HPA vs replicas
        for f, d in self.objets:
            if d.get("kind") != "HorizontalPodAutoscaler":
                continue
            ref = get(d, "spec", "scaleTargetRef") or {}
            ns = get(d, "metadata", "namespace") or ""
            t = trouve(ref.get("kind"), ns, ref.get("name"))
            if t and "replicas" in (get(t[1], "spec") or {}):
                self.ajouter(t[0], ATTENTION, ligne(get(t[1], "spec"), "replicas"), "HPA-REPLICAS",
                             f"{ref.get('kind')}/{ref.get('name')}",
                             "replicas fixé alors qu'un HPA pilote cet objet : chaque apply écrase l'autoscaler",
                             "retirer replicas du fichier, puis `kubectl apply set-last-applied -f` sur l'objet "
                             "existant (sinon replicas retombe à 1)")

    def lancer(self):
        for f, d in self.objets:
            self.objet(f, d)
        self.coherence()


# --------------------------------------------------------------------------- entrées / sorties
def fichiers(args):
    for a in args:
        if a == "-":
            yield "<stdin>", sys.stdin.read()
        elif os.path.isdir(a):
            for racine, _, noms in sorted(os.walk(a)):
                for n in sorted(noms):
                    if n.endswith((".yaml", ".yml")):
                        p = os.path.join(racine, n)
                        with open(p, encoding="utf-8", errors="replace") as h:
                            yield p, h.read()
        else:
            with open(a, encoding="utf-8", errors="replace") as h:
                yield a, h.read()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = {a for a in sys.argv[1:] if a.startswith("--")}
    if not args:
        print(__doc__)
        return 3
    an = Analyse()
    for f, txt in fichiers(args):
        an.charger(f, txt)
    an.lancer()
    cs = an.constats
    if "--sans-info" in opts:
        cs = [c for c in cs if c["gravite"] != INFO]
    cs.sort(key=lambda c: (c["fichier"], ORDRE[c["gravite"]], c["ligne"]))
    n = {g: sum(1 for c in an.constats if c["gravite"] == g) for g in ORDRE}
    if "--json" in opts:
        print(json.dumps({"objets": len(an.objets), "compte": n, "constats": cs}, ensure_ascii=False, indent=1))
    else:
        courant = None
        for c in cs:
            if c["fichier"] != courant:
                courant = c["fichier"]
                print(f"\n=== {courant} ===")
            print(f"[{c['gravite']:<9}] L{c['ligne']:<4} {c['objet']:<32} {c['regle']}")
            print(f"            {c['message']}")
            if c["correctif"]:
                print(f"            → {c['correctif']}")
        print(f"\nObjets analysés : {len(an.objets)} | ERREUR : {n[ERREUR]} | ATTENTION : {n[ATTENTION]} "
              f"| INFO : {n[INFO]}")
        print("Rappel : analyse statique seulement. Confirmer avec `kubectl apply --dry-run=server` "
              "(champs inconnus, quotas, admissions, objets déjà présents).")
    return 2 if n[ERREUR] else (1 if n[ATTENTION] else 0)


if __name__ == "__main__":
    sys.exit(main())
