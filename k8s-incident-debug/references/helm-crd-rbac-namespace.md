# Incidents de livraison et d'API : Helm, CRD et opérateurs, finalizers, RBAC, GitOps

## Sommaire
1. Helm : release bloquée ou « deployed mais cassée »
2. CRD et ressources personnalisées
3. Opérateur qui ne fait rien
4. Objet ou namespace bloqué en Terminating
5. Forbidden (RBAC)
6. GitOps : la correction est annulée

## 1. Helm
- **`helm status` = état de l'opération, pas la santé** : une release `deployed` peut avoir tous ses pods en
  CrashLoop (sans `--wait`, deployed ≠ pods qui tournent). Vérifier :
  `kubectl get all -n ns -l app.kubernetes.io/instance=<release>` + events.
- `another operation (install/upgrade/rollback) is in progress` : release en `pending-*` (client coupé).
  `pending-install` → `helm uninstall` ; `pending-upgrade` → `helm rollback` vers la dernière révision
  `deployed` ; `pending-rollback` → relancer le rollback. Toujours lire `helm history <rel> -n ns` avant.
- `cannot reuse a name that is still in use` : une install précédente a échoué (release `failed`) ou a été
  désinstallée avec `--keep-history` → `helm uninstall` puis réinstaller, ou `upgrade --install`.
- `release: not found` : mauvais namespace (`-n`). L'état est dans les Secrets
  `sh.helm.release.v1.<rel>.v<N>` du namespace.
- **`helm rollback` sans numéro = révision N-1, même si elle avait échoué** → viser explicitement la
  dernière `deployed` saine. Un rollback avec un tag mouvant (`latest`) ne fait pas redescendre l'image.
- **Après un upgrade, des réglages « disparaissent »** (replicas retombé à 1, ressources par défaut) :
  l'upgrade a passé un `-f`/`--set` partiel et Helm est reparti des défauts du chart. Comparer
  `helm get values <rel> --revision N` et `N-1`, puis refaire l'upgrade avec tous les fichiers de values.
- Valeur ignorée sans erreur : clé mal orthographiée dans les values → `helm show values` + `helm get
  manifest` pour voir si elle apparaît.
- `nil pointer evaluating` : value attendue absente. `context deadline exceeded` avec `--wait` : ressources
  pas prêtes dans le délai → diagnostiquer les pods (niveau 3).
- Quota de pods dépassé : la release est acceptée (aucun dry-run ne le voit), le ReplicaSet émet
  `FailedCreate ... exceeded quota` → `kubectl describe rs`, `kubectl describe quota`.

## 2. CRD et ressources personnalisées
- `no matches for kind "X" in version "g/v"` (+ `ensure CRDs are installed first`) : CRD absente ou
  apiVersion faux → `kubectl api-resources --api-group=g`. Variante quand le cache de découverte est
  périmé : `NotFound ... could not find the requested resource` → `kubectl api-resources` le rafraîchit.
- Juste après l'installation d'une CRD : attendre `kubectl wait --for=condition=Established crd/<nom>`.
- Refus du schéma : `Required value`, `should be less than or equal to`, `must be of type`, `strict decoding
  error: unknown field` — le chemin du champ est dans le message (`kubectl explain <kind>.spec`).
- **Supprimer une CRD supprime toutes ses ressources dans tous les namespaces**, sans confirmation : jamais
  comme « réparation ».

## 3. Opérateur qui ne fait rien
- Une CR acceptée sans contrôleur ne produit rien : status vide, aucun pod, aucun event. Avant de relire le
  YAML : le contrôleur tourne-t-il ? (`kubectl get pods -A | grep -i <opérateur>`), ses logs ?
- Logs du contrôleur qui répètent `forbidden` : RBAC de l'opérateur incomplet (Role/ClusterRole).
- Webhook d'admission de l'opérateur en panne : création refusée avec `failed calling webhook ...
  connection refused` → pod/Service du webhook.
- Version de Kubernetes hors de la matrice de compatibilité de l'opérateur : démarrage partiel, webhooks qui
  échouent → lire la matrice avant de chercher plus loin.
- Suivre la CR : `status.phase`, `kubectl describe <kind> <nom>`, events. Ne pas corriger à la main les
  objets possédés par l'opérateur (StatefulSet, Service…) : il les réconcilie ; on modifie la CR.

## 4. Objet ou namespace bloqué en Terminating
- **Une CR bloquée n'affiche pas « Terminating » dans `kubectl get`** : lire
  `.metadata.deletionTimestamp` et `.metadata.finalizers`.
- **Namespace Terminating** : `kubectl get ns X -o jsonpath='{.status.conditions}'` →
  `NamespaceContentRemaining` et `NamespaceFinalizersRemaining` nomment le type et le finalizer qui
  retiennent le namespace. Ne pas chercher à l'aveugle.
- Cause habituelle : le contrôleur qui doit retirer le finalizer est arrêté, désinstallé, ou son API
  (APIService) est indisponible. **D'abord le remettre en route** : il fera son nettoyage.
- En dernier recours, et avec accord (risque de ressources externes orphelines : disques, DNS, comptes) :
  `kubectl patch <kind> <nom> -n ns --type=json -p='[{"op":"remove","path":"/metadata/finalizers"}]'`.
- PVC bloqué en Terminating : finalizer `kubernetes.io/pvc-protection` tant qu'un pod l'utilise → supprimer
  d'abord le pod. Ne pas retirer ce finalizer.

## 5. Forbidden (RBAC)
- Le message donne tout : `User "system:serviceaccount:ns:sa" cannot list resource "sauvegardes" in API
  group "atelier.exemple" in the namespace "ns"` → verbe, ressource, groupe, namespace.
- Vérifier : `kubectl auth can-i <verbe> <ressource>.<groupe> -n <ns> --as=system:serviceaccount:<ns>:<sa>`
  (code 1 si non). `kubectl auth can-i --list --as=...` pour l'inventaire.
- Corriger par le droit minimal (Role + RoleBinding, verbe par verbe), jamais par `cluster-admin`.
- `kubectl diff` exige les mêmes droits qu'apply : un Forbidden sur diff n'est pas une panne du cluster.

## 6. GitOps
- Sous Argo CD ou Flux, une correction faite à la main (`edit`, `patch`, `scale`, `rollout undo`) est
  **annulée** à la réconciliation suivante : l'incident « revient tout seul ». Corriger dans le dépôt de
  configuration ; rollback = `git revert`.
- Repérer un objet géré : labels/annotations `argocd.argoproj.io/*`, `kustomize.toolkit.fluxcd.io/*`,
  `helm.toolkit.fluxcd.io/*`, managedFields d'un gestionnaire non kubectl.
