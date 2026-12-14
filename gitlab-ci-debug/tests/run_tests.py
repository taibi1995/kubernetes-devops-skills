#!/usr/bin/env python3
"""Tests de non-régression de check_gitlab_ci.py (sans réseau, sans GitLab).

  python3 tests/run_tests.py        # depuis le dossier du skill

Vérifie :
  1. chaque cas de tests/cas/ produit EXACTEMENT les constats attendus (gravité + règle) et le bon code retour ;
  2. le cas « pipeline-propre » ne produit aucun constat (pas de faux positif) ;
  3. un secret écrit en clair est détecté et masqué (le jeton factice est fabriqué ici, jamais versionné) ;
  4. stdin, --json et le code retour d'usage fonctionnent ;
  5. chacune des règles du script est couverte par au moins un cas.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
SCRIPT = ICI.parent / "scripts" / "check_gitlab_ci.py"
CAS = ICI / "cas"

ATTENDU = {
    'structure-globale': ('.gitlab-ci.yml', 2, ['ATTENTION:JOB-REDEFINI', 'ERREUR:CLE-RACINE', 'ERREUR:DEFAULT-CLE', 'ERREUR:EXTENDS-PROFONDEUR', 'ERREUR:RULES-LISTE', 'INFO:EXTENDS-PROFONDEUR', 'INFO:GLOBAL-DEPRECIE', 'INFO:IMAGE-SANS-DIGEST']),
    'workflow-tags': ('.gitlab-ci.yml', 1, ['ATTENTION:WORKFLOW-TAG-SEUL', 'INFO:IMAGE-SANS-DIGEST', 'INFO:TAGS-RUNNER', 'INFO:WORKFLOW-SOURCES']),
    'secret-url': ('.gitlab-ci.yml', 2, ['ATTENTION:ECHO-SECRET', 'ERREUR:SECRET-URL', 'INFO:IMAGE-SANS-DIGEST']),
    'outil-absent': ('.gitlab-ci.yml', 1, ['ATTENTION:DIND', 'ATTENTION:OUTIL-ABSENT', 'INFO:IMAGE-SANS-DIGEST']),
    'cas-rares': ('.gitlab-ci.yml', 2, ['ATTENTION:CACHE-CLE-SHA', 'ATTENTION:CACHE-HORS-PROJET', 'ATTENTION:CACHE-RESULTAT', 'ATTENTION:DIFF-HEAD1', 'ATTENTION:DIND', 'ATTENTION:EXISTS-TRIGGER', 'ATTENTION:JOB-JAMAIS-CREE', 'ATTENTION:MATRICE-RULES-VARIABLES', 'ATTENTION:NEEDS-CONDITIONNEL', 'ATTENTION:NEEDS-MATRICE-ORDRE', 'ATTENTION:RAPPORT-PERDU', 'ATTENTION:RULE-DOTENV', 'ATTENTION:STOP-BLOQUANT', 'ATTENTION:STYLES-MELES', 'ATTENTION:TRIGGER-ARTEFACT-NEEDS', 'ATTENTION:TRIVY-SPDX', 'ATTENTION:WORKFLOW-MR-SEUL', 'ERREUR:COVERAGE-REGEX', 'ERREUR:EXTENDS-CYCLE', 'ERREUR:EXTENDS-INCONNU', 'ERREUR:MATRICE-200', 'ERREUR:ONLY-ET-RULES', 'ERREUR:REFERENCE-CLE', 'ERREUR:REFERENCE-INCONNUE', 'ERREUR:RETRY-MAX', 'ERREUR:SYFT-SANS-SHELL', 'ERREUR:WORKFLOW-WHEN', 'INFO:CACHE-NODE-MODULES', 'INFO:DEPLOY-RESOURCE-GROUP', 'INFO:DEPLOY-SANS-ENVIRONMENT', 'INFO:IMAGE-SANS-DIGEST', 'INFO:RETRY-LARGE', 'INFO:TAGS-RUNNER', 'INFO:TRIGGER-DEPEND', 'INFO:WORKFLOW-SOURCES']),
    'cles-dupliquees': ('.gitlab-ci.yml', 1, ['ATTENTION:CLE-DUPLIQUEE']),
    'composant': ('template.yml', 2, ['ATTENTION:ENTRYPOINT', 'ERREUR:INPUT-INCONNU', 'ERREUR:INPUT-SYNTAXE', 'INFO:INPUT-OBLIGATOIRE']),
    'includes': ('.gitlab-ci.yml', 2, ['ATTENTION:COMPOSANT-MOUVANT', 'ATTENTION:REF-BRANCHE', 'ERREUR:COMPOSANT-VERSION', 'ERREUR:INCLUDE-INTEGRITY', 'ERREUR:INCLUDE-LOCAL', 'ERREUR:INCLUDE-SANS-FILE', 'INFO:COMPOSANT-TAG', 'INFO:REF-SHA-COURT', 'INFO:REF-TAG']),
    'needs-matrice': ('.gitlab-ci.yml', 2, ['ATTENTION:MATRICE-VIDE', 'ATTENTION:NEEDS-ET-DEPENDENCIES', 'ERREUR:NEEDS-50', 'ERREUR:NEEDS-INCONNU', 'ERREUR:PARALLEL-200', 'INFO:MATRICE-ARTEFACTS', 'INFO:NEEDS-VIDE']),
    'pipeline-casse': ('.gitlab-ci.yml', 2, ['ATTENTION:CACHE-VIDE', 'ATTENTION:CHANGES-SANS-IF', 'ATTENTION:COVERAGE-CAPTURE', 'ATTENTION:CURL-VERBOSE', 'ATTENTION:DEPLOY-INTERRUPTIBLE', 'ATTENTION:DEPLOY-MR', 'ATTENTION:DEPLOY-REGLE-LARGE', 'ATTENTION:DEPLOY-RESOURCE-GROUP', 'ATTENTION:DOUBLONS-MR', 'ATTENTION:ECHO-SECRET', 'ATTENTION:IMAGE-LATEST', 'ATTENTION:INCLUDE-INTROUVABLE', 'ATTENTION:INCLUDE-REMOTE', 'ATTENTION:INCLUDE-SANS-REF', 'ATTENTION:JUNIT-WHEN', 'ATTENTION:KANIKO-GCR', 'ATTENTION:LOGIN-P', 'ATTENTION:NEEDS-CONDITIONNEL', 'ATTENTION:OUTIL-ABSENT', 'ATTENTION:REGLE-INATTEIGNABLE', 'ATTENTION:RETRY-DEPRECIE', 'ATTENTION:RETRY-INTERDIT', 'ATTENTION:SECRET-YAML', 'ATTENTION:SET-X', 'ATTENTION:TRIGGER-STRATEGY', 'ERREUR:CLE-INCONNUE', 'ERREUR:DEBUG-TRACE', 'ERREUR:ENTRYPOINT', 'ERREUR:NEEDS-CACHE', 'ERREUR:SANS-SCRIPT', 'ERREUR:SECRETS-SANS-ID-TOKENS', 'ERREUR:STAGE-DAST', 'ERREUR:STAGE-INCONNU', 'ERREUR:TRIGGER-SCRIPT', 'INFO:DEPLOY-FREEZE', 'INFO:IMAGE-SANS-DIGEST', 'INFO:OU-TRUE']),
    'pipeline-propre': ('.gitlab-ci.yml', 0, []),
    'pre-seul': ('.gitlab-ci.yml', 1, ['ATTENTION:PRE-SEUL']),
    'que-des-caches': ('.gitlab-ci.yml', 2, ['ERREUR:AUCUN-JOB']),
    'regles-environnements': ('.gitlab-ci.yml', 2, ['ATTENTION:DEPLOY-RESOURCE-GROUP', 'ATTENTION:ON-STOP-ACTION', 'ATTENTION:REVIEW-SANS-STOP', 'ATTENTION:STYLES-MELES', 'ERREUR:ON-STOP-INCONNU', 'ERREUR:REGLE-CLE', 'ERREUR:REGLE-WHEN', 'ERREUR:TRIGGER-ARTEFACT', 'ERREUR:TRIGGER-CHEMIN', 'ERREUR:TRIGGER-INCLUDE-3', 'INFO:CACHE-SANS-CLE', 'INFO:DEPLOY-FREEZE', 'INFO:ONLY-DEPRECIE', 'INFO:TRIGGER-BRANCHE']),
    'runner-config': ('config.toml', 2, ['ATTENTION:RUNNER-PRIVILEGED', 'ATTENTION:RUNNER-S3-CLES', 'ERREUR:RUNNER-SOCKET', 'INFO:RUNNER-ALLOWED-IMAGES', 'INFO:RUNNER-CAP-DROP', 'INFO:RUNNER-CONCURRENT', 'INFO:RUNNER-NNP', 'INFO:RUNNER-PULL-POLICY']),
    'runner-services': ('config.toml', 1, ['ATTENTION:RUNNER-SERVICES-PRIV']),
    'scripts-secrets': ('.gitlab-ci.yml', 2, ['ATTENTION:COSIGN-V2', 'ATTENTION:IMAGE-DEFAUT', 'ATTENTION:IMAGE-LATEST', 'ATTENTION:PRINTENV', 'ATTENTION:RELEASE-CLI', 'ATTENTION:RUNNER-EXEC', 'ATTENTION:SAST-SARIF', 'ATTENTION:SCAN-HISTORIQUE', 'ATTENTION:SCANNER-DETOURNE', 'ERREUR:CI_JOB_JWT', 'INFO:DEPLOY-RESOURCE-GROUP', 'INFO:DEPLOY-SANS-ENVIRONMENT', 'INFO:NPM-SCRIPTS', 'INFO:REGEX-NON-ANCREE']),
    'structure-liste': ('.gitlab-ci.yml', 2, ['ERREUR:STRUCTURE']),
    'toml-invalide': ('config.toml', 2, ['ERREUR:TOML-INVALIDE']),
    'yaml-tabulation': ('.gitlab-ci.yml', 2, ['ERREUR:YAML-INVALIDE', 'ERREUR:YAML-TAB']),
}


def lancer(args, entree=None):
    r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, input=entree)
    return r.returncode, r.stdout, r.stderr


def constats(fichier, racine):
    rc, out, _ = lancer([str(fichier), "--json", "--racine", str(racine)])
    j = json.loads(out)
    return rc, sorted({c["gravite"] + ":" + c["regle"] for c in j["constats"]}), j


echecs, vues, n = [], set(), 0


def verifier(nom, cond, detail=""):
    global n
    n += 1
    print(("  ok   " if cond else "  ÉCHEC ") + nom + ("" if cond else f"\n         {detail}"))
    if not cond:
        echecs.append(nom)


print("1. Cas de référence")
for nom, (fichier, rc_attendu, attendu) in ATTENDU.items():
    rc, trouve, _ = constats(CAS / nom / fichier, CAS / nom)
    vues |= {t.split(":", 1)[1] for t in trouve}
    manque, enplus = sorted(set(attendu) - set(trouve)), sorted(set(trouve) - set(attendu))
    verifier(f"{nom:24} {len(trouve):3} constats, code {rc}", trouve == attendu and rc == rc_attendu,
             f"code {rc} (attendu {rc_attendu}) ; manquants {manque} ; en trop {enplus}")

print("2. Pas de faux positif")
verifier("pipeline-propre : 0 constat, code 0", ATTENDU["pipeline-propre"][2] == [] and ATTENDU["pipeline-propre"][1] == 0)

print("3. Secret en clair (jeton factice fabriqué à la volée)")
faux = "glpat-" + "Zz9" * 7
with tempfile.TemporaryDirectory() as tmp:
    f = Path(tmp) / ".gitlab-ci.yml"
    f.write_text(f"job:\n  script:\n    - curl -H 'PRIVATE-TOKEN: {faux}' https://gitlab.exemple.test\n")
    rc, trouve, j = constats(f, tmp)
    vues |= {t.split(":", 1)[1] for t in trouve}
    verifier("SECRET-EN-CLAIR détecté en ERREUR", "ERREUR:SECRET-EN-CLAIR" in trouve and rc == 2, str(trouve))
    verifier("la valeur du secret n'est jamais réaffichée", faux not in json.dumps(j))

print("4. Interface")
rc, out, _ = lancer(["-", "--sans-info"], entree="build:\n  stage: biuld\n  script: make\n")
verifier("stdin : stage inconnu → code 2", rc == 2 and "STAGE-INCONNU" in out, out[:200])
rc, out, err = lancer([])
verifier("sans argument → code 3 (usage)", rc == 3, f"code {rc}")
rc, out, err = lancer([str(CAS / "absent" / ".gitlab-ci.yml")])
verifier("fichier absent → code 3 et message clair", rc == 3 and "introuvable" in err and "Traceback" not in err, err[:200])
rc, out, _ = lancer([str(CAS / "pipeline-propre" / ".gitlab-ci.yml"), "--json"])
verifier("--json : sortie JSON valide", rc == 0 and json.loads(out)["compte"] is not None)

print("5. Couverture des règles")
src = SCRIPT.read_text()
regles = set()
for m in re.finditer(r"self\.ajouter\(", src):        # 1er littéral en MAJUSCULES après chaque ajouter(
    r = re.search(r'"([A-Z][A-Z0-9_]*(?:-[A-Z0-9_]+)*)"', src[m.end():m.end() + 250])
    if r:
        regles.add(r.group(1))
regles -= {"ERREUR", "ATTENTION", "INFO"}      # gravités, pas des règles
non_couvertes = sorted(regles - vues)
verifier(f"{len(regles) - len(non_couvertes)}/{len(regles)} règles déclenchées par au moins un cas",
         not non_couvertes, f"non couvertes : {non_couvertes}")

print(f"\n{n - len(echecs)}/{n} vérifications réussies")
sys.exit(1 if echecs else 0)
