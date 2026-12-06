# Review: Java/Android positional placeholders (ut-docs#7501, slice S2a)

Branch `7501-java-positional-placeholders` (diff vs 5c5318c). Independent Opus 5.5 review
(author: Sonnet), Reviewer + Tester roles.

## What shipped

- `tools/i18n_map.py` `_VERB`: one new alternative
  `%(\d+)\$[-#+ 0,(<]*\d*(?:\.\d+)?[a-zA-Z]`, character-for-character
  universal-till `scripts/ci/guard-android-i18n.sh` `POSITIONAL` (line 79).
  It flows into `VERB_RE`, `TOKEN_RE`, so `placeholder_tokens` (Weblate
  `placeholders:` flag), `argument_tokens` (metadata meaning pairing) and
  `tools/bundle_checks.py` `tokens()` / `strip_placeholders` / `check_string`.
- `argument_tokens`: dedupes a repeated Java index (`%1$s … %1$s` = one
  argument), keyed `"j"+n` so it can't collide with Go's `%[n]`.
- Tests: `tests/test_mapping.py` `JavaPositional` (8), `tests/test_bundle.py`
  `Checks` (3 new).

## Findings

1. **Low — README token list stale.** `README.md:79` lists the recognised
   tokens (`%s`, `%[1]d`, `{{.X}}`, `{0}`, `{name}`); `%1$s` is now one.
   Fix: add `` `%1$s` `` to that row (CLAUDE: behaviour changes update the
   docs in the same session).
2. **Nit — code comment is wrong about ordering.** "the Java alternative
   must precede the plain one, whose `%\d*` would stop at the `$`": the plain
   alternative cannot match `%1$s` at all (after `%1` it needs a verb letter,
   `$` isn't one; backtracking gives `1`, also not a verb). Mutant moving the
   Java alternative after the plain one passes every test and tokenises the
   whole corpus identically. Fix: replace with "order among the `%`
   alternatives doesn't matter; `%%` must stay first".
3. **Nit — `"j"` prefix is untested.** Dropping it (Go `%[1]` and Java
   `%1$` sharing one `seen` key) survives the suite; equivalent unless one
   string mixes both syntaxes, which no surface does. Accept, or add one
   assertion `argument_tokens("%[1]s %1$s") == ["%[1]s", "%1$s"]`.
4. **Deferred (low) — `upload_translations.TOKEN_STRIP`** (line 59) has its
   own printf regex without the Java form; for `identical_ok` an English
   `%1$s` leaves the word `s`. Only affects the "identical to English"
   heuristic, no gate. Card when Android strings reach that tool.
5. **Deferred (info) — `%1$tY` date/time conversions** tokenise as `%1$t`
   + text `Y`, same as the till's `POSITIONAL`; a translation changing `Y`
   to `m` would pass. Mirrors the till by design; change both sides
   together if Android strings ever use `%t`.

No correctness or security problem. `till_verbs` (the till's Go load-time
rule) correctly ignores `%1$s` (tested).

## Verification

- Regex equality with till `POSITIONAL`: identical text.
- TDD re-verified: `tools/i18n_map.py` reverted to HEAD~1 → 9 of the new
  tests fail for the stated reason (`[] != ['%1$s', '%2$d']`,
  `'' != 'placeholders:"%1$s":"%2$d"'`, `unexpectedly None : %1$s`,
  strip leaves `%1$s`); `test_go_strings_unchanged` and the `till_verbs`
  test pass both sides (regression guards, as intended). Restored → 17/17 OK.
- Old-vs-new corpus diff (throwaway script; `placeholder_tokens` plain and
  ICU, `argument_tokens`, `TOKEN_RE.sub`, `TOKEN_RE` match list): this repo,
  128 JSON files, 26 986 distinct strings (5 849 English) → **0 diffs**;
  universal-till `web/locales` + `plugins` and ut-cloud `locales`, 52 572
  strings → **0 diffs**. No existing string contains both `%` and `$`.
- Edge cases checked: `%%` stays first so `%%1$s` is a literal; `100%% %1$s`
  → `["%1$s"]`; `%5.2f%%` → `["%5.2f"]`; `{{ }}` unaffected.
- Weblate flag: `format_flags` quotes `%1$s` → `placeholders:"%1$s":"%2$d"`;
  `$` has no meaning inside a quoted Weblate flag value (regex needs `r:`).
- Mutants: drop flags class → 2 fail; drop precision → 1 fail; drop width
  → 2 fail; drop Java dedupe → 2 fail; reorder alternatives → survives
  (equivalent, see 2); drop `"j"` → survives (see 3).
- Full suite as CI (`UTT_TILL_SOURCE` = universal-till at `meta/source.json`
  commit 92c78166, `UTT_REQUIRE_TILL=1`,
  `python3 -W error::ResourceWarning -m unittest discover -s tests`):
  **620 tests OK, 0 skipped** (229 s). Without the till checkout: 615 OK,
  75 skipped.

## Verdict

APPROVE-WITH-FIXES: finding 1 (README row) and 2 (comment); 3 optional.

## Fixes applied (orchestrator, after review)

- 1: `README.md:79` lists Java/Android `%1$s`. Fixed.
- 2: comment now says only that `%%` must stay the first alternative. Fixed.
- 3: added `argument_tokens("%[1]s %1$s") == ["%[1]s", "%1$s"]`; the
  drop-`"j"` mutant now fails (`FAILED (failures=1)`). Fixed.
- `tests.test_mapping` and the full suite re-run green after the fixes.

## Deferred

- Findings 4 and 5 (epic checklist lines on ut-docs#7501).

Pre-flight: review record new; README.md:79 token list updated; docs/ai-translate.md, docs/ai-review.md describe placeholder checks
generically — n/a (still true); till/ut-cloud mirrors n/a (regex copied from
the till, no cloud side); en.json/meta n/a (no key change).
