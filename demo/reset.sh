#!/usr/bin/env bash
# Remet la démo à zéro (supprime les namespaces de l'acte 2 et le fichier corrigé de l'acte 1).
set -u
cd "$(dirname "$0")"
CTX="${CTX:-kind-skill-lab}"
kubectl --context "$CTX" delete ns commandes data --ignore-not-found
rm -f deploy-a-verifier.corrige.yaml
echo "Relance ./preparer.sh pour rejouer la démo."
