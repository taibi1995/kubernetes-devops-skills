#!/usr/bin/env bash
# Sauvegarde etcd pour un control plane kubeadm — à lancer EN ROOT sur le nœud (cron/systemd timer).
# Prend un snapshot, REFUSE un snapshot vide ou illisible (etcdutl, pas etcdctl), applique la rétention.
# Ne copie pas hors du nœud : ajouter l'envoi chiffré (ex. gpg + rclone/aws s3 cp) à la fin, c'est obligatoire.
# Prérequis : etcdctl + etcdutl de la version du cluster, jq.
set -euo pipefail

DOSSIER="${DOSSIER:-/var/backups/etcd}"
RETENTION_JOURS="${RETENTION_JOURS:-7}"
PKI="${PKI:-/etc/kubernetes/pki/etcd}"
ENDPOINT="${ENDPOINT:-https://127.0.0.1:2379}"
FICHIER="${DOSSIER}/etcd-$(hostname -s)-$(date +%Y%m%d-%H%M%S).db"

umask 077                                   # le snapshot contient tous les Secrets du cluster
install -d -m 0700 "$DOSSIER"

etcdctl --endpoints="$ENDPOINT" \
  --cacert="$PKI/ca.crt" --cert="$PKI/healthcheck-client.crt" --key="$PKI/healthcheck-client.key" \
  snapshot save "$FICHIER"

# etcdctl snapshot status n'existe plus (3.6+) et sortirait en 0 : on vérifie avec etcdutl.
CLES=$(etcdutl snapshot status "$FICHIER" -w json | jq -r '.totalKey // 0')
if [ "${CLES}" -le 0 ]; then
  echo "ECHEC : snapshot vide ou illisible : $FICHIER" >&2
  exit 1
fi
etcdutl snapshot status "$FICHIER" -w table
ls -l "$FICHIER"

# Rétention locale (la copie distante a sa propre rétention)
find "$DOSSIER" -name 'etcd-*.db' -mtime +"$RETENTION_JOURS" -delete
find "$DOSSIER" -name 'etcd-*.db.part' -mmin +60 -print -delete   # sauvegardes interrompues

echo "OK : $FICHIER ($CLES clés). Penser à la copie chiffrée hors du nœud et au test de restauration mensuel."
