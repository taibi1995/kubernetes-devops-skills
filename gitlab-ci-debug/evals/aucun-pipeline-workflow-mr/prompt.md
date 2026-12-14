---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

salut, depuis ce matin quand je push sur ma branche feature/login y a AUCUN pipeline qui apparait dans Build > Pipelines, même pas en skipped. avant ça marchait. hier un collègue a ajouté ça en haut du .gitlab-ci.yml pour "éviter les pipelines en double" :

```yaml
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_TAG
```

j'ai pas encore ouvert de MR pour ma branche. on est sur gitlab.com. c'est quoi le souci ?
