---
name: k8s-manifest-check
description: "Vérifier, valider et corriger des manifestes Kubernetes AVANT de les appliquer (fichiers YAML, rendu Helm chart + values, overlay Kustomize) et dire clairement s'il y a des erreurs ou non. À utiliser dès qu'un utilisateur colle ou désigne du YAML Kubernetes et demande « vérifie », « relis », « c'est bon ? », « corrige », « avant de déployer en prod », ou montre une erreur d'apply : strict decoding error, unknown field, no matches for kind, selector does not match template labels, field is immutable, cannot unmarshal number into Go struct field, Required value. Aussi pour une revue de PR de manifests, un values.yaml Helm, un kustomization.yaml, une NetworkPolicy, un Ingress ou une CronJob à valider, ou pour expliquer dry-run client vs server. Pas pour un objet déjà déployé en panne (→ k8s-incident-debug)."
---

# Vérifier des manifestes Kubernetes avant apply

Objectif : dire **s'il y a des erreurs ou non**, lesquelles, à quelle ligne, pourquoi, et fournir le fichier
corrigé. « Aucune erreur bloquante » est une réponse valable et fréquente : ne jamais inventer un problème
pour paraître utile.

## Le principe qui guide tout

Il y a trois couches de détection, et aucune ne suffit seule :

| Couche | Voit | Ne voit PAS |
|---|---|---|
| Lecture / `check_manifests.py` (statique) | syntaxe, types YAML, fautes de champ, cohérence ENTRE objets (Service→Pods, targetPort, clés de ConfigMap, Ingress→Service, NetworkPolicy), bonnes pratiques | ce qui existe déjà dans le cluster, quotas, admissions, CRD |
| `kubectl apply --dry-run=server` | schéma complet, champs inconnus, requests>limits, champs immuables, admissions | Service sans endpoints, mauvais targetPort, clé absente, policy sur le mauvais port — **acceptés sans un mot**. Et il s'arrête à la **première** erreur de décodage de chaque objet |
| `kubectl diff` | ce qui changera vraiment sur le cluster | si l'application fonctionnera |

`--dry-run=client` ne détecte presque rien (un `replicass` passe avec le code 0) : ne jamais le présenter
comme une validation. `helm install --dry-run=server` **ne valide pas le schéma** non plus.

## Démarche

1. **Identifier ce qu'on vérifie** : YAML brut, chart Helm + values, overlay Kustomize, ou extrait collé.
   Un template Helm ou une base Kustomize ne s'analysent pas tels quels : vérifier le **rendu**.
   ```bash
   helm template <release> <chart> -n <ns> -f values.yaml > rendu.yaml     # -n obligatoire
   kubectl kustomize overlays/<env> > rendu.yaml
   ```
2. **Analyse statique** (aucun cluster nécessaire) :
   ```bash
   python3 <skill>/scripts/check_manifests.py <fichier|dossier|-> [--sans-info] [--json]
   ```
   Code retour : 2 = ERREUR, 1 = ATTENTION, 0 = rien de bloquant. Le script lit aussi un `values.yaml`
   (piège `tag: 1.10` → 1.1). Si Python/PyYAML manque, faire la même revue à la main avec les références.
3. **Relire ce que le script ne peut pas juger** — c'est là que la valeur ajoutée se joue. Ouvrir la
   référence utile selon les types présents :
   - Deployment, StatefulSet, DaemonSet, Job, CronJob, probes, resources, volumes, config →
     `references/regles-workloads.md`
   - Service, Ingress, Gateway API, NetworkPolicy, DNS → `references/regles-reseau.md`
   - PVC, StorageClass, volumes de StatefulSet, CRD, opérateurs, RBAC → `references/regles-stockage-crd.md`
   - Syntaxe YAML, typage, apply/patch/HPA/prune, namespace → `references/pieges-yaml-et-apply.md`
   - Helm, Kustomize, dry-run, diff, kubeconform, lire un refus → `references/validation-outils.md`
   Questions à se poser à chaque fois : l'application écoute-t-elle vraiment sur ce port ? la liveness
   teste-t-elle une dépendance externe (base de données) ? le délai de la liveness couvre-t-il le démarrage ?
   l'objet existe-t-il déjà (champ immuable modifié → apply refusé) ? un HPA ou GitOps pilote-t-il l'objet ?
4. **Validation serveur** si un cluster est joignable (lecture seule, rien n'est écrit) :
   ```bash
   <skill>/scripts/server_check.sh <fichier|dossier|-k overlay> --context <ctx> [-n <ns>]
   ```
   Vérifier d'abord le contexte affiché (le mauvais cluster est une vraie cause d'incident). Si le serveur
   refuse, corriger puis **relancer** : il cache les erreurs suivantes du même objet. Sans cluster, le dire
   dans le rapport et proposer `kubeconform -strict -summary` (CI) pour le schéma.
5. **Rapport + fichier corrigé**, au format ci-dessous.

### Mode guidé : sans accès au cluster

L'essentiel fonctionne sans cluster. Écris le YAML collé dans un fichier temporaire, puis lance `check_manifests.py` dessus.

**Questions de contexte**, seulement si elles changent le verdict, et 3 au plus, en une seule fois :
- **Version de Kubernetes visée** : elle détermine les API retirées et les champs récents.
- **L'objet existe-t-il déjà sur le cluster ?** Si oui, un champ immuable modifié fait refuser l'apply.
- **Contrôleur Ingress et CNI** : Traefik, ingress-nginx, Gateway… ; le CNI applique-t-il les NetworkPolicies ?
- **HPA ou GitOps** pilote-t-il l'objet ?

Si l'utilisateur ne sait pas, fais l'analyse quand même et note les hypothèses dans le rapport.

**Section « Ce qui reste à vérifier sur le cluster »**, au format « lance ça → si X, alors… ». Exemple :

> `kubectl apply --dry-run=server -f fichier.corrige.yaml`
> → si `created/configured (server dry run)` : tu peux appliquer.
> → si `field is immutable` : l'objet existe déjà, il faut le supprimer puis le recréer (impact à évaluer).
> → si `no matches for kind` : la CRD est absente ou la version d'API est fausse.

## Règles de conduite

- **Ne jamais appliquer** (`apply`, `create`, `delete`, `replace`, `patch`) sans accord explicite : on
  vérifie, on corrige des fichiers. `--dry-run=server` et `diff` sont permis car ils n'écrivent rien.
- Écrire la correction dans un **nouveau fichier** (`<nom>.corrige.yaml`) sauf demande contraire, avec des
  changements minimaux : garder l'ordre, les commentaires et le style de l'auteur.
- Classer chaque constat :
  - **ERREUR** — l'API refusera l'objet ou il ne pourra pas fonctionner (Service sans aucun pod, clé absente).
  - **ATTENTION** — accepté, mais cassera ou se dégradera en silence (pas de probes, policy sans DNS,
    `concurrencyPolicy` absent sur une sauvegarde, `latest`).
  - **INFO** — bonne pratique ; à regrouper, sans noyer les vraies erreurs.
- Toujours dire **pourquoi** et quel symptôme on éviterait (le message d'erreur exact ou l'effet en prod) :
  c'est ce qui permet à l'utilisateur d'apprendre et de juger.
- Champ immuable (selector, `volumeClaimTemplates`, `podManagementPolicy`, template d'un Job, champs de
  StorageClass) modifié sur un objet existant : prévenir que l'apply sera refusé et qu'il faut supprimer puis
  recréer (impact, données, ordre). Ne jamais proposer `replace --force` sur un Job.
- Secrets : ne jamais afficher une valeur décodée ; signaler un Secret en clair dans un fichier versionné.
- Sous GitOps (Argo CD, Flux), la correction se fait dans le dépôt de configuration ; une modification à la
  main serait annulée par la réconciliation.
- Si l'objet est déjà déployé et en panne (CrashLoop, Pending, 503…), basculer vers **k8s-incident-debug** ;
  revenir ici pour corriger le manifeste source.

## Format du rapport

Toujours ce gabarit, même quand tout va bien :

```markdown
## Verdict : ❌ N erreur(s) bloquante(s) | ⚠️ aucune erreur bloquante, M point(s) d'attention | ✅ aucune erreur

**Vérifié** : <fichiers / rendu Helm / overlay> — <n> objets (<kinds>)
**Méthode** : statique (check_manifests.py + relecture) ; serveur : <dry-run=server OK / refusé / non fait : raison>

### Erreurs bloquantes
| # | Fichier:ligne | Objet | Problème | Effet si on applique | Correction |
|---|---|---|---|---|---|

### Points d'attention (acceptés par l'API, mais risqués)
| # | Fichier:ligne | Objet | Problème | Risque | Correction |

### Suggestions (bonnes pratiques)
- …(regrouper ; 5 à 8 maximum, les plus utiles)

### Fichier corrigé
<chemin du fichier écrit> — résumé des changements (ou le YAML complet s'il est court)

### Ce qui reste à vérifier sur le cluster
- ex. `kubectl get storageclass rapide`, `kubectl get configmap X -n ns`, contrôleur Ingress présent…

### Prochaine étape
`server_check.sh …` puis, après accord : `kubectl apply -f <fichier>` et `kubectl rollout status … --timeout=…`
```

Quand il n'y a aucune erreur : garder le verdict ✅ ou ⚠️, la liste des vérifications faites (pour que
l'utilisateur sache ce qui a été couvert), et les suggestions éventuelles — sans fabriquer d'erreur.

## Après l'apply (à rappeler à l'utilisateur)

Un apply réussi prouve que l'API a accepté, pas que l'application tourne. Ordre sûr :
`dry-run=server` → `diff` → `apply` → `kubectl rollout status deploy/X --timeout=120s` → vérifier les
endpoints (`kubectl get endpointslice -l kubernetes.io/service-name=X`). `kubectl wait
--for=condition=Available` peut être satisfait par les anciens pods : préférer `rollout status`.
