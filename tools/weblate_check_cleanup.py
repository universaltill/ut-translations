#!/usr/bin/env python3
"""Clear mechanical failing checks in Weblate (ut-docs#5415, part of #4354).

Subcommands (all read-only unless --execute is given):

  audit    placeholder parity of EVERY unit of EVERY language vs English
           (hard rule gate). Exit 1 on any mismatch.
  plan     dry run: what would be edited / suggested, per language and class.
  apply    audit gate (exit 1 on any placeholder mismatch other than the
           MANUAL placeholder fixes), then the plan: class A edits (PATCH
           target, state 20 "translated", never 30; a unit below 20, e.g.
           needs editing, is skipped, never promoted) and legal-set
           suggestions; every write is appended to the audit jsonl.
           Idempotent and resumable. --execute is accepted by apply only.
  counts   table of units with a failing check per language (before/after).
  sheet    write the human sheet for the legal subset.

Rules (BA plan, ADR-0160):
  * Legal / money / tax / fiscal units (component receipts-and-legal, or
    the `legal` label in meta/<component>.json for the unit's key; a key or
    component missing from meta counts as legal: fail closed) are NEVER
    edited: suggestion + sheet row only.
  * Nothing is approved here: edits are saved as translated (20), the
    approver is another account.
  * An edit is refused if the placeholder multiset differs from English.

The token is read from the macOS Keychain service `weblate-codex` (or
WEBLATE_TOKEN) at runtime and is never printed or written.
"""

import argparse
import collections
import datetime
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://translate.universaltill.com"
PROJECT = "universal-till"
ACTOR = "bot-universal-till-ai-reviewer-codex"
MODEL = "claude-sonnet-5-5"
LANGS = ["de", "es", "pt", "tr", "ar", "fa", "fr", "ms", "zh_Hans"]
LEGAL_COMPONENTS = {"receipts-and-legal"}
NNBSP = "\u202f"

# printf verbs (no space flag: "5.5% or" is prose), "%%", Go templates,
# {name}/{0} braces.
PLACEHOLDER_RE = re.compile(
    r"%%|%(?:\[\d+\])?[-+#0]*\d*(?:\.\d+)?[a-zA-Z]|\{\{[^}]*\}\}|\{[A-Za-z0-9_]+\}"
)

# Hand-reviewed rewrites: unit id -> (check, expected current text, new text).
# The current text is asserted before writing so a changed unit is skipped.
MANUAL = {
    # ms: the label is "Pick one:" but the translation said "Other keys"
    28896: ("end_colon", "Kunci Lain",
            "Elemen ini memaparkan lebih daripada satu teks. Pilih satu:"),
    30165: ("end_colon", "Pembantu Sembang", "Pembantu:"),
    30378: ("end_colon", "Keizinan", "Meminta kebenaran:"),
    # zh_Hans: same three, mirror the English colon (full-width)
    29619: ("end_colon", "其他按键", "此元素显示多条文本，请选择一条："),
    30439: ("end_colon", "聊天助手", "聊天助手："),
    30652: ("end_colon", "权限", "请求的权限："),
    # fr: typo '£' for ':'
    30104: ("end_colon", "Demandes d'accès£", "Demandes d'accès" + NNBSP + ":"),
    # fr: literal percent must stay '%%' (English '%d%%'); '%d %' breaks printf
    28082: ("placeholders", "Téléchargement de la mise à jour… %d %",
            "Téléchargement de la mise à jour… %d %%"),
    # fr: 85 chars vs max-length 60
    28167: ("max-length",
            "Maintenez la touche Alt enfoncée ou faites un clic avec Alt sur n'importe quel texte",
            "Alt+clic ou appui long sur un texte"),
}

# Proposed shorter zpaper texts (legal subset: suggestion only). id -> new.
ZPAPER_SHORTER = {
    33753: "Nouveau fond",                       # fr new_float, max 20
    33765: "Paiements OKC caisse",               # fr till_tenders, max 20
    33767: "%s (clôturé en cours)",              # fr z_closed_mid, max 30
    33774: "Tickets annulés, hors CA",           # fr stornos_note, max 31
    34044: "TIDAK PADAN (peranti %d lwn kaunter %d)",  # ms mismatch, max 42
    34050: "%s (ditutup dlm tempoh)",            # ms z_closed_mid, max 30
    34057: "Resit batal, bukan hasil",           # ms stornos_note, max 31
}

# Other judgement proposals for legal-set units (suggestion + sheet only).
LEGAL_PROPOSALS = {
    25756: "Anggap kod ini sebagai kod bar produk biasa, walaupun kod bar "
           "berat/harga terbenam diaktifkan untuk kedai ini.",
    31287: "Baucar %s (%s)",
    31293: "Kod bar",
    31316: "Baucar",
    31058: "Moyen de paiement",
    33524: "Moyen de paiement",
}


# ----------------------------------------------------------------- pure logic

def editable_state(state):
    """Edits save state 20: only a translated (20) or approved (30) unit may
    be rewritten; needs-editing/empty (<20) would be promoted, read-only
    (>=100) is not ours."""
    return state is not None and 20 <= state < 100


def as_list(target):
    """Weblate target: a list of plural forms, sometimes a bare string."""
    if target is None:
        return []
    return [target] if isinstance(target, str) else list(target)

def placeholders(text):
    return sorted(PLACEHOLDER_RE.findall(text or ""))


def placeholders_equal(src, tgt):
    return placeholders(src) == placeholders(tgt)


def is_legal(unit, meta):
    """meta: {component: {key: row}} from meta/<component>.json. Unknown
    component or key -> legal (fail closed)."""
    comp = comp_of(unit)
    if comp in LEGAL_COMPONENTS:
        return True
    row = (meta.get(comp) or {}).get(unit.get("context"))
    if row is None:
        return True
    return "legal" in (row.get("labels") or [])


def load_meta(repo):
    """{component: {key: row}} for every meta/<component>.json (not
    areas.json, not the source*.json commit records)."""
    d = os.path.join(repo, "meta")
    out = {}
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json") or fn == "areas.json" or fn.startswith("source"):
            continue
        with open(os.path.join(d, fn), encoding="utf-8") as f:
            out[fn[:-5]] = json.load(f)
    return out


_TERMINATORS = ".。!?！？…:：;；"


def _ends_stop(s):
    s = s.rstrip()
    return s.endswith(".") and not s.endswith("..")


def _last_word_len(s):
    m = re.search(r"([^\W\d_]+)\.$", s.rstrip())
    return len(m.group(1)) if m else 0


def fix_end_stop(lang, src, tgt):
    """Mirror the English final full stop. Returns the new target, or None
    when no safe mechanical change applies (fr, ms, zh_Hans only)."""
    if lang not in ("fr", "ms", "zh_Hans") or not tgt or not src:
        return None
    stop = "。" if lang == "zh_Hans" else "."
    body = tgt.rstrip()
    if _ends_stop(src):
        if body[-1] in _TERMINATORS:
            return None  # already ends in punctuation (?, !, ), colon...)
        return body + stop
    # English has no full stop: drop the one the translator added
    if body.endswith(stop) and not body.endswith(stop * 2) and \
            not body.endswith("…") and _last_word_len(body) != 1:
        if lang != "zh_Hans" and 0 < _last_word_len(body) <= 3:
            return None  # likely an abbreviation (max., etc.)
        return body[:-1].rstrip()
    return None


_FR_PUNCT_RE = re.compile(r"(?<=[^\s\u00a0\u202f])([:;?!])(?=\s|$)")


def fix_fr_spacing(tgt):
    """French: narrow no-break space before : ; ? ! (existing nbsp/nnbsp is
    kept). Not inside URLs/times (punctuation must end a word group)."""
    if not tgt:
        return None
    new = _FR_PUNCT_RE.sub(lambda m: NNBSP + m.group(1), tgt)
    # '://' and digits like 12:30 are not followed by space/end, so are safe
    return new if new != tgt else None


def same_text(a, b):
    """Weblate normalises French U+202F to U+00A0 on save; treat as equal."""
    return a.replace(NNBSP, "\u00a0") == b.replace(NNBSP, "\u00a0")


def trailing_only_diff(old, new):
    """True when old and new differ only in trailing punctuation/space."""
    a = old.rstrip(_TERMINATORS + " \u202f\u00a0")
    b = new.rstrip(_TERMINATORS + " \u202f\u00a0")
    return a == b


def propose(unit, check, legal):
    """Return (new_text, class) for one unit x check, or (None, reason)."""
    uid = unit["id"]
    src = "".join(unit["source"])
    tgt = "".join(unit["target"])
    lang = unit["language_code"]
    if uid in MANUAL and MANUAL[uid][0] == check:
        _, old, new = MANUAL[uid]
        if tgt != old and tgt != new:
            return None, "drift"
        return new, "H" if legal else "A"
    if legal and uid in ZPAPER_SHORTER and check in ("max-length", "translated"):
        return ZPAPER_SHORTER[uid], "H"
    if legal and uid in LEGAL_PROPOSALS and check == "same":
        return LEGAL_PROPOSALS[uid], "H"
    new = None
    if check == "end_stop":
        new = fix_end_stop(lang, src, tgt)
        if new is not None and not trailing_only_diff(tgt, new):
            new = None
    elif check == "punctuation_spacing" and lang == "fr":
        new = fix_fr_spacing(tgt)
    if new is None or new == tgt:
        return None, "none"
    return new, "H" if legal else "A"


# ------------------------------------------------------------------ API client

def token():
    t = os.environ.get("WEBLATE_TOKEN")
    if t:
        return t.strip()
    return subprocess.check_output(
        ["security", "find-generic-password", "-s", "weblate-codex", "-w"]
    ).decode().strip()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self, base=BASE, tok=None, timeout=60):
        if not base.startswith("https://"):
            raise SystemExit("https only")
        self.base = base.rstrip("/")
        self._tok = tok or token()
        self.timeout = timeout
        self._op = urllib.request.build_opener(_NoRedirect)

    def call(self, method, url, body=None, tries=4):
        if not url.startswith("http"):
            url = self.base + url
        if not url.startswith(self.base + "/"):
            raise SystemExit("refusing foreign URL")
        data = json.dumps(body).encode() if body is not None else None
        for i in range(tries):
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Token " + self._tok,
                "Content-Type": "application/json", "Accept": "application/json"})
            try:
                with self._op.open(req, timeout=self.timeout) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                msg = e.read()[:300].decode("utf-8", "replace")
                if e.code in (429, 502, 503, 504) and i < tries - 1:
                    time.sleep(2 ** i)
                    continue
                raise RuntimeError("HTTP %d %s %s: %s" % (e.code, method, url, msg))
            except (urllib.error.URLError, TimeoutError) as e:
                if i < tries - 1:
                    time.sleep(2 ** i)
                    continue
                raise RuntimeError("network %s %s: %s" % (method, url, e))

    def units(self, q):
        out, url = [], "/api/units/?page_size=500&q=" + urllib.parse.quote(q)
        while url:
            d = self.call("GET", url)
            out += d["results"]
            url = d["next"]
        return out


def comp_of(unit):
    return unit["translation"].rstrip("/").split("/")[-2]


def audit_units(units_by_lang):
    """units_by_lang: {lang: [unit]} -> list of mismatches."""
    bad = []
    for lang, us in units_by_lang.items():
        for u in us:
            t = "".join(u["target"])
            if not t:
                continue
            s = "".join(u["source"])
            if not placeholders_equal(s, t):
                bad.append((lang, u["id"], u["context"], s, t))
    return bad


# ------------------------------------------------------------------ audit log

class Log:
    def __init__(self, path):
        self.path = path
        self.done = set()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("unit_id") is not None:
                        self.done.add((r["unit_id"], r["action"], r["check"]))

    def has(self, uid, action, check):
        return (uid, action, check) in self.done

    def write(self, rec):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.done.add((rec["unit_id"], rec["action"], rec["check"]))


def record(unit, check, cls, action, old, new, before, after, reason):
    return {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "actor": ACTOR, "unit_id": unit["id"], "component": comp_of(unit),
        "lang": unit["language_code"], "key": unit["context"], "check": check,
        "class": cls, "action": action, "old": old, "new": new, "reason": reason,
        "state_before": before, "state_after": after, "approved_by": None,
        "placeholders_equal": placeholders_equal("".join(unit["source"]), new),
        "previous_source_set": bool(unit.get("previous_source")), "model": MODEL,
    }


# ------------------------------------------------------------------- planning

CHECKS = ["end_stop", "punctuation_spacing", "end_colon", "max-length", "translated", "same"]


def collect(client, langs, meta):
    """-> list of dict(unit, check, new, cls) for every actionable item."""
    items, seen = [], set()
    for lang in langs:
        for chk in CHECKS:
            for u in client.units("language:%s AND check:%s" % (lang, chk)):
                legal = is_legal(u, meta)
                new, cls = propose(u, chk, legal)
                if new is None:
                    continue
                key = (u["id"], new)
                if key in seen:
                    continue
                seen.add(key)
                items.append({"unit": u, "check": chk, "new": new, "cls": cls})
        # placeholder defects found by the audit but not flagged by Weblate
    for u in (x for lang in langs for x in client.units("language:%s" % lang)
              if x["id"] in MANUAL and MANUAL[x["id"]][0] == "placeholders"):
        key = (u["id"], MANUAL[u["id"]][2])
        if key not in seen:
            seen.add(key)
            items.append({"unit": u, "check": "placeholders",
                          "new": MANUAL[u["id"]][2], "cls": "H" if is_legal(u, meta) else "A"})
    return items


def summarize(items):
    c = collections.Counter((i["unit"]["language_code"], i["cls"], i["check"]) for i in items)
    return c


def apply_items(client, items, log, execute):
    stats = collections.Counter()
    errors = []
    for it in items:
        u, chk, new, cls = it["unit"], it["check"], it["new"], it["cls"]
        uid, lang = u["id"], u["language_code"]
        action = "edit" if cls == "A" else "suggestion"
        if log.has(uid, action, chk):
            stats["skipped_done"] += 1
            continue
        src = "".join(u["source"])
        if not placeholders_equal(src, new) and chk != "placeholders":
            errors.append((uid, "placeholder mismatch in proposal"))
            stats["abort"] += 1
            raise SystemExit("ABORT: proposal breaks placeholders for unit %d" % uid)
        if action == "edit" and not editable_state(u.get("state")):
            stats["skipped_needs_editing"] += 1
            continue
        if not execute:
            stats["%s_%s_%s" % (action, lang, cls)] += 1
            continue
        try:
            fresh = client.call("GET", "/api/units/%d/" % uid)
            cur = "".join(fresh["target"])
            if action == "edit":
                if same_text(cur, new):
                    stats["skipped_already"] += 1
                    continue
                if cur != "".join(u["target"]):
                    errors.append((uid, "drifted since planning"))
                    continue
                before = fresh["state"]
                if not editable_state(before):
                    stats["skipped_needs_editing"] += 1
                    continue
                res = client.call("PATCH", "/api/units/%d/" % uid,
                                  {"target": [new], "state": 20})
                after_t = "".join(res.get("target", []))
                if not same_text(after_t, new) or not placeholders_equal(src, after_t):
                    raise SystemExit("ABORT: verify failed for unit %d" % uid)
                log.write(record(fresh, chk, cls, "edit", cur, after_t, before,
                                 res.get("state"), "mechanical " + chk))
            else:
                sug = client.call("GET", "/api/units/%d/suggestions/" % uid) \
                    if fresh.get("has_suggestion") else {"results": []}
                if any(as_list(s.get("target")) == [new] for s in sug.get("results", [])):
                    stats["skipped_already"] += 1
                    continue
                client.call("POST", "/api/units/%d/suggestions/" % uid, {"target": [new]})
                log.write(record(fresh, chk, cls, "suggestion", cur, new,
                                 fresh["state"], fresh["state"],
                                 "legal subset: suggestion only"))
            stats["%s_%s_%s" % (action, lang, cls)] += 1
        except RuntimeError as e:
            errors.append((uid, str(e)))
    return stats, errors


def counts_table(client, langs):
    rows = []
    for lang in langs:
        d = client.call("GET", "/api/units/?page_size=1&q=" + urllib.parse.quote(
            "language:%s AND has:check" % lang))
        rows.append((lang, d["count"]))
    out = ["| language | units with a failing check |", "|---|---|"]
    out += ["| %s | %d |" % r for r in rows]
    out.append("| total | %d |" % sum(r[1] for r in rows))
    return "\n".join(out)


def write_sheet(path, client, langs, meta):
    """Every failing legal unit gets a row, with a proposal when one exists."""
    lines = ["# Legal / money / tax / fiscal subset: proposed changes (ut-docs#5415)", "",
             "Suggestions only. None of these texts was edited. Every row needs",
             "**human-reviewers approval** (README legal rule); bots never approve.", "",
             "| unit id | lang | key | English | current | proposed | check | reason | status |",
             "|---|---|---|---|---|---|---|---|---|"]
    seen = {}
    for lang in langs:
        for u in client.units("language:%s AND has:check" % lang):
            if not is_legal(u, meta):
                continue
            seen[u["id"]] = u
    checks_by = collections.defaultdict(list)
    for lang in langs:
        for chk in CHECKS + ["duplicate", "multiple_capital", "reused", "end_question"]:
            for u in client.units("language:%s AND check:%s" % (lang, chk)):
                if u["id"] in seen:
                    checks_by[u["id"]].append(chk)

    def esc(s):
        return s.replace("|", "\\|").replace("\n", " ")
    for uid, u in sorted(seen.items(), key=lambda kv: (kv[1]["language_code"], kv[0])):
        proposed, reason = "", "no mechanical fix; owner/human decision (exemption or wording)"
        chks = checks_by.get(uid) or ["?"]
        for chk in chks:
            new, cls = propose(u, chk, True)
            if new:
                proposed, reason = new, "proposed via %s" % chk
                break
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s | needs human-reviewers approval |" % (
            uid, u["language_code"], u["context"], esc("".join(u["source"])),
            esc("".join(u["target"])), esc(proposed), ", ".join(chks), reason))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return len(seen)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["audit", "plan", "apply", "counts", "sheet"])
    ap.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
                    help="this repo (legal keys come from its meta/<component>.json)")
    ap.add_argument("--langs", default=",".join(LANGS))
    ap.add_argument("--log", default="docs/check-cleanup/%s-run1.jsonl" % datetime.date.today())
    ap.add_argument("--sheet", default="docs/check-cleanup/legal-sheet.md")
    ap.add_argument("--execute", action="store_true", help="really write (apply only)")
    ap.add_argument("--limit", type=int, default=0, help="apply: stop after N items")
    a = ap.parse_args(argv)
    if a.execute and a.cmd != "apply":
        ap.error("--execute is only for apply")
    langs = a.langs.split(",")
    c = Client()
    if a.cmd == "counts":
        print(counts_table(c, langs))
        return 0
    legal = load_meta(a.repo)
    if a.cmd == "sheet":
        print("sheet rows:", write_sheet(a.sheet, c, langs, legal))
        return 0
    byl = {l: c.units("language:" + l) for l in langs}
    bad = audit_units(byl)
    print("placeholder audit: %d units, %d mismatches" % (sum(map(len, byl.values())), len(bad)))
    for b in bad:
        print("  MISMATCH", b[0], b[1], b[2], repr(b[3][:70]), "=>", repr(b[4][:70]))
    if a.cmd == "audit":
        return 1 if bad else 0
    # Apply gate: only the hand-reviewed MANUAL placeholder fixes may be
    # outstanding; any other mismatch stops the run before a write.
    allowed = {uid for uid, m in MANUAL.items() if m[0] == "placeholders"}
    blocking = [b for b in bad if b[1] not in allowed]
    if a.cmd == "apply" and blocking:
        print("audit gate: %d placeholder mismatch(es) outside the MANUAL fixes; nothing applied"
              % len(blocking))
        return 1
    items = collect(c, langs, legal)
    # placeholder fixes first (hard rule), then the rest
    items.sort(key=lambda i: (i["check"] != "placeholders", i["unit"]["language_code"], i["unit"]["id"]))
    for (lang, cls, chk), n in sorted(summarize(items).items()):
        print("plan %-8s class %s %-20s %d" % (lang, cls, chk, n))
    if a.cmd == "plan":
        return 0
    if a.limit:
        items = items[:a.limit]
    stats, errors = apply_items(c, items, Log(a.log), a.execute)
    print(json.dumps(dict(stats), indent=1))
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
