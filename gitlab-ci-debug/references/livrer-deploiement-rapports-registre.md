# Livrer : déploiement, environnements, rapports, registre, scanners

## Sommaire
1. Déploiement et environnements
2. Le job est vert mais la prod n'a pas changé
3. Rapports (tests, couverture, qualité) : « job vert, MR vide »
4. Registre et construction d'images
5. Scanners de sécurité
6. Release
7. Checklist du pipeline de livraison propre

---

## 1. Déploiement et environnements

- GitLab ne déploie RIEN : il enregistre un déploiement quand le job réussit. C'est le script qui agit. Sans
  clé `environment:`, aucune trace de qui a déployé quoi.
- `environment: {name, url, deployment_tier}` (production, staging, testing, development, other ; deviné
  d'après le nom sinon : le déclarer). Variables `CI_ENVIRONMENT_NAME/_SLUG/_URL/_TIER/_ACTION`.
- Production = `when: manual` (bloquant sous rules) + `resource_group: production` (sinon deux tags rapprochés
  déploient en parallèle, ordre non garanti) + regex de tag ancrée `^v\d+\.\d+\.\d+$` + `interruptible: false`
  explicite (un `default: interruptible: true` l'annulerait en plein déploiement).
- JAMAIS de déploiement depuis un pipeline de MR (code non relu, peut-être d'un fork). Pas de règle trop large
  (`if: $CI_COMMIT_BRANCH` sans filtre).
- Deploy freeze : GitLab ne fait que définir `$CI_DEPLOY_FREEZE` pendant la fenêtre ; sans
  `- if: $CI_DEPLOY_FREEZE` + `when: never` en tête des rules, le job déploie quand même.
- Script de déploiement : `set -euo pipefail`, vérifier les variables requises au début, SSH strict (clé de
  type File + `chmod 600`, `UserKnownHostsFile=$SSH_KNOWN_HOSTS`, `StrictHostKeyChecking=yes`,
  `BatchMode=yes`), mots de passe par stdin, action IDEMPOTENTE, lancé par `bash deploy.sh`.
- Idempotence (le rollback = rejouer le job d'une ancienne version) : noms basés sur `$CI_COMMIT_SHA`,
  nettoyer avant (`rm -rf dist`), bascule atomique par lien symbolique, `helm upgrade --install --atomic
  --timeout`. Un `>>` dans un fichier partagé n'est pas idempotent. Tester en relançant 2 fois.
- Review apps : `name: review/$CI_COMMIT_REF_SLUG`, `on_stop: stop_review`, `auto_stop_in: 1 week` ; le job
  d'arrêt porte `environment: {name: <même nom exact>, action: stop}`, `when: manual` et
  `allow_failure: true` (sinon chaque pipeline reste bloqué). `on_stop` part au bouton Stop, à la suppression de
  la branche ou à `auto_stop_in`. Sans on_stop ni auto_stop_in, les environnements s'accumulent.
- `CI_DEPLOY_USER/PASSWORD` n'existent que si un deploy token nommé EXACTEMENT `gitlab-deploy-token` existe
  (projet ou groupe parent), scope read_registry.
- Environnements protégés et approbations : Premium/Ultimate (en CE, l'API `protected_environments` répond
  404). Équivalent CE : job `when: manual` sur branche protégée + variables protégées. Le job passe en
  `blocked` en attendant l'approbation (Premium).
- Le groupe docker équivaut à root : compte de déploiement dédié, clé jamais réutilisée.
- GitOps : le job ne déploie pas, il modifie un dépôt de configuration.

## 2. Le job est vert mais la prod n'a pas changé

Un job vert ne prouve pas que la bonne version tourne (`docker compose up -d` peut réussir en gardant
l'ancienne image). Vérifier (1) que l'image qui tourne est celle du commit, (2) l'appel santé avec tentatives :
`curl --fail --retry 10 --retry-all-errors "$CI_ENVIRONMENT_URL/health"`.

| Symptôme | Cause |
|---|---|
| Environnement non créé | Pas de clé `environment` |
| Échec à l'étape santé, logs applicatifs propres | `url:` vers le mauvais port, https sans proxy TLS, DNS, pas de route /health |
| Image absente sur le serveur | `docker compose ps`, puis logs ; tag non poussé |
| Rollback en échec | Script non idempotent |
| Variable absente | Portée d'environnement qui ne couvre pas cet environnement |
| Prod bloquée | Environnement protégé / approbation en attente / resource_group occupé (`waiting_for_resource`) |
| `Host key verification failed` / `Permission denied (publickey)` | known_hosts / authorized_keys |
| Deploy pendant un gel | Aucune règle `$CI_DEPLOY_FREEZE` |

## 3. Rapports : « job vert, MR vide »

`artifacts:paths` STOCKE ; `artifacts:reports` fait INTERPRÉTER par GitLab. Un fichier valide d'un autre
schéma est accepté en silence et n'affiche rien.

| Rapport | Format attendu |
|---|---|
| `junit` | JUnit XML (onglet Tests de la MR, comparé à la branche cible) |
| `coverage_report` | Cobertura, chemins correspondant au dépôt (diff coloré) |
| `codequality` | Code Climate JSON (`eslint -f @gitlab-formatters/eslint-formatter -o f.json`, `-o` et pas une redirection) |
| `sast`, `secret_detection`, `dependency_scanning` | JSON GitLab (pas SARIF ; `reports:sarif` = Ultimate, GA 19.2) |
| `dotenv` | lignes `KEY=value` |

- `when: always` INDISPENSABLE sur les rapports de test et de scan : sinon rien n'est envoyé quand ça échoue.
- Couverture : `coverage: '/regex(capture)/'` lit la SORTIE du job (entre apostrophes, AVEC groupe de capture ;
  l'outil doit imprimer le résumé, Jest `--coverageReporters=text`). pytest `/TOTAL\s+\d+\s+\d+\s+(\d+)%/`,
  Go `/coverage:\s(\d+\.\d+)%/`. Couverture à 0 % = la regex ne correspond pas.
- Un seul passage de tests produit plusieurs rapports. Lancer sur la MR ET sur main (main sert de référence).
- Lint en `allow_failure: true` au début, puis durcir (avec échéance).

| Panne | Cause |
|---|---|
| Rapport absent | Format faux ou fichier absent des artefacts |
| Échecs de tests invisibles | Pas de `when: always` |
| Couverture vide / 0 % | Regex sans capture ou sortie non imprimée |
| Code quality vide | Pas du Code Climate |
| « Test summary » manquant | XML invalide |

## 4. Registre et construction d'images

- Variables auto : `CI_REGISTRY`, `CI_REGISTRY_USER`, `CI_REGISTRY_PASSWORD` (jeton du job, expire avec lui),
  `CI_REGISTRY_IMAGE`. Aucun identifiant à stocker pour son propre registre. Login TOUJOURS
  `--password-stdin` (`-p` est visible dans `ps` et les traces).
- Construire UNE fois, puis taguer : SHA (traçabilité), ref_slug (staging/review), tag git (production) ;
  `push --all-tags`. `latest` jamais pour déployer.
- DinD : `docker:dind` + `DOCKER_TLS_CERTDIR: "/certs"`, exige `privileged` → seulement VM jetable ou runner
  dédié, jamais runner partagé.
- kaniko : dépôt Google archivé (juin 2025), `gcr.io/kaniko-project/executor` figé en v1.24.0 → fork
  `ghcr.io/osscontainertools/kaniko:<v>-debug@sha256:…` ; `entrypoint: [""]` OBLIGATOIRE ;
  `/kaniko/.docker/config.json` sinon `UNAUTHORIZED` ; avec `cap_drop ALL` : `cap_add` CHOWN, DAC_OVERRIDE,
  FOWNER.
- Buildah : `STORAGE_DRIVER: vfs`, `BUILDAH_ISOLATION: chroot`, `BUILDAH_FORMAT: docker` ; seccomp unconfined
  seul (pas apparmor), sur runner de build dédié — c'est une perte de protection assumée.
- Aucune méthode ne rend sûr un Dockerfile non fiable : toutes exécutent les `RUN`.
- Cleanup policies : les règles keep l'emportent ; `latest` toujours gardé ; SANS regex keep couvrant les tags
  de release, les images de prod sont supprimées → `manifest unknown` au prochain pull.
- Docker Hub : 100 pulls/6 h anonyme, 200 avec compte → `toomanyrequests` → Dependency Proxy du groupe
  (`${CI_DEPENDENCY_PROXY_GROUP_IMAGE_PREFIX}/`).
- Image d'un autre projet : allowlist du job token du projet SOURCE, ou deploy token read_registry +
  `DOCKER_AUTH_CONFIG`.
- Package Registry npm : `.npmrc` `@scope:registry=…/projects/${CI_PROJECT_ID}/packages/npm/` +
  `_authToken=${CI_JOB_TOKEN}` ; nom `@scope/lib` = namespace, sinon 403. Maven : `ci_settings.xml` + en-tête
  Job-Token.
- Image privée invisible : rôle < Reporter, ou chemin d'un autre projet.

## 5. Scanners de sécurité

- SAST (code), Secret Detection, Dependency Scanning (lockfile versionné obligatoire), Container Scanning
  (`CS_IMAGE`, après le build), DAST (application déployée : staging/review, jamais la production).
- Templates `Jobs/SAST.gitlab-ci.yml`, etc. En MR : `SAST_ENABLE_MR_PIPELINES: "true"` ou templates `.latest`.
- DAST : le template veut le stage `dast` → à AJOUTER à `stages:`, sinon TOUTE la config est refusée (0 job,
  les autres scanners non plus ; seul le lint dit `chosen stage dast does not exist`).
- Éditions : Free/CE = SAST, Secrets, Container Scanning avec rapport en artefact ; Dependency Scanning, DAST,
  widget de MR, Vulnerability Report, approval policies, Secret Push Protection = Ultimate.
- `allow_failure: false` sur un scanner bloque si le SCANNER plante, PAS s'il trouve 50 critiques (exit 0).
  Bloquer sur les résultats = approval policies (Ultimate) ou un gate explicite (`trivy --exit-code 1`).
- Secret détecté = COMPROMIS : révoquer et régénérer ; le retirer du code ne suffit pas (historique).
  `SECRET_DETECTION_HISTORIC_SCAN: "true"` UNE fois en pipeline manuel. Faux positifs :
  `.gitlab-secret-detection.toml`.
- Jamais `SECURE_ANALYZERS_PREFIX` (ni `*_ANALYZER_IMAGE`) redéfini dans le YAML.
- Auto DevOps active tout d'un coup avec peu de contrôle ; en production, préférer l'include explicite des
  templates de scan.

| Panne | Cause |
|---|---|
| Scanner non exécuté | Template non inclus ou rules qui l'écartent |
| failed, 0 job | Stage `dast` absent |
| SAST 0 finding | Langage non détecté (`SAST_DEFAULT_ANALYZERS`) |
| Container Scanning en échec | `CS_IMAGE` ou build raté |
| DAST timeout | URL ou réseau du runner |
| Widget absent | Édition ou rapports |
| Dependency Scanning 0 | Pas de lockfile |

Supply chain (SBOM, cosign, attestation) : `references/securite-pipeline.md` §5.

## 6. Release

Le mot-clé `release:` exige `glab` dans le PATH (image `registry.gitlab.com/gitlab-org/cli`) ; release-cli est
déprécié depuis 18.0, retrait prévu en 20.0. Tags de version protégés.

## 7. Checklist du pipeline de livraison propre

Stages lint → test → build → deploy (le plus rapide d'abord), jobs nommés de façon descriptive (`test:unit`),
chaque stage déclaré, workflow sans doublon, needs pour le DAG, cache = téléchargements / artefacts = résultats
avec `expire_in`, rapports en `when: always`, images épinglées, deploy prod manuel + resource_group + tag
ancré + non interruptible + jamais en MR, environnement déclaré, review apps avec on_stop, job d'arrêt
`allow_failure: true`. Un pipeline en statut « manual » ne devient jamais success seul : juger la santé sur les
jobs (aucun failed, aucun canceled).
