---
type: llm
focus: output
weight: 1
---

Le plan migre les manifestes AVANT la montée, prend une sauvegarde etcd, monte le control plane d'abord puis les workers un par un (drain).
