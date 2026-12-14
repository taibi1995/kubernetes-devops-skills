# Niveau 3 (suite) : Jobs et CronJobs, probes, ressources, init containers, arrêt

## Sommaire
1. Job en échec
2. CronJob qui ne tourne pas (ou trop)
3. Probes qui provoquent la panne
4. Lenteur sans erreur, OOM, resize
5. Init containers et sidecars
6. 503 pendant un déploiement, arrêts lents
7. Pod sans shell, exec refusé

## 1. Job en échec
- `kubectl get job X -o jsonpath='{.status.conditions[?(@.type=="Failed")].reason}'` :
  `BackoffLimitExceeded` (backoffLimit+1 pods en échec) ou `DeadlineExceeded` (activeDeadlineSeconds).
- Logs de toutes les tentatives : `kubectl logs -l job-name=X --prefix` (restartPolicy Never garde un pod
  par tentative ; OnFailure relance dans le même pod).
- Plus de pods ni de logs : `ttlSecondsAfterFinished` trop court les a supprimés → logs centralisés.
- **Un Job Failed ne repart jamais et son template est immuable** : corriger le manifeste, supprimer le Job,
  le recréer (un export `-o yaml` contient `selector` et `controller-uid` à retirer). Jamais
  `kubectl replace --force` (supprime puis échoue → Job perdu).
- La DURATION d'un Job Failed continue de grandir : normal (pas de completionTime).

## 2. CronJob
- Pas d'exécution : `suspend: true` ; `schedule` valide mais faux (5 champs, heure du contrôleur = souvent
  UTC → `timeZone`) ; `startingDeadlineSeconds` dépassé (exécution sautée) ; `concurrencyPolicy: Forbid`
  avec un Job précédent encore actif.
- Exécutions qui se chevauchent / doublons : `concurrencyPolicy` absent = Allow.
- Historique vide : TTL du Job plus court que l'intervalle ; failedJobsHistoryLimit 1 par défaut.
- Tester tout de suite : `kubectl create job test-$(date +%s) --from=cronjob/X`.
- Retrouver les Jobs d'un CronJob : leurs ownerReferences (`kubectl get jobs -o
  custom-columns=NAME:.metadata.name,OWNER:.metadata.ownerReferences[0].name`).

## 3. Probes qui provoquent la panne
- **CrashLoop d'une app « lente, pas morte »** : events `Unhealthy: Liveness probe failed ... connection
  refused` puis `Killing: Container X failed liveness probe, will be restarted` ; `logs --previous`
  s'arrête pendant l'initialisation. Tolérance = initialDelay + failureThreshold × periodSeconds trop courte
  → ajouter une **startupProbe** (ex. 30 × 5 s). Ne pas supprimer la liveness.
- **Redémarrages de tous les pods en même temps** quand la base tombe : la liveness teste une dépendance
  externe → la déplacer dans la readiness.
- Pod `Running 0/1` jamais Ready, pas de redémarrage : readiness qui échoue (port, chemin, `statuscode:
  404`). L'endpoint reste `ready:false` :
  `kubectl get endpointslice -l kubernetes.io/service-name=X -o jsonpath='{.items[0].endpoints[*].conditions}'`.
- `timeoutSeconds` à 1 s par défaut : échecs intermittents sous charge.
- `connection refused` = rien n'écoute sur ce port ; `statuscode: 500` = l'app répond mal.

## 4. Lenteur sans erreur, OOM, resize
- **Throttling CPU** : application lente, aucun event, aucun redémarrage → comparer la limite
  (`cat /sys/fs/cgroup/cpu.max` dans le conteneur) à l'usage (`kubectl top pod`, demande metrics-server).
- OOMKilled 137 : `lastState.terminated.reason`. Limite effective : `/sys/fs/cgroup/memory.max`.
- QoS (`.status.qosClass`) : BestEffort est évincé en premier sous pression mémoire, puis les pods qui
  dépassent leurs requests.
- **Resize en place** (stable 1.35) : `kubectl patch pod X --subresource resize --patch
  '{"spec":{"containers":[{"name":"app","resources":{...}}]}}'`. `PodResizePending` reason `Deferred` =
  nœud plein ; une baisse sous l'usage n'est pas appliquée (`PodResizeInProgress` reste True).
- `Pending Insufficient memory` alors que le nœud est presque vide = les **requests** sont trop grosses.

## 5. Init containers et sidecars
- `Init:0/2` figé : un init container attend sans fin (boucle non bornée) — logs : `kubectl logs P -c
  <init>`. Un log vide ne prouve rien ; c'est le compteur `Init:x/y` qui dit où on en est.
- `Init:Error` / `Init:CrashLoopBackOff` : `kubectl logs P -c <init> --previous`.
- Distinguer dans les logs d'une attente : `bad address 'db'` = DNS (Service absent) ; `Connection refused`
  = Service sans pod prêt.
- `Defaulted container "app" out of: ...` n'est pas une erreur : ajouter `-c`.
- On ne peut pas ajouter un conteneur à un pod existant (`pod updates may not add or remove containers`).

## 6. 503 pendant un déploiement, arrêts lents
- **Quelques 503 à chaque rolling update** : pas de `preStop` (le retrait de l'endpoint et le SIGTERM sont
  simultanés) → `lifecycle.preStop.sleep.seconds: 5`.
- **Pods qui mettent 30 s à s'arrêter** (Terminating long, rollouts lents) : le PID 1 ignore SIGTERM
  (`sh -c`, `sleep`) → SIGKILL après `terminationGracePeriodSeconds`. Corriger l'image (`exec`, tini).
- Config modifiée mais rien ne change : `env`/`envFrom` figés → `kubectl rollout restart`. Un `rollout
  undo` ne restaure pas une ConfigMap patchée.
- Un `kubectl apply -k` / la CI / GitOps réécrit un `scale` ou un `undo` manuel : corriger dans Git.
- `kubectl logs deploy/x` pendant un rollout peut lire le pod qui s'arrête → `-l app=x --prefix`.

## 7. Pod sans shell, exec refusé
- `executable file not found in $PATH` (image distroless) → `kubectl debug -it P --image=busybox
  --target=<conteneur>` (conteneur éphémère, partage les processus, le pod n'est pas recréé).
- `container not found` juste après debug : le conteneur éphémère n'a pas encore démarré.
- `Forbidden` sur exec : RBAC → `kubectl auth can-i create pods/exec -n ns`.
- **Running mais inaccessible** en 3 tests : (1) IP du pod depuis un pod client ; (2) `describe svc`
  (Selector vs `--show-labels`, endpoints) ; (3) nom du Service depuis un autre pod.
- Un code HTTP 200 avec `"code":500` dans le corps : lire le corps, pas seulement le statut.
