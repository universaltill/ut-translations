# Weblate totals check, and publish-locales runs again (ut-docs#6442)

**Shipped**

- `tools/weblate_totals.py` and `weblate-totals.yml`: every hour, compare each
  area's English key count and file version in Weblate (public API) with
  `main`; red when Weblate is behind. No token, `contents: read`.
- `publish_locales.py` failed on every run since 2026-12-11, when `en_GB`
  arrived in Weblate and claimed `en-gb`, the source's own address. New policy
  key `not_published` (with a reason per language) leaves out `en_GB` and
  `en_US`; `ar_QA` gets `ar-qa`.

**Review** (independent, another model than the author): approve.

| # | Severity | Finding | Result |
|---|---|---|---|
| 1 | low | Only the open was retried, not the read; a cut body ended in a traceback | fixed, two tests seen failing first |
| 2 | low | README said any variant without an entry fails the run; with Babel it gets the derived address | fixed |
| 3 | nit | The second look can still meet a sync that merged seconds before | accepted, the next hour clears it |

**Checked**

- Full suite green in four parallel groups before the two fixes (847 tests);
  the 104 affected tests again after them.
- The new check against the live Weblate: every area matches.
- `publish_locales.py --dry-run` against the live Weblate: only English is
  published, nothing is withdrawn. The reviewer fed that result to a copy of
  ut-website's `sync-locales.mjs`: all 11 seeded languages stay live.
- `ar-qa` cannot go public by this change: it has no approved website text,
  and a person merges ut-website's pull request.

**Not covered:** the scheduled run itself, seen only after the merge.

**Pre-flight:** walked; no file write, no user-facing text, no secret.

**Verdict:** merge.
