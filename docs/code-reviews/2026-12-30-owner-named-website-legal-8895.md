# The owner is named as approver of website legal texts (ut-docs#8895)

**Shipped:** `config/publish-policy.json` `human_reviewers` was empty, so no
website legal text could ever leave English. It now names the owner's Weblate
account. Owner's order, 2026-12-30: publish the Arabic for the 125 legal
website texts.

**What it opens:** a legal text ships only when its current wording was
approved by this account and written by another one. Dry run against live
Weblate with the change: all 13 languages give the same result as before.

**What it does not open:** the terms and privacy pages. ut-website serves those
translated only when a translated page file exists, and there is none.

**Finding (accepted):** the approvals are saved through the owner's account by
`tools/bulk_locale.py approve-legal`, on the owner's word, so this list records
whose decision it was, not that the owner read each text. The policy file says so.

**Review:** self-review of a one-line settings change. The texts have their own
independent legal check (record in ut-docs `legal-reviews/`).

**Checked:** the whole suite, 844 passed, 81 skipped. With the approvals saved, a dry run gives Arabic 577 of 577 and every other language as before.

**Pre-flight:** walked; no secret, no user-facing text in this repo's code.

**Verdict:** merge.
