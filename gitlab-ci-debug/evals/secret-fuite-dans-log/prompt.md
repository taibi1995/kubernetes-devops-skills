---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

on a un souci, en relisant le log du job "release" (projet interne, une vingtaine de devs ont accès) je vois ça :

```
$ curl -v -H "PRIVATE-TOKEN: glpat-Xq7rTb2LmN9vKc4W" https://gitlab.example.com/api/v4/projects/42/releases
> GET /api/v4/projects/42/releases HTTP/2
> PRIVATE-TOKEN: glpat-Xq7rTb2LmN9vKc4W
< HTTP/2 200
```

le token est dans une variable RELEASE_TOKEN (pas masquée, pas protégée). je voulais juste cocher "Masked" et supprimer le log, c'est bon comme ça ?
