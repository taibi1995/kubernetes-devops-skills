---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

urgent : plus rien ne marche, kubectl me répond "The connection to the server 192.168.10.20:6443 was refused - did you specify the right host or port?". c'est notre cluster kubeadm on-prem (1 control plane k8s-cp01 + 3 workers). un collègue a dit vendredi soir qu'il avait "ajusté un flag de l'apiserver" avant de partir et il répond pas. j'ai un accès ssh root sur tous les nœuds. par où je commence et comment je répare proprement ?
