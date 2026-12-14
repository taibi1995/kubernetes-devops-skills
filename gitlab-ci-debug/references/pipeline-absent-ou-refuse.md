# Pipeline absent, skipped, refusé (0 job) ou job absent

## Sommaire
1. Trier en 10 secondes (Build > Pipelines)
2. Pipeline rouge avec ZÉRO job : la configuration est refusée
3. Aucune ligne dans Pipelines : workflow, fichier, [skip ci]
4. Pipeline présent, job absent : rules
5. Sources et variables de contexte
6. Doublons branche + MR, et les 3 workflows
7. Valider avant de pousser

---

## 1. Trier en 10 secondes

| Ce qu'on voit | Ce que ça veut dire | Où chercher |
|---|---|---|
| **Aucune ligne** dans Build > Pipelines | Le pipeline n'a jamais été créé | Fichier absent ou invalide, `workflow:rules` qui ne correspond pas (aucun message), projet sans CI activée |
| Pipeline **gris « skipped »**, 0 job | `[skip ci]` dans le message du commit pointé | `git log -1 --format=%B` |
| Pipeline **rouge, 0 job**, aucun log | Configuration REFUSÉE à la création | CI Lint : c'est le seul endroit qui nomme la cause |
| Pipeline présent, **un job manque** | Les rules du job ne correspondent pas (le job est absent, pas grisé) | Section 4 |
| Pipeline bloqué en **manual** | Un job manuel sous rules est bloquant par défaut | `allow_failure: true` sur les jobs manuels non bloquants |
| Deux pipelines par push | Branche + MR sans `workflow:rules` | Section 6 |

Trois absences se ressemblent et n'ont rien à voir : onglet vide (workflow), job absent (rules du job),
pipeline gris (skip ci). Toujours commencer par dire laquelle on observe.

## 2. Pipeline rouge avec ZÉRO job

GitLab a refusé la configuration : il n'y a ni job ni log à lire. La seule source de vérité est CI Lint
(Pipeline editor, `glab ci lint`, ou l'API `GET /projects/:id/ci/lint?dry_run=true&ref=<branche>`).

| Message (CI Lint) | Cause | Correctif |
|---|---|---|
| `chosen stage X does not exist; available stages are ...` | Stage non déclaré dans `stages:` (faute de frappe, ou template DAST qui veut `dast`) | Déclarer le stage. Sans `stages:`, seuls `.pre, build, test, deploy, .post` existent |
| `jobs config should contain at least one visible job` | Tous les jobs sont cachés (`.nom`) ou exclus | Un job visible qui fait `extends:` du job caché |
| `unknown keys` / `invalid property` / `Unknown key` | Faute de frappe (`scripts`, `stages` dans un job, variable posée à la racine du job) | Corriger ; une variable va sous `variables:` |
| `jobs:x config should implement the script:, run:, or trigger: keyword` | Job sans script (souvent un extends cassé) | Ajouter le script ou corriger le parent |
| `jobs:x:rules config should be an array` | `rules:` n'est pas une liste | `- if:` |
| `'a' job needs 'b' job, but 'b' was not added to the pipeline` | needs vers un job absent, exclu par ses rules dans CE contexte, ou caché | Corriger le nom ; `optional: true` si conditionnel ; viser le job visible |
| `needs cannot have more than 50 entries` | Trop de needs | Regrouper (un job d'agrégation) |
| `circular dependency detected` | Boucle dans needs | Casser la boucle |
| `extends ... unknown job` | Parent introuvable (le point compte, fichier non inclus) | Nom exact / include |
| `Invalid yaml syntax` | Tabulation, indentation, `:` non quoté | 2 espaces, quoter les valeurs avec `:` ou `#` |
| only/except + rules dans un job | Erreur de validation | Garder rules |
| `This job could not be created` | Matrice > 200 jobs | Réduire |
| `input 'x' is required` | Composant sans valeur pour un input sans défaut | Passer l'input |
| `include config from '/x.yml' not found` / `project not found` / 403 | Chemin, ref inexistant, droits (au moins Guest sur le projet de templates) | Corriger chemin/ref/droits |

Script statique : `python3 <skill>/scripts/check_gitlab_ci.py .gitlab-ci.yml` détecte la plupart de ces cas
hors ligne. Il ne voit pas le contenu des includes distants : confirmer avec CI Lint et **View merged YAML**.

## 3. Aucune ligne dans Pipelines

Ordre de vérification :
1. Le fichier s'appelle exactement `.gitlab-ci.yml`, à la racine, encodé en UTF-8, indenté avec des espaces,
   sur la branche poussée (ou le chemin personnalisé dans Settings > CI/CD). CI/CD activée pour le projet.
2. **`workflow:rules`** : si AUCUNE entrée ne correspond, aucun pipeline n'est créé, sans message et sans
   repli. Seuls `when: always` et `when: never` y sont permis.
   - Workflow avec seulement `merge_request_event` : un push sur une branche sans MR ne crée **jamais** de
     pipeline. Ajouter `- if: $CI_COMMIT_BRANCH` (ou la branche par défaut).
   - Workflow trop restrictif (MR + branche par défaut) : schedule, web, api et trigger d'une autre branche ne
     créent plus rien — la sauvegarde nocturne de `release/1.x` s'arrête en silence.
   - Règle `$CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS → never` : le pipeline de branche « disparaît »
     quand une MR est ouverte, c'est VOULU (le pipeline de MR tourne à la place, car `CI_COMMIT_BRANCH` n'y
     est pas définie).
3. **`[skip ci]`** (pipeline gris) :
   - c'est le message du commit POINTÉ par la ref qui compte : une branche créée depuis un commit `[skip ci]`
     est aussi sautée ;
   - motif reconnu `/\[(ci[ _-]skip|skip[ _-]ci)\]/i`, n'importe où dans le message, casse libre ;
   - `[no ci]` et `[skip actions]` (GitHub) n'ont AUCUN effet ;
   - `git push -o ci.skip` ne saute pas les pipelines de MR.
4. Schedule muet : il s'exécute avec les droits de son CRÉATEUR ; s'il a perdu l'accès à la branche protégée,
   le planning cesse sans message. Reprendre la propriété du schedule.
5. Tout est correct et rien ne vient : une politique de sécurité de groupe (pipeline execution policy) peut
   intervenir.

## 4. Pipeline présent, job absent

- **La première règle qui correspond gagne.** Si aucune ne correspond, le job n'est PAS ajouté (absent, pas
  grisé). Ordre : exclusions `when: never` d'abord, cas particuliers ensuite, cas par défaut en dernier.
- Couple d'exclusion : `- if: X` + `when: never`, puis `- when: on_success`. Sans la règle finale, le job ne
  tourne nulle part.
- Un `never` placé APRÈS une règle qui correspond déjà ne sert à rien ; une règle sans condition en tête rend
  les suivantes inatteignables.
- Les clés d'une même règle sont en ET ; pour un OU, écrire deux règles.
- Les rules sont évaluées à la CRÉATION du pipeline : une variable dotenv ou produite par un script n'existe
  pas encore (toujours faux). Une variable inexistante vaut faux.
- `changes` est TOUJOURS vrai sur un schedule, un lancement web/api, et au push d'une nouvelle branche ou d'un
  tag (pas de base de comparaison) : le combiner avec `if: $CI_PIPELINE_SOURCE == "push" || == "merge_request_event"`,
  ou `compare_to: 'refs/heads/main'`.
- `exists` teste les fichiers du DÉPÔT, jamais un artefact.
- Regex : `/.../` sans guillemets autour du motif, ancrée `^...$` (sinon `v1.0.0-rc1` correspond à un tag de
  release).
- Un job SANS rules ne tourne que dans les pipelines de branche et de tag, jamais dans un pipeline de MR.
- `when` : on_success (défaut), on_failure, always, manual, delayed (+ `start_in`), never.
- Matrice : la matrice est dépliée, PUIS chaque instance passe dans les rules. `rules:variables` ne filtre pas,
  il écrase.

**Job de débogage** (ne tourne que si un pipeline existe) : un job qui fait
`echo "$CI_PIPELINE_SOURCE $CI_COMMIT_BRANCH $CI_COMMIT_TAG $CI_MERGE_REQUEST_IID"`. Jamais `printenv`.
La simulation de CI Lint ne simule QU'UN push sur la branche par défaut : pour une MR, un tag ou une
feature branch, passer par ce job.

## 5. Sources et variables de contexte

| `CI_PIPELINE_SOURCE` | Déclencheur |
|---|---|
| `push` | push de branche ET de tag |
| `merge_request_event` | pipeline de MR |
| `schedule` | planning |
| `web` | bouton Run pipeline |
| `api` | API /pipeline (jeton personnel ou de projet) |
| `trigger` | trigger token |
| `pipeline` | multi-projet (aval) |
| `parent_pipeline` | enfant |
| autres | external_pull_request_event, chat |

- `CI_COMMIT_BRANCH` : définie dans TOUT pipeline de branche (push, schedule, web, api, trigger), ABSENTE en
  MR et sur un tag. En MR : `CI_MERGE_REQUEST_SOURCE_BRANCH_NAME`, `CI_MERGE_REQUEST_IID`.
- `if: $CI_COMMIT_BRANCH == "main"` porte sur la BRANCHE, pas sur la source : il accepte aussi le schedule
  nocturne et l'appel API sur main.
- `CI_OPEN_MERGE_REQUESTS` : défini seulement dans les pipelines de branche ou de MR quand une MR existe (4 au
  plus) ; vide si la MR est ouverte APRÈS le push.
- Tags : `CI_COMMIT_TAG`, `CI_COMMIT_REF_NAME`, `CI_COMMIT_REF_PROTECTED`.
- Variables d'un schedule : elles écrasent celles du job → mettre une valeur par défaut dans le job.

## 6. Doublons branche + MR, et les 3 workflows

Deux pipelines par push = comportement normal sans `workflow:rules` dès que des rules acceptent branches et
MR. Choisir UN workflow :

```yaml
# Hybride (le plus sûr) : MR si elle existe, sinon branche
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS
      when: never
    - if: $CI_COMMIT_BRANCH
    - if: $CI_COMMIT_TAG
```

| Workflow | Règles | Coût |
|---|---|---|
| Branche | `$CI_COMMIT_BRANCH` + tag | Pas de résultats « fusionnés » de MR |
| MR (recommandé par le cours) | MR + branche par défaut + tag | Pas de pipeline sur une branche sans MR ; un schedule/web/api visant une autre branche ne crée rien |
| Hybride | ci-dessus | Le plus simple à vivre |

Les exclusions (`wip-`, etc.) vont EN PREMIER. Un `never` placé avant la règle MR peut fermer le pipeline
de MR. Merge trains (Premium) : règle `$CI_MERGE_REQUEST_EVENT_TYPE == "merge_train"`.

Vérifier un pipeline en mode MR ET en mode push : correct en push, il peut ne rien lancer en MR.

## 7. Valider avant de pousser

- Pipeline editor : validation à la frappe, Visualize (needs), **View merged YAML** (indispensable avec
  include et extends).
- `glab ci lint` (valide le fichier local avec le validateur de GitLab, contrairement à yamllint qui ne voit
  ni stage inconnu ni clé mal orthographiée).
- API : `POST /projects/:id/ci/lint` avec `{"content": ...}`, ou `GET /projects/:id/ci/lint?dry_run=true&ref=X`
  (renvoie `merged_yaml` et la liste des includes). Jeton lu depuis une variable d'environnement, `read_api`.
- `gitlab-runner exec` a été RETIRÉ en Runner 17.0 : ne plus le conseiller (alternative locale : gitlabci-local,
  sans secrets ni artefacts des autres jobs).
- Ce que le lint ne voit pas : registres, identifiants, artefacts, scripts. Il ne remplace pas une exécution.
