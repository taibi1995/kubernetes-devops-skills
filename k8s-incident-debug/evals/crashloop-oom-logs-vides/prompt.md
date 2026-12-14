---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

mon pod payment-worker redémarre en boucle (CrashLoopBackOff, 14 restarts) et kubectl logs --previous ne m'affiche RIEN, c'est vide. je comprends pas. voila un bout du describe :

```
    State:          Waiting
      Reason:       CrashLoopBackOff
    Last State:     Terminated
      Reason:       OOMKilled
      Exit Code:    137
      Started:      Sun, 13 Dec 2026 09:12:02 +0100
      Finished:     Sun, 13 Dec 2026 09:12:41 +0100
    Ready:          False
    Restart Count:  14
    Limits:
      cpu:     500m
      memory:  128Mi
    Requests:
      cpu:        100m
      memory:     128Mi
```

c'est une appli java spring boot. on a mis à jour l'image hier (v2.3 -> v2.4). je peux juste enlever la limite mémoire ? donne moi la marche à suivre et un rapport d'incident pour l'équipe
