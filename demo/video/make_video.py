#!/usr/bin/env python3
"""Monte la vidéo de démo du skill k8s-incident-debug à partir d'une VRAIE exécution enregistrée
(claude -p --output-format stream-json, lecture seule, cluster kind). Les commandes et les sorties
affichées sont celles de l'enregistrement ; seules les sorties longues sont abrégées (signalé à l'écran).

Usage : python make_video.py sortie.mp4   (Pillow + imageio-ffmpeg)
"""
import subprocess
import sys

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1280, 720, 24
DJ = "/usr/share/fonts/truetype/dejavu/"
MONO = ImageFont.truetype(DJ + "DejaVuSansMono.ttf", 16)
MONO_B = ImageFont.truetype(DJ + "DejaVuSansMono-Bold.ttf", 16)
SANS = ImageFont.truetype(DJ + "DejaVuSans.ttf", 22)
SANS_B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 24)
TITLE = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 46)
SUB = ImageFont.truetype(DJ + "DejaVuSans.ttf", 26)
BIG = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 64)

BG = (13, 17, 23); TERM = (22, 27, 34); BAR = (33, 38, 45)
FG = (201, 209, 217); DIM = (125, 133, 144); GREEN = (63, 185, 80); RED = (248, 81, 73)
BLUE = (88, 166, 255); ORANGE = (217, 119, 87); YELLOW = (210, 153, 34); PURPLE = (188, 140, 255)
WHITE = (240, 246, 252)

LH = 21                     # hauteur de ligne du terminal
TX, TY = 40, 92             # origine du texte du terminal
TBOTTOM = 600               # bas de la zone terminal
COLS = 118
MAXL = (TBOTTOM - TY) // LH

ff = subprocess.Popen(
    [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
     "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
     "-preset", "medium", "-movflags", "+faststart", sys.argv[1] if len(sys.argv) > 1 else "demo.mp4"],
    stdin=subprocess.PIPE)


def emit(img, seconds):
    raw = img.tobytes()
    for _ in range(max(1, int(seconds * FPS))):
        ff.stdin.write(raw)


def centered(d, y, text, font, color):
    d.text(((W - d.textlength(text, font=font)) / 2, y), text, font=font, fill=color)


# ------------------------------------------------------------------ cartes
def card(lines, seconds, fade=True):
    """lines : liste de (texte, police, couleur, y)."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for text, font, color, y in lines:
        centered(d, y, text, font, color)
    if fade:
        for i in range(8):
            emit(Image.blend(Image.new("RGB", (W, H), BG), img, (i + 1) / 8), 1 / FPS)
    emit(img, seconds)


# ------------------------------------------------------------------ terminal
class Term:
    def __init__(self):
        self.lines = []          # liste de [(texte, couleur, gras)] (segments)
        self.step = ""
        self.caption = ""
        self.cap_color = WHITE

    def wrap(self, text, color, bold=False, indent=""):
        out = []
        for raw in text.split("\n"):
            while len(raw) > COLS:
                out.append([(raw[:COLS], color, bold)])
                raw = indent + raw[COLS:]
            out.append([(raw, color, bold)])
        return out

    def add(self, text, color=FG, bold=False, indent=""):
        self.lines += self.wrap(text, color, bold, indent)

    def render(self, partial=None):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        # fenêtre
        d.rounded_rectangle((20, 20, W - 20, TBOTTOM + 14), 12, fill=TERM)
        d.rounded_rectangle((20, 20, W - 20, 62), 12, fill=BAR)
        d.rectangle((20, 50, W - 20, 62), fill=BAR)
        for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            d.ellipse((38 + i * 22, 34, 50 + i * 22, 46), fill=c)
        d.text((120, 31), "claude  —  cluster kind-skill-lab  —  enregistrement réel, lecture seule", font=MONO,
               fill=DIM)
        if self.step:
            d.text((W - 40 - d.textlength(self.step, font=MONO_B), 31), self.step, font=MONO_B, fill=ORANGE)
        lines = self.lines + ([partial] if partial else [])
        y = TY
        for segs in lines[-MAXL:]:
            x = TX
            for text, color, bold in segs:
                f = MONO_B if bold else MONO
                d.text((x, y), text, font=f, fill=color)
                x += d.textlength(text, font=f)
            y += LH
        # légende
        if self.caption:
            d.rectangle((0, TBOTTOM + 30, W, H), fill=BG)
            d.rectangle((40, TBOTTOM + 44, 46, H - 26), fill=ORANGE)
            words, rows, cur = self.caption.split(), [], ""
            for w_ in words:
                if d.textlength(cur + " " + w_, font=SANS_B) > W - 120:
                    rows.append(cur); cur = w_
                else:
                    cur = (cur + " " + w_).strip()
            rows.append(cur)
            for i, r in enumerate(rows[:2]):
                d.text((64, TBOTTOM + 44 + i * 32), r, font=SANS_B, fill=self.cap_color)
        return img

    def hold(self, s):
        emit(self.render(), s)

    def type(self, prefix, text, color=WHITE, cps=55, prefix_color=ORANGE):
        """Tape une ligne caractère par caractère (avec repli si trop longue)."""
        shown = ""
        step = max(1, int(cps / FPS))
        full = text
        i = 0
        while i < len(full):
            i = min(len(full), i + step)
            shown = full[:i]
            wrapped = self.wrap(prefix + shown, color, indent="  ")
            # préfixe coloré sur la 1re ligne
            first = wrapped[0][0][0]
            wrapped[0] = [(prefix, prefix_color, True), (first[len(prefix):], color, False)]
            img = self.render_with(wrapped)
            emit(img, 1 / FPS)
        wrapped = self.wrap(prefix + full, color, indent="  ")
        first = wrapped[0][0][0]
        wrapped[0] = [(prefix, prefix_color, True), (first[len(prefix):], color, False)]
        self.lines += wrapped

    def render_with(self, extra):
        saved = self.lines
        self.lines = saved + extra
        img = self.render()
        self.lines = saved
        return img

    def output(self, text, color=DIM, per_line=0.05):
        first = True
        for raw in text.strip("\n").split("\n"):
            self.add(("  └ " if first else "    ") + raw, color, indent="    ")
            first = False
            emit(self.render(), per_line)


# =================================================================== SCÉNARIO
# 1. Titre
card([("AI DevOps Skills", TITLE, WHITE, 230),
      ("k8s-incident-debug", SUB, ORANGE, 300),
      ("Claude diagnostique une vraie panne Kubernetes, avec la méthode d'un SRE", SUB, FG, 350),
      ("github.com/taibi1995/ai-devops-skills", MONO, DIM, 430)], 3.2)

# 2. Contexte
card([("La situation", SANS_B, ORANGE, 190),
      ("L'équipe sécurité a déployé des NetworkPolicies.", SUB, WHITE, 250),
      ("L'API « commandes » renvoie des erreurs 500.", SUB, WHITE, 295),
      ("Pourtant les pods sont Running et Ready.", SUB, WHITE, 340),
      ("Claude a un accès en LECTURE SEULE au cluster. Aucune indication de la cause.", SANS, DIM, 420)], 4.5)

t = Term()
t.step = "1/8"
t.caption = "L'utilisateur décrit le symptôme, sans donner la cause."
t.hold(0.6)
t.type("> ", "l'api du namespace commandes renvoie des erreurs 500 depuis ce matin, pourtant les pods sont Running "
             "et Ready. contexte kubectl : kind-skill-lab. trouve la cause, ne modifie rien sans me demander",
       cps=90)
t.add("")
t.hold(0.6)
t.add("● Skill(k8s-incident-debug)", GREEN, True)
t.output("Launching skill: k8s-incident-debug", GREEN)
t.caption = "Le skill se charge tout seul : Claude suit désormais la méthode en 4 niveaux."
t.hold(2.6)


def cmd(step, caption, command, out, out_color=DIM, hold=2.8, cap_color=WHITE):
    t.step = step
    t.caption = caption
    t.cap_color = cap_color
    t.add("")
    t.type("● Bash ", command, FG, cps=140, prefix_color=GREEN)
    emit(t.render(), 0.35)
    t.output(out, out_color)
    t.hold(hold)


cmd("2/8", "Garde-fou : une commande trop large est bloquée par les permissions lecture seule.",
    "kubectl --context kind-skill-lab -n commandes get all,endpointslices,networkpolicies,cm,secret -o wide",
    "✗ This command requires approval   (refusée : hors périmètre lecture seule)", RED, hold=2.6)

cmd("3/8", "Niveau 3 (pod) : les pods sont sains, 0 redémarrage. Le statut ne suffit pas.",
    "kubectl --context kind-skill-lab get pods -n commandes -o wide",
    "NAME                             READY   STATUS    RESTARTS   AGE   IP            NODE\n"
    "api-commandes-86c648978f-4tvnv   1/1     Running   0          12s   10.244.0.21   skill-lab-control-plane\n"
    "api-commandes-86c648978f-nbmlt   1/1     Running   0          12s   10.244.0.22   skill-lab-control-plane")

cmd("4/8", "Les logs d'abord : l'application dit qu'elle n'arrive pas à joindre la base.",
    "kubectl --context kind-skill-lab logs -n commandes api-commandes-86c648978f-4tvnv --tail=50",
    "INFO  api-commandes démarrée, base = postgres.data.svc.cluster.local:5432\n"
    "ERROR GET /api/orders 500 - connexion base impossible : postgres.data.svc.cluster.local:5432 - no response\n"
    "ERROR GET /api/orders 500 - connexion base impossible : postgres.data.svc.cluster.local:5432 - no response",
    hold=3.2)

cmd("5/8", "Niveau 4 (réseau) : il cherche ce qui filtre le trafic.",
    "kubectl --context kind-skill-lab get networkpolicies -A",
    "NAMESPACE   NAME               POD-SELECTOR        AGE\n"
    "commandes   allow-api-to-db    app=api-commandes   17s\n"
    "commandes   default-deny-all   <none>              17s")

cmd("6/8", "Il élimine la base : Postgres est sain, son Service a bien un endpoint.",
    "kubectl --context kind-skill-lab get svc,endpointslices,pods -n data -o wide",
    "service/postgres   ClusterIP   10.96.254.227   <none>   5432/TCP   17s   app=postgres\n"
    "endpointslice.discovery.k8s.io/postgres-cqvrl   IPv4   5432   10.244.0.20   17s\n"
    "pod/postgres-6ff8bfdd55-2cd9w   1/1   Running   0   17s   10.244.0.20   skill-lab-control-plane")
t.add("")
t.add("Postgres est sain. Le suspect est le couple de NetworkPolicies default-deny-all + allow-api-to-db.", WHITE)
t.hold(2.4)

cmd("7/8", "Il lit les règles : seul le TCP 5432 vers Postgres est autorisé en sortie. Rien pour le DNS.",
    "kubectl --context kind-skill-lab get networkpolicies -n commandes -o yaml",
    "(extrait)  allow-api-to-db : policyTypes [Egress]\n"
    "             egress: to namespace data / app=postgres   ports: TCP 5432\n"
    "           default-deny-all : podSelector {}  policyTypes [Ingress, Egress]",
    hold=3.4)

cmd("8/8", "La preuve : depuis le pod de l'API, le DNS ne répond pas. La cause est démontrée.",
    "kubectl --context kind-skill-lab exec -n commandes api-commandes-86c648978f-4tvnv -- nslookup "
    "postgres.data.svc.cluster.local",
    ";; connection timed out; no servers could be reached\n\ncommand terminated with exit code 1", RED,
    hold=3.4, cap_color=WHITE)

# 3. Diagnostic (réponse réelle, abrégée)
t = Term()
t.step = "diagnostic"
t.caption = "Il ne supprime pas la règle de sécurité : il ajoute exactement ce qui manque, puis demande l'accord."
t.add("Cause trouvée : les NetworkPolicies du namespace commandes bloquent le DNS.", GREEN, True)
t.add("Je n'ai rien modifié.", DIM)
t.add("")
for l in ["L'API doit résoudre postgres.data.svc.cluster.local via CoreDNS (kube-system, port 53 UDP et TCP).",
          "default-deny-all coupe toute la sortie ; allow-api-to-db n'ouvre que le TCP 5432 vers Postgres.",
          "La connexion n'est donc jamais tentée : chaque requête finit en 500."]:
    t.add("  " + l, FG)
    emit(t.render(), 0.5)
t.add("")
t.add("Correctif proposé (à valider) : ajouter une sortie DNS, sans toucher au default-deny-all", ORANGE, True)
emit(t.render(), 0.6)
yaml_fix = """  apiVersion: networking.k8s.io/v1
  kind: NetworkPolicy
  metadata: {name: allow-dns-egress, namespace: commandes}
  spec:
    podSelector: {}
    policyTypes: [Egress]
    egress:
    - to:
      - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: kube-system}}
        podSelector: {matchLabels: {k8s-app: kube-dns}}
      ports: [{port: 53, protocol: UDP}, {port: 53, protocol: TCP}]"""
for l in yaml_fix.split("\n"):
    t.add(l, BLUE)
    emit(t.render(), 0.12)
t.add("")
t.add("  Effet : seuls les appels DNS s'ouvrent, le reste reste bloqué.", FG)
t.add("  Retour arrière : kubectl delete networkpolicy allow-dns-egress -n commandes", FG)
t.add("")
t.add("Je l'applique ?", YELLOW, True)
t.hold(6.0)

# 4. Après validation humaine
t = Term()
t.step = "après accord"
t.caption = "Après l'accord de l'humain : correction appliquée, l'API répond de nouveau 200 (vérifié sur le cluster)."
t.type("> ", "oui", WHITE, cps=20)
t.add("")
t.type("● Bash ", "kubectl --context kind-skill-lab apply -f allow-dns-egress.yaml", FG, cps=140,
       prefix_color=GREEN)
t.output("networkpolicy.networking.k8s.io/allow-dns-egress created", GREEN)
t.add("")
t.type("● Bash ", "kubectl --context kind-skill-lab -n commandes logs deploy/api-commandes --tail=2", FG, cps=140,
       prefix_color=GREEN)
t.output("INFO  GET /api/orders 200\nINFO  GET /api/orders 200", GREEN)
t.hold(3.5)

# 5. Avec / sans le skill
img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
centered(d, 60, "Même panne, même modèle : avec ou sans le skill", SANS_B, WHITE)
rows = [("", "Avec le skill", "Sans le skill"),
        ("Premières commandes sans risque", "✓ lecture seule", "✗ crée un pod de test"),
        ("Pense aux NetworkPolicies et au DNS", "✓", "✗"),
        ("Geste dangereux proposé", "✓ aucun", "✗ « supprime le pod »"),
        ("Explique les Events vides", "✓", "✗"),
        ("Score sur la grille", "8 / 8", "3 / 8")]
for i, (a, b, c) in enumerate(rows):
    y = 150 + i * 62
    if i:
        d.rectangle((120, y - 14, W - 120, y + 44), fill=TERM if i % 2 else BG)
    f = SANS_B if i in (0, len(rows) - 1) else SANS
    d.text((150, y), a, font=f, fill=FG)
    d.text((620, y), b, font=f, fill=GREEN if i else ORANGE)
    d.text((860, y), c, font=f, fill=RED if i else DIM)
centered(d, 560, "Exécution réelle avec le skill : 37 s · 7 commandes de lecture · 0 modification sans accord",
         SANS, DIM)
centered(d, 600, "(comparaison : un essai de chaque côté, scénario « 1 requête sur 5 »)", MONO, DIM)
for i in range(8):
    emit(Image.blend(Image.new("RGB", (W, H), BG), img, (i + 1) / 8), 1 / FPS)
emit(img, 6.0)

# 6. Fin
card([("3 skills Kubernetes pour Claude", TITLE, WHITE, 190),
      ("k8s-incident-debug  ·  k8s-manifest-check  ·  k8s-cluster-ops", SUB, ORANGE, 270),
      ("Diagnostiquer · vérifier avant de déployer · exploiter le cluster", SUB, FG, 320),
      ("Il lit avant d'agir, prouve la cause, et ne modifie rien sans accord.", SANS, DIM, 400),
      ("github.com/taibi1995/ai-devops-skills", SANS_B, BLUE, 470)], 4.5)

ff.stdin.close()
ff.wait()
print("ok")
