#!/usr/bin/env python3
"""Monte la vidéo de démo du skill gitlab-ci-debug sur un VRAI projet gitlab.com (lab 18 du cours
pipeline-craft de Stéphane Robert). Les captures GitLab viennent de Chrome (Claude in Chrome) pendant
l'exécution réelle, et les sorties terminal sont celles des scripts du skill, enregistrées pendant le diagnostic.
Les longues sorties sont abrégées (signalé à l'écran).

Usage : python make_video_gitlab.py <dossier-captures> sortie.mp4   (Pillow + imageio-ffmpeg)
  <dossier-captures> contient img/*.jpg, 01-triage.txt, 02-check.txt, 03-diff.txt, 04-check-apres.txt
"""
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SRC = Path(sys.argv[1])
OUT = sys.argv[2] if len(sys.argv) > 2 else "demo-gitlab-ci-debug.mp4"

W, H, FPS = 1280, 720, 24
DJ = "/usr/share/fonts/truetype/dejavu/"
MONO = ImageFont.truetype(DJ + "DejaVuSansMono.ttf", 15)
MONO_B = ImageFont.truetype(DJ + "DejaVuSansMono-Bold.ttf", 15)
SANS = ImageFont.truetype(DJ + "DejaVuSans.ttf", 22)
SANS_B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 23)
TITLE = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 46)
SUB = ImageFont.truetype(DJ + "DejaVuSans.ttf", 26)
BIG = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 34)

BG = (13, 17, 23); TERM = (22, 27, 34); BAR = (33, 38, 45)
FG = (201, 209, 217); DIM = (125, 133, 144); GREEN = (63, 185, 80); RED = (248, 81, 73)
BLUE = (88, 166, 255); ORANGE = (252, 109, 38); YELLOW = (210, 153, 34); WHITE = (240, 246, 252)

LH = 20
TX, TY = 36, 84
TBOTTOM = 600
COLS = 124
MAXL = (TBOTTOM - TY) // LH

ff = subprocess.Popen(
    [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
     "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
     "-preset", "medium", "-movflags", "+faststart", OUT], stdin=subprocess.PIPE)
last = [Image.new("RGB", (W, H), BG)]


def emit(img, seconds):
    raw = img.tobytes()
    for _ in range(max(1, int(seconds * FPS))):
        ff.stdin.write(raw)
    last[0] = img


def fade_to(img, n=8):
    a = last[0]
    for i in range(n):
        emit(Image.blend(a, img, (i + 1) / n), 1 / FPS)


def centered(d, y, text, font, color):
    d.text(((W - d.textlength(text, font=font)) / 2, y), text, font=font, fill=color)


def wrap_px(d, text, font, width):
    rows, cur = [], ""
    for w_ in text.split():
        if d.textlength((cur + " " + w_).strip(), font=font) > width:
            rows.append(cur); cur = w_
        else:
            cur = (cur + " " + w_).strip()
    return rows + [cur]


def caption_bar(img, text, color=WHITE, step=""):
    d = ImageDraw.Draw(img)
    d.rectangle((0, TBOTTOM + 30, W, H), fill=BG)
    d.rectangle((40, TBOTTOM + 44, 46, H - 22), fill=ORANGE)
    for i, r in enumerate(wrap_px(d, text, SANS_B, W - 150)[:2]):
        d.text((64, TBOTTOM + 42 + i * 31), r, font=SANS_B, fill=color)
    if step:
        d.text((W - 40 - d.textlength(step, font=MONO_B), H - 30), step, font=MONO_B, fill=DIM)
    return img


def card(lines, seconds):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for text, font, color, y in lines:
        centered(d, y, text, font, color)
    fade_to(img)
    emit(img, seconds)


# ------------------------------------------------------------------ captures GitLab (Chrome)
def shot(name, crop, caption, seconds, step="", highlight=None, cap_color=WHITE, label="gitlab.com — capture réelle"):
    """Affiche une capture de Chrome recadrée (crop = boîte dans l'image source) au-dessus de la légende."""
    src = Image.open(SRC / "img" / name).convert("RGB")
    box_h = TBOTTOM + 14 - 20
    if isinstance(crop[0], tuple):      # plusieurs bandes empilées (on saute les zones inutiles)
        bandes = [src.crop(c) for c in crop]
        part = Image.new("RGB", (max(b.width for b in bandes), sum(b.height for b in bandes) + 6 * (len(bandes) - 1)), BAR)
        y_ = 0
        for b in bandes:
            part.paste(b, (0, y_)); y_ += b.height + 6
        crop, highlight = (0, 0), None
    else:
        part = src.crop(crop)
    scale = min((W - 40) / part.width, (box_h - 34) / part.height)
    part = part.resize((int(part.width * scale), int(part.height * scale)), Image.LANCZOS)
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((20, 20, W - 20, TBOTTOM + 14), 12, fill=BAR)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse((38 + i * 22, 30, 50 + i * 22, 42), fill=c)
    d.text((120, 28), label, font=MONO, fill=DIM)
    x0 = (W - part.width) // 2
    y0 = 54 + (box_h - 34 - part.height) // 2
    img.paste(part, (x0, y0))
    if highlight:
        hx0, hy0, hx1, hy1 = highlight
        f = lambda x, y: (x0 + (x - crop[0]) * scale, y0 + (y - crop[1]) * scale)
        a, b = f(hx0, hy0), f(hx1, hy1)
        for k in range(3):
            d.rounded_rectangle((a[0] - 4 - k, a[1] - 4 - k, b[0] + 4 + k, b[1] + 4 + k), 8, outline=ORANGE)
    caption_bar(img, caption, cap_color, step)
    fade_to(img)
    emit(img, seconds)


# ------------------------------------------------------------------ terminal
class Term:
    def __init__(self, title):
        self.lines, self.title, self.step, self.caption, self.cap_color = [], title, "", "", WHITE

    def wrap(self, text, color, bold=False, indent="    "):
        out = []
        for raw in text.split("\n"):
            while len(raw) > COLS:
                out.append([(raw[:COLS], color, bold)])
                raw = indent + raw[COLS:]
            out.append([(raw, color, bold)])
        return out

    def add(self, text, color=FG, bold=False):
        self.lines += self.wrap(text, color, bold)

    def render(self, extra=None):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((20, 20, W - 20, TBOTTOM + 14), 12, fill=TERM)
        d.rounded_rectangle((20, 20, W - 20, 56), 12, fill=BAR)
        d.rectangle((20, 46, W - 20, 56), fill=BAR)
        for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            d.ellipse((38 + i * 22, 30, 50 + i * 22, 42), fill=c)
        d.text((120, 28), self.title, font=MONO, fill=DIM)
        y = TY
        for segs in (self.lines + (extra or []))[-MAXL:]:
            x = TX
            for text, color, bold in segs:
                f = MONO_B if bold else MONO
                d.text((x, y), text, font=f, fill=color)
                x += d.textlength(text, font=f)
            y += LH
        if self.caption:
            caption_bar(img, self.caption, self.cap_color, self.step)
        return img

    def hold(self, s):
        emit(self.render(), s)

    def type(self, prefix, text, color=WHITE, cps=120, prefix_color=ORANGE):
        step = max(1, int(cps / FPS))
        i = 0
        while i < len(text):
            i = min(len(text), i + step)
            w = self.wrap(prefix + text[:i], color)
            w[0] = [(prefix, prefix_color, True), (w[0][0][0][len(prefix):], color, False)]
            emit(self.render(w), 1 / FPS)
        w = self.wrap(prefix + text, color)
        w[0] = [(prefix, prefix_color, True), (w[0][0][0][len(prefix):], color, False)]
        self.lines += w

    def output(self, lines, per_line=0.04):
        for raw, color in lines:
            self.add("  " + raw, color)
            emit(self.render(), per_line)


def couleur(l):
    if "ERREUR" in l or "valid = False" in l or l.startswith("-") and not l.startswith("---"):
        return RED
    if "ATTENTION" in l:
        return YELLOW
    if l.startswith("+") and not l.startswith("+++"):
        return GREEN
    if l.startswith("===") or l.startswith("@@"):
        return BLUE
    if "ZÉRO job" in l or "→" in l:
        return WHITE
    return DIM


def lire(nom, garder=None, max_l=None):
    lignes = (SRC / nom).read_text().rstrip("\n").split("\n")
    if garder:
        lignes = [l for l in lignes if garder(l)]
    if max_l and len(lignes) > max_l:
        lignes = lignes[:max_l] + [f"… ({len(lignes) - max_l} lignes abrégées)"]
    return [(l, couleur(l)) for l in lignes]


# =================================================================== SCÉNARIO
card([("AI DevOps Skills", TITLE, WHITE, 205),
      ("gitlab-ci-debug", BIG, ORANGE, 275),
      ("Claude répare un vrai pipeline GitLab CI cassé, avec la méthode du skill", SUB, FG, 340),
      ("Projet réel sur gitlab.com · lab 18 du cours GitLab CI de Stéphane Robert (pipeline-craft)", SANS, DIM, 400),
      ("Aucune scène simulée : captures Chrome et sorties des scripts du skill", SANS, DIM, 440)], 3.6)

card([("Le problème", SANS_B, ORANGE, 200),
      ("On pousse la branche starter/lab-18.", SUB, WHITE, 260),
      ("Le pipeline est rouge… mais il n'y a AUCUN job, donc aucun log à lire.", SUB, WHITE, 305),
      ("Relancer ne sert à rien : il échouera pareil.", SUB, WHITE, 350)], 3.6)

shot("liste-apres.jpg", (340, 296, 1380, 390),
     "Build › Pipelines : le pipeline #3197019688 est « Failed », sans aucune étape affichée.", 4.0, "1/9",
     highlight=(345, 300, 1375, 385))
shot("erreur.jpg", (197, 40, 1535, 330),
     "GitLab refuse le pipeline à la création : 0 job. Seul le message de configuration nomme la cause.", 5.0,
     "2/9", highlight=(207, 228, 1512, 316))

t = Term("claude  —  projet younes-group/pipeline-craft  —  skill gitlab-ci-debug")
t.step, t.caption = "3/9", "L'utilisateur donne le symptôme, pas la cause."
t.hold(0.5)
t.type("> ", "le pipeline 3197019688 sur starter/lab-18 est rouge sans aucun job, trouve pourquoi et répare "
             "(demande-moi avant de pousser)", cps=110)
t.add("")
t.add("● Skill(gitlab-ci-debug)", GREEN, True)
t.output([("Launching skill: gitlab-ci-debug", GREEN)])
t.caption = "Règle d'or du skill : d'abord situer où la chaîne s'arrête (création → runner → exécution → effet)."
t.hold(3.2)

t.step = "4/9"
t.caption = "Mode assisté, LECTURE SEULE : triage via l'API GitLab (glab api en GET uniquement)."
t.add("")
t.type("● Bash ", "python3 gl_triage.py -R younes-group3663037/pipeline-craft 3197019688", FG, prefix_color=GREEN)
t.output(lire("01-triage.txt", lambda l: l.strip() and "gitlab.com" not in l and "Authentification" not in l))
t.hold(2.0)
t.caption = "Preuve : « ZÉRO job » + CI Lint → chosen stage orchestrate does not exist. Arrêt à l'étape 1 : création."
t.cap_color = ORANGE
t.hold(4.5)

t = Term("claude  —  projet younes-group/pipeline-craft  —  skill gitlab-ci-debug")
t.step, t.cap_color = "5/9", WHITE
t.caption = "Vérification hors ligne du dépôt (106 règles, lit aussi les includes locaux ci/*.yml)."
t.type("● Bash ", "python3 check_gitlab_ci.py .gitlab-ci.yml --sans-info", FG, prefix_color=GREEN)
t.output(lire("02-check.txt", lambda l: l.startswith("[") or l.startswith("===") or "→" in l or "Jobs" in l
              or l.startswith("exit")))
t.hold(2.0)
t.caption = "Cause trouvée dans ci/orchestration.yml (L2, L15) + 3 risques de fiabilité sur les déploiements."
t.cap_color = ORANGE
t.hold(4.5)

diag = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(diag)
d.rounded_rectangle((60, 50, W - 60, 600), 14, fill=TERM)
d.text((90, 75), "## Diagnostic : le stage « orchestrate » n'est pas déclaré", font=BIG, fill=WHITE)
rows = [("Où ça s'arrête", "1. création du pipeline (rouge, 0 job, aucun log)"),
        ("Preuve", "CI Lint : chosen stage orchestrate does not exist; available stages are"),
        ("", ".pre, lint, test, build, deploy, .post"),
        ("Cause", "ci/orchestration.yml utilise stage: orchestrate (jobs generate-child-pipeline"),
        ("", "et run-child-pipeline), absent de stages: → GitLab refuse TOUTE la config."),
        ("Correctif", "+ orchestrate entre test et build ; strategy: mirror"),
        ("", "(enfant rouge = parent rouge)"),
        ("Fiabilité", "deploy : resource_group + interruptible: false ; retry seulement sur"),
        ("", "runner_system_failure (jamais script_failure) ; timeout sur chaque job"),
        ("Interdit", "allow_failure, || true, relance à l'aveugle, valeur retry dépréciée")]
y = 150
for k, v in rows:
    d.text((95, y), k, font=SANS_B, fill=ORANGE)
    d.text((330, y), v, font=SANS, fill=FG)
    y += 42
caption_bar(diag, "Le diagnostic, au format du skill : où, preuve, cause, correctif minimal.", WHITE, "6/9")
fade_to(diag)
emit(diag, 7.0)

t = Term("claude  —  projet younes-group/pipeline-craft  —  skill gitlab-ci-debug")
t.step = "7/9"
t.caption = "Le correctif, fichier par fichier (git diff)."
t.type("● Bash ", "git diff", FG, prefix_color=GREEN)
t.output(lire("03-diff.txt", lambda l: not l.startswith("index") and not l.startswith("diff --git")), per_line=0.07)
t.hold(3.0)
t.add("")
t.caption = "Revérification : plus aucune erreur bloquante (reste dind, acceptable sur les runners jetables gitlab.com)."
t.type("● Bash ", "python3 check_gitlab_ci.py .gitlab-ci.yml --sans-info ; echo exit=$?", FG, prefix_color=GREEN)
t.output(lire("04-check-apres.txt", lambda l: l.startswith("[") or "Jobs" in l) + [("exit=0", GREEN)])
t.hold(3.0)
t.add("")
t.caption = "Push autorisé par l'utilisateur, sur la branche du lab uniquement (main n'est pas touchée)."
t.type("● Bash ", "git commit -am \"ci: déclarer le stage orchestrate, strategy mirror, fiabiliser build et deploy\""
                  " && git push origin starter/lab-18", FG, prefix_color=GREEN)
t.output([("4aea8c7..65a1bc4  starter/lab-18 -> starter/lab-18", GREEN)])
t.hold(3.0)

shot("running.jpg", (197, 40, 1535, 330),
     "Nouveau pipeline #3197035134 : il est créé et tourne, avec 8 jobs.", 3.2, "8/9")
shot("graphe.jpg", ((200, 72, 700, 110), (215, 330, 1440, 478)),
     "Pipeline vert : lint → test (matrice ×4) → orchestrate → build, et le pipeline enfant (downstream) vert.",
     5.5, "8/9")
shot("jobs.jpg", (207, 280, 1512, 733),
     "Les jobs, tous « Passed » — y compris le nouveau stage orchestrate et la couverture des tests.", 4.5, "8/9")
shot("log.jpg", (207, 100, 1250, 690),
     "Log réel de generate-child-pipeline : il génère le YAML du pipeline enfant, publié en artefact.", 4.5,
     "8/9", highlight=(330, 508, 900, 632))
shot("enfant.jpg", ((197, 40, 900, 210), (207, 285, 900, 380)),
     "Le pipeline enfant #3197040173 (child-smoke) est vert, et son statut remonte au parent (strategy: mirror).",
     4.5, "8/9")
shot("liste-apres.jpg", (340, 160, 1380, 390),
     "Avant / après sur la même branche : rouge 0 job → vert, 8 jobs + 1 pipeline enfant.", 4.5, "9/9",
     highlight=(345, 200, 1375, 290))

card([("Résultat", SANS_B, ORANGE, 170),
      ("Panne réelle localisée à la bonne étape (création), prouvée par CI Lint", SUB, WHITE, 230),
      ("Cause trouvée hors ligne par le skill, dans le bon fichier et à la bonne ligne", SUB, WHITE, 275),
      ("Correctif minimal + fiabilité du cours, sans rien affaiblir", SUB, WHITE, 320),
      ("Pipeline vert vérifié sur gitlab.com, pipeline enfant compris", SUB, WHITE, 365),
      ("Lecture seule par défaut · chaque push demandé à l'utilisateur", SANS, DIM, 440),
      ("github.com/taibi1995/ai-devops-skills", MONO_B, DIM, 490)], 5.5)

ff.stdin.close()
ff.wait()
print("vidéo :", OUT)
