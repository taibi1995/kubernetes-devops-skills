# Règles stockage, CRD, opérateurs et RBAC

## Sommaire
1. PVC / PV
2. StorageClass
3. Ressources personnalisées (CRD)
4. Opérateurs
5. RBAC dans un manifeste

## 1. PVC / PV
- Chaîne : Pod → PVC (taille + accessMode) → PV → StorageClass (recette d'un PV dynamique).
- `storageClassName` **absent** = classe par défaut ; `""` = pas de provisionnement dynamique (PV statique
  requis) ; une classe inexistante → `ProvisioningFailed storageclass ... not found`.
- **RWO = un seul NŒUD** (plusieurs pods du même nœud peuvent monter) ; **RWOP** = un seul pod ;
  **RWX** demande un stockage partagé (NFS, CephFS…), pas du stockage local.
- `WaitForFirstConsumer` : PVC Pending + event Normal `waiting for first consumer` = **normal** tant
  qu'aucun pod ne le monte.
- Un volume local (local-path, `local:`) attache le pod à son nœud : nœud cordonné ou perdu → pod Pending
  (`didn't match PersistentVolume's node affinity`). Un PV statique `local` exige que le dossier existe sur
  le nœud (`path ... does not exist`).
- Reclaim : **Delete** supprime les données avec le PVC (en ~2 s, sans retour) ; **Retain** garde le PV
  `Released` (réservé par `claimRef`). Pour garder un volume dynamique : patcher le PV en Retain **avant**
  de supprimer le PVC. Supprimer un namespace ne supprime pas un PV Retain.
- Pod non root qui ne peut pas écrire (`Permission denied`) → `securityContext.fsGroup`.
- `accessModes` et `storageClassName` d'un PVC sont immuables ; la taille ne peut qu'augmenter, et seulement
  si `allowVolumeExpansion: true`.

## 2. StorageClass
- Pas de `spec` : champs au premier niveau ; `provisioner` seul obligatoire. Défauts : reclaimPolicy
  Delete, volumeBindingMode **Immediate** si absent.
- **Immuables** : provisioner, parameters, reclaimPolicy, volumeBindingMode → nouvelle classe.
- `Immediate` avec un provisionneur local → `configuration error, no node was specified` →
  WaitForFirstConsumer.
- Classe par défaut : annotation `storageclass.kubernetes.io/is-default-class: "true"`. **Deux classes
  par défaut ne provoquent aucune erreur** (la plus récente gagne ; `get sc` n'en marque qu'une) : lire
  l'annotation.
- Provisionneur absent : aucun Warning, seulement un `Normal ExternalProvisioning` qui dure.
- `mountOptions` n'est pas validé par l'API : c'est le montage qui échoue.

## 3. Ressources personnalisées (CRD)
- L'apiVersion d'une CR = `<groupe>/<version>` lu dans `kubectl api-resources --api-group=<groupe>`.
  `no matches for kind` = CRD absente **ou** mauvais groupe/version. Avec un cache de découverte périmé,
  kubectl affiche à la place `NotFound ... could not find the requested resource` → `kubectl api-resources`.
- Dans un même fichier, CRD puis CR : la CR peut échouer tant que la CRD n'est pas `Established` →
  appliquer la CRD, `kubectl wait --for=condition=Established crd/<pluriel>.<groupe>`, puis la CR.
  (Avec Helm : une CRD dans templates/ + une CR du même type → `resource mapping not found`.)
- Le schéma de la CRD est appliqué par l'API : `Required value`, `should be less than or equal to`,
  `must be of type integer`, `strict decoding error: unknown field`. `kubectl explain <kind>.spec` donne
  les champs (`-required-`).
- `--validate=false` **supprime en silence** les champs inconnus : jamais pour « faire passer ».
- `status` avec la sous-ressource ne s'écrit pas par apply/patch normal (`patched (no change)`).
- `metadata.finalizers` dans un manifeste : l'objet restera bloqué à la suppression si aucun contrôleur ne
  retire la marque.
- **Supprimer une CRD supprime toutes ses ressources dans tous les namespaces**, sans confirmation.

## 4. Opérateurs
- Une CR acceptée sans contrôleur **ne fait rien** (status vide, aucun pod, aucun event) : ce n'est pas
  forcément le YAML qui est faux → vérifier que le contrôleur tourne et ses logs.
- Avant d'installer : matrice de compatibilité avec la version de Kubernetes, activité du dépôt, RBAC
  demandé (alerte : `*` dans verbs/resources, lecture des Secrets de tout le cluster), contenu (CRD,
  webhooks), licence, désinstallation.
- Installer dans l'ordre namespace → CRD → manifeste, fichiers pris **au tag** (pas `main`), images
  épinglées par digest. Une image que l'opérateur compose lui-même s'épingle dans la CR.
- Ne pas modifier les objets créés par l'opérateur (StatefulSet, Service…) : il les réconcilie, la
  modification est annulée. On modifie la CR.
- Supprimer la CR garde les PVC, les Secrets écrits à la main et les objets propres à l'opérateur.

## 5. RBAC dans un manifeste
- Role (un namespace) / ClusterRole (cluster) ; RoleBinding / ClusterRoleBinding vers un `subjects`
  (ServiceAccount avec son namespace).
- La ressource d'une CR se nomme `<pluriel>` dans le groupe de la CRD (`apiGroups: ["atelier.exemple"]`).
  Le groupe core s'écrit `""`.
- Un `Forbidden` donne le verbe, la ressource, le groupe et le namespace exacts à ajouter.
  Vérifier : `kubectl auth can-i <verbe> <ressource>.<groupe> -n <ns> --as=system:serviceaccount:<ns>:<sa>`.
- Signaux d'alerte en revue : `verbs: ["*"]`, `resources: ["*"]`, `secrets` en lecture à l'échelle du
  cluster, `escalate`/`bind`/`impersonate`, binding vers `system:authenticated`.
- Un ServiceAccount référencé par un pod doit exister **avant** : sinon le ReplicaSet ne crée aucun pod
  (`FailedCreate ... serviceaccount "x" not found`).
