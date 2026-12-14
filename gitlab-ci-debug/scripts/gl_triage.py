#!/usr/bin/env python3
"""
gl_triage.py — triage EN LECTURE SEULE d'un pipeline GitLab, via `glab api` (requêtes GET uniquement).

Usage :
  python3 gl_triage.py [-R groupe/projet] [PIPELINE_ID] [--lignes N] [--ref BRANCHE]
  Sans PIPELINE_ID : le dernier pipeline du projet (ou de --ref).
  À lancer depuis le dépôt (glab déduit le projet du remote) ou avec -R.

Ce qu'il montre :
  0. l'authentification (glab agit avec VOS droits : un 403 ici = un 403 dans le navigateur) ;
  1. les 5 derniers pipelines (statut, source, ref, sha) ;
  2. les jobs du pipeline (stage, statut, failure_reason, tags) ;
  3. pour chaque job en échec, la fin de son log, secrets connus MASQUÉS ;
  4. pour chaque job pending, ses tags ;
  5. CI Lint en dry_run sur la ref (rien n'est créé) : erreurs, avertissements, includes résolus.
Ce qu'il ne fait JAMAIS : relancer, annuler, supprimer, lancer un pipeline, toucher une variable.
Jeton : read_api suffit pour 0-4 ; le lint peut demander le scope api selon la version.
"""
import json, re, subprocess, sys

MASQUES = [
    (re.compile(r"(glpat|glrt|gldt|glcbt|ghp|github_pat)[-_][A-Za-z0-9_\-]{8,}"), r"\1-***MASQUÉ***"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA***MASQUÉ***"),
    (re.compile(r"(?i)(private-token|authorization|password|passwd|secret|token)(\s*[:=]\s*)(\S+)"),
     r"\1\2***MASQUÉ***"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
     "***CLÉ PRIVÉE MASQUÉE***"),
]


RE_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\[0K")
RE_HORODATE = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z \d\d[OE]\+? ?")


def nettoyer(trace):
    """Retire couleurs, horodatage et marqueurs de section : il reste ce qu'un humain lit dans l'interface."""
    out = []
    for l in trace.splitlines():
        l = RE_HORODATE.sub("", RE_ANSI.sub("", l)).rstrip()
        if not l.strip() or l.lstrip().startswith(("section_start:", "section_end:")):
            continue
        out.append(l)
    return out


def masquer(t):
    for r, s in MASQUES:
        t = r.sub(s, t)
    return t


def glab(repo, chemin, brut=False):
    cmd = ["glab", "api"] + repo + [chemin]          # GET implicite : aucune autre méthode n'est utilisée
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return None, masquer((p.stderr or p.stdout).strip())[:300]
    if brut:
        return p.stdout, None
    try:
        return json.loads(p.stdout), None
    except json.JSONDecodeError:
        return None, "réponse illisible"


def main():
    a = sys.argv[1:]
    repo, pid, n, ref = [], None, 60, None
    i = 0
    while i < len(a):
        if a[i] == "-R":
            repo = ["-R", a[i + 1]]; i += 2
        elif a[i] == "--lignes":
            n = int(a[i + 1]); i += 2
        elif a[i] == "--ref":
            ref = a[i + 1]; i += 2
        elif a[i] in ("-h", "--help"):
            print(__doc__); return 0
        else:
            pid = a[i]; i += 1
    try:
        subprocess.run(["glab", "version"], capture_output=True)
    except FileNotFoundError:
        print("glab absent : passer en mode guidé (l'utilisateur colle les logs) ou installer glab.")
        return 3

    print("=== 0. Authentification")
    p = subprocess.run(["glab", "auth", "status"], capture_output=True, text=True)
    for l in (p.stdout + p.stderr).splitlines():
        if "token" not in l.lower():
            print("  " + l.strip())

    print("\n=== 1. Derniers pipelines")
    q = "projects/:id/pipelines?per_page=5" + (f"&ref={ref}" if ref else "")
    pipes, err = glab(repo, q)
    if err:
        print("  ERREUR API :", err, "\n  → 401 : jeton absent/expiré ; 403/404 : droits ou chemin du projet.")
        return 2
    if not pipes:
        print("  AUCUN pipeline : fichier absent ou invalide, workflow:rules qui ne correspond pas, [skip ci]\n"
              "  → references/pipeline-absent-ou-refuse.md")
    for x in pipes:
        print(f"  #{x['id']:<11} {x['status']:<10} source={x.get('source', '?'):<20} ref={x['ref']:<28} "
              f"{x['sha'][:8]}")
    if not pipes:
        return 0
    pid = pid or pipes[0]["id"]

    info, _ = glab(repo, f"projects/:id/pipelines/{pid}")
    sha = None
    if info:
        ref = ref or info.get("ref")
        sha = info.get("sha")
        print(f"\n  Pipeline #{pid} : {info.get('status')} | source={info.get('source')} | ref={info.get('ref')} "
              f"| durée={info.get('duration')} s | yaml_errors={info.get('yaml_errors')}")

    print(f"\n=== 2. Jobs du pipeline #{pid}")
    jobs, err = glab(repo, f"projects/:id/pipelines/{pid}/jobs?per_page=100&include_retried=true")
    if err:
        print("  ERREUR API :", err)
        jobs = []
    if not jobs:
        print("  ZÉRO job : configuration refusée à la création (stage non déclaré, needs vers un job absent,\n"
              "  only+rules...) → voir le lint (section 5), c'est le seul endroit qui nomme la cause.")
    for j in jobs:
        print(f"  {j['stage']:<12} {j['name'][:36]:<36} {j['status']:<9} {(j.get('failure_reason') or ''):<30} "
              f"tags={j.get('tag_list')}{' (relancé)' if j.get('retried') else ''}")

    print("\n=== 3. Fin des logs des jobs en échec (lire depuis le BAS : dernière commande avant « Job failed »)")
    echecs = [j for j in jobs if j["status"] == "failed" and not j.get("retried")]
    if not echecs:
        print("  aucun job en échec")
    for j in echecs:
        t, err = glab(repo, f"projects/:id/jobs/{j['id']}/trace", brut=True)
        print(f"--- {j['name']} (job {j['id']}, {j.get('failure_reason')}, allow_failure={j.get('allow_failure')})")
        print(masquer("\n".join(nettoyer(t or err or "")[-n:])))

    print("\n=== 4. Jobs en attente")
    att = [j for j in jobs if j["status"] in ("pending", "created", "waiting_for_resource", "manual")]
    if not att:
        print("  aucun")
    for j in att:
        print(f"  {j['status']:<20} {j['name']:<36} tags={j.get('tag_list')}")
    if any(j["status"] == "pending" for j in att):
        print("  → un runner doit avoir TOUS les tags, être online, accepter les jobs sans tag si aucun tag,\n"
              "    et ne pas être protégé si la branche ne l'est pas (references/job-pending-runners.md)")
    if any(j["status"] == "manual" for j in att):
        print("  → « manual » est un statut terminal : un job manuel sous rules est bloquant par défaut.")

    # on lint la configuration DU COMMIT du pipeline (content_ref), pas la branche telle qu'elle est aujourd'hui
    print(f"\n=== 5. CI Lint (dry_run, rien n'est créé) sur le commit {sha[:8] if sha else '?'} (ref={ref or 'défaut'})")
    q = "projects/:id/ci/lint?dry_run=true"
    if sha:
        q += f"&content_ref={sha}"
    if ref:
        q += f"&dry_run_ref={ref}"
    lint, err = glab(repo, q)
    if err:
        print("  lint indisponible :", err)
    elif lint:
        print("  valid =", lint.get("valid"))
        for e in lint.get("errors") or []:
            print("  ERREUR :", e)
        for w in lint.get("warnings") or []:
            print("  avertissement :", w)
        inc = [x.get("location") for x in (lint.get("includes") or [])]
        if inc:
            print("  includes résolus :", ", ".join(map(str, inc[:12])))
    print("\nLecture seule terminée. Toute action (retry, run, cancel, variable, réglage) se propose et attend "
          "l'accord de l'utilisateur.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
