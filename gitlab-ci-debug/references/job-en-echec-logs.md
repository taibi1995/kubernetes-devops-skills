# Job en échec : lire le log, prouver la cause

## Sommaire
1. Méthode de lecture
2. Phases d'un job (où l'échec s'est produit)
3. Catalogue des erreurs par phase
4. Script et shell : pièges
5. Artefacts et cache
6. Variables : valeur vide ou inattendue
7. Services
8. Timeout, retry, flaky, allow_failure
9. Débogage sans fuite de secret

---

## 1. Méthode de lecture

1. Aller en BAS du log. Prendre la dernière commande exécutée avant `Job failed` / `ERROR: Job failed: exit code N`.
2. Remonter jusqu'au premier message d'erreur réel (pas le dernier : les erreurs en cascade trompent).
3. Situer la PHASE (section 2) : un échec avant le script n'est jamais un bug de code.
4. Formuler UNE hypothèse et la prouver par une ligne du log (citer la ligne), pas par intuition.
5. Distinguer : erreur systématique (même échec à chaque relance → corriger) / intermittente (runner,
   réseau → retry ciblé) / dépendante d'une valeur de matrice (incompatibilité de version → corriger, ne pas
   relancer).

Log complet : `glab ci trace <job>` ou API `GET /projects/:id/jobs/:job_id/trace` (read_api). Logs du runner :
`journalctl -u gitlab-runner`, `docker logs gitlab-runner`, `kubectl logs -n gitlab-runner`.

GitLab ne juge QUE le code de retour : « ERROR » imprimé avec un code 0 = job vert ; un `exit 1` silencieux =
job rouge sans explication (lire au-dessus).

## 2. Phases d'un job

Préparation de l'exécuteur (pull de l'image, services) → récupération des sources → restauration du cache →
téléchargement des artefacts → before_script + script → after_script → sauvegarde du cache → envoi des
artefacts. Les intitulés varient selon l'exécuteur.

## 3. Catalogue des erreurs

| Phase / message | Cause probable | Preuve / correctif |
|---|---|---|
| `pull access denied`, `manifest unknown` | Image ou tag inexistant ; cleanup policy trop agressive qui a supprimé un tag de release | Vérifier le tag ; regex keep `^v\d+\.\d+\.\d+$` dans la cleanup policy |
| `toomanyrequests` / HTTP 429 | Quota Docker Hub (100 pulls/6 h anonyme, 200 avec compte) | Dependency Proxy du groupe : `${CI_DEPENDENCY_PROXY_GROUP_IMAGE_PREFIX}/image:tag` |
| `image is not allowed` | `allowed_images` du runner | Image autorisée, ou demander l'ajout (ne pas contourner) |
| `invalid reference format` | `image: $VAR` mal développée (casse, variable posée par un `export` du script) | Le RUNNER développe `image:` avec les variables projet/groupe/yml/matrice/trigger, jamais un `export` du script ; `${VAR:-x}` non supporté dans `image` |
| `WARNING: Service ... probably didn't start properly` | Alias, variables du service, mémoire | Voir §7 |
| `command not found` | Outil absent de l'image (ou image du runner par défaut) | Image explicite qui contient l'outil |
| `No such file or directory` | Mauvais chemin, ou artefact non transmis | `ls -la` ; §5 |
| `Permission denied` (script) | Bit exécutable perdu | `git update-index --chmod=+x script.sh`, ou lancer `bash script.sh` |
| `[[: not found`, `syntax error: unexpected "("` | `/bin/sh` d'Alpine, pas bash | Syntaxe POSIX, ou image avec bash |
| Module natif qui refuse de se charger | Alpine = musl, binaire compilé pour glibc | Image Debian/slim |
| `Error loading key` / `Host key verification failed` | Clé SSH (type File) / known_hosts | `chmod 600 "$SSH_KEY"`, `UserKnownHostsFile=$SSH_KNOWN_HOSTS`, `StrictHostKeyChecking=yes` |
| `Permission denied (publickey)` | Clé absente de authorized_keys | Côté serveur |
| `denied: access forbidden` au push d'image | Pas de login, ou mauvais registre | `echo "$CI_REGISTRY_PASSWORD" \| docker login -u "$CI_REGISTRY_USER" --password-stdin "$CI_REGISTRY"` |
| `UNAUTHORIZED: authentication required` (kaniko) | `/kaniko/.docker/config.json` absent | Le générer dans before_script |
| `Cannot connect to the Docker daemon` | dind sans privileged / service absent | kaniko, ou runner dédié |
| `exit code 137` | Tué (mémoire : job + services) | Mémoire du runner, moins de services |
| `ERROR: Job failed: execution took longer than ...` | Timeout (§8) | |
| 401 sur Vault / cloud | `CI_JOB_JWT` supprimé en 17.0 | `id_tokens:` avec `aud` |
| `Authentication by CI/CD job token not allowed from X to project #N` | Projet appelant absent de l'allowlist du projet CIBLE | Ajouter X à l'allowlist de la cible (Settings > CI/CD > Job token permissions) |
| `You are not allowed to download code from this project` | Accès au dépôt restreint | Droits ; ne pas ouvrir l'allowlist à « tous » |
| npm 403 au publish | Scope `@scope/lib` ≠ namespace du projet | Aligner le nom |

## 4. Script et shell : pièges

- `before_script` est concaténé au script : son échec fait échouer le job. `after_script` tourne dans un
  shell SÉPARÉ (les variables du script n'y sont pas), même après un échec ou une annulation ; `$CI_JOB_STATUS`
  y vaut success, failed ou canceled.
- Un bloc `- |` = une seule entrée, un shell partagé (if, boucles), mais l'échec est plus dur à localiser.
- Avec `pipefail`, `cmd | grep x` échoue si grep ne trouve rien (code 1).
- Les chaînes `a && b` peuvent masquer une erreur : préférer des lignes séparées.
- `$VAR` affiché littéralement : guillemets simples au lieu de doubles, ou variable non transmise (enfant).
- Heredoc dans `- |` : le corps et le `EOF` gardent l'indentation commune du bloc ; une ligne en colonne 0
  casse TOUT le fichier. `<< 'EOF'` ne développe pas les variables, `<< EOF` les développe.
- `|| true` efface un échec ; `allow_failure: true` laisse le job orange et le pipeline continuer. Ni l'un ni
  l'autre n'est une correction.

## 5. Artefacts et cache

**Règle d'or** : les ARTEFACTS sont un contrat (résultats : `dist/`, `coverage/`, rapports), passés aux jobs
du même pipeline ; le CACHE est best effort (téléchargements : `.npm/`, `.cache/pip`, `.m2/repository`,
`go/pkg/mod`) et le pipeline DOIT marcher sans. Un pipeline qui échoue quand le cache est vide est cassé : si
le job suivant échoue sans un fichier, ce fichier doit être un artefact.

| Symptôme | Cause | Correctif |
|---|---|---|
| `file not found` après ajout de `needs` | Avec needs, un job ne reçoit QUE les artefacts des jobs listés | Ajouter le producteur à needs |
| `needs: []` et fichier absent | Démarrage immédiat sans artefact | Lister le producteur |
| Artefact absent | Producteur en échec (rien n'est envoyé par défaut), dans un stage ULTÉRIEUR, `paths` faux | `when: always` pour les rapports ; ordre des stages |
| Artefact expiré | `expire_in` trop court (il ne joue pas pendant le pipeline en cours) | Allonger |
| Rapport absent quand les tests échouent | `artifacts:when` = on_success par défaut | `when: always` |
| Cache jamais utilisé | Clé qui change à chaque exécution (`$CI_COMMIT_SHA`) | `key: files: [lockfile]` ou `$CI_COMMIT_REF_SLUG` |
| `Cache not found` au premier run | Normal | — |
| Cache vide sur une nouvelle branche | Pas de repli | `fallback_keys: [npm-$CI_DEFAULT_BRANCH]` (noms littéraux) |
| Job en `policy: pull` qui ne restaure rien | Un `cache:` de job REMPLACE celui de `default:` ; sans key ni paths, rien | Répéter key + paths (ou extends d'un `.cache`) |
| Toujours vide | Chemin hors `$CI_PROJECT_DIR` | `NPM_CONFIG_CACHE=$CI_PROJECT_DIR/.npm`, `PIP_CACHE_DIR=$CI_PROJECT_DIR/.cache/pip` |
| Marche en local, pas en autoscaling / Kubernetes | Cache sur disque local du runner | Cache distribué S3/GCS/Azure (MinIO compatible) |
| Incohérent | Écritures concurrentes | Un seul job en pull-push (idéalement `.pre`), les autres en pull |
| « Déploie une fois sur deux » | `dist/` en cache au lieu d'artefact | Artefact |

Lignes de log à chercher : `Checking cache for <clé>`, `Successfully extracted cache` (la SEULE qui prouve une
restauration), `Creating cache`. Comparer la clé dans deux pipelines successifs.

Node : `npm ci` supprime `node_modules` → cacher `.npm/` + `npm ci --cache .npm --prefer-offline`. Faire
`npm ci` dans before_script ET script est une erreur. Vider le cache : bouton « Clear runner caches » ou
changer la clé (`prefix: v2`) ; pas d'API REST pour le cache (`DELETE /artifacts` supprime les artefacts).

dotenv : `echo "VERSION=x" >> build.env` + `reports: dotenv: build.env` ; la variable arrive dans les jobs qui
ont `needs:` sur le producteur ; un `export` du script disparaît avec le conteneur.

## 6. Variables : valeur vide ou inattendue

Précédence, du plus fort au plus faible : variables de pipeline (Run pipeline, API, trigger, schedule,
downstream) > projet > groupe (le plus proche gagne) > instance > dotenv > job YAML > global YAML >
déploiement > prédéfinies. Les politiques de sécurité Ultimate passent au-dessus. Une valeur « inattendue »
vient souvent d'une variable de PROJET qui écrase le YAML.

- Variable vide sur une feature branch : elle est **Protected** → injectée seulement sur branche/tag
  protégé. C'est NORMAL. Ne JAMAIS la déprotéger pour « débloquer » : soit le job n'a pas à tourner là, soit
  il faut une variable distincte non sensible.
- Variable de type **File** : `$VAR` contient le CHEMIN (`/tmp/...`), pas la valeur → `cat "$VAR"`,
  `ssh -i "$VAR"`.
- Portée d'environnement : variable limitée à `production` absente d'un job `staging` (portée par groupe :
  Premium).
- Variable d'un AUTRE job du pipeline parent absente d'un enfant : la passer dans `variables:` du trigger.
- Rôle Maintainer requis pour lire/écrire les variables (Developer → 403).

## 7. Services

Conteneurs adjacents, sans DinD. Hostname = `alias:`, sinon le nom de l'image sans tag (les `/` deviennent
`-`). Variables du service sous `services[].variables` (MySQL `Access denied` sinon). Attendre le service
(boucle `pg_isready`, ou `wait_for_services_timeout` côté runner). Job + N services = N+1 conteneurs : OOM si
le runner manque de mémoire. Chercher en tête de log `WARNING: Service ... probably didn't start properly`.

## 8. Timeout, retry, flaky, allow_failure

- Timeout : défaut projet 60 min (Settings > CI/CD, Maintainer). Le `timeout:` du job prime (il peut dépasser
  celui du projet) mais ne dépasse JAMAIS celui du RUNNER. Repères : lint 3-5 min, unitaires 10-15,
  intégration 15-30, build Docker 10-20, déploiement 10-15, e2e 20-45 ; durée normale + 50 à 100 %.
- `retry` : max 2 (3 exécutions). `retry: 2` seul = `when: always` → relance aussi les vrais bugs.
  - À relancer : `runner_system_failure`, `stuck_pending_with_matching_runners`, `scheduler_failure`,
    `api_failure`, `unknown_failure`, `data_integrity_failure`.
  - JAMAIS : `script_failure` (vrai bug), `stuck_pending_no_matching_runners` (configuration),
    `runner_unsupported`, `archived_failure`, `unmet_prerequisites`, `stale_schedule`.
  - Dépréciés en 19.1 : `stuck_or_timeout_failure` (ne relance plus rien depuis 19.0), `job_execution_timeout`
    → `no_updates_running` / `no_updates_canceling`, `server_timeout_running` / `server_timeout_canceling`.
- Même erreur après relance = `script_failure` : corriger. 3 essais sur le même timeout = timeout trop court.
- Flaky : détectés grâce à JUnit (Analytics > CI/CD Analytics > Test cases) ; quarantaine en suite séparée
  `allow_failure`, retry du framework (`--reruns`), TOUJOURS avec une échéance de correction.
- `allow_failure: exit_codes: [N]` tolère un code précis (il s'applique à toutes les instances d'une matrice).
- `interruptible: true` + « Auto-cancel redundant pipelines » pour les tests ; jamais sur un déploiement.
- Pipeline non annulé au nouveau push : jobs non `interruptible`.

## 9. Débogage sans fuite de secret

- `CI_DEBUG_TRACE: "true"` écrit TOUTES les variables, secrets compris, dans le log. Seulement via « Run
  pipeline » en variable temporaire, logs restreints, puis supprimer les logs (projet public surtout). Jamais
  dans le fichier.
- Jamais `echo $SECRET`, `set -x`, `curl -v` (en-tête Authorization), `printenv`/`env`/`export` sans filtre
  (`printenv | grep -E '^(CI_|APP_)'`). `curl -sS --fail`.
- Le masquage n'est pas un contrôle de sécurité : il exige ≥ 8 caractères, une ligne, alphabet Base64 /
  URL-safe ; un secret encodé, découpé ou multi-lignes n'est plus masqué.
- Chercher une fuite dans les logs : `GET /projects/:id/jobs/:id/trace | grep -iE 'glpat-|ghp_|AKIA|sk-|token|password|secret'`.
  Si fuite : RÉVOQUER le secret (rotation sans coupure : `references/securite-pipeline.md`).
