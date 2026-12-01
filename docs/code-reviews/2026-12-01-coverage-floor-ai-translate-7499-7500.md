# Review: min_coverage floor vs the live bundle (ut-docs#7499) + scheduled AI translator (ut-docs#7500)

Epic ut-docs#4354. Branch `feat/4354-coverage-floor-ai-translate`. Reviewer: Claude Opus 5.5
(Dev was Sonnet), one combined Reviewer for the batch, 2026-12-01. Tester record:
`unitill/temp/epic-language-service/test.md` (600 tests green, 20 mutations, D1 fixed by Dev).

## What shipped
- #7499: `tools/bundle_ledger.py` + `live-bundles/<tag>.json` (es, pt seeded from their runs' own
  report.json). `build_bundle.py --channel` measures `min_coverage` against the channel's live
  approved count; missing/bad ledger → old English rule with a stderr line. New `record` job in
  `publish-bundle.yml` writes the ledger after a successful upload+approve.
- #7500: `ai-translate.yml` + `tools/translate_runner.py` (plan/export/translate/apply),
  `bulk_locale.output_problem`, `docs/ai-translate.md`. Dark by default.

## Security read (workflows)
- `ai-translate.yml`: `permissions: {}`, `contents: read` per job, triggers dispatch + schedule only
  (no `pull_request*`), schedule gated on `vars.AI_TRANSLATE_ENABLED == 'true'` at `plan` (all jobs
  need it) and again in `apply --enabled`. Inputs reach shell only via `env:`; `lang` regex-checked
  in bash and in Python; `component` checked against `meta/areas.json` + surfaces (`rr.areas`).
  `ANTHROPIC_API_KEY` only in "Model drafts"; `WEBLATE_TRANSLATOR_TOKEN` only in "Apply"; export is
  anonymous. Environment `ai-translate` only on translate/apply. Actions SHA-pinned,
  `persist-credentials: false`, GitHub-hosted runners. Writes are state 20 only (`patch_body`).
- Weblate/model influence: source strings and descriptions are data in the prompt; every model output
  passes `output_problem` (placeholders, tags, links, max-length, script, chatter) before a write;
  stale/foreign ids and digest mismatches are dropped. No privileged step evaluates Weblate text.
- `publish-bundle.yml` `record`: only job with `contents: write`, no environment, no marketplace or
  Weblate secret, only on `main` + `inputs.publish` + a publish job's success; report.json sha256
  re-checked; ledger tool runs without the token; `github.token` only in the push step; `channel` is a
  `choice` input and re-validated; tag validated by `TAG_RE` (no path traversal). Runs main's own
  (code-owned) tools only. A GITHUB_TOKEN push triggers no other workflow.
- ADR-0160: legal units never drafted (component `receipts-and-legal`, meta `labels: legal`, Weblate
  `legal` label); never approved (state 20; approval needs a reviewer of another family, refused
  otherwise). No private key or literal secret in the diff.

## Findings
| # | Severity | Finding | Outcome |
|---|---|---|---|
| R1 | Medium (correctness) | `publish_problems`: with a ledger, floor = `min_coverage × live.approved_count` even when today's English has fewer keys than that (an English clean-up). Live 3997, English shrinks to 3700 → floor 3797 > 3700 keys: no bundle could ever publish again without hand-editing the ledger. | **Fixed** (TDD): basis = `min(live approved, English key_count)`; message names both. New test `test_floor_never_exceeds_what_english_allows_when_english_shrinks` failed first (3600/3700 refused), passes now. `test_floor_refuses_below_live_and_names_both_counts` fixture moved to live 4 < English 7 so it still exercises the live basis. |
| R2 | Medium (ADR-0160 defence in depth) | `apply` trusted the export-time legal filter only: a `legal` label added in Weblate (or a meta `labels: legal`) between export and apply was still written. | **Fixed** (TDD): `apply` re-checks `is_legal_unit` against the checked-out meta before any write and against the fresh unit's Weblate labels before the PATCH. Tests `test_unit_labelled_legal_after_the_export_is_not_written`, `test_meta_legal_label_blocks_the_write` failed first (1 PATCH each), pass now. |
| D1 | Low (test gap, Tester) | receipts-and-legal component branch untested. | Fixed by Dev (`test_legal_component_is_excluded_without_any_legal_label`, mutation killed). |
| D4 | Observation (Tester) | `record` pushes to main; breaks if the "pull request with code-owner review" ruleset is enabled. | **Deferred** → follow-up on ut-docs#4354 (comment 7299267517); same as publish-locales today. |
| N1 | Nit | report.json/review.md `floor.count` still shows the live count in the English-shrink case (the problem message is exact). | Accepted (informational only). |

## Verification (Reviewer, personally)
- RED→GREEN for R1 and R2 as above (each new test run before the fix: failed with the stated diff).
- `test_bundle*.py` with `UTT_TILL_SOURCE=wt-universal-till`, Go off PATH: see final line below.
- `test_translate_runner.py` 35 OK, `test_ai_translate_workflow.py` OK, `test_workflow.py` OK,
  `test_bulk_locale*.py` OK. `actionlint .github/workflows/*.yml` clean.
- Not run (disk 6 GB < 25 GB floor): the Go-compiling till-verifier case (unaffected).

Pre-flight: README row + `docs/ai-translate.md` updated; en.json/meta n/a (no key); ADR n/a (implements
ADR-0160 §5/§10); help topic n/a (no till UI); follow-ups → ut-docs#4354 comment.

## Verdict
#7499 **PASS** after R1. #7500 **PASS** after R2 (stays dark until the owner sets the variable and
creates the `ai-translate` environment per `docs/ai-translate.md`).
