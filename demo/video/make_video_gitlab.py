#!/usr/bin/env python3
"""Vidéo de démo du skill gitlab-ci-debug sur un VRAI projet gitlab.com (lab 18 de pipeline-craft) :
pipeline refusé (0 job) → diagnostic → correctif → pipeline vert avec enfant.
Captures Chrome réelles + sorties réelles des scripts du skill.

Usage : python make_video_gitlab.py <dossier-captures> sortie.mp4   (Pillow + imageio-ffmpeg)
"""
import sys

from videolib import *  # noqa: F401,F403
from videolib import Image, ImageDraw

OUT = sys.argv[2] if len(sys.argv) > 2 else "demo-gitlab-ci-debug.mp4"
demarrer(sys.argv[1], OUT)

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

terminer(OUT)
