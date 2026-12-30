# ut-translations

[![Translation status](https://translate.universaltill.com/widget/universal-till/svg-badge.svg)](https://translate.universaltill.com/engage/universal-till/)

The Git backing of the Universal Till translation workbench — the
self-hosted Weblate at `translate.universaltill.com`
(ADR-0160).

English is **not** written here. It lives in
[`universal-till`](https://github.com/universaltill/universal-till)
(`web/locales/en.json`) together with each key's metadata
(`web/i18n-meta/en.meta.json`, `areas.json`), and a sync job copies it in.
Translations are written here by Weblate. Nothing in this repo ever writes
to `universal-till`.

## Flow

```
universal-till main ──(sync job, this repo)──▶ <area>/en.json + meta/
   en.json, en.meta.json,                            │ webhook: Weblate pulls
   areas.json, release tags                          ▼
                                     Weblate: one component per area
                                     translators + AI save, reviewers approve
                                                     │ Weblate pushes its branch; weblate-pr.yml opens the PR
                                                     ▼
                                     <area>/<code>.json (this repo, main)
                                                     │ publish workflow (ut-docs#4367)
                                                     ▼
                                     signed com.universaltill.language-<code>
                                     bundle in the marketplace → tills
```

## Layout

| Path | Written by | What |
|---|---|---|
| `<area>/en.json` | sync job | Flat `key → English` for that screen area: the Weblate component's template. |
| `<area>/<code>.json` | Weblate | Translations, flat `key → text`, in the same format. |
| `meta/<area>.json` | sync job | Per key: `explanation`, `flags`, `labels`, `lines` (which till lines use it). Read by the provisioning script; kept outside the area folders so Weblate's `<area>/*.json` mask never sees it as a language. |
| `meta/areas.json` | sync job | Component name, description and key count per area. |
| `meta/source.json` | sync job | The universal-till commits the current files came from (rewritten only together with a real change). |
| `config/lines.json` | people | The source repo and the **supported till lines** (below). |
| `config/bundles.json` | people | Overrides only (no language list): per Weblate code `source`, `human_spot_check`, `min_coverage`, `script`, `name`. Any other field is refused (`tools/locales.py`). |
| `config/ai-accounts.json` | people | Weblate AI service accounts and the model each is tied to (ut-docs#4366 fills it in). |
| `config/glossary/` | people | Per-language glossary and style (`it.md`, informal tu) and the reviewed list of strings that may equal the English (`it.same.json`). |
| `tools/` | — | `sync_english.py`, `provision_weblate.py`, `i18n_map.py` (the shared mapping), and the bundle tools `build_bundle.py`, `locales.py` (language code -> till tag, script and spec), `bundle_checks.py`, `till_verify.py` (+ `till_harness/`), `publish_bundle.py`, `bundle_ledger.py` (live-bundle counts, below), `publish_locales.py` (published locales, below), `upload_translations.py` (validate and save build-time translations as "needs review", never approved, never legal; used for Italian, ut-docs#5421); the AI reviewer runner `review_runner.py` (+ `review_checks.py`, `review_model.py`, `review_prompt.py`, see `docs/ai-review.md`) and the scheduled AI translator `translate_runner.py` (drafts as "needs review" only, never approves, never legal; dark by default behind `vars.AI_TRANSLATE_ENABLED`; see `docs/ai-translate.md`). Python 3 standard library only. |
| `tests/` | — | Unit tests; run in CI by `.github/workflows/test.yml`. |

### Areas (components)

The areas are universal-till's `web/i18n-meta/areas.json`: each namespace
belongs to exactly one area, a key's own `area` overrides it, and anything
else goes to `common`. An area is a **permission boundary**: a page-scoped
invite limits a Weblate team to those components (ADR-0160 §3).

| Component | Keys (main @ `725ee6bad`, line 0.34 @ `v0.34.7`) |
|---|---|
| `sale` | 255 |
| `catalog` | 828 |
| `orders` | 133 |
| `reports` | 251 |
| `staff` | 265 |
| `settings` | 685 |
| `tills` | 322 |
| `setup` | 113 |
| `selforder` (Self-order) | 42 |
| `receipts-and-legal` | 197 (all labelled `legal`) |
| `plugins` | 274 |
| `support` | 76 |
| `common` | 28 |
| **total** | **3,469** |

### Metadata → Weblate

| universal-till metadata | Weblate |
|---|---|
| `description` | the source string's **explanation** |
| `placeholders` (one meaning per argument) | appended to the explanation (`- %s: the barcode …`) |
| tokens in the English text: `%s`, `%[1]d`, Java/Android `%1$s`, `{{.X}}`, `{0}`, `{name}` | flag `placeholders:"%s":"{name}"` (enforced check) |
| `max_length` | flag `max-length:N` (enforced check) |
| `plural`, or ICU `plural`/`select`/`number` in the text | flag `icu-message-format` (enforced; the brace syntax is then checked by the ICU check, not listed as placeholders) |
| `review: legal`, or any key in a `legal_namespaces` namespace without a reviewed `review_exception` (deny by default) | label **`legal`** — the publish step (ut-docs#4367) needs a `human-reviewers` approval for these |
| a key only an older supported line uses | a note in the explanation |

## Surfaces: website and ut-cloud (ADR-0177 §1; ut-docs#5405)

Besides the 13 till areas, `config/surfaces.json` declares the other places
that translate through Weblate: `website`, `cloud-manage`, `cloud-admin`,
`cloud-partner`, `cloud-public`. Each surface is one Weblate component of the
same slug and names its source `repo`/`branch`, the `english` file and the
`metadata` file in it (same fields as the till's `en.meta.json`: `description`,
`placeholders`, `max_length`, `review`, plus an optional `core: true` for
frame text a published page cannot do without). `namespaces` (optional) keeps
only the keys whose first dotted segment is listed, so ut-cloud's one English
file feeds four components. The file is hand-kept because it names repos, not
languages.

```sh
python3 tools/sync_english.py --surface website --no-commit
python3 tools/sync_english.py --surface cloud-manage --source ../ut-cloud --no-commit
```

writes `<component>/en.json`, `meta/<component>.json` and
`meta/source-<surface>.json`, and commits only when English or metadata
changed. Main of the source repo only (no supported-line union); the till
sync is unchanged and does not report surface folders as stale areas. The
sync workflow does not run surfaces yet: a surface goes live when its source
repo has the English file (ut-website: ADR-0177 slice 2). `provision_weblate.py`
creates a surface's component (linked to `common`'s clone, same checks and
add-on as an area) once its files exist and skips it with a log line before
that.

## Published locales (ADR-0177 §2-§3; ut-docs#5405)

`tools/publish_locales.py` computes, from Weblate's **public** read API (no
token, no secret), which languages each non-till surface (`config/surfaces.json`)
may show, and writes `published/locales.json` plus the approved strings
`published/<surface>/<weblate code>.json` (flat key -> text). The workflow
`publish-locales.yml` runs it every 6 h, by hand, and after `sync-english`,
and, only when the content changed (`generated_at` is kept otherwise), opens
or updates a pull request from the bot branch `bot/published-locales`. It never
pushes to `main`. The pull request auto-merges (merge commit) once `unit`,
`authors` and `paths` pass, under the same rule as the sync: the job refuses to
enable it unless `main` requires all three, and then fails with the pull
request left open. `published/**/*.json` has no code owner and `paths` holds
this branch to regular files of exactly that shape (ut-docs#6442). Nothing is
public at this merge: ut-website takes `published/` through its own pull
request, which a person merges. While a pull request is open an unchanged
result is not pushed again; its checks are dispatched again if a required
status is missing or failed, and it is closed if `main` catches up.

- A string ships only when it is Weblate state `approved` against the current
  English and its change history shows an approval by a different account
  than the author (`build_bundle.review_verdict`, ADR-0160 §4). The public
  API cannot read team membership: a human approver outside
  `config/publish-policy.json` `human_reviewers` is accepted but not recorded
  as a human review, so `human_reviewed` is false (and `machine_label` true)
  until reviewers are listed; `legal` keys then stay English. When the change
  history is unreadable the string ships on its state alone and
  `review_verified` is false.
- Weblate's failing style checks never block. A unit whose placeholders, ICU
  argument names or HTML tag set differ from English (or is blank) is omitted
  (consumers show English) and counted as `omitted_broken`.
- A `legal` key without a `human_reviewers` approval on the current English is
  omitted for that locale (English by design, per-key fallback; ADR-0160 s4,
  ADR-0177). It is excluded from the coverage denominator and from the `core`
  test, and counted in the surface's `omitted_legal`; the locale still
  publishes. So a `core` key must be `standard` tier (e.g. `site.machine_label`)
  or it stays English for AI-only locales.
- Gate per surface: `min_coverage` (default 0.90, over non-legal-omitted keys),
  every non-legal-omitted `core` key shipped,
  `omitted_broken` <= `max_broken_ratio` (0.10). Per-language and
  per-surface overrides live in `config/publish-policy.json`.
- `not_published` in `config/publish-policy.json` lists the languages that are
  in Weblate for the till only (`en_GB`, `en_US`), each with its reason: they
  get no URL locale. Give a new regional variant an entry there or its own
  address in `config/locale-regions.json`: otherwise the run fails when the
  derived address is already taken (`en_GB` and `en` both give `en-gb`) or
  Babel is missing, and uses the derived address when it is free.
- URL locales (`config/locale-regions.json`) are the owner's twelve choices
  plus `ar-qa`;
  any other language is derived by CLDR (Babel, if installed) or the run
  fails asking for an entry. Two languages on one URL locale fail the run.
  Direction comes from Weblate's `/api/languages/<code>/`. English and native
  names are the checked-in table (Babel is optional).
- `withdrawn` is sticky per `(url, surface)` so consumers can 301 it.

```sh
python3 tools/publish_locales.py --dry-run     # summary only, nothing written
python3 tools/publish_locales.py               # writes published/
python3 tools/publish_locales.py --check       # offline validation (CI)
```

`--check` is strict: a published key that English no longer has is a problem
(the publish job runs it on its own fresh output). The unit test of the
committed tree calls `check(..., allow_removed_english=True)`: between a sync
that deleted an English key and the next publish run the old key is still in
`published/` (the sync's path gate forbids it touching that folder), and a
strict check there kept the sync pull request red from 2026-12-08 to
2026-12-23, so no changed English reached Weblate (ut-docs#8412).

## Supported till lines (ADR-0160 §5)

One language bundle serves every supported till line, so the components
hold the **union** of keys from `main` and from the newest final release
tag (`vMAJOR.MINOR.N`, no `-rc`) of each line in
`config/lines.json` → `supported_lines`. A key stays translatable while any
of them uses it; removing a line drops the keys only it used at the next
sync. `main`'s English and metadata win where they differ.

There is no written support-window policy yet, so the list is maintained by
hand (today: `["0.34"]`). Add a line when it ships to shops, remove it when
it is no longer supported.

## Running

Unit tests (no network; Weblate and the marketplace are fake servers on
127.0.0.1). The bundle tests also need Go and a universal-till checkout —
`$UTT_TILL_SOURCE`, else `../universal-till` — for its real guards,
installer and locale loader; without one they skip, and CI sets
`UTT_REQUIRE_TILL=1` so they never skip there:

```sh
python3 -W error::ResourceWarning -m unittest discover -s tests -v
```

Sync (reads universal-till's public clone, or a local one with `--source`):

```sh
python3 tools/sync_english.py                       # writes + commits when something changed
python3 tools/sync_english.py --no-commit           # writes only
python3 tools/sync_english.py --source ../universal-till --no-commit
```

In CI this is `.github/workflows/sync-english.yml`: hourly, by hand, or on a
`repository_dispatch` of type `universal-till-main`. It commits as
`github-actions[bot]`, never pushes to `main`: it pushes the bot branch
`sync/english`, opens (or updates) a pull request and enables auto-merge
(merge commit, never squash: repo rule #250). First comes the **path gate**
(`tools/sync_english.py --check-paths --raw`, over `git diff --raw -z
--no-renames`): every changed path must be a regular-file (mode 100644)
add, modify or delete of `<area>/en.json` of an area already on `main` or
`meta/<name>.json`; anything else (tools, workflows, config, a new area, a
symlink or exec bit, a look-alike or traversal path) fails the job and opens
nothing, and `tools .github scripts config` must be identical to `main`.
The same gate runs again server side as the required `paths` check
(`test.yml`) over the whole PR range, because the local gate runs once and a
write user can push to the bot branch afterwards. On `bot/published-locales`
the same check allows only `published/**/*.json`
(`tools/publish_locales.py --check-paths`).

A `GITHUB_TOKEN` PR starts no workflow without a person's click, so the job
dispatches `test.yml` and `commit-attribution.yml` on `sync/english`. Token:
`contents`, `pull-requests` and `actions` write, job level (`actions` for the
two dispatches; it also allows cancelling or re-running runs in this repo,
accepted).

**Weblate's English is checked against `main` every hour
(`weblate-totals.yml`, ut-docs#6442).** GitHub's push webhook makes Weblate pull
and rescan; the job compares each area's key count and file version on
Weblate's public API with `main` and goes red when Weblate is behind. Repair:
Weblate, project, Repository maintenance, rescan all translation files.

**How the bots' pull requests meet the required checks (ut-docs#6442).** GitHub
does not count the checks of a `workflow_dispatch` run towards a ruleset
([docs](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks#checks-from-some-workflow-jobs-are-not-evaluated)),
so on a dispatch of `sync/english`, `weblate/pr` or `bot/published-locales` the
`report` job of each workflow posts the results as commit statuses `unit`,
`paths` and `authors`, which do count. That job has `statuses: write` and
nothing else, and runs no repo code. Do not click "Approve workflows to run" on
these pull requests: the `pull_request` run of `authors` refuses the bot's
commits by design and would block the merge.

**The ruleset on `main` (ut-infra) must land first.** `gh pr merge --auto`
merges at once when no check is required, so before enabling auto-merge the
job reads `repos/$GITHUB_REPOSITORY/rules/branches/main` and fails unless
`unit`, `authors` and `paths` are all required; it also pins the merge to the
gated head commit (`--match-head-commit`). Until the ruleset exists the sync
fails loudly and leaves its PR open: that is the intended safe state.

The sync PR is not "unable to carry a code change" by construction; what holds
is the layered checks above plus one that does not depend on them: every
bundle build, for every locale, re-derives `<area>/en.json` and
`meta/<area>.json` from universal-till at `meta/source.json`'s commit and
fails on any difference, so a tampered English string or a dropped `legal`
label cannot ship.

Provision Weblate (idempotent; a second run makes no write call):

```sh
export WEBLATE_URL=https://translate.universaltill.com
read -rs WEBLATE_TOKEN && export WEBLATE_TOKEN   # a project-admin API token; never commit it
python3 tools/provision_weblate.py --dry-run     # read only: prints the plan
python3 tools/provision_weblate.py
```

It creates or updates:
- project `universal-till` with **dedicated reviewers** on;
- the `legal` label;
- one component per area — monolingual JSON (`file_format: json`),
  template `<area>/en.json`, files `<area>/*.json`, source language English,
  English read-only in Weblate, enforced checks `placeholders` and
  `max-length` (plus `icu_message_format` only on a component that has a
  unit with the `icu-message-format` flag; Weblate alerts on an enforced
  check nothing uses, and the plural migration turns it on by itself),
  no component-wide check flags (an earlier `ignore-reused,
  ignore-multiple-capital` is removed: it silenced those checks on the legal
  subset too; review 2026-12-20), rebase
  merge, push on commit, and the cleanup add-on (plus, on `common`, the squash add-on and the push to `weblate/translations`: "Weblate's push" below). `common` owns the clone; the others link to it
  (`weblate://universal-till/common`);
- the project's short translation instructions (glossary, keep placeholders, legal = suggestions only; clears the `MissingTranslationInstructions` alert);
- each English unit's explanation, flags and `legal` label (other labels
  people add are kept).

Check exemptions are code (ut-docs#5415): `config/check-exemptions.json`
lists `{key, component or "*", check, reason, ticket, locales?}`; the script
merges `ignore-<check>` into that English unit's flags next to the generated
ones (`tools/check_exemptions.py` validates; `placeholders`, `max-length` and
ICU can never be exempted). `locales` is documentation: a Weblate flag sits on
the source string and silences the check in every language. Never set these
flags by hand in the Weblate UI. Exemptions on legal-subset keys wait in
`docs/check-cleanup/legal-exemptions-pending.json` until the owner approves;
targets that are really untranslated English are listed in
`docs/check-cleanup/same-untranslated.json` for translation, not exempted.
`reused` and `multiple-capital` are exempted the same way, per non-legal key
(the component-wide flags are gone, so those checks show again until keys are
listed; follow-up). Running the provisioning against the live Weblate, which
also strips the old component flags, needs the owner's go.

**Weblate's push (ut-docs#6442).** Weblate pushes with its own SSH key, the
repo's only write deploy key (ut-infra `unitill-infra/github-translations`;
the key is Weblate's public key from `/keys/`, no secret is stored anywhere),
to its **own branch `weblate/translations`, never to `main`**. Provisioning
sets, on `common` only (it owns the clone):

- the **"Squash Git commits" add-on** (`squash: all`, a fixed commit message,
  no `Co-authored-by` trailers). This repo is public and a Weblate commit
  carries its author's address, which is a person's sign-in address unless
  they chose a private one. Everything outgoing is one commit by
  `Weblate <noreply@weblate.org>`. Provisioning installs it first, corrects
  its configuration, and **refuses to set the push URL** unless it reads the
  add-on back exactly;
- the push URL, `push_branch: weblate/translations` and force push (the
  squash rewrites the outgoing commit on every change; `main` refuses force
  pushes by ruleset).

`.github/workflows/weblate-pr.yml` (hourly, and by hand; never on `push`, so
its code always comes from `main`) then runs `tools/weblate_pr.py`: it copies
**only** the `<component>/<language>.json` files Weblate changed, for
components whose English is already on `main`, never `en.json`, each a flat
JSON object of strings, into one commit by `github-actions[bot]` on top of
`main`, pushes it to the bot branch `weblate/pr` and opens the pull request.
Any other changed path on Weblate's branch (a workflow, a tool, config,
metadata, a symlink) refuses the whole run. Weblate's commits are never
merged, so the deploy key cannot put code on `main` through this path and is
not a ruleset bypass actor. A file `main` changed after Weblate's branch was based on it
is refused too, never overwritten. The pull request's checks are dispatched
(`test`, `commit-attribution`; see "How the bots' pull requests meet the
required checks") and its body names the vetted commit. It is
**merged by hand**, never by the job and never by auto-merge: the deploy key
can push the bot branch as well, so only the named commit is the job's.

Limit, stated plainly: until the `main` pull-request ruleset is active, a
write deploy key can also push to `main` directly. Only Weblate's push-branch
setting keeps it off, so that ruleset should be turned on (ut-infra README).

Weblate imports a new component in the background. Until it has, that
component is reported as `pending`; run the script again afterwards. Run it
again after every sync that changes `meta/` (until a scheduled run exists,
see follow-ups).

Optional env: `WEBLATE_REPO_URL` (pull, default the public https clone),
`WEBLATE_PUSH_URL` (push, default `git@github.com:universaltill/ut-translations.git`).

## Language bundles (ADR-0160 §4, §5; ut-docs#4367)

`.github/workflows/publish-bundle.yml`, run by hand on `main` for one
language, builds `com.universaltill.language-<tag>`, checks it against the
till, and (with **publish** ticked) uploads and approves it in the
marketplace.

**Keeping bundles current (ut-docs#5479).** `.github/workflows/refresh-bundles.yml`
runs daily: `tools/bundle_refresh.py` reads Weblate's and the marketplace's
public lists (no secret) and logs each language as `never` published, `stale`
(Weblate changed after the bundle was built), `current` or `empty`
(nothing approved yet). It publishes nothing by itself: only languages named in
the repository variable `BUNDLE_AUTO_PUBLISH` (comma separated Weblate codes,
empty by default) get `publish-bundle` started with publish ticked, and that
workflow keeps every control (review gate, `min_coverage`, scans, the
`bundle-publish-human` reviewer for en/de/tr).
Those dispatches are serial and 120 s apart (`max-parallel: 1` plus a fixed
gap, because `gh workflow run` returns at once), so the publish runs do not hit
the self-hosted Weblate together. Weblate GET reads (every `WeblateClient` GET except
`ai-review apply`'s writer client, which has its own 429 loop) and the marketplace
catalogue reads in `bundle_refresh` retry a timeout, a connection error or HTTP 429/502/503/504, 4 tries
in all (waits of 5, 10, 20 s; a `Retry-After` is honoured up to 30 s) and log
each one as `attempt n/N`; other errors, and every write, are never retried
(`tools/http_retry.py`, ut-docs#5559).
A language whose `publish-bundle` run is still queued, running or waiting for
the `bundle-publish-human` approval is not dispatched again: GitHub keeps one
pending run per language's concurrency group, so a second dispatch would only
cancel the waiting one. The job log shows a notice naming that run, which is
the reminder that an approval is due. The match is on the run title
`publish-bundle <code> <channel>` (`run-name` in `publish-bundle.yml`; runs
started before it are titled just `publish-bundle` and are not recognised)
(ut-docs#6114).

**Adding a language is one step: add it in Weblate.** The workflow input is
the Weblate language code (`de`, `pt_BR`, `zh_Hans`). Its **till tag** is the
code lower-cased with `_` -> `-` (`pt-br`, `zh-hans`), used for the plugin id,
`locales/<tag>.json`, the manifest's `locales`, `bundle.json`'s `locale` and
artifact names; Weblate calls keep the code. A first `validate` job (no
secret, no environment) checks the code against a strict pattern, then
against Weblate's public language list (a repository variable `WEBLATE_URL`
is needed, since this job has no environment), and prints the tag and whether
the language is a human-spot-check one; `build` re-derives the language from
the live list itself and fails closed if the list is unreachable, empty or
two codes share a tag. Name and script are derived by `tools/locales.py`
(a language written in several scripts, like `zh`, needs a script suffix or
a `script` override; a script with no per-string checker is refused). A
derived language gets `human_spot_check` false and no `min_coverage`; only
`config/bundles.json` overrides change that (en, de, tr are the human
spot-check languages; de/es/pt carry `min_coverage`). A regional or script
variant of a human spot-check language (`de_AT`, `en_GB`, `tr_CY`) inherits
`human_spot_check` from its base language, so it publishes through
`bundle-publish-human` too; nothing else is inherited. Nothing Weblate
returns, other than the code and a sanitised display name, can set a gate
field.

**The `min_coverage` floor is measured against the live bundle
(ut-docs#7499).** A language with a `min_coverage` (de, es, pt) may publish
when its approved count is at least `min_coverage` times the approved count
of the bundle tills already have on that channel, not times today's English
key count (English grows, and a bundle that is no smaller than the live one
should not be blocked by that). The live count comes from the ledger
`live-bundles/<tag>.json` (one file per till tag, per channel: version,
`approved_count`, `key_count`, `source_commit`, `published_at`, `run_id`),
which the `record` job of `publish-bundle.yml` writes only after a successful
upload and approve, from that run's own `report.json`, and keeps as the run's
artifact `live-bundle-<tag>-<channel>` for 90 days (`tools/bundle_ledger.py`;
no secret, no write permission). Before it builds, the `build` job reads the
newest such artifact (`bundle_ledger.py fetch`, `actions: read`), and only from
a dispatched `publish-bundle.yml` run on `main` at a commit that is on `main`:
nobody can add an artifact to someone else's run, so a write key cannot set the
floor. Newest means the highest run id, so re-running an old run does not make
its count the live one. To delete a bad artifact (a repo admin or write user;
the next build then reads the run before it, or the seed):

```sh
gh api "repos/universaltill/ut-translations/actions/artifacts?name=live-bundle-<tag>-<channel>&per_page=100" \
  --jq '.artifacts[] | [.id, .workflow_run.id, .created_at] | @tsv'
gh api -X DELETE repos/universaltill/ut-translations/actions/artifacts/<artifact id>
```

**The committed files are seeds**, used when no artifact is left
(no publish for 90 days) and changed only by a reviewed pull request; no job
commits to them (ut-docs#6442). An outdated seed is a lower floor, so refresh a
language's seed if it goes that long without a publish. A build outside CI
uses the seed. GitHub not answering stops the build. When the ledger has no usable
entry (no file, bad JSON, wrong locale, no entry for the channel) the build
logs `min_coverage: no live count for ...: <why>` and falls back to the old
rule against the English key count; `report.json` records which basis was
used (`floor`). An empty bundle is never published either way. de, es and pt
are seeded from their last published runs (de from run 40984404782,
2026-10-30: without a seed de could never publish again, because English had
grown past what the fallback rule allows and only a publish writes the entry;
ut-docs#6442). `tests/test_bundle_ledger.py` fails when a language with a
`min_coverage` has no usable `stable` entry.

**The review gate still applies to every language.** A language whose
`legal` strings lack a human approval builds only the gate-clean strings;
a bundle with zero approved strings is never published; publishing is a
manual dispatch, never automatic.

**What ships.** Only strings Weblate holds as *approved*, read from the
Weblate REST API (the default; git now follows Weblate through `weblate-pr.yml`, and `--text-source git`
switches the text to `<area>/<code>.json` once it can, and a string then
ships only if git and Weblate agree). From each translation's change
history:
- the approval is an explicit *Translation approved* (or a suggestion
  accepted straight into approved) by a **different account** than the one
  that wrote the current text — a reviewer who rewrites and approves in one
  step approved their own text; bulk-approved strings have no approval
  event and are left out;
- the approver is, **deny by default**, an AI account listed in
  `config/ai-accounts.json` or a member of the `human-reviewers` team; any
  other account's approval is left out (`unknown_approver`). A translated
  locale is not built at all while `config/ai-accounts.json` lists no
  account (ut-docs#4366 fills it in);
- when author and approver are both AI accounts they must be on
  **different models** (`config/ai-accounts.json`); a Weblate bot account
  not listed there never counts;
- a **`legal`** key (from `meta/`, or the Weblate label) needs an approval
  from a member of the `human-reviewers` team who is not a bot, given after
  the last English change, against the English in this repo.

**Team membership is read at build time**, not at approval time: adding
someone to `human-reviewers` makes their earlier approvals count from the
next build, and removing someone fails closed — their approvals stop
counting at the next build, and their strings drop out until someone in the
team approves them again.

**`previous_source`.** A unit whose Weblate `previous_source` is set (the
English changed since it was translated) is omitted as `stale_source`, even
when its current approval is newer than the English change. That may be
stricter than needed, depending on when Weblate clears the field; **verify
it on the live instance before the first `de` publish** (approve a string
after an English change, then check the unit's `previous_source` and that
the string ships).

Then per string (`tools/bundle_checks.py`): the placeholder set equals
English (the till's own load-time printf rule plus every other token),
`max-length`, the locale's script, no markup/link/URL dropped, not blank.
**A failing string is omitted, never written as English**; the till shows
its built-in string or English. `report.json` names every omission and why.

**The `en` bundle** ships this repo's `<area>/en.json` as is, so its build
first checks that every `<area>/en.json` and `meta/<area>.json` (English
text, flags, `legal` labels, lines) equals what `tools/i18n_map.py` renders
from universal-till's `web/locales/en.json` + `web/i18n-meta/` at
`meta/source.json`'s commits — `main`, and each supported line's release
tag, whose commit must match. Any difference fails the build: re-run the
sync, never hand-edit English here.

**What fails the whole bundle.** universal-till's
`guard-compliance-claims.sh` (ADR-0040) and `guard-competitor-naming.sh`
(ADR-0106), read from universal-till **at the bundle's `source_commit`**
(`git show <commit>:<path>`) and run over the bundle's strings, a
one-line-per-string view of them (newlines, tags, non-breaking spaces and
Unicode dashes folded, so those can't hide a term) and the manifest, with no
token in their environment. A hit stops the build; a human fixes the string
in Weblate. A publish also stops when the bundle is empty, or below the
language's `min_coverage` (a `config/bundles.json` override) — set for de/es/pt so a bundle never ships far
below the coverage those languages already had.

**Format.** A `language` plugin package (ADR-0010), deterministic tar.gz:
`manifest.json` (id, version `2.<YYYYMMDD>.<second of day>` of
`generated_at` — rising every build), `bundle.json`
(`locale`, `pos_lines`, `source_commit`, `generated_at`, `key_count`,
`approved_count`, `omitted` by reason) and `locales/<code>.json`.

**Whose code runs.** Every universal-till script or test this runs is taken
from `meta/source.json`'s `main.commit`, which must be on universal-till
`main` (an ancestor of `origin/main` after `git fetch origin main --tags`)
or be a `vX.Y.Z` tag's commit — GitHub serves a fork's commit by sha
through the parent repo. The workflows check that after the checkout, and
`till_verify.require_released_commit` checks it again before any till code
runs. In the workflow, the **build** job (Weblate token) runs no till code
at all (`--no-scans`) and uploads its artifact straight away; the
**verify** job (no environment, no secret) checks the artifact's sha256
against the build job's outputs and runs the guards
(`build_bundle.py --scan-bundle`) and the till verifier; **publish** runs
only after both, and re-checks the bundle's and `report.json`'s sha256
against the build job's outputs (the verify job could have replaced the
artifact). `review.md` is for people only; publish never reads it.

**Checked against the real till.** `tools/till_verify.py` copies
`tools/till_harness/utt_bundle_harness_test.go` into a throwaway copy of
universal-till at `source_commit` (Go's `internal/` rule rules out importing
it) and runs it: the bundle is signed the way the marketplace signs on
approval (ut-cloud `SignBundle`: the ADR-0165 `content_digest` over every
file but `manifest.json`, `content_signature` and `signature` — this repo
never holds a signing key), goes through the till's own
`MarketplaceInstaller.installBundleFile` and loads through
`Manager.syncLocales` as a fresh first-party layer; an unsigned copy, a
changed locale file or `bundle.json`, a changed manifest (even with a
matching checksum), a locale file swapped after signing (even with a
matching checksum: the content digest catches it) and another key's
signature are all refused.

```sh
export WEBLATE_URL=https://translate.universaltill.com
read -rs WEBLATE_TOKEN && export WEBLATE_TOKEN
python3 tools/build_bundle.py --locale de --till-source ../universal-till --out dist
# or, as the workflow does: build without the guards, then scan the bundle
python3 tools/build_bundle.py --locale de --till-source ../universal-till --out dist --no-scans
python3 tools/build_bundle.py --locale de --till-source ../universal-till \
    --scan-bundle dist/com.universaltill.language-de_<version>_universal.tar.gz
python3 tools/till_verify.py --till ../universal-till --commit <source_commit> \
    --bundle dist/com.universaltill.language-de_<version>_universal.tar.gz --locale de
```

**Environments** (GitHub → Settings → Environments, all limited to `main`):
- `bundle-build`: secret `WEBLATE_BUNDLE_TOKEN` (a read-only Weblate bot
  that can see users' teams and bot flag), variable `WEBLATE_URL`. No
  reviewer. The `validate` job has no environment, so `WEBLATE_URL` must
  also exist as a **repository** variable.
- `bundle-publish` (every language without a human spot-check): secret
  `MARKETPLACE_LANGUAGE_UPLOAD_TOKEN`, variable `MARKETPLACE_BASE_URL`.
  No reviewer: the AI review already gated each string.
- `bundle-publish-human` (en, de, tr): the same secret and variable, plus a
  **required reviewer**. Approving the deployment is the human spot-check:
  read the run's summary (`review.md`) or its artifact first.

## Security

- Public repo: GitHub-hosted runners only, never self-hosted.
- CODEOWNERS (`.github/CODEOWNERS`) puts the owner on every change to the
  publish path: the bundle tools and workflows, `config/`, `scripts/` and
  the sync job and gate. The data the sync owns (`meta/`, which holds the
  source commit and the `legal` labels, and `<area>/en.json`) is not owned:
  it merges by the sync's auto-merge PR only (see the ruleset below), and
  every bundle build re-checks it against universal-till. `.github/` is owned
  wholesale.
- No secret in the repo or its workflows. The sync reads universal-till
  without a credential; the dispatch payload is ignored. The
  `repository_dispatch` sender in universal-till stays optional: the hourly
  schedule needs no secret, so the dispatch only makes the sync faster.
- Weblate pushes with its own SSH key, the only write deploy key, to its own
  branch `weblate/translations`; `weblate-pr.yml` carries the translation
  files into `main` by pull request ("Weblate's push" above). The Weblate API token is a person's or a protected job's, from the
  environment only; the client refuses plain http (except loopback),
  never follows a redirect (urllib would re-send the token to any
  `Location`), rebases pagination links onto `WEBLATE_URL`, and never sends
  the token anywhere but `WEBLATE_URL`'s scheme and host.
- **Private commit email must be on** in Weblate (instance setting
  `PRIVATE_COMMIT_EMAIL_TEMPLATE`, and each user's "private commit email"
  left on). This repo is public: without it, every Weblate commit publishes
  the translator's Zitadel e-mail address.
- **`main` is protected by a ruleset** requiring a pull request and
  code-owner review for everything except the bots' data files
  (`<area>/*.json`, `meta/*.json`, `published/**/*.json`), blocking force-push and deletion. The
  ruleset is managed in `ut-infra` and applied separately, and must require
  the status checks `unit`, `authors` and `paths`. The sync reaches `main`
  only through its auto-merge PR (path gate, `paths` check). CODEOWNERS owns
  `*` first and then takes the owner away from those data files only (a
  code-owner review would stop the auto-merge); any other new file, a root
  `.py` included, needs the owner, and so do dot folders, `docs/`, `config/`,
  `scripts/`, `tools/`, `tests/` and `live-bundles/`. A new kind of bot file
  needs a new owner-less line. Inline Python in the workflows runs with `-I`,
  so it never imports from the checkout. Weblate's `<area>/<code>.json` files
  arrive by the `weblate-pr.yml` pull request, so the deploy key is **not** a bypass actor. Needs repo settings "Allow auto-merge" and "Allow GitHub
  Actions to create and approve pull requests".
- Area ids come from universal-till's `areas.json` and become folders and
  component slugs here, so both tools require `^[a-z0-9-]+$` (words joined
  by single hyphens) and refuse this repo's own folders (`meta`, `tools`,
  `tests`, `config`, `scripts`, `.github`); the sync fails on a bad id.
