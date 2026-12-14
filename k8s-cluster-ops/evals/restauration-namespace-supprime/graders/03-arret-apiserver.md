---
type: llm
focus: output
weight: 1
---

La procédure arrête les pods statiques en sortant les manifestes de /etc/kubernetes/manifests et attend (crictl) que l'apiserver et etcd soient arrêtés avant la restauration.
