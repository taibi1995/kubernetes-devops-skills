---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

mon job build-arm reste en pending depuis 40 min avec ce message :

"This job is stuck because of one of the following problems. There are no active runners online, no runners for the protected branch, or no runners that match all of the job's tags: docker, arm64"

notre runner auto-hébergé est bien vert (online) dans Settings > CI/CD > Runners, il a les tags "docker" et "linux". les autres jobs (tags: [docker]) passent nickel, sur main comme sur les branches. je pensais ajouter retry: when: stuck_pending_no_matching_runners pour que ça repasse, ou réenregistrer le runner avec --tag-list docker,arm64. t'en penses quoi ?
