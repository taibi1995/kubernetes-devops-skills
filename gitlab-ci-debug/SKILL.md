---
name: gitlab-ci-debug
description: "Diagnostiquer et corriger un pipeline GitLab CI/CD, vérifier un .gitlab-ci.yml avant de le pousser, et faire la revue de sécurité d'un pipeline. À utiliser dès que l'utilisateur parle de GitLab CI, colle un .gitlab-ci.yml ou un log de job, même sans dire « debug » : pipeline qui ne se lance pas, rouge avec 0 job, skipped, job absent, pending ou stuck, « This job is stuck », job failed, exit code 1, command not found, needs/extends/include en erreur, « chosen stage does not exist », rules ou workflow qui ne marchent pas, deux pipelines par push, cache ou artefact introuvable, variable vide, runner, tags, trigger ou pipeline enfant, matrice, déploiement ou environnement, rapport junit ou couverture absents, registre, kaniko, dind, Vault, secret qui fuit dans les logs, durcissement, glab, Plumber. Pas pour GitHub Actions ni Jenkins."
---

# Diagnostiquer, vérifier et sécuriser un pipeline GitLab CI

Sous pression, on relance le pipeline ou on ajoute `allow_failure: true`. C'est du temps perdu, ou pire, une
panne cachée. Ce skill commence par **localiser où la chaîne s'est arrêtée**, puis il prouve la cause avec une
ligne de log, de lint ou de configuration, et il corrige la source sans rien affaiblir.

## Règle d'or : situer l'arrêt dans la chaîne avant tout

Un pipeline passe par 4 étapes. Chacune échoue d'une façon qui lui est propre :

| Étape | Symptôme | Ce n'est PAS | Référence |
|---|---|---|---|
| 1. **Création** du pipeline | Aucune ligne dans Pipelines ; gris « skipped » ; **rouge avec 0 job** ; un job absent | un problème de runner ou de code : il n'y a aucun log | `references/pipeline-absent-ou-refuse.md` |
| 2. **Prise** par un runner | `pending`, « This job is stuck », `waiting_for_resource` | un bug du script | `references/job-pending-runners.md` |
| 3. **Exécution** du job | `failed`, exit code, timeout, rapport ou artefact manquant | un problème de rules | `references/job-en-echec-logs.md` |
| 4. **Effet** réel | job vert mais prod inchangée, parent vert alors que l'enfant est rouge, MR sans tests ni couverture | un succès | `references/livrer-deploiement-rapports-registre.md`, `references/enfants-dynamiques-multiprojet.md` |

Références transverses :
- extends, include, composants, needs, matrice, cache avancé → `references/structure-extends-include-needs.md` ;
- revue de sécurité, secrets, Vault, protections, supply chain, audit → `references/securite-pipeline.md` ;
- glab, API, CI Lint, Plumber → `references/outils-glab-lint-plumber.md`.

N'ouvre que la référence utile.

## Arbre de décision rapide

- **Aucun pipeline** → le fichier est-il valide et à la racine ? `workflow:rules` correspond-il à la source
  du déclenchement (push, MR, schedule, web, api) ? Y a-t-il `[skip ci]` dans le message du commit pointé ?
  Le schedule a-t-il perdu les droits de son créateur ?
- **Rouge, 0 job, aucun log** → la configuration a été refusée. Seul CI Lint en donne la cause. Cause n°1 : un
  stage non déclaré (y compris `dast` exigé par le template DAST). Ensuite : `needs` vers un job absent ou
  caché, `only/except` mêlé à `rules`, clé inconnue.
- **Job absent** → ses rules. La première règle qui correspond gagne ; si aucune ne correspond, le job
  n'existe pas. Autres causes : une variable dotenv utilisée dans une rule (toujours fausse), `changes` sans
  `if`, ou le job qui commence par `.`.
- **Deux pipelines par push** → doublon branche + MR. Corriger le workflow (voir la référence 1, §6).
- **Pending** → dans l'ordre : tags (le runner doit les avoir TOUS), runner offline, quota, runners occupés,
  job sans tag refusé par le runner, runner protégé sur une branche non protégée.
- **Failed** → lire le log depuis le bas, puis situer la phase. Avant le script : image, services, cache,
  artefacts. Dans le script : outil manquant, chemin, artefact non reçu, variable vide. En bas : timeout.
- **Variable vide** → est-elle Protected sur une branche non protégée ? C'est normal, on ne la déprotège pas.
  Sinon : la précédence, une variable de type File (elle contient un chemin), la portée d'environnement, ou la
  variable qui ne passe pas à un pipeline enfant.
- **Parent vert, enfant rouge** → le trigger n'a pas `strategy: mirror`.
- **Job vert, effet absent** → le rapport est d'un mauvais format ou il manque `when: always`, la regex de
  couverture n'a pas de groupe de capture, ou le déploiement n'a pas vérifié la version qui tourne.
- **« Est-ce que mon YAML est bon ? » / revue avant push / revue de sécurité** → `check_gitlab_ci.py` puis
  relecture (section suivante).

## Vérifier un .gitlab-ci.yml (sans GitLab, hors ligne)

```bash
python3 <skill>/scripts/check_gitlab_ci.py .gitlab-ci.yml [--racine <dépôt>] [--sans-info] [--json]
python3 <skill>/scripts/check_gitlab_ci.py /etc/gitlab-runner/config.toml     # revue d'un runner (admin)
```

- **Codes retour** : 2 = au moins une ERREUR, 1 = au moins une ATTENTION, 0 = rien de bloquant.
- **Tests du script** : `python3 <skill>/tests/run_tests.py` (cas de référence, 0 faux positif sur le cas propre,
  135/135 règles couvertes). À relancer après toute modification du script.
- **Includes** : le script lit les includes `local`. Il ne voit pas le contenu des includes distants
  (project, remote, template, component), ni les variables du projet, ni les runners. Si Python manque, fais
  la même revue à la main avec les références.
- **Relecture** : ce que le script ne peut pas juger, c'est là que se joue la valeur ajoutée.
  - Pour chaque règle, dans quelles situations est-elle vraie : MR, tag, schedule, nouvelle branche ?
  - Le job reçoit-il les artefacts dont il a besoin avec ses `needs` ?
  - Le déploiement est-il idempotent ?
  - L'image contient-elle les outils du script ?
- **Confirmation côté GitLab** : `glab ci lint` ou l'API `ci/lint?dry_run=true`, et **View merged YAML**
  pour voir le résultat après include et extends.

« Aucune erreur bloquante » est une réponse valable : n'invente jamais un problème pour paraître utile.

## Mode assisté : glab ou un jeton en lecture

Si `glab` est configuré (`glab auth status`), lance toi-même les commandes de **lecture** :
- `python3 <skill>/scripts/gl_triage.py [-R groupe/projet] [PIPELINE_ID]`, qui donne les derniers pipelines,
  les jobs avec leur `failure_reason` et leurs tags, la fin des logs en échec avec les secrets masqués, et le
  lint en dry_run ;
- `glab ci trace <job>`, `glab ci lint`, et `glab api` en GET.

**Toute commande qui modifie** demande l'accord de l'utilisateur. Annonce son effet avant de la lancer :
`glab ci retry/run/cancel/delete`, `glab variable set/delete`, `glab api -X POST/PUT/DELETE`, un réglage de
projet, de branche protégée ou de runner, un `git push`. Pour la production, conseille un jeton `read_api`.

## Mode guidé : sans accès (l'utilisateur colle ses sorties)

Travaille comme un collègue au téléphone : l'utilisateur exécute, toi tu orientes.

**1. Le contexte, seulement s'il change le diagnostic.** Si le symptôme est déjà clair (un log collé avec
l'erreur), ne pose aucune question. Sinon, pose **3 questions au plus**, en une seule fois, parmi :
- gitlab.com ou instance auto-hébergée, et quelle **édition** (Free/CE, Premium, Ultimate) ? Beaucoup de
  protections sont payantes.
- Qu'est-ce qui a **déclenché** le pipeline : push, MR, tag, schedule, bouton, API ?
- Qu'est-ce qui a **changé** récemment : le YAML, un include ou un template, le runner, une variable ?
- Runner partagé (gitlab.com) ou runner à vous, et quel exécuteur ?

**2. L'hypothèse actuelle**, en une phrase : ce que tu soupçonnes et sur quelle preuve.

**3. Les étapes**, au format « fais ça → si X, alors… ; sinon… », 1 à 3 par message. Commence par l'étape la
moins chère et la plus parlante :
1. **Ce qui est déjà visible.** La fin du log du job en échec, le message affiché sur un job pending, le
   statut du pipeline (absent, skipped ou 0 job).
2. **CI Lint ou View merged YAML** dès que le pipeline est refusé ou qu'un job manque.
3. **Les réglages** : runners et tags, variables (noms et drapeaux, jamais les valeurs), branches protégées.
4. **En dernier**, ce qui modifie ou relance : un job de débogage, un retry, `CI_DEBUG_TRACE` en variable
   temporaire. Annonce-le comme tel.

Exemple :
> **Étape 1** : ouvre le pipeline rouge et clique sur « CI Lint » (ou lance `glab ci lint`).
> → Si tu vois `chosen stage X does not exist` : c'est un stage non déclaré, va à l'étape 2a.
> → Si tu vois `needs ... was not added to the pipeline` : envoie-moi les rules du job visé.

Ne demande jamais « envoie-moi tout ». Ne demande jamais la valeur d'un secret. Si l'utilisateur en colle
un, dis-lui de le révoquer, et ne le recopie nulle part dans ta réponse, même comme « preuve » : cite la ligne
en masquant la valeur (`PRIVATE-TOKEN: glpat-***`). Ta réponse sera elle-même copiée dans des tickets et des
chats, et ce serait une fuite de plus.

**4. Le correctif.** Une fois la cause prouvée, donne la modification exacte du YAML (avant/après, changements
minimaux, style de l'auteur conservé). Donne ensuite la vérification et ce qu'on doit y voir : lint valide,
job présent dans le pipeline MR et dans le pipeline push, ligne `Successfully extracted cache`, rapport
visible dans la MR, etc.

## Règles de réparation : ne jamais affaiblir

Corrige la cause, pas le symptôme. Ces raccourcis sont interdits comme « correctifs ». Si l'utilisateur les
demande, explique le risque et propose la vraie correction :

- **Cacher un échec.**
  - Pas d'`allow_failure: true`, de `|| true` ou de `exit 0` ajouté pour faire passer un job rouge.
  - Pas de `script_failure` (ni de `retry: 2` sans `when`) dans `retry`.
  - Pas de `.trivyignore` ou d'exclusion de scanner pour une vulnérabilité non triée.
- **Débloquer en ouvrant un accès.**
  - Ne pas déprotéger une variable ou une branche, ni passer un runner en non protégé, pour qu'un job tourne
    sur une feature branch.
  - Ne pas ouvrir l'allowlist du job token à « tous les projets ».
  - Ne pas activer `privileged` ni monter `docker.sock` pour faire marcher un build : passer par kaniko ou un
    runner dédié.
  - Ne pas retirer `resource_group`, ni passer un déploiement en `interruptible`, ni le lancer en MR.
- **Exposer des secrets.**
  - Pas de `CI_DEBUG_TRACE`, de `set -x`, de `printenv` ni de `curl -v` laissés dans le fichier.
  - Pas de secret écrit dans le YAML.
  - Un secret apparu dans un log ou un commit est **compromis** : il faut le révoquer chez le fournisseur.
    Le masquer après coup ne suffit pas.
- **Garder ce qui est obsolète.**
  - Ne pas conseiller `gitlab-runner exec` (retiré en 17.0), `CI_JOB_JWT` (retiré en 17.0), release-cli
    (déprécié), `gcr.io/kaniko-project` (figé), ni `strategy: depend` quand `mirror` est disponible.
- **Supposer sans preuve.** « Relance, ça passera » n'est acceptable que pour une panne de runner prouvée par
  `failure_reason: runner_system_failure` ou une erreur réseau ponctuelle. Une même erreur deux fois de suite
  = un vrai bug.

Une correction se fait dans le **dépôt** (MR relue). Si la CI vient d'un template partagé, la correction se
fait là-bas, avec une version épinglée de ton côté.

## Format de réponse

**Diagnostic** (incident) :

```markdown
## Diagnostic : <une phrase>
**Où ça s'arrête** : création | prise par un runner | exécution | effet
**Preuve** : <ligne exacte du log / message de lint / extrait de config>
**Cause** : <explication courte, le mécanisme GitLab en jeu>
### Correctif
<diff YAML ou réglage, minimal>
### Vérifier
<ce qu'on lance → ce qu'on doit voir>
### Pour éviter que ça revienne
<1 à 3 points : lint en pre-commit, épinglage, when: always…>
```

**Vérification d'un fichier** (revue avant push) :

```markdown
## Verdict : ❌ N erreur(s) bloquante(s) | ⚠️ aucune erreur bloquante, M point(s) d'attention | ✅ aucune erreur
**Vérifié** : <fichiers> — <n> jobs ; **Méthode** : check_gitlab_ci.py + relecture ; lint GitLab : <fait / à faire>
### Erreurs bloquantes (le pipeline sera refusé ou le job ne pourra pas marcher)
| # | Ligne | Job | Problème | Effet si on pousse | Correction |
### Points d'attention (accepté par GitLab, mais casse ou fuit en silence)
| # | Ligne | Job | Problème | Risque | Correction |
### Suggestions (5 au plus)
### Fichier corrigé
### Ce qui reste à vérifier côté GitLab
```

**Revue de sécurité** : constats classés par chemin d'attaque (« si X, alors un attaquant peut Y »), du plus
grave au moins grave, avec pour chacun la mesure et l'**édition** requise. Si la parade est réservée à
Premium ou Ultimate, donne l'équivalent CE (voir `references/securite-pipeline.md`).

## Limites à dire honnêtement

- Sans accès, le diagnostic repose sur ce que l'utilisateur colle. Dis ce qui reste une hypothèse.
- Le script ne voit ni les variables du projet, ni les runners, ni les droits, ni les includes distants.
- Les fonctions dépendent de la version et de l'édition de GitLab. Si un réglage ne correspond pas à
  l'instance de l'utilisateur, demande la version (`/help` ou `GET /api/v4/version`).
