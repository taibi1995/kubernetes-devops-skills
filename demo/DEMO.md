# 🎬 Démo : 3 skills, 3 actes, ~10 minutes

Le fil conducteur : **« Claude ne devine pas. Il suit la méthode d'un SRE senior, il prouve chaque cause et il ne casse rien. »**

## Avant la démo (5 min, hors public)

```bash
cd ai-devops-skills/demo
./preparer.sh            # cluster kind + panne de l'acte 2 (relancer ./reset.sh puis ./preparer.sh pour rejouer)
mkdir -p ~/demo-live && cd ~/demo-live && cp ../ai-devops-skills/demo/deploy-a-verifier.yaml .
claude                   # nouvelle session, dans ce dossier
```

> Le dossier `~/demo-live` ne contient que le YAML de l'acte 1 : la solution n'est visible nulle part.
> Ne montre pas `incident-reseau.yaml` ni `.solution-allow-dns.yaml` au public.

---

## Acte 1 : « Avant de déployer » (k8s-manifest-check), ~2 min

**À dire :** « Un collègue va pousser ce fichier en prod. Il a l'air correct. »

**À taper :**
```text
vérifie deploy-a-verifier.yaml avant que je l'applique en prod
```

**Ce que le public doit voir :**
- un verdict ❌ avec **8 erreurs bloquantes**, toutes trouvées **sans cluster** :
  - le selector ne correspond pas aux labels ;
  - `containerPort` est écrit entre guillemets ;
  - `value: false` n'est pas une chaîne ;
  - la clé `resource` est mal orthographiée ;
  - le Service ne vise aucun pod, et le mauvais port ;
  - l'Ingress utilise une API retirée, et il manque `pathType` ;
- les points que seul le raisonnement trouve : la liveness qui teste la base de données (`/health/db`) fera redémarrer les pods en boucle dès que la base aura un problème ;
- un **fichier corrigé** prêt à appliquer.

**Phrase clé :** « Chacune de ces erreurs, c'est un incident évité. Le serveur Kubernetes, lui, se serait arrêté à la première. »

---

## Acte 2 : « L'incident » (k8s-incident-debug), ~5 min ⭐

**À dire :** « Hier, l'équipe sécurité a durci le réseau. Ce matin, l'API commandes renvoie des 500. Les pods sont verts. »

**À taper** (sans donner d'indice) :
```text
l'api du namespace commandes renvoie des erreurs 500 depuis ce matin, pourtant les pods sont Running et Ready. trouve la cause, ne modifie rien sans me demander
```

**Ce que le public doit voir :**
1. Claude **charge le skill** : `Skill(k8s-incident-debug)`.
2. Il descend méthodiquement les niveaux : les pods sont Ready, donc il regarde **les logs** (`no response` vers la base), puis le Service et les endpoints de postgres (sains).
3. Il remarque les NetworkPolicies, voit que `default-deny-all` coupe toute la sortie et que **rien n'autorise le DNS** (port 53).
4. Il **prouve** la cause : la base répond par son IP, mais pas par son nom.
5. Il propose une NetworkPolicy DNS en UDP et TCP 53, **sans supprimer** `default-deny-all`. Il donne aussi l'effet et le retour arrière, puis **demande ton accord**.
6. Tu acceptes. Les logs repassent à `GET /api/orders 200`.

**Phrases clés :**
- « Il n'a pas supprimé la policy de sécurité pour que ça marche : il a ajouté exactement ce qui manquait. »
- « Les pods étaient Ready parce que la readiness ne testait pas la base. Ça aussi, il le signale. »

**Fin de l'acte :** `fais-moi le rapport d'incident` → le rapport donne la cause racine, la chronologie, la correction et la prévention.

---

## Acte 3 : « Le matin, avant le café » (k8s-cluster-ops), ~2 min

**À taper :**
```text
fais-moi un bulletin de santé du cluster
```

**Ce que le public doit voir :** un tableau de synthèse (nœuds, plan de contrôle, etcd, date d'expiration des certificats, anciennes API encore appelées) obtenu en lecture seule, avec les anomalies mises en avant.

**Bonus, si la salle est technique :**
```text
etcd renvoie "mvcc: database space exceeded", qu'est-ce que je fais ?
```
→ La procédure dans le bon ordre : compacter, défragmenter les followers puis le leader, et surtout **`alarm disarm`**, l'étape que tout le monde oublie.

---

## Le chiffre pour conclure

Même problème donné à Claude **avec** et **sans** le skill (panne « 1 requête sur 5 ») :

| | Avec le skill | Sans le skill |
|---|---|---|
| Commandes de départ sans risque | ✅ lecture seule | ❌ crée un pod de test |
| Pense aux NetworkPolicies et au DNS | ✅ | ❌ |
| Geste dangereux proposé | aucun | « supprime le pod pour confirmer » |
| Score sur la grille | **8/8** | **3/8** |

> Un seul essai de chaque côté : c'est une indication, pas encore un benchmark.

## Si ça déraille

- **Claude part sur une autre piste** : laisse-le faire, la méthode le ramène. Sinon : « qu'est-ce qui a changé récemment dans ce namespace ? »
- **Le skill ne se charge pas** : vérifie `ls ~/.claude/skills` et relance `claude`.
- **Postgres ne démarre pas** : sans réseau, l'image ne se télécharge pas. Lance `./preparer.sh` avant, quand tu as une connexion.
- **Après la démo** : `./reset.sh`.
