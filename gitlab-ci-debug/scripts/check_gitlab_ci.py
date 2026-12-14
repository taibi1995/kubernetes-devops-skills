#!/usr/bin/env python3
"""
check_gitlab_ci.py — analyse STATIQUE d'un .gitlab-ci.yml (et des includes locaux), hors ligne, en lecture seule.

Usage :
  python3 check_gitlab_ci.py .gitlab-ci.yml [autre.yml ...] [--racine DIR] [--json] [--sans-info]
  cat .gitlab-ci.yml | python3 check_gitlab_ci.py -
  python3 check_gitlab_ci.py /etc/gitlab-runner/config.toml      # revue de sécurité d'un runner

Ce que le script trouve :
  - structure : YAML invalide, tabulations, clés dupliquées, clé inconnue (faute de frappe), job sans script,
    aucun job visible, stage non déclaré (pipeline rouge à 0 job), only/except mêlés à rules ;
  - références : needs / extends / !reference vers un job absent ou caché, needs > 50, cycles, matrice > 200 ;
  - rules et workflow : règle inatteignable, job jamais créé, changes sans if, variable dotenv dans une rule,
    workflow qui ne crée aucun pipeline sur un push, doublons branche + MR, when interdit dans workflow ;
  - livraison : déploiement depuis une MR, sans resource_group, interruptible, on_stop cassé, rapports
    perdus quand le job échoue (junit, scanners), regex de couverture sans groupe de capture ;
  - cache : cache de job qui ne restaure rien, clé sur le SHA, dist/ en cache, chemins hors du projet ;
  - fiabilité : retry sur script_failure, valeurs dépréciées, retry > 2 ;
  - enfants et multi-projet : trigger avec script, sans strategy, trop de fichiers, artefact sans needs ;
  - sécurité : secrets en clair, CI_DEBUG_TRACE, set -x, curl -v, printenv, docker login -p, CI_JOB_JWT,
    SECURE_ANALYZERS_PREFIX redéfini, include sans ref ou sur une branche, remote sans integrity,
    images latest / sans digest, kaniko sans entrypoint, dind (privileged), release-cli déprécié.

Ce qu'il ne peut PAS voir : les variables de projet/groupe, les runners réels et leurs tags, les droits,
le contenu des includes distants (project, remote, template, component), l'état des branches protégées.
Confirmer avec CI Lint (`glab ci lint`, ou l'API /ci/lint avec dry_run) et View merged YAML.

Code retour : 2 = au moins une ERREUR, 1 = au moins une ATTENTION, 0 = rien de bloquant, 3 = usage.
"""
import sys, os, re, json, glob, difflib

try:
    import yaml
except ImportError:
    print("PyYAML manquant : pip install pyyaml", file=sys.stderr)
    sys.exit(3)

ERREUR, ATTENTION, INFO = "ERREUR", "ATTENTION", "INFO"
ORDRE = {ERREUR: 0, ATTENTION: 1, INFO: 2}

# --------------------------------------------------------------------------- référentiels
GLOBAUX = {"default", "include", "stages", "variables", "workflow", "image", "services", "cache",
           "before_script", "after_script", "spec", "pages"}
GLOBAUX_DEPRECIES = {"image", "services", "cache", "before_script", "after_script"}
CLES_JOB = {"script", "before_script", "after_script", "stage", "image", "services", "variables", "rules",
            "only", "except", "when", "allow_failure", "needs", "dependencies", "artifacts", "cache",
            "extends", "tags", "retry", "timeout", "parallel", "trigger", "environment", "resource_group",
            "interruptible", "coverage", "release", "secrets", "id_tokens", "start_in", "inherit", "hooks",
            "pages", "identity", "manual_confirmation", "dast_configuration", "run", "publish"}
CLES_DEFAULT = {"after_script", "artifacts", "before_script", "cache", "hooks", "id_tokens", "image",
                "interruptible", "retry", "services", "tags", "timeout"}
CLES_REGLE = {"if", "changes", "exists", "when", "allow_failure", "variables", "needs", "start_in",
              "interruptible"}
WHEN_JOB = {"on_success", "on_failure", "always", "manual", "delayed", "never"}
STAGES_DEFAUT = ["build", "test", "deploy"]
RETRY_JAMAIS = {"script_failure": "un vrai bug : relancer donne le même échec et masque le problème",
                "stuck_pending_no_matching_runners": "erreur de configuration (tags, runner protégé) : "
                                                     "relancer ne trouvera pas plus de runner",
                "runner_unsupported": "le runner ne sait pas exécuter ce job",
                "archived_failure": "projet archivé", "unmet_prerequisites": "prérequis absents",
                "stale_schedule": "planning périmé"}
RETRY_DEPRECIES = {"stuck_or_timeout_failure": "ne relance plus rien depuis 19.0, déprécié en 19.1 : "
                                               "no_updates_running / no_updates_canceling",
                   "job_execution_timeout": "déprécié en 19.1 : server_timeout_running / server_timeout_canceling"}
RE_JETON = re.compile(r"(glpat-[A-Za-z0-9_\-]{16,}|glrt-[A-Za-z0-9_\-]{16,}|gldt-[A-Za-z0-9_\-]{16,}|"
                      r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|"
                      r"xox[bap]-[A-Za-z0-9\-]{10,}|sk-[A-Za-z0-9]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
# scheme://utilisateur:motdepasse@hôte, sauf si le mot de passe est une variable ($X, ${X}, $[[ ]])
RE_URL_SECRET = re.compile(r"\b[a-z][a-z0-9+.\-]*://([A-Za-z0-9_.%\-]+):([^\s@/$'\"{}<>\[\]]{3,})@[A-Za-z0-9.\-]+")
RE_NOM_SECRET = re.compile(r"(PASS(WORD|WD)?|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|CREDENTIAL|DATABASE_URL|DSN|CONN(ECTION)?_STRING)",
                           re.I)
VARS_SCANNERS = {"SECURE_ANALYZERS_PREFIX", "DS_ANALYZER_IMAGE", "DAST_BROWSER_IMAGE", "CS_ANALYZER_IMAGE",
                 "SAST_ANALYZER_IMAGE"}
# images dont l'ENTRYPOINT n'est pas un shell : avec un script, il faut entrypoint: [""]
ENTRYPOINT_A_VIDER = {"kaniko": ERREUR, "aquasec/trivy": ATTENTION, "gitleaks": ATTENTION,
                      "getplumber/plumber": ATTENTION, "hashicorp/terraform": ATTENTION,
                      "bitnami/kubectl": ATTENTION, "alpine/helm": ATTENTION}
VERSIONS_BRANCHES = {"main", "master", "develop", "dev", "trunk", "head", "staging", "production"}


class Ref(list):
    """Valeur d'un tag !reference [job, clé, ...]."""


def proche(cle, connus):
    m = difflib.get_close_matches(cle, list(connus), n=1, cutoff=0.75)
    return f" Vouliez-vous dire `{m[0]}` ?" if m else ""


def masque(v):
    v = str(v)
    return (v[:3] + "…" + f"({len(v)} car.)") if len(v) > 3 else "…"


def liste(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def aplatir(v):
    out = []
    for x in liste(v):
        if isinstance(x, list) and not isinstance(x, Ref):
            out.extend(aplatir(x))
        else:
            out.append(x)
    return out


def fusion(a, b):
    """Fusion à la extends : dictionnaires fusionnés en profondeur, listes et scalaires REMPLACÉS."""
    r = dict(a)
    for k, v in b.items():
        if k in r and isinstance(r[k], dict) and isinstance(v, dict):
            r[k] = fusion(r[k], v)
        else:
            r[k] = v
    return r


# --------------------------------------------------------------------------- lecture YAML avec n° de ligne
class Lecteur:
    def __init__(self, texte):
        self.loader = yaml.SafeLoader(texte)
        self.lignes = {}
        self.doublons = []

    def documents(self):
        docs = []
        try:
            while self.loader.check_node():
                n = self.loader.get_node()
                docs.append(self.construire(n, ()))
        finally:
            self.loader.dispose()
        return docs

    def construire(self, node, chemin):
        self.lignes.setdefault(chemin, node.start_mark.line + 1)
        if isinstance(node, yaml.MappingNode):
            explicite, fusions = {}, []
            for kn, vn in node.value:
                if kn.tag == "tag:yaml.org,2002:merge":
                    fusions.extend(vn.value if isinstance(vn, yaml.SequenceNode) else [vn])
                    continue
                k = self.loader.construct_object(kn) if isinstance(kn, yaml.ScalarNode) else str(kn)
                k = str(k) if not isinstance(k, str) else k
                if k in explicite:
                    self.doublons.append((kn.start_mark.line + 1, ".".join(map(str, chemin + (k,)))))
                self.lignes[chemin + (k,)] = kn.start_mark.line + 1
                explicite[k] = self.construire(vn, chemin + (k,))
            base = {}
            for m in reversed(fusions):      # <<: [*a, *b] : la PREMIÈRE ancre gagne
                v = self.construire(m, chemin)
                if isinstance(v, dict):
                    base.update(v)
            base.update(explicite)           # une clé du job l'emporte sur les ancres
            return base
        if isinstance(node, yaml.SequenceNode):
            items = [self.construire(x, chemin + (i,)) for i, x in enumerate(node.value)]
            return Ref(items) if node.tag == "!reference" else items
        if node.tag == "!reference":
            return Ref([node.value])
        try:
            return self.loader.construct_object(node)
        except yaml.YAMLError:
            return node.value


# --------------------------------------------------------------------------- analyse
class Analyse:
    def __init__(self, racine=None):
        self.constats = []
        self.racine = racine
        self.fichiers_lus = set()
        self.jobs = {}          # nom -> (fichier, dict brut)
        self.lignes = {}        # fichier -> {chemin: ligne}
        self.globaux = {}       # clé globale -> (fichier, valeur) ; le fichier principal gagne
        self.includes_externes = False
        self.spec_inputs = None
        self.textes = {}

    # ---------------------------------------------------------------- utilitaires
    def ajouter(self, fichier, sev, ln, regle, objet, msg, fix=""):
        cle = (fichier, ln, regle, objet, msg)
        if any((c["fichier"], c["ligne"], c["regle"], c["objet"], c["message"]) == cle for c in self.constats):
            return
        self.constats.append({"fichier": fichier, "gravite": sev, "ligne": ln or 0, "regle": regle,
                              "objet": objet, "message": msg, "correctif": fix})

    def ln(self, fichier, *chemin):
        tbl = self.lignes.get(fichier, {})
        while chemin:
            if chemin in tbl:
                return tbl[chemin]
            chemin = chemin[:-1]
        return 0

    # ---------------------------------------------------------------- chargement
    def charger(self, fichier, texte, principal=True):
        if fichier in self.fichiers_lus:
            return
        self.fichiers_lus.add(fichier)
        self.textes[fichier] = texte
        if fichier.endswith(".toml"):
            self.runner_toml(fichier, texte)
            return
        for i, l in enumerate(texte.splitlines(), 1):
            if re.match(r"^ *\t", l):
                self.ajouter(fichier, ERREUR, i, "YAML-TAB", "fichier",
                             "Tabulation dans l'indentation : `Invalid yaml syntax` (YAML n'accepte que des espaces).",
                             "Indenter avec 2 espaces.")
        lect = Lecteur(texte)
        try:
            docs = lect.documents()
        except yaml.YAMLError as e:
            m = getattr(e, "problem_mark", None)
            self.ajouter(fichier, ERREUR, (m.line + 1) if m else 0, "YAML-INVALIDE", "fichier",
                         f"YAML illisible : {getattr(e, 'problem', e)}. GitLab refuse toute la configuration "
                         "(aucun pipeline, ou pipeline en erreur sans job).",
                         "Corriger l'indentation ou la syntaxe ; valider avec `glab ci lint` avant de pousser.")
            return
        self.lignes[fichier] = lect.lignes
        for ln_, cle in lect.doublons:
            self.ajouter(fichier, ATTENTION, ln_, "CLE-DUPLIQUEE", cle,
                         "Clé définie deux fois : seule la dernière est gardée, la première est ignorée sans message.",
                         "Supprimer ou renommer le doublon (deux jobs du même nom fusionnent en un seul).")
        docs = [d for d in docs if d is not None]
        if not docs:
            return
        conf = docs[0]
        if isinstance(conf, dict) and set(conf) == {"spec"} and len(docs) > 1:
            self.spec_inputs = (conf.get("spec") or {}).get("inputs") or {}
            self.composant(fichier, conf, docs[1])
            conf = docs[1]
        if not isinstance(conf, dict):
            self.ajouter(fichier, ERREUR, 1, "STRUCTURE", "fichier",
                         "La racine du fichier doit être un dictionnaire (des jobs et des mots-clés globaux).")
            return
        for k, v in conf.items():
            k = str(k)
            if k in GLOBAUX:
                if principal or k not in self.globaux:
                    self.globaux[k] = (fichier, v)
                if k in GLOBAUX_DEPRECIES:
                    self.ajouter(fichier, INFO, self.ln(fichier, k), "GLOBAL-DEPRECIE", k,
                                 f"`{k}` à la racine est déprécié.", f"Le déplacer sous `default:`.")
            elif isinstance(v, dict):
                if k in self.jobs:
                    self.ajouter(fichier, ATTENTION, self.ln(fichier, k), "JOB-REDEFINI", k,
                                 f"Le job `{k}` est aussi défini dans {self.jobs[k][0]} : les définitions "
                                 "fusionnent (le fichier principal l'emporte clé par clé).")
                self.jobs[k] = (fichier, v)
            else:
                self.ajouter(fichier, ERREUR, self.ln(fichier, k), "CLE-RACINE", k,
                             f"`{k}` n'est ni un mot-clé global ni un job (un job est un dictionnaire)."
                             + proche(k, GLOBAUX), "Corriger le nom ou l'indentation.")
        self.includes(fichier, conf.get("include"))
        self.secrets_texte(fichier, texte)

    def includes(self, fichier, inc):
        for i, e in enumerate(liste(inc)):
            ln_ = self.ln(fichier, "include", i)
            if isinstance(e, str):
                e = {"remote": e} if re.match(r"https?://", e) else {"local": e}
            if not isinstance(e, dict):
                continue
            if "local" in e:
                self.include_local(fichier, ln_, str(e["local"]))
            if "project" in e:
                self.includes_externes = True
                ref = e.get("ref")
                fichiers = e.get("file")
                if ref is None:
                    self.ajouter(fichier, ATTENTION, ln_, "INCLUDE-SANS-REF", str(e["project"]),
                                 "`include:project` sans `ref` : c'est le HEAD de la branche par défaut du projet "
                                 "de templates. Toute modification là-bas change VOTRE pipeline sans revue.",
                                 "Épingler `ref:` sur le SHA complet (40 caractères), version en commentaire.")
                else:
                    self.ref_epinglage(fichier, ln_, str(e["project"]), str(ref), "include")
                if fichiers is None:
                    self.ajouter(fichier, ERREUR, ln_, "INCLUDE-SANS-FILE", str(e["project"]),
                                 "`include:project` exige `file:`.")
            if "remote" in e:
                self.includes_externes = True
                integ = e.get("integrity")
                if not integ:
                    self.ajouter(fichier, ATTENTION, ln_, "INCLUDE-REMOTE", str(e["remote"])[:60],
                                 "`include:remote` est retéléchargé à chaque pipeline, sans contrôle d'intégrité : "
                                 "quiconque contrôle l'URL contrôle votre pipeline (attaque de chaîne d'approvisionnement).",
                                 "Préférer `include:project` + SHA de 40 caractères (ou un composant épinglé) ; sinon "
                                 "ajouter `integrity: sha256-<base64>` (17.9+).")
                elif not str(integ).startswith("sha256-"):
                    self.ajouter(fichier, ERREUR, ln_, "INCLUDE-INTEGRITY", str(e["remote"])[:60],
                                 "`integrity` attend `sha256-` suivi de l'empreinte en BASE64 (pas l'hexadécimal).",
                                 "`curl -sSf URL | openssl dgst -sha256 -binary | openssl base64 -A`, préfixé de `sha256-`.")
            if "template" in e:
                self.includes_externes = True
                if "DAST" in str(e["template"]):
                    self.template_dast = (fichier, ln_)
            if "component" in e:
                self.includes_externes = True
                c = str(e["component"])
                ver = c.rsplit("@", 1)[1] if "@" in c else ""
                if not ver:
                    self.ajouter(fichier, ERREUR, ln_, "COMPOSANT-VERSION", c,
                                 "Composant sans `@version` : la référence est invalide.")
                elif ver in ("main", "master") or ver == "~latest":
                    self.ajouter(fichier, ATTENTION, ln_, "COMPOSANT-MOUVANT", c,
                                 f"Composant sur `@{ver}` : version mouvante, le pipeline change sans revue.",
                                 "Épingler sur le SHA du commit (préféré) ou un tag de version, version en commentaire.")
                elif not re.fullmatch(r"[0-9a-f]{40}", ver):
                    self.ajouter(fichier, INFO, ln_, "COMPOSANT-TAG", c,
                                 f"Composant épinglé sur le tag `{ver}` : un tag non protégé peut être déplacé.",
                                 "Pour la production, épingler le SHA complet avec la version en commentaire.")

    def ref_epinglage(self, fichier, ln_, objet, ref, quoi):
        if re.fullmatch(r"[0-9a-f]{40}", ref):
            return
        if re.fullmatch(r"[0-9a-f]{7,39}", ref):
            self.ajouter(fichier, INFO, ln_, "REF-SHA-COURT", objet,
                         f"`ref: {ref}` : un SHA court peut devenir ambigu.", "Utiliser le SHA complet (40 caractères).")
        elif ref.lower() in VERSIONS_BRANCHES or not re.match(r"^v?\d", ref):
            self.ajouter(fichier, ATTENTION, ln_, "REF-BRANCHE", objet,
                         f"`ref: {ref}` ressemble à une BRANCHE : elle bouge, le pipeline change sans revue de votre côté.",
                         "Épingler sur le SHA complet (40 caractères), version en commentaire.")
        else:
            self.ajouter(fichier, INFO, ln_, "REF-TAG", objet,
                         f"`ref: {ref}` est un tag : déplaçable s'il n'est pas protégé (`git tag -f`).",
                         "En production : SHA complet, tag en commentaire.")

    def include_local(self, fichier, ln_, chemin):
        if ".." in chemin.split("/"):
            self.ajouter(fichier, ERREUR, ln_, "INCLUDE-LOCAL", chemin,
                         "Un chemin local est relatif à la RACINE du dépôt : `../` n'est pas permis.")
            return
        racine = self.racine or os.path.dirname(os.path.abspath(fichier)) if fichier != "<stdin>" else self.racine
        if not racine:
            return
        motif = os.path.join(racine, chemin.lstrip("/"))
        trouves = sorted(glob.glob(motif, recursive=True)) if any(c in chemin for c in "*?[") else \
            ([motif] if os.path.isfile(motif) else [])
        if not trouves:
            if "$" not in chemin:
                self.ajouter(fichier, ATTENTION, ln_, "INCLUDE-INTROUVABLE", chemin,
                             f"Fichier inclus introuvable sous {racine} : GitLab répondra `Local file ... does not "
                             "exist` / `include config not found` si le chemin est faux dans le dépôt.",
                             "Vérifier le chemin depuis la racine du dépôt (option --racine si le script est lancé ailleurs).")
            return
        for t in trouves:
            with open(t, encoding="utf-8", errors="replace") as h:
                self.charger(os.path.relpath(t), h.read(), principal=False)

    def composant(self, fichier, spec, contenu):
        inputs = (spec.get("spec") or {}).get("inputs") or {}
        texte = self.textes.get(fichier, "")
        for nom, d in inputs.items():
            if not isinstance(d, dict) or "default" not in d:
                self.ajouter(fichier, INFO, self.ln(fichier, "spec", "inputs", nom), "INPUT-OBLIGATOIRE", nom,
                             f"Input `{nom}` sans `default` : OBLIGATOIRE, le pipeline consommateur est refusé "
                             f"s'il ne le fournit pas (`input '{nom}' is required`).")
        for m in re.finditer(r"\$\[\[\s*inputs\.([\w-]+)", texte):
            if m.group(1) not in inputs:
                self.ajouter(fichier, ERREUR, texte[:m.start()].count("\n") + 1, "INPUT-INCONNU", m.group(1),
                             f"`$[[ inputs.{m.group(1)} ]]` n'est pas déclaré dans `spec:inputs`.")
        for m in re.finditer(r"\$\{\{\s*inputs\.", texte):
            self.ajouter(fichier, ERREUR, texte[:m.start()].count("\n") + 1, "INPUT-SYNTAXE", "inputs",
                         "Syntaxe d'interpolation GitHub `${{ inputs.x }}` : GitLab attend `$[[ inputs.x ]]`.")

    def secrets_texte(self, fichier, texte):
        for i, l in enumerate(texte.splitlines(), 1):
            m = RE_JETON.search(l)
            if m:
                self.ajouter(fichier, ERREUR, i, "SECRET-EN-CLAIR", "fichier",
                             f"Motif de secret réel dans le fichier versionné ({masque(m.group(1))}). "
                             "Il est dans l'historique git : le considérer comme COMPROMIS.",
                             "RÉVOQUER et régénérer le secret chez le fournisseur, puis le mettre en variable CI/CD "
                             "Protected + Masked. Le retirer du fichier ne suffit pas.")
            mu = RE_URL_SECRET.search(l)
            if mu and not m:
                self.ajouter(fichier, ERREUR, i, "SECRET-URL", "fichier",
                             f"Identifiants écrits dans une URL ({mu.group(1)}:{masque(mu.group(2))}@…) : le mot de "
                             "passe est dans le dépôt et dans son historique git, et s'affiche dans les logs dès qu'un "
                             "script imprime la variable. Le considérer comme COMPROMIS.",
                             "Changer le mot de passe côté base/service, puis le mettre en variable CI/CD Protected + "
                             "Masked (ou construire l'URL dans le script à partir de variables masquées).")
            if re.search(r"\bCI_JOB_JWT(_V[12])?\b", l):
                self.ajouter(fichier, ERREUR, i, "CI_JOB_JWT", "fichier",
                             "`CI_JOB_JWT` / `CI_JOB_JWT_V2` ont été supprimés en GitLab 17.0 : variable vide, "
                             "l'authentification (Vault, cloud) répond 401.",
                             "Déclarer `id_tokens: NOM: {aud: <audience>}` dans le job et utiliser `$NOM`.")

    # ---------------------------------------------------------------- jobs effectifs
    def resoudre(self, nom, pile=()):
        if nom not in self.jobs:
            return {}
        if nom in pile:
            return {}
        f, brut = self.jobs[nom]
        base = {}
        for p in liste(brut.get("extends")):
            if isinstance(p, str) and p in self.jobs:
                base = fusion(base, self.resoudre(p, pile + (nom,)))
        return fusion(base, {k: v for k, v in brut.items() if k != "extends"})

    def effectif(self, nom):
        j = self.resoudre(nom)
        defaut = dict(self.globaux.get("default", (None, {}))[1] or {})
        for k in GLOBAUX_DEPRECIES:
            if k in self.globaux and k not in defaut:
                defaut[k] = self.globaux[k][1]
        herit = (j.get("inherit") or {}).get("default", True) if isinstance(j.get("inherit"), dict) else True
        for k, v in defaut.items():
            if k in CLES_DEFAULT and k not in j and "trigger" not in j:
                if herit is True or (isinstance(herit, list) and k in herit):
                    j[k] = v
        return j

    def deref(self, v):
        """Résout les !reference dans une liste de commandes (script, rules...)."""
        out = []
        for x in liste(v):
            if isinstance(x, Ref):
                cible = self.resoudre(str(x[0])) if x else {}
                for k in x[1:]:
                    cible = cible.get(k) if isinstance(cible, dict) else None
                out.extend(self.deref(cible) if cible is not None else [])
            elif isinstance(x, list):
                out.extend(self.deref(x))
            else:
                out.append(x)
        return out

    def stages(self):
        if "stages" in self.globaux:
            return [str(s) for s in aplatir(self.globaux["stages"][1])] + [".pre", ".post"], True
        return STAGES_DEFAUT + [".pre", ".post"], False

    # ---------------------------------------------------------------- lancement
    def lancer(self):
        if not self.jobs and not self.globaux:
            return
        stages, declares = self.stages()
        visibles = [n for n in self.jobs if not n.startswith(".")]
        principal = next(iter(self.lignes), "<fichier>")
        if not visibles and self.spec_inputs is None:
            self.ajouter(principal, ERREUR, 1, "AUCUN-JOB", "pipeline",
                         "Aucun job visible (tous commencent par `.`) : `jobs config should contain at least one "
                         "visible job`. Un fichier qui ne contient que des jobs cachés ne crée aucun job.",
                         "Créer au moins un job sans point qui fasse `extends:` d'un job caché.")
        if visibles and all(str(self.effectif(n).get("stage", "test")) in (".pre", ".post") for n in visibles):
            self.ajouter(principal, ATTENTION, 1, "PRE-SEUL", "pipeline",
                         "Tous les jobs sont en `.pre`/`.post` : ces stages ne tournent que s'il existe au moins "
                         "un job dans un stage normal. Le pipeline ne se crée pas.", "Mettre le job en `stage: test`.")
        if getattr(self, "template_dast", None) and "dast" not in stages:
            f, l_ = self.template_dast
            self.ajouter(f, ERREUR, l_, "STAGE-DAST", "include DAST",
                         "Le template DAST place son job dans le stage `dast`, absent de `stages:` : TOUTE la "
                         "configuration est refusée (pipeline rouge, 0 job, les autres scanners non plus). Seul CI "
                         "Lint donne la cause : `chosen stage dast does not exist`.",
                         "Ajouter `dast` à `stages:` (après le déploiement de staging / review app).")
        self.workflow()
        style_rules = style_only = False
        for nom, (f, brut) in self.jobs.items():
            self.job(nom, f, brut, stages, declares)
            if "rules" in brut:
                style_rules = True
            if "only" in brut or "except" in brut:
                style_only = True
        if style_rules and style_only:
            self.ajouter(principal, ATTENTION, 1, "STYLES-MELES", "pipeline",
                         "Le pipeline mêle `rules` et `only/except` : leurs comportements par défaut diffèrent "
                         "(pipelines de MR notamment), d'où des jobs présents ou absents de façon incohérente.",
                         "Migrer job par job vers `rules`, jusqu'au bout.")
        for k in ("default",):
            if k in self.globaux:
                f, v = self.globaux[k]
                if isinstance(v, dict):
                    for c in v:
                        if c not in CLES_DEFAULT:
                            self.ajouter(f, ERREUR, self.ln(f, "default", c), "DEFAULT-CLE", f"default.{c}",
                                         f"`{c}` n'est pas autorisé sous `default:`." + proche(c, CLES_DEFAULT))
                    self.cache(f, "default", v.get("cache"), ("default", "cache"), defaut=True)
        if "variables" in self.globaux:
            f, v = self.globaux["variables"]
            self.variables(f, "variables (globales)", v, ("variables",))

    # ---------------------------------------------------------------- workflow
    def workflow(self):
        if "workflow" not in self.globaux:
            mr = [n for n, (f, b) in self.jobs.items()
                  if any(self.regle_positive_mr(r) for r in self.deref(b.get("rules")) if isinstance(r, dict))]
            if mr:
                f = self.jobs[mr[0]][0]
                self.ajouter(f, ATTENTION, self.ln(f, mr[0], "rules"), "DOUBLONS-MR", ", ".join(mr[:3]),
                             "Des jobs acceptent les pipelines de MR sans `workflow:rules` : à chaque push sur une "
                             "branche avec MR ouverte, DEUX pipelines (branche + MR) tournent.",
                             "workflow:rules : `merge_request_event`, puis `$CI_COMMIT_BRANCH && "
                             "$CI_OPEN_MERGE_REQUESTS` → never, puis `$CI_COMMIT_BRANCH`, puis `$CI_COMMIT_TAG`.")
            return
        f, wf = self.globaux["workflow"]
        if not isinstance(wf, dict):
            return
        regles = self.deref(wf.get("rules"))
        if "rules" in wf and not isinstance(wf.get("rules"), list):
            self.ajouter(f, ERREUR, self.ln(f, "workflow", "rules"), "RULES-LISTE", "workflow",
                         "`workflow:rules` doit être une liste.")
            return
        conds = []
        for i, r in enumerate(regles):
            if not isinstance(r, dict):
                continue
            w = r.get("when", "always")
            if w not in ("always", "never"):
                self.ajouter(f, ERREUR, self.ln(f, "workflow", "rules", i), "WORKFLOW-WHEN", "workflow",
                             f"`when: {w}` dans workflow:rules : seuls `always` et `never` sont permis.")
            if w != "never":
                conds.append(str(r.get("if", "")) if "if" in r else "*")
        if regles and conds:
            tout = " ".join(conds)
            couvre_push = "*" in conds or re.search(r"CI_COMMIT_BRANCH|CI_COMMIT_REF_NAME|\"push\"|'push'", tout)
            if not couvre_push and "merge_request_event" not in tout and re.search(r"CI_COMMIT_TAG", tout):
                self.ajouter(f, ATTENTION, self.ln(f, "workflow"), "WORKFLOW-TAG-SEUL", "workflow",
                             "workflow:rules n'accepte que les TAGS : un push sur une branche (main comprise) ne crée "
                             "AUCUN pipeline, sans message. Rien dans Build › Pipelines, pas même « skipped ».",
                             "Ajouter les sources voulues, par ex. `- if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH` et "
                             "`- if: $CI_PIPELINE_SOURCE == \"merge_request_event\"`.")
            if not couvre_push and "merge_request_event" in tout:
                self.ajouter(f, ATTENTION, self.ln(f, "workflow"), "WORKFLOW-MR-SEUL", "workflow",
                             "workflow:rules n'accepte que les pipelines de MR (et peut-être les tags) : un push "
                             "sur une branche sans MR ne crée AUCUN pipeline, et rien ne l'explique dans l'interface.",
                             "Ajouter `- if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH` (ou `$CI_COMMIT_BRANCH`) "
                             "si c'est voulu autrement.")
            generique = any(re.fullmatch(r"\s*\$CI_COMMIT_BRANCH\s*", c) or
                            re.fullmatch(r"\s*\$CI_PIPELINE_SOURCE\s*==\s*[\"']push[\"']\s*", c) for c in conds)
            garde = re.search(r"CI_OPEN_MERGE_REQUESTS", " ".join(str(r.get("if", "")) for r in regles
                                                                   if isinstance(r, dict)))
            if "merge_request_event" in tout and generique and not garde:
                self.ajouter(f, ATTENTION, self.ln(f, "workflow"), "DOUBLONS-MR", "workflow",
                             "workflow accepte les MR ET toutes les branches : doublon branche + MR à chaque push "
                             "sur une branche qui a une MR ouverte.",
                             "Insérer AVANT la règle branche : `- if: $CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS` "
                             "+ `when: never`.")
            if not couvre_push or (not generique and "*" not in conds and
                                   not re.search(r"schedule|\"web\"|'web'|\"api\"|trigger", tout)):
                self.ajouter(f, INFO, self.ln(f, "workflow"), "WORKFLOW-SOURCES", "workflow",
                             "workflow restrictif : un schedule, un lancement web/api ou un trigger visant une "
                             "autre branche que celles acceptées ne crée rien, sans message (sauvegarde nocturne "
                             "d'une branche release qui ne tourne plus).",
                             "Vérifier chaque source utilisée (schedule, web, api, trigger) contre ces règles.")

    @staticmethod
    def regle_positive_mr(r):
        c = str(r.get("if", ""))
        return r.get("when") != "never" and (
            re.search(r"CI_PIPELINE_SOURCE\s*==\s*[\"']merge_request_event", c) or
            re.fullmatch(r"\s*\$CI_MERGE_REQUEST_(IID|ID)\s*", c))

    # ---------------------------------------------------------------- un job
    def job(self, nom, f, brut, stages, declares):
        cache_ = nom.startswith(".")
        # GitLab ne valide pas une clé cachée (elle peut ne porter qu'une ancre) : on contrôle les clés
        # du job VISIBLE après résolution d'extends (une faute héritée d'un parent caché y apparaît).
        for k in ([] if cache_ else self.resoudre(nom)):
            if k not in CLES_JOB and k != "extends":
                self.ajouter(f, ERREUR, self.ln(f, nom, k) or self.ln(f, nom, "extends") or self.ln(f, nom),
                             "CLE-INCONNUE", nom,
                             f"Clé `{k}` inconnue dans un job (`unknown keys` / `invalid property`)."
                             + proche(k, CLES_JOB),
                             "Une variable se met sous `variables:`, pas à la racine du job.")
        # extends
        for p in liste(brut.get("extends")):
            p = str(p)
            if p not in self.jobs:
                sev = ATTENTION if self.includes_externes else ERREUR
                self.ajouter(f, sev, self.ln(f, nom, "extends"), "EXTENDS-INCONNU", nom,
                             f"`extends: {p}` : job introuvable (`unknown job`) ; le pipeline n'est pas créé. Le "
                             "point initial fait partie du nom." +
                             (" Il peut venir d'un include distant : vérifier View merged YAML." if self.includes_externes else ""),
                             "Corriger le nom exact, ou inclure le fichier qui le définit.")
        prof = self.profondeur(nom)
        if prof is None:
            self.ajouter(f, ERREUR, self.ln(f, nom, "extends"), "EXTENDS-CYCLE", nom,
                         "Héritage circulaire dans `extends` : le pipeline est refusé.")
        elif prof > 11:
            self.ajouter(f, ERREUR, self.ln(f, nom, "extends"), "EXTENDS-PROFONDEUR", nom,
                         f"Chaîne extends de {prof} niveaux : maximum 11.")
        elif prof > 3:
            self.ajouter(f, INFO, self.ln(f, nom, "extends"), "EXTENDS-PROFONDEUR", nom,
                         f"Chaîne extends de {prof} niveaux : 3 au plus est recommandé (lisibilité).")
        self.references(f, nom, brut, (nom,))
        if cache_:
            return
        j = self.effectif(nom)
        ln_ = self.ln(f, nom)
        # script / trigger
        if "trigger" in j:
            self.trigger(nom, f, brut, j)
        elif not any(k in j for k in ("script", "run")):
            self.ajouter(f, ERREUR, ln_, "SANS-SCRIPT", nom,
                         "Job sans `script:` (ni `trigger:`) : `jobs:<job> config should implement the script:, "
                         "run:, or trigger: keyword`. Un `extends` vers un parent absent donne aussi ce cas.")
        # stage
        st = str(j.get("stage", "test"))
        if "$[[" not in st and st not in stages:
            dispo = ", ".join(stages)
            self.ajouter(f, ERREUR, self.ln(f, nom, "stage") or ln_, "STAGE-INCONNU", nom,
                         f"`stage: {st}` n'est pas déclaré. TOUT le pipeline est refusé : rouge, ZÉRO job, aucun "
                         f"log à lire. Seul CI Lint nomme la cause : `chosen stage {st} does not exist; available "
                         f"stages are {dispo}`." + (" (`stages:` absent : seuls build, test, deploy existent.)"
                                                     if not declares else ""),
                         f"Ajouter `{st}` à `stages:` (ou corriger la faute).")
        # only/except vs rules
        if "rules" in brut and ("only" in brut or "except" in brut):
            self.ajouter(f, ERREUR, ln_, "ONLY-ET-RULES", nom,
                         "`rules` et `only/except` dans le même job : erreur de validation, le pipeline ne démarre pas.",
                         "Garder `rules` seulement.")
        elif "only" in brut or "except" in brut:
            self.ajouter(f, INFO, ln_, "ONLY-DEPRECIE", nom, "`only/except` est déprécié.",
                         "Migrer vers `rules:` (exclusions `when: never` d'abord, puis cas positifs).")
        self.regles(nom, f, j, brut)
        self.besoins(nom, f, j)
        self.images(nom, f, j)
        self.tags_runner(nom, f, j)
        self.scripts(nom, f, j)
        self.variables(f, nom, brut.get("variables"), (nom, "variables"))
        self.cache(f, nom, j.get("cache"), (nom, "cache"), defaut="cache" not in self.resoudre(nom))
        self.artefacts(nom, f, j)
        self.relances(nom, f, j)
        self.matrice(nom, f, j)
        self.deploiement(nom, f, j)
        self.secrets_job(nom, f, j)
        if "needs" in j and "dependencies" in j:
            self.ajouter(f, ATTENTION, ln_, "NEEDS-ET-DEPENDENCIES", nom,
                         "`needs` et `dependencies` dans le même job : comportements qui se recoupent, source de "
                         "confusion sur les artefacts reçus.", "Garder `needs` (avec `artifacts: false` si besoin).")

    def profondeur(self, nom, pile=()):
        if nom in pile:
            return None
        if nom not in self.jobs:
            return 0
        ps = [str(p) for p in liste(self.jobs[nom][1].get("extends"))]
        if not ps:
            return 0
        m = 0
        for p in ps:
            d = self.profondeur(p, pile + (nom,))
            if d is None:
                return None
            m = max(m, d + 1)
        return m

    def references(self, f, nom, v, chemin):
        if isinstance(v, Ref):
            if v and str(v[0]) not in self.jobs:
                self.ajouter(f, ATTENTION if self.includes_externes else ERREUR, self.ln(f, *chemin),
                             "REFERENCE-INCONNUE", nom,
                             f"`!reference [{', '.join(map(str, v))}]` : job `{v[0]}` introuvable.")
            elif v:
                cible = self.resoudre(str(v[0]))
                for k in v[1:]:
                    cible = cible.get(k) if isinstance(cible, dict) else None
                if cible is None:
                    self.ajouter(f, ERREUR, self.ln(f, *chemin), "REFERENCE-CLE", nom,
                                 f"`!reference [{', '.join(map(str, v))}]` : la clé n'existe pas dans `{v[0]}`.")
            return
        if isinstance(v, dict):
            for k, x in v.items():
                self.references(f, nom, x, chemin + (k,))
        elif isinstance(v, list):
            for i, x in enumerate(v):
                self.references(f, nom, x, chemin + (i,))

    # ---------------------------------------------------------------- rules
    def regles(self, nom, f, j, brut):
        if "rules" not in j:
            return
        if not isinstance(j["rules"], list):
            self.ajouter(f, ERREUR, self.ln(f, nom, "rules"), "RULES-LISTE", nom,
                         "`rules` doit être une liste : `jobs:<job>:rules config should be an array`.",
                         "Chaque règle commence par `- if:` / `- when:`.")
            return
        regles = [r for r in self.deref(j["rules"]) if isinstance(r, dict)]
        dotenv = self.vars_dotenv()
        matrice = set()
        for e in liste((j.get("parallel") or {}).get("matrix") if isinstance(j.get("parallel"), dict) else None):
            if isinstance(e, dict):
                matrice |= set(e)
        attrape_tout = None
        for i, r in enumerate(regles):
            lr = self.ln(f, nom, "rules", i)
            for k in r:
                if k not in CLES_REGLE:
                    self.ajouter(f, ERREUR, lr, "REGLE-CLE", nom, f"Clé `{k}` inconnue dans une règle."
                                 + proche(k, CLES_REGLE))
            w = r.get("when")
            if w is not None and w not in WHEN_JOB:
                self.ajouter(f, ERREUR, lr, "REGLE-WHEN", nom, f"`when: {w}` invalide." + proche(str(w), WHEN_JOB))
            if attrape_tout is not None:
                self.ajouter(f, ATTENTION, lr, "REGLE-INATTEIGNABLE", nom,
                             f"Règle jamais évaluée : la règle n°{attrape_tout + 1} n'a aucune condition et "
                             "correspond toujours (la PREMIÈRE règle qui correspond gagne).",
                             "Placer les exclusions (`when: never`) en tête, le cas par défaut en dernier.")
            elif not any(k in r for k in ("if", "changes", "exists")):
                attrape_tout = i
            cond = str(r.get("if", ""))
            if "changes" in r and "if" not in r:
                self.ajouter(f, ATTENTION, lr, "CHANGES-SANS-IF", nom,
                             "`changes` seul est TOUJOURS vrai sur un schedule, un lancement web/api et au push "
                             "d'une nouvelle branche ou d'un tag (aucune base de comparaison).",
                             "Combiner avec `if: $CI_PIPELINE_SOURCE == \"push\" || $CI_PIPELINE_SOURCE == "
                             "\"merge_request_event\"` (ou `compare_to:`).")
            for v in re.findall(r"\$\{?(\w+)", cond):
                if v in dotenv:
                    self.ajouter(f, ATTENTION, lr, "RULE-DOTENV", nom,
                                 f"`${v}` vient d'un rapport dotenv : les rules sont évaluées à la CRÉATION du "
                                 "pipeline, la variable n'existe pas encore → toujours faux, le job n'est jamais créé.",
                                 "Toujours créer le job et décider dans le script (ou laisser le pipeline généré décider).")
            for m in re.finditer(r"=~\s*/([^/]*)/", cond):
                if not m.group(1).startswith("^") and "TAG" in cond:
                    self.ajouter(f, INFO, lr, "REGEX-NON-ANCREE", nom,
                                 f"Regex `/{m.group(1)}/` non ancrée : `v1.0.0-rc1` correspond aussi.",
                                 "Ancrer : `/^v\\d+\\.\\d+\\.\\d+$/`.")
            if "exists" in r and "trigger" in j:
                self.ajouter(f, ATTENTION, lr, "EXISTS-TRIGGER", nom,
                             "`rules:exists` teste les fichiers du DÉPÔT, pas les artefacts : un fichier généré par "
                             "un job précédent n'est jamais vu, le trigger n'est jamais créé.",
                             "Toujours déclencher ; le générateur produit un job `noop` s'il n'y a rien à faire.")
            if isinstance(r.get("variables"), dict) and matrice & set(r["variables"]):
                self.ajouter(f, ATTENTION, lr, "MATRICE-RULES-VARIABLES", nom,
                             "`rules:variables` sur une variable de matrice ne FILTRE pas : il écrase la valeur, et "
                             "plusieurs instances deviennent identiques.",
                             "Filtrer avec `- if: $VAR != \"x\"` + `when: never`.")
        if regles and all(r.get("when") == "never" for r in regles):
            self.ajouter(f, ATTENTION, self.ln(f, nom, "rules"), "JOB-JAMAIS-CREE", nom,
                         "Toutes les règles finissent en `when: never` : si aucune règle ne correspond, le job n'est "
                         "pas ajouté non plus. Ce job n'apparaît JAMAIS (absent, pas grisé).",
                         "Ajouter une règle finale `- when: on_success`.")

    def vars_dotenv(self):
        if hasattr(self, "_dotenv"):
            return self._dotenv
        noms = set()
        for nom, (f, b) in self.jobs.items():
            rep = ((b.get("artifacts") or {}).get("reports") or {}) if isinstance(b.get("artifacts"), dict) else {}
            fic = [str(x) for x in liste(rep.get("dotenv"))] if isinstance(rep, dict) else []
            if not fic:
                continue
            for l in self.deref(b.get("script")):
                for fi in fic:
                    if fi in str(l):
                        noms |= set(re.findall(r"\b([A-Z_][A-Z0-9_]*)=", str(l)))
        self._dotenv = noms
        return noms

    # ---------------------------------------------------------------- needs
    def besoins(self, nom, f, j):
        if "needs" not in j or j["needs"] is None:
            return
        needs = self.deref(j["needs"])
        ln_ = self.ln(f, nom, "needs")
        if len(needs) > 50:
            self.ajouter(f, ERREUR, ln_, "NEEDS-50", nom, f"{len(needs)} entrées dans needs : "
                         "`needs cannot have more than 50 entries` (limite par défaut).")
        for e in needs:
            opt = False
            if isinstance(e, dict):
                if "pipeline" in e or "project" in e:
                    continue
                cible, opt = str(e.get("job", "")), bool(e.get("optional"))
                pm = (e.get("parallel") or {}).get("matrix") if isinstance(e.get("parallel"), dict) else None
            else:
                cible, pm = str(e), None
            if not cible:
                continue
            if cible.startswith("."):
                self.ajouter(f, ERREUR, ln_, "NEEDS-CACHE", nom,
                             f"`needs: {cible}` vise un job CACHÉ, jamais ajouté au pipeline : `'{nom}' job needs "
                             f"'{cible}' job, but '{cible}' is not in any previous stage` / `was not added`. "
                             "Le pipeline ne démarre pas.", "Viser le job visible qui fait `extends:` du job caché.")
                continue
            if cible not in self.jobs:
                if not opt:
                    self.ajouter(f, ATTENTION if self.includes_externes else ERREUR, ln_, "NEEDS-INCONNU", nom,
                                 f"`needs: {cible}` : job introuvable → `job needs '{cible}' job, but it was not "
                                 "added to the pipeline`.",
                                 "Corriger le nom ; s'il n'existe que dans certains cas : `optional: true`.")
                continue
            cj = self.effectif(cible)
            if "rules" in cj and not opt and isinstance(cj["rules"], list):
                rr = [r for r in self.deref(cj["rules"]) if isinstance(r, dict)]
                if any(r.get("when") == "never" or "changes" in r or "exists" in r or "if" in r for r in rr):
                    self.ajouter(f, ATTENTION, ln_, "NEEDS-CONDITIONNEL", nom,
                                 f"`needs: {cible}` alors que `{cible}` a des rules : dans un contexte où il est "
                                 "exclu, le pipeline est REFUSÉ (`needs ... was not added to the pipeline`).",
                                 "`- job: " + cible + "` + `optional: true` (en sachant qu'alors plus rien ne retient "
                                 "ce job si la cible est absente).")
            if pm:
                src = (cj.get("parallel") or {}).get("matrix") if isinstance(cj.get("parallel"), dict) else None
                if src and isinstance(src, list) and isinstance(src[0], dict):
                    ordre = list(src[0])
                    for x in liste(pm):
                        if isinstance(x, dict) and set(x) <= set(ordre) and \
                                [k for k in ordre if k in x] != list(x):
                            self.ajouter(f, ATTENTION, ln_, "NEEDS-MATRICE-ORDRE", nom,
                                         f"`needs:parallel:matrix` liste les variables dans un autre ordre que "
                                         f"`{cible}` ({', '.join(ordre)}) : `job not found`.",
                                         "Reprendre exactement l'ordre des variables du job source.")
        if needs == [] and any("node_modules" in str(l) or "dist/" in str(l) for l in self.deref(j.get("script"))):
            self.ajouter(f, INFO, ln_, "NEEDS-VIDE", nom,
                         "`needs: []` démarre tout de suite SANS aucun artefact ; le script semble en attendre.",
                         "Lister le job producteur dans needs.")

    # ---------------------------------------------------------------- images
    def tags_runner(self, nom, f, j):
        tags = [str(t) for t in liste(j.get("tags")) if t is not None]
        if not tags or "trigger" in j:
            return
        hors_saas = [t for t in tags if not t.startswith("saas-") and "$" not in t]
        if hors_saas:
            self.ajouter(f, INFO, self.ln(f, nom, "tags") or self.ln(f, nom), "TAGS-RUNNER", nom,
                         f"tags {tags} : le job ne sera pris que par un runner qui porte TOUS ces tags. Sinon il reste "
                         "`pending` (« This job is stuck… no runners that match all of the job's tags »). Les runners "
                         "partagés de gitlab.com n'ont que des tags `saas-*`.",
                         "Vérifier Settings › CI/CD › Runners (tags, en ligne, protégé ?) ; corriger le tag du job plutôt "
                         "qu'ajouter un tag au hasard sur un runner.")

    def images(self, nom, f, j):
        refs = [("image", j.get("image"))] + [("services", s) for s in liste(j.get("services"))]
        has_script = "script" in j
        for quoi, im in refs:
            if im is None:
                continue
            nomim = str(im.get("name", "")) if isinstance(im, dict) else str(im)
            ep = im.get("entrypoint") if isinstance(im, dict) else None
            ln_ = self.ln(f, nom, quoi) or self.ln(f, nom)
            if not nomim:
                continue
            if ":-" in nomim and "${" in nomim:
                self.ajouter(f, ATTENTION, ln_, "IMAGE-DEFAUT", nom,
                             f"`{nomim}` : la syntaxe `${{VAR:-défaut}}` n'est pas supportée dans image.",
                             "Mettre la valeur par défaut dans `variables:`.")
            if quoi == "services" and re.search(r"(^|/)docker:.*dind", nomim):
                self.ajouter(f, ATTENTION, ln_, "DIND", nom,
                             "Service `docker:dind` : exige `privileged = true` sur le runner ; un job peut alors "
                             "s'échapper vers l'hôte et lire les secrets des jobs voisins. Acceptable sur une VM "
                             "jetable ou un runner dédié, jamais sur un runner partagé.",
                             "Construire avec kaniko (fork ghcr.io/osscontainertools/kaniko, épinglé) ou Buildah ; "
                             "à défaut, `docker:*-dind-rootless` + `allowed_privileged_services`.")
            base = nomim.split("@")[0]
            tag = base.rsplit(":", 1)[1] if ":" in base.split("/")[-1] else ""
            deja = getattr(self, "_images_vues", set())
            self._images_vues = deja
            if "$" in nomim or nomim in deja:
                pass
            elif tag in ("latest",) or (not tag and "@" not in nomim):
                deja.add(nomim)
                self.ajouter(f, ATTENTION, ln_, "IMAGE-LATEST", nom,
                             f"Image `{nomim}` sans version (ou `latest`) : elle change sans prévenir ; un job vert "
                             "hier casse aujourd'hui.", "Épingler une version, et en production le digest "
                             "`tag@sha256:…` (digest de l'INDEX : `docker buildx imagetools inspect`).")
            elif "@sha256:" not in nomim:
                deja.add(nomim)
                self.ajouter(f, INFO, ln_, "IMAGE-SANS-DIGEST", nom,
                             f"`{nomim}` n'est pas épinglée par digest : un tag peut être republié (tag poisoning).",
                             "`image: nom:tag@sha256:<digest de l'index>` ; Renovate `pinDigests: true` pour suivre.")
            if quoi == "image" and has_script:
                for motif, sev in ENTRYPOINT_A_VIDER.items():
                    if motif in nomim and ep != [""]:
                        self.ajouter(f, sev, ln_, "ENTRYPOINT", nom,
                                     f"`{nomim}` a un ENTRYPOINT qui n'est pas un shell : sans `entrypoint: [\"\"]`, "
                                     "GitLab passe le script en argument au binaire et le job échoue (ou n'exécute "
                                     "pas ce qu'on croit).", "`image: {name: ..., entrypoint: [\"\"]}`.")
                if "anchore/syft" in nomim:
                    self.ajouter(f, ERREUR, ln_, "SYFT-SANS-SHELL", nom,
                                 "L'image anchore/syft ne contient aucun shell : `script:` ne peut pas s'exécuter, "
                                 "même avec entrypoint vidé.",
                                 "Partir d'une Alpine épinglée et installer Syft depuis la release en vérifiant la checksum.")
            if "gcr.io/kaniko-project" in nomim:
                self.ajouter(f, ATTENTION, ln_, "KANIKO-GCR", nom,
                             "`gcr.io/kaniko-project/executor` : dépôt Google archivé (juin 2025), image figée en "
                             "v1.24.0, plus de correctifs.",
                             "Passer au fork maintenu `ghcr.io/osscontainertools/kaniko:<version>-debug@sha256:…`.")
            if "release-cli" in nomim:
                self.ajouter(f, ATTENTION, ln_, "RELEASE-CLI", nom,
                             "release-cli est déprécié depuis 18.0 (retrait prévu en 20.0) ; le mot-clé `release:` "
                             "exige désormais `glab` dans le PATH.",
                             "Image `registry.gitlab.com/gitlab-org/cli` (épinglée).")

    # ---------------------------------------------------------------- scripts
    def outils(self, nom, f, j, texte_job, ln0):
        """L'image du job contient-elle l'outil que le script appelle ? (cas le plus fréquent : docker)"""
        if not re.search(r"(^|[\s;&|(])docker\s+(build|buildx|push|pull|login|run|tag|compose)\b", texte_job, re.M):
            return
        im = j.get("image")
        nomim = str((im.get("name") if isinstance(im, dict) else im) or "").lower()
        svcs = " ".join(str(x.get("name") if isinstance(x, dict) else x) for x in liste(j.get("services"))).lower()
        if not nomim:
            return                      # image par défaut du runner : inconnue ici
        ln_ = self.ln(f, nom, "image") or ln0
        if "docker" not in nomim:
            self.ajouter(f, ATTENTION, ln_, "OUTIL-ABSENT", nom,
                         f"Le script appelle `docker` mais l'image `{nomim}` ne le contient pas : le job échouera "
                         "avec `docker: command not found` (exit code 127).",
                         "Image `docker:<version>` + service `docker:<version>-dind` (avec `DOCKER_TLS_CERTDIR`), ou "
                         "mieux : construire avec kaniko / Buildah, sans démon privilégié.")
        elif "dind" not in svcs and "DOCKER_HOST" not in json.dumps(j):
            self.ajouter(f, ATTENTION, ln_, "OUTIL-ABSENT", nom,
                         "Image docker sans service `docker:dind` ni `DOCKER_HOST` : le client est là, pas le démon "
                         "(`Cannot connect to the Docker daemon`), sauf si le runner monte docker.sock (dangereux).",
                         "Ajouter `services: [docker:<version>-dind]` + `DOCKER_TLS_CERTDIR: \"/certs\"`, ou kaniko.")

    def scripts(self, nom, f, j):
        lignes = []
        for k in ("before_script", "script", "after_script"):
            brut = self.jobs[nom][1].get(k)
            for i, l in enumerate(self.deref(j.get(k))):
                ok = isinstance(brut, list) and len(brut) == len(self.deref(j.get(k)))
                lignes.append((k, i if ok else None, str(l)))
        ln0 = self.ln(f, nom, "script") or self.ln(f, nom)
        texte_job = "\n".join(l for _, _, l in lignes)
        self.outils(nom, f, j, texte_job, ln0)
        ln_ = ln0
        for k, idx, l in lignes:
            ln_ = self.ln(f, nom, k, idx) if idx is not None else (self.ln(f, nom, k) or ln0)
            for sl in l.splitlines():
                s = sl.strip()
                if re.match(r"set\s+(-[a-z]*x|-o\s+xtrace)", s):
                    self.ajouter(f, ATTENTION, ln_, "SET-X", nom,
                                 "`set -x` imprime chaque commande APRÈS expansion : les secrets apparaissent en "
                                 "clair (le masquage ne couvre pas un secret découpé ou encodé).",
                                 "Retirer `set -x` ; afficher seulement des variables non sensibles.")
                if re.match(r"(printenv|env|export)\s*$", s) or re.match(r"(printenv|env)\s*\|\s*sort\s*$", s):
                    self.ajouter(f, ATTENTION, ln_, "PRINTENV", nom,
                                 f"`{s}` affiche TOUTES les variables, secrets compris, dans un log souvent lisible "
                                 "par tous les membres du projet.",
                                 "Filtrer : `printenv | grep -E '^(CI_|APP_)'`, ou `echo` des seules variables utiles.")
                if re.search(r"\bcurl\b.*\s(-v|--verbose|-[a-zA-Z]*v[a-zA-Z]*)\b", s) and "-sS" not in s.replace("-sSv", ""):
                    self.ajouter(f, ATTENTION, ln_, "CURL-VERBOSE", nom,
                                 "`curl -v` affiche les en-têtes, dont `Authorization` / `PRIVATE-TOKEN`.",
                                 "`curl -sS --fail` ; déboguer sans en-têtes d'authentification.")
                if re.search(r"\bdocker\s+login\b.*\s(-p|--password)(\s|=)", s) and "--password-stdin" not in s:
                    self.ajouter(f, ATTENTION, ln_, "LOGIN-P", nom,
                                 "`docker login -p` : le mot de passe passe en argument, visible dans `ps` et les traces.",
                                 "`echo \"$CI_REGISTRY_PASSWORD\" | docker login -u \"$CI_REGISTRY_USER\" "
                                 "--password-stdin \"$CI_REGISTRY\"`.")
                m = re.search(r"\becho\b[^|>]*?\$\{?(\w*(PASSWORD|PASSWD|TOKEN|SECRET|PRIVATE_KEY|API_KEY|DATABASE_URL|DSN)\w*)",
                              s, re.I)
                if m and "|" not in s and ">" not in s and m.group(1) not in ("CI_JOB_TOKEN",):
                    self.ajouter(f, ATTENTION, ln_, "ECHO-SECRET", nom,
                                 f"`echo ${m.group(1)}` imprime un secret ; le masquage n'est pas un contrôle de "
                                 "sécurité (et il échoue si la valeur fait moins de 8 caractères ou plusieurs lignes).",
                                 "Ne jamais afficher un secret ; le passer par stdin ou par une variable de type File.")
                if re.search(r"\bHEAD~1\b", s):
                    self.ajouter(f, ATTENTION, ln_, "DIFF-HEAD1", nom,
                                 "`HEAD~1` est fragile : MR à plusieurs commits, push groupé, clone superficiel "
                                 "(GIT_DEPTH), pipeline web ou schedule.",
                                 "Comparer à `$CI_MERGE_REQUEST_DIFF_BASE_SHA` (MR) ou `$CI_COMMIT_BEFORE_SHA` (push ; "
                                 "40 zéros au premier push et en web/schedule → tout construire).")
                if re.search(r"\|\|\s*true\b", s) and not re.search(r"codequality|eslint|gl-code-quality", texte_job):
                    self.ajouter(f, INFO, ln_, "OU-TRUE", nom,
                                 f"`{s[:70]}` : `|| true` efface l'échec de cette commande (le job reste vert).",
                                 "Ne le garder que pour générer un rapport ; jamais pour faire passer un job rouge.")
                if re.search(r"\bnpm\s+(install|i)\b", s) and "--ignore-scripts" not in s:
                    self.ajouter(f, INFO, ln_, "NPM-SCRIPTS", nom,
                                 "`npm install` exécute les scripts pre/postinstall des dépendances (et `npm ci` réinstalle "
                                 "tout de façon reproductible).",
                                 "`npm ci --cache .npm --prefer-offline` ; `--ignore-scripts` si possible.")
                if re.search(r"\bgitlab-runner\s+exec\b", s):
                    self.ajouter(f, ATTENTION, ln_, "RUNNER-EXEC", nom, "`gitlab-runner exec` a été retiré en Runner 17.0.")
                if re.search(r"\bcosign\b.*--(fulcio-url|rekor-url|oidc-issuer)", s):
                    self.ajouter(f, ATTENTION, ln_, "COSIGN-V2", nom,
                                 "Options cosign v2 : cosign v3 refuse de signer (`cannot specify service URLs and use "
                                 "signing config`).", "Les retirer (v3 lit la configuration Sigstore, ou `signing-config create`).")
                if re.search(r"\btrivy\s+sbom\b.*spdx", s, re.I):
                    self.ajouter(f, ATTENTION, ln_, "TRIVY-SPDX", nom,
                                 "`trivy sbom` sur un SPDX de Syft : `Unsupported os family`, rien n'est scanné, sortie 0 "
                                 "→ le gate passe AU VERT sans rien vérifier.", "Scanner le SBOM CycloneDX.")
        # rapports perdus quand le job de scan échoue
        if re.search(r"(trivy\b.*--exit-code\s+1|grype\b.*--fail-on|gitleaks\s+(detect|git|dir))", texte_job):
            art = j.get("artifacts") if isinstance(j.get("artifacts"), dict) else {}
            if art and art.get("when") != "always":
                self.ajouter(f, ATTENTION, self.ln(f, nom, "artifacts") or ln_, "RAPPORT-PERDU", nom,
                             "Le scanner fait échouer le job quand il trouve quelque chose, et `artifacts:when` vaut "
                             "on_success par défaut : le rapport qui explique l'échec n'est PAS conservé.",
                             "`artifacts: when: always`.")

    # ---------------------------------------------------------------- variables
    def variables(self, f, objet, vs, chemin):
        if not isinstance(vs, dict):
            return
        for k, v in vs.items():
            val = v.get("value") if isinstance(v, dict) else v
            ln_ = self.ln(f, *chemin, k)
            if k in ("CI_DEBUG_TRACE", "CI_DEBUG_SERVICES") and str(val).lower() == "true":
                self.ajouter(f, ERREUR, ln_, "DEBUG-TRACE", objet,
                             f"`{k}: true` dans le fichier : TOUTES les variables, secrets compris, sont écrites dans le "
                             "log, à chaque pipeline.",
                             "Retirer ; pour un débogage ponctuel, la passer en variable temporaire via « Run pipeline », "
                             "logs restreints, puis supprimer les logs.")
            if k in VARS_SCANNERS:
                self.ajouter(f, ATTENTION, ln_, "SCANNER-DETOURNE", objet,
                             f"`{k}` redéfini dans le YAML : il peut pointer les scanners vers une fausse image qui rend "
                             "0 vulnérabilité (ou exfiltre le code). GitLab n'affiche aucun avertissement.",
                             "Retirer du YAML ; verrouiller par une variable de groupe ou une Scan Execution Policy (Ultimate).")
            if k == "SECRET_DETECTION_HISTORIC_SCAN" and str(val).lower() == "true":
                self.ajouter(f, ATTENTION, ln_, "SCAN-HISTORIQUE", objet,
                             "Scan de tout l'historique laissé dans la configuration : très lent à chaque pipeline.",
                             "Le lancer UNE fois dans un pipeline manuel, puis retirer la variable.")
            if isinstance(val, (str, int)) and RE_NOM_SECRET.search(k) and str(val) and "$" not in str(val) \
                    and str(val).lower() not in ("true", "false") and not k.endswith(("_FILE", "_PATH", "_URL", "_USER")):
                self.ajouter(f, ATTENTION, ln_, "SECRET-YAML", objet,
                             f"`{k}` a une valeur en clair ({masque(val)}) dans un fichier versionné, lisible par "
                             "quiconque lit le dépôt.",
                             "Si c'est un vrai secret : le révoquer, puis Settings > CI/CD > Variables, Protected + "
                             "Masked (File si multi-lignes). Un mot de passe de base de test jetable est acceptable.")

    # ---------------------------------------------------------------- cache
    def cache(self, f, objet, c, chemin, defaut=False):
        if c is None:
            return
        for i, e in enumerate(liste(c)):
            if not isinstance(e, dict):
                continue
            ln_ = self.ln(f, *chemin)
            if "paths" not in e and "key" not in e and "policy" in e and not defaut:
                self.ajouter(f, ATTENTION, ln_, "CACHE-VIDE", objet,
                             f"`cache:` du job avec seulement `policy: {e.get('policy')}` : un cache de job REMPLACE "
                             "celui de `default:` (aucune fusion). Sans key ni paths, il ne restaure RIEN, sans message.",
                             "Répéter key + paths (ou `extends:` d'un job caché `.cache-x`), puis changer la policy.")
            key = e.get("key")
            ktxt = json.dumps(key) if key is not None else ""
            if re.search(r"CI_COMMIT_SHA|CI_COMMIT_SHORT_SHA|CI_PIPELINE_ID|CI_JOB_ID|CI_PIPELINE_IID", ktxt):
                self.ajouter(f, ATTENTION, ln_, "CACHE-CLE-SHA", objet,
                             f"Clé de cache `{ktxt}` différente à chaque pipeline : le cache n'est JAMAIS retrouvé.",
                             "`key: files: [lockfile]` ou `$CI_COMMIT_REF_SLUG` ; vérifier `Checking cache for <clé>` "
                             "dans deux pipelines successifs.")
            if key is None and "paths" in e:
                self.ajouter(f, INFO, ln_, "CACHE-SANS-CLE", objet,
                             "Cache sans `key` : clé `default`, partagée par toutes les branches (collisions).",
                             "`key: files: [package-lock.json]` (+ `fallback_keys`) ou `$CI_COMMIT_REF_SLUG`.")
            for p in liste(e.get("paths")):
                p = str(p)
                if p.startswith("/") or p.startswith("~"):
                    self.ajouter(f, ATTENTION, ln_, "CACHE-HORS-PROJET", objet,
                                 f"`{p}` est hors du répertoire du projet : le runner n'archive que $CI_PROJECT_DIR, "
                                 "ce cache reste toujours vide.",
                                 "Rediriger le cache de l'outil : `NPM_CONFIG_CACHE=$CI_PROJECT_DIR/.npm`, "
                                 "`PIP_CACHE_DIR=$CI_PROJECT_DIR/.cache/pip`.")
                if re.match(r"^(\./)?(dist|build|target|out|public)/?$", p):
                    self.ajouter(f, ATTENTION, ln_, "CACHE-RESULTAT", objet,
                                 f"`{p}` en CACHE : le cache est best effort (purgé, autre runner) ; un job qui en "
                                 "dépend teste ou déploie un build périmé « une fois sur deux ».",
                                 "Les résultats passent en `artifacts:` ; le cache garde les téléchargements.")
                if "node_modules" in p:
                    self.ajouter(f, INFO, ln_, "CACHE-NODE-MODULES", objet,
                                 "`node_modules` en cache : `npm ci` le supprime à chaque exécution.",
                                 "Cacher `.npm/` et lancer `npm ci --cache .npm --prefer-offline`.")

    # ---------------------------------------------------------------- artefacts
    def artefacts(self, nom, f, j):
        a = j.get("artifacts")
        ln_ = self.ln(f, nom, "artifacts") or self.ln(f, nom)
        if isinstance(a, dict):
            rep = a.get("reports") if isinstance(a.get("reports"), dict) else {}
            if "junit" in rep and a.get("when") != "always":
                self.ajouter(f, ATTENTION, ln_, "JUNIT-WHEN", nom,
                             "Rapport junit sans `when: always` : quand les tests échouent (le seul moment où on en a "
                             "besoin), rien n'est envoyé et la MR n'affiche aucun test.", "`artifacts: when: always`.")
            for fi in liste(rep.get("sast")):
                if str(fi).endswith(".sarif"):
                    self.ajouter(f, ATTENTION, ln_, "SAST-SARIF", nom,
                                 "`reports:sast` attend le JSON GitLab, pas du SARIF : accepté en silence, rien ne "
                                 "s'affiche.", "Produire le format GitLab, ou `reports:sarif` (Ultimate).")
        cov = j.get("coverage")
        if cov is not None:
            c = str(cov)
            lc = self.ln(f, nom, "coverage")
            if not (c.startswith("/") and c.endswith("/")):
                self.ajouter(f, ERREUR, lc, "COVERAGE-REGEX", nom,
                             "`coverage:` doit être une regex entre `/…/` (entre apostrophes en YAML).")
            elif "(" not in c:
                self.ajouter(f, ATTENTION, lc, "COVERAGE-CAPTURE", nom,
                             "Regex de couverture sans groupe de capture : le pourcentage reste vide.",
                             "Ex. pytest `'/TOTAL\\s+\\d+\\s+\\d+\\s+(\\d+)%/'`. L'outil doit IMPRIMER le résumé "
                             "(Jest : `--coverageReporters=text`).")

    # ---------------------------------------------------------------- retry / timeout
    def relances(self, nom, f, j):
        r = j.get("retry")
        if r is None:
            return
        ln_ = self.ln(f, nom, "retry")
        mx = r if isinstance(r, int) else (r.get("max") if isinstance(r, dict) else None)
        if isinstance(mx, int) and mx > 2:
            self.ajouter(f, ERREUR, ln_, "RETRY-MAX", nom, f"`retry: {mx}` : le maximum est 2 (3 exécutions).")
        quand = [str(x) for x in liste(r.get("when"))] if isinstance(r, dict) else []
        if isinstance(r, int) or (isinstance(r, dict) and not quand) or "always" in quand:
            self.ajouter(f, INFO, ln_, "RETRY-LARGE", nom,
                         "retry sans `when` ciblé = `always` : relance aussi les vrais bugs et cache les tests flaky.",
                         "`when: [runner_system_failure, stuck_pending_with_matching_runners, scheduler_failure, "
                         "api_failure]`.")
        for q in quand:
            if q in RETRY_JAMAIS:
                self.ajouter(f, ATTENTION, ln_, "RETRY-INTERDIT", nom, f"retry sur `{q}` : {RETRY_JAMAIS[q]}.",
                             "Retirer cette valeur ; corriger la cause.")
            if q in RETRY_DEPRECIES:
                self.ajouter(f, ATTENTION, ln_, "RETRY-DEPRECIE", nom, f"`{q}` : {RETRY_DEPRECIES[q]}.")

    # ---------------------------------------------------------------- matrice
    def matrice(self, nom, f, j):
        p = j.get("parallel")
        ln_ = self.ln(f, nom, "parallel")
        if isinstance(p, int) and p > 200:
            self.ajouter(f, ERREUR, ln_, "PARALLEL-200", nom, f"`parallel: {p}` : maximum 200.")
        if isinstance(p, dict) and "matrix" in p:
            total = 0
            for e in liste(p["matrix"]):
                if not isinstance(e, dict):
                    continue
                n = 1
                for v in e.values():
                    n *= len(v) if isinstance(v, list) else 1
                    if isinstance(v, list) and not v:
                        self.ajouter(f, ATTENTION, ln_, "MATRICE-VIDE", nom,
                                     "Une liste vide `[]` dans la matrice : aucune instance n'est générée.")
                total += n
            if total > 200:
                self.ajouter(f, ERREUR, ln_, "MATRICE-200", nom,
                             f"La matrice produit {total} jobs : maximum 200 (`This job could not be created`).",
                             "Réduire les combinaisons, ou séparer en plusieurs entrées de matrice.")
            a = j.get("artifacts") if isinstance(j.get("artifacts"), dict) else {}
            noms = json.dumps(a)
            if a and "$" not in noms and ("junit" in noms or "paths" in a):
                self.ajouter(f, INFO, ln_, "MATRICE-ARTEFACTS", nom,
                             "Matrice : les artefacts / rapports ont le même nom dans toutes les instances.",
                             "Inclure la variable de matrice dans les noms (ex. `junit-$PY.xml`).")

    # ---------------------------------------------------------------- triggers
    def trigger(self, nom, f, brut, j):
        t = j["trigger"]
        ln_ = self.ln(f, nom, "trigger")
        for k in ("script", "image", "before_script", "after_script"):
            if k in brut:
                self.ajouter(f, ERREUR, self.ln(f, nom, k), "TRIGGER-SCRIPT", nom,
                             f"Un job `trigger:` ne peut pas avoir de `{k}:` (configuration refusée).",
                             "Mettre le travail dans un autre job ; le trigger ne fait que déclencher.")
        if isinstance(t, str):
            t = {"project": t}
        if not isinstance(t, dict):
            return
        strat = t.get("strategy")
        if strat is None:
            self.ajouter(f, ATTENTION, ln_, "TRIGGER-STRATEGY", nom,
                         "Trigger sans `strategy` : le job passe au VERT dès que le pipeline aval est CRÉÉ, même s'il "
                         "échoue ensuite (parent vert, enfant rouge ; un deploy peut partir avant la fin des tests).",
                         "`strategy: mirror` (18.2+) ; `depend` sur une version plus ancienne.")
        elif strat == "depend":
            self.ajouter(f, INFO, ln_, "TRIGGER-DEPEND", nom,
                         "`strategy: depend` (ancien) : un enfant en manuel paraît « en cours », un échec en "
                         "allow_failure laisse le parent vert.", "`strategy: mirror` (18.2+).")
        inc = liste(t.get("include"))
        if len(inc) > 3:
            self.ajouter(f, ERREUR, ln_, "TRIGGER-INCLUDE-3", nom,
                         f"{len(inc)} fichiers dans `trigger:include` : maximum 3.")
        needs = [str(x.get("job") if isinstance(x, dict) else x) for x in self.deref(j.get("needs"))]
        for e in inc:
            if isinstance(e, dict) and "artifact" in e:
                src = str(e.get("job", ""))
                if src not in self.jobs:
                    self.ajouter(f, ERREUR, ln_, "TRIGGER-ARTEFACT", nom,
                                 f"`include: artifact` vise le job `{src}`, introuvable.")
                elif src not in needs:
                    self.ajouter(f, ATTENTION, ln_, "TRIGGER-ARTEFACT-NEEDS", nom,
                                 f"Le YAML généré vient de `{src}` mais le trigger n'a pas `needs: [{src}]`.",
                                 f"Ajouter `needs: [{src}]` ; le générateur publie le fichier en `artifacts:paths`.")
            if isinstance(e, dict) and "local" in e and ".." in str(e["local"]).split("/"):
                self.ajouter(f, ERREUR, ln_, "TRIGGER-CHEMIN", nom,
                             "Chemin d'include relatif à la RACINE du dépôt : `../` n'est pas permis.")
        if "project" in t and str(t.get("branch", "")).strip() in ("$CI_COMMIT_REF_NAME", "${CI_COMMIT_REF_NAME}"):
            self.ajouter(f, INFO, ln_, "TRIGGER-BRANCHE", nom,
                         "`branch: $CI_COMMIT_REF_NAME` échoue si cette branche n'existe pas dans le projet cible.",
                         "Viser une branche qui existe (ou omettre : branche par défaut de la cible).")

    # ---------------------------------------------------------------- déploiement
    def deploiement(self, nom, f, j):
        env = j.get("environment")
        if env is None:
            if "trigger" not in j and (str(j.get("stage")) == "deploy" or re.search(r"deploy|release", nom, re.I)) \
                    and not re.search(r"(^|[-_:])(build|test|lint)", nom):
                self.ajouter(f, INFO, self.ln(f, nom), "DEPLOY-SANS-ENVIRONMENT", nom,
                             "Job de déploiement sans `environment:` : GitLab n'enregistre aucun déploiement (pas "
                             "d'historique, pas de rollback depuis l'interface, pas de variables à portée d'environnement).",
                             "`environment: {name: staging|production, url: ...}`.")
                if j.get("interruptible") is True:
                    self.ajouter(f, ATTENTION, self.ln(f, nom, "interruptible") or self.ln(f, nom), "DEPLOY-INTERRUPTIBLE",
                                 nom, "Déploiement `interruptible: true` (souvent hérité de `default:`) : un nouveau push "
                                 "l'ANNULE en plein milieu → environnement à moitié déployé.",
                                 "`interruptible: false` explicite sur les jobs de déploiement.")
                if "resource_group" not in j:
                    self.ajouter(f, ATTENTION if re.search(r"prod|live", nom, re.I) else INFO, self.ln(f, nom),
                                 "DEPLOY-RESOURCE-GROUP", nom,
                                 "Déploiement sans `resource_group` : deux pipelines rapprochés déploient en parallèle, "
                                 "dans un ordre non garanti.", "`resource_group: <environnement>`.")
            return
        e = env if isinstance(env, dict) else {"name": env}
        action = str(e.get("action", "start"))
        nom_env = str(e.get("name", ""))
        ln_ = self.ln(f, nom, "environment") or self.ln(f, nom)
        regles = [r for r in self.deref(j.get("rules")) if isinstance(r, dict)] if isinstance(j.get("rules"), list) else []
        manuel = j.get("when") == "manual" or any(r.get("when") == "manual" for r in regles)
        if action == "stop":
            if manuel and regles and j.get("allow_failure") is not True:
                self.ajouter(f, ATTENTION, ln_, "STOP-BLOQUANT", nom,
                             "Job d'arrêt manuel SOUS rules sans `allow_failure: true` : un job manuel sous rules est "
                             "bloquant par défaut, chaque pipeline reste en attente d'un clic (statut manual).",
                             "`allow_failure: true` sur le job d'arrêt / de nettoyage.")
            return
        if action != "start":
            return
        prod = re.search(r"prod|live", nom_env, re.I) or e.get("deployment_tier") == "production"
        if any(self.regle_positive_mr(r) for r in regles):
            self.ajouter(f, ATTENTION, self.ln(f, nom, "rules") or ln_, "DEPLOY-MR", nom,
                         "Déploiement accepté dans un pipeline de MR : du code NON RELU (voire d'un fork) part sur un "
                         "vrai serveur avec les secrets de l'environnement.",
                         "Ne déployer que sur la branche par défaut ou un tag protégé ; en MR, au plus une review app "
                         "sans secret de production.")
        if prod:
            if any(re.fullmatch(r"\s*\$CI_COMMIT_BRANCH\s*", str(r.get("if", ""))) and r.get("when") != "never"
                   for r in regles):
                self.ajouter(f, ATTENTION, self.ln(f, nom, "rules"), "DEPLOY-REGLE-LARGE", nom,
                             "`if: $CI_COMMIT_BRANCH` sans filtre : n'importe quelle branche déploie en production.",
                             "`if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH` ou tag `^v\\d+\\.\\d+\\.\\d+$` protégé.")
            if "resource_group" not in j:
                self.ajouter(f, ATTENTION, ln_, "DEPLOY-RESOURCE-GROUP", nom,
                             "Déploiement de production sans `resource_group` : deux pipelines rapprochés déploient "
                             "en parallèle, dans un ordre non garanti.", "`resource_group: production`.")
            if "CI_DEPLOY_FREEZE" not in json.dumps(regles):
                self.ajouter(f, INFO, ln_, "DEPLOY-FREEZE", nom,
                             "Aucune règle sur `$CI_DEPLOY_FREEZE` : une période de gel déclarée dans GitLab ne bloque "
                             "RIEN toute seule (elle ne fait que définir la variable).",
                             "En tête des rules : `- if: $CI_DEPLOY_FREEZE` + `when: never`.")
        if j.get("interruptible") is True:
            self.ajouter(f, ATTENTION, self.ln(f, nom, "interruptible") or ln_, "DEPLOY-INTERRUPTIBLE", nom,
                         "Déploiement `interruptible: true` (peut venir de `default:`) : un nouveau push l'ANNULE en "
                         "plein milieu → environnement à moitié déployé.",
                         "`interruptible: false` explicite sur les jobs de déploiement.")
        stop = e.get("on_stop")
        if stop:
            if str(stop) not in self.jobs:
                self.ajouter(f, ERREUR, ln_, "ON-STOP-INCONNU", nom, f"`on_stop: {stop}` : job introuvable.")
            else:
                se = self.effectif(str(stop)).get("environment")
                se = se if isinstance(se, dict) else {}
                if se.get("action") != "stop" or str(se.get("name")) != nom_env:
                    self.ajouter(f, ATTENTION, ln_, "ON-STOP-ACTION", nom,
                                 f"Le job `{stop}` doit porter `environment: {{name: {nom_env}, action: stop}}` "
                                 "(même nom exact).")
        elif ("$" in nom_env or nom_env.startswith("review")) and "auto_stop_in" not in e:
            self.ajouter(f, ATTENTION, ln_, "REVIEW-SANS-STOP", nom,
                         "Environnement dynamique sans `on_stop` ni `auto_stop_in` : les review apps s'accumulent.",
                         "`on_stop: stop_review` + `auto_stop_in: 1 week`.")

    def secrets_job(self, nom, f, j):
        s = j.get("secrets")
        if isinstance(s, dict) and s and "id_tokens" not in j:
            self.ajouter(f, ERREUR, self.ln(f, nom, "secrets"), "SECRETS-SANS-ID-TOKENS", nom,
                         "`secrets:` (Vault, GCP, Azure) sans `id_tokens:` : depuis 17.0 il n'y a plus de JWT "
                         "implicite, l'authentification échoue (401).",
                         "`id_tokens: VAULT_ID_TOKEN: {aud: https://vault.example.com}` (un aud par destination).")

    # ---------------------------------------------------------------- config.toml du runner
    def runner_toml(self, fichier, texte):
        try:
            import tomllib
            conf = tomllib.loads(texte)
        except Exception as e:  # noqa
            self.ajouter(fichier, ERREUR, 0, "TOML-INVALIDE", "config.toml", f"TOML illisible : {e}")
            return

        def ligne(motif):
            for i, l in enumerate(texte.splitlines(), 1):
                if re.search(motif, l):
                    return i
            return 0
        if int(conf.get("concurrent", 1)) <= 1:
            self.ajouter(fichier, INFO, ligne(r"^\s*concurrent"), "RUNNER-CONCURRENT", "global",
                         "`concurrent` = 1 (ou absent) : un seul job à la fois, les autres restent pending.")
        for r in conf.get("runners", []):
            nomr = r.get("name", "runner")
            d = r.get("docker", {}) or {}
            if not d:
                continue
            if d.get("privileged"):
                self.ajouter(fichier, ATTENTION, ligne(r"privileged\s*=\s*true"), "RUNNER-PRIVILEGED", nomr,
                             "`privileged = true` : un job peut s'échapper vers l'hôte, lister et inspecter les "
                             "conteneurs voisins et lire leurs secrets. Inacceptable sur un runner partagé.",
                             "`privileged = false` + kaniko ; ou `services_privileged` + `allowed_privileged_services` "
                             "limité à `docker:*-dind-rootless`.")
            if any("docker.sock" in str(v) for v in d.get("volumes", [])):
                self.ajouter(fichier, ERREUR, ligne(r"docker\.sock"), "RUNNER-SOCKET", nomr,
                             "Socket Docker de l'HÔTE monté dans les jobs : tout job contrôle le démon partagé "
                             "(`docker ps`, `docker inspect` des jobs voisins → leurs variables).",
                             "Retirer le volume ; construire avec kaniko ou un dind par job sur un runner dédié.")
            if "ALL" not in [str(x).upper() for x in d.get("cap_drop", [])]:
                self.ajouter(fichier, INFO, ligne(r"\[runners\.docker\]"), "RUNNER-CAP-DROP", nomr,
                             "`cap_drop = [\"ALL\"]` absent.",
                             "Ajouter, puis `cap_add` seulement le nécessaire (kaniko : CHOWN, DAC_OVERRIDE, FOWNER).")
            if not any("no-new-privileges" in str(x) for x in d.get("security_opt", [])):
                self.ajouter(fichier, INFO, ligne(r"\[runners\.docker\]"), "RUNNER-NNP", nomr,
                             "`security_opt = [\"no-new-privileges:true\"]` absent.")
            if "allowed_images" not in d:
                self.ajouter(fichier, INFO, ligne(r"\[runners\.docker\]"), "RUNNER-ALLOWED-IMAGES", nomr,
                             "`allowed_images` absent = `[\"**\"]` : tout job peut lancer n'importe quelle image.",
                             "Lister les registres autorisés (refus visible : `image is not allowed`).")
            if d.get("services_privileged") and "allowed_privileged_services" not in d:
                self.ajouter(fichier, ATTENTION, ligne(r"services_privileged"), "RUNNER-SERVICES-PRIV", nomr,
                             "`services_privileged = true` sans `allowed_privileged_services` : tout service tourne privilégié.")
            pp = d.get("pull_policy")
            if pp and "if-not-present" in json.dumps(pp):
                self.ajouter(fichier, INFO, ligne(r"pull_policy"), "RUNNER-PULL-POLICY", nomr,
                             "`if-not-present` : sur un runner multi-projets, un job peut réutiliser une image PRIVÉE "
                             "déjà en cache sans droit dessus.", "`always` sur les runners partagés.")
            s3 = ((r.get("cache") or {}).get("s3") or {})
            if s3.get("SecretKey") or s3.get("AccessKey"):
                self.ajouter(fichier, ATTENTION, ligne(r"SecretKey|AccessKey"), "RUNNER-S3-CLES", nomr,
                             "Clés S3 du cache en clair dans config.toml.",
                             "`AuthenticationType = \"iam\"` ou variables d'environnement du service.")


# --------------------------------------------------------------------------- entrées / sorties
def main():
    args, opts, racine = [], set(), None
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--racine":
            racine = next(it, None)
        elif a.startswith("--"):
            opts.add(a)
        else:
            args.append(a)
    if not args:
        print(__doc__)
        return 3
    an = Analyse(racine)
    for a in args:
        cible = os.path.join(a, ".gitlab-ci.yml") if os.path.isdir(a) else a
        if a != "-" and not os.path.isfile(cible):
            print(f"Fichier introuvable : {cible} (GitLab ne crée alors AUCUN pipeline : le fichier doit être à la "
                  "racine du dépôt, ou au chemin réglé dans Settings > CI/CD > General pipelines).", file=sys.stderr)
            return 3
    for a in args:
        if a == "-":
            an.charger("<stdin>", sys.stdin.read())
        elif os.path.isdir(a):
            p = os.path.join(a, ".gitlab-ci.yml")
            an.racine = an.racine or a
            with open(p, encoding="utf-8", errors="replace") as h:
                an.charger(p, h.read())
        else:
            with open(a, encoding="utf-8", errors="replace") as h:
                an.charger(a, h.read())
    an.lancer()
    cs = an.constats
    n = {g: sum(1 for c in cs if c["gravite"] == g) for g in ORDRE}
    if "--sans-info" in opts:
        cs = [c for c in cs if c["gravite"] != INFO]
    cs.sort(key=lambda c: (ORDRE[c["gravite"]], c["fichier"], c["ligne"]))
    if "--json" in opts:
        print(json.dumps({"jobs": len([j for j in an.jobs if not j.startswith(".")]), "compte": n,
                          "constats": cs}, ensure_ascii=False, indent=1))
    else:
        courant = None
        for c in cs:
            if c["gravite"] != courant:
                courant = c["gravite"]
                print(f"\n=== {courant} ===")
            print(f"[{c['gravite']:<9}] {c['fichier']}:L{c['ligne']:<4} {c['objet'][:34]:<34} {c['regle']}")
            print(f"            {c['message']}")
            if c["correctif"]:
                print(f"            → {c['correctif']}")
        visibles = len([j for j in an.jobs if not j.startswith(".")])
        print(f"\nJobs visibles : {visibles} | ERREUR : {n[ERREUR]} | ATTENTION : {n[ATTENTION]} | INFO : {n[INFO]}")
        print("Rappel : analyse statique. Confirmer avec CI Lint (`glab ci lint`) et View merged YAML ; le script ne "
              "voit ni les variables du projet, ni les runners, ni le contenu des includes distants.")
    return 2 if n[ERREUR] else (1 if n[ATTENTION] else 0)


if __name__ == "__main__":
    sys.exit(main())
