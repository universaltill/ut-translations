#!/usr/bin/env python3
"""Does Weblate hold the English that is on main? (ut-docs#6442 part 2)

In November 2026 Weblate pulled the commits but did not rescan: about 190 new
keys never reached a translator or a bundle, and nothing said so. This check
compares, for every till area (meta/areas.json) and every surface that has
English here, Weblate's English statistics with <area>/en.json on main:

  * `total` must equal the number of keys;
  * `revision` (git's blob id of the file Weblate last read) must be main's,
    so changed English with the same count is found too.

Reads Weblate's PUBLIC API: no token, no secret, and it changes nothing. A
sync that merged minutes ago is not an error: on a mismatch it waits once and
looks again, at main as it is by then. Exit 1 with one ::error:: line per area.

The repair is by hand: Weblate, project, Manage > Repository maintenance >
Rescan all translation files in the repository.
"""

import argparse
import http.client
import io
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import http_retry  # noqa: E402
import publish_locales as pl  # noqa: E402

PROJECT = "universal-till"


class TotalsError(Exception):
    pass


class RetryClient(pl.PublicClient):
    """PublicClient with http_retry around each open AND read: a body cut
    short is as transient as a refused connection."""

    def get(self, path):
        opener = self.opener

        class Retrying:
            @staticmethod
            def open(req, timeout):
                def attempt():
                    with opener.open(req, timeout=timeout) as r:
                        return r.read()
                return io.BytesIO(http_retry.call(attempt, what="Weblate"))
        self.opener = Retrying
        try:
            return super().get(path)
        except (OSError, http.client.HTTPException) as e:
            raise pl.PublishError(f"GET {path}: {type(e).__name__}") from None
        finally:
            self.opener = opener


def _git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise TotalsError(f"git {args[0]}: {r.stderr.decode().strip()}")
    return r.stdout.decode()


def english(repo, ref):
    """-> {area: (keys, blob id)} for every area with English at `ref`."""
    areas = set(json.loads(_git(repo, "show", f"{ref}:meta/areas.json")))
    tree = {}
    for line in _git(repo, "ls-tree", "-r", ref).splitlines():
        info, path = line.split("\t", 1)
        tree[path] = info.split()[2]
    missing = sorted(a for a in areas if f"{a}/en.json" not in tree)
    if missing:
        raise TotalsError(f"no en.json for: {', '.join(missing)}")
    if "config/surfaces.json" in tree:
        doc = json.loads(_git(repo, "show", f"{ref}:config/surfaces.json"))
        areas |= {s["component"] for s in doc["surfaces"].values() if f"{s['component']}/en.json" in tree}
    if not areas:
        raise TotalsError("no areas in meta/areas.json: nothing would be checked")
    return {a: (len(json.loads(_git(repo, "show", f"{ref}:{a}/en.json"))), tree[f"{a}/en.json"]) for a in sorted(areas)}


def problems(repo, ref, client):
    slugs = {c["slug"] for c in client.list(f"/api/projects/{PROJECT}/components/?page_size=100") or []}
    out = []
    for area, (keys, blob) in english(repo, ref).items():
        if area not in slugs:
            out.append(f"{area}: not a component in Weblate")
            continue
        st = client.get(f"/api/translations/{PROJECT}/{area}/en/")
        if not st or not isinstance(st.get("total"), int):
            out.append(f"{area}: Weblate gives no English statistics")
        elif st["total"] != keys:
            out.append(f"{area}: Weblate has {st['total']} English texts, main has {keys}")
        elif blob not in str(st.get("revision") or "").split(","):
            out.append(f"{area}: Weblate holds another version of en.json than main")
    return out


def run(repo, ref, client, tries, wait, sleep=time.sleep):
    """`ref()` gives the commit to compare with, asked again for each try."""
    found = []
    for n in range(tries):
        if n:
            print(f"Weblate is behind in {len(found)} area(s); looking again in {wait} s", flush=True)
            sleep(wait)
        found = problems(repo, ref(), client)
        if not found:
            print("Weblate holds main's English in every area")
            return 0
    for p in found:
        print(f"::error::{p}")
    return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--url", default=os.environ.get("WEBLATE_URL") or pl.DEFAULT_URL)
    ap.add_argument("--tries", type=int, default=1)
    ap.add_argument("--wait", type=int, default=600, help="seconds between tries")
    a = ap.parse_args()

    def ref():
        _git(a.repo, "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
        return "origin/main"
    try:
        return run(a.repo, ref, RetryClient(a.url), a.tries, a.wait)
    except (TotalsError, pl.PublishError) as e:
        print(f"::error::weblate_totals: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
