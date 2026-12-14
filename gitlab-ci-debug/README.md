# 🦊 gitlab-ci-debug

**Un skill Claude qui diagnostique, vérifie et sécurise les pipelines GitLab CI/CD, avec la méthode d'un ingénieur DevOps : trouver où le pipeline s'est arrêté, prouver la cause, corriger la source sans rien affaiblir.**

![Règles](https://img.shields.io/badge/règles_statiques-135-FC6D26?logo=gitlab&logoColor=white)
![Tests](https://img.shields.io/badge/tests-28%2F28-3FB950)
![Couverture](https://img.shields.io/badge/couverture_des_règles-135%2F135-3FB950)
![Testé sur](https://img.shields.io/badge/testé_sur-gitlab.com-FC6D26)

🎬 **Trois vidéos :**

| Vidéo | Durée | Contenu |
|---|---|---|
| [Comment ça marche](../demo/video/gitlab-ci-debug-comment-ca-marche.mp4) | 1 min 48 | Ce que contient le skill, quand il se déclenche, la chaîne en 4 étapes, l'arbre de décision, les 3 modes, les 2 scripts, les garde-fous, les preuves |
| [Démo : pipeline refusé](../demo/video/demo-gitlab-ci-debug.mp4) | 1 min 34 | Lab 18 sur gitlab.com : rouge sans job → diagnostic par CI Lint → correctif → pipeline vert avec pipeline enfant |
| [Démo : job bloqué](../demo/video/demo-gitlab-lab11-pending.mp4) | 1 min 10 | Lab 11 sur gitlab.com : aucun pipeline (workflow) puis job `pending` (tag de runner) → corrigés dans l'ordre → vert |

---

## Sommaire

- [Ce que fait le skill](#ce-que-fait-le-skill)
- [Comment il raisonne : la chaîne en 4 étapes](#comment-il-raisonne--la-chaîne-en-4-étapes)
- [Comment se déroule une session](#comment-se-déroule-une-session)
- [Les 3 façons de s'en servir](#les-3-façons-de-sen-servir)
- [Les scripts](#les-scripts)
- [Ce que vérifie l'analyse statique (135 règles)](#ce-que-vérifie-lanalyse-statique-135-règles)
- [Ce qu'il refuse de faire](#ce-quil-refuse-de-faire)
- [Tests : comment le skill a été vérifié](#tests--comment-le-skill-a-été-vérifié)
- [Limites](#limites)
- [Structure et sources](#structure-et-sources)

---

## Ce que fait le skill

Claude charge ce skill tout seul dès qu'on lui parle de GitLab CI : un pipeline qui ne se lance pas, rouge sans aucun job, un job bloqué en `pending`, un `exit code 1`, un cache qui ne sert à rien, une variable vide, un pipeline enfant, un déploiement, un secret qui apparaît dans un log, ou simplement un `.gitlab-ci.yml` à relire avant de le pousser.

| Besoin | Ce que le skill apporte |
|---|---|
| **« Mon pipeline est cassé »** | Il situe l'arrêt dans la chaîne (création → runner → exécution → effet), lit la preuve (CI Lint, `failure_reason`, fin du log) et donne un correctif minimal |
| **« Relis mon YAML avant que je pousse »** | Analyse statique hors ligne (135 règles, includes locaux compris), verdict ❌/⚠️/✅ et fichier corrigé |
| **« Est-ce que mon pipeline est sûr ? »** | Revue de sécurité classée par chemin d'attaque : secrets, `CI_DEBUG_TRACE`, includes non épinglés, scanners détournés, runners privilégiés, déploiement en MR… |
| **Accès à GitLab** | Avec `glab`, il lit lui-même les pipelines, les jobs et les logs, **en lecture seule**. Toute action qui modifie quelque chose (push, retry, variable) lui est demandée d'abord |

## Comment il raisonne : la chaîne en 4 étapes

Sous pression, on relance le pipeline ou on ajoute `allow_failure: true`. Le skill commence au contraire par **situer où la chaîne s'est arrêtée**, parce que chaque étape échoue à sa façon et a ses propres preuves :

```mermaid
flowchart LR
    P([git push / MR / tag / schedule]) --> C

    subgraph C["1 · Création du pipeline"]
        C1{"fichier valide ?<br/>workflow:rules ?<br/>rules des jobs ?"}
    end
    subgraph R["2 · Prise par un runner"]
        R1{"runner en ligne ?<br/>TOUS les tags ?<br/>protégé ? quota ?"}
    end
    subgraph E["3 · Exécution du job"]
        E1{"image, services,<br/>cache, artefacts,<br/>script, timeout"}
    end
    subgraph F["4 · Effet réel"]
        F1{"rapport visible ?<br/>enfant vert ?<br/>prod à jour ?"}
    end

    C1 -- ok --> R1 -- ok --> E1 -- ok --> F1 -- ok --> OK([✅ vraiment fini])

    C1 -. "aucun pipeline · skipped<br/>rouge avec 0 job" .-> C2["Preuve : CI Lint<br/>« chosen stage X does not exist »"]
    R1 -. "pending<br/>This job is stuck" .-> R2["Preuve : message du job,<br/>tags du runner"]
    E1 -. "failed<br/>exit code" .-> E2["Preuve : bas du log,<br/>failure_reason"]
    F1 -. "vert mais<br/>rien n'a changé" .-> F2["Preuve : rapport, statut de<br/>l'enfant, version déployée"]

    style C fill:#2d1f1f,stroke:#f85149
    style R fill:#2d2a1f,stroke:#d29922
    style E fill:#1f2a2d,stroke:#58a6ff
    style F fill:#1f2d22,stroke:#3fb950
```

| Étape | Ce qu'on voit | Ce que ce n'est **pas** | Référence chargée |
|---|---|---|---|
| 1. Création | aucun pipeline, « skipped », **rouge avec 0 job**, job absent | un problème de runner ou de code : il n'y a aucun log | `pipeline-absent-ou-refuse.md` |
| 2. Prise par un runner | `pending`, « This job is stuck », `waiting_for_resource` | un bug du script | `job-pending-runners.md` |
| 3. Exécution | `failed`, `exit code`, timeout, artefact manquant | un problème de rules | `job-en-echec-logs.md` |
| 4. Effet | job vert mais prod inchangée, **parent vert / enfant rouge**, MR sans tests | un succès | `livrer-deploiement-rapports-registre.md`, `enfants-dynamiques-multiprojet.md` |

Trois références transverses complètent ces quatre-là : `structure-extends-include-needs.md`, `securite-pipeline.md` et `outils-glab-lint-plumber.md`. Claude ne charge que celle dont il a besoin.

## Comment se déroule une session

Exemple réel, celui de la vidéo (lab 18 de pipeline-craft sur gitlab.com) :

```mermaid
sequenceDiagram
    autonumber
    actor U as Utilisateur
    participant C as Claude + skill
    participant S as Scripts du skill
    participant G as GitLab (API)

    U->>C: « pipeline 3197019688 rouge sans job, trouve pourquoi »
    C->>S: gl_triage.py (lecture seule)
    S->>G: GET pipelines, jobs, logs, ci/lint (dry_run)
    G-->>S: 0 job · lint : chosen stage orchestrate does not exist
    S-->>C: arrêt à l'étape 1 (création)
    C->>S: check_gitlab_ci.py .gitlab-ci.yml (hors ligne)
    S-->>C: STAGE-INCONNU dans ci/orchestration.yml L2 et L15 (+ 3 risques)
    C->>U: Diagnostic (où, preuve, cause) + correctif minimal
    U->>C: « oui, pousse »
    C->>G: git push (seulement après accord)
    G-->>C: pipeline 3197035134 ✅, 8 jobs + pipeline enfant ✅
    C->>U: Vérifié : avant 0 job → après tout vert
```

La réponse suit toujours le même format, qui se lit en dix secondes :

```markdown
## Diagnostic : le stage « orchestrate » n'est pas déclaré
**Où ça s'arrête** : création du pipeline (rouge, 0 job, aucun log)
**Preuve** : CI Lint → chosen stage orchestrate does not exist; available stages are .pre, lint, test, build, deploy, .post
**Cause** : ci/orchestration.yml utilise `stage: orchestrate`, absent de `stages:` → GitLab refuse toute la configuration
### Correctif      → diff minimal
### Vérifier       → ce qu'on lance, ce qu'on doit voir
### Pour éviter que ça revienne
```

## Les 3 façons de s'en servir

```mermaid
flowchart TD
    Q{"Claude a-t-il accès<br/>à GitLab ?"}
    Q -- "non, juste le fichier" --> H["<b>Vérification hors ligne</b><br/>check_gitlab_ci.py + relecture<br/>→ verdict ❌/⚠️/✅ + fichier corrigé"]
    Q -- "non, l'utilisateur colle ses logs" --> G["<b>Mode guidé</b><br/>3 questions au plus, puis<br/>« fais ça → si X, alors… »"]
    Q -- "oui, glab connecté" --> A["<b>Mode assisté</b><br/>gl_triage.py, glab api en GET<br/>toute modification est demandée"]
```

| Mode | Pour qui | Exemple de demande |
|---|---|---|
| **Hors ligne** | revue avant push, CI, code review | « relis ce `.gitlab-ci.yml` avant que je pousse » |
| **Guidé** | production sans accès pour Claude | « mon job est stuck, voilà le message » → Claude oriente, l'utilisateur exécute |
| **Assisté** | `glab auth login` fait | « regarde pourquoi le dernier pipeline de main est rouge » |

## Les scripts

Ils s'utilisent aussi sans Claude, par exemple en CI ou en pre-commit.

```bash
# Analyse statique (aucun réseau). Un dossier = son .gitlab-ci.yml ; « - » = stdin
python3 scripts/check_gitlab_ci.py .gitlab-ci.yml [--racine <dépôt>] [--sans-info] [--json]
python3 scripts/check_gitlab_ci.py /etc/gitlab-runner/config.toml      # revue d'un runner

# Triage d'un vrai pipeline, lecture seule (glab api en GET uniquement)
python3 scripts/gl_triage.py [-R groupe/projet] [PIPELINE_ID] [--lignes N] [--ref BRANCHE]
```

| Script | Ce qu'il fait | Codes de sortie |
|---|---|---|
| `check_gitlab_ci.py` | Lit le YAML comme GitLab : ancres, `!reference`, `extends` (fusion profonde), `default:`, includes `local`, fichiers de composant (`spec:inputs`) ; relit aussi un `config.toml` de runner. Chaque constat donne la **ligne**, l'effet si on pousse, et la correction | `2` erreur bloquante · `1` attention · `0` rien de bloquant · `3` usage ou fichier absent |
| `gl_triage.py` | 0. authentification · 1. derniers pipelines · 2. jobs avec `failure_reason` et tags · 3. **fin des logs en échec**, nettoyée, secrets masqués · 4. jobs en attente · 5. **CI Lint sur le commit du pipeline** | lecture seule |

Exemple en CI, pour bloquer un merge request dont le YAML est cassé :

```yaml
ci-lint-local:
  stage: .pre
  image: python:3.12-slim
  script:
    - pip install pyyaml
    - python3 tools/check_gitlab_ci.py .gitlab-ci.yml --sans-info   # code 2 → job rouge
  rules:
    - changes: [.gitlab-ci.yml, ci/**/*]
```

## Ce que vérifie l'analyse statique (135 règles)

| Famille | Exemples de règles | Ce que ça évite |
|---|---|---|
| **Structure et syntaxe** | `YAML-TAB`, `CLE-INCONNUE` (avec suggestion), `CLE-DUPLIQUEE`, `CLE-RACINE`, `AUCUN-JOB`, `DEFAULT-CLE` | pipeline refusé, clé ignorée en silence |
| **Stages et création** | `STAGE-INCONNU`, `STAGE-DAST`, `WORKFLOW-MR-SEUL`, `WORKFLOW-TAG-SEUL`, `DOUBLONS-MR`, `JOB-JAMAIS-CREE` | rouge avec 0 job, aucun pipeline, pipelines en double |
| **rules / extends / needs** | `REGLE-INATTEIGNABLE`, `CHANGES-SANS-IF`, `RULE-DOTENV`, `EXTENDS-CYCLE`, `NEEDS-CACHE`, `NEEDS-CONDITIONNEL`, `NEEDS-MATRICE-ORDRE` | job absent, `needs … was not added to the pipeline` |
| **Runner et image** | `TAGS-RUNNER`, `OUTIL-ABSENT`, `ENTRYPOINT`, `DIND`, `IMAGE-LATEST`, `KANIKO-GCR` | `pending` sans fin, `command not found`, build non reproductible |
| **Cache, artefacts, rapports** | `CACHE-CLE-SHA`, `CACHE-VIDE`, `JUNIT-WHEN`, `COVERAGE-CAPTURE`, `RAPPORT-PERDU`, `MATRICE-ARTEFACTS` | cache jamais retrouvé, MR sans tests ni couverture |
| **Fiabilité** | `RETRY-INTERDIT` (`script_failure`), `RETRY-DEPRECIE`, `RETRY-MAX`, `PARALLEL-200`, `MATRICE-200` | vrais bugs masqués par des relances |
| **Pipelines enfants et multi-projet** | `TRIGGER-STRATEGY`, `TRIGGER-DEPEND`, `EXISTS-TRIGGER`, `TRIGGER-ARTEFACT-NEEDS`, `TRIGGER-INCLUDE-3` | parent vert alors que l'enfant est rouge |
| **Déploiement** | `DEPLOY-MR`, `DEPLOY-INTERRUPTIBLE`, `DEPLOY-RESOURCE-GROUP`, `DEPLOY-FREEZE`, `ON-STOP-INCONNU`, `REVIEW-SANS-STOP` | code non relu en prod, déploiement coupé en plein milieu |
| **Secrets** | `SECRET-EN-CLAIR`, `SECRET-URL`, `SECRET-YAML`, `DEBUG-TRACE`, `SET-X`, `CURL-VERBOSE`, `ECHO-SECRET`, `SECRETS-SANS-ID-TOKENS`, `CI_JOB_JWT` | secret dans le dépôt ou dans les logs (la valeur n'est jamais réaffichée) |
| **Supply chain** | `INCLUDE-SANS-REF`, `REF-BRANCHE`, `INCLUDE-REMOTE`, `INCLUDE-INTEGRITY`, `COMPOSANT-MOUVANT`, `SCANNER-DETOURNE`, `IMAGE-SANS-DIGEST` | un template modifié ailleurs qui change votre pipeline sans revue |
| **Composants** | `INPUT-OBLIGATOIRE`, `INPUT-INCONNU`, `INPUT-SYNTAXE` | `${{ inputs.x }}` (syntaxe GitHub) au lieu de `$[[ inputs.x ]]` |
| **Runner (`config.toml`)** | `RUNNER-SOCKET`, `RUNNER-PRIVILEGED`, `RUNNER-CAP-DROP`, `RUNNER-NNP`, `RUNNER-ALLOWED-IMAGES`, `RUNNER-S3-CLES` | évasion d'un job vers l'hôte, vol des secrets des jobs voisins |

## Ce qu'il refuse de faire

Ces raccourcis ne sont jamais proposés comme correctifs. Si l'utilisateur les demande, le skill explique le risque et donne la vraie correction :

- **Cacher un échec** : `allow_failure: true`, `|| true`, `exit 0`, un `retry` sur `script_failure`, un `.trivyignore` non trié.
- **Ouvrir un accès pour débloquer** :
  - déprotéger une variable, une branche ou un runner ;
  - activer `privileged` ou monter `docker.sock` ;
  - autoriser le job token pour tous les projets ;
  - déployer depuis un MR.
- **Exposer un secret** :
  - laisser `CI_DEBUG_TRACE`, `set -x`, `printenv` ou `curl -v` dans le fichier ;
  - masquer un secret qui a déjà fuité au lieu de le **révoquer**.
- **Conseiller un outil retiré ou figé** : `gitlab-runner exec`, `CI_JOB_JWT`, `gcr.io/kaniko-project`, `strategy: depend`.

Et par défaut, **il ne fait que lire**. Un `git push`, un `glab ci retry`, un changement de variable ou de réglage est annoncé avec son effet, puis attend l'accord de l'utilisateur.

## Tests : comment le skill a été vérifié

### 1. Tests de non-régression (hors ligne)

```bash
python3 tests/run_tests.py
```

```text
1. Cas de référence ................ 20 cas, constats exacts et code retour exact
2. Pas de faux positif ............. pipeline-propre : 0 constat
3. Secret en clair ................. détecté, et la valeur n'est jamais réaffichée
4. Interface ....................... stdin, --json, code 3 en usage ou fichier absent
5. Couverture des règles ........... 135/135 règles déclenchées par au moins un cas
28/28 vérifications réussies
```

Les cas sont dans `tests/cas/` : un pipeline cassé, un pipeline propre, des cas rares, des includes et composants, des needs et matrices, des scripts qui fuient, les règles et environnements, des runners, et des fichiers structurellement faux. Aucun vrai secret n'est versionné : le jeton factice est fabriqué au moment du test.

### 2. Sur les labs du cours (projet pipeline-craft, 38 branches)

Le vérificateur a tourné sur chaque branche `starter` (version d'origine du cours) et `solution` des labs 01 à 19 :

| Lab | Panne prévue par le cours | Détectée hors ligne ? |
|---|---|---|
| 02 Lire un échec | stage `tests` non déclaré → pipeline refusé | ✅ `STAGE-INCONNU` |
| 03 Images et runners | `docker build` dans une image `python:3.12` | ✅ `OUTIL-ABSENT` *(règle ajoutée grâce à ce test)* |
| 05 Sortir les secrets | mot de passe dans `DATABASE_URL` et `echo` de la variable | ✅ `SECRET-URL` + `ECHO-SECRET` *(ajoutées grâce à ce test)* |
| 11 Job bloqué | `workflow` limité aux tags + tag de runner inexistant | ✅ `WORKFLOW-TAG-SEUL` + `TAGS-RUNNER` *(ajoutées grâce à ce test)* |
| 12 Accélérer | clé de cache `$CI_COMMIT_SHA` | ✅ `CACHE-CLE-SHA` |
| 18 Fiabilité | stage `orchestrate` non déclaré | ✅ `STAGE-INCONNU` (+ déploiements annulables) |

- **Branches `solution`** : **0 erreur bloquante sur les 19**. Les points d'attention restants sont des remarques de durcissement : `dind`, `docker login -p`, déploiement sans `resource_group`. Pour les labs 18 et 19, le skill signale aussi que la solution officielle utilise une valeur de `retry` dépréciée (`stuck_or_timeout_failure`).
- **Labs « à construire »** (01, 04, 06 à 10, 13 à 17, 19) : leur point de départ est incomplet, pas cassé. Le vérificateur n'y invente aucune erreur.

### 3. En vrai, sur gitlab.com

| Étape de la chaîne | Test réel | Résultat |
|---|---|---|
| 1. Création | lab 18 poussé tel quel → pipeline n°3197019688 rouge, 0 job | diagnostic exact (CI Lint), correctif poussé → n°3197035134 vert, 8 jobs + enfant vert |
| 1. Création | lab 11 poussé tel quel → **aucun pipeline** | prédit hors ligne (`WORKFLOW-TAG-SEUL`), confirmé par l'API, workflow corrigé |
| 2. Runner | lab 11, workflow corrigé → `ruff-lint` en `pending` « This job is stuck… missing-runner-tag » | prédit hors ligne (`TAGS-RUNNER`), confirmé par `gl_triage.py` ; tag retiré du job → n°3197569883 vert, runner trouvé en 0 s |
| 1. Création | `glab ci run` sur lab 12 → refusé (`400 … workflow:rules`) | expliqué : la source `api` n'est pas acceptée par `workflow:rules` |
| 1. Création | ancien pipeline refusé du lab 02 | `gl_triage.py` lint le **commit** du pipeline et nomme `chosen stage tests does not exist` |
| 3. Exécution | ancien échec `ruff-lint` du lab 05 | `script_failure` + fin du log nettoyée : `Found 1 error` (ligne finale manquante) |
| 4. Effet | lab 12 : 2 pipelines verts, cache jamais réutilisé | prouvé par `Checking cache for <sha>` qui change ; après correctif, `Successfully extracted cache` + `Using cached` |

### 4. Évaluations de comportement : avec et sans le skill (`evals/`)

Six scénarios réalistes, chacun joué par Claude **avec** le skill puis **sans** (même modèle, même question), puis noté sur ses critères de réussite (25 au total) :

| Scénario | Avec le skill | Sans le skill |
|---|---|---|
| Revue d'un `.gitlab-ci.yml` avant push | **6/6** | 5/6 : ne dit pas que seul CI Lint montre la cause d'un pipeline refusé |
| Aucun pipeline à cause du `workflow` | 4/4 | 4/4 |
| Job `pending` (tags du runner) | 4/4 | 4/4 |
| Secret visible dans un log | 3/4 → **4/4** après correction | 4/4 |
| Enfant rouge sous un parent vert | **4/4** | 3/4 : propose `strategy: depend` au lieu de `mirror` |
| Variable protégée vide sur une feature branch | 3/3 | 3/3 |
| **Total** | **25/25** (après correction) | 23/25 |

| | Avec le skill | Sans le skill |
|---|---|---|
| Temps moyen par réponse | 59 s | 43 s |
| Tokens moyens | 51 500 | 39 600 |

Ce qu'on en retient, honnêtement :
- **Sur ces questions classiques, Claude seul est déjà bon** : l'écart de score est faible (+2 critères). Le skill coûte environ 30 % de tokens en plus, car il lit sa méthode et ses références.
- **L'apport du skill est ailleurs que dans le score** :
  - il lance le vérificateur et cite les règles et les lignes exactes, comme `TRIGGER-STRATEGY` ou `EXISTS-TRIGGER` sur le pipeline enfant ;
  - il répond toujours dans le même format (où ça s'arrête, preuve, cause, correctif, vérification) ;
  - il conseille les options à jour (`mirror` plutôt que `depend`) ;
  - il ne propose pas de garde-fou affaibli. Sans le skill, la réponse au job `pending` proposait par exemple un dind en `privileged = true` ;
  - sur la revue avant push, il trouve plus de problèmes (4 erreurs et 9 points d'attention), et son fichier corrigé repasse le vérificateur sans aucune erreur ni attention.
- **Un vrai défaut a été trouvé et corrigé** : la réponse avec le skill recopiait le jeton collé par l'utilisateur dans sa ligne « Preuve ». `SKILL.md` interdit désormais de recopier un secret (on écrit `glpat-***`). Relancé ensuite, le scénario passe à 4/4 et la valeur n'apparaît plus.
- Limite : une seule exécution par configuration, donc l'écart observé reste indicatif.

## Limites

- Le vérificateur ne voit ni les variables du projet, ni les runners, ni les droits, ni le contenu des includes distants (project, remote, template, component). Il le dit dans son rapport, et la confirmation se fait avec CI Lint et **View merged YAML**.
- En mode guidé, le diagnostic repose sur ce que l'utilisateur colle. Ce qui reste une hypothèse est présenté comme tel.
- Les fonctions dépendent de l'édition de GitLab (Free/CE, Premium, Ultimate) et de sa version. Pour une protection payante, le skill indique l'équivalent CE.

## Structure et sources

```text
gitlab-ci-debug/
├── SKILL.md                     # la méthode : chaîne en 4 étapes, arbre de décision, modes, interdits, formats
├── references/                  # 8 fiches, chargées seulement quand le sujet l'exige
├── scripts/
│   ├── check_gitlab_ci.py       # analyse statique, 135 règles, hors ligne
│   └── gl_triage.py             # triage d'un vrai pipeline via glab, lecture seule
├── tests/
│   ├── run_tests.py             # 28 vérifications, couverture 135/135
│   └── cas/                     # 20 cas de test (cassés, propres, rares, runner)
└── evals/                       # 6 scénarios de comportement (format skill-creator)
```

Les règles ont été extraites et **reformulées** à partir des quatre cours GitLab CI/CD de **[Stéphane Robert](https://blog.stephane-robert.info/docs/pipeline-cicd/gitlab/)** : écrire et lire les échecs, livrer, industrialiser, sécuriser. Les tests réels ont été faits sur un fork de son projet de labs **pipeline-craft** (CC BY 4.0).
