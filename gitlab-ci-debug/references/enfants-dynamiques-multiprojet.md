# Pipelines enfants, dynamiques et multi-projet

## Sommaire
1. Statut : « parent vert, enfant rouge »
2. Variables et artefacts entre pipelines
3. Pipelines dynamiques (YAML généré)
4. Multi-projet
5. Limites et tableau de dépannage

---

## 1. Statut : « parent vert, enfant rouge »

Un job `trigger:` n'a ni `script` ni `image` (sinon configuration refusée). Chemin d'include relatif à la
RACINE du dépôt (jamais `../`).

| strategy | Comportement |
|---|---|
| absente | le trigger passe en SUCCESS dès que l'aval est CRÉÉ : parent vert, enfant rouge ; un deploy peut partir avant la fin des tests enfants |
| `mirror` (18.2+) | recopie exactement le statut de l'aval — la bonne valeur |
| `depend` (ancien) | un enfant en manuel paraît « en cours » ; un échec en allow_failure laisse le parent vert |

`CI_PIPELINE_SOURCE` = `parent_pipeline` dans un enfant, `pipeline` dans un aval multi-projet.

## 2. Variables et artefacts entre pipelines

- Transmis par défaut à l'enfant : le bloc `variables:` global et celles du job trigger.
- NON transmis : variables de pipeline (Run pipeline, schedule, dotenv des needs) sauf avec
  `forward: pipeline_variables: true` ; une variable d'un AUTRE job du parent n'arrive jamais. Symptôme :
  `$VERSION` affiché littéralement dans l'enfant.
- dotenv : job `prepare` qui écrit le fichier → trigger avec `needs: [prepare]` et
  `variables: {VERSION: $VERSION}`. Les variables dotenv sont INVISIBLES aux rules (« You cannot use dotenv
  variables in rules sections »).
- Artefacts : un `needs: [job_du_parent]` classique ne traverse pas les pipelines (job not found). Dans
  l'enfant : `needs: [{pipeline: $PARENT_PIPELINE_ID, job: build}]`, avec `PARENT_PIPELINE_ID: $CI_PIPELINE_ID`
  passé par le trigger.
- Monorepo : `rules: changes:` sur les triggers (avec `shared/`), `compare_to: 'refs/heads/main'` pour une
  base fixe. Trigger absent → `changes` non satisfait (ou nouvelle branche).

## 3. Pipelines dynamiques (YAML généré)

- Le générateur publie le YAML en ARTEFACT (`artifacts:paths`, obligatoire) ; le trigger :
  `include: [{artifact: child.yml, job: gen}]` + `needs: [gen]` + `strategy: mirror`.
- Générer un dict + `yaml.dump` (Python) ou Jinja2, pas des `echo` (erreurs d'indentation). Valider dans le
  job générateur : `python -c "import yaml; yaml.safe_load(open('child.yml'))"`, puis `cat child.yml` pour le
  débogage. Quoter les valeurs qui contiennent `:` ou `#`. 5 Mo maximum.
- Rien à construire : générer un job `noop` (une config enfant sans job = erreur).
- PIÈGE : `rules: exists:` teste le DÉPÔT (pas l'artefact), et `if: $VAR_DOTENV` est toujours faux à la
  création : le trigger protégé par ces règles n'est JAMAIS créé. Toujours déclencher, laisser le contenu
  généré décider.
- Détection des changements : `git diff HEAD~1` est FRAGILE (MR à plusieurs commits, push groupé, clone
  superficiel GIT_DEPTH=20, pipeline web/schedule). Utiliser `CI_MERGE_REQUEST_DIFF_BASE_SHA` (MR) ou
  `CI_COMMIT_BEFORE_SHA` (push) — 40 zéros au premier push et en web/schedule/MR : tester
  `git cat-file -e "$SHA"` et sinon tout construire.
- `when: manual` hors rules est NON bloquant par défaut ; `allow_failure: false` le rend bloquant.
- Factoriser : `trigger: include: [gabarit local, artifact]` (3 fichiers maximum).

## 4. Multi-projet

- `trigger: project: groupe/projet` (chemin complet), `branch:` (sinon branche par défaut de la cible ;
  `$CI_COMMIT_REF_NAME` échoue si la branche n'existe pas là-bas).
- L'aval est créé AU NOM de l'utilisateur déclencheur : rôle **Developer** minimum sur la cible (Guest,
  Reporter → 403).
- Seules les variables listées dans `variables:` du trigger passent ; les variables PROTÉGÉES du projet source
  ne passent jamais.
- L'allowlist du job token concerne les appels d'API faits avec `CI_JOB_TOKEN`, pas le mot-clé `trigger:project`.
- Trigger par API (`/trigger/pipeline` + trigger token) : perd le lien visuel ; préférer `trigger: project`.
  Le trigger token n'est affiché qu'une fois ; 401 = jeton invalide.

## 5. Limites et dépannage

Profondeur 2 niveaux (`maximum depth exceeded`), 1000 pipelines aval, 3 fichiers par `trigger:include`.

| Symptôme | Cause | Correctif |
|---|---|---|
| Parent vert, enfant rouge | Pas de strategy (ou depend + allow_failure) | `strategy: mirror` |
| Deploy lancé avant la fin des enfants | Idem | Idem |
| Enfant absent | `rules:changes` non satisfait, `exists`/dotenv dans les rules du trigger | Toujours déclencher |
| `invalid YAML` dans l'enfant | YAML généré cassé | Valider et `cat` dans le générateur |
| `artifact not found` | Générateur en échec, nom ou `paths` faux, `needs` absent | Corriger |
| Enfant vide / erreur | Aucun job généré | Job `noop` |
| Diff vide sur schedule/web | BEFORE_SHA à zéro | Tout construire |
| `$VAR` littéral dans l'enfant | Variable d'un autre job ou de pipeline | `variables:` du trigger, `forward` |
| 403 multi-projet | Rôle < Developer sur la cible | Droits |
| Aval non créé | Chemin, projet privé, branche inexistante | Vérifier |
| Boucle A→B→A | Pas de garde | rules sur `CI_PIPELINE_SOURCE == "pipeline"` |
