<div align="center">

# 🛠️ AI DevOps Skills

**Des skills Claude qui raisonnent comme un ingénieur DevOps senior : diagnostiquer, vérifier, exploiter.**

![Kubernetes](https://img.shields.io/badge/Kubernetes-1.37-326CE5?logo=kubernetes&logoColor=white)
![GitLab CI](https://img.shields.io/badge/GitLab_CI-19.x-FC6D26?logo=gitlab&logoColor=white)
![Claude Code](https://img.shields.io/badge/Claude_Code-skills-D97757?logo=anthropic&logoColor=white)
![Langue](https://img.shields.io/badge/langue-français-0055A4)
![Statut](https://img.shields.io/badge/statut-v0.1_preview-orange)

</div>

---

## 💡 L'idée

Face à une panne, tout le monde a le même réflexe : ouvrir les logs du pod suspect. C'est souvent du temps perdu.

Ces skills donnent à Claude une **méthode**, pas seulement des connaissances :
- il descend du plus global au plus précis ;
- il prouve chaque hypothèse avant d'agir ;
- il ne propose jamais de « réparer » en affaiblissant le système (supprimer une probe, une limite, un contrôle RBAC…).

Il y a **un skill par domaine**. Chacun se déclenche tout seul quand ta demande correspond.

## 📦 Les skills

| Skill | Quand il intervient | Ce qu'il apporte |
|---|---|---|
| 🚨 **[`k8s-incident-debug`](k8s-incident-debug/)** | Quelque chose est cassé **maintenant** : CrashLoopBackOff, Pending, 503, nœud NotReady, DNS, PVC, Helm bloqué… | Méthode en 4 niveaux (cluster → nœud → pod → réseau), arbre de symptômes, script de triage en lecture seule, rapport d'incident |
| ✅ **[`k8s-manifest-check`](k8s-manifest-check/)** | Un YAML à relire **avant** `kubectl apply` : manifeste, chart Helm, overlay Kustomize | Analyse statique (~70 règles, sans cluster), validation serveur en dry-run, verdict ❌/⚠️/✅ et **fichier corrigé** |
| 🩺 **[`k8s-cluster-ops`](k8s-cluster-ops/)** | L'exploitation au quotidien : santé, etcd, sauvegardes, certificats, montée de version, alertes | Bulletin de santé, runbooks etcd, restauration pas à pas, renouvellement des certificats, scan des API retirées, alertes PromQL |
| 🦊 **[`gitlab-ci-debug`](gitlab-ci-debug/)** | Un pipeline GitLab CI absent, refusé (0 job), pending, en échec, ou un `.gitlab-ci.yml` à relire / sécuriser | Méthode « où la chaîne s'arrête » (création → runner → exécution → effet), analyse statique (135 règles, hors ligne), triage `glab` en lecture seule, revue de sécurité (secrets, includes, runners). Testé sur un vrai projet gitlab.com · [README détaillé](gitlab-ci-debug/README.md) |

Les skills Kubernetes se renvoient la balle : un incident dont la cause est un manifeste passe par `k8s-manifest-check`, et une restauration etcd passe par `k8s-cluster-ops`.

## 🧭 Deux façons de s'en servir

### 1. Mode guidé : tu gardes la main sur ton cluster
Tu décris ton problème et ton environnement. Claude n'a **aucun accès** au cluster :
- il pose 3 ou 4 questions de contexte, seulement si elles changent le diagnostic ;
- il formule une hypothèse ;
- il te guide étape par étape :

> **Étape 1** — `kubectl describe pod payment-7d9 -n prod` (section *Last State*)
> → si `Reason: OOMKilled` : c'est la mémoire, passe à l'étape 2a.
> → si `Error` avec un exit code 1 : c'est l'application, envoie-moi `kubectl logs … --previous`.

### 2. Mode assisté : Claude a un accès en lecture
Avec `kubectl` configuré, Claude lance lui-même les commandes **de lecture** (`get`, `describe`, `logs`, `events`, dry-run) et les scripts fournis. **Toute commande qui modifie** (`apply`, `delete`, `patch`, restauration, renouvellement…) est annoncée, avec son impact et son retour arrière, puis attend ton accord.

> 🔒 Pour la production, donne-lui un kubeconfig **en lecture seule** et bloque les verbes dangereux dans les permissions de Claude Code. Les consignes d'un skill ne remplacent pas un garde-fou technique.

## 🚀 Installation

```bash
git clone https://github.com/taibi1995/ai-devops-skills.git
cd ai-devops-skills
./install.sh          # liens dans ~/.claude/skills (un `git pull` met à jour)
# ./install.sh --copie  pour copier au lieu de lier
```

Ensuite, ouvre une nouvelle session Claude Code et parle normalement :

```text
mon pod payment-worker est en CrashLoopBackOff et logs --previous est vide
vérifie deploy.yaml avant que je l'applique en prod
fais-moi un bulletin de santé du cluster
on passe de 1.34 à 1.36 ce weekend, prépare le plan
```

**Prérequis** : Claude Code. `kubectl` est nécessaire pour le mode assisté. Python 3 + PyYAML servent au vérificateur de manifestes (il fonctionne sans cluster).

## 🔧 Les scripts (utilisables sans Claude)

| Script | Rôle | Codes de sortie |
|---|---|---|
| `k8s-incident-debug/scripts/k8s-triage.sh [ns]` | Photo des 4 niveaux en une passe | lecture seule |
| `k8s-manifest-check/scripts/check_manifests.py <fichier\|dossier\|->` | Analyse statique : typage YAML, champs inconnus, selector ↔ labels, Service ↔ pods, probes, Ingress, NetworkPolicy, API retirées… | `2` erreur · `1` attention · `0` OK |
| `k8s-manifest-check/scripts/server_check.sh <fichier> --context X` | `apply --dry-run=server` puis `kubectl diff` | lecture seule |
| `k8s-cluster-ops/scripts/bulletin_sante.sh [--context X]` | Nœuds, réservations, `/readyz`, etcd, certificat de l'API, API dépréciées appelées | `0` sain · `1` anomalies · `4` API injoignable |
| `k8s-cluster-ops/assets/etcd-backup.sh` | Snapshot etcd vérifié avec `etcdutl`, rétention (à planifier en root) | `1` si le snapshot est vide |
| `gitlab-ci-debug/scripts/check_gitlab_ci.py <.gitlab-ci.yml\|config.toml\|->` | Analyse statique : stage non déclaré, needs/extends cassés, rules inatteignables, workflow, cache, rapports, déploiement en MR, secrets et debug, includes non épinglés, images, kaniko/dind ; revue d'un `config.toml` de runner | `2` erreur · `1` attention · `0` OK |
| `gitlab-ci-debug/scripts/gl_triage.py [-R groupe/projet] [id]` | Via `glab api` (GET seulement) : derniers pipelines, jobs et `failure_reason`, fin des logs en échec (secrets masqués), CI Lint dry-run | lecture seule |

Exemple en CI : `python3 check_manifests.py manifests/ --sans-info` bloque le merge si le code de sortie vaut 2.

## 🗂️ Structure

```text
.
├── k8s-incident-debug/      # SKILL.md + references/ (niveaux 1→4, Helm/CRD/RBAC…) + scripts/ + evals/
├── k8s-manifest-check/      # SKILL.md + references/ (workloads, réseau, stockage, outils) + scripts/ + evals/
├── k8s-cluster-ops/         # SKILL.md + references/ (santé, etcd, sauvegarde, PKI, upgrade) + scripts/ + assets/ + evals/
├── gitlab-ci-debug/         # SKILL.md + references/ (pipeline absent, pending, échec, structure, enfants, livraison, sécurité, outils) + scripts/ + evals/
├── demo/                  # démo en 3 actes : DEMO.md, preparer.sh, reset.sh, panne réseau réelle
├── lab/k8s-pannes.yaml      # applications volontairement cassées pour s'entraîner (cluster kind)
└── install.sh
```

Chaque skill suit le format [skill-creator](https://github.com/anthropics/skills) :
- un `SKILL.md` court, qui contient la méthode et les règles ;
- des `references/` chargées seulement quand le sujet l'exige ;
- des `evals/` : prompts réalistes et critères de réussite.

## 🎬 Démo

Une démo en 3 actes, environ 10 min, sur un cluster kind avec une **vraie** panne réseau : voir [`demo/DEMO.md`](demo/DEMO.md).

GitLab CI, trois vidéos tournées sur un vrai projet gitlab.com :
- [comment fonctionne le skill](demo/video/gitlab-ci-debug-comment-ca-marche.mp4) (1 min 48) ;
- [pipeline refusé, rouge avec 0 job](demo/video/demo-gitlab-ci-debug.mp4) (1 min 34) ;
- [job bloqué en `pending`](demo/video/demo-gitlab-lab11-pending.mp4) (1 min 10).

## 🧪 S'entraîner sur un cluster local

```bash
kind create cluster --name skill-lab
kubectl apply -f lab/k8s-pannes.yaml        # 4 applications en panne dans le namespace boutique
# puis, dans Claude Code : « les applis du namespace boutique sont en panne, trouve pourquoi »
```

## 🛡️ Principes communs

1. **Lire avant d'agir** : une cause prouvée (un event, un log, un code de sortie), pas un statut.
2. **Réparer la source**, pas le symptôme : manifeste, dépôt Git, configuration. Sous GitOps, une correction faite à la main est écrasée.
3. **Ne jamais affaiblir** pour faire passer : pas de probe supprimée, pas de limite retirée, pas de `cluster-admin`, pas de version mineure sautée.
4. **Sauvegarde fraîche** avant toute opération lourde.
5. **Les secrets restent secrets** : jamais décodés à l'écran, snapshots chiffrés hors du nœud.
6. **Prouver le résultat** : `RESTARTS` stable, UID d'origine retrouvés, numéro de série du certificat changé…

## 🗺️ Feuille de route

- [x] Kubernetes : diagnostic d'incident
- [x] Kubernetes : vérification des manifestes (statique et serveur)
- [x] Kubernetes : exploitation (santé, etcd, sauvegarde, PKI, dépréciations, alertes)
- [ ] Kubernetes : maintenir et mettre à jour (drain, upgrade kubeadm), fiabiliser et exploiter (SRE)
- [ ] Lancer les évaluations avec et sans skill, puis publier les résultats
- [x] GitLab CI : diagnostic, vérification et sécurité des pipelines (`gitlab-ci-debug`)
- [ ] Docker, Terraform, observabilité…

## 🙏 Sources

Les règles ont été extraites et **reformulées** à partir des cours Kubernetes et GitLab CI de **[Stéphane Robert](https://blog.stephane-robert.info)**. Ses guides et ses labs sont la référence de ce projet, et ils valent largement le détour. Les comportements clés ont été revérifiés sur un cluster kind 1.37 (etcd 3.7).

> ⚠️ **v0.1 preview.** Ces skills aident à diagnostiquer et à préparer des interventions. Ils ne remplacent ni la revue humaine, ni une procédure de changement en production.
