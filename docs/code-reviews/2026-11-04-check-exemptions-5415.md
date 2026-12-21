# Review: Weblate check exemptions as code (ut-docs#5415)

Scope: tools/check_exemptions.py (loader, validation, flag merge),
tools/provision_weblate.py (merge into unit flags, component check_flags,
conditional icu_message_format, project instructions), config/check-exemptions.json
(132 entries), docs/check-cleanup/{legal-exemptions-pending,same-untranslated}.json, tests, README.

Checked:
- Hard rules: placeholders, max-length and ICU checks cannot be exempted (validated, tested); placeholders
  and max-length stay enforced on every component.
- Idempotence: unit flags compared as sets (Weblate may reorder); second run makes no write (test); a removed
  exemption is removed from the unit; --dry-run writes nothing. Live --dry-run (read only) works with the bot token.
- Legal subset: no exempted key is in receipts-and-legal or carries the legal label (test); 30 legal entries wait
  in legal-exemptions-pending.json for the owner. Real translation defects (ms/fr/zh end_colon, ms duplicates,
  fr/zh/ms end_stop, untranslated ms sentence) are not exempted.
- Residual risk: flags are per source string, so an exemption also silences the check in the other languages
  for that key (documented; `locales` is informational).
- Full suite: 213 tests OK with UTT_TILL_SOURCE set.

Verdict: safe to merge. Deferred: push-path alert (owner decision), ICU plural migration, English ellipsis cleanup.
