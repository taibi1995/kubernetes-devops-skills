#!/usr/bin/env bash
# Installe les skills dans ~/.claude/skills (liens symboliques : un `git pull` suffit pour les mettre à jour).
# Usage : ./install.sh            -> installe tous les skills
#         ./install.sh --copie    -> copie au lieu de lier
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
mkdir -p "$DEST"
for d in "$SRC"/*/; do
  [ -f "$d/SKILL.md" ] || continue
  nom=$(basename "$d")
  if [ "${1:-}" = "--copie" ]; then rm -rf "${DEST:?}/$nom"; cp -r "$d" "$DEST/$nom"
  else ln -sfn "$d" "$DEST/$nom"; fi
  echo "✓ $nom → $DEST/$nom"
done
echo "Redémarre Claude Code : les skills se déclenchent seuls selon ta demande."
