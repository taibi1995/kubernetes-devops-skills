---
name: k8s-cluster-ops
description: "Exploiter et administrer un cluster Kubernetes au quotidien (day-2) : bulletin de santé, etcd (santé, défragmentation, alarme NOSPACE, quorum), sauvegarde et restauration d'etcd, certificats kubeadm (échéances, renouvellement, accès d'une personne par CSR), dépréciations d'API avant une montée de version, supervision Prometheus (signaux clés, règles d'alerte, PromQL, cardinalité). À utiliser dès que l'utilisateur veut vérifier l'état d'un cluster, préparer une maintenance ou un upgrade (1.3x vers 1.3y), sauvegarder ou restaurer etcd, récupérer un namespace supprimé, traiter « mvcc: database space exceeded », renouveler des certificats ou réparer « certificate has expired », donner un kubeconfig à un collègue, scanner les API retirées (Pluto, kubent), ou écrire et corriger des alertes PromQL, même s'il ne dit pas « administration ». Pour un pod ou une application en panne, utiliser k8s-incident-debug ; pour relire un manifeste avant apply, k8s-manifest-check."
---

# Exploitation d'un cluster Kubernetes (day-2)

Ce skill couvre le travail d'un administrateur sur un cluster **déjà installé** : savoir s'il va bien, le garder en état et intervenir sans casser la production. Il complète deux autres skills :
- `k8s-incident-debug` : une application ou un nœud est en panne maintenant ;
- `k8s-manifest-check` : un YAML est à relire avant de l'appliquer.

Principe de base : **lire avant d'agir**. Une intervention sur etcd, les certificats ou les pods statiques peut couper l'API de tout le cluster. On commence donc toujours par mesurer l'état, puis on prépare un retour arrière, et seulement ensuite on modifie.

## Choisir la bonne fiche

| Demande | Lire |
|---|---|
| « Le cluster va-t-il bien ? », prise en main d'un cluster, bulletin pour l'équipe | `scripts/bulletin_sante.sh`, puis `references/sante-observabilite-alertes.md` §1 |
| Écrire ou corriger des alertes, une requête PromQL vide ou fausse, un Prometheus saturé | `references/sante-observabilite-alertes.md` |
| etcd lent, `database space exceeded`, quorum perdu, défragmentation | `references/etcd.md` |
| Sauvegarde, restauration, namespace supprimé, plan de reprise | `references/sauvegarde-restauration.md` + `assets/etcd-backup.sh` |
| Échéance ou renouvellement de certificats, `certificate has expired`, accès d'un collègue | `references/certificats-pki-acces.md` |
| Préparer une montée de version, API dépréciées ou retirées, Pluto, kubent | `references/depreciations-montee-version.md` |

Ne lire que la fiche utile.

## Étape 1 : établir où l'on est

Avant toute réponse qui touche au cluster :
1. **Contexte et type de cluster.**
   - Lancer `kubectl config current-context`.
   - Identifier le type de cluster : kubeadm, kind, k3s ou managé (EKS, GKE, AKS).
   - Sur un cluster managé, etcd, les certificats du plan de contrôle et les pods statiques sont gérés par le fournisseur. Le dire, et orienter vers sa procédure au lieu d'inventer des chemins `/etc/kubernetes`.
2. **Versions.** Lancer `kubectl version` et noter la version d'etcd (image du pod etcd). Plusieurs comportements en dépendent :
   - les commandes de etcd 3.6+ ;
   - les pods statiques en 1.37 ;
   - les métriques renommées en 1.36.
3. **État de départ.**
   - Avec un accès au cluster : lancer `scripts/bulletin_sante.sh [--context X]`. Il est strictement en lecture seule et couvre nœuds, réservations, `/readyz`, consommation, pods en anomalie, events, etcd, certificat de l'API et API dépréciées appelées. Code de sortie : 0 = sain, 1 = anomalies, 4 = API injoignable.
   - Sans accès : voir le mode guidé ci-dessous.

### Mode guidé : sans accès au cluster

L'utilisateur exécute, toi tu orientes.

**Contexte**, seulement s'il change la procédure : 3 ou 4 questions au plus, en une seule fois, et jamais ce qu'il a déjà dit.
- **Type de cluster** : kubeadm, k3s, managé. Sur un cluster managé, il n'y a ni etcd ni certificats du plan de contrôle à gérer.
- **Version** de Kubernetes, et d'etcd si on touche à etcd.
- **Nombre de control planes** : cela change le quorum, la restauration et le renouvellement.
- **Existe-t-il une sauvegarde récente ? Y a-t-il une fenêtre de maintenance ?**

**Ensuite, des étapes « lance ça → si X, fais ceci ; sinon, cela »**, en commençant par la lecture seule. Exemple pour etcd :

> **Étape 1** — sur le nœud : `etcdctl … alarm list`
> → si `alarm:NOSPACE` : passe au runbook NOSPACE (étape 2).
> → si la sortie est vide : envoie-moi `etcdctl … endpoint status --cluster -w table`.

Pour une opération lourde (restauration, renouvellement de certificats, montée de version), donne le **plan numéroté complet** d'abord. L'utilisateur l'exécute ensuite étape par étape et colle le résultat des vérifications. Ne passe à l'étape suivante que si la vérification est bonne.

Lire le bulletin avec ses pièges :
- des limits > 100 % sont normales ;
- `kubectl top` indisponible signifie souvent que metrics-server n'est pas installé, pas que le cluster est en panne ;
- l'absence d'events ne prouve rien (ils sont gardés environ 1 h) ;
- une métrique introuvable est peut-être cherchée sur le mauvais composant, ou sous un ancien nom.

## Étape 2 : intervenir sans abîmer

Ces règles viennent des procédures du cours et de la pratique en production :

1. **Toute commande qui modifie se fait avec l'accord explicite de l'utilisateur.** Avant, annoncer ce que la commande change, l'impact attendu (coupure d'API, blocage des écritures etcd) et le retour arrière possible. C'est le cas pour :
   - `defrag`, `compact`, `alarm disarm` ;
   - `snapshot restore` ;
   - `kubeadm certs renew` ;
   - déplacer un manifeste statique ;
   - `systemctl restart kubelet` ;
   - `certificate approve` ;
   - `kubectl replace` de `kubeadm-config`.

   Un cluster est partagé : un geste hâtif transforme une alerte en panne.
2. **Sauvegarde fraîche d'abord.** Avant une restauration, un renouvellement de certificats, une montée de version ou un travail sur etcd, prendre un snapshot de l'état actuel et le vérifier avec `etcdutl`. On ne restaure jamais sans avoir copié ce qu'on va écraser.
3. **Une chose à la fois, avec une vérification entre chaque étape.**
   - Défragmenter un membre etcd à la fois, le leader en dernier.
   - Redémarrer les pods statiques un par un, en attendant que `crictl ps` soit vide puis Running.
   - Monter les workers un par un.
4. **Respecter les pièges connus des outils**, sinon le geste semble réussi alors qu'il a échoué :
   - `etcdctl snapshot status` et `restore` affichent l'aide et sortent en 0 depuis etcd 3.6 : utiliser **etcdutl** ;
   - l'image etcd n'a pas de shell : appeler `kubectl exec … -- etcdctl` directement, sans `sh -c` ;
   - `sudo mv *.yaml` : faire passer le joker par `sudo sh -c '…'` ;
   - restaurer en modifiant le **hostPath**, pas `--data-dir` (sinon etcd démarre vide) ;
   - après le renouvellement des certificats, recopier `admin.conf` vers `~/.kube/config` ;
   - l'alarme NOSPACE ne se lève qu'avec `alarm disarm`.
5. **Ne jamais affaiblir pour faire passer.** Interdits :
   - écrire dans etcd à la main ;
   - signer un certificat avec `ca.key` sortie du nœud ;
   - donner `cluster-admin` à une personne ;
   - supprimer une alerte au lieu de la corriger ;
   - sauter une version mineure ;
   - relever le quota etcd sans chercher pourquoi la base grossit.
6. **Les secrets restent secrets.**
   - Un snapshot etcd ou un export contient tous les Secrets : fichier en 0600, dossier en 0700, copie chiffrée hors du nœud.
   - Ne jamais afficher un Secret décodé ni le contenu d'une clé privée.
7. **Prouver le résultat**, pas seulement l'absence d'erreur :
   - restauration : les UID d'origine sont revenus et l'objet créé après le snapshot a disparu ;
   - certificats : le numéro de série a changé et `check-expiration` affiche environ 1 an ;
   - NOSPACE : `alarm list` est vide et DB SIZE a baissé ;
   - montée de version : `kubectl diff` sans écart et les nœuds Ready.

## Format de réponse

**Bulletin de santé** (prise en main, routine, demande de l'équipe) :
```markdown
## Bulletin de santé : <cluster> — <date>
**Verdict :** ✅ sain / ⚠️ à surveiller / ❌ intervention requise
| Domaine | État | Constat (avec la preuve) |
|---|---|---|
| Nœuds et conditions | | |
| Réservations (requests/allocatable) | | |
| Plan de contrôle (/readyz) | | |
| etcd (santé, leader, taille/quota, alarmes) | | |
| Consommation (top) | | |
| Pods et events | | |
| Certificats (échéance) | | |
| API dépréciées appelées | | |
**Points d'attention :** … **Actions proposées (non exécutées) :** …
```

**Opération planifiée** (restauration, renouvellement, défragmentation, upgrade) : donner un **plan numéroté** qui contient :
- les prérequis : sauvegarde fraîche, fenêtre de maintenance, coupure attendue ;
- pour chaque étape, la commande, ce qu'on doit voir et quoi faire sinon ;
- la vérification finale ;
- le retour arrière.

Attendre l'accord de l'utilisateur avant d'exécuter les étapes qui modifient.

**Alertes et PromQL** : donner la règle complète (`expr`, `for`, `labels.severity`, `annotations.summary` + `runbook_url`), expliquer chaque partie de l'expression et indiquer comment la tester dans Prometheus avant de la déployer.

---
Sources : cours Kubernetes de Stéphane Robert (stephane-robert.info), modules « Observer un cluster » et « Administrer le cluster » (etcd, sauvegarde et restauration, dépréciations d'API, PKI). Les règles ont été reformulées pour ce skill. Version de référence : Kubernetes 1.37, etcd 3.7.
