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
