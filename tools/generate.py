#!/usr/bin/env python3
"""Build the org front page from the project repositories.

Nothing here is hand-written about a project: title, description and preview
link all come from the project's own README. That is deliberate. A hand-kept
index restates facts that live elsewhere, and this workspace has already
spent a session fixing org names that had been copied into too many places.
Deriving them means a project edits its own README and the front page follows.

The build fails loudly rather than emitting a plausible-looking page with a
hole in it: every project must resolve, every preview link must be reachable.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import dataclasses
import functools
import html
import io
import json
import math
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ORG = "thaumapolis"
# Every project the front page must show. This is deliberately not discovered
# from the org API: an explicit list is what lets the build fail when one goes
# missing, which is the failure mode worth catching.
#
# The one definition of "what counts as a preview link". Read by the golden
# tests too, so they count "Open it" links against this rule rather than a copy.
#
# The form is the org's own Pages path for the repository, published by this
# repo's pages.yml. It names no ref, so a default-branch rename cannot rot a
# link the way a proxy URL carrying `master` could, and it serves the artifact
# directly rather than behind a third party's click-through notice. The trailing
# slash is part of the URL the card links to, and the segment is required so a
# plain link to the front page is not mistaken for a project preview.
_PREVIEW_RE = re.compile(r"https://thaumapolis\.github\.io/[a-z0-9-]+/")


def parse_title(readme: str) -> str:
    """The project's title, as its own README states it.

    Split out of parse_readme so the golden tests can ask the same question of
    the same source. Two parsers of one convention is how a test starts passing
    against a page that disagrees with itself.
    """
    title_match = re.search(r"^# (.+)$", readme, re.MULTILINE)
    if title_match is None:
        msg = "README has no `# Title` line"
        raise ValueError(msg)
    return title_match.group(1).strip()


def has_preview(readme: str) -> bool:
    """Whether this README advertises a browser preview. See parse_title."""
    return _PREVIEW_RE.search(readme) is not None


# The projects, in the order the generator requires them to exist. This is an
# allow-list, not an ordering: position on the page comes from each project's
# own commit history (see _chronological), so adding a project here is the only
# edit needed.
#
# Published as page data rather than left as a build-time detail, so that
# tests/golden.test.mjs can read the expectations out of the rendered page
# instead of duplicating this list in a second language. It verifies them
# against the real READMEs, which is what stops the manifest becoming a second
# source of truth.
REPOS = [
    "nebulabrot",
    "flux-pond",
    "termbrot",
    "resonance-engine",
    "aurelia",
    "quantum-loom",
    "stem",
    "ridgeline",
    "saltmarsh",
    "keel",
    "hoar",
    "pressure-well",
    "harmonic-loom",
    "tidescope",
    "keystone",
    "handpress",
    "breakline",
    "soapfilm",
    "straightedge",
    "cloudbase",
]
# One colour per project, keyed by repo so a rename is a visible, deliberate
# edit rather than a hash collision. Used for the stripe, the tinted header
# panel, and the thumbnail art, so a card reads as one colour from across the
# page. Values are chosen to stay legible against the dark background and to be
# distinguishable from each other at card size.
ACCENTS = {
    "ridgeline": "#c2703e",
    "saltmarsh": "#5fb38a",
    "flux-pond": "#2f8f9d",
    "aurelia": "#a9c47f",
    "stem": "#7fd8b8",
    "quantum-loom": "#8f7fd8",
    "resonance-engine": "#d87f9c",
    "nebulabrot": "#e0b34a",
    "termbrot": "#e8b44a",
    "keel": "#e08a4a",
    "hoar": "#8fb3d9",
    "pressure-well": "#b98fe0",
    "harmonic-loom": "#6fa8e8",
    # A cyan, deliberately. Six of the twelve accents are blue and two are mint; this is
    # the only one that reads as water at card size without being the sky again.
    "tidescope": "#5ad1c8",
    # Pale, not saturated. keystone is sandstone, and the four warm accents already in
    # use (#c2703e, #e08a4a, #e0b34a, #e8b44a) are all burnt enough to read as rust or
    # gold at card size. A desaturated bone colour says cut stone and stays clear of
    # all four.
    "keystone": "#d9b98a",
    # Rubric red: the colour a printer put initials and headings in, which is the
    "handpress": "#b0413e",
    # Ember orange, chosen by measurement. Six warm accents are already in use
    # -- five burnt (#c2703e #e08a4a #e0b34a #e8b44a #d9b98a) and one red
    # (#b0413e) -- so the hue had to sit between rust and amber, which is where
    # fire lives anyway. CIEDE2000 against all sixteen neighbours: #ff5c33 is
    # 12.9 from its nearest (ridgeline's rust) and 14.4 from keel's amber, where
    # the obvious mid-orange #ff6a26 is 10.4 from keel. The yardstick is this
    # palette's own history rather than a quoted threshold: every existing accent
    # sits within 9.5 of its closest neighbour, and two -- nebulabrot and
    # termbrot -- are 2.0 apart, so 12.9 is the most separated card the wall has.
    "breakline": "#ff5c33",
    # Steel, taken from the project's own bar fill -- STEEL_DARK in its src/draw.js -- rather than
    # invented here. Every other accent is a hue; this is the only near-neutral, which is what a
    # sheet of paper with steel and brass on it reads as from across the page, and it leaves the
    # crimson pen the one loud thing on the card. CIEDE2000 against the seventeen accents that
    # were already here: 9.9 from its nearest (hoar's #8fb3d9), 13.4 from harmonic-loom's blue, and
    # 34.8 from the #3d4a5a matte it sits on. The yardstick is this palette's own history rather
    # than a quoted threshold -- the wall already ships nebulabrot and termbrot 2.0 apart,
    # harmonic-loom and hoar 5.8, stem and tidescope 8.7 -- so 9.9 is comfortably the most
    # separated the near-neutrals can be. A darker steel #7f8b96 would have measured 12.6 from its
    # nearest, but it is not the colour the bars are painted, and the card would have disagreed
    # with the page.
    "straightedge": "#93a2ae",
    # The valley floor. The ground shader's arable crop tone is #435e30, which is the most
    # separated colour in the project's own palette (31.3 from its nearest accent) and far too dark
    # to carry on the matte; this is that green lifted until it does. CIEDE2000 against the
    # eighteen accents already here: 16.0 from saltmarsh's mint, 18.3 from aurelia's olive, and 25.4
    # from stem's -- where aurelia, already two greens apart from each other, sit 10.7 apart. Green
    # was chosen over the obvious sky blue (#4f7fb5, 13.8) because seven blues on twenty cards is
    # the crowding this palette has been edited against since tidescope.
    "cloudbase": "#5c8f3f",
}
NO_ACCENT = "#3d4a5a"
# Spelled out rather than run through %b, whose abbreviation depends on the
# container's locale: a page generated in CI and one generated locally should
# show the same month, and %b is the kind of thing that quietly differs.
_MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


@dataclass(frozen=True, kw_only=True)
class Project:
    repo: str
    title: str
    tagline: str
    preview: str | None
    default_branch: str
    first_commit: date | None
    last_commit: date | None
    commits: int
    # What the card prints for the project's span. Equals _span(first, last) for
    # a real page, and exists separately from those dates because the pixel
    # goldens need this string fixed while the masthead range and the
    # chronological ordering must keep using the real dates. Rendering reads
    # this; ordering, the masthead and the manifest read the dates.
    span: str
    # Whether a committed thumbnail exists, i.e. whether the card shows the
    # project's own screenshot or the generated motif. A bool rather than a
    # path: rendering needs bytes, the manifest only needs to say which case
    # applied, and a path here would tempt someone into treating it as input.
    has_thumb: bool
    # The card's one-word kind, resolved from _KIND at load time. On the project
    # because both the card and the contents bar need it, and two call sites of
    # _KIND.get() with the same default is two places to get the default wrong.
    kind: str


# The ground a thumbnail lies on: the letterbox bars for a frame that is not 2:1, and the
# margin between a cropped frame and the card's edge. One constant, because the cutter bakes
# it into the pixels and the page paints it behind them -- two consumers that must not drift.
# Before it existed the cutter had a literal and the page painted nothing: a dark instrument
# on a #080c12 page had no edge at all, and `observed` 2026-12-05 Aurelia's card measured 13
# of 255 against a page at 11, which a visitor reads as an empty box.
THUMB_MATTE = (17, 24, 34)

# Per-card commit text is pinned to a fixed digit count. Two digits is what every
# project currently has, and the count is chosen so the meta row cannot wrap.
PINNED_COMMITS = 88

# The markup that opens one card. Used to split the page into per-card blocks so
# the pin cannot rewrite past a card boundary.
_CARD_OPENER_RE = re.compile(r'(?=<li class="card)')
# One card's date text: the first span inside its meta div.
_CARD_SPAN_RE = re.compile(r'(<div class="meta">\n\s*)<span>[^<]*</span>')
# One card's commit text. Only ever "N commits" -- "1 commit" has no trailing s
# and would be missed; _card emits the singular only for a one-commit project,
# and the count assertion in pin_generated_page catches that before it can pass
# a partially pinned page.
_CARD_COMMITS_RE = re.compile(r"<span>\d+ commits</span>")

# What the card shows instead of a real date range. One date, because _span()
# renders a single date for a same-day project and a wider "d Mon – d Mon YYYY"
# otherwise, and width is exactly what moves pixels here.
PINNED_CARD_SPAN = "1 Jan 2026"
# A same-day range is impossible for a masthead spanning twenty projects, so a
# baseline that shows one reads to a careful viewer as a broken page. It is not the
# published page: this string reaches only the pinned page the goldens are painted
# from, and pin_generated_page prints what it pinned on every run so a baseline can
# be checked against the run that made it.
PINNED_MASTHEAD_SPAN = "1 Jan 2026 – 1 Jan 2026"


def _with_pinned_facts(project: Project) -> Project:
    """Return the project with the two facts that move layout fixed.

    The pixel goldens need a page whose geometry does not depend on the
    repositories' state at the moment CI clones them. Observed 2026-11-24: a
    project went from 4 to 10 commits between the runner's clone and the
    container's checkout, and because the page prints that number, the two
    renders of the same layout differed by 13px and every pixel row below it.
    Nothing was wrong with the page; the baselines were asserting history.

    Pinned, because both change rendered text width:

    - ``span`` -> PINNED_CARD_SPAN. The card's date text; a one-day "23 Nov
      2026" and a multi-day "1 Nov – 23 Nov 2026" are different widths, and the
      meta row is a flex-wrap row, so width decides whether it wraps.
    - ``commits`` -> PINNED_COMMITS, a fixed digit count, for the same reason.

    Deliberately NOT pinned, because something else depends on them:

    - ``first_commit``/``last_commit``: these drive the chronological ordering
      and the masthead's "N projects ... <range>" summary. Pinning them made the
      masthead read "1 Jan 2026 - 1 Jan 2026" and, because the masthead sums
      ``commits`` too, "9768 commits" -- wrong numbers on a page that looks
      authoritative. The masthead is a fact, not layout, so it stays real.
    - ``title``, ``tagline``, ``kind``: the project's own words, which are what
      the picture is supposed to show.

    ``preview`` is NOT pinned here, and must not be. It is layout-affecting --
    with no preview the card gains "command line -- there is nothing to open
    here", which wraps the links row and adds 13px to the card. Observed
    2026-11-24: the runner's clone of one project lacked a link the local
    checkout had, and the goldens differed by exactly that. Rather than pin it
    per project and risk inventing a page that does not exist, check.sh pins the
    whole set by generating the pinned page from the same manifest the publishable
    page was built from, so the two cannot disagree about which projects are
    openable. The content checks then assert openability against the live
    READMEs, so a preview link that really disappears still fails the run.
    """
    return dataclasses.replace(project, span=PINNED_CARD_SPAN, commits=PINNED_COMMITS)


def _strip_markdown(text: str) -> str:
    """Reduce markdown to the text a reader actually sees."""
    # An HTML comment renders as nothing, so it has to be nothing here too. Projects put inert
    # markers in their READMEs -- `<!-- Front page image: ... -->`, `<!-- Requires: webgl2 -->` --
    # and on 2026-12-12 a second marker line on one card stopped looking like the paragraph the
    # image-nomination special case below recognises, and was printed on the front page as the
    # project's description. Special-casing one marker is how the next one leaks; rendering is the
    # rule.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    # Badge markup is nested: [![img](badge-url)](target-url). Strip the whole
    # thing before bare images, or the inner image is consumed and an empty
    # link is left behind, which then looks like prose.
    text = re.sub(r"\[!\[[^\]]*\]\((?:[^)]*)\)\]\((?:[^)]*)\)", "", text)
    text = re.sub(r"!\[[^\]]*\]\((?:[^)]*)\)", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\((?:[^)]*)\)", r"\1", text)
    return " ".join(text.split())


def _html(text: str) -> str:
    """Escape text derived from another repository.

    Title and tagline are read out of someone else's README, so they are input,
    not markup. Anything they contain must render as the characters it is.
    """
    return html.escape(text, quote=False)


def _format_date(day: date | None) -> str:
    """`5 Nov 2026`, no leading zero, month abbreviated."""
    if day is None:
        return "date unknown"
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def _span(first: date | None, last: date | None) -> str:
    """Describe how long a project was worked on, in the terms a reader wants.

    A project with one day of history gets one date, not a redundant range.
    """
    if first is None:
        return "history unknown"
    if last is None or first == last:
        return _format_date(first)
    same_year = first.year == last.year
    left = _format_date(first)
    right = _format_date(last)
    if same_year:
        # Drop the year from the left date only when the right one still says it.
        left = left.replace(f" {first.year}", "")
    return f"{left} – {right}"


def parse_readme(readme: str) -> tuple[str, str, str | None]:
    """Return (title, tagline, preview_url) from a project README."""
    title = parse_title(readme)

    body = readme.split("\n", 1)[1] if "\n" in readme else ""
    tagline: str | None = None
    for paragraph in re.split(r"\n\s*\n", body):
        paragraph = " ".join(paragraph.split())
        if not paragraph or paragraph.startswith(">"):
            continue
        # A comment-only paragraph -- the card-image nomination, a capability
        # marker -- has no rendered text left once _strip_markdown is done with
        # it, and falls out on the length test below rather than being matched
        # by name. A paragraph that mixes a marker with prose now yields the
        # prose, which is what a reader sees.
        # Judge the rendered text. A "Play it now" call to action arrives as
        # `**▶ [Play it now](url)**`, which looks like prose until it is stripped.
        core = _strip_markdown(paragraph)
        if not core or core.startswith("▶") or len(core) < 30:
            continue
        tagline = core
        break
    if tagline is None:
        msg = "README has no descriptive first paragraph"
        raise ValueError(msg)

    preview_match = _PREVIEW_RE.search(readme)
    preview = preview_match.group(0) if preview_match is not None else None
    return title, tagline, preview


def _git(checkout: Path, *args: str) -> str:
    """Run git in a checkout, returning stdout, or "" when it fails.

    A failure here is never fatal on its own: the caller turns an empty result
    into None and the page degrades to "date unknown" rather than dropping a
    project. A date is decoration; a missing project is a build error.
    """
    # check=False is deliberate, not an oversight: a git failure here means "no
    # history available", which the caller turns into None so the card says
    # "history unknown" rather than taking the whole page down.
    result = subprocess.run(
        ["git", *args], cwd=checkout, capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _first_commit(checkout: Path) -> str:
    """SHA of the earliest commit reachable from HEAD.

    `rev-list --reverse | head -1` rather than `git log --reverse
    --max-count=1`, which does not work: --max-count limits "the first N commits
    that would be shown" and --reverse reorders only what survives the limit, so
    the combination returns the *newest* commit. `rev-list --reverse` truncates
    before reversing, so it has the same trap. The one reading that is correct on
    its own is `log --reverse | head -1`, which discards the whole history
    instead of just taking the first line -- and reading a truncated history is
    exactly the failure this function exists to avoid.
    """
    history = _git(checkout, "rev-list", "--reverse", "HEAD")
    if not history:
        return ""
    # awk 'NR==1' over `head -1`: same answer, but no SIGPIPE in the pipeline.
    first = history.split("\n", 1)[0]
    return first if re.fullmatch(r"[0-9a-f]{7,40}", first) else ""


def git_history(checkout: Path) -> tuple[date | None, date | None, int]:
    """Return (first commit date, latest commit date, commit count).

    Read from the clone rather than the GitHub API: API `created_at` is repo
    creation, not when the work started, and it disagrees with the real first
    commit on several projects -- enough to reorder the page, which it does to
    nebulabrot. CI clones these repositories anyway, so the accurate source
    costs nothing extra beyond clone time.

    Requires the full history. A shallow clone reports one commit and would date
    every project to a single day, flattening the chronology into a tie; hence
    the workflow's clones must therefore omit `--depth`, asserted by
    _require_full_history below.
    """
    first_commit = _first_commit(checkout)
    oldest = _date_of(checkout, first_commit)
    newest = _date_of(checkout, "HEAD")
    counted = _git(checkout, "rev-list", "--count", "HEAD")
    commits = int(counted) if counted.isdigit() else 0
    return oldest, newest, commits


def _date_of(checkout: Path, rev: str) -> date | None:
    """Commit date as a plain calendar date.

    %as is the author date in ISO short form (YYYY-MM-DD), which is UTC with no
    timezone suffix, so date.fromisoformat needs no parsing of an offset. Author
    date rather than committer date because it is the date written at the time of
    the work and survives rebases; a re-committed project keeps its chronology.
    """
    if not rev:
        return None
    stamp = _git(checkout, "log", "-1", "--format=%as", rev)
    try:
        return date.fromisoformat(stamp)
    except ValueError:
        return None


def load_project(repos_dir: Path, repo: str) -> Project:
    checkout = repos_dir / repo
    try:
        readme = (checkout / "README.md").read_text(encoding="utf-8")
    except FileNotFoundError as error:
        msg = f"{repo}: expected README.md at {checkout / 'README.md'}"
        if not checkout.is_dir():
            # Distinguishes "nobody cloned this" from "this project has no
            # README". The two need opposite fixes -- add a name to the clone
            # list, or add a file to the project -- and the bare message read
            # as though saltmarsh itself were broken.
            msg += f"; {repo} is not cloned here (no such directory {checkout})"
        raise FileNotFoundError(msg) from error
    title, tagline, preview = parse_readme(readme)
    branch_file = checkout / ".default_branch"
    branch = (
        branch_file.read_text(encoding="utf-8").strip()
        if branch_file.is_file()
        else "main"
    )
    first, last, commits = git_history(checkout)
    return Project(
        repo=repo,
        title=title,
        tagline=tagline,
        preview=preview,
        default_branch=branch,
        first_commit=first,
        last_commit=last,
        commits=commits,
        span=_span(first, last),
        has_thumb=thumb_path(repo).is_file(),
        kind=_KIND.get(repo, ("Project", "waves"))[0],
    )


def check_preview(project: Project, repos_dir: Path) -> tuple[Project, str | None, str]:
    """Verify an advertised preview serves, and report which build it serves.

    Returns (project, error, note). ``error`` fails the build; ``note`` is a
    one-line verdict printed for every checked project. That report exists
    because a reader's report of a 404 at /handpress/ on 2026-12-05 was neither
    broken nor stale, and no check in this repository could have said which.
    """
    if project.preview is None:
        return project, None, ""
    request = urllib.request.Request(
        project.preview, headers={"User-Agent": "thaumapolis-front-page"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
    except (urllib.error.URLError, TimeoutError) as error:
        return project, f"{project.repo}: preview URL did not load ({error})", ""
    # The window is generous because a generated file may open with a provenance
    # comment before its first tag: measured 2026-12-02 across the 14 published
    # artifacts, `<html` lands at byte 16 on a hand-written page and at byte 375
    # on two of the bundled ones. A sniff at 600 would fail the nightly deploy the
    # week a build script lengthens its header, with a message blaming the project.
    # The status line is what rejects a Pages 404 page -- which is itself HTML --
    # so this check only distinguishes HTML from some other body served 200.
    if b"<html" not in body[:4096].lower():
        return project, f"{project.repo}: preview URL did not serve HTML", ""
    # Compared against the checkout, not against a claim about the remote tip: a
    # local checkout can carry uncommitted edits, while CI clones the tip. "In the
    # checkout" is true in both places; "at origin/main" would not be.
    artifact = repos_dir / project.repo / "index.html"
    committed = artifact.read_bytes() if artifact.is_file() else None
    if committed is None:
        verdict = (
            f"OK    {project.repo}: {len(body):,} B served, and the checkout has no "
            f"index.html to compare it with"
        )
    elif body == committed:
        verdict = (
            f"OK    {project.repo}: {len(body):,} B served, byte-identical to the "
            f"{len(committed):,} B artifact in the checkout"
        )
    else:
        # Not fatal, deliberately: this drift is the normal state between a project
        # pushing and the showcase next deploying, which is why publishing is an
        # explicit step (tools/publish.sh). What is worth seeing is the case that is
        # not normal -- a deploy that ran and still did not copy this artifact.
        verdict = (
            f"STALE {project.repo}: {len(body):,} B served against "
            f"{len(committed):,} B in the checkout, so the URL is live but not "
            f"current. To publish it: tools/publish.sh --repos DIR {project.repo}"
        )
    return project, None, verdict


def check_previews(
    projects: list[Project], repos_dir: Path
) -> tuple[list[str], list[str]]:
    """Fetch every advertised preview and split the results into failures and notes.

    Checked in parallel: each is one HTTP request to a different URL, and a serial
    pass over sixteen of them dominates the build time for no good reason.

    Shared by the build (which refuses to write a page advertising a dead link)
    and by `--verify-previews-only` (which asserts it about a deploy that has
    already happened). Two implementations of "does the live site serve it" would
    be two definitions of openability, and the whole point of this file is that
    there is one.
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        checked = list(
            pool.map(
                functools.partial(check_preview, repos_dir=repos_dir),
                [p for p in projects if p.preview],
            )
        )
    notes = [note for _, _, note in sorted(checked, key=lambda item: item[0].repo)]
    errors = [error for _, error, _ in checked if error]
    return errors, notes


def _decode_face(filename: str) -> bytes:
    """Read a committed face and check it really is WOFF2."""
    blob = _FACES_DIR.joinpath(filename).read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", blob):
        msg = f"{filename}: not base64"
        raise SystemExit(msg)
    raw = base64.b64decode(blob)
    if raw[:4] != b"wOF2":
        msg = f"{filename}: not a WOFF2 file"
        raise SystemExit(msg)
    return raw


def _faces() -> list[tuple[int, str, bytes]]:
    """(weight, filename, bytes) for every face, read once and reused.

    One reader for both the CSS and the glyph assertion. They previously read
    separately, and not even the same files: the assertion opened a .woff2 that
    the page did not embed, so it could pass while the shipped face was missing
    the very glyphs it claimed to check.
    """
    return [(weight, name, _decode_face(name)) for weight, name in _FACES]


def _font_css(faces: list[tuple[int, str, bytes]]) -> str:
    rules = []
    for weight, _, raw in faces:
        blob = base64.b64encode(raw).decode()
        rules.append(
            "@font-face {\n"
            '  font-family: "Thaumapolis Sans";\n'
            "  font-style: normal;\n"
            f"  font-weight: {weight};\n"
            f'  src: url(data:font/woff2;base64,{blob}) format("woff2");\n'
            "}"
        )
    return "\n".join(rules)


def _assert_glyphs(faces: list[tuple[int, str, bytes]]) -> None:
    """Fail the build if the page uses a character the embedded faces lack.

    A character missing from a subset falls back per glyph and re-widens the
    line: invisible in the source, visible on the page.

    Skipped when fontTools is not importable, which is the case in CI and in a
    bare python. That is a real gap rather than a tidy guarantee -- the always-on
    assertion is that each file is genuine WOFF2, which _decode_face does. The
    glyph check is run by tools/test_render_rules.py, which resolves fontTools
    from the Nix store when it can and reports that it could not otherwise.
    """
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return
    covered: set[int] = set()
    for _, name, raw in faces:
        covered |= set(TTFont(io.BytesIO(raw)).getBestCmap())
    used = _USED_CODEPOINTS | _MANIFEST_CODEPOINTS
    missing = sorted(c for c in used if c not in covered)
    if missing:
        msg = "embedded faces are missing glyphs the page uses: " + " ".join(
            f"{chr(c)} (U+{c:04X})" for c in missing
        )
        raise SystemExit(msg)


def thumb_path(repo: str) -> Path:
    """Where a project's committed card thumbnail lives, if it has one."""
    return _THUMBS_DIR / f"{repo}.webp"


def _manifest(projects: list[Project]) -> str:
    """Machine-readable page facts, embedded so a test can hold the page to them.

    A JSON script block is inert in the browser and needs no new request. The
    alternative -- having tests hard-code the card count -- duplicates this list
    in a second language, which is the drift this repo is built to avoid.

    Expected values are derived from the checkouts, then verified against each
    README: if the manifest disagrees with what a project actually says, the
    test fails, so the manifest cannot quietly become a second source of truth.
    """
    return json.dumps(
        {
            "projects": [
                {
                    "repo": p.repo,
                    "title": p.title,
                    "preview": p.preview is not None,
                    "thumb": p.has_thumb,
                }
                for p in projects
            ],
        },
        separators=(",", ":"),
    )


def render(projects: list[Project], *, pin_cards: bool = False) -> str:
    """Build the whole page as one self-contained string.

    No script, no stylesheet request, no font request, no image request: a
    showcase for offline single-file artifacts should not itself need a network.
    Card images are data URIs cut from each project's own screenshot, or inline
    SVG where a project publishes none, so they cannot 404 and cost no request.
    """
    manifest = _manifest(projects)
    contents = _contents(projects)
    global _MANIFEST_CODEPOINTS
    _MANIFEST_CODEPOINTS = {ord(c) for c in manifest}
    faces = _faces()
    _assert_glyphs(faces)
    # Two cards span the full width, and both for the same reason: a half-width
    # card with nothing beside it looks broken rather than arranged. The opener
    # spans deliberately -- it is the most recent project, and giving the newest
    # work the full width is both the emphasis it deserves and a visual anchor
    # instead of nine identical tiles. The last card spans only when the
    # arithmetic leaves it alone in a row: after the opener takes one, an even
    # remainder tiles cleanly and an odd one does not.
    last = len(projects) - 1
    spans = {0} if projects else set()
    if last and (len(projects) - 1) % 2 == 1:
        spans.add(last)
    # Pinning covers the card facts AND the masthead, and the reason for the
    # second is that the masthead is a SUM of the first. Summing real commit
    # counts while the cards showed pinned ones made the headline contradict the
    # cards beneath it, and made the goldens move on unrelated commits.
    #
    # What keeps this honest rather than fabricated: ordering still comes from the
    # real dates (see render's caller), and in a pinned run the masthead's total,
    # per-card counts and date range all agree with each other. The publishable
    # page pins nothing and shows real numbers everywhere.
    card_projects = [_with_pinned_facts(p) for p in projects] if pin_cards else projects
    cards = "\n".join(
        _card(p, spans_row=i in spans) for i, p in enumerate(card_projects)
    )
    # The hero is the opener's image, so it is taken from the same Project the
    # first card was built from -- including in a pinned run, where the card's
    # numbers are fixed. Title and kind are not numbers and are not pinned.
    hero = _hero(card_projects[:HERO_COUNT])
    # The masthead reports over the same list the cards are drawn from, so a
    # pinned run stays internally consistent: its commit total is 88 per project,
    # which is exactly what the cards under it say. It previously summed the REAL
    # counts while the cards showed pinned ones, so the headline contradicted the
    # cards, and -- worse -- it moved with every commit to any project. Observed
    # 2026-11-25: 257 in the baseline, 259 in the next run, from two commits to
    # an unrelated repo. The goldens then failed on the masthead, 1200px above the
    # card that actually changed, and every commit from here would do the same.
    oldest = min(
        (p.first_commit for p in card_projects if p.first_commit is not None),
        default=None,
    )
    newest = max(
        (p.last_commit for p in card_projects if p.last_commit is not None),
        default=None,
    )
    openable = sum(1 for p in card_projects if p.preview is not None)
    total_commits = sum(p.commits for p in card_projects)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{ORG} &mdash; self-contained machines with real arithmetic inside</title>
<meta name="description" content="{len(projects)} projects, each a single HTML file that asks for nothing else, with a genuine simulation underneath rather than an animation pretending to be one.">
<style>
{_font_css(faces)}
  :root {{
    color-scheme: dark;
    --ink: #e8eef6;
    --ink-soft: #a7b8ca;
    --ink-faint: #7b8ca0;
    --bg: #080c12;
    --panel: #111823;
    --edge: #1e2836;
    --matte: #111822; /* THUMB_MATTE: the cutter's own letterbox ground */
    --rule: #16202c;
  }}
  * {{ box-sizing: border-box; }}
  html {{ -webkit-text-size-adjust: 100%; }}
  body {{
    margin: 0;
    background:
      radial-gradient(120% 80% at 50% -20%, #16222f 0%, var(--bg) 62%) fixed;
    color: var(--ink);
    font: 400 17px/1.65 "Thaumapolis Sans", "DejaVu Sans", system-ui, sans-serif;
    padding: 0 1.25rem 5rem;
  }}
  main {{ max-width: 74rem; margin: 0 auto; }}

  /* Masthead: sized to be read, not skimmed. The date range answers "is this
     alive?" before a visitor has to look for it. */
  .masthead {{ padding: clamp(3rem, 9vw, 6rem) 0 clamp(2rem, 5vw, 3rem); }}
  .masthead h1 {{
    margin: 0;
    font-size: clamp(2.4rem, 8vw, 4.6rem);
    font-weight: 700;
    letter-spacing: -.02em;
    line-height: 1;
    color: var(--ink);
  }}
  .masthead h1 span {{ color: #5f7488; }}
  .masthead .lede {{
    margin: 1.25rem 0 0;
    max-width: 46rem;
    font-size: clamp(1.05rem, 2.4vw, 1.3rem);
    line-height: 1.55;
    color: var(--ink-soft);
  }}
  .masthead .lede strong {{ color: var(--ink); font-weight: 700; }}
  .tally {{
    display: flex; flex-wrap: wrap; gap: .4rem 1.5rem;
    margin: 1.75rem 0 0; padding: 0; list-style: none;
    font-size: .82rem; color: var(--ink-faint);
    letter-spacing: .06em; text-transform: uppercase;
  }}
  .tally b {{ color: var(--ink-soft); font-weight: 700; }}

  /* The two most recent frames, beside the words rather than below them.
     Measured at 1440 x 900 before this existed: the first image on the page sat
     at 606-899 px, which is to say a visitor read the entire lede, the tally and
     the contents bar -- and the empty right half of a 74rem column -- before
     being shown a single thing the organisation has made. The tiles are cut from
     the same committed thumbnails the cards use, so there is one nomination per
     project and the two pictures cannot disagree.

     Two, not one and not three. One was the newest frame twice on one screen --
     hero at the top and the opener's card a few hundred pixels later -- which
     reads as a mistake rather than an emphasis. Three made the column taller
     than the copy it stands beside, so the masthead grew and pushed the first
     card down, the opposite of what a first image is for. Two tiles at 24rem are
     ~395 px against a copy block of ~360, which the masthead absorbs. */
  .hero-stack {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .7rem; margin: 1.4rem 0 0; }}
  .hero {{
    position: relative; display: block; color: inherit; text-decoration: none;
    border: 1px solid var(--edge); border-radius: 10px; overflow: hidden;
    background: #0b131d; aspect-ratio: 2 / 1;
  }}
  .hero-art {{ display: block; position: absolute; inset: 0; }}
  .hero-art img, .hero-art svg {{ display: block; width: 100%; height: 100%; }}
  .hero-art img {{ object-fit: cover; }}
  /* The name rides the frame instead of sitting under it: a caption in the flow
     costs a line of height on every tile, which at phone width is the difference
     between two frames on the first screen and one. */
  .hero-cap {{
    position: absolute; left: 0; right: 0; bottom: 0; margin: 0;
    padding: .3rem .55rem; background: rgba(8, 17, 26, .82);
    font-size: .74rem; color: var(--ink-soft);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .hero-cap .tag {{
    font-weight: 700; letter-spacing: .1em; text-transform: uppercase;
    color: var(--accent); margin-right: .45rem;
  }}
  .hero:hover {{ border-color: var(--accent); }}
  .hero:hover img {{ filter: brightness(1.1); }}
  .hero:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 3px; }}
  @media (min-width: 62rem) {{
    /* Two columns, with the frames centered against the copy block: the lede is
       46rem wide and the column is 74rem, so the space has always been there. */
    .masthead {{
      display: grid; align-items: start; column-gap: 3rem;
      grid-template-columns: minmax(0, 1fr) minmax(16rem, 24rem);
      grid-template-areas: "title hero" "lede hero" "tally hero";
    }}
    .masthead h1 {{ grid-area: title; }}
    .masthead .lede {{ grid-area: lede; }}
    .masthead .tally {{ grid-area: tally; align-self: end; }}
    .masthead .hero-stack {{ grid-area: hero; align-self: center; grid-template-columns: 1fr; margin: 0; }}
    /* The full name fits at this width, and the tag alone would be a chip for a
       chip's sake. */
    .hero-cap {{ font-size: .8rem; }}
  }}

  /* A big display should get a big wall. Measured on the shipped page the layout
     was byte-identical at 1280, 1440 and 1920 -- the same 1184 px document
     centered in 370 px of unused black on either side, with the two nominated
     frames still 384 px wide. Above 110rem the column grows and the hero column
     with it, and both caps stay under the 1162 px the thumbnails are encoded at,
     so the page grows by showing the art closer to its own resolution rather
     than by enlarging it. That difference is the whole of the difference between
     a bigger wall and a pixelated one, and the scene scan now checks both
     directions: no frame drawn wider than its source, and a 1920 px display
     measurably more frame than a 1280 px one gets. */
  @media (min-width: 110rem) {{
    main {{ max-width: 88rem; }}
    .masthead {{ grid-template-columns: minmax(0, 1fr) minmax(24rem, 32rem); }}
  }}
  @media (min-width: 130rem) {{
    main {{ max-width: 96rem; }}
    .masthead {{ grid-template-columns: minmax(0, 1fr) minmax(24rem, 36rem); }}
  }}

  /* The notice GitHub Pages serves for any path this site does not have, from the
     404.html written beside the front page. Amber rather than red: the ordinary
     case is a project link whose copy has not been deployed yet, which is a delay
     and not a broken page -- and a visitor who arrives here is still shown the
     whole wall, because this block is the only thing added to it. */
  .gone {{
    margin: clamp(1.5rem, 5vw, 3rem) 0 0;
    padding: 1rem 1.25rem 1.1rem;
    border: 1px solid #3a2c17;
    border-left: 3px solid #e8a33d;
    border-radius: 6px;
    background: #15100a;
    max-width: 46rem;
  }}
  .gone h2 {{
    margin: 0;
    font-size: 1.06rem;
    letter-spacing: .01em;
    color: #e8a33d;
  }}
  .gone p {{
    margin: .5rem 0 0;
    font-size: .92rem;
    line-height: 1.6;
    color: var(--ink-soft);
  }}
  .gone a {{ color: var(--ink); }}
  /* The masthead's own opening padding is sized for a page that starts with it.
     With the notice above, the two stack into a void, so the page that has one
     pulls the masthead up; the front page is untouched. */
  .gone + .masthead {{ padding-top: clamp(1.25rem, 3vw, 2.25rem); }}


  /* The contents bar. Deliberately quiet and horizontal: the page has eight
     large cards below it, so a nav that takes its own viewport would be worse
     than the scrolling it replaces. Each entry is prefixed with its kind so the
     bar still answers "what is here" without needing group headings, and the
     kind is the same word the card uses, so the two teach each other. */
  .contents {{
    margin: .6rem 0 0; padding: .85rem 0 0; border-top: 1px solid var(--rule);
  }}
  .contents h2 {{
    margin: 0 0 .55rem; font-size: .74rem; font-weight: 700;
    letter-spacing: .12em; text-transform: uppercase; color: var(--ink-faint);
  }}
  .contents ol {{
    display: flex; flex-wrap: wrap; gap: .35rem .5rem;
    margin: 0; padding: 0; list-style: none;
  }}
  .contents a {{
    display: inline-flex; align-items: baseline; gap: .4rem;
    padding: .22rem .6rem; border: 1px solid var(--rule); border-radius: 999px;
    font-size: .82rem; color: var(--ink-soft); text-decoration: none;
    transition: border-color .12s ease, color .12s ease;
  }}
  .contents a:hover {{ color: var(--ink); border-color: var(--accent); }}
  .contents a:focus-visible {{
    outline: 2px solid var(--accent); outline-offset: 2px;
  }}
  .contents .what {{
    font-size: .7rem; letter-spacing: .07em; text-transform: uppercase;
    color: var(--ink-faint);
  }}
  /* On a phone the prefixes stop being a summary and start being the reason the
     bar is three rows taller -- measured 6 rows / 30% of the viewport with them,
     and they duplicate the kind label printed on the card immediately below.
     Below the breakpoint the bar is a jump list and the card is the description. */
  @media (max-width: 640px) {{
    .contents .what {{ display: none; }}
    .contents ol {{ gap: .3rem .4rem; }}
    /* One hero on a phone, at full width. Two columns at 390 px CSS laid the
       newest work out at 169 x 85, which is a colour swatch rather than a
       frame -- the opposite of what a nominated picture is for. The
       second-newest project gives up nothing: below this width the card grid is
       already one column, so its own card is the next thing down the page. */
    .hero-stack {{ grid-template-columns: 1fr; }}
    .hero-stack > :nth-child(2) {{ display: none; }}
  }}

  /* A card is a button-shaped region with a real link inside; the stripe is the
     project's own colour, repeated in its header so identity survives a glance. */
  ol {{ list-style: none; margin: 0; padding: 0; display: grid; gap: 1.1rem; }}
  /* display:flex, not the li default of list-item: a list-item box cannot be a
     flex container, so declaring flex-direction on .card does nothing at all
     while looking like it works -- the "horizontal" wide card silently stacked,
     and a width like `flex: 0 0 42%` was ignored without any warning.
     Column is the stacked art-over-copy layout every ordinary card uses; the
     wide override changes only the direction, so nothing else has to be repeated
     or undone. */
  .card {{ display: flex; flex-direction: column; }}
  @media (min-width: 48rem) {{
    ol {{
      grid-template-columns: 1fr 1fr;
      gap: 1.4rem;
      /* Rows size to their content. The default `1fr` track would stretch each
         row to the tallest card in it, which made every card in a row a couple
         of hundred pixels taller than its text needed: the description drifted
         away from the buttons and the page stretched to almost three screens. */
      grid-auto-rows: auto;
    }}
    /* The opener spans the row: it is the most recent project, so the newest
       work is what catches the eye, and the grid gets an anchor instead of a
       wall of identical tiles. */
    /* The opener is the first child, so that selector is structural rather than
       a class the markup has to remember to add. The last card carries .solo
       when the arithmetic leaves it alone in a row. */
    :is(.card:first-child, .card.solo) {{ grid-column: 1 / -1; }}
    /* Wide cards go horizontal: art beside copy, not stacked above it. Stacking
       one made the first thumbnail about 40% of the viewport, pushing the
       sentence that explains the project below the fold -- a banner for a card
       nobody has read yet. */
    :is(.card:first-child, .card.solo) {{ flex-direction: row; align-items: center; }}
    :is(.card:first-child, .card.solo) .thumb {{
      flex: 0 0 42%; width: auto; min-height: 0;
      /* The opener's panel is the narrowest on the page -- 42% of the card,
         and the tallest -- so cover crops a 2:1 source down to roughly 1:1.
         contain keeps the whole frame instead; the letterbox bars read as a
         matted print, which is the right look for a full-bleed render. */
    }}
    :is(.card:first-child, .card.solo) .thumb img {{ object-fit: contain; }}
  }}
  .thumb {{
    display: block; width: 100%; min-height: 132px;
    padding: 7px; background: var(--matte);
    /* A hairline round the art rather than a rule under it: several frames here are dark
       instruments on a dark page, and whether the rectangle has an edge is the difference
       between a card and a black hole. */
    box-shadow: inset 0 0 0 1px var(--edge);
    /* No aspect-ratio: the card's height comes from its copy, and a ratio here
       either makes the art taller than that text -- pushing the buttons out of
       the card, where overflow: hidden would hide the problem rather than fix
       it -- or leaves a gap under it. The art fills whatever panel the layout
       settled on, which is why the SVG scales with the box instead of keeping
       its own 320x180 shape. */
  }}
  .thumb svg, .thumb img {{ display: block; width: 100%; height: 100%; }}
  /* The screenshots are the projects' own pixels, so they are shown as they
     are rather than recoloured to sit on the dark theme. object-fit: cover
     crops the aspect mismatch instead of distorting it. */
  .thumb img {{ object-fit: cover; }}
  .body {{ padding: 1.15rem 1.3rem 1.35rem; display: flex; flex-direction: column; flex: 1; }}
  .card h2 {{
    margin: 0; font-size: 1.3rem; font-weight: 700; letter-spacing: -.01em;
    color: var(--accent);
  }}
  .card .kind {{
    margin: .2rem 0 0; font-size: .76rem; letter-spacing: .11em;
    text-transform: uppercase; color: var(--ink-faint);
  }}
  .card p.desc {{
    margin: .7rem 0 0; font-size: .95rem; line-height: 1.6; color: var(--ink-soft);
  }}
  .meta {{
    margin: .9rem 0 0; padding-top: .8rem; border-top: 1px solid var(--rule);
    font-size: .8rem; color: var(--ink-faint);
    display: flex; flex-wrap: wrap; gap: .15rem .9rem;
  }}
  .meta span {{ white-space: nowrap; }}
  /* margin-top: auto aligns the buttons along the bottom of a row, so the grid
     reads as columns of controls rather than a staggered scatter. */
  .links {{ display: flex; flex-wrap: wrap; gap: .6rem; margin: auto 0 0; padding-top: 1.1rem; }}
  .links a {{
    font-size: .9rem; font-weight: 700; text-decoration: none;
    padding: .5rem .95rem; border-radius: 8px;
    min-height: 2.5rem; display: inline-flex; align-items: center;
    /* 2.5rem minimum target height for touch; the padding, not a font bump. */
  }}
  .links .open {{
    color: #08111a; background: var(--accent);
  }}
  .links .open:hover {{ filter: brightness(1.12); }}
  .links .source {{
    color: var(--ink-soft); border: 1px solid var(--edge);
  }}
  .links .source:hover {{ color: var(--ink); border-color: var(--ink-faint); }}
  /* A dark theme with only the browser default outline gives a keyboard user
     almost nothing to see. :focus-visible rather than :focus so a mouse click
     does not paint a ring nobody asked for. */
  .links a:focus-visible {{
    outline: 2px solid var(--accent);
    outline-offset: 3px;
    border-radius: 8px;
  }}
  .links .none {{
    font-size: .85rem; color: var(--ink-faint); align-self: center;
  }}
  footer {{
    margin-top: 3.5rem; padding-top: 1.5rem; border-top: 1px solid var(--rule);
    font-size: .88rem; color: var(--ink-faint); max-width: 52rem;
  }}
  footer code {{ color: var(--ink-soft); }}
  @media (prefers-reduced-motion: reduce) {{ .card:hover {{ filter: none; }} }}
</style>
</head>
<body>
<main>
  <div class="masthead">
    <h1>{ORG}<span>.</span></h1>
{hero}
    <p class="lede">Self-contained machines. Every project below is <strong>one file
    that asks for nothing else</strong> &mdash; no build, no network, no storage &mdash;
    with a real simulation underneath rather than an animation pretending to be one.
    Drag on them. They respond because they are doing arithmetic, not because a
    timeline says so.</p>
    <ul class="tally">
      <li><b>{len(projects)}</b> projects</li>
      <li><b>{openable}</b> open in a browser</li>
      <li><b>{total_commits}</b> commits</li>
      <li>{_format_date(oldest)} &ndash; {_format_date(newest)}</li>
    </ul>
  </div>
{contents}
  <ol>
{cards}
  </ol>
  <footer>
    <p>Ordered by first commit, newest first. This page is generated from each
    project&rsquo;s own README by <code>tools/generate.py</code> &mdash; no title,
    description or link is written down here, so editing a README edits the front
    page. The build fails if a project goes missing or a preview link stops serving
    HTML, rather than publishing a plausible page with a hole in it.</p>
  </footer>
</main>
<script type="application/json" id="page-manifest">{manifest}</script>
</body>
</html>
"""


# The block placed above the masthead on the site's 404 page.
#
# A block rather than a second page, deliberately: 404.html is this page with
# these paragraphs spliced in, so the faces, the palette and the list of projects
# are the same bytes a visitor who typed the address correctly would see. A stub
# would bring its own stylesheet to forget, and being lost is the worst moment to
# be shown a different site.
#
# The wording is the documented behaviour of this deploy rather than a guess: a
# project's file reaches its address through a deploy of *this* page, which runs
# when this repository changes and on a best-effort schedule, not when the project
# itself commits (README.md, "An advertised URL does not exist until the deploy
# that copies it has run"). Observed 2026-12-03: a reader reached /handpress/ and
# got GitHub's blank 404 for an artifact that was committed and, minutes later,
# live -- and nothing on that page said where to go.
NOT_FOUND_NOTICE = """  <div class="gone">
    <h2>Nothing is filed at this address.</h2>
    <p>Every project here is a single HTML file, and it reaches this address by a
    deploy of <em>this</em> page &mdash; which runs when the front page changes and
    on a best-effort schedule, not when the project itself commits. So a link to
    work that has just been published can point here for a while.</p>
    <p>Everything already published is below, newest first, and every card opens
    the artifact itself. <a href="/">Front page</a></p>
  </div>"""


def not_found_page(page: str) -> str:
    """Derive the site's 404 page from the front page it will be served beside.

    The splice is asserted rather than assumed: if the masthead markup ever moves,
    this says so, instead of publishing a 404.html that is a byte-identical copy of
    the front page -- which would look like a working custom error page while
    telling a lost visitor nothing.
    """
    if "<main>" not in page:
        raise SystemExit(
            "cannot derive 404.html: the generated page has no <main> to place the notice in"
        )
    return page.replace("<main>", "<main>\n" + NOT_FOUND_NOTICE, 1)


# The characters the page can put on screen, as a set rather than a string, so a
# missing glyph is a set difference instead of a nested loop. Not extracted by
# scanning the template -- that would need an HTML entity parser, and the point is
# a cheap guard. _STATIC_TEXT lists literals from the template; _DYNAMIC_CHARS
# covers what arrives from elsewhere: digits and the abbreviations for dates and
# commit counts, plus punctuation a project README might legitimately contain.
_PAGE_TEXT = (
    "thaumapolismachines with real arithmetic insideSelf-contained. Every project"
    " below is one file that asks for nothing else &mdash; no build network storage"
    " with a simulation underneath rather than an animation pretending to beDrag on"
    " themThey respond because they are doing arithmetic not because a timeline says"
    " soprojects open browsercommits by first commit oldest this page generated from"
    " each&rsquo;s own README tools/generate.py no title description link written"
    " down here editing edits front The build fails if a goes missing or preview"
    " stops serving HTML publishing plausible page hole it0123456789NovJanFebMarApr"
    "MayJunJulAugSepOctDecSourceOpen itand unknown history commits in progress"
)
_PAGE_TEXT += (
    "0123456789"  # counts and dates
    "-.,"  # date and number separators
    "\u2013\u2014\u2018\u2019\u201c\u201d\u2026"  # dashes, curly quotes, ellipsis
    "\u00b7\u00b0\u00d7"  # middot, degree, times
    "abcdefghijklmnopqrstuvwxyz"  # titles, taglines, kind labels
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
)

# The 404 notice, too. It is spliced into the page after render() has assembled
# it, so nothing else here would notice a character its subset forgot.
_PAGE_TEXT += (
    "Nothing is filed at this address Every project here single HTML file and it"
    " reaches this by deploy of page which runs when front changes on a"
    " best-effort schedule not the work that has just been published can point for"
    " while Everything already is below newest first every card opens artifact"
    " itself Front"
)

# Codepoints, not strings: comparing a character against a set of words would
# never match and would pass forever. This is what makes _assert_glyphs meaningful.
_USED_CODEPOINTS = {ord(c) for c in _PAGE_TEXT}

# The manifest block is JSON rendered verbatim, so project titles and repo names
# reach the page through it rather than through _PAGE_TEXT. Titles are exactly
# the kind of text that contains a character a subset forgot -- an accent, an
# em dash -- so they belong in the glyph check. Populated by render(), which is
# why the check is done here rather than by scanning _PAGE_TEXT at import time.
_MANIFEST_CODEPOINTS: set[int] = set()

_FACES_DIR = Path(__file__).resolve().parent.parent / "faces"
# Committed card images, produced by tools/make_thumbs.py. Absent for a
# project with no README image, which is what makes the motif a fallback
# rather than a separate code path someone has to keep in sync.
_THUMBS_DIR = Path(__file__).resolve().parent.parent / "thumbs"
# How a project nominates the image its card shows: a line of the form
#   <!-- Front page image: path/relative/to/the/repo/root.png -->
# An HTML comment because it must be inert where it lives -- it sits in the
# project's own README, where it should not render as prose -- and still
# machine-readable here. Defined once and imported by tools/make_thumbs.py:
# two copies of a convention are two ways to disagree about it.
FRONT_PAGE_IMAGE_RE = re.compile(
    r"^\s*<!--[ \t]*front page image:[ \t]*(\S+?)[ \t]*-->$",
    re.IGNORECASE | re.MULTILINE,
)
_FACES = [
    (400, "ThaumapolisSans-regular.woff2.base64"),
    (700, "ThaumapolisSans-bold.woff2.base64"),
]

# Two pieces of per-project metadata. The label tells a reader what category of
# thing to expect before they open it; the motif selects the thumbnail. Both are
# keyed by repo, so an unlisted repo still renders (as "Project" / "lines") --
# the page degrades, it does not crash, because a missing label is not a reason
# to publish nothing.
# The one-word kind shown on each card, audited 2026-11-12 line-by-line against
# each project's own README. Seven of eight agreed. The exception was stem, which
# shared aurelia's "Instrument" label: aurelia is an instrument in the sense that
# you play it ("An instrument you draw with your finger"), while stem is a bench
# you build the instrument on ("An interactive bench of stopped flue pipes").
# Collapsing those two made both cards less true, and the distinction is the kind
# of thing a visitor notices when they open one and it is not the other.
#
# Labels come from the project's own vocabulary, not a taxonomy invented here.
# These strings are load-bearing beyond the label: _fallback() keys off them to
# explain a card with no preview, so a new kind there without a new note gets the
# generic "there is nothing to open here".
_KIND = {
    "nebulabrot": ("Renderer", "orbits"),
    "flux-pond": ("Simulation", "water"),
    "termbrot": ("CLI tool", "blocks"),
    "resonance-engine": ("Instrument", "field"),
    "aurelia": ("Instrument", "strings"),
    # Its own headline: "One quantum particle, in a flat box, simulated rather
    # than faked". It is a thing you watch evolve, not a thing you play.
    "quantum-loom": ("Simulation", "packet"),
    # "An interactive bench of stopped flue pipes". Playable, but you build the
    # instrument rather than play it; sharing aurelia's label blurred both.
    "stem": ("Bench", "pipes"),
    "ridgeline": ("Game", "terrain"),
    # A game, but the player runs an ecosystem rather than controlling a
    # character. "Simulation" would put it next to flux-pond and blur the fact
    # that losing is the point here.
    "saltmarsh": ("Game", "tide"),
    # Not a game -- no win condition. The player pushes a ship over and reads the
    # righting-arm curve to predict whether it comes back. The verb is "inspect
    # why it floats", so Simulation, sharing flux-pond's label deliberately.
    "keel": ("Simulation", "water"),
    # Nothing steps through time here -- every gesture is answered by one static solve
    # -- but "Instrument" would promise something you play for sound and "Bench"
    # something you assemble. What you do is set a shape and read what physics allows,
    # which is what keel's label already means. "blocks" for the voussoirs, borrowed
    # from termbrot because a motif is a picture, not an identity, and keystone ships a
    # real card anyway.
    "keystone": ("Simulation", "blocks"),
    # Neither a bench you assemble nor an instrument you play for sound. You set
    # type, ink a forme and pull: the verb is making a thing, and the reward is an
    # object you can look at afterwards. "Workshop" says that without borrowing
    # stem's "Bench" or the two "Instruments". "blocks" is borrowed, as with
    # keystone, because a motif is a picture and handpress ships a real card.
    "handpress": ("Workshop", "blocks"),
    # A game in the plain sense: a forecast, a budget of labour, a clock, and a
    # score in hectares you cannot get back. Not ridgeline's exploration (nothing
    # is walked) and not saltmarsh's ecosystem (the valley is not tended, it is
    # defended). "terrain" is shared with ridgeline because a motif is a picture,
    # not an identity, and breakline ships a real card anyway.
    "breakline": ("Game", "terrain"),
    # Nothing steps through time: every gesture is answered by one exact solve, which is keystone's
    # label for a reason. What separates it is that the four sheets have a win condition and the
    # last one is a theorem -- but "Game" here means a world to run (ridgeline, saltmarsh,
    # breakline), and there is no world, only a sheet of paper. "lines" is the fallback motif,
    # which happens to be the thing the project is named for.
    "straightedge": ("Simulation", "lines"),
}


# Each motif paints its own background, so each gets its own ink and fill. The
# accent colour cannot do both jobs: the same hue at the opacity that reads well
# on near-black disappears on a tinted field, and what looks right for a dense
# block pattern is wrong for a single hairline curve. Keyed by motif, not project,
# because it is the drawing that needs the colour.
# Block-shade motif: 16 columns of 20px across nine rows of 20px.
_BLOCK = 20
# Fraction of the project accent in each of the four block levels, blended
# towards the panel background in python rather than expressed as SVG opacity.
# 144 adjacent translucent rectangles are also what an earlier attempt used,
# and the rendered result bore little relation to the numbers: opacity is a
# compositing hint the engine is free to antialias and round, whereas a literal
# fill colour is unambiguous in every engine and every screenshot.
_BLOCK_TINT = [0.06, 0.20, 0.46, 0.80]
THUMB_BG = "#0d141d"

_MOTIF_INK = {
    "orbits": "#f0cd76",
    "water": "#8fdfe8",
    "blocks": "#ffd98a",
    "field": "#f2aabf",
    "strings": "#cfe08a",
    "pipes": "#a6ecd4",
    "packet": "#bfaef2",
    "terrain": "#f0975f",
}


def _mix(background: str, foreground: str, amount: float) -> str:
    """Blend `foreground` over `background` at `amount`, as a hex colour.

    Used where the result must be a specific colour in every engine rather than a
    composite the engine works out -- see _BLOCK_TINT.
    """

    def components(value: str) -> tuple[int, int, int]:
        return tuple(int(value[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]

    back, fore = components(background), components(foreground)
    mixed = (round(fore[i] * amount + back[i] * (1 - amount)) for i in range(3))
    return "#" + "".join(f"{value:02x}" for value in mixed)


def _motif(shape: str, accent: str) -> str:
    """SVG content for a 320x180 box.

    Drawn for that aspect ratio, and the box it lands in keeps the ratio, so
    nothing is rescaled at any width. Each motif echoes what the project actually
    is -- a waterline for the pond, pipes for the organ, a ridge for the tower --
    so the grid scans as a set of different things rather than eight panels of
    the same decoration.

    `accent` is the fallback ink for a motif not listed in _MOTIF_INK, which is
    what an unlisted repository gets; the panel background is THUMB_BG.
    """
    ink = _MOTIF_INK.get(shape, accent)
    return (
        # Decorative: the card already states the project name and its kind, so
        # the art repeating that would be noise. aria-hidden is the right call --
        # and it cannot be combined with role="img", which is what was there.
        f'<svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
        f'<rect width="320" height="180" fill="{THUMB_BG}"/>'
        f"{_motif_art(shape, ink)}</svg>"
    )


def _motif_art(shape: str, accent: str) -> str:
    """The drawing itself, in `accent`, on whatever background _motif chose."""
    if shape == "terrain":
        return (
            f'<path d="M0 180 L44 116 L84 142 L136 74 L188 126 L244 92 L320 150 L320 180 Z" '
            f'fill="{accent}" opacity=".2"/>'
            f'<path d="M0 180 L44 116 L84 142 L136 74 L188 126 L244 92 L320 150" '
            f'fill="none" stroke="{accent}" stroke-width="3" stroke-linejoin="round"/>'
            f'<circle cx="136" cy="74" r="5" fill="{accent}"/>'
        )
    if shape == "water":
        return (
            f'<rect y="112" width="320" height="68" fill="{accent}" opacity=".16"/>'
            f'<path d="M0 112 q20 -11 40 0 t40 0 t40 0 t40 0 t40 0 t40 0 t40 0 t40 0" '
            f'fill="none" stroke="{accent}" stroke-width="3"/>'
            f'<circle cx="214" cy="112" r="16" fill="{accent}" opacity=".8"/>'
            f'<path d="M198 112 q16 -9 32 0" fill="none" stroke="#0d141d" '
            'stroke-width="3" opacity=".5"/>'
        )
    if shape == "blocks":
        # Block shades of a real Mandelbrot escape-time grid -- what the tool
        # actually prints. Computed rather than drawn by hand, because a
        # hand-drawn approximation of a fractal is exactly the "animation
        # pretending to be one" this page says its projects are not.
        #
        # Every attempt before this one produced something unrecognisable, and a
        # screenshot of the card was not enough to see why. Each was diagnosed by
        # decoding the emitted SVG back into a character grid and reading it,
        # which is the only way to check all four failure modes at once:
        #
        #   1. Symmetry. The set is symmetric about the real axis and about
        #      nothing else, so a render that is symmetric about both, or neither,
        #      is wrong whatever it looks like. Imaginary is signed about 0.
        #   2. The interior must be shaded, not left blank. Dropping inside-the-set
        #      points leaves a hollow ring, which is the shape that was repeatedly
        #      mistaken for "noise".
        #   3. All four levels must occur, which they do. A linear ramp over escape
        #      time collapses this to two levels, because escape time is heavily
        #      skewed; the sqrt mapping keeps four.
        #   4. The set must be recognisable in nine rows. Framing on a zoomed
        #      boundary makes it unrecognisable; framing on the whole set does not.
        #
        # Claim 4 is FALSE at the size this motif is actually shown, and was
        # checked against the wrong thing: it holds of the 320x180 viewBox, but
        # _motif asks for preserveAspectRatio="xMidYMid slice" and the card panel
        # is ~581x328 (1.77), so the 1.78 viewBox is scaled to match height and
        # cropped to ~12 of the 16 columns. At twelve columns of a nine-row
        # Mandelbrot the silhouette is a blob. Verified by rendering the motif
        # into a panel of the real size and looking at it -- the grid is
        # symmetric and correctly shaded, which is exactly why reading the
        # viewBox back as ASCII passed all four checks while the card did not.
        #
        # Escape time outside the set is a poor guide to shading it, because the
        # gradient lives only in a thin band hugging the boundary. Interior points
        # escape most slowly and outside points most quickly, so shading by
        # "how long did it take, capped at the iteration limit" -- interior points
        # reaching the cap and being darkest -- fills the silhouette and shades the
        # surroundings smoothly. That is the canonical look, and the plausible
        # inverse of the intuitive one.
        max_iter = 140
        rows, cols = 9, 16
        # Whole set with margin, chosen so the silhouette is centred and readable
        # at nine rows rather than zoomed into interesting detail.
        left, right, top, bottom = -2.0, 0.6, -1.15, 1.15
        cells = []
        for row in range(rows):
            for col in range(cols):
                # Both sampled at cell centres. `cr` sampling the left edge of
                # each cell shifts the picture half a block right and drops the
                # rightmost slice of the frame, which is visible as the set
                # sitting off-centre with a hard cut on one side.
                cr = left + (col + 0.5) * ((right - left) / cols)
                ci = top + (row + 0.5) * ((bottom - top) / rows)
                zr = zi = 0.0
                for step in range(1, max_iter + 1):
                    zr, zi = zr * zr - zi * zi + cr, 2 * zr * zi + ci
                    if zr * zr + zi * zi > 4:
                        break
                # Smooth (fractional) escape time removes the banding a raw step
                # count gives; interior points fall through with step == max_iter.
                nu = (
                    step + 1 - math.log2(math.log2(zr * zr + zi * zi))
                    if step < max_iter
                    else float(max_iter)
                )
                level = min(3, int(math.sqrt(nu / max_iter) * 11))
                cells.append(
                    f'<rect x="{col * _BLOCK}" y="{row * _BLOCK}" '
                    f'width="{_BLOCK}" height="{_BLOCK}" '
                    f'fill="{_mix(THUMB_BG, accent, _BLOCK_TINT[level])}"/>'
                )
        return "".join(cells)

    if shape == "field":
        # A toroidal field of oscillators: rows of dots at different phases.
        dots = []
        for row in range(6):
            for col in range(11):
                phase = col * 0.55 + row * 0.9
                opacity = 0.18 + 0.62 * (0.5 + 0.5 * math.sin(phase))
                dots.append(
                    f'<circle cx="{16 + col * 29}" cy="{18 + row * 29}" '
                    f'r="{2.5 + 2.5 * (0.5 + 0.5 * math.sin(phase)):.1f}" '
                    f'fill="{accent}" opacity="{opacity:.2f}"/>'
                )
        return "".join(dots)
    if shape == "strings":
        # A plucked string: same pinned-both-ends arc the instrument simulates,
        # drawn thick enough to see and at varying phase so it reads as motion.
        return "".join(
            f'<path d="M0 {y} Q{60 + 40 * i} {y - 34} 160 {y - 20} '
            f'T320 {y}" fill="none" stroke="{accent}" '
            f'stroke-width="{2 + (i % 3)}" opacity="{0.5 + 0.09 * i:.2f}" '
            'stroke-linecap="round"/>'
            for i, y in enumerate(range(40, 152, 28))
        )
    if shape == "pipes":
        # Organ pipes of increasing length, which is literally the interface.
        pipes = "".join(
            f'<rect x="{18 + i * 38}" y="{160 - 16 - i * 13}" width="22" '
            f'height="{16 + i * 13}" rx="3" fill="{accent}" '
            f'opacity="{0.45 + 0.07 * i:.2f}"/>'
            for i in range(8)
        )
        return (
            pipes
            + f'<rect y="160" width="320" height="6" fill="{accent}" opacity=".55"/>'
        )
    if shape == "packet":
        # A localised wave packet with its spectrum: the two views the app shows.
        pts = " ".join(
            f"{x},{110 - 46 * math.sin((x - 160) / 26) * math.exp(-((x - 160) ** 2) / 6400)}"
            for x in range(0, 321, 8)
        )
        spectrum = " ".join(
            f"{x},{168 - 22 * math.exp(-((x - 160) ** 2) / 2400)}"
            for x in range(0, 321, 8)
        )
        return (
            f'<polyline points="{pts}" fill="none" stroke="{accent}" stroke-width="3"/>'
            f'<polyline points="{spectrum}" fill="none" stroke="{accent}" '
            'stroke-width="2" opacity=".45"/>'
            f'<line x1="0" y1="168" x2="320" y2="168" stroke="{accent}" '
            'stroke-width="1" opacity=".3"/>'
        )
    # orbits: an attractor with orbiting ellipses (nebulabrot plots orbits).
    return (
        f'<circle cx="160" cy="90" r="40" fill="{accent}" opacity=".14"/>'
        + "".join(
            f'<ellipse cx="160" cy="90" rx="{40 + 17 * i}" ry="{16 + 9 * i}" '
            f'fill="none" stroke="{accent}" stroke-width="1.5" '
            f'opacity="{0.55 - 0.1 * i:.2f}" transform="rotate({-20 - 8 * i} 160 90)"/>'
            for i in range(4)
        )
        + f'<circle cx="160" cy="90" r="6" fill="{accent}"/>'
    )


def _thumb(p: Project) -> str:
    """The card image: the project's own screenshot if it has one, else a motif.

    The screenshots are committed to this repository (see tools/make_thumbs.py)
    rather than fetched, so the page stays a single file with no external
    requests and no runtime dependency on an imaging library.

    alt text is empty on purpose in both branches. Every card already states the
    project's name and what kind of thing it is, so the image is decorative
    either way -- a screenshot is decorative here, not informative, because its
    content is on display right next to the card and the page cannot be used
    without reading that text anyway.
    """
    path = thumb_path(p.repo)
    if path.is_file():
        encoded = base64.b64encode(path.read_bytes()).decode()
        return (
            '<img class="shot" alt="" aria-hidden="true" '
            f'src="data:image/webp;base64,{encoded}">'
        )
    return _motif(
        _KIND.get(p.repo, ("Project", "lines"))[1], ACCENTS.get(p.repo, NO_ACCENT)
    )


def _fallback(p: Project, kind: str) -> str:
    """Say what to do instead, when a project has no page to open.

    Wording derived from the card's own kind label rather than from the repo
    name. The previous text -- "no browser artifact" -- was true and still
    unhelpful: it appears in the slot where every other card has a call to
    action, so a visitor reads a dead end where there is only a different door.
    A CLI's door is the source, and the card should say so.
    """
    note = {
        "Renderer": "it writes an image rather than a page",
        "CLI tool": "it runs in a terminal rather than a browser",
    }.get(kind, "there is nothing to open here")
    return f'<span class="none">command line &#8212; {note}</span>'


def _contents(projects: list[Project]) -> str:
    """A contents bar: every project, grouped by what it is.

    The page was 3 viewports of cards on desktop and 6 on a phone, with no link
    on the page that went anywhere on it -- measured 2026-11-12, zero anchors. A
    visitor who wants Ridgeline scrolls to find it, and the page cannot answer
    "what is here" without scrolling it.

    Flat and in page order rather than grouped, because grouping was measured and
    was worse: grouped with headings it needed a full viewport, which displaced the
    cards it existed to reach. Each entry carries its kind as a prefix, so the
    composition -- three instruments, two simulations, one of the rest -- is still
    readable at a glance without any headings at all.

    Rendered as plain anchors, not a filter: a filter needs script and state, and
    this page's claim is that it works with nothing. Anchors work offline, work
    with script disabled, work for keyboard and screen-reader users, and need no
    baseline to be honest about.
    """
    rows = "".join(
        '<li><a href="{anchor}" style="--accent: {accent}">'
        '<span class="what">{kind}</span>{title}</a></li>'.format(
            # urljoin-free: the repo slug is the id, and both sides come from the
            # same value, so an anchor can drift from its target only by editing
            # one of the two -- which the contents check in the test suite catches.
            anchor=_html(f"#{project.repo}"),
            accent=ACCENTS.get(project.repo, NO_ACCENT),
            kind=_html(project.kind),
            title=_html(project.title),
        )
        for project in projects
    )
    return f"""  <nav class="contents" aria-label="Projects on this page">
    <h2>What is here</h2>
    <ol>{rows}</ol>
  </nav>"""


HERO_COUNT = 2


def _hero(items: list[Project]) -> str:
    """The masthead's frames: the most recent work, each a link to itself.

    Why the masthead carries pictures at all is measured above, in the CSS. Why
    they reuse `_thumb`: a project nominates exactly one image for the front page,
    and a second nomination here would be a second thing to keep true.

    No date and no commit count. The masthead's numbers are pinned for the pixel
    goldens because they move with every commit to any project (see
    `_pin_masthead`), and a caption carrying one would put that volatility in a
    place the pin does not reach -- a baseline that breaks on an unrelated commit
    is a baseline that teaches someone to re-accept it without looking.

    The tiles are links, so each names its project: the picture itself stays
    aria-hidden because the card below carries the same words in text. A project
    with no page to open (a CLI, a renderer) gets a hero that links to its source
    rather than to a URL that does not exist.
    """
    tiles = []
    for i, p in enumerate(items):
        href = (
            p.preview if p.preview is not None else f"https://github.com/{ORG}/{p.repo}"
        )
        accent = ACCENTS.get(p.repo, NO_ACCENT)
        cap = (
            f'<span class="hero-cap"><span class="tag">Latest</span>{_html(p.title)}</span>'
            if i == 0
            else ""
        )
        tiles.append(
            f'<a class="hero" href="{href}" aria-label="{_html(p.title)}" '
            f'style="--accent: {accent}"><span class="hero-art">{_thumb(p)}</span>'
            f"{cap}</a>"
        )
    return f'    <div class="hero-stack">{"".join(tiles)}</div>'


def _card(p: Project, spans_row: bool) -> str:
    repo_url = f"https://github.com/{ORG}/{p.repo}"
    accent = ACCENTS.get(p.repo, NO_ACCENT)
    kind = p.kind
    if p.preview is not None:
        links = (
            f'<a class="open" href="{p.preview}">Open it</a>'
            f'<a class="source" href="{repo_url}">Source</a>'
        )
    else:
        # Honest about what is missing rather than offering a link that does
        # nothing: these two are a renderer and a CLI, so there is no page to open.
        links = f'<a class="source" href="{repo_url}">Source</a>{_fallback(p, kind)}'
    commits = "1 commit" if p.commits == 1 else f"{p.commits} commits"
    # --accent is inline because it is data about the project, not a state: the
    # heading, buttons and hover border all read that one property. Only the
    # dangling last card needs a class; the opener is identified by position.
    classes = "card solo" if spans_row else "card"
    # id from the repo slug: stable, already unique, and already the thing the
    # contents bar links to. The repo is the identifier everywhere else in this
    # system (manifest, thumbs, clone list), so reusing it avoids inventing a
    # second one that could disagree.
    return f"""    <li class="{classes}" id="{p.repo}" style="--accent: {accent}">
      <div class="thumb">{_thumb(p)}</div>
      <div class="body">
        <h2>{_html(p.title)}</h2>
        <p class="kind">{_html(kind)}</p>
        <p class="desc">{_html(p.tagline)}</p>
        <div class="meta">
          <span>{p.span}</span>
          <span>{commits}</span>
        </div>
        <div class="links">{links}</div>
      </div>
    </li>"""


def _require_full_history(projects: list[Project]) -> None:
    """Fail if any clone is shallow, since the page is ordered by first commit.

    Without this a shallow clone makes every project look one day old, the
    chronology silently becomes a tie, and the page still publishes: plausible
    and wrong, which is the failure worth preventing. The check costs nothing.
    """
    thin = [p.repo for p in projects if p.commits <= 1 or p.first_commit is None]
    if thin:
        msg = (
            "shallow or unreadable clone(s): "
            + ", ".join(thin)
            + " -- the page is ordered by first commit, so a --depth 1 clone\n"
            "would date every project to a single day. Clone without --depth."
        )
        raise SystemExit(msg)


def _chronological(projects: list[Project]) -> list[Project]:
    """Newest project first, so the most recent work is what a visitor meets.

    Ordered by first_commit -- when the project appeared, not when it was last
    touched -- and reversed. The page is still a timeline, read backwards from the
    current end of it, which is the order that puts the thing someone is most
    likely to want to look at above the fold. It also keeps the ordering stable
    over a project's life: further commits to an old project do not promote it, so
    the page does not reshuffle under a returning visitor every time a README
    tweak lands.

    The sort is stable, so projects sharing a first date keep REPOS order (reversed
    with the rest) rather than being rearranged by the sort's internals.

    Projects with no readable date sort last rather than raising inside the
    comparison key. _require_full_history should already have rejected those;
    ordering must not silently depend on that call having happened first.
    """
    # Sort oldest-first then reverse, rather than reversing the key: the key's
    # first element is the "no readable date" flag, and negating the tuple would
    # push undated projects to the *top* of the page instead of the bottom.
    return sorted(projects, key=lambda p: (p.first_commit is None, p.first_commit))[
        ::-1
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repos",
        type=Path,
        required=True,
        help="directory containing the project checkouts",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="where to write index.html (required unless --print-repos)",
    )
    parser.add_argument(
        "--skip-preview-checks",
        action="store_true",
        help="do not fetch preview URLs (for offline development only)",
    )
    parser.add_argument(
        "--verify-previews-only",
        action="store_true",
        help="fetch every advertised preview URL, report, write nothing, and exit "
        "non-zero if one of them does not serve. This is the check for a step that "
        "runs after a deploy, where the URLs the page advertises exist; before a "
        "deploy they cannot, for the project the deploy is adding.",
    )
    parser.add_argument(
        "--pin-layout-facts",
        action="store_true",
        help="fix each card's commit count and date text so the page geometry is "
        "reproducible (for the pixel goldens only; the content checks still read "
        "the real values). Combine with --from-page to pin one specific already-"
        "generated page rather than re-reading the repositories.",
    )
    parser.add_argument(
        "--from-page",
        type=Path,
        help="instead of generating from the checkouts, read this already-generated "
        "page and pin it. Used by check.sh so the image is pinned from the very "
        "bytes whose facts were just verified, not from a second read of the "
        "repositories that may have moved in between.",
    )
    parser.add_argument(
        "--print-repos",
        action="store_true",
        help="print the repo names this page is built from, one per line, and exit",
    )
    args = parser.parse_args()

    if not args.print_repos and not args.verify_previews_only and args.out is None:
        print(
            "--out is required unless --print-repos or --verify-previews-only is given",
            file=sys.stderr,
        )
        return 2

    if args.verify_previews_only:
        # Every combination that would make this mode report success about nothing.
        for flag, given in (
            ("--out", args.out is not None),
            ("--skip-preview-checks", args.skip_preview_checks),
            ("--from-page", args.from_page is not None),
        ):
            if given:
                print(
                    f"--verify-previews-only writes nothing: drop {flag}",
                    file=sys.stderr,
                )
                return 2

    if args.print_repos:
        if args.out is not None:
            print("--print-repos writes nothing to a file; drop --out", file=sys.stderr)
            return 2
        # The workflows used to carry their own hardcoded list of repositories
        # to clone. It drifted the first time a project was added: the generator
        # asked for a clone nothing had made, and CI died with a FileNotFoundError
        # that looked like a broken project rather than a missing name in a
        # second list. REPOS is the only list; this is how CI reads it.
        for repo in REPOS:
            print(repo)
        return 0

    if args.from_page is not None:
        # Pin the page that was just generated and verified, instead of reading
        # the repositories again. Two reads means a commit landing mid-run makes
        # the image disagree with the facts the run claimed to check.
        if args.pin_layout_facts and args.skip_preview_checks:
            print(
                "--from-page with --skip-preview-checks pins a page whose links "
                "were never verified; drop one of them",
                file=sys.stderr,
            )
            return 2
        source = args.from_page.read_text(encoding="utf-8")
        out_page = pin_generated_page(source) if args.pin_layout_facts else source
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(out_page, encoding="utf-8")
        print(f"wrote {args.out} (pinned from {args.from_page})")
        return 0

    projects = [load_project(args.repos, repo) for repo in REPOS]
    _require_full_history(projects)
    projects = _chronological(projects)

    if args.verify_previews_only:
        errors, notes = check_previews(projects, args.repos)
        for note in notes:
            print(note)
        for error in errors:
            print(f"FAIL: {error}")
        print(
            f"{len(errors)} of {sum(1 for p in projects if p.preview)} advertised "
            f"preview URLs do not serve what they claim"
            if errors
            else f"all {sum(1 for p in projects if p.preview)} advertised preview "
            f"URLs serve, and each was compared with the artifact in the checkout"
        )
        return 1 if errors else 0

    errors: list[str] = []
    if args.skip_preview_checks:
        # Exists so the page can be built and looked at without a network. Not a
        # default and not for CI: the value of the check is that a green build
        # means every advertised Open-it link actually serves, and skipping it
        # silently would be the "plausible page with a dead link" failure again.
        print(
            "NOTE: preview URLs not checked; the page may advertise a link that "
            "no longer serves.",
            file=sys.stderr,
        )
    else:
        errors, notes = check_previews(projects, args.repos)
        # Once per build. check.sh generates a second time to pin the goldens from
        # the verified page, and that pass repeats these requests, so printing
        # there too would double fourteen lines that say the same thing.
        if args.from_page is None:
            for note in notes:
                print(note)
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        return 1

    page = render(projects, pin_cards=args.pin_layout_facts)
    if args.pin_layout_facts:
        # Say so in the file itself. A pinned page looks exactly like a real one,
        # and the one time someone opens .tmp/golden-page/index.html to see why a
        # golden disagrees, "1 Jan 2026, 888 commits" must not read as a bug in
        # the page or as a fact about the projects.
        page = page.replace(
            "</head>",
            "  <!-- PINNED RENDER: commit counts and date ranges are fixed by\n"
            "       --pin-layout-facts so pixel goldens do not depend on when the\n"
            "       projects last committed. Not the page that gets published. -->\n",
            1,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    playable = sum(1 for p in projects if p.preview is not None)
    print(
        f"wrote {args.out} ({len(projects)} projects, {playable} openable in a browser)"
    )
    # The custom error page, beside the page it belongs to: GitHub serves the
    # site's own /404.html for any path that does not exist, and the artifact
    # directory this writes into is what gets uploaded, so no workflow step has to
    # know the file exists. It is derived from `page`, above, so it cannot carry a
    # project list that disagrees with the front page it is served next to.
    not_found = args.out.parent / "404.html"
    not_found.write_text(not_found_page(page), encoding="utf-8")
    print(f"wrote {not_found} (the front page with the notice above the masthead)")
    for p in projects:
        print(f"  {p.first_commit}  {p.repo}")
    return 0


_TALLY_COMMITS_RE = re.compile(r"(<li><b>)\d+(</b> commits</li>)")
_TALLY_RANGE_RE = re.compile(
    r"(<li>)(\d+ [A-Za-z]{3} \d{4} &ndash; \d+ [A-Za-z]{3} \d{4})(</li>)"
)


def _pin_masthead(page: str) -> str:
    """Pin the masthead's commit total and date range, for the pixel goldens only.

    The masthead is a sum of the per-project facts the cards already print, so it
    drifts exactly when they do -- and it drifts for a reason that has nothing to
    do with the layout. Observed 2026-11-25: the tally read 257 in one run and 259
    in the next because two commits landed in an unrelated project, and all three
    goldens failed on a row ~1200px above the only card that had changed. Pinning
    the cards alone cannot help, because the tally is a different element.

    Both substitutions are asserted on, so this fails loudly if the masthead markup
    changes rather than quietly producing a page that mixes real and pinned facts.

    ``PINNED_COMMITS`` is what makes this self-consistent rather than fabricated:
    the tally's total is set to that value per card, so the headline always agrees
    with the card counts a reader sees directly below it.
    """
    counts = len(_CARD_OPENER_RE.split(page)) - 1
    total = PINNED_COMMITS * counts
    page, commits = _TALLY_COMMITS_RE.subn(rf"\g<1>{total}\g<2>", page, count=1)
    page, span = _TALLY_RANGE_RE.subn(
        rf"\g<1>{PINNED_MASTHEAD_SPAN}\g<3>", page, count=1
    )
    if commits != 1 or span != 1:
        msg = (
            f"pin: masthead expected one commit total and one date range, rewrote "
            f"{commits} and {span}; the tally markup changed and a partially pinned "
            "page would mix real and pinned facts"
        )
        raise SystemExit(msg)
    return page


def pin_generated_page(page: str) -> str:
    """Rewrite a generated page's per-card commit text and date text to fixed values.

    The pixel goldens need this, because a card prints its project's commit count
    and date span, and those change whenever the project commits. Observed
    2026-11-24: the same layout rendered 13px apart purely because one clone
    reported 4 commits and another 10.

    Works on the finished HTML rather than on the Project records, so check.sh can
    pin the exact page it has already verified; generating twice would re-read the
    repositories, and a commit landing in between would make the image disagree
    with the facts the run claimed to check.

    Each substitution is scoped to one card's own block. An earlier version used
    whole-document regexes with ``count=n``, which rewrote the first n matches
    wherever they fell and mangled markup that happened to match earlier -- so
    the per-card count check is what makes this safe, and it only means anything
    once the search space is one card. The masthead's two tallies are pinned too, by
    _pin_masthead, because the masthead sums the very per-project facts the cards
    print and would drift with them; the manifest and every other fact are left
    exactly as the verified page has them.
    """
    page = _pin_masthead(page)
    blocks = _CARD_OPENER_RE.split(page)
    cards = len(blocks) - 1
    if cards < 1:
        msg = "pin: no cards found in the page to pin"
        raise SystemExit(msg)
    for index in range(1, len(blocks)):
        block, spans = _CARD_SPAN_RE.subn(
            lambda match: f"{match.group(1)}<span>{PINNED_CARD_SPAN}</span>",
            blocks[index],
            count=1,
        )
        block, commits = _CARD_COMMITS_RE.subn(
            f"<span>{PINNED_COMMITS} commits</span>", block, count=1
        )
        if spans != 1 or commits != 1:
            msg = (
                f"pin: card {index} of {cards}: expected one date span and one commit "
                f"count, rewrote {spans} and {commits}; the card markup changed, and a "
                "partially pinned page would mix real and pinned facts"
            )
            raise SystemExit(msg)
        blocks[index] = block
    print(
        f"pin: {cards} cards' date text and commit count, and the masthead's total "
        f"({PINNED_COMMITS} x {cards}) with its date range ({PINNED_MASTHEAD_SPAN}); "
        "the published page keeps real facts"
    )
    return "".join(blocks)


if __name__ == "__main__":
    raise SystemExit(main())
