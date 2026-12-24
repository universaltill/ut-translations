#!/usr/bin/env python3
"""Turn Weblate's branch into one commit of translation files on top of main
(ut-docs#6442).

Weblate pushes to its own branch (`weblate/translations`) with a write
deploy key. That branch is never merged: this tool, run from main's own
checkout by weblate-pr.yml, copies ONLY the translation files Weblate
changed into a new commit made by the job, and the pull request carries
that commit. So:

- nothing but `<component>/<language>.json` can reach main this way. The
  components are the till areas and synced surfaces ALREADY on main (read
  from main, never from Weblate's branch); `en.json` is not Weblate's to
  write. Any other changed path on Weblate's branch (a workflow, a tool,
  config, metadata, a ledger file, a symlink, an executable) refuses the
  whole run: it means Weblate is misconfigured or its key is misused;
- no Weblate commit, author or message reaches main;
- each file must be a flat JSON object of strings;
- a file main changed after Weblate's branch was based on it is refused
  (unless main already equals Weblate's copy), never overwritten.

Usage (cwd or --repo: a clean checkout whose HEAD is <main>):
  python3 tools/weblate_pr.py --main origin/main --weblate origin/weblate/translations

Exit 0 with `changed=true|false` (also to $GITHUB_OUTPUT); exit 1 "refused".
Standard library only.
"""

import argparse
import json
import os
import re
import subprocess
import sys

import locales
import sync_english

_PATH_RE = re.compile(r"\A([a-z0-9][a-z0-9_-]*)/([A-Za-z0-9_]+)\.json\Z")
MAX_FILE_BYTES = 5 * 1024 * 1024


class Refused(Exception):
    pass


def _git(repo, *args, check=True, text=True):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=text)
    if check and r.returncode:
        err = r.stderr if text else r.stderr.decode("utf-8", "replace")
        raise Refused(f"git {args[0]} failed: {err.strip()}")
    return r


def known_components(repo, main):
    """Till areas and synced surfaces as main has them."""
    try:
        areas = json.loads(_git(repo, "show", f"{main}:meta/areas.json").stdout)
        if not isinstance(areas, dict):
            raise ValueError("meta/areas.json is not an object")
        known = set(areas)
        r = _git(repo, "show", f"{main}:config/surfaces.json", check=False)
        if r.returncode == 0:
            for sp in json.loads(r.stdout)["surfaces"].values():
                known.add(sp["component"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Refused(f"cannot read the known components from {main}: {e}") from None
    out = set()
    for c in known:
        # Only a component whose English is already on main: a new one needs
        # a person (and a Weblate component) first.
        if (isinstance(c, str) and c not in sync_english._NOT_AREAS
                and _git(repo, "cat-file", "-e", f"{main}:{c}/en.json", check=False).returncode == 0):
            out.add(c)
    return out


def allowed(path, components):
    m = _PATH_RE.match(path)
    return bool(m and m.group(1) in components and m.group(2) != "en" and locales.CODE_RE.fullmatch(m.group(2)))


def check_content(repo, weblate, path):
    blob = _git(repo, "show", f"{weblate}:{path}", text=False).stdout
    if len(blob) > MAX_FILE_BYTES:
        return f"{path!r}: larger than {MAX_FILE_BYTES} bytes"
    try:
        doc = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return f"{path!r}: not UTF-8 JSON ({e})"
    if not isinstance(doc, dict) or not all(isinstance(v, str) for v in doc.values()):
        return f"{path!r}: not a flat JSON object of strings"
    return None


def build(repo, main, weblate):
    """-> True when a commit was made on top of `main`, False when Weblate's
    branch holds nothing main lacks. Raises Refused; the checkout is left as
    it was."""
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != _git(repo, "rev-parse", f"{main}^{{commit}}").stdout.strip():
        raise Refused(f"the checkout is not at {main}")
    if _git(repo, "status", "--porcelain").stdout.strip():
        raise Refused("the checkout is not clean")
    tip = _git(repo, "rev-parse", f"{weblate}^{{commit}}").stdout.strip()
    r = _git(repo, "merge-base", main, weblate, check=False)
    base = r.stdout.strip()
    if r.returncode or not base:
        raise Refused(f"{weblate} shares no history with {main}")

    raw = _git(repo, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", base, tip, text=False).stdout
    paths, problems = sync_english.parse_raw(raw.decode("utf-8", "surrogateescape"))
    components = known_components(repo, main)
    for p in paths:
        if not allowed(p, components):
            problems.append(f"{p!r}: not <component>/<language>.json of a component on {main}")
    if problems:
        raise Refused("; ".join(problems))

    # Weblate's branch may sit on an older main. A file main has changed
    # since then is taken only if main already equals Weblate's copy (a
    # merge Weblate has not rebased onto yet: nothing to do). Otherwise
    # copying Weblate's whole file would silently undo main's change.
    def blob(ref, path):
        r = _git(repo, "rev-parse", "--verify", "-q", f"{ref}:{path}", check=False)
        return r.stdout.strip() if r.returncode == 0 else None

    todo = []
    for p in paths:
        on_main, on_tip = blob(head, p), blob(tip, p)
        if on_main == on_tip:
            continue
        if on_main != blob(base, p):
            problems.append(f"{p!r}: changed on main since Weblate's branch was based on it "
                            "(Weblate must update from main first)")
            continue
        todo.append(p)
    if problems:
        raise Refused("; ".join(problems))
    paths = todo

    deleted = [p for p in paths if _git(repo, "cat-file", "-e", f"{tip}:{p}", check=False).returncode]
    kept = [p for p in paths if p not in deleted]
    problems = [w for w in (check_content(repo, tip, p) for p in kept) if w]
    if problems:
        raise Refused("; ".join(problems))

    try:
        if kept:
            _git(repo, "checkout", tip, "--", *kept)
        gone = [p for p in deleted if os.path.lexists(os.path.join(repo, p))]
        if gone:
            _git(repo, "rm", "-q", "--", *gone)
        if not _git(repo, "status", "--porcelain").stdout.strip():
            return False
        _git(repo, "commit", "-q", "-m",
             f"chore(l10n): translations from Weblate ({tip[:12]})\n\n"
             f"{len(paths)} translation file(s) copied from Weblate's branch by tools/weblate_pr.py "
             "(ut-docs#6442). Only <component>/<language>.json files are taken; Weblate's own commits "
             "are not merged.")
    except Refused:
        _git(repo, "reset", "-q", "--hard", head, check=False)
        raise
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Weblate's branch -> one commit of translation files on main.")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--main", required=True, help="ref of main; HEAD must be at it")
    ap.add_argument("--weblate", required=True, help="ref of Weblate's branch")
    args = ap.parse_args(argv)
    try:
        changed = build(args.repo, args.main, args.weblate)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    line = f"changed={'true' if changed else 'false'}"
    print(line)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
