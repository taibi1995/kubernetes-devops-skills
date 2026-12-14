# Pièges YAML et pièges d'application (apply, patch, namespace)

## Sommaire
1. Syntaxe YAML
2. Typage implicite (le piège le plus sournois)
3. Structure d'un manifeste
4. Sémantique d'apply (3-way merge, HPA, server-side)
5. Corriger un objet : fichier, set, patch, edit
6. Dossiers, prune, delete
7. Namespace

## 1. Syntaxe YAML
- Indentation par **espaces uniquement** ; une tabulation casse le fichier.
- Un élément de liste commence par `- ` ; tout ce qui appartient au même élément est aligné sous le
  premier caractère après le tiret. Un tiret de trop ou de moins change la structure sans erreur visible
  (c'est l'origine du piège ET/OU des NetworkPolicies).
- `clé: valeur` exige un espace après `:`. Une chaîne qui contient `: ` ou commence par `*`, `&`, `!`,
  `{`, `[`, `%`, `@`, `` ` `` doit être quotée.
- **Clé dupliquée** dans un même bloc : la dernière gagne, la première disparaît sans message.
- Plusieurs objets dans un fichier : séparés par `---` ; apply les traite dans l'ordre (ConfigMap,
  Secret, ServiceAccount avant le workload ; CRD avant ses ressources ; Namespace en tête).
- Les `{}` générés par `--dry-run=client -o yaml` (`strategy: {}`, `resources: {}`, `status: {}`)
  peuvent être supprimés.

## 2. Typage implicite
Le parseur devine le type d'une valeur non quotée. L'API attend des **chaînes** pour : `env[].value`,
labels, annotations, `data` / `stringData` d'une ConfigMap ou d'un Secret, éléments de `command`/`args`.

| Écrit | Lu comme | Conséquence |
|---|---|---|
| `value: 8080` | nombre | `cannot unmarshal number into Go struct field EnvVar...value of type string` |
| `actif: yes` / `on` / `true` | booléen | refus (label, env, data) ; `yes` devient `true` |
| `tag: 1.10` | flottant 1.1 | la version change silencieusement (Helm values) |
| `version: 1.0` | 1.0 → `1` selon l'outil | idem |
| `code: 0755` | octal | valeur inattendue |
| `date: 2026-01-01` | date | refus si chaîne attendue |
| `valeur: ~` ou vide | null | champ absent |
→ Dans le doute, quoter. `--set-string` pour Helm.

## 3. Structure d'un manifeste
- Quatre clés : `apiVersion`, `kind`, `metadata` (name, namespace, labels), `spec` — ou `data` /
  `stringData` / `binaryData` pour ConfigMap et Secret (pas de `spec`). Une StorageClass n'a pas de `spec`
  non plus (champs au premier niveau).
- Noms : RFC 1123 (minuscules, chiffres, `-`, `.`, 253 car. ; 63 pour un Service ou un label).
- Labels à trois endroits pour un Deployment : metadata (pour retrouver l'objet), `spec.selector` et
  `spec.template.metadata.labels` — ces deux derniers doivent concorder (refus sinon).
- `containerPort` ne publie rien : il documente. Le port réel est celui où l'application écoute.

## 4. Sémantique d'apply
- `create` est impératif (`AlreadyExists` au 2e passage), `apply` est déclaratif et rejouable
  (`created` / `configured` / `unchanged`). Ce qui doit survivre va dans un fichier Git + apply.
- **3-way merge** (annotation last-applied, fichier, objet vivant) : un champ présent dans l'annotation mais
  retiré du fichier est **supprimé** ; un champ jamais décrit par le fichier (posé à la main) est conservé.
- **HPA** : un fichier qui fixe `replicas` écrase l'autoscaler à chaque apply. Retirer `replicas` du
  fichier PUIS `kubectl apply set-last-applied -f fichier` sur l'objet existant (sinon `replicas`
  retombe à 1 au prochain apply).
- **Server-side apply** (`--server-side`) : chaque champ a un propriétaire (field manager). Conflit :
  `Apply failed with 1 conflict: conflict with "kubectl" ... .spec.replicas` → retirer le champ, aligner
  la valeur ou `--force-conflicts` en connaissance de cause. En CI : `--field-manager=<pipeline>`.
  Un seul mode par objet.
- Avertissement `missing the kubectl.kubernetes.io/last-applied-configuration annotation` : objet créé par
  `create` ; sans gravité, l'annotation est posée au premier apply.
- `rollout undo` ne met pas à jour last-applied : le prochain apply repart du fichier (Git fait foi).

## 5. Corriger un objet
1. Modifier le **fichier** puis apply — le seul moyen sans dérive.
2. `kubectl set image` — rapide, mais le fichier n'est plus la vérité.
3. **`kubectl patch --type merge` sur une liste remplace TOUTE la liste** : patcher `containers` avec un
   seul champ fait perdre ports, resources, probes, sans avertissement. Préférer `--type strategic`
   (défaut) ou `--type json` avec un chemin précis.
4. `kubectl edit` — dérive, écrasée au prochain apply ; interdit sous GitOps.

## 6. Dossiers, prune, delete
- `kubectl apply -f dossier/` **sans `-R` ignore les sous-dossiers sans erreur** : déploiement partiel.
- Retirer un fichier ne supprime pas l'objet. `--prune` (alpha, dangereux) exige `-l` ou `--all` ;
  toujours le tester en `--dry-run=server` depuis le dossier racine.
- `kubectl delete -f` / `-R` : ni confirmation ni corbeille.

## 7. Namespace
- Trois sources : `metadata.namespace`, `-n`, le contexte courant. Le plus sûr : l'écrire dans le fichier
  (un `-n` contradictoire est alors refusé au lieu de déployer au mauvais endroit).
- Un objet sans namespace dans un fichier part dans le namespace du contexte : vérifier
  `kubectl config get-contexts`.
- Le namespace doit exister avant (`namespaces "x" not found`) ; ni Kustomize (`namespace:`) ni un apply
  ne le créent, `helm --create-namespace` oui.
- Les références (ConfigMap, Secret, PVC, ServiceAccount, Secret TLS d'un Ingress) se résolvent **dans le
  namespace de l'objet** qui les cite.
