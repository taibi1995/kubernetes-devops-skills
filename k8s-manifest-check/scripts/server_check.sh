#!/usr/bin/env bash
# server_check.sh — validation CÔTÉ SERVEUR d'un manifeste, sans rien modifier dans le cluster.
#
#   server_check.sh <fichier.yaml | dossier/ | -k overlay/> [--context <ctx>] [-n <namespace>]
#
# Étapes (lecture seule : dry-run=server n'écrit rien, diff ne fait que comparer) :
#   1. contexte et namespace visés (affichés pour éviter le mauvais cluster)
#   2. kubectl apply --dry-run=server : schéma complet, champs inconnus, admissions, quotas d'objets
#   3. kubectl diff : ce qui changerait réellement (code 0 = rien, 1 = des différences, ≥2 = erreur)
#
# Limites : le serveur s'arrête à la PREMIÈRE erreur de décodage de chaque objet (type faux, champ
# inconnu) — corriger et relancer jusqu'à ce qu'il ne reste rien. Il ne voit PAS un Service sans
# endpoints, un targetPort faux, une clé de ConfigMap absente, une NetworkPolicy sur le mauvais port :
# c'est le rôle de check_manifests.py. diff exige les mêmes droits RBAC qu'apply.
set -u
CIBLE=() ; CTX=() ; NS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -k) CIBLE=(-k "$2"); shift 2 ;;
    --context) CTX=(--context "$2"); shift 2 ;;
    -n|--namespace) NS=(-n "$2"); shift 2 ;;
    *) if [ -d "$1" ]; then CIBLE=(-R -f "$1"); else CIBLE=(-f "$1"); fi; shift ;;
  esac
done
[ ${#CIBLE[@]} -eq 0 ] && { echo "usage : $0 <fichier|dossier|-k overlay> [--context ctx] [-n ns]"; exit 3; }

echo "== Contexte : $(kubectl "${CTX[@]}" config current-context 2>/dev/null || echo '?')  ${NS[*]:-}"
if ! kubectl "${CTX[@]}" version --request-timeout=5s >/dev/null 2>&1; then
  echo "!! API injoignable : seule l'analyse statique (check_manifests.py) est possible."
  exit 4
fi

echo "== 1. kubectl apply --dry-run=server"
sortie=$(kubectl "${CTX[@]}" "${NS[@]}" apply --dry-run=server "${CIBLE[@]}" 2>&1); rc_dry=$?
echo "$sortie"
if [ $rc_dry -ne 0 ]; then
  echo "-> REFUSÉ par le serveur (code $rc_dry). Lire chaque message : objet -> chemin du champ -> valeur -> règle."
  echo "   Après correction, RELANCER : d'autres erreurs du même objet peuvent être masquées."
fi

echo "== 2. kubectl diff"
kubectl "${CTX[@]}" "${NS[@]}" diff "${CIBLE[@]}" 2>&1; rc_diff=$?
case $rc_diff in
  0) echo "-> aucune différence avec le cluster (apply ne changerait rien)" ;;
  1) echo "-> différences ci-dessus (objet nouveau compris). Ignorer generation et last-applied : lire le spec." ;;
  *) echo "-> diff en erreur (code $rc_diff) : chemin, Forbidden (RBAC) ou refus serveur" ;;
esac

[ $rc_dry -ne 0 ] && exit 2
[ $rc_diff -gt 1 ] && exit 2
exit 0
