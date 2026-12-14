# Niveau 3 : CrashLoopBackOff, Error, OOMKilled

`CrashLoopBackOff` n'est pas une phase du pod, c'est un **état d'attente du conteneur**. La phase du pod peut rester `Running` pendant ce temps. Après chaque plantage, le kubelet attend de plus en plus longtemps avant de relancer : immédiatement, puis 10 s, 20 s, 40 s, 80 s, 160 s, et au maximum 300 s. Le compteur repart à zéro après 10 min sans plantage. Depuis la 1.35, un administrateur peut abaisser ce plafond (`crashLoopBackOff.maxContainerRestartPeriod`).

## Méthode en 4 étapes

```bash
# 1. Repérer
kubectl get pods -A | grep -E 'CrashLoop|Error|BackOff'
# 2. Logs de l'exécution qui a planté
kubectl logs <pod> -n <ns> --previous [-c <conteneur>]
# 3. Description
kubectl describe pod <pod> -n <ns>      # Last State, Exit Code, Events, Command/Args, Env, Mounts
# 4. Après correction : RESTARTS doit cesser d'augmenter
kubectl get pods -n <ns> -w
```

Dans les logs, cherche : `Exception`, `Error`, `panic`, `Traceback`, `connection refused`, `permission denied`, `no such file`, `OOM`.

## Les 6 causes fréquentes

| # | Cause | Indice | Correctif |
|---|---|---|---|
| 1 | Erreur applicative | Exception, panic ou segfault dans les logs, exit 1 | Corriger le code ou la config, redéployer |
| 2 | Configuration manquante | Variable d'env absente, fichier de config introuvable | Ajouter ou corriger le ConfigMap/Secret, vérifier les noms de clés et le chemin de montage |
| 3 | OOMKilled | `Last State: Terminated, Reason: OOMKilled`, exit 137, **logs souvent vides** | Augmenter `limits.memory` après avoir vérifié la consommation réelle. Une fuite mémoire se corrige dans le code. |
| 4 | Probe mal configurée | Events `Unhealthy` puis `Killing ... failed liveness probe` | Augmenter `initialDelaySeconds` ou `timeoutSeconds`, ajouter une `startupProbe`, corriger path et port |
| 5 | Commande ou entrypoint invalide | Exit 126/127, ou 128 StartError | Corriger `command:` et `args:`, ou le tag de l'image |
| 6 | Dépendance externe indisponible | `connection refused`, timeout vers la base ou l'API | Diagnostiquer la dépendance (Service, Endpoints, pod de la base). Envisager un init container qui attend la dépendance. |

## Codes de sortie

| Code | Signification | Où lire la cause |
|---|---|---|
| 0 | Sortie normale. Avec `restartPolicy: Always`, le conteneur est relancé quand même, ce qui est un piège classique pour un script qui se termine. | Commande du conteneur |
| 1 | Erreur applicative générique | Logs |
| 2 | Mauvais usage d'une commande shell | `command:` / `args:` |
| 126 | Fichier non exécutable (le shell a démarré) | Logs |
| 127 | Commande introuvable (le shell a démarré) | Logs : `sh: xxx: not found` |
| 128 | **StartError** : le runtime n'a jamais pu lancer le processus | `kubectl get pod <p> -o jsonpath='{.status.containerStatuses[0].state.terminated.message}'` |
| 137 | SIGKILL (128+9) : **souvent** un OOMKill, mais pas toujours | `describe` → Reason OOMKilled ? |
| 139 | SIGSEGV : segfault | Logs, bug natif |
| 143 | SIGTERM : arrêt gracieux demandé | Normal lors d'un rollout ou d'une suppression |

Formule : un code supérieur à 128 correspond au signal (code − 128).

## Quand les logs sont vides

L'arbre de décision :
1. `logs --previous` montre un message ? Lis l'erreur.
2. Sinon, exit 128 ? Lis le champ `state.terminated.message` (erreur du runtime, par exemple `OCI runtime create failed`).
3. Sinon, exit 137 ? Cherche `Reason: OOMKilled` dans describe.
4. Sinon, des events `Unhealthy` puis `Killing` ? C'est la liveness probe qui tue un conteneur pourtant fonctionnel.
5. Sinon, relis dans describe : Command, Args, Env, Mounts.

Règle : **126/127 → lire les logs ; 128 → lire le message ; 137 → chercher OOMKilled.** Les codes 126 et 127 supposent qu'un shell a démarré. Si l'image appelle le binaire directement, sans shell, c'est un 128.

## Cas particuliers

- **`Init:CrashLoopBackOff`** : c'est un init container qui plante. Utilise `kubectl logs <pod> -c <init> --previous`. Le pod affiche `Init:0/1` tant que les init containers n'ont pas tous réussi.
- **Liveness trop agressive** sur une application lente à démarrer : elle provoque des redémarrages en boucle. La solution est une `startupProbe`, pas la suppression de la liveness.
- **Readiness qui échoue** : le pod n'est **pas** redémarré mais il est retiré des Endpoints. Le symptôme est alors réseau (Service muet) : voir le niveau 4.
- **`CreateContainerConfigError`** (pas de crash, le conteneur n'est jamais créé) : un ConfigMap, un Secret ou une clé référencés sont introuvables dans le namespace du pod. Voir `pieges-configuration.md`.
- Pod multi-conteneur : précise toujours `-c <conteneur>`.

## Vérification

Le pod est `Running` et `READY 1/1`, **RESTARTS n'augmente plus** après au moins un cycle de backoff, et l'application répond (curl ou port-forward). Pour un Deployment : `kubectl rollout status deployment/<d>`, puis le nombre de replicas disponibles.
