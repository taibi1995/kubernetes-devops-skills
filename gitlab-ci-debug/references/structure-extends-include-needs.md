# Structure : extends, ancres, !reference, include, composants, needs, matrices

## Sommaire
1. extends, ancres, !reference
2. include (5 types) et épinglage
3. Composants CI/CD
4. needs (DAG)
5. parallel / matrix
6. Cache avancé (policy, fallback, partage)

---

## 1. extends, ancres, !reference

- Job caché `.nom` : jamais exécuté. Panne classique « mon job n'apparaît pas » = son nom commence par un point.
- **extends** : fusionne les DICTIONNAIRES en profondeur, REMPLACE les listes (`script`, `before_script`,
  `services`, `rules`, `needs`...) et les scalaires, sans rien signaler. Plusieurs parents : le DERNIER de la
  liste gagne. 11 niveaux maximum, 3 recommandés.
- Pour AJOUTER à une liste héritée : `- !reference [.base, script]` puis ses lignes (fonctionne entre fichiers
  inclus), ou utiliser une clé absente chez le parent.
- **Ancres** `&a` / `*a` / `<<:` : fusion SUPERFICIELLE ; avec `<<: [*a, *b]` la PREMIÈRE gagne (l'inverse
  d'extends) ; une clé du job l'emporte. Une ancre est LOCALE à son fichier (invisible depuis un include et
  inversement) ; utilisée avant sa définition → erreur YAML.
- `coverage:`, `rules:`, `artifacts:` perdus en factorisant = la fonctionnalité disparaît, pipeline toujours vert.
- Préfixer les jobs cachés par techno (`.node_build`) : deux templates avec le même nom de job caché se
  marchent dessus (variables écrasées).
- Diagnostic : Pipeline editor > **View merged YAML** montre le job APRÈS fusion ; c'est la seule vérité.

## 2. include (5 types) et épinglage

| Type | Usage | Risque |
|---|---|---|
| `local` | même dépôt, chemin depuis la RACINE (`/ci/x.yml`, pas de `../`) | — |
| `project` + `file` + `ref` | templates partagés | sans `ref` = HEAD de la branche par défaut |
| `remote` | URL | retéléchargé à chaque pipeline, aucune intégrité → chaîne d'approvisionnement |
| `template` | templates officiels GitLab | DAST exige le stage `dast` |
| `component` | catalogue (17.0+) | `@main` / `~latest` mouvants |

Épinglage de `ref` (du pire au meilleur) : absent (HEAD) → branche (mouvante) → tag non protégé (déplaçable :
`git tag -f` + push forcé) → tag protégé (figé sous condition, rien ne garantit l'immuabilité) → **SHA complet
de 40 caractères** (immuable ; version en commentaire ; un SHA court peut devenir ambigu).

`include:remote` à garder : `integrity: sha256-<base64>` (17.9+ ; base64, pas hexadécimal ; empreinte
différente → le pipeline échoue). Calcul : `curl -sSf URL | openssl dgst -sha256 -binary | openssl base64 -A`.
`project` verrouille la SOURCE, `integrity` verrouille le CONTENU. Mieux : migrer remote → project + SHA.

Règles : fichiers fusionnés AVANT l'évaluation ; garder `stages:` et `workflow:` dans le fichier principal ;
150 fichiers inclus maximum ; includes circulaires = erreur ; profondeur recommandée 2 ; `include:rules`
possible (au-delà de 3 includes conditionnels, mettre des rules sur les jobs). Un fichier qui ne contient que
des jobs cachés ne crée aucun job sans un `extends`.

Erreurs : `include config from '/x.yml' not found` (chemin, `/` initial, fichier renommé, ref inexistant) ;
`project not found` / 403 (chemin de groupe/sous-groupe, au moins Guest sur le projet de templates) ; job
hérité introuvable (nom exact dans le template). Debug : View merged YAML, ou
`GET /projects/:id/ci/lint?dry_run=true&ref=main` → `merged_yaml` + liste `includes`.

## 3. Composants CI/CD

- GA en 17.0. Référence `<fqdn>/<namespace>/<projet>/<template>@<version>` ; utiliser `$CI_SERVER_FQDN`.
- Fichier : `spec: inputs:` puis `---` puis le contenu. Interpolation `$[[ inputs.x ]]` (pas `${{ }}`, pas
  `$VAR`), évaluée AVANT la création du pipeline.
- Un input sans `default` est OBLIGATOIRE (`input 'x' is required`). Types string (défaut), number, boolean,
  array, validés à la création (`invalid input type`). Typer limite les injections.
- Le stage passé en input doit exister dans `stages:` du projet consommateur.
- Épingler par SHA (préféré) ou tag de version, jamais `@main` ni `~latest` ; le catalogue ne garantit pas la
  sécurité. Un changement « invisible » = version épinglée, il faut l'incrémenter.
- Publier : projet marqué « CI/CD Catalog project » (Owner) + RELEASE sur un tag semver (un tag seul ne suffit
  pas) + README. Absent du catalogue = pas de release. `component not found` = chemin ou catalogue non activé.
- Semver : supprimer/renommer un input ou changer un défaut = MAJEURE ; nouvel input optionnel = mineure.
- Aucun secret dans un composant ou template (lisible par tous).
- Tester avec `@$CI_COMMIT_SHA` dans un trigger `strategy: mirror`.
- Instance auto-hébergée : un composant de gitlab.com ne se consomme pas directement (miroir + catalogue + release).
- Pour les paramètres non secrets d'un pipeline : préférer `spec:inputs` (pipeline inputs, 17.7+) aux variables.

## 4. needs (DAG)

- Sans needs : on attend TOUT le stage précédent. `needs` = les vraies dépendances, même dans le même stage.
  `needs: []` = démarre immédiatement (lint, format, SAST, secrets).
- AVEC needs, le job ne reçoit QUE les artefacts des jobs listés. `- job: x` + `artifacts: false` pour
  attendre sans télécharger.
- Cible conditionnelle (rules, changes) : `optional: true`, sinon pipeline refusé (`needs ... was not added`).
  Revers : si toutes les cibles sont absentes, plus rien ne retient le job (un deploy peut partir seul).
- needs vers un job CACHÉ = toujours refusé ; viser le job visible.
- 50 entrées maximum (configurable en self-managed). `circular dependency detected`.
- needs vers un job `parallel`/matrix : attend TOUTES les instances. `needs:parallel:matrix` vise une instance,
  variables dans le MÊME ORDRE que dans le job source (sinon `job not found`).
- Ne pas mélanger `needs` et `dependencies` dans un job.
- `needs:project` : artefacts d'un autre projet (même instance, ref obligatoire, allowlist du jeton côté SOURCE).
- Container Scanning après un build : stage postérieur ou `needs:` vers le build (même stage sans needs =
  parallèle, l'image n'existe pas encore).

## 5. parallel / matrix

- `parallel: N` = N copies identiques (`CI_NODE_INDEX`, `CI_NODE_TOTAL`) ; `parallel:matrix` = une instance par
  combinaison (produit cartésien dans une entrée ; plusieurs entrées = configurations groupées).
- 200 jobs maximum par matrice (`This job could not be created`). Une liste vide `[]` ne génère rien.
- Noms des jobs : `job: [22]`, `job: [22, postgres:15]` — garder des valeurs courtes.
- Mettre la variable de matrice dans les noms d'artefacts et de rapports (sinon tous `junit.xml`).
- Couverture d'une suite découpée = MOYENNE des jobs : elle baisse par construction, pas une régression.
- `image: python:$VER` ne s'épingle pas par digest : tag précis, ou image complète dans la valeur de matrice.
- matrix + rules : la matrice est dépliée PUIS filtrée (`- if: $VAR != "24"` + `when: never`) ;
  `rules:variables` n'est pas un filtre.
- `allow_failure: exit_codes` s'applique à toutes les instances ; une version expérimentale = job séparé.
- Une seule version en échec = incompatibilité (script_failure) : corriger, ne pas relancer.

## 6. Cache avancé

- `policy` : pull-push (défaut) sur le job qui alimente (idéalement un seul, en `.pre`), `pull` pour les
  consommateurs, `push` pour régénérer (job planifié).
- Un `cache:` de job REMPLACE celui de `default:` : un job qui n'écrit que `policy: pull` ne restaure RIEN.
  Factoriser via un job caché `.npm-cache` + `extends`.
- `key: files: [package-lock.json]` (invalidé quand le lock change), `$CI_COMMIT_REF_SLUG` (par branche) ;
  sans key → `default` partagée par toutes les branches. Jamais `$CI_COMMIT_SHA`.
- `fallback_keys` : noms littéraux (`npm-$CI_DEFAULT_BRANCH`).
- Plusieurs caches par job : une liste.
- Symptômes : durée qui varie sans raison (cache aléatoire), cache incohérent (écritures concurrentes), jamais
  invalidé (clé statique).
