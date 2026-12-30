# Website: translations that no longer match the new pricing English

**What:** removes website translations of claims that the reworked ut-website pricing page no longer makes. Arabic: old card lines, the archive texts, the pricing intro, "never charged per till", the central catalogue line, `free.body`. Eight other languages: `wiz.r.multi` ("one central catalogue, pricing and reports"). Two Arabic texts are shortened (`meta.pricing.desc`, `pricing.market.eu`).
**Why:** `sync-locales` in ut-website copies `published/` back, so the old claims would return after the website change. A removed key shows English until a person approves a new translation.
**Wording:** the new English was approved by the product owner on 2026-12-30. The two shortened Arabic texts only drop words; no new Arabic claim is made.
**English:** not edited here; `sync-english` brings it after the ut-website merge.
**Order:** merge this before the ut-website pull request. Check first that Weblate has no waiting commit on the same files: a conflict locks its components (ut-docs#6442).
**Checked:** 845 of 849 unit tests passed in the full run; the 4 till verifier tests failed only because of the local till checkout and pass (11 of 11 in that file) with the till at `meta/source.json`'s commit, as in CI. Private-repo link guard passes.
**Review:** self-review of a data-only change.

## Independent review

2026-12-30, head c0f130a, by a reviewer that did not write the change. **Verdict: no must-fix in this pull request.** Its partner ut-website #147 has one (the Gemini claim), so hold both until that is fixed.

- Only removals and two shortened Arabic texts; `website/ar.json` and `published/website/ar.json` get the same change.
- Weblate, read through its public API and git export without a token: its clone stands at `main` (09a4497), every `website/*.json` revision equals `main`, the component is unlocked, and the last website edits (18:06 UTC) were committed at 18:15. The repository status endpoint needs a login (403), so "nothing pending" is inferred. Look again just before merging.

## The partner's must-fix

2026-12-30: fixed in ut-website #147 ("Connect ChatGPT or Claude"). Nothing to remove here: no file in `website/` or `published/website/` and no entry in `meta/website.json` names Gemini, so `sync-locales` cannot bring the claim back.
