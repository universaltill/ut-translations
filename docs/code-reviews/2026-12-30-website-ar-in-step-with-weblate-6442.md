# website/ar.json brought back in step with Weblate (ut-docs#6442)

**What:** adds the 8 `pay.*` website texts that Weblate holds and main lacked.
**Why:** #57 merged while Weblate had one newer local commit on the same file.
Its rebase then failed on `website/ar.json` and it locked every component.
With the same file on both sides the rebase is clean and nothing is reset.
**Checked:** the 577 texts on main are identical in Weblate; 8 added, 0 changed,
0 lost; every key exists in English. The 8 texts are already live on the website.
**Review:** self-review of a data-only change. **Pre-flight:** walked, nothing applies.
**Verdict:** merge.
