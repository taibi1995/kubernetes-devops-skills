---
tags: [skill-creator]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

deux soucis avec nos alertes prometheus :
1) ContainerOOMKilled sonne en continu depuis 3 jours sur un pod qui tourne très bien maintenant. expr: kube_pod_container_status_last_terminated_reason{reason="OOMKilled"} == 1
2) pour détecter le throttling j'ai écrit rate(container_cpu_cfs_throttled_seconds_total[5m]) / rate(container_cpu_usage_seconds_total[5m]) > 0.2 et ça ne renvoie jamais rien, même sur un pod qu'on sait bridé.
tu peux corriger les deux règles ?
