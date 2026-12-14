---
tags: [skill-creator]
max_turns: 25
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

monorepo, on génère un pipeline enfant. deux problèmes : 1) hier le deploy est parti alors que les tests de l'enfant étaient rouges 2) parfois l'enfant n'est même pas créé alors que generate a bien produit child.yml. voilà la partie concernée :

```yaml
generate:
  stage: build
  script:
    - python3 scripts/gen.py > child.yml
  artifacts:
    paths: [child.yml]

tests-enfant:
  stage: test
  rules:
    - exists: [child.yml]
  trigger:
    include:
      - artifact: child.yml
        job: generate

deploy:
  stage: deploy
  script: ./deploy.sh
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
```
gitlab 18.6 self-managed
