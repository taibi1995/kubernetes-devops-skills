#!/usr/bin/env bash
# Prépare la démo : cluster kind + panne réseau de l'acte 2. Durée : ~2 min (téléchargement de postgres la 1re fois).
set -euo pipefail
cd "$(dirname "$0")"
CTX="${CTX:-kind-skill-lab}"
if ! kubectl config get-contexts -o name | grep -qx "$CTX"; then
  kind create cluster --name "${CTX#kind-}"
fi
K="kubectl --context $CTX"
$K delete networkpolicy allow-dns-egress -n commandes --ignore-not-found >/dev/null 2>&1 || true
$K apply -f incident-reseau.yaml
$K -n data rollout status deploy/postgres --timeout=300s
$K -n commandes rollout status deploy/api-commandes --timeout=120s
sleep 10
echo; echo "Panne en place. Ce que verra le public :"
$K -n commandes get pods
$K -n commandes logs deploy/api-commandes --tail=2
