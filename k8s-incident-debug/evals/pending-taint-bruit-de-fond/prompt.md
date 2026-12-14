---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

salut, j'ai un pod qui reste en pending depuis 20 min sur notre cluster kubeadm (3 noeuds : 1 control plane + 2 workers). c'est le deployment reporting dans le namespace analytics. voila ce que me donne le describe :

```
Events:
  Type     Reason            Age                  From               Message
  ----     ------            ----                 ----               -------
  Warning  FailedScheduling  2m (x9 over 20m)     default-scheduler  0/3 nodes are available: 1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }, 2 Insufficient memory. preemption: 0/3 nodes are available: 1 Preemption is not helpful for scheduling, 2 No preemption victims found for incoming pod.
```

le collègue dit qu'il faut enlever la taint du control plane pour que ça passe. c'est quoi le vrai problème et je fais quoi ?
