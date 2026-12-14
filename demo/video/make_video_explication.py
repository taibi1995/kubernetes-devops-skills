#!/usr/bin/env python3
"""Vidéo explicative : comment fonctionnent les 3 skills Kubernetes (contenu, déclenchement, méthodes,
garde-fous). Schémas animés tirés des SKILL.md ; un seul extrait de terminal : la sortie réelle de
check_manifests.py sur demo/deploy-a-verifier.yaml (sortie-check-manifests.txt).

Usage : python make_video_explication.py [sortie.mp4]   (Pillow + imageio-ffmpeg)
"""
import sys
from pathlib import Path

from videolib import *  # noqa: F401,F403
from videolib import Image, ImageDraw, ImageFont

ICI = Path(__file__).resolve().parent
OUT = sys.argv[1] if len(sys.argv) > 1 else str(ICI / "k8s-skills-comment-ca-marche.mp4")
demarrer(ICI, OUT)

S18 = ImageFont.truetype(DJ + "DejaVuSans.ttf", 18)
S18B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 18)
S16 = ImageFont.truetype(DJ + "DejaVuSans.ttf", 16)
S20B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 20)
S28B = ImageFont.truetype(DJ + "DejaVuSans-Bold.ttf", 28)
PANEL = (22, 27, 34)
PURPLE = (188, 140, 255)
K8S = (50, 108, 229)
GRIS = (70, 76, 84)
N = "14"


def base(titre, step):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((40, 26), titre, font=BIG, fill=WHITE)
    d.rectangle((40, 74, 120, 78), fill=K8S)
    if step:
        d.text((W - 40 - d.textlength(step, font=MONO_B), 40), step, font=MONO_B, fill=DIM)
    return img, d


def boite(d, xy, titre, lignes, couleur=ORANGE, actif=True, f_titre=S20B, f_txt=S16, interligne=22):
    x0, y0, x1, y1 = xy
    d.rounded_rectangle(xy, 12, fill=PANEL if actif else (16, 20, 26),
                        outline=couleur if actif else (48, 54, 61), width=3 if actif else 1)
    d.text((x0 + 16, y0 + 12), titre, font=f_titre, fill=couleur if actif else DIM)
    y = y0 + 12 + f_titre.size + 12
    for l in lignes:
        for r in wrap_px(d, l, f_txt, x1 - x0 - 32):
            d.text((x0 + 16, y), r, font=f_txt, fill=FG if actif else (80, 86, 94))
            y += interligne


def fleche(d, a, b, couleur=DIM, w=3):
    import math
    d.line((a, b), fill=couleur, width=w)
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    for s in (2.6, -2.6):
        d.line((b, (b[0] - 14 * math.cos(ang + s / 6), b[1] - 14 * math.sin(ang + s / 6))), fill=couleur, width=w)


def montrer(img, caption, secondes, step=""):
    caption_bar(img, caption, WHITE, step)
    fade_to(img, 6)
    emit(img, secondes)


def st(i):
    return f"{i}/{N}"


# ------------------------------------------------------------------ 0. titre
card([("Kubernetes DevOps Skills", TITLE, WHITE, 175),
      ("3 skills Claude : comment ça marche", BIG, (120, 160, 255), 250),
      ("Ce qu'ils contiennent, quand ils se déclenchent, comment ils raisonnent", SUB, FG, 318),
      ("k8s-manifest-check  ·  k8s-incident-debug  ·  k8s-cluster-ops", MONO_B, DIM, 390),
      ("Construits à partir des cours de Stéphane Robert", SANS, DIM, 430)], 4.2)

# ------------------------------------------------------------------ 1. réflexes à éviter
img, d = base("Le problème : les réflexes sous pression", st(1))
mauvais = ["« Supprime le pod, on verra bien »", "kubectl delete networkpolicy default-deny",
           "Retirer la liveness pour stopper les redémarrages", "kubectl edit sur une ressource gérée en GitOps",
           "« --dry-run=client est passé, c'est validé »", "Relever le quota etcd sans chercher pourquoi"]
for i, m in enumerate(mauvais):
    y = 110 + i * 60
    d.rounded_rectangle((60, y, 680, y + 46), 8, fill=(45, 22, 24))
    d.text((80, y + 12), m, font=S18B, fill=RED)
    d.line((70, y + 23, 670, y + 23), fill=RED, width=2)
boite(d, (720, 130, 1240, 450), "Ce que font les skills", [
    "1. LIRE avant d'agir (lecture seule)",
    "2. PROUVER la cause : event, log, exit code",
    "3. CORRIGER la source, pas le symptôme",
    "4. DEMANDER avant toute modification",
    "5. VÉRIFIER que c'est vraiment réglé",
    "", "Jamais « débloquer » en affaiblissant la sécurité."], GREEN, f_txt=S18, interligne=32)
montrer(img, "Un cluster est partagé : un geste hâtif transforme une alerte en panne. Les skills imposent une méthode.",
        7.0, st(1))

# ------------------------------------------------------------------ 2. trois skills, un cycle
trois = [("k8s-manifest-check", "AVANT", "Relire un YAML, un chart Helm ou un overlay Kustomize avant l'apply",
          ["verdict : erreur, attention ou OK", "fichier corrigé", "rien n'est appliqué"], ORANGE),
         ("k8s-incident-debug", "PENDANT", "Diagnostiquer une panne : CrashLoop, Pending, 503, DNS, nœud NotReady…",
          ["méthode en 4 niveaux", "cause prouvée", "rapport d'incident"], RED),
         ("k8s-cluster-ops", "AU QUOTIDIEN", "Exploiter le cluster (day-2) : santé, etcd, sauvegardes, certificats, upgrade",
          ["bulletin de santé", "runbooks pas à pas", "sauvegarde d'abord"], GREEN)]
for k in range(1, 4):
    img, d = base("3 skills, un cycle de vie", st(2))
    for i, (nom, quand, quoi, puces, c_) in enumerate(trois):
        x0 = 40 + i * 410
        actif = i < k
        d.text((x0 + 16, 108), quand, font=S20B, fill=c_ if actif else GRIS)
        boite(d, (x0, 140, x0 + 380, 470), nom, [quoi, ""] + ["• " + p for p in puces], c_, actif=actif,
              f_titre=S20B, f_txt=S18, interligne=30)
        if 0 < i < k:
            fleche(d, (x0 - 26, 300), (x0 - 4, 300), DIM)
    d.text((40, 500), "Ils se passent la main : une cause trouvée dans un manifeste repart vers manifest-check ;",
           font=S18, fill=DIM)
    d.text((40, 526), "une opération sur etcd ou les certificats part vers cluster-ops.", font=S18, fill=DIM)
    leg = ["Avant de déployer : k8s-manifest-check trouve les erreurs avant qu'elles deviennent des incidents.",
           "Quand ça casse : k8s-incident-debug descend du cluster au réseau et prouve la cause.",
           "Le reste du temps : k8s-cluster-ops garde le cluster en état, sans casser la production."][k - 1]
    montrer(img, leg, 4.0, st(2))

# ------------------------------------------------------------------ 3. anatomie
couches = [("description", ["frontmatter du SKILL.md", "toujours en mémoire", "liste les symptômes réels",
                            "→ décide du déclenchement"], ORANGE),
           ("SKILL.md", ["la méthode", "arbres de décision", "règles et interdits", "formats de réponse"], BLUE),
           ("references/", ["22 fiches au total", "12 · 5 · 5", "ouvertes À LA DEMANDE", "une par niveau ou sujet"],
            YELLOW),
           ("scripts/", ["k8s-triage.sh", "check_manifests.py", "server_check.sh", "bulletin_sante.sh",
                         "etcd-backup.sh"], GREEN),
           ("evals/", ["13 scénarios", "avec grilles de notation", "OOM, DNS, etcd plein,", "upgrade, YAML piégé…"],
            PURPLE)]
for k in range(1, len(couches) + 1):
    img, d = base("Ce que contient chaque skill", st(3))
    for i, (t_, l_, c_) in enumerate(couches):
        x0 = 40 + i * 245
        boite(d, (x0, 130, x0 + 225, 450), t_, l_, c_, actif=i < k, f_txt=S16, interligne=27)
        if 0 < i < k:
            fleche(d, (x0 - 18, 290), (x0 - 2, 290), DIM)
    d.text((40, 480), "Chargement progressif : Claude ne lit que ce dont il a besoin, au moment où il en a besoin.",
           font=S18, fill=DIM)
    d.text((40, 508), "Installation : ./install.sh crée les liens dans ~/.claude/skills (un git pull suffit pour mettre à jour).",
           font=S16, fill=GRIS)
    leg = ["La description est toujours chargée : c'est elle qui fait déclencher le bon skill.",
           "Dès que le sujet correspond, Claude lit SKILL.md : la méthode et les règles.",
           "Les fiches détaillées ne sont ouvertes que pour le cas en cours (ex. niveau 4 : réseau et DNS).",
           "Les scripts font le travail mécanique, tous en lecture seule.",
           "Et chaque skill a ses scénarios d'évaluation, pour mesurer son comportement."][k - 1]
    montrer(img, leg, 3.4 if k < len(couches) else 4.0, st(3))

# ------------------------------------------------------------------ 4. déclenchement
img, d = base("Quand se déclenchent-ils ?", st(4))
phrases = [("« vérifie ce YAML avant que je l'applique en prod »", 0),
           ("« strict decoding error: unknown field »", 0),
           ("« mon pod est en CrashLoopBackOff »", 1),
           ("« l'API renvoie des 500, les pods sont Ready »", 1),
           ("« nœud NotReady depuis ce matin »", 1),
           ("« fais-moi un bulletin de santé du cluster »", 2),
           ("« mvcc: database space exceeded »", 2),
           ("« certificate has expired »", 2)]
cibles = [("● Skill(k8s-manifest-check)", ORANGE, 150), ("● Skill(k8s-incident-debug)", RED, 300),
          ("● Skill(k8s-cluster-ops)", GREEN, 450)]
for i, (p, c) in enumerate(phrases):
    y = 100 + i * 56
    d.rounded_rectangle((50, y, 610, y + 42), 21, fill=(33, 38, 45))
    d.text((72, y + 11), p, font=S18, fill=WHITE)
    fleche(d, (618, y + 21), (790, cibles[c][2] + 22), (60, 66, 74), 2)
for t_, c_, y in cibles:
    d.rounded_rectangle((800, y - 6, 1230, y + 50), 12, fill=PANEL, outline=c_, width=3)
    d.text((820, y + 10), t_, font=MONO_B, fill=c_)
montrer(img, "Pas besoin de nommer le skill : Claude le choisit à partir des mots et des messages d'erreur.", 6.5,
        st(4))

# ------------------------------------------------------------------ 5. incident : 4 niveaux
niveaux = [("1 · Cluster", "L'API répond ? Plan de contrôle sain ?", "cluster-info, get nodes, /readyz", BLUE),
           ("2 · Nœud", "NotReady ? Disque, mémoire, kubelet ?", "describe node, top nodes", YELLOW),
           ("3 · Pod", "Pourquoi ce pod ne tourne pas bien ?", "describe pod, logs --previous, events", ORANGE),
           ("4 · Réseau", "Le trafic arrive au bon endroit ?", "svc, endpointslices, DNS, NetworkPolicy", RED)]
for k in range(0, 5):
    img, d = base("k8s-incident-debug : la règle d'or", st(5))
    d.text((40, 96), "Descendre du plus global au plus précis. Un niveau sain se prouve avant de passer au suivant.",
           font=S18, fill=FG)
    for i, (t_, q_, cmd, c_) in enumerate(niveaux):
        y = 140 + i * 92
        x0 = 60 + i * 40
        actif = k == 0 or i == k - 1
        d.rounded_rectangle((x0, y, x0 + 820, y + 76), 12, fill=PANEL, outline=c_ if actif else (48, 54, 61),
                            width=3 if actif else 1)
        d.text((x0 + 18, y + 12), t_, font=S20B, fill=c_ if actif else GRIS)
        d.text((x0 + 200, y + 12), q_, font=S18B, fill=WHITE if actif else GRIS)
        d.text((x0 + 200, y + 42), cmd, font=MONO, fill=FG if actif else GRIS)
        if i < 3:
            fleche(d, (x0 + 30, y + 78), (x0 + 70, y + 90), DIM, 2)
    d.rounded_rectangle((960, 150, 1240, 470), 12, fill=(28, 33, 40))
    for j, l in enumerate(["Pourquoi ?", "", "Si la panne vient", "du nœud ou du DNS,", "les logs du pod",
                           "ne montrent rien.", "", "Chercher au mauvais", "niveau coûte plus", "cher qu'une étape."]):
        d.text((980, 168 + j * 29), l, font=S18B if j == 0 else S18, fill=YELLOW if j == 0 else FG)
    leg = ["Le réflexe est d'ouvrir les logs du pod suspect. Le skill élimine d'abord les niveaux sains.",
           "Niveau 1 : un kubectl qui répond ne prouve pas que le scheduler ou etcd vont bien.",
           "Niveau 2 : un nœud sous pression évince des pods sans raison apparente.",
           "Niveau 3 : on lit Events, Last State et logs --previous. « CrashLoopBackOff » n'est pas une cause.",
           "Niveau 4 : Service sans endpoints, DNS coupé par une NetworkPolicy, Ingress en 503."][k]
    montrer(img, leg, 3.8 if k else 4.4, st(5))

# ------------------------------------------------------------------ 6. incident : arbre + règles
img, d = base("k8s-incident-debug : symptôme → première preuve", st(6))
arbre = [("CrashLoopBackOff", "kubectl logs --previous : l'exécution qui a planté", ORANGE),
         ("Pending", "describe pod → message FailedScheduling", ORANGE),
         ("Pending sans aucun event", "le scheduler est probablement en panne (niveau 1)", BLUE),
         ("ImagePullBackOff", "Events : le message exact du registre", ORANGE),
         ("CreateContainerConfigError", "ConfigMap / Secret absent dans LE MÊME namespace", ORANGE),
         ("Running, mais 1 requête sur 5 en erreur", "logs de l'app, puis NetworkPolicy qui coupe le DNS", RED),
         ("Ingress 404 / 503", "code HTTP exact + logs du contrôleur Ingress", RED),
         ("Namespace bloqué en Terminating", "status.conditions et finalizers", PURPLE)]
for i, (s_, a_, c_) in enumerate(arbre):
    y = 100 + i * 50
    d.rounded_rectangle((40, y, 470, y + 40), 8, fill=PANEL, outline=c_, width=2)
    d.text((56, y + 9), s_, font=S18B, fill=c_)
    fleche(d, (478, y + 20), (515, y + 20), DIM, 2)
    d.text((528, y + 9), a_, font=S18, fill=FG)
d.text((40, 512), "+ 21 autres lignes dans l'arbre · 12 fiches de référence (Helm, CRD, RBAC, stockage, Gateway API…)",
       font=S16, fill=DIM)
montrer(img, "Chaque symptôme a sa première commande : la moins chère et la plus parlante.", 7.0, st(6))

img, d = base("k8s-incident-debug : les règles de réparation", st(6))
regles = [("Écrire la cause avant de réparer", "« exit 1 car APP_CONFIG_PATH pointe vers un fichier absent »"),
          ("Réparer la source, pas le symptôme", "le Deployment, le manifeste, le dépôt Git en GitOps"),
          ("Ne jamais débloquer en affaiblissant", "pas de probe retirée, de policy supprimée, de RBAC désactivé"),
          ("Sauvegarder avant de toucher un nœud", "la copie va HORS de /etc/kubernetes/manifests"),
          ("Lire le journal avant de redémarrer", "un kubelet relancé sans correction retombe aussitôt"),
          ("Prouver que c'est clos", "READY, RESTARTS stable, l'application répond vraiment")]
for i, (r_, x_) in enumerate(regles):
    y = 105 + i * 72
    d.ellipse((50, y + 4, 92, y + 46), fill=K8S)
    d.text((64, y + 12), str(i + 1), font=S20B, fill=WHITE)
    d.text((112, y + 2), r_, font=S20B, fill=WHITE)
    d.text((112, y + 30), x_, font=S18, fill=DIM)
montrer(img, "Les règles viennent de la production et des critères de la CKA. À la fin : un rapport d'incident complet.",
        7.0, st(6))

# ------------------------------------------------------------------ 7. manifest-check : 3 couches
img, d = base("k8s-manifest-check : trois couches de détection", st(7))
couches_det = [("check_manifests.py", "statique, sans cluster", ORANGE,
                ["syntaxe et types YAML piégeux", "fautes de champ", "cohérence ENTRE objets :",
                 "Service → Pods, targetPort,", "Ingress → Service, ConfigMap…"],
                ["ce qui existe déjà", "dans le cluster"]),
               ("--dry-run=server", "server_check.sh", BLUE,
                ["schéma complet", "champs immuables", "quotas, admissions"],
                ["Service sans endpoints,", "mauvais targetPort :", "ACCEPTÉS sans un mot"]),
               ("kubectl diff", "avant l'apply", GREEN,
                ["ce qui changera", "vraiment sur le cluster"],
                ["si l'application", "fonctionnera"])]
for i, (t_, s_, c_, voit, voitpas) in enumerate(couches_det):
    x0 = 40 + i * 410
    d.rounded_rectangle((x0, 100, x0 + 385, 470), 12, fill=PANEL, outline=c_, width=3)
    d.text((x0 + 16, 112), t_, font=S20B, fill=c_)
    d.text((x0 + 16, 140), s_, font=S16, fill=DIM)
    d.text((x0 + 16, 175), "Voit :", font=S18B, fill=GREEN)
    for j, v in enumerate(voit):
        d.text((x0 + 16, 203 + j * 26), v, font=S18, fill=FG)
    d.text((x0 + 16, 350), "Ne voit pas :", font=S18B, fill=RED)
    for j, v in enumerate(voitpas):
        d.text((x0 + 16, 378 + j * 26), v, font=S18, fill=FG)
d.text((40, 495), "--dry-run=client ne détecte presque rien : le skill ne le présente jamais comme une validation.",
       font=S18, fill=YELLOW)
montrer(img, "Aucune couche ne suffit seule : le skill les combine, puis relit ce qu'aucun outil ne juge.", 7.0, st(7))

# ------------------------------------------------------------------ 8. manifest-check : extrait réel du script
t = Term("bash  —  sortie réelle de check_manifests.py (fichier de la démo)")
t.step, t.caption = st(8), "Le script trouve hors ligne 8 erreurs bloquantes : chacune avec sa ligne, son effet et sa correction."
t.type("$ ", "python3 scripts/check_manifests.py deploy-a-verifier.yaml --sans-info", FG, prefix_color=GREEN)


def garde(l):
    return l.startswith("[") or l.startswith("Objets")


lignes = []
for raw in (ICI / "sortie-check-manifests.txt").read_text().split("\n"):
    if garde(raw):
        c_ = RED if "ERREUR" in raw else YELLOW if "ATTENTION" in raw else WHITE
        lignes.append((raw, c_))
t.output(lignes, 0.18)
t.hold(4.0)
t.caption = "Le serveur Kubernetes, lui, se serait arrêté à la première erreur de chaque objet."
t.hold(3.5)

img, d = base("k8s-manifest-check : la réponse", st(9))
d.rounded_rectangle((40, 100, 700, 490), 12, fill=PANEL)
rep = [("## Verdict : ✗ 8 erreurs bloquantes", RED), ("Vérifié : 3 objets · méthode statique + serveur", FG),
       ("### Erreurs bloquantes", WHITE), ("  fichier:ligne · problème · effet · correction", DIM),
       ("### Points d'attention (acceptés, risqués)", YELLOW), ("### Suggestions (5 à 8 au plus)", BLUE),
       ("### Fichier corrigé → <nom>.corrige.yaml", GREEN), ("### Ce qui reste à vérifier sur le cluster", FG),
       ("### Prochaine étape : apply APRÈS accord", FG)]
for j, (l, c_) in enumerate(rep):
    d.text((60, 122 + j * 40), l, font=MONO_B, fill=c_)
boite(d, (740, 100, 1240, 490), "Ce que la relecture ajoute", [
    "La liveness teste /health/db : si la base tousse, tous les pods redémarrent en boucle.",
    "Champ immuable modifié : l'apply sera refusé, il faut supprimer puis recréer.",
    "Sous GitOps : corriger dans le dépôt, sinon c'est écrasé.",
    "« Aucune erreur » est une réponse valable : il n'invente rien."], ORANGE, f_txt=S18, interligne=27)
montrer(img, "Un verdict clair, un fichier corrigé, et rien n'est appliqué sans votre accord.", 7.0, st(9))

# ------------------------------------------------------------------ 10. cluster-ops : fiches
img, d = base("k8s-cluster-ops : le travail d'administrateur", st(10))
fiches = [("Le cluster va bien ?", "bulletin_sante.sh : nœuds, /readyz, etcd, certificats, API dépréciées", GREEN),
          ("etcd plein, lent, quorum", "compacter, défragmenter un membre à la fois, alarm disarm", BLUE),
          ("Sauvegarde, restauration", "etcd-backup.sh, etcdutl, namespace supprimé récupéré", YELLOW),
          ("Certificats kubeadm", "échéances, renouvellement, accès d'un collègue par CSR", ORANGE),
          ("Montée de version", "API retirées (Pluto, kubent), jamais de saut de version mineure", RED),
          ("Supervision Prometheus", "signaux clés, règles d'alerte, PromQL, cardinalité", PURPLE)]
for i, (q_, r_, c_) in enumerate(fiches):
    y = 102 + i * 66
    d.rounded_rectangle((40, y, 400, y + 52), 10, fill=PANEL, outline=c_, width=2)
    d.text((58, y + 15), q_, font=S18B, fill=c_)
    fleche(d, (408, y + 26), (445, y + 26), DIM, 2)
    d.text((458, y + 15), r_, font=S18, fill=FG)
d.text((40, 508), "Une fiche par sujet, ouverte seulement quand on en a besoin.", font=S18, fill=DIM)
montrer(img, "Principe de base : lire avant d'agir. Une erreur sur etcd ou les certificats peut couper toute l'API.",
        7.0, st(10))

img, d = base("k8s-cluster-ops : intervenir sans abîmer", st(11))
etapes = [("1 · Mesurer", "contexte, versions,", "bulletin de santé", BLUE),
          ("2 · Sauvegarder", "snapshot frais vérifié", "avec etcdutl", YELLOW),
          ("3 · Une chose à la fois", "vérification entre", "chaque étape", ORANGE),
          ("4 · Prouver", "UID revenus, alarme vide,", "nouveau numéro de série", GREEN)]
for i, (t_, a_, b_, c_) in enumerate(etapes):
    x0 = 40 + i * 305
    d.rounded_rectangle((x0, 100, x0 + 280, 210), 12, fill=PANEL, outline=c_, width=3)
    d.text((x0 + 16, 112), t_, font=S20B, fill=c_)
    d.text((x0 + 16, 148), a_, font=S16, fill=FG)
    d.text((x0 + 16, 172), b_, font=S16, fill=FG)
    if i < 3:
        fleche(d, (x0 + 284, 155), (x0 + 302, 155), DIM)
d.text((40, 240), "Les pièges des outils, connus d'avance :", font=S20B, fill=YELLOW)
pieges = ["etcdctl snapshot status sort en 0 sans rien faire depuis etcd 3.6 → utiliser etcdutl",
          "restaurer en changeant le hostPath, pas --data-dir (sinon etcd démarre vide)",
          "l'alarme NOSPACE ne se lève qu'avec alarm disarm, l'étape que tout le monde oublie",
          "après kubeadm certs renew : recopier admin.conf vers ~/.kube/config",
          "un snapshot etcd contient TOUS les Secrets : fichier en 0600, copie chiffrée"]
for j, p in enumerate(pieges):
    d.text((60, 280 + j * 40), "•  " + p, font=S18, fill=FG)
montrer(img, "Chaque geste qui modifie est annoncé avec son impact et son retour arrière, puis fait après votre accord.",
        7.5, st(11))

# ------------------------------------------------------------------ 12. trois modes
img, d = base("Avec ou sans accès au cluster", st(12))
modes = [("Accès direct", ["Claude lance les commandes", "de LECTURE librement", "get, describe, logs, events",
                           "", "toute modification :", "effet + retour arrière,", "puis votre accord"], GREEN,
          "« trouve la cause, ne modifie rien »"),
         ("Mode guidé", ["aucun accès pour Claude", "3 ou 4 questions au plus", "« lance ça → si X, fais ceci ;",
                         "   sinon, cela »", "vous exécutez,", "Claude oriente"], BLUE,
          "« voilà ma sortie kubectl, aide-moi »"),
         ("Hors ligne", ["juste des fichiers", "YAML, Helm, Kustomize", "check_manifests.py", "+ relecture",
                         "→ verdict", "→ fichier corrigé"], ORANGE, "« relis ce manifeste »")]
for i, (t_, l_, c_, ex) in enumerate(modes):
    x0 = 60 + i * 400
    boite(d, (x0, 110, x0 + 370, 450), t_, l_, c_, f_titre=S28B, f_txt=S18, interligne=32)
    d.text((x0, 468), ex, font=S16, fill=DIM)
montrer(img, "Les trois skills s'adaptent à l'accès disponible, du simple fichier jusqu'au cluster de production.",
        6.5, st(12))

# ------------------------------------------------------------------ 13. garde-fous communs
img, d = base("Les garde-fous communs aux trois skills", st(13))
boite(d, (40, 100, 620, 480), "Toujours", [
    "vérifier le contexte : réparer le mauvais cluster est la pire erreur",
    "lecture seule par défaut, scripts compris",
    "corriger la source (manifeste, dépôt Git)",
    "dire POURQUOI et quel symptôme on évite",
    "prouver le résultat, pas l'absence d'erreur"], GREEN, f_txt=S18, interligne=34)
boite(d, (660, 100, 1240, 480), "Jamais", [
    "apply, delete, patch, restart sans accord",
    "supprimer une NetworkPolicy ou une probe pour que ça passe",
    "donner cluster-admin à une personne",
    "afficher un Secret décodé ou une clé privée",
    "inventer une erreur pour paraître utile"], RED, f_txt=S18, interligne=34)
montrer(img, "Un assistant utile en production, c'est d'abord un assistant qui ne casse rien.", 6.5, st(13))

# ------------------------------------------------------------------ 14. fin
img, d = base("En résumé", st(14))
res = [("AVANT", "k8s-manifest-check", "le YAML est vérifié et corrigé avant l'apply", ORANGE),
       ("PENDANT", "k8s-incident-debug", "cluster → nœud → pod → réseau, cause prouvée", RED),
       ("AU QUOTIDIEN", "k8s-cluster-ops", "santé, etcd, sauvegardes, certificats, upgrades", GREEN)]
for i, (q_, n_, x_, c_) in enumerate(res):
    y = 120 + i * 95
    d.text((60, y), q_, font=S20B, fill=c_)
    d.text((260, y - 4), n_, font=S28B, fill=WHITE)
    d.text((260, y + 34), x_, font=S18, fill=FG)
d.text((60, 430), "22 fiches de référence · 5 scripts en lecture seule · 13 scénarios d'évaluation", font=S20B, fill=DIM)
montrer(img, "Trois skills, une même méthode : lire, prouver, corriger la source, vérifier.", 5.5, st(14))

card([("Kubernetes DevOps Skills", TITLE, WHITE, 200),
      ("Open source, en français", SUB, FG, 275),
      ("github.com/taibi1995/kubernetes-devops-skills", MONO_B, (120, 160, 255), 340),
      ("git clone … && ./install.sh   →   les skills se déclenchent seuls dans Claude Code", SANS, DIM, 400)], 5.0)

terminer(OUT)
