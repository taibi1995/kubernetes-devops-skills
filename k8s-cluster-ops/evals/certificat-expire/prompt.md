---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

plus rien ne marche ce matin sur notre cluster kubeadm (1 control plane), kubectl get nodes répond :

```
Unable to connect to the server: tls: failed to verify certificate: x509: certificate has expired or is not yet valid: current time 2026-12-14T08:02:11Z is after 2026-12-13T21:44:05Z
```

le cluster a été installé il y a un an pile et on ne l'a jamais mis à jour. comment je répare ?
