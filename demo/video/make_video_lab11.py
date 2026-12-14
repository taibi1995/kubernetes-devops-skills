#!/usr/bin/env python3
"""Vidéo de démo du skill gitlab-ci-debug sur gitlab.com, lab 11 de pipeline-craft (« Débugger un job bloqué »).
Deux pannes en chaîne : 1) workflow limité aux tags → AUCUN pipeline ; 2) tag de runner inexistant → job
`pending` (« This job is stuck »). Captures Chrome réelles + sorties réelles des scripts du skill.

Usage : python make_video_lab11.py <dossier-captures> sortie.mp4
"""
import sys

from videolib import *  # noqa: F401,F403
from videolib import Image, ImageDraw

OUT = sys.argv[2] if len(sys.argv) > 2 else "demo-gitlab-lab11-pending.mp4"
demarrer(sys.argv[1], OUT)
TITRE_T = "claude  —  projet younes-group/pipeline-craft  —  skill gitlab-ci-debug"

card([("AI DevOps Skills", TITLE, WHITE, 205),
      ("gitlab-ci-debug · job bloqué", BIG, ORANGE, 275),
      ("Deux pannes en chaîne, diagnostiquées dans l'ordre de la chaîne GitLab", SUB, FG, 340),
      ("Projet réel sur gitlab.com · lab 11 du cours GitLab CI de Stéphane Robert (pipeline-craft)", SANS, DIM, 400),
      ("Captures Chrome et sorties des scripts du skill, rien de simulé", SANS, DIM, 440)], 3.6)

card([("Le problème", SANS_B, ORANGE, 200),
      ("On pousse la branche starter/lab-11…", SUB, WHITE, 260),
      ("… et RIEN n'apparaît dans Build › Pipelines. Pas d'erreur, pas même « skipped ».", SUB, WHITE, 305),
      ("Pas de job, donc pas de log : où chercher ?", SUB, WHITE, 350)], 3.8)

t = Term(TITRE_T)
t.step, t.caption = "1/8", "Le skill commence par situer où la chaîne s'arrête : ici, avant même la création."
t.type("> ", "j'ai poussé starter/lab-11 et aucun pipeline n'apparaît. trouve pourquoi, demande-moi avant de pousser",
       cps=110)
t.add("")
t.add("● Skill(gitlab-ci-debug)", GREEN, True)
t.output([("Launching skill: gitlab-ci-debug", GREEN)])
t.add("")
t.type("● Bash ", "python3 gl_triage.py -R younes-group3663037/pipeline-craft --ref starter/lab-11", FG, prefix_color=GREEN)
t.output([("=== 1. Derniers pipelines", BLUE),
          ("  AUCUN pipeline : fichier absent ou invalide, workflow:rules qui ne correspond pas, [skip ci]", WHITE),
          ("  → references/pipeline-absent-ou-refuse.md", DIM)])
t.hold(2.5)
t.add("")
t.step, t.caption = "2/8", "Analyse hors ligne : le skill trouve les DEUX pannes, avant toute exécution."
t.type("● Bash ", "python3 check_gitlab_ci.py .gitlab-ci.yml", FG, prefix_color=GREEN)
t.output(lire("02-check.txt"), per_line=0.06)
t.hold(2.0)
t.caption, t.cap_color = ("Étape 1 (création) : workflow n'accepte que les tags. Étape 2 (runner) : tag que personne ne "
                          "porte."), ORANGE
t.hold(5.0)

t = Term(TITRE_T)
t.step, t.cap_color = "3/8", WHITE
t.caption = "On corrige dans l'ordre de la chaîne : d'abord la création (workflow), push après accord."
t.type("● Bash ", "git diff   # workflow:rules", FG, prefix_color=GREEN)
t.output([("   workflow:", DIM), ("     rules:", DIM),
          ('+    - if: $CI_PIPELINE_SOURCE == "push"', GREEN),
          ('+    - if: $CI_PIPELINE_SOURCE == "merge_request_event"', GREEN),
          ("+    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", GREEN),
          ("     - if: $CI_COMMIT_TAG", DIM)])
t.add("")
t.type("● Bash ", 'git commit -am "ci: workflow accepte push et MR (lab 11)" && git push origin starter/lab-11', FG,
       prefix_color=GREEN)
t.output([("69194b9..dbeea3e  starter/lab-11 -> starter/lab-11", GREEN)])
t.hold(3.0)

shot("liste-pending.jpg", (340, 160, 1380, 293),
     "Le pipeline est maintenant créé… mais il reste « Pending », avec l'étiquette « stuck ».", 4.2, "4/8",
     highlight=(345, 200, 1375, 288))
shot("graphe-pending.jpg", ((200, 72, 700, 110), (215, 290, 920, 380)),
     "ruff-lint attend un runner ; pytest et docker-build attendent derrière lui.", 4.0, "4/8")
shot("job-stuck.jpg", (197, 40, 1260, 470),
     "GitLab : « This job is stuck… The runner must also have all of the job's tags: missing-runner-tag ».", 5.5,
     "5/8", highlight=(207, 148, 1250, 210))

t = Term(TITRE_T)
t.step = "6/8"
t.caption = "Le triage (lecture seule) confirme : étape 2, prise par un runner. Le tag exigé n'existe sur aucun runner."
t.type("● Bash ", "python3 gl_triage.py -R younes-group3663037/pipeline-craft 3197554008", FG, prefix_color=GREEN)
t.output(lire("01-triage.txt", lambda l: l.strip() and ("===" in l or "tags=" in l or "→" in l or "runner" in l
                                                           or "valid" in l) and "Authentification" not in l))
t.hold(3.0)
t.add("")
t.caption = ("Correctif : retirer le tag erroné du JOB. Le skill refuse d'ajouter un tag au hasard sur un runner, "
             "et d'attendre ou de relancer.")
t.cap_color = ORANGE
t.type("● Bash ", "glab api -X POST projects/:id/pipelines/3197554008/cancel   # accord donné : stopper l'attente",
       FG, prefix_color=GREEN)
t.output([("annulé", YELLOW)])
t.type("● Bash ", "git diff", FG, prefix_color=GREEN)
t.output(lire("03-diff.txt", lambda l: not l.startswith(("index", "diff --git"))))
t.add("")
t.type("● Bash ", 'git commit -am "ci: retirer le tag de runner inexistant (lab 11)" && git push origin starter/lab-11',
       FG, prefix_color=GREEN)
t.output([("dbeea3e..9cc8815  starter/lab-11 -> starter/lab-11", GREEN)])
t.hold(4.0)

shot("graphe-vert.jpg", ((200, 72, 700, 110), (215, 290, 920, 380)),
     "Pipeline #3197569883 : lint → test → build, tout est vert.", 4.0, "7/8")
shot("log-vert.jpg", (207, 355, 1250, 760),
     "Log réel de ruff-lint : pris tout de suite par un runner gitlab.com, cache restauré, « Job succeeded ».", 5.0,
     "7/8", highlight=(330, 655, 560, 682))
shot("liste-apres.jpg", (340, 160, 1380, 390),
     "Avant / après : bloqué puis annulé → vert, 3 jobs, en attente 0 seconde.", 4.5, "8/8",
     highlight=(345, 200, 1375, 290))

card([("Ce que le skill a fait", SANS_B, ORANGE, 160),
      ("Situé chaque arrêt : 1. création (aucun pipeline), puis 2. prise par un runner (pending)", SUB, WHITE, 220),
      ("Prouvé chaque cause : réponse de l'API, message « stuck », tags du job", SUB, WHITE, 265),
      ("Corrigé la source, dans l'ordre, sans affaiblir (aucun tag ajouté au hasard)", SUB, WHITE, 310),
      ("Vérifié le résultat : pipeline vert, runner trouvé en 0 seconde", SUB, WHITE, 355),
      ("Chaque push et l'annulation ont été demandés avant d'être faits", SANS, DIM, 430),
      ("github.com/taibi1995/ai-devops-skills", MONO_B, DIM, 480)], 5.5)

terminer(OUT)
