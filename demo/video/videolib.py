#!/usr/bin/env python3
"""Outils communs de montage des vidéos de démo du skill gitlab-ci-debug (Pillow + imageio-ffmpeg) :
cartes titre, captures Chrome recadrées avec légende, terminal animé qui rejoue des sorties réelles.
"""

import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SRC = Path(".")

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

ff = None
last = [Image.new("RGB", (W, H), BG)]


def demarrer(src, out):
    """Ouvre l'encodeur ffmpeg ; src = dossier des captures (img/*.jpg + sorties texte)."""
    global ff, SRC
    SRC = Path(src)
    ff = subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
         "-preset", "medium", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)


def terminer(out):
    ff.stdin.close()
    ff.wait()
    print("vidéo :", out)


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


