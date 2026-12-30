# Website: translations that no longer match the new pricing English

**What:** removes website translations of claims that the reworked ut-website pricing page no longer makes. Arabic: old card lines, the archive texts, the pricing intro, "never charged per till", the central catalogue line, `free.body`. Nine other languages at most: `wiz.r.multi` ("one central catalogue, pricing and reports"). Two Arabic texts are shortened (`meta.pricing.desc`, `pricing.market.eu`).
**Why:** `sync-locales` in ut-website copies `published/` back, so the old claims would return after the website change. A removed key shows English until a person approves a new translation.
**Wording:** the new English was approved by the product owner on 2026-12-30. The two shortened Arabic texts only drop words; no new Arabic claim is made.
**English:** not edited here; `sync-english` brings it after the ut-website merge.
**Order:** merge this before the ut-website pull request. Check first that Weblate has no waiting commit on the same files: a conflict locks its components (ut-docs#6442).
**Checked:** 845 of 849 unit tests passed in the full run; the 4 till verifier tests failed only because of the local till checkout and pass (11 of 11 in that file) with the till at `meta/source.json`'s commit, as in CI. Private-repo link guard passes.
**Review:** self-review of a data-only change.
