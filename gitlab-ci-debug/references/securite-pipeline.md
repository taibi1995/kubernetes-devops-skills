# Sécuriser un pipeline GitLab CI : attaques, durcissement, secrets, protections, supply chain, audit

## Sommaire
1. Les 7 attaques à connaître
2. Durcissement en 10 mesures
3. Secrets
4. Branches, tags, fusion, environnements, gel
5. Supply chain : SBOM, signature, attestation
6. Audit et conformité
7. Revue de sécurité : ordre de lecture

---

## 1. Les 7 attaques à connaître

Pourquoi GitLab CI est exposé : le `.gitlab-ci.yml` vit dans le dépôt (un Developer sur une branche non
protégée change la CI sans revue), les variables non protégées sont injectées partout, une MR de fork peut
tourner dans le parent, l'allowlist du job token peut être ouverte, une variable du YAML peut détourner les
scanners. (OWASP CICD-SEC-04, Poisoned Pipeline Execution.)

| # | Attaque | Défense |
|---|---|---|
| 1 | **PPE direct** : une branche modifie le YAML pour exfiltrer `$DEPLOY_TOKEN` | Variables **Protected** ; deploy limité à `$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH` + environment ; `npm install --ignore-scripts`. Audit : `GET /projects/:id/variables` → `{key, protected, masked}` (Maintainer, scope api) |
| 2 | **PPE indirect** : on modifie un SCRIPT appelé par la CI (scripts/*.sh, Makefile, Dockerfile, compose, Terraform) | CODEOWNERS + approbation obligatoire (Premium) ; en CE rien n'est imposé ; tests de MR sans secrets ; deploy seulement sur main. « Pipelines must succeed » bloque la fusion, pas le démarrage. 18.1+ : l'option « MR pipelines access protected variables and runners » ne vaut que si source ET cible sont protégées, même projet |
| 3 | **Fork exécuté dans le parent** (« Run pipeline in the parent project » : YAML du fork + variables du parent ; pas d'avertissement via l'API ou `/rebase`) | Variables Protected + `ci_allow_fork_pipelines_to_run_in_parent_project=false` (API projets, défaut true). La garde YAML `$CI_MERGE_REQUEST_SOURCE_PROJECT_ID != $CI_PROJECT_ID` n'est que du confort : l'attaquant contrôle le YAML |
| 4 | **Runner partagé** privileged ou `docker.sock` monté → `docker ps`/`inspect` des voisins → leurs secrets | `privileged=false`, pas de socket, `cap_drop ALL` ; runners dédiés taggés ; runners éphémères. Vérifier : `grep -nE "privileged|docker.sock" /etc/gitlab-runner/config.toml` |
| 5 | **CI_JOB_TOKEN** (mouvement latéral, droits de l'utilisateur déclencheur) | Allowlist côté projet ACCÉDÉ, jamais « All groups and projects » ; PAT/Deploy tokens à scope minimal. Audit : `GET /projects/:id/job_token_scope` (`inbound_enabled: false` = ouvert) ; vérifier les anciens projets |
| 6 | **Scanners détournés** : `SECURE_ANALYZERS_PREFIX` (`DS_ANALYZER_IMAGE`, `DAST_BROWSER_IMAGE`) redéfini → faux scanner, 0 vulnérabilité ou exfiltration, aucun avertissement | Scan Execution Policies (Ultimate) ; variable de GROUPE (attention : une variable de projet du même nom l'emporte, et une variable de lancement sur les deux). Un job `.pre` de garde n'arrête qu'une erreur, pas un attaquant |
| 7 | **`include: remote`** téléchargé à chaque pipeline, sans intégrité | `project:` + SHA de 40 caractères ou composant épinglé ; `integrity:` si remote inévitable. Un tag protégé protège de l'accident, pas d'un attaquant qui a les droits |

Outil : poutine (`poutine analyze_local . -s gitlab`, `analyze_repo`, `analyze_org`) ; il ne voit ni les
forks ni les runners.

## 2. Durcissement en 10 mesures

1. **CI_JOB_TOKEN** : par défaut, allowlist = le projet seul (`enforce_ci_inbound_job_token_scope_enabled`).
   Un projet PRIVÉ voisin est refusé (`Authentication by CI/CD job token not allowed from X to project #N`),
   mais un projet INTERNE se clone : passer `repository_access_level`, `merge_requests_access_level`,
   `builds_access_level` à private ensemble. Permissions fines (18.3) : READ_ plutôt qu'ADMIN_ (elles ne
   ferment pas le registre de conteneurs). Service tiers : `id_tokens` avec un `aud` par destination.
2. **privileged** : `false`, `cap_drop ALL`, `no-new-privileges` ; kaniko ; compromis
   `services_privileged` + `allowed_privileged_services = ["docker:*-dind-rootless"]` (aussi dans
   `allowed_services` si définie). Vérifier : `docker inspect --format '{{.Name}} {{.HostConfig.Privileged}}'`.
3. **Runners par niveau de confiance** (public/fork, interne, déploiement protégé `limit=1`), `--run-untagged=false`.
4. **Images par digest** : tag poisoning réel (mars 2026, trivy-action et images trivy réécrites). Digest de
   l'INDEX : `docker buildx imagetools inspect img | awk '/^Digest:/{print $2}'` — pas `manifests[0]` (une seule
   plateforme : casse sur arm64). Renovate `pinDigests: true`.
5. **Includes** : project + SHA ; `integrity: sha256-<base64>` pour un remote.
6. **`allowed_images` / `allowed_services`** : absent = `["**"]`. Vérifier que la CLÉ existe. Refus :
   `image is not allowed`.
7. **Forks** : `ci_allow_fork_pipelines_to_run_in_parent_project=false`.
8. **Branches protégées** (§4).
9. **Deploy** jamais en MR ; en Free/CE les approbations sont OPTIONNELLES (le verrou réel = branche protégée +
   Pipelines must succeed).
10. **Scanner de pipeline** : plumber / poutine (`references/outils-glab-lint-plumber.md`).

Un pipeline qui casse après durcissement révèle une dépendance implicite : la documenter, ne pas rouvrir.

## 3. Secrets

- Quatre mécanismes INDÉPENDANTS, aucun actif par défaut : **Protected** (seulement branches/tags protégés),
  **Masked** (masquage dans les logs ; « Masked and hidden » 17.4+ : valeur jamais réaffichée, choix à la
  création), type **File** (la variable contient un CHEMIN), **portée d'environnement**.
- Protected ≠ Masked : une variable seulement Protected s'affiche en clair dans les logs de main. Secret
  réel = les deux.
- Masked : ≥ 8 caractères, une ligne, alphabet Base64/URL-safe (`Masked variable cannot be set`) ;
  multi-lignes (clé SSH, PEM) → type File + `chmod 600 "$VAR"` (un `cat "$VAR"` affiche la clé).
- Variable absente sur une feature branch parce que Protected : NORMAL. Ne jamais déprotéger pour débloquer.
- Aucun secret dans le YAML, un composant ou un template (versionnés, lisibles).
- Vault : mot-clé `secrets:` (Premium/Ultimate) + `id_tokens: VAULT_ID_TOKEN: {aud: ...}` OBLIGATOIRE
  (`CI_JOB_JWT`/`_V2` supprimés en 17.0 → 401). `vault: chemin/champ@moteur`. Côté Vault : `jwks_url`,
  `bound_issuer` identique à l'URL GitLab (https compris), `bound_audiences` = aud (exigé Vault 1.17+),
  `bound_claims {project_id, ref_protected: "true"}`, TTL court. PIÈGE : `bound_claims.project_id=42` en
  notation pointée est accepté puis IGNORÉ → n'importe quel projet s'authentifie ; vérifier avec `vault read`.
  En CE : approle depuis le script.
- Détection : template Secret-Detection (artefact en CE), gitleaks (`entrypoint: [""]`,
  `gitleaks detect --source . --report-format sarif`, `artifacts: when: always` car il sort en 1 quand il
  trouve). Fuite = RÉVOQUER chez le fournisseur.
- Rotation sans coupure : créer `TOKEN_V2` (Protected + Masked) → script `TOKEN="${TOKEN_V2:-$TOKEN}"` →
  vérifier → supprimer l'ancien et renommer → révoquer chez le fournisseur.
- Ne jamais afficher un secret (echo, set -x, curl -v, printenv, CI_DEBUG_TRACE) : voir
  `job-en-echec-logs.md` §9.

## 4. Branches, tags, fusion, environnements, gel

| Mécanisme | Édition | Réglage cible |
|---|---|---|
| Branche protégée | toutes | main : push = No one (0), merge = Maintainers (40), force push interdit ; motifs `release/*` (s'appliquent aux branches futures) |
| Tag protégé | toutes | `v*`, création = Maintainers (sinon un Developer crée `v2.0.0` et lance une release avec les secrets de prod) |
| Pipelines must succeed + All threads resolved | toutes | Exige l'EXISTENCE d'un pipeline réussi : une MR sans pipeline ne fusionne pas ; un pipeline skipped bloque sauf « Allow merge after skipped pipelines » |
| Approbations obligatoires, CODEOWNERS | Premium | En Free l'approbation existe mais n'empêche rien |
| Environnement protégé + approbations | Premium | Le job passe en `blocked` ; en CE : `when: manual` sur branche protégée |
| Deploy freeze | toutes | Ne fait que définir `$CI_DEPLOY_FREEZE` : règle `when: never` obligatoire ; cron + fuseau (sinon UTC) |
| Push rules | Premium | Commits signés, regex ; en API encoder `+` en `%2B` |

Vérifier par l'API (seule preuve) : `protected_branches` (`push_access_levels [{0}]`, `allow_force_push false`),
`protected_tags`, projet (`only_allow_merge_if_pipeline_succeeds`, `..._all_discussions_are_resolved`,
`allow_merge_on_skipped_pipeline`), `freeze_periods`. 403 = scope api ou rôle < Maintainer.
Cause fréquente des incidents : décalage de NOM (master protégée alors qu'on pousse sur main, `prod` contre
`production`), sensible à la casse.

## 5. Supply chain : SBOM, signature, attestation

- Trois couches : SBOM (quoi : Syft, Trivy ; SPDX, CycloneDX), signature (intégrité : cosign), attestation
  (provenance : `cosign attest`, SLSA). Signer sans VÉRIFIER avant le déploiement ne sert à rien : job
  `verify` bloquant ; côté cluster Kyverno ou Connaisseur.
- Syft : l'image `anchore/syft` n'a PAS de shell → Alpine épinglée + release vérifiée par checksum.
- `trivy sbom` sur le SPDX de Syft : « Unsupported os family », sortie 0, gate VERT sans rien vérifier → scanner
  le CycloneDX.
- Gate de vulnérabilités : `--exit-code 1` + `--format json --output` + `artifacts: when: always`.
  `.trivyignore` : un CVE trié par ligne avec la RAISON et la date en commentaire ; écarter d'autres CVE pour
  passer au vert = retirer le scanner. Correction réelle : changer l'image de base.
- cosign v3 : signer le DIGEST (`crane digest`), clé `COSIGN_PRIVATE_KEY` Protected + Masked écrite dans `/tmp`
  puis supprimée en after_script ; `cosign signing-config create` vide = pas de Rekor public (un registre privé ne
  publie pas ses digests) → vérifier avec `--insecure-ignore-tlog=true` (sinon `not enough verified log entries`).
  Keyless (`id_tokens SIGSTORE_ID_TOKEN aud: sigstore`) seulement avec un émetteur reconnu par Fulcio
  (gitlab.com). Options v2 `--fulcio-url/--rekor-url/--oidc-issuer` → `cannot specify service URLs and use
  signing config`.
- Dépannage : `no signatures found` (non signée ou mauvaise clé), `MANIFEST_UNKNOWN` (registre sans OCI
  artifacts), `UNAUTHORIZED` (login cosign), `getting remote image` (tag absent), SBOM à 0 paquet (image scratch).

## 6. Audit et conformité

- Audit events immuables : projet (Maintainer), groupe (Owner), instance (Admin). Interface = Premium ;
  API `GET /projects/:id/audit_events?created_after=AAAA-MM-JJ` (en CE, journal limité).
- À surveiller : protected_branch créée/supprimée, approval_rule, environment_unprotected, variable
  créée/modifiée/supprimée, runner_registration, member_added, deploy_key_added, merge_request_approved,
  pipeline_schedule_created.
- Imposer des jobs : pipeline execution policy (Ultimate, GA 17.3) ; compliance pipelines DÉPRÉCIÉS depuis
  17.3 ; ne pas cumuler les deux. En CE : include obligatoire épinglé par SHA + scan qui vérifie sa présence.
- Streaming vers SIEM = Ultimate ; en CE, cron + API.

## 7. Revue de sécurité : ordre de lecture

1. `check_gitlab_ci.py` sur le YAML (secrets en clair, includes, images, debug, dind, deploy en MR).
2. Variables du projet : Protected/Masked (`glab variable list`, ou API).
3. Branches et tags protégés, règles de fusion (API).
4. Job token : allowlist, `inbound_enabled`.
5. Forks : `ci_allow_fork_pipelines_to_run_in_parent_project`.
6. Runners : `check_gitlab_ci.py config.toml` (admin), shared runners sur projets sensibles.
7. Scanner de pipeline (plumber) pour un score et les chemins d'attaque.
Présenter les constats par chemin d'attaque (« si X, alors un attaquant peut Y »), du plus grave au moins grave.
