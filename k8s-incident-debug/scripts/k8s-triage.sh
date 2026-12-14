#!/usr/bin/env bash
# k8s-triage.sh : photo de diagnostic d'un cluster Kubernetes, STRICTEMENT EN LECTURE SEULE.
# Suit la méthode en 4 niveaux : cluster -> nœud -> pod -> réseau.
#
# Usage : k8s-triage.sh [namespace]
#   sans namespace : vue globale du cluster (tous namespaces)
#   avec namespace : vue globale + détail des pods en anomalie et des Services du namespace
#
# Aucune commande de ce script ne modifie le cluster (get / describe / logs / events / top uniquement).

set -uo pipefail

NS="${1:-}"
REQ_TIMEOUT="--request-timeout=15s"
K="kubectl $REQ_TIMEOUT"

section() { printf '\n==================== %s ====================\n' "$*"; }
run() { printf '\n$ %s\n' "$*"; eval "$*" 2>&1 | head -n "${MAX_LINES:-60}"; }

command -v kubectl >/dev/null 2>&1 || { echo "kubectl introuvable dans le PATH"; exit 1; }

section "NIVEAU 1 : CLUSTER"
run "kubectl config current-context"
if ! $K cluster-info >/dev/null 2>&1; then
  run "$K cluster-info"
  cat <<'EOF'

>>> L'API server ne répond pas. Le diagnostic depuis ce poste s'arrête ici.
    1. Vérifier le contexte et l'adresse ci-dessus (localhost:8080 = pas de kubeconfig).
    2. Sinon, en SSH sur le control plane :
       sudo crictl ps -a | grep -E 'apiserver|etcd|scheduler|controller'
       sudo journalctl -u kubelet --since "10 min ago" --no-pager | grep -i error | tail -30
       Voir references/niveau1-cluster-control-plane.md
EOF
  exit 2
fi
run "$K cluster-info"
run "$K get --raw='/readyz?verbose' | grep -E '\[-\]' || echo 'readyz : tous les contrôles [+] OK'"
run "$K get nodes -o wide"
run "$K get pods -n kube-system -o wide | grep -vE 'Running|Completed' || echo 'kube-system : tous les pods Running/Completed'"
run "$K get pods -n kube-system -o custom-columns=NAME:.metadata.name,RESTARTS:.status.containerStatuses[*].restartCount --no-headers | awk '{split(\$2,a,\",\"); for(i in a) if (a[i]+0>5) {print \"RESTARTS élevés : \" \$0; break}}'"

section "NIVEAU 2 : NŒUDS"
NOT_READY=$($K get nodes --no-headers 2>/dev/null | awk '$2!="Ready"{print $1}')
if [ -n "$NOT_READY" ]; then
  for n in $NOT_READY; do
    run "$K describe node $n | sed -n '/^Taints:/,/^Unschedulable/p;/^Conditions:/,/^Addresses:/p'"
    run "$K get lease $n -n kube-node-lease -o jsonpath='{.spec.renewTime}{\"\\n\"}'"
  done
else
  echo "Tous les nœuds sont Ready."
fi
echo; echo '$ conditions de pression et taints par nœud'
$K get nodes -o jsonpath='{range .items[*]}{.metadata.name}{":"}{range .status.conditions[?(@.status=="True")]}{" "}{.type}{"=True"}{end}{"  taints="}{.spec.taints[*].key}{"\n"}{end}' 2>&1 | sed 's/ Ready=True//' 
run "$K top nodes 2>&1 || echo '(metrics-server indisponible)'"

section "NIVEAU 3 : PODS EN ANOMALIE"
if [ -n "$NS" ]; then SCOPE="-n $NS"; else SCOPE="-A"; fi
run "$K get pods $SCOPE -o wide | grep -vE '\sRunning\s|\sCompleted\s' || echo 'Aucun pod hors Running/Completed'"
run "$K get pods $SCOPE --no-headers | awk '{r=(\"$SCOPE\"==\"-A\")?\$5:\$4; if (r+0>3) print}' | head -20"
if kubectl events --help >/dev/null 2>&1; then
  MAX_LINES=40 run "$K events $SCOPE --types=Warning"
else
  MAX_LINES=40 run "$K get events $SCOPE --field-selector type=Warning --sort-by=.lastTimestamp | tail -40"
fi
run "$K get deploy $SCOPE --no-headers | awk '{for(i=1;i<=NF;i++) if (\$i ~ /^[0-9]+\/[0-9]+\$/) {split(\$i,a,\"/\"); if (a[1]!=a[2]) print; break}}' | sed '1i Deployments incomplets (READY x/y avec x<y) :'"

if [ -n "$NS" ]; then
  BAD_PODS=$($K get pods -n "$NS" --no-headers 2>/dev/null | awk '$3!="Running" && $3!="Completed" {print $1} $3=="Running" {split($2,a,"/"); if (a[1]!=a[2]) print $1}' | sort -u | head -5)
  for p in $BAD_PODS; do
    section "DÉTAIL POD $NS/$p"
    MAX_LINES=80 run "$K describe pod $p -n $NS | sed -n '/^Containers:/,\$p'"
    PHASE=$($K get pod "$p" -n "$NS" -o jsonpath='{.status.phase}')
    SCHED=$($K get pod "$p" -n "$NS" -o jsonpath='{.spec.nodeName}')
    if [ "$PHASE" = "Pending" ] && [ -z "$SCHED" ]; then
      echo ">>> Pod non planifié : pas de logs possibles, lire FailedScheduling ci-dessus (references/niveau3-pending.md)"
      continue
    fi
    for c in $($K get pod "$p" -n "$NS" -o jsonpath='{.spec.initContainers[*].name} {.spec.containers[*].name}'); do
      MAX_LINES=30 run "$K logs $p -n $NS -c $c --previous --tail=30 2>&1 || true"
      MAX_LINES=30 run "$K logs $p -n $NS -c $c --tail=30 2>&1 || true"
    done
    run "$K get pod $p -n $NS -o jsonpath='{range .status.containerStatuses[*]}{.name}{\" lastExit=\"}{.lastState.terminated.exitCode}{\" reason=\"}{.lastState.terminated.reason}{\" msg=\"}{.lastState.terminated.message}{\"\\n\"}{end}'"
  done
fi

section "NIVEAU 4 : RÉSEAU"
run "$K get pods -n kube-system -l k8s-app=kube-dns -o wide"
run "$K get pods -n kube-system -l k8s-app=kube-proxy -o wide 2>&1 | grep -vE '\sRunning\s' || echo 'kube-proxy : tous Running (ou absent si CNI remplace kube-proxy)'"
if [ -n "$NS" ]; then
  run "$K get svc -n $NS -o wide"
  for s in $($K get svc -n "$NS" -o jsonpath='{.items[?(@.spec.selector)].metadata.name}'); do
    EPS=$($K get endpointslices -n "$NS" -l kubernetes.io/service-name="$s" -o jsonpath='{.items[*].endpoints[*].addresses[*]}' 2>/dev/null)
    if [ -z "$EPS" ]; then
      echo ">>> Service $s : AUCUN endpoint (selector sans correspondance, pods non Ready, ou autre namespace)"
      run "$K get svc $s -n $NS -o jsonpath='{.spec.selector}{\"  ports=\"}{.spec.ports}{\"\\n\"}'"
    else
      echo "Service $s : endpoints = $EPS"
    fi
  done
  run "$K get networkpolicies -n $NS"
  run "$K get pods -n $NS --show-labels"
fi

section "FIN : photo de triage terminée (aucune modification effectuée)"
