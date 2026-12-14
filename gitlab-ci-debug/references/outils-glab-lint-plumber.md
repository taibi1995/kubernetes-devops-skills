# Outils : glab, CI Lint, API, Plumber

## 1. glab (CLI officielle)

glab n'ajoute aucun droit : il agit avec ceux du compte. Un 403 dans le navigateur est un 403 dans glab.

- Connexion : `glab auth login --hostname <instance>` (scopes `api` + `write_repository` pour tout faire ;
  `read_api` suffit pour diagnostiquer) ou variable `GITLAB_TOKEN` ; instance auto-hébergée : `GITLAB_HOST`.
- `glab auth status` : `401 ... No token provided` = pas de jeton, ou jeton expiré/révoqué.
- `-R groupe/projet` pour viser un autre dépôt.

| LECTURE (le skill peut les lancer en mode assisté) | MODIFIE (proposer, attendre l'accord) |
|---|---|
| `glab ci list`, `glab ci get`, `glab ci status`, `glab ci view` (interactif) | `glab ci retry`, `glab ci run`, `glab ci cancel`, `glab ci delete`, `glab ci trigger` |
| `glab ci trace <job>` (log ; attention aux secrets affichés) | `glab variable set/update/delete` |
| `glab ci lint` (valide le fichier local) | `glab schedule run/create/delete` |
| `glab variable list` (noms et drapeaux ; ne jamais afficher une valeur) | `glab mr merge/approve`, `glab release create` |
| `glab api <chemin>` en GET | `glab api -X POST/PUT/DELETE ...` |
| `glab schedule list`, `glab mr view` | |

Script fourni : `python3 <skill>/scripts/gl_triage.py [-R groupe/projet] [PIPELINE_ID]` (GET uniquement,
secrets connus masqués).

## 2. API utiles (GET, jeton lu depuis une variable d'environnement, jamais en dur)

| Question | Requête |
|---|---|
| Derniers pipelines | `projects/:id/pipelines?per_page=5` |
| Jobs d'un pipeline | `projects/:id/pipelines/:pid/jobs?include_retried=true` (`failure_reason`, `tag_list`) |
| Log d'un job | `projects/:id/jobs/:jid/trace` |
| Lint + YAML fusionné | `projects/:id/ci/lint?dry_run=true&ref=<branche>` (`merged_yaml`, `includes`) |
| Valider un contenu | `POST projects/:id/ci/lint` `{"content": ...}` (ne crée rien) |
| Variables (drapeaux) | `projects/:id/variables` → `{key, protected, masked}` (Maintainer) |
| Branches / tags protégés | `projects/:id/protected_branches`, `protected_tags` |
| Job token | `projects/:id/job_token_scope`, `.../allowlist` |
| Runners du projet | `projects/:id/runners` |
| Déploiements | `projects/:id/deployments?environment=production` |
| Gel | `projects/:id/freeze_periods` |

## 3. Plumber (scanner de sécurité de pipelines GitLab et GitHub)

- Score 0-100 et lettre : A ≥ 90, B 71-89, C 51-70, D 31-50, E ≤ 30 ; chemins d'attaque (entrée → job → ce
  qu'il atteint) + findings individuels (30 points au plus). Seul un chemin Critical force E.
- Jeton OBLIGATOIRE, même sur un dépôt public (GitLab : `read_api` + `read_repository`, rôle Maintainer pour
  lire la protection de branche). Sans jeton : `Status: INCOMPLETE`, code 3 — un score absent n'est pas un bon
  score.
- Codes de sortie : 0 OK, 1 seuil non atteint, 2 erreur (jeton, config, réseau), 3 incomplet (prime sur le
  seuil). Seuil par défaut `--min-points 100` : le moindre finding échoue (« FAILED » malgré un A = normal) ;
  `--min-score B`. `--threshold` est déprécié.
- `plumber version` (pas `--version`) ; `plumber analyze --gitlab-url URL --project groupe/projet --branch X
  --score-point` ; `plumber explain 412` (hors ligne), `plumber explain -a 1` (chemin n°1 du dernier scan).
- Premières corrections : ISSUE-103 image non épinglée par digest ; ISSUE-404 include sur une branche ;
  ISSUE-501 branche par défaut non protégée (505 protection non conforme) ; ISSUE-412 Docker-in-Docker.
  Autres : 101 source d'image non autorisée, 102 tag interdit, 203 debug trace, 302 `secrets: inherit`,
  410 job de sécurité affaibli, 414 composant de source non autorisée, 421 publication par jeton statique au
  lieu d'OIDC, 504 pas de règle d'approbation, 601 pas de projet de politique.
- `.plumber.yaml` schéma 2.0 (`gitlab.controls`) ; surcouche `extends: plumber:default` : ses LISTES REMPLACENT
  celles de la base (`includePlumberDefaults: true`) ; `plumber config validate|resolve|migrate`.
- Composant : `gitlab.com/getplumber/plumber/plumber@v0.7.2` (avec le `v` ; mieux : SHA + commentaire). Son
  stage par défaut `.pre` NE TOURNE PAS s'il n'y a aucun job dans un stage normal → `stage: test`. Jeton
  masqué, limité à l'environnement `plumber`. `mr_comment`/`badge` exigent le scope `api`.
- Job manuel : image épinglée + `entrypoint: [""]` (sinon `/plumber` reçoit le script en argument),
  `artifacts: when: always`, `reports: sast: gl-sast-report.json`.
- `--controls` / `--skip-controls` : pour isoler une correction, jamais laissés en CI.
- PBOM (`--pbom`, `--pbom-cyclonedx` → `trivy sbom` / `grype sbom:`) = inventaire du pipeline.
- Dépannage : `INCOMPLETE`/`degraded` → jeton ; `NOTHING CHECKED` → config sans section GitLab ;
  `legacy config schema` → `plumber config migrate` ; deux pipelines → workflow:rules.

## 4. Autres

- poutine : `poutine analyze_local . -s gitlab` (ne voit ni forks ni runners).
- Pipeline editor : Validate, Visualize, View merged YAML.
- VS Code GitLab Workflow : validation dans l'éditeur.
