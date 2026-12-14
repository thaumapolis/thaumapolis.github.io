#!/usr/bin/env python3
"""Every card the live front page inlines must be the committed thumbnail, byte for byte.

Why this exists and what `check.sh` does not already cover: the checklist proves the
committed page matches the committed thumbs, and `check.yml` proves the committed thumbs
match what each project nominates. Neither can see the third state -- a deployed page
older than either, which is a state this repository has already been in (see the note in
README.md about a green deploy that served the previous artifact). A stale card is not
visible as a broken link, and it shows a project's old frame forever, because the page
carries no version of its own.

Run it after a deploy, from a checkout whose `thumbs/` is what was deployed:

    python3 tools/check-live-cards.py --url https://thaumapolis.github.io/
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import pathlib
import re
import subprocess
import sys
import urllib.parse

CARD = re.compile(r'<li class="card[^"]*" id="([a-z0-9-]+)"')
INLINE = re.compile(r"data:image/(webp|png);base64,([A-Za-z0-9+/=]+)")


def fetch(url: str) -> str | None:
    # No custom User-Agent: this box's egress answers 405 to one (see the knowledge
    # base), which would read as the site being down.
    #
    # `--fail-with-body` so an HTTP 404 is a failed fetch rather than a page to parse:
    # GitHub Pages answers 404 with its own HTML, which contains no card ids and would
    # otherwise be reported as "nothing to check" rather than "the site is not there".
    result = subprocess.run(
        ["curl", "-sS", "-L", "--fail-with-body", url],
        capture_output=True,
        text=True,
        check=False,  # the exit status is the finding: an unreachable site is reported, not raised
    )
    if result.returncode != 0:
        reason = result.stderr.strip() or f"curl exit {result.returncode}"
        print(f"{url} could not be fetched: {reason}")
        return None
    return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="the deployed front page")
    parser.add_argument(
        "--thumbs",
        type=pathlib.Path,
        default=pathlib.Path("thumbs"),
        help="committed card images",
    )
    args = parser.parse_args()

    if not urllib.parse.urlparse(args.url).path.endswith("/"):
        print(
            f"--url should name a directory, so relative card links resolve: {args.url}"
        )
        return 2
    page = fetch(args.url)
    if page is None:
        return 1

    failures: list[str] = []
    checked = 0
    for card in CARD.finditer(page):
        repo = card.group(1)
        thumb = args.thumbs / f"{repo}.webp"
        if not thumb.is_file():
            continue  # a motif card: an inline SVG, so there is no bytes to compare
        blob = INLINE.search(page, card.end())
        if blob is None:
            failures.append(f"{repo}: no inlined image follows its card")
            continue
        served = hashlib.sha256(base64.b64decode(blob.group(2))).hexdigest()
        committed = hashlib.sha256(thumb.read_bytes()).hexdigest()
        checked += 1
        if served != committed:
            failures.append(
                f"{repo}: served {served[:12]} != committed {committed[:12]}"
            )

    if checked == 0:
        # Zero comparisons is not a pass. The page can be a 404 that curl still
        # printed, or a layout that stopped naming cards with ids -- and both look
        # like nothing to check.
        print(f"no card images found at {args.url}: the check cannot run, so it fails")
        return 1
    for line in failures:
        print(f"MISMATCH {line}")
    print(f"{checked - len(failures)}/{checked} live card images match thumbs/*.webp")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
