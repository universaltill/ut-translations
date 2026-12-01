# AI translate (scheduled, dark by default)

`tools/translate_runner.py` and `.github/workflows/ai-translate.yml` draft the
missing translations of a Weblate language with Claude and save them as
**needs review** (Weblate state 20). They never approve anything and never
touch legal text (ADR-0160 §10; ut-docs#7500, epic #4354). It runs at build
time only: no till ever depends on it (ADR-0126).

## What it does

1. **plan** (`translate_runner.py plan`, no secret): checks the language
   codes (`^[a-z]{2,3}(_[A-Za-z0-9]{2,8})?$`, never the source language `en`),
   the `write` flag and the cap (default 200 units per language per run, at
   most 1000).
2. **export** (anonymous: Weblate's public API, no token): for one language,
   every unit with an empty target that is a single form and **not legal**.
   Never exported: the `receipts-and-legal` component, a `legal` label in
   `meta/<area>.json` or in Weblate, plural units, units that already have a
   translation. Each unit goes out with its explanation, its flags
   (`placeholders`, `max-length`) and its key. Codes and product names
   (`EAN-13`, `SKU`, ...) are copied as they are, with no model call. Batches
   of 40.
3. **translate** (`ANTHROPIC_API_KEY`, that step only): one call per batch, so
   at most 5 per language per run. Model: `ANTHROPIC_MODEL`, else the adapter
   default; effort medium.
4. **apply** (`WEBLATE_TRANSLATOR_TOKEN`, that step only): re-checks every
   draft with the same gate the bundle build uses (`bulk_locale.output_problem`:
   placeholders, printf verbs, tags and links, max-length, script, "the model
   is talking") and drops what fails; the summary lists each dropped unit with
   its reason. Survivors are written only when `write` is set, as the
   translator bot account, with body `{"target": [text], "state": 20}` and
   nothing else (`upload_translations.patch_body` refuses any other state).
   A unit that changed in Weblate since the export (translated, or the English
   changed) is skipped as `stale`.

`audit.jsonl` (one line per unit: written, would_write, dropped, stale,
failed) and `summary.md` are always produced and uploaded.

## Refusals (exit 2, nothing written)

- `--write` without `WEBLATE_TRANSLATOR_TOKEN`.
- The account is not in `config/ai-accounts.json`, or its role is not
  `translator`.
- A draft file names a model of another family than the account's.
- No registered `reviewer` account (other than the owner-bootstrap approver)
  of a different model family: nobody could approve the drafts.
- A scheduled run while `AI_TRANSLATE_ENABLED` is not `true` (defence in depth
  behind the job's own `if`).

## Why Claude, and who approves

The translator is the registered account
`bot-universal-till-ai-translator-claude` (model family claude). The
registered AI reviewers are codex and gemini, so every drafted string has a
reviewer of another family available. Money, tax, fiscal and invoice wording
is drafted (it is not labelled legal) but needs a human approval before it
ships, as always.

Caveat: `ai-review.yml` calls the Anthropic API and its default account
`bot-universal-till-ai-reviewer-claude` is not registered, so it has never run.
If it is ever wired up as a Claude reviewer, its per-unit rule refuses
Claude-translated units (same family); they wait for gemini, codex or a human.
Follow-up: give `ai-review.yml` a `provider` input so CI can approve Claude
drafts with Gemini.

## Dark by default

- The **schedule** (daily 02:41 UTC) does nothing unless the repository
  variable `AI_TRANSLATE_ENABLED` is exactly `true`: the `plan` job is
  skipped, so no job runs and no secret is loaded. `AI_TRANSLATE_LANGS`
  (comma separated Weblate codes) names the languages; empty means none.
- A **manual run** (one language) is a dry run unless `write` is ticked.
- Without the environment's secrets, `translate` fails with "no Anthropic API
  key" and `apply --write` refuses.

## Owner switch-on checklist (nothing here is done by the code)

1. Create the Weblate user `bot-universal-till-ai-translator-claude` (a
   translator, not a reviewer) and a token for it.
2. Create the GitHub environment `ai-translate` (deployment branches: main
   only) with secrets `WEBLATE_TRANSLATOR_TOKEN` and `ANTHROPIC_API_KEY`.
   Set a spend limit on the key: the money ceiling is the owner's decision,
   the code only bounds the units per run.
3. Check the repository variable `WEBLATE_URL` is set.
4. Try one manual dry run for a language, read `summary.md`, then one with
   `write` ticked and a small `limit`.
5. Only then set `AI_TRANSLATE_LANGS` and `AI_TRANSLATE_ENABLED=true`.

## Caps

200 units per language per run (`DEFAULT_LIMIT`), 1000 at most
(`MAX_LIMIT`), 40 per batch, at most 5 model calls per language per run,
`--max-writes` equals the limit, 5 failed calls or writes in a row stop the
run, one language at a time (`max-parallel: 1`), and only the languages in
`AI_TRANSLATE_LANGS`.
