#!/usr/bin/env bash
# Bulletin de santé d'un cluster Kubernetes — STRICTEMENT EN LECTURE SEULE.
# Usage : bulletin_sante.sh [--context <ctx>] [--sans-etcd]
# Couvre : nœuds et conditions, réservations (requests/allocatable), plan de contrôle (/readyz),
# consommation (metrics-server), events Warning, pods en anomalie, etcd (si pod statique visible),
# échéance du certificat servi par l'API, appels à des API dépréciées.
# Code de sortie : 0 = rien d'anormal vu, 1 = au moins une anomalie, 4 = API injoignable.
set -uo pipefail

CTX=(); SANS_ETCD=0
while [ $# -gt 0 ]; do
  case "$1" in
    --context) CTX=(--context "$2"); shift 2 ;;
    --sans-etcd) SANS_ETCD=1; shift ;;
    -h|--help) sed -n 2,7p "$0"; exit 0 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done
k() { kubectl "${CTX[@]}" "$@"; }
ANOM=0
titre() { printf '\n=== %s ===\n' "$1"; }
alerte() { printf '  [!] %s\n' "$1"; ANOM=1; }
ok() { printf '  [ok] %s\n' "$1"; }

titre "Contexte"
echo "  contexte : $(k config current-context 2>/dev/null || echo '?')"
if ! k get --raw=/readyz >/dev/null 2>&1; then
  echo "  API injoignable : vérifier contexte/adresse (localhost:8080 = pas de kubeconfig), puis le nœud du control plane"
  exit 4
fi
k version 2>/dev/null | sed 's/^/  /'

titre "1. Nœuds"
k get nodes -o wide 2>&1 | sed 's/^/  /'
# conditions anormales : Ready != True, ou une pression == True
COND=$(k get nodes -o jsonpath='{range .items[*]}{.metadata.name}{range .status.conditions[*]}{" "}{.type}={.status}{end}{"\n"}{end}' 2>/dev/null |
  while read -r n rest; do
    for c in $rest; do
      t=${c%%=*}; v=${c#*=}
      if { [ "$t" = Ready ] && [ "$v" != True ]; } || { [ "$t" != Ready ] && [ "$v" = True ]; }; then
        echo "$n : $t=$v (kubectl describe node $n → Conditions, Reason/Message)"
      fi
    done
  done)
if [ -n "$COND" ]; then echo "$COND" | sed 's/^/  [!] /'; ANOM=1
else ok "toutes les conditions de nœud sont saines (Ready=True, pressions=False)"; fi

titre "2. Réservations par nœud (requests / allocatable ; >80 % = plus de place pour de nouveaux pods)"
for n in $(k get nodes -o name 2>/dev/null); do
  k describe "$n" 2>/dev/null | awk -v n="${n#node/}" '
    /^Allocated resources:/ {a=1; next}
    a && $1=="cpu" {printf "  %-28s cpu requests %s %s", n, $2, $3}
    a && $1=="memory" {printf " | memory requests %s %s\n", $2, $3; a=0}'
done
echo "  (des limits > 100 % sont normales : seules les requests réservent)"

titre "3. Plan de contrôle"
if k get --raw='/readyz?verbose' 2>/dev/null | grep -q '^\[-\]'; then
  k get --raw='/readyz?verbose' 2>/dev/null | grep '^\[-\]' | sed 's/^/  [!] /'; ANOM=1
else ok "/readyz : tous les sous-systèmes [+]"; fi
k get pods -n kube-system -l tier=control-plane -o wide 2>/dev/null | sed 's/^/  /' || true

titre "4. Consommation (metrics-server)"
if k top nodes 2>/dev/null | sed 's/^/  /'; then
  echo "  -- 5 pods les plus gourmands en mémoire (working set) :"
  k top pods -A --sort-by=memory 2>/dev/null | head -6 | sed 's/^/  /'
else
  echo "  kubectl top indisponible : metrics-server probablement absent (pas une panne ; kind n'en a pas)"
fi

titre "5. Pods en anomalie (hors Running/Completed)"
PB=$(k get pods -A --no-headers 2>/dev/null | awk '$4!="Running" && $4!="Completed" && $4!="Succeeded"')
if [ -n "$PB" ]; then echo "$PB" | sed 's/^/  [!] /'; ANOM=1; else ok "aucun"; fi
RS=$(k get pods -A --no-headers 2>/dev/null | awk '$5+0>=5 {print}')
[ -n "$RS" ] && { echo "  -- pods avec ≥5 redémarrages :"; echo "$RS" | sed 's/^/  [!] /'; ANOM=1; }

titre "6. Events Warning récents (rétention ~1 h : l'absence d'event ne prouve rien)"
W=$(k events -A --types=Warning 2>/dev/null | tail -15)
if [ -n "$W" ] && [ "$(echo "$W" | wc -l)" -gt 1 ]; then echo "$W" | sed 's/^/  /'; ANOM=1; else ok "aucun"; fi

if [ "$SANS_ETCD" = 0 ]; then
  titre "7. etcd (pod statique, lecture seule)"
  EP=$(k get pods -n kube-system -l component=etcd -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
  if [ -n "$EP" ]; then
    E=(k exec -n kube-system "$EP" -- etcdctl --cacert=/etc/kubernetes/pki/etcd/ca.crt
       --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key
       --endpoints=https://127.0.0.1:2379)
    H=$("${E[@]}" endpoint health --cluster 2>&1); echo "$H" | sed 's/^/  /'
    echo "$H" | grep -qiE 'unhealthy|deadline|failed' && { echo "  [!] membre etcd en échec"; ANOM=1; }
    "${E[@]}" endpoint status --cluster -w table 2>&1 | sed 's/^/  /'
    echo "  (à lire : un seul IS LEADER, RAFT INDEX identiques, DB SIZE loin du QUOTA ;"
    echo "   PERCENTAGE NOT IN USE élevé sur une grosse base = défragmentation à planifier, membre par membre)"
    AL=$("${E[@]}" alarm list 2>&1)
    if [ -n "$AL" ]; then echo "$AL" | sed 's/^/  [!] alarme : /'; ANOM=1; else ok "aucune alarme etcd"; fi
  else
    echo "  pas de pod etcd visible (cluster managé, etcd externe ou k3s/SQLite) : section ignorée"
  fi
fi

titre "8. Certificat servi par l'API server"
SRV=$(k config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null)
HP=${SRV#https://}; HP=${HP%%/*}
if command -v openssl >/dev/null && [ -n "$HP" ]; then
  FIN=$(echo | timeout 5 openssl s_client -connect "$HP" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [ -n "$FIN" ]; then
    J=$(( ( $(date -d "$FIN" +%s) - $(date +%s) ) / 86400 ))
    if [ "$J" -lt 30 ]; then alerte "certificat apiserver expire dans $J jours ($FIN) → kubeadm certs renew"; else ok "certificat apiserver valable encore $J jours ($FIN)"; fi
    echo "  (les autres certificats du plan de contrôle : sudo kubeadm certs check-expiration, sur le nœud)"
  else echo "  lecture impossible depuis ce poste"; fi
fi

titre "9. API dépréciées appelées depuis le démarrage de l'apiserver"
M=$(k get --raw /metrics 2>/dev/null | grep '^apiserver_requested_deprecated_apis' | grep -v ' 0$' || true)
RETRAIT=$(echo "$M" | grep -v 'removed_release=""' | grep . || true)
SANS=$(echo "$M" | grep 'removed_release=""' || true)
if [ -n "$RETRAIT" ]; then
  echo "$RETRAIT" | sed 's/^/  [!] retrait programmé : /'; ANOM=1
  echo "  → trouver le client (audit apiserver, annotation k8s.io/deprecated) et migrer AVANT la montée de version"
fi
[ -n "$SANS" ] && echo "$SANS" | sed 's/^/  [i] dépréciée sans retrait prévu : /'
[ -z "$M" ] && ok "aucune (ou métrique non lisible avec ces droits)"

titre "Verdict"
[ "$ANOM" = 0 ] && echo "  Rien d'anormal vu par ce bulletin (infrastructure probablement saine)." \
                || echo "  Anomalies signalées par [!] : à analyser avant toute intervention."
exit "$ANOM"
