"""Check exemptions as code (ut-docs#5415, ADR-0160).

config/check-exemptions.json lists Weblate checks that are known false
positives for one source string. provision_weblate.py merges them into each
English unit's flags as `ignore-<check>` next to the generated flags, so
nobody sets flags by hand in the Weblate UI.

Entry: {"key", "component" (area id or "*"), "check", "reason", "ticket",
        "locales" (optional)}.
`locales` is documentation only: Weblate flags belong to the source string
and silence the check in every language.
"""

import json
import os
import re

# Weblate check ids that may be exempted. The flag is `ignore-` + the id with
# underscores as dashes (Weblate docs, "Customizing behavior"). Checks that
# guard the hard rules (placeholders, max-length, ICU) are not exemptable.
EXEMPTABLE = {
    "same", "reused", "duplicate", "multiple-capital", "end-colon",
    "end-question", "end-stop", "ellipsis", "optional-plural",
    "punctuation-spacing",
}
REQUIRED = ("key", "component", "check", "reason", "ticket")
TICKET = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d+$")
DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "check-exemptions.json")


class ExemptionError(ValueError):
    pass


def normalize_check(check):
    return str(check).strip().replace("_", "-")


def flag_for(check):
    return "ignore-" + normalize_check(check)


def validate(entries):
    """Returns the entries with `check` normalised; raises ExemptionError."""
    if not isinstance(entries, list):
        raise ExemptionError("check-exemptions.json must be a list")
    seen, out = set(), []
    for i, e in enumerate(entries):
        where = f"entry {i}"
        if not isinstance(e, dict):
            raise ExemptionError(f"{where}: must be an object")
        unknown = set(e) - set(REQUIRED) - {"locales"}
        if unknown:
            raise ExemptionError(f"{where}: unknown field(s) {sorted(unknown)}")
        for f in REQUIRED:
            if not isinstance(e.get(f), str) or not e[f].strip():
                raise ExemptionError(f"{where}: {f} is required and must be a non-empty string")
        where = f"entry {i} ({e['key']})"
        check = normalize_check(e["check"])
        if check not in EXEMPTABLE:
            raise ExemptionError(f"{where}: check {e['check']!r} cannot be exempted (allowed: {sorted(EXEMPTABLE)})")
        if not TICKET.match(e["ticket"]):
            raise ExemptionError(f"{where}: ticket must look like org/repo#123")
        if "locales" in e and not (isinstance(e["locales"], list) and e["locales"]
                                   and all(isinstance(x, str) and x for x in e["locales"])):
            raise ExemptionError(f"{where}: locales must be a non-empty list of language codes")
        ident = (e["component"], e["key"], check)
        if ident in seen:
            raise ExemptionError(f"{where}: duplicate exemption for {ident}")
        seen.add(ident)
        out.append(dict(e, check=check))
    return out


def load(path=None):
    """A missing file means no exemptions."""
    path = path or DEFAULT_PATH
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return validate(json.load(f))


def flags_for(entries, component, key):
    """Sorted ignore-* flags for one source string."""
    return sorted({flag_for(e["check"]) for e in entries
                   if e["key"] == key and e["component"] in ("*", component)})


def split_flags(s):
    """Weblate flag string -> tokens, splitting on commas outside quotes."""
    out, cur, quote = [], [], None
    for ch in s or "":
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            cur.append(ch)
        elif ch == ",":
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur).strip())
    return [t for t in out if t]


def merge_flags(base, extra):
    """`base` (generated flags) + extra ignore flags, order-stable, no dupes."""
    toks = split_flags(base)
    for f in extra:
        if f not in toks:
            toks.append(f)
    return ", ".join(toks)


def same_flags(a, b):
    return sorted(split_flags(a)) == sorted(split_flags(b))
