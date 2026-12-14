# Job pending / stuck, runners

## Sommaire
1. Les 6 causes, dans l'ordre
2. Lire le message affiché
3. Vérifier côté runner (admin)
4. Tags : où ils vivent vraiment
5. Exécuteurs, config.toml et durcissement
6. Lenteur (le job démarre mais tout est long)

---

## 1. Les 6 causes, dans l'ordre

| # | Cause | Preuve | Correctif |
|---|---|---|---|
| 1 | Tags incompatibles | Le runner doit avoir **TOUS** les tags du job (Settings > CI/CD > Runners, ou `tag_list` du job) | Aligner les tags (côté serveur, voir §4) |
| 2 | Runner offline | Pastille grise ; `gitlab-runner verify` | Redémarrer, jeton glrt valide |
| 3 | Quota épuisé / file saturée | gitlab.com : Settings > Usage Quotas (Free = 400 min/mois sur runners hébergés) ; « Identity verification is required » | Vérifier son identité (e-mail, téléphone, paiement) ou utiliser son propre runner |
| 4 | Runners occupés | Pending sans « stuck », attente qui finit par passer | Augmenter `concurrent` (et `limit`) ou ajouter des runners |
| 5 | Job sans tag, runner « Run untagged jobs: No » | Le job n'a aucun tag | Ajouter le tag du runner, ou autoriser les jobs sans tag |
| 6 | Runner **protégé**, branche non protégée | Ça marche sur main, pas sur les feature branches | Normal pour un runner de déploiement ; sinon runner non protégé pour la CI ordinaire |

Autres : « Instance runners are disabled » pour le projet ou le groupe ; runner de projet non assigné.

**Ne jamais** ajouter `stuck_pending_no_matching_runners` dans `retry:when` : c'est une erreur de
configuration, relancer ne fera pas apparaître de runner.

## 2. Lire le message affiché

- « This job is stuck because ... no active runners online, no runners for the protected branch, or no runners
  that match all of the job's tags » → causes 1, 2 ou 6.
- « ... the project doesn't have any runners online assigned to it » → aucun runner (cause 2, ou instance
  runners désactivés).
- « ... don't have any active runners that can run this job » → tags / protection.
- Pending SANS « stuck » → runners occupés ou quota (3, 4).
- Statut `waiting_for_resource` → un `resource_group` est pris par un autre job (déploiement en cours) : normal.
- Pending puis échec → runner offline au moment de la prise.

## 3. Vérifier côté runner (admin du runner)

```bash
systemctl status gitlab-runner
gitlab-runner verify            # erreur de jeton → nouveau jeton glrt- depuis l'interface
gitlab-runner list
journalctl -u gitlab-runner -n 200 --no-pager     # ou docker logs gitlab-runner / kubectl logs -n gitlab-runner
```
`gitlab-runner run-single` sert à reproduire, en test seulement. Redémarrer (`systemctl restart`) est une
action : la proposer et attendre l'accord.

## 4. Tags : où ils vivent vraiment

- Les tags vivent CÔTÉ SERVEUR : les modifier dans l'interface ou par l'API (`PUT /runners/:id` avec
  `tag_list`).
- NE PAS ré-enregistrer un runner pour changer ses tags : avec un jeton `glrt-` (16.0+), `--tag-list` de
  `register` est IGNORÉ. Le `--registration-token` est déprécié, retrait prévu en 20.0.
- Enregistrer avec `--run-untagged=false` pour les runners spécialisés et une image par défaut épinglée.
- Multi-OS : `tags: [$RUNNER_TAG]` dans une matrice suppose des runners portant ces tags (gitlab.com :
  `saas-macos-medium-m1`, `saas-windows-medium-amd64`).

## 5. Exécuteurs, config.toml et durcissement

Exécuteurs : docker (standard), docker+machine (autoscaling), shell (aucune isolation, `image:` ignorée),
kubernetes, ssh. Sans `image:` dans le job, c'est l'image par défaut du runner (`[runners.docker] image`, ou
ruby sur gitlab.com) → `command not found` chez un collègue dont le runner diffère.

`config.toml` : `concurrent` (jobs simultanés), `check_interval`, `pull_policy` (always / if-not-present /
never, ou liste de repli), `privileged`, `volumes`, `limit` par runner.

Revue de sécurité (le script le fait : `check_gitlab_ci.py /etc/gitlab-runner/config.toml`) :

| Réglage | Risque | Cible |
|---|---|---|
| `privileged = true` | Évasion vers l'hôte, lecture des secrets des jobs voisins | `false` ; kaniko ; ou `services_privileged` + `allowed_privileged_services = ["docker:*-dind-rootless"]` |
| `/var/run/docker.sock` dans `volumes` | Tout job pilote le démon PARTAGÉ (`docker ps`, `inspect` des voisins) | Retirer. Un service dind = un démon par job ; le socket hôte = un seul pour tous |
| `cap_drop` absent | Capacités inutiles | `cap_drop = ["ALL"]`, puis `cap_add` minimal (kaniko : CHOWN, DAC_OVERRIDE, FOWNER) |
| `security_opt` | Escalade | `["no-new-privileges:true"]` |
| `allowed_images` absent | = `["**"]`, toute image autorisée | Lister les registres (refus : `image is not allowed`) |
| `pull_policy = if-not-present` sur runner partagé | Un job réutilise une image PRIVÉE en cache sans droit | `always` |
| Clés S3 du cache en clair | Fuite | `AuthenticationType = "iam"` ou env du service |

Séparer les runners par niveau de confiance : public/fork (non fiable), interne (groupe), déploiement
(runner de projet PROTÉGÉ, tags `deploy`, `limit = 1`, `allowed_images`). Désactiver les shared runners sur
les projets sensibles.

Pannes après durcissement (une dépendance implicite apparaît : la documenter, ne pas rouvrir) :
- `image is not allowed` → image hors `allowed_images` ;
- `Cannot connect to the Docker daemon` → dind sans privileged (ou service absent de la liste) ;
- kaniko `chown /etc/gshadow: operation not permitted` → `cap_add` CHOWN, DAC_OVERRIDE, FOWNER ;
- Buildah `unshare(CLONE_NEWUSER): Operation not permitted` → `security_opt = ["seccomp:unconfined"]` SEUL sur
  un runner de build dédié ; ajouter `apparmor:unconfined` casse Ubuntu 24.04 (`can't open /proc/self/setgroups`) ;
- deploy qui ne démarre plus → runner protégé + branche non protégée.

## 6. Lenteur

Pull de l'image à chaque job (image lourde, `pull_policy`), installation des dépendances à chaque job (le
cache est le premier levier), runners partagés saturés, matrice qui ne fait rien varier (vérifier
`Using docker image` dans chaque job), stages au lieu de `needs` (on attend tout le stage précédent).
