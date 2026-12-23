# Review: the English sync could not merge after a key was removed (ut-docs#8412)

Branch `legal/batch-1223`, 2026-12-23. Found while working the legal string cards
ut-docs#8412 and #8415: the website's English had been corrected on 2026-12-01,
but `website/en.json` here still carried the old sentences.

## Cause

The sync pull request (#31, branch `sync/english`) had been red since 2026-12-08.
Its `unit` job runs `test_committed_config_and_published_tree_are_valid`, which
called `publish_locales.check()` on the committed tree. The website had dropped
four English keys (`wiz.n.deowndevice`, `wiz.price.tse`, `wiz.price.tsemin`,
`wiz.r.defiscal`); they are still in `published/website/*.json`, and the check
reports "key ... is not in English". The sync's path gate forbids it touching
`published/`, and the publish job only runs on `main`, so neither side could
move first. No changed English reached Weblate for 15 days.

A second cause is outside this repo: the job refuses to enable auto-merge
because the `main` ruleset does not require `unit`, `authors` and `paths`
(ut-docs#8724, an ut-infra change). Until that lands the sync pull request is
merged by hand when its checks are green.

## Change

`check(repo, surfaces_file=None, allow_removed_english=False)`. With the flag a
published key that English no longer has is not a problem; every other check is
unchanged (a broken placeholder is still refused). Only the unit test of the
committed tree passes the flag. The `--check` command line, which the publish
job runs on its own fresh output, stays strict.

## Tests

`test_english_key_removed_by_a_sync_does_not_fail_the_committed_tree` was
written first and failed (`TypeError: unexpected keyword argument`). It asserts
the strict check still flags the key, the lenient check does not, and the
lenient check still flags a translation that breaks a placeholder.

## Independent review

A separate Fable agent read the diff before the push: sound and minimal, the
strict path still protects the publish job, and the test can fail in both
directions. One wording point in the docstring was corrected. The alternative,
letting the sync prune `published/`, was judged more invasive (it widens the
path gate).
