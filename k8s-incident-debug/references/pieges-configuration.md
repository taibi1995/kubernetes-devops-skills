# Pièges de configuration qui provoquent des incidents

Ces erreurs ont un point commun : **la ressource est acceptée sans message clair**, et c'est le comportement observé qui ne correspond pas à ce qui était attendu.

## ConfigMap et Secret

- **`CreateContainerConfigError`** : le ConfigMap, le Secret ou **la clé** référencés sont introuvables. Ils doivent être dans **le même namespace** que le pod. Le pod démarre tout seul dès que la ressource apparaît.
- **Variable vide** : mauvais nom de clé. Avec `envFrom`, les clés dont le nom n'est pas un identifiant valide sont **ignorées sans erreur**.
- **La configuration n'est pas prise en compte après une modification :**

| Méthode d'injection | Mise à jour automatique ? |
|---|---|
| `env` / `envFrom` | **Non** : il faut `kubectl rollout restart deployment/<d>` |
| Volume normal | Oui, après une propagation qui peut prendre jusqu'à environ 2 min |
| Volume avec `subPath` | **Non** |

- Un volume monté **masque** les fichiers qui existaient déjà dans le répertoire cible.
- Un ConfigMap ou Secret `immutable: true` ne peut plus être modifié : on crée une nouvelle version et on fait pointer le Deployment dessus.
- Si `env` et `envFrom` définissent la même variable, c'est `env` qui l'emporte.
- Les valeurs dans `data` sont des chaînes : `"100"`, `"true"`.
- Un Secret est seulement encodé en base64, pas chiffré. Ne jamais afficher sa valeur décodée dans une réponse ou un rapport d'incident.
- Un Kustomize `configMapGenerator` ajoute un hash au nom. C'est voulu, pour déclencher un rollout quand la config change : ne pas le désactiver.

## Labels et selectors

- **Service sans Endpoints** : son selector ne correspond pas aux labels des pods. Aucune erreur n'est affichée.
- Dans un Deployment, `selector.matchLabels` doit correspondre exactement à `template.metadata.labels`.
- **Le selector d'un Deployment est immuable.** La seule façon de le changer est de supprimer puis recréer le Deployment, ce qui coupe le service : demande confirmation.
- `kubectl create service` génère souvent un selector faux. Préfère `kubectl expose`.

## Pièges YAML

- Les mots nus `y`, `n`, `yes`, `no`, `on`, `off`, `true`, `false` sont lus comme des booléens. Ils provoquent `cannot unmarshal bool into ... of type string` sur un nom ou une valeur. `null` provoque `Required value`. Exemple classique : le code pays `no` (Norvège). La solution est de mettre des guillemets.
- Indentation : 2 espaces, jamais de tabulations.
- Un champ placé au mauvais niveau est **ignoré sans erreur**. Vérifie l'emplacement avec `kubectl explain <ressource>.<chemin> --recursive`.

## Ressources CPU et mémoire

- Les `requests` servent au scheduler (et peuvent mettre un pod en Pending). Les `limits` sont appliquées par le kubelet.
- Dépasser la limite **CPU** provoque un ralentissement (throttling). Dépasser la limite **mémoire** provoque un OOMKilled.
- `requests` doit être ≤ `limits`. `--dry-run=client` ne détecte pas cette erreur, **`--dry-run=server` oui**.
- Un ResourceQuota sur le CPU ou la mémoire **sans LimitRange** fait refuser les pods qui ne déclarent pas de limits (event FailedCreate).

## Probes

| Probe | En cas d'échec |
|---|---|
| liveness | Le conteneur est **redémarré** |
| readiness | Le pod est **retiré des Endpoints**, sans redémarrage |
| startup | Les deux autres probes sont suspendues tant que le démarrage n'a pas réussi |

Une liveness trop agressive provoque des redémarrages en boucle. Un mauvais path ou port de readiness donne un Service muet.

## Rollouts

- Seul un changement de `.spec.template` crée une nouvelle révision. `kubectl scale` n'en crée pas.
- **Un rollout bloqué (`ProgressDeadlineExceeded`) n'est pas annulé automatiquement.** Les anciens pods continuent de servir : `kubectl rollout undo deployment/<d>` rétablit la version précédente.
- Un rollback est impossible tant que le Deployment est en pause : faire d'abord `kubectl rollout resume`.
- `revisionHistoryLimit: 0` interdit tout rollback.
- L'annotation `kubernetes.io/change-cause` persiste d'une révision à l'autre : il faut la réécrire avec `--overwrite` à chaque déploiement, sinon l'historique affiche la même raison partout.
- Commandes : `kubectl rollout status|history|undo [--to-revision=N]|restart deployment/<d>`.

## Namespaces

- Une ressource créée dans le mauvais namespace (souvent `default` parce que `-n` a été oublié) **ne produit aucune erreur** : elle est simplement invisible là où on la cherche. Commence par `kubectl get <ressource> -A`.
- Un namespace bloqué en `Terminating` est dû à des finalizers non résolus. Pour lister ce qui reste : `kubectl api-resources --verbs=list --namespaced -o name | xargs -n1 kubectl get --show-kind --ignore-not-found -n <ns>`.
- Un namespace n'isole **pas** le réseau (il faut des NetworkPolicies) ni les ressources des nœuds (risque de « voisin bruyant »).

## Valider avant d'appliquer un correctif

```bash
kubectl apply --dry-run=client -f fix.yaml   # vérifie la forme
kubectl apply --dry-run=server -f fix.yaml   # vérifie le sens (admission, quotas, requests ≤ limits)
kubectl diff -f fix.yaml                     # montre ce qui va changer (code retour 1 dès qu'il y a une différence)
```
Checklist : bon namespace, labels cohérents (Deployment, template, Service), image et tag, port et targetPort, requests ≤ limits, path et port des probes, même nom entre `volumes` et `volumeMounts`.
