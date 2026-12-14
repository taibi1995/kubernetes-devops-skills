#!/usr/bin/env python3
"""Vidéo explicative : comment fonctionne le skill gitlab-ci-debug et comment il procède.
Schémas animés + extraits réels (sorties des scripts sur les labs pipeline-craft testés sur gitlab.com).

Usage : python make_video_methode.py <dossier-captures-lab18> sortie.mp4
"""
import sys

from videolib import *  # noqa: F401,F403
from videolib import Image, ImageDraw, ImageFont

OUT = sys.argv[2] if len(sys.argv) > 2 else "gitlab-ci-debug-comment-ca-marche.mp4"
demarrer(sys.argv[1], OUT)

S18 = ImageFont.truetype(DJ + "DejaVuSans.ttf", 18)
S18B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 18)
S16 = ImageFont.truetype(DJ + "DejaVuSans.ttf", 16)
S20B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 20)
M14 = ImageFont.truetype(DJ + "DejaVuSansMono.ttf", 14)
PANEL = (22, 27, 34)
C_ETAPES = [RED, YELLOW, BLUE, GREEN]


def base(titre, step):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((40, 26), titre, font=BIG, fill=WHITE)
    d.rectangle((40, 74, 120, 78), fill=ORANGE)
    if step:
        d.text((W - 40 - d.textlength(step, font=MONO_B), 40), step, font=MONO_B, fill=DIM)
    return img, d


def boite(d, xy, titre, lignes, couleur=ORANGE, actif=True, f_titre=S20B, f_txt=S16, interligne=22):
    x0, y0, x1, y1 = xy
    fond = PANEL if actif else (16, 20, 26)
    d.rounded_rectangle(xy, 12, fill=fond, outline=couleur if actif else (48, 54, 61), width=3 if actif else 1)
    d.text((x0 + 16, y0 + 12), titre, font=f_titre, fill=couleur if actif else DIM)
    y = y0 + 12 + f_titre.size + 12
    for l in lignes:
        for r in wrap_px(d, l, f_txt, x1 - x0 - 32):
            d.text((x0 + 16, y), r, font=f_txt, fill=FG if actif else (80, 86, 94))
            y += interligne


def fleche(d, a, b, couleur=DIM, w=3):
    d.line((a, b), fill=couleur, width=w)
    import math
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    for s in (2.6, -2.6):
        d.line((b, (b[0] - 14 * math.cos(ang + s / 6), b[1] - 14 * math.sin(ang + s / 6))), fill=couleur, width=w)


def montrer(img, caption, secondes, step=""):
    caption_bar(img, caption, WHITE, step)
    fade_to(img, 6)
    emit(img, secondes)


# ------------------------------------------------------------------ 0. titre
card([("AI DevOps Skills", TITLE, WHITE, 190),
      ("gitlab-ci-debug : comment ça marche", BIG, ORANGE, 262),
      ("Ce que le skill contient, quand il se déclenche, et comment il raisonne", SUB, FG, 330),
      ("Exemples réels : labs pipeline-craft (cours de Stéphane Robert) testés sur gitlab.com", SANS, DIM, 395)], 3.8)

# ------------------------------------------------------------------ 1. le réflexe à éviter
img, d = base("Le réflexe à éviter", "1/10")
mauvais = ["« Relance, ça passera »", "allow_failure: true", "… || true", "retry: when: script_failure",
           "Décocher « Protected » sur la variable", "privileged = true sur le runner"]
for i, m in enumerate(mauvais):
    y = 120 + i * 56
    d.rounded_rectangle((80, y, 620, y + 42), 8, fill=(45, 22, 24))
    d.text((100, y + 10), m, font=S20B, fill=RED)
    d.line((90, y + 21, 610, y + 21), fill=RED, width=2)
boite(d, (680, 140, 1220, 440), "Ce que fait le skill", [
    "1. SITUER où la chaîne GitLab s'est arrêtée",
    "2. PROUVER la cause : une ligne de lint, de log ou de config",
    "3. CORRIGER la source, avec le plus petit changement",
    "4. VÉRIFIER sur un vrai pipeline",
    "", "Sans jamais affaiblir une protection pour faire passer."], GREEN, f_txt=S18, interligne=30)
montrer(img, "Sous pression, on masque le symptôme. Le skill fait l'inverse, et refuse ces raccourcis.", 6.5, "1/10")

# ------------------------------------------------------------------ 2. anatomie
couches = [
    ("description", ["dans le frontmatter", "toujours en mémoire", "≈ 100 mots", "décide du déclenchement"], ORANGE),
    ("SKILL.md", ["la méthode", "chaîne en 4 étapes", "arbre de décision, interdits", "formats de réponse"], BLUE),
    ("references/", ["8 fiches", "chargées À LA DEMANDE", "une par étape ou par sujet", "pending, échec, sécurité…"],
     YELLOW),
    ("scripts/", ["check_gitlab_ci.py", "135 règles, hors ligne", "gl_triage.py", "glab, lecture seule"], GREEN),
    ("tests/, evals/", ["28 vérifications", "135/135 règles couvertes", "6 scénarios de comportement"], PURPLE
     if "PURPLE" in globals() else (188, 140, 255)),
]
for k in range(1, len(couches) + 1):
    img, d = base("Ce que contient le skill", "2/10")
    for i, (t_, l_, c_) in enumerate(couches):
        x0 = 40 + i * 245
        boite(d, (x0, 150, x0 + 225, 470), t_, l_, c_, actif=i < k, f_txt=S16, interligne=26)
        if 0 < i < k:
            fleche(d, (x0 - 18, 310), (x0 - 2, 310), DIM)
    d.text((40, 500), "Chargement progressif : Claude ne lit que ce dont il a besoin, au moment où il en a besoin.",
           font=S18, fill=DIM)
    legendes = ["La description est toujours chargée : c'est elle qui fait déclencher le skill.",
                "Dès que le sujet est GitLab CI, Claude lit SKILL.md : la méthode et les règles.",
                "Les fiches détaillées ne sont ouvertes que pour l'étape en cause (ex. job pending).",
                "Les scripts font le travail mécanique : analyse du YAML, lecture de l'API GitLab.",
                "Et tout est testé : cas de référence, couverture des règles, scénarios."]
    montrer(img, legendes[k - 1], 3.4 if k < len(couches) else 4.0, "2/10")

# ------------------------------------------------------------------ 3. déclenchement
img, d = base("Quand se déclenche-t-il ?", "3/10")
phrases = ["« mon pipeline est rouge mais il n'y a aucun job »", "« This job is stuck »",
           "« job failed: exit code 1, command not found »", "« relis mon .gitlab-ci.yml avant que je pousse »",
           "« le cache ne sert à rien »", "« un token apparaît dans le log »", "« parent vert mais enfant rouge »"]
for i, p in enumerate(phrases):
    y = 110 + i * 58
    d.rounded_rectangle((60, y, 640, y + 44), 22, fill=(33, 38, 45))
    d.text((84, y + 11), p, font=S18, fill=WHITE)
    fleche(d, (650, y + 22), (760, 330), (60, 66, 74), 2)
d.rounded_rectangle((780, 270, 1220, 390), 14, fill=PANEL, outline=GREEN, width=3)
d.text((805, 292), "● Skill(gitlab-ci-debug)", font=MONO_B, fill=GREEN)
d.text((805, 325), "chargé automatiquement,", font=S18, fill=FG)
d.text((805, 352), "même sans dire « debug »", font=S18, fill=FG)
d.text((780, 420), "Pas pour GitHub Actions ni Jenkins.", font=S18, fill=DIM)
montrer(img, "La description liste les symptômes réels : Claude reconnaît le besoin à partir des mots de l'utilisateur.",
        6.0, "3/10")

# ------------------------------------------------------------------ 4. la chaîne en 4 étapes
etapes = [("1 · Création", ["aucun pipeline, skipped,", "rouge avec 0 job"], "CI Lint, workflow, rules",
           "lab 18 : stage orchestrate non déclaré"),
          ("2 · Runner", ["pending,", "« This job is stuck »"], "tags du job / des runners",
           "lab 11 : tag missing-runner-tag"),
          ("3 · Exécution", ["failed, exit code,", "timeout"], "bas du log, failure_reason",
           "lab 05 : ruff « Found 1 error »"),
          ("4 · Effet", ["vert mais rien n'a", "changé"], "rapport, cache, enfant, version",
           "lab 12 : cache jamais retrouvé")]
for k in range(0, 5):
    img, d = base("La règle d'or : situer l'arrêt dans la chaîne", "4/10")
    d.text((40, 100), "git push", font=S20B, fill=WHITE)
    fleche(d, (135, 112), (165, 112), DIM)
    for i, (t_, symp, preuve, ex) in enumerate(etapes):
        x0 = 175 + i * 270
        actif = k == 0 or i == k - 1
        c_ = C_ETAPES[i]
        d.rounded_rectangle((x0, 90, x0 + 245, 140), 10, fill=PANEL, outline=c_ if actif else (48, 54, 61),
                            width=3 if actif else 1)
        d.text((x0 + 16, 103), t_, font=S20B, fill=c_ if actif else DIM)
        if i < 3:
            fleche(d, (x0 + 248, 115), (x0 + 268, 115), DIM)
        col = FG if actif else (70, 76, 84)
        d.text((x0 + 6, 165), "On voit :", font=S16, fill=DIM)
        for j, s_ in enumerate(symp):
            d.text((x0 + 6, 188 + j * 22), s_, font=S18B, fill=col)
        d.text((x0 + 6, 255), "Preuve :", font=S16, fill=DIM)
        d.text((x0 + 6, 278), preuve, font=S16, fill=col)
        d.rounded_rectangle((x0, 320, x0 + 245, 390), 8, fill=(28, 33, 40) if actif else BG)
        d.text((x0 + 10, 330), "Testé en vrai :", font=S16, fill=c_ if actif else (70, 76, 84))
        for j, r in enumerate(wrap_px(d, ex, S16, 225)):
            d.text((x0 + 10, 352 + j * 20), r, font=S16, fill=col)
    d.text((40, 430), "Chaque étape échoue à sa façon. Chercher au mauvais endroit fait perdre des heures :", font=S18,
           fill=FG)
    d.text((40, 458), "un pipeline rouge avec 0 job n'a AUCUN log à lire ; un job pending n'est pas un bug du script.",
           font=S18, fill=FG)
    leg = ["Avant de chercher la cause, le skill identifie l'étape où le pipeline s'est arrêté.",
           "Étape 1 : la configuration est refusée à la création. Seul CI Lint nomme la cause.",
           "Étape 2 : aucun runner ne peut prendre le job. Le message « stuck » et les tags le prouvent.",
           "Étape 3 : le script a échoué. On lit le log depuis le bas, avec failure_reason.",
           "Étape 4 : tout est vert, mais l'effet manque. Il faut vérifier le résultat, pas le statut."][k]
    montrer(img, leg, 3.6 if k else 4.2, "4/10")

# ------------------------------------------------------------------ 5. arbre de décision
img, d = base("Puis il suit l'arbre de décision", "5/10")
arbre = [("Aucun pipeline", "workflow:rules vs source du push · [skip ci] · fichier valide ?", RED),
         ("Rouge, 0 job", "CI Lint : stage non déclaré, needs vers un job absent ou caché", RED),
         ("Job absent", "ses rules : 1re règle qui correspond, dotenv, changes sans if", RED),
         ("Pending", "TOUS les tags · runner en ligne · protégé · quota", YELLOW),
         ("Failed", "bas du log : image, cache, artefact, outil manquant, variable vide", BLUE),
         ("Variable vide", "Protected sur branche non protégée = normal, on ne déprotège pas", BLUE),
         ("Parent vert / enfant rouge", "trigger sans strategy: mirror", GREEN),
         ("Vert sans effet", "junit sans when: always, regex de couverture, version déployée", GREEN)]
for i, (s_, a_, c_) in enumerate(arbre):
    y = 105 + i * 54
    d.rounded_rectangle((60, y, 360, y + 42), 8, fill=PANEL, outline=c_, width=2)
    d.text((76, y + 10), s_, font=S18B, fill=c_)
    fleche(d, (368, y + 21), (410, y + 21), DIM, 2)
    d.text((424, y + 10), a_, font=S18, fill=FG)
montrer(img, "Chaque symptôme a sa première vérification, la moins chère et la plus parlante.", 7.0, "5/10")

# ------------------------------------------------------------------ 6. trois modes
img, d = base("Trois façons de s'en servir", "6/10")
modes = [("Hors ligne", ["juste le fichier", "check_gitlab_ci.py", "+ relecture", "→ verdict : erreur,", "   attention ou OK", "→ fichier corrigé"],
          ORANGE, "« relis ce YAML avant que je pousse »"),
         ("Guidé", ["sans accès pour Claude", "3 questions au plus", "« fais ça → si X, alors… »", "l'utilisateur exécute",
                    "Claude oriente"], BLUE, "« mon job est stuck, voilà le message »"),
         ("Assisté", ["glab connecté", "gl_triage.py", "glab api en GET seulement", "toute action modifiante",
                      "est DEMANDÉE avant"], GREEN, "« pourquoi le pipeline de main est rouge ? »")]
for i, (t_, l_, c_, ex) in enumerate(modes):
    x0 = 60 + i * 400
    boite(d, (x0, 120, x0 + 370, 420), t_, l_, c_, f_titre=BIG, f_txt=S18, interligne=34)
    d.text((x0, 440), ex, font=S16, fill=DIM)
montrer(img, "Le skill s'adapte à l'accès disponible, de la simple relecture à la lecture de l'API GitLab.", 6.5, "6/10")

# ------------------------------------------------------------------ 7. check_gitlab_ci.py
img, d = base("Outil 1 : check_gitlab_ci.py (hors ligne)", "7/10")
boite(d, (40, 100, 420, 470), "Il lit le YAML comme GitLab", [
    "ancres et << (fusion)", "!reference", "extends (fusion profonde)", "default: et anciens globaux",
    "include: local (lus)", "fichiers de composant spec:inputs", "config.toml d'un runner"], BLUE, f_txt=S18,
      interligne=30)
fam = ["Structure", "Stages, workflow", "rules, extends, needs", "Runner, image", "Cache, rapports", "Fiabilité, retry",
       "Enfants, trigger", "Déploiement", "Secrets", "Supply chain", "Composants", "Runner config.toml"]
d.text((450, 100), "135 règles, en 12 familles", font=S20B, fill=ORANGE)
for i, f_ in enumerate(fam):
    x0, y0 = 450 + (i % 3) * 262, 135 + (i // 3) * 52
    d.rounded_rectangle((x0, y0, x0 + 250, y0 + 42), 8, fill=PANEL)
    d.text((x0 + 12, y0 + 11), f_, font=S18, fill=FG)
d.text((450, 355), "Pour chaque constat : fichier:ligne · gravité · règle", font=S18, fill=FG)
d.text((450, 383), "effet si on pousse · correction", font=S18, fill=FG)
d.text((450, 425), "code 2 = erreur bloquante   1 = attention   0 = rien de bloquant", font=MONO_B, fill=GREEN)
montrer(img, "Il trouve hors ligne ce que GitLab refuserait, et ce qui casse ou fuit en silence.", 6.0, "7/10")

t = Term("claude  —  exemple réel : lab 18, avant correction")
t.step, t.caption = "7/10", "Exemple réel : la cause d'un pipeline refusé, au bon fichier et à la bonne ligne."
t.type("● Bash ", "python3 check_gitlab_ci.py .gitlab-ci.yml --sans-info", FG, prefix_color=GREEN)
t.output(lire("02-check.txt", lambda l: l.startswith("[") or l.startswith("===") or "→" in l or "Jobs" in l)[:16])
t.hold(5.0)

# ------------------------------------------------------------------ 8. gl_triage.py
img, d = base("Outil 2 : gl_triage.py (lecture seule)", "8/10")
sections = [("0", "authentification", "glab auth status, jeton jamais affiché"),
            ("1", "derniers pipelines", "statut, source (push, MR, api…), ref, commit"),
            ("2", "jobs", "statut, failure_reason, tags ; « ZÉRO job » si la config est refusée"),
            ("3", "fin des logs en échec", "nettoyée (couleurs, horodatage) et secrets MASQUÉS"),
            ("4", "jobs en attente", "pending / manual avec les tags exigés"),
            ("5", "CI Lint", "sur le COMMIT du pipeline, en dry_run : rien n'est créé")]
for i, (n_, t_, x_) in enumerate(sections):
    y = 110 + i * 58
    d.ellipse((60, y, 104, y + 44), fill=ORANGE)
    d.text((76, y + 9), n_, font=S20B, fill=BG)
    d.text((124, y + 3), t_, font=S20B, fill=WHITE)
    d.text((124, y + 27), x_, font=S16, fill=DIM)
d.rounded_rectangle((760, 140, 1220, 420), 12, fill=PANEL, outline=YELLOW, width=2)
d.text((780, 160), "Uniquement des GET sur l'API.", font=S20B, fill=YELLOW)
for j, l in enumerate(["retry, run, cancel, variable,", "réglage, git push :", "PROPOSÉS avec leur effet,",
                       "puis faits seulement après", "l'accord de l'utilisateur."]):
    d.text((780, 205 + j * 34), l, font=S18, fill=FG)
montrer(img, "En mode assisté, une seule commande donne une photo complète du pipeline, sans rien modifier.", 6.5,
        "8/10")

# ------------------------------------------------------------------ 9. réponse + garde-fous
img, d = base("La réponse, et les garde-fous", "9/10")
d.rounded_rectangle((40, 100, 640, 480), 12, fill=PANEL)
rep = [("## Diagnostic : <une phrase>", WHITE), ("Où ça s'arrête : création | runner |", ORANGE),
       ("                exécution | effet", ORANGE), ("Preuve : <ligne exacte de lint ou de log>", FG),
       ("Cause  : <le mécanisme GitLab en jeu>", FG), ("### Correctif   → diff minimal", GREEN),
       ("### Vérifier    → quoi lancer, quoi voir", GREEN), ("### Pour éviter que ça revienne", BLUE)]
for j, (l, c_) in enumerate(rep):
    d.text((64, 125 + j * 42), l, font=MONO_B, fill=c_)
boite(d, (680, 100, 1240, 480), "Jamais proposé comme correctif", [
    "cacher l'échec : allow_failure, || true, retry sur script_failure",
    "ouvrir un accès : déprotéger, privileged, docker.sock",
    "exposer un secret : CI_DEBUG_TRACE, set -x, curl -v",
    "un secret qui a fuité : on le RÉVOQUE, le masquer ne suffit pas",
    "conseiller un outil retiré : gitlab-runner exec, CI_JOB_JWT"], RED, f_txt=S18, interligne=27)
montrer(img, "Une réponse lisible en 10 secondes, et des refus explicites : on corrige la cause, pas le symptôme.", 7.0,
        "9/10")

# ------------------------------------------------------------------ 10. preuves
img, d = base("Comment on sait qu'il marche", "10/10")
chiffres = [("28/28", "vérifications de non-régression"), ("135/135", "règles déclenchées par un cas de test"),
            ("0", "erreur bloquante inventée sur les 19 solutions du cours"),
            ("38", "branches de labs analysées"), ("4/4", "étapes de la chaîne testées en vrai sur gitlab.com")]
for i, (n_, t_) in enumerate(chiffres):
    y = 110 + i * 70
    d.text((80, y), n_, font=TITLE, fill=GREEN)
    d.text((330, y + 16), t_, font=SUB, fill=FG)
d.text((80, 470), "Les tests ont aussi révélé 5 pannes du cours non détectées : 4 règles ajoutées, 1 élargie.", font=S18,
       fill=DIM)
montrer(img, "Testé hors ligne, sur les labs du cours, puis en conditions réelles sur un projet gitlab.com.", 6.5,
        "10/10")

card([("En résumé", SANS_B, ORANGE, 180),
      ("Situer l'arrêt → prouver la cause → corriger la source → vérifier", SUB, WHITE, 240),
      ("Lecture seule par défaut · chaque action modifiante est demandée", SUB, WHITE, 290),
      ("Démos réelles : lab 18 (pipeline refusé) et lab 11 (job bloqué)", SANS, DIM, 370),
      ("github.com/taibi1995/ai-devops-skills", MONO_B, DIM, 420)], 5.0)

terminer(OUT)
