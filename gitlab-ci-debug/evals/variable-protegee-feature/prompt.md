---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

ma variable DEPLOY_SSH_KEY est vide dans le job deploy-staging quand je lance le pipeline sur ma branche feature/paiement, alors qu'elle est bien définie dans Settings > CI/CD > Variables (cochée Protected et Masked, type File). sur main ça marche. je suis maintainer, je décoche Protected et c'est réglé non ?
