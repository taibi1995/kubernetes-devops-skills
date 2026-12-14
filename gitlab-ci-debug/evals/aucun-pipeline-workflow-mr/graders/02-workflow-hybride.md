---
type: llm
focus: output
weight: 1
---

La correction proposée garde l'anti-doublon : une règle MR, puis `$CI_COMMIT_BRANCH && $CI_OPEN_MERGE_REQUESTS` avec `when: never`, puis une règle `$CI_COMMIT_BRANCH` (et le tag).
