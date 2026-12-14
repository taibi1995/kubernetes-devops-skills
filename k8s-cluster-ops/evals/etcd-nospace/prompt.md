---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

urgent : plus personne ne peut déployer sur le cluster de prod (kubeadm, 3 control planes). kubectl apply répond :

```
Error from server: etcdserver: mvcc: database space exceeded
```

et sur un nœud j'ai lancé alarm list :

```
memberID:4c95f7dc5897214a alarm:NOSPACE
```

un collègue dit de juste augmenter --quota-backend-bytes et redémarrer etcd. je fais quoi exactement ?
