# Review record: no bot job writes main directly (ut-docs#6442)

Built by a Dev agent; reviewed by an independent agent on a different model
(two rounds, the second scoped to the fixes). Verdict: pass, no open must-fix.

## What shipped

- `publish-bundle` `record` keeps the live counts as a run artifact (90 days)
  and has no write permission. `build` trusts only artifacts of a dispatched
  `publish-bundle` run on `main`, newest run id first; the committed
  `live-bundles/` files are the seed.
- `publish-locales` opens a pull request that merges itself only when `unit`,
  `authors` and `paths` are all required.
- `test.yml` and `commit-attribution.yml` post those three as commit statuses
  for bot branches: GitHub does not count dispatched checks for a ruleset.
- CODEOWNERS: everything is owned except the bots' data files.

## Findings

| Severity | Finding | Result |
|---|---|---|
| High | An unowned root `json.py` could run in the bundle build (`python3 -c` imports from the checkout) | Fixed: `*` is owned, `python3 -I -c`, both tested |
| Medium | Ledger order could be changed by re-running an old run; only one page read | Fixed: run id order, all pages |
| Low | Bot branch already current: failed checks never ran again | Fixed |
| Low | `published/` needed a needless owner merge | Fixed: auto-merge behind a path gate |
| Low | A folder named `x.json` was unowned; the `/docs/` rule was not tested | Fixed |

## Accepted

- A holder of the write key can still fake the statuses and merge unowned data
  (`<area>/*.json`, `meta/*.json`, `published/**/*.json`). The build re-checks
  English and labels against universal-till and reads translations from
  Weblate; ut-website publishes only after a person merges its own PR.
- After 90 days without a publish the floor falls back to the older seed.

## Verification

Full suite: 816 tests OK. Guard test passes. Mutations in temporary copies
failed the expected tests, except two weakly pinned lines (one now tested;
re-run order by artifact id stays weakly pinned). Not proven until the rule is
active: that the statuses satisfy it and the bot PRs merge themselves.

Pre-flight: README updated; till help, en.json, plans, ADR n/a (CI only).
