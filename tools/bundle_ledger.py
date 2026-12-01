#!/usr/bin/env python3
"""The live-bundle ledger (ut-docs#7499, ADR-0160 §5).

`live-bundles/<till tag>.json` records, per marketplace channel, the counts
of the bundle that was last published and approved. build_bundle.py measures
a language's `min_coverage` floor against that live approved count instead
of today's English key count, so English growing does not block a publish
that is no smaller than what tills already have.

Written only by the `record` job of publish-bundle.yml, after a successful
upload + approve, from the run's own report.json. Standard library only.
"""

import argparse
import json
import os
import re
import sys

import bundle_refresh
import i18n_map

ID_PREFIX = "com.universaltill.language-"  # build_bundle.ID_PREFIX (not imported: it imports this module)
LEDGER_DIR = "live-bundles"
TAG_RE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")
CHANNELS = ("stable", "beta", "alpha")
SCHEMA = 1


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class LedgerError(Exception):
    pass


def path_for(repo, tag):
    if not isinstance(tag, str) or not TAG_RE.fullmatch(tag):
        raise LedgerError(f"{tag!r} is not a till language tag")
    return os.path.join(repo, LEDGER_DIR, f"{tag}.json")


def _positive_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def live_entry(repo, tag, channel):
    """(entry, "") or (None, why). Never raises: a miss means the caller
    falls back to the English-count rule."""
    try:
        path = path_for(repo, tag)
    except LedgerError as e:
        return None, f"bad entry: {e}"
    if not os.path.exists(path):
        return None, "no ledger file"
    try:
        doc = load_json(path)
    except (OSError, ValueError) as e:
        return None, f"unreadable: {e}"
    if not isinstance(doc, dict):
        return None, "bad entry: document"
    if doc.get("schema") != SCHEMA:
        return None, "bad entry: schema"
    if doc.get("locale") != tag:
        return None, "bad entry: locale"
    channels = doc.get("channels")
    entry = channels.get(channel) if isinstance(channels, dict) else None
    if entry is None:
        return None, f"no {channel} entry"
    if not isinstance(entry, dict):
        return None, "bad entry: entry"
    if not _positive_int(entry.get("approved_count")):
        return None, "bad entry: approved_count"
    if not bundle_refresh.VERSION_RE.match(str(entry.get("version") or "")):
        return None, "bad entry: version"
    return entry, ""


def record(repo, report, channel, run_id):
    """Write the published bundle's counts. Returns whether the file changed."""
    if channel not in CHANNELS:
        raise LedgerError(f"channel {channel!r} is not one of {', '.join(CHANNELS)}")
    if not report.get("publishable"):
        raise LedgerError("the report is not publishable: nothing was published, nothing is recorded")
    info = report.get("bundle_json") or {}
    tag = report.get("locale")
    plugin_id = report.get("plugin_id")
    if plugin_id != ID_PREFIX + str(tag) or info.get("locale") not in (None, tag):
        raise LedgerError(f"report is for {plugin_id!r}, not {ID_PREFIX}{tag}")
    if not _positive_int(info.get("approved_count")):
        raise LedgerError("approved_count < 1: an empty bundle is never recorded")
    if not bundle_refresh.VERSION_RE.match(str(report.get("version") or "")):
        raise LedgerError("report version is not a bundle version")
    if not isinstance(run_id, int) or isinstance(run_id, bool) or run_id < 1:
        raise LedgerError("run id must be a positive integer")
    path = path_for(repo, tag)
    try:
        doc = load_json(path) if os.path.exists(path) else {}
    except (OSError, ValueError):
        doc = {}
    channels = doc.get("channels") if doc.get("schema") == SCHEMA and isinstance(doc.get("channels"), dict) else {}
    channels = dict(channels)
    channels[channel] = {
        "version": report["version"],
        "approved_count": info["approved_count"],
        "key_count": info.get("key_count"),
        "source_commit": info.get("source_commit"),
        "published_at": info.get("generated_at"),
        "run_id": run_id,
    }
    new = {"schema": SCHEMA, "plugin_id": plugin_id, "locale": tag,
           "channels": {c: channels[c] for c in CHANNELS if c in channels}}
    text = i18n_map.dumps(new, sort=False)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record a published bundle's counts in live-bundles/.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--report", required=True)
    rec.add_argument("--channel", required=True)
    rec.add_argument("--run-id", required=True, type=int)
    rec.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    args = ap.parse_args(argv)
    try:
        changed = record(args.repo, load_json(args.report), args.channel, args.run_id)
    except (LedgerError, OSError, ValueError) as e:
        print(f"ledger refused: {e}", file=sys.stderr)
        return 2
    line = f"changed={'true' if changed else 'false'}"
    print(line)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
