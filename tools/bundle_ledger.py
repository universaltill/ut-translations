#!/usr/bin/env python3
"""The live-bundle ledger (ut-docs#7499, ADR-0160 §5).

`live-bundles/<till tag>.json` records, per marketplace channel, the counts
of the bundle that was last published and approved. build_bundle.py measures
a language's `min_coverage` floor against that live approved count instead
of today's English key count, so English growing does not block a publish
that is no smaller than what tills already have.

Two halves, both in publish-bundle.yml (ut-docs#6442: no job commits to main):

  record  after a successful upload + approve, writes the entry from the run's
          own report.json; the job keeps it as the run artifact
          `live-bundle-<tag>-<channel>` (90 days, the most GitHub allows).
  fetch   before a build, reads the newest publish run's artifact over the committed
          file, which is the reviewed seed for when no artifact is left.

`fetch` trusts an artifact only when the run that made it is a
workflow_dispatch run of publish-bundle.yml on this repository's main, at a
commit that is on main: a run's artifacts can only be written by that run, so
a write key or token that can push branches, tags or other workflows cannot
set the floor. Anything else is skipped with a line on stderr. GitHub not
answering, or a trusted run with a bad entry, is an error: the build stops
instead of measuring against an old number.

Standard library and the `gh` command only.
"""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import zipfile

import bundle_refresh
import i18n_map
import locales

ID_PREFIX = "com.universaltill.language-"  # build_bundle.ID_PREFIX (not imported: it imports this module)
LEDGER_DIR = "live-bundles"
TAG_RE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")
CHANNELS = ("stable", "beta", "alpha")
SCHEMA = 1
WORKFLOW_PATH = ".github/workflows/publish-bundle.yml"
MAX_ENTRY_BYTES = 64 * 1024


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
    return check_entry(doc, tag, channel)


def check_entry(doc, tag, channel):
    """live_entry's rules on a loaded document."""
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


class GitHub:
    """GitHub's REST API through `gh api` (it drops the token when a download
    redirects to the storage host, which urllib would not)."""

    def bytes(self, path):
        r = subprocess.run(["gh", "api", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise LedgerError(f"gh api {path}: {r.stderr.decode(errors='replace').strip()[:300]}")
        return r.stdout

    def json(self, path):
        return json.loads(self.bytes(path))


def untrusted(gh, gh_repo, run, main_sha):
    """Why the run is not one of main's publish runs, or ""."""
    if run.get("path") != WORKFLOW_PATH:
        return f"workflow {run.get('path')!r}"
    if run.get("event") != "workflow_dispatch":
        return f"event {run.get('event')!r}"
    if run.get("head_branch") != "main":
        return f"branch {run.get('head_branch')!r}"
    if (run.get("head_repository") or {}).get("full_name") != gh_repo:
        return "another repository"
    # A tag called `main` also reports head_branch "main".
    sha = str(run.get("head_sha"))
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return "no commit"
    status = gh.json(f"repos/{gh_repo}/compare/{sha}...{main_sha}").get("status")
    return "" if status in ("ahead", "identical") else f"commit {sha[:12]} is not on main"


def _read_entry(data, tag, channel, run_id):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            (member,) = z.infolist()
            if member.filename != f"{tag}.json" or member.file_size > MAX_ENTRY_BYTES:
                raise LedgerError(f"run {run_id}: unexpected artifact content {member.filename!r}")
            doc = json.loads(z.read(member))
    except (zipfile.BadZipFile, ValueError) as e:
        raise LedgerError(f"run {run_id}: unreadable artifact: {e}") from None
    entry, why = check_entry(doc, tag, channel)
    if entry is None:
        raise LedgerError(f"run {run_id}: {why}")
    if entry.get("run_id") != run_id:
        raise LedgerError(f"run {run_id}: the entry names run {entry.get('run_id')!r}")
    return entry


def fetch(repo, gh, gh_repo, tag, channel):
    """Put the last publish run's entry over the committed one. Returns
    whether the file changed."""
    path = path_for(repo, tag)
    if channel not in CHANNELS:
        raise LedgerError(f"channel {channel!r} is not one of {', '.join(CHANNELS)}")
    name = f"live-bundle-{tag}-{channel}"
    found, page = [], 1
    while True:
        batch = gh.json(f"repos/{gh_repo}/actions/artifacts?name={name}&per_page=100&page={page}").get("artifacts") or []
        found += batch
        if len(batch) < 100:
            break
        page += 1
    main_sha = gh.json(f"repos/{gh_repo}/git/ref/heads/main")["object"]["sha"] if found else None
    entry = None
    # Newest RUN first, not newest upload: "Re-run jobs" on an old run uploads
    # again under its old, lower run id and must not become the live count.
    for a in sorted(found, key=lambda a: (a.get("workflow_run") or {}).get("id") or 0, reverse=True):
        run_id = (a.get("workflow_run") or {}).get("id")
        if a.get("name") != name or a.get("expired") or not run_id:
            continue
        why = untrusted(gh, gh_repo, gh.json(f"repos/{gh_repo}/actions/runs/{run_id}"), main_sha)
        if why:
            print(f"live bundle: artifact of run {run_id} ignored: {why}", file=sys.stderr)
            continue
        entry = _read_entry(gh.bytes(f"repos/{gh_repo}/actions/artifacts/{a['id']}/zip"), tag, channel, run_id)
        break
    if entry is None:
        print(f"live bundle: no usable {name} artifact; the committed {LEDGER_DIR}/{tag}.json stands", file=sys.stderr)
        return False
    seed, _ = live_entry(repo, tag, channel)
    if seed and bundle_refresh.version_time(seed["version"]) >= bundle_refresh.version_time(entry["version"]):
        print(f"live bundle: the committed {seed['version']} is not older than run {entry['run_id']}'s", file=sys.stderr)
        return False
    print(f"live bundle: {entry['version']} ({entry['approved_count']} approved) from run {entry['run_id']}", file=sys.stderr)
    return _write(path, tag, channel, entry)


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
    return _write(path_for(repo, tag), tag, channel, {
        "version": report["version"],
        "approved_count": info["approved_count"],
        "key_count": info.get("key_count"),
        "source_commit": info.get("source_commit"),
        "published_at": info.get("generated_at"),
        "run_id": run_id,
    })


def _write(path, tag, channel, entry):
    """Set one channel's entry, keeping the others. Returns whether the file changed."""
    try:
        doc = load_json(path) if os.path.exists(path) else {}
    except (OSError, ValueError):
        doc = {}
    channels = doc.get("channels") if doc.get("schema") == SCHEMA and isinstance(doc.get("channels"), dict) else {}
    channels = dict(channels)
    channels[channel] = entry
    new = {"schema": SCHEMA, "plugin_id": ID_PREFIX + tag, "locale": tag,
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


def main(argv=None, github=None):
    ap = argparse.ArgumentParser(description="The published bundles' counts, live-bundles/.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--report", required=True)
    rec.add_argument("--channel", required=True)
    rec.add_argument("--run-id", required=True, type=int)
    fet = sub.add_parser("fetch")
    fet.add_argument("--locale", required=True, help="Weblate language code")
    fet.add_argument("--channel", required=True)
    fet.add_argument("--github-repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    for p in (rec, fet):
        p.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    args = ap.parse_args(argv)
    try:
        if args.cmd == "record":
            changed = record(args.repo, load_json(args.report), args.channel, args.run_id)
        elif locales.load_config(args.repo)["overrides"].get(args.locale, {}).get("min_coverage"):
            changed = fetch(args.repo, github or GitHub(), args.github_repo, locales.till_tag(args.locale), args.channel)
        else:
            print(f"{args.locale} has no min_coverage: no live count needed", file=sys.stderr)
            changed = False
    except (LedgerError, locales.LocaleError, OSError, ValueError, KeyError, TypeError) as e:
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
