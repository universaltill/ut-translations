# Review: README never links private repos (ut-docs#7841)

Branch `fix/7841-private-repo-links` (commit 8657828). Independent Opus 5.5
review; full record with the guard findings: universal-till
`docs/code-reviews/2026-12-06-public-docs-private-links-7841.md`.

## What shipped

- `scripts/ci/guard-private-repo-links.mjs` + `_test.mjs`, byte-identical
  with universal-till (`cmp` clean); own `private-repo-links.config.json`
  excluding `config/surfaces.json` (machine clone URLs for the sync job,
  never shown to visitors).
- README.md: the ADR-0160 link is now plain text.
- `test.yml` `unit` job: guard + `node --test` (runner's preinstalled node,
  default `bash -e` shell, so either failure fails the step).

## Findings

Repo-specific: none. The shared-file findings (fail-open on a wrong root,
ssh `git@github.com:` form, trailing-dot/case false positives, marker
`allowx`, `--verify` crash, temp-dir cleanup) are listed in the
universal-till record; status open; apply the same edit here and re-`cmp`.

## Verification

- Guard → ok; `node --test` → 8/8 pass.
- TDD: origin/main worktree + the new files → exit 1, `README.md:7` ut-docs.
  Worktree removed with `git worktree remove`.

## Verdict

APPROVE-WITH-FIXES (shared-file fixes only).

## Deferred

- ut-docs#7931 (plugin repos, ut-website onto the shared file).

Pre-flight: review record updated; README.md updated; other surfaces n/a
(no product behaviour change).

## Addendum: ledger seed test

Change: `tests/test_bundle_ledger.py` `Seeds.test_seed_entries` stops pinning
the es/pt `approved_count`/`version` (the publish bot rewrote es.json on
2026-12-05: 3940, `2.20261205.43504`, red on clean main and every PR) and
asserts shape instead.

- Still guards its purpose: the real es/pt ledger files load through
  `live_entry` with `why == ""`. That already proves schema, locale, a
  positive-int `approved_count` and `bundle_refresh.VERSION_RE`
  (`^\d+\.(\d{8})\.(\d{1,5})$`), so the test cannot pass vacuously. The
  added int/regex asserts repeat that check (the test regex is looser,
  `\d+` not `\d{1,5}`); harmless.
- All seven `live-bundles/*.json` stable versions match both regexes.
- `python3 -m unittest tests.test_bundle_ledger` → 19/19 OK; with the
  change stashed, `Seeds` fails as reported.
- Finding (medium, same class): the kept
  `assertFalse(exists(live-bundles/de.json))` will fail the same way once
  a de publish records itself, which the README says will happen ("de has no
  entry until a de publish records itself"). The no-file fallback is already
  covered in a tempdir by `test_live_entry_misses_say_why`. Fix: drop that
  line.

Verdict: APPROVE-WITH-FIXES (drop the de.json-absent assertion). Status: fixed — the line is removed; 19/19 OK.

Pre-flight: unchanged.
