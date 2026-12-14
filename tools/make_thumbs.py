#!/usr/bin/env python3
"""Generate the committed card thumbnails from each project's own screenshot.

Regenerate deliberately, the same way faces come from a pinned subsetter:

    ./tools/make_thumbs.py --repos ..

Nothing about this runs at page-build time. The committed .webp files are the
input to tools/generate.py, exactly as faces/*.base64 are, so building the page
needs no imaging library, no network and no access to the project checkouts.

Why screenshots when hand-drawn motifs were cheaper: the motifs were honest
about being abstractions, but they were not honest about being the project. The
nebulabrot card showed a spiral diagram while the project's own README leads
with the rendered frame; flux-pond showed a wavy line while its golden frame
shows the creature, the lurker below it and the onboarding panel. A front page
that says "look at these things" should show the things.

Which screenshot: whatever the project declares in its README with

    <!-- Front page image: path/relative/to/repo/root.png -->

so the choice is the project's, not this script's. The line is an HTML comment
because it must be inert where it lives; tools/generate.py owns the pattern and
imports it. A project that declares nothing gets the generated motif -- termbrot
does -- rather than a frame hand-picked from a repo that never said anything
about being looked at.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import urllib.parse

QUALITY = 80
WEBP_METHOD = 6

# Composition belongs to the project, resolution to this file. The cutter shows
# the whole declared frame down to the card's aspect and writes it at no more
# than ENCODE_WIDTH. It never magnifies: see `_frame`.
# The aspect ratio a thumb box settles at. The panel has no aspect-ratio of its
# own -- its height comes from the card's copy -- so this is a measured
# observation of what the layout produces, used to crop the source close to the
# shape it will be shown in. The page still uses object-fit: cover, because a
# real box is never exactly this; the crop is here so the browser is cropping a
# few percent rather than half of a 16:10 screenshot.
# Observed: 581x300 on desktop (1.94), 390x180 phone portrait (2.17), 42% of a
# wide card in phone landscape. 2.0 splits the difference.
THUMB_ASPECT = 2.0

# Widest rendered panel (581 CSS) x dpr2, i.e. the 1162 device px measured on a
# 1440-wide desktop. A ceiling rather than a size: a crop narrower than this is
# written at its own width and named on the console, because magnifying source
# detail to reach a constant is the softening this constant exists to prevent.
#
# The defect this retires, measured 2026-12-14. `CROP_WIDTH` pinned the window at
# 840 source px so that raising the encode width could not reframe a card, and the
# consequence was that any source wider than 840 px was shown as an 840 px patch
# magnified 1.38x. Seven of nineteen cards sat on that path: hoar kept 7% of its
# 2880 px screenshot, and resonance-engine and keystone -- each captured at exactly
# 2:1 by its own tools so that nothing would be cut -- were cut to 9% and 18%.
# Taking the blur off meant taking composition off this file.
ENCODE_WIDTH = 1162
ENCODE_HEIGHT = round(ENCODE_WIDTH / THUMB_ASPECT)

# repo -> vertical framing, for sources the centre crop reads badly on. Default
# is "center". One entry per exception, each with the reason next to it; a
# general "smart crop" would be more machinery than seven projects justify.
#
#   top    keep the top of the frame, at the thumbnail aspect, then scale down.
#          For tall screenshots whose subject is a header and one panel: a
#          centre crop of a 390x844 phone frame lands on the middle of the
#          page and cuts off everything a viewer would recognise. Unused today;
#          it exists because "center" is the wrong framing for a phone frame.
#   letter fill the thumbnail aspect with the whole image, padding the short
#          axis. For sparse frames -- Aurelia's strings run across the full
#          height, so any centre crop keeps two 2px lines out of 800 -- where
#          cropping is not a compromise but a deletion.
FRAMING: dict[str, str] = {
    "aurelia": "letter",
    # straightedge's card is the drafting sheet alone, captured at about 2.2:1, and the one mark
    # that says the level is won -- the LINE SET stamp -- sits out at the left margin. A centre
    # crop at the thumbnail aspect eats that margin, so letterbox the whole sheet instead.
    "straightedge": "letter",
    # saltmarsh's card image is the 3D view alone, narration suppressed, captured
    # at 2:1 so the card is a downscale with nothing cut.
    # Captured at exactly 2:1 (see the capture recipe in that repo's README), so
    # letterboxing costs nothing and keeps the whole marsh; "center" would be
    # equivalent here and would silently cut it again the next time the source's
    # aspect drifts.
    "saltmarsh": "letter",
    # quantum-loom's frame is a two-column app: picture on the left, a full-height
    # column of controls and prose on the right. A centre crop at 2:1 keeps the
    # middle of both, which puts the right-hand column's paragraphs in the frame
    # and cuts each of them mid-word ("...the spectrum ne", "...readout b").
    # Letterboxing keeps the whole window legible instead of quoting prose badly.
    "quantum-loom": "letter",
    # ridgeline's card is captured taller than 2:1 on purpose (see the comment on
    # ASPECT_MAX in that repo's tools/capture-card.mjs): the floor is 56x44, so a
    # 2:1 canvas cannot both centre the player and keep the corridors that leave
    # the room. A centre crop keeps the room and drops every corridor, which is
    # the difference between "a lit box" and "a room you can leave". Letterboxing
    # keeps the whole sight disc, corridors included, for a small side gutter.
    "ridgeline": "letter",
    # pressure-well's whole subject is the grid *and* the scope trace under it. A
    # centre crop at 2:1 lands on the upper, empty half of the grid and drops the
    # scope entirely -- the one part that shows what the synth computed. Letterbox
    # so the card reads as the instrument it is, controls and trace included.
    "pressure-well": "letter",
    # harmonic-loom's card is captured at exactly 2:1, so a centre crop and letterboxing
    # are equivalent today -- but letterboxing states the intent, and if the capture's
    # aspect ever drifts it will letterbox rather than silently cut the spectrum off the
    # bottom, which is the one element that shows where the energy went.
    "harmonic-loom": "letter",
    # handpress's card is captured at exactly 2:1 of the whole press, and the story
    # is the three panels together: leaf, ink, stick. A centre crop would drop one.
    "handpress": "letter",
    # tidescope's thumb is captured at 2:1 already, so crop and letterbox agree today.
    # Letterbox states it: a centre crop of a drifting capture would cut off the staff
    # gauge on the right, which is where the tide's height in metres is written.
    "tidescope": "letter",
    # breakline's card is the whole valley at exactly 2:1, and the story is three
    # bands at once -- the burnt scar on the ridge, the creek holding the crown
    # fire, the green line already cut across the valley floor. A centre crop of a
    # capture that ever drifted taller would drop one of those three, and which one
    # it drops decides whether the card reads as "held" or "lost".
    "breakline": "letter",
    # cloudbase's card is painted at exactly 2:1 by that project's own
    # tools/capture-card.mjs, so crop and letterbox agree today. Letterbox states that: the source
    # is a first-person frame, and a centre crop of a pose whose aspect ever drifted would take a
    # wingtip off the glider -- the one defect the capture tool exists to prevent, and the reason
    # the card used to show a strip of haze with a cloud sawn off the top of it.
    "cloudbase": "letter",
    # soapfilm's card is captured at exactly 2:1 by that project's own
    # tools/capture-card.mjs, which clips to the film's painted box, so crop and
    # letterbox agree today. Letterbox states that: a centre crop of a capture whose
    # aspect ever drifted would cut a ring off, and the two rings are the whole
    # subject -- the picture is the surface spanning them, or it is nothing.
    "soapfilm": "letter",
}

# Sources bigger than this are refused rather than encoded. A front page is one
# file and these are embedded in it, so the source of a 10 KB thumbnail is
# allowed to be a purposeful capture, not an unrestrained render. Observed:
# the biggest accepted source here is a 2.2 MB nebulabrot frame, and every
# rejected candidate would have been a mistake about which file was meant.
MAX_SOURCE_BYTES = 8_000_000

# repo -> README image path, or None to mean "fall back to the generated motif".
# Derived from each README rather than asserted: see IMAGE_ALT_TEXT rationale.
# Imported, not redefined: see the note in tools/generate.py.
from generate import FRONT_PAGE_IMAGE_RE, THUMB_MATTE


def _load_imaging() -> object:
    """Import Pillow, or say exactly how to get it.

    A clear failure beats a fallback. If this silently drew a motif instead, a
    project that added a fine new screenshot would keep showing the old one and
    nothing would notice.
    """
    try:
        from PIL import Image
    except ImportError as error:
        msg = (
            "Pillow is required to regenerate thumbnails but is not importable.\n"
            "Run inside the pinned shell:  nix develop --command ./check.sh --repos ..\n"
            f"(import error: {error})"
        )
        raise SystemExit(msg) from error
    return Image


def _frame(Image: object, rgb: object, framing: str) -> object:
    """Return `rgb` framed for the card: undistorted, and never magnified.

      * "letter" fills the card's aspect with the whole frame, padding the short
        axis with the matte, and writes at ENCODE_WIDTH x ENCODE_HEIGHT;
      * otherwise the largest window at the card's aspect is taken from the centre
        of the source -- or from its top, for a frame whose subject is its header
        -- and written at its own width when that window is narrower than the
        encoder.

    Cropping to the card's aspect is all this file decides. How much of a scene to
    show is composition, and composition belongs to the project that owns the
    scene: a card that wants a detail shot declares a detail shot.
    """
    target_w = ENCODE_WIDTH
    target_h = ENCODE_HEIGHT
    if framing == "letter":
        scale = min(target_w / rgb.width, target_h / rgb.height)
        scaled = rgb.resize(
            (max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))),
            Image.LANCZOS,
        )
        canvas = Image.new("RGB", (target_w, target_h), THUMB_MATTE)
        canvas.paste(
            scaled,
            ((target_w - scaled.width) // 2, (target_h - scaled.height) // 2),
        )
        return canvas

    # "center" and "top" differ only in where the window starts vertically.
    # The window is the whole source, or as much of it as the card's aspect fits.
    width = rgb.width
    height = round(width / THUMB_ASPECT)
    if height > rgb.height:
        height = rgb.height
        width = round(height * THUMB_ASPECT)
    left = (rgb.width - width) // 2
    top = 0 if framing == "top" else (rgb.height - height) // 2
    cropped = rgb.crop((left, top, left + width, top + height))
    if cropped.width > ENCODE_WIDTH:
        cropped = cropped.resize((ENCODE_WIDTH, ENCODE_HEIGHT), Image.LANCZOS)
    return cropped


def framing_note(rgb: object, framing: str) -> str:
    """How much of the source is *kept* and how much of the *card* is filled.

    Not a gate. Cropping to the card's aspect is the design, and a 16:10
    screenshot legitimately loses 20% of its height -- refusing that would
    refuse every card the page has ever shown. Two numbers are reported because
    one cannot be read: kept-area says nothing about whether the frame still
    holds its subject -- a capture already at the card's aspect keeps 100% of it and
    a tall one keeps half -- and fill says nothing at all about cropping. Read
    together
    they identify the one state that is always wrong -- a frame shown small and
    surrounded by bars -- which is why the build names it and nothing else.

    The defect this replaced: two cards were published with prose cut mid-word
    ("...the spectrum ne", "is an octave") and no output on any run said so,
    because nothing in the build had ever reported how much was being cut.
    """
    target_w = ENCODE_WIDTH
    target_h = ENCODE_HEIGHT
    if framing == "letter":
        scale = min(target_w / rgb.width, target_h / rgb.height)
        fill = (rgb.width * scale * rgb.height * scale) / (target_w * target_h)
        if fill < 0.6:
            # Nothing to crop and almost nothing to show: the source should be
            # captured at or nearer the card's aspect instead.
            return f"letter, whole frame but only {fill * 100:.0f}% of the card (capture nearer {THUMB_ASPECT:.1f}:1)"
        return f"letter, whole frame at {fill * 100:.0f}% of the card"
    width = rgb.width
    height = min(rgb.height, round(width / THUMB_ASPECT))
    kept = (width * height) / (rgb.width * rgb.height)
    written = min(width, ENCODE_WIDTH)
    if written < ENCODE_WIDTH:
        # Softer than the widest panel on a 2x display. Not a failure -- nothing
        # on the page draws a card wider than its source, and the scene scan says
        # so -- but the project owes a card captured at or above ENCODE_WIDTH.
        return (
            f"{framing} crop keeps {kept * 100:.0f}% of the source, "
            f"written at {written} px (under {ENCODE_WIDTH}; capture wider)"
        )
    return f"{framing} crop keeps {kept * 100:.0f}% of the source at {written} px"


def readme_image(readme: str, repo: str) -> str | None:
    """The screenshot this project wants on the front page.

    Declared, not inferred. An earlier version took the first image in the
    README, which worked until it didn't: it put a near-empty Aurelia frame on
    a card, and it silently demoted Ridgeline, whose README links no images at
    all even though the repo has committed golden frames. Either outcome is
    this script deciding a project's portrait for it, which is not its call.

    No match means no declared image. It does not fall back to "first image" as
    a guess, because a guess that quietly changes when someone reorders a
    README is the drift this whole repository is built to avoid.

    A declared path must also be embedded in the README as a markdown image, so
    that the declaration is a pointer to a picture the project already shows
    its own readers. Without that rule this script happily cropped any file in
    the tree, and the cards that went wrong were the ones chosen that way:
    a golden frame of the onboarding modal for one project, a sparse mid-bow
    desktop frame for another, neither of which the author ever put forward as
    "this is what it looks like". Any file in the repo is a guess; a file the
    README shows is a statement.
    """
    match = FRONT_PAGE_IMAGE_RE.search(readme)
    if match is None:
        return None
    target = match.group(1).strip()
    split = urllib.parse.urlsplit(target)
    if split.scheme or split.netloc:
        # A card image is embedded into a page whose claim is that it needs
        # nothing external. A URL would break that claim or freeze a live thing.
        msg = f"a front page image must be a repo-relative path, got {target!r}"
        raise SystemExit(msg)
    if not split.path.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        msg = f"unsupported front page image format: {target!r}"
        raise SystemExit(msg)
    path = urllib.parse.unquote(split.path)
    if not _embedded_in_readme(readme, path):
        msg = (
            f"{repo}: declares {path} as its front page image, but the README "
            "never embeds it as an image. Point the line at a picture the "
            "README actually shows, or add that image to the README."
        )
        raise SystemExit(msg)
    return path


def _embedded_in_readme(readme: str, path: str) -> bool:
    """True when the README shows `path` as a markdown image.

    Badge links are markdown links, not images, so they cannot satisfy this.
    """
    pattern = rf"!\[[^\]]*\]\({re.escape(path)}\s*\)"
    return re.search(pattern, readme) is not None


def make_one(repos: pathlib.Path, repo: str, out_dir: pathlib.Path) -> str:
    """Write out_dir/<repo>.webp. Returns a human-readable outcome line."""
    readme_path = repos / repo / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    source = readme_image(readme, repo)
    target = out_dir / f"{repo}.webp"
    if source is None:
        if target.exists():
            target.unlink()
            return f"{repo}: no README image; removed stale {target.name}"
        return f"{repo}: no README image; motif fallback"

    image_path = repos / repo / source
    if not image_path.is_file():
        msg = (
            f"{repo}: README advertises {source} but it is not at {image_path}.\n"
            "Add the file to that repository, or change the README line. The "
            "build does not fall back to the previous thumbnail, because a card "
            "showing a stale frame is how an index starts lying."
        )
        raise SystemExit(msg)
    source_bytes = image_path.stat().st_size
    if source_bytes > MAX_SOURCE_BYTES:
        msg = (
            f"{repo}: {source} is {source_bytes:,} bytes, over the "
            f"{MAX_SOURCE_BYTES:,} limit for a thumbnail source."
        )
        raise SystemExit(msg)

    Image = _load_imaging()
    with Image.open(image_path) as image:
        rgb = image.convert("RGB")
        if rgb.width <= 0 or rgb.height <= 0:
            msg = f"{repo}: {source} has degenerate size {rgb.size}"
            raise SystemExit(msg)
        framing = FRAMING.get(repo, "center")
        # Measured on the un-framed source, which is the frame the note is about.
        note = framing_note(rgb, framing)
        rgb = _frame(Image, rgb, framing)
        rgb.save(target, "WEBP", quality=QUALITY, method=WEBP_METHOD)

    size = target.stat().st_size
    # A card thumbnail is decoration for a page that should load instantly from one file -- cards
    # are base64-inlined by tools/generate.py, so each one costs 4/3 of its bytes in the page. The
    # limit is a budget, not a measurement of what was needed, and its job is to catch a source
    # PNG of half a megabyte encoded at the wrong settings -- which is hundreds of kilobytes, not
    # tens -- rather than to fine a project for a busy picture.
    #
    # Set at 40,000 when THUMB_WIDTH went 560 -> 840, 44,000 on 2026-11-29 (fourteen thumbs,
    # 297 KB against a 469 KB page), 52,000 on 2026-12-06, 56,000 on 2026-12-07. Both raises were
    # breakline's fuel map, and each one moved only after the cheaper card had been priced.
    #
    # 64,000 on 2026-12-14, when the cutter stopped magnifying. Cropping to a fixed 840 px window
    # had kept a card's byte cost roughly constant while it threw most of the frame away; showing
    # the frame a project composed costs what that frame costs. Two cards crossed the old cap:
    # resonance-engine's whole spectrogram at 60,864 B, and hoar's frost -- which was priced back
    # under it by re-shooting a close-up (that project's tools/capture-card.mjs) rather than by
    # shipping a softer field.
    #
    # The two remedies that turned out not to exist, measured 2026-12-07 with this cutter at the
    # shipped framing (`CARD_MINUTE` in that repository's `tools/capture-docs.mjs`):
    #   * A cheaper encode is not free. q80 -> q78 saves 4,698 B and costs a mean per-pixel
    #     difference of 4.4 of 765, crossing 8/765 on 15.4% of pixels (p99 25, max 87), and that
    #     lands on the fine label text and the contour lines -- which is what this card is made of.
    #   * A quieter minute does not exist. The fuel-class boundaries cost 6.9 KB (42,060 without
    #     them) and the day is not cheap with nothing alight either, seconds from 09:00: 49,262
    #     with nothing lit, 49,282 at 11:30, 50,130 at 12:00, 50,930 at 12:30 (the committed card
    #     then). A tighter framing was priced before and costs more still, because zoom is a byte
    #     term. The priced-clearance labels have since moved that card 50,930 -> 52,508.
    #
    # So either the cap moves, or a 581 px card on somebody else's front page decides what the
    # project's own screenshot may contain, which puts the tail on the dog. Worth saying plainly
    # what the bytes buy here, because it is not readability: viewed at the size this card renders
    # -- 490 px in the desktop grid, 350 px on a phone -- the place labels are texture, not text.
    # The budget protects the project's own frame from being tuned for somebody else's front page.
    #
    # Fleet at this write, 2026-12-14, after the crop stopped magnifying: the nineteen cards are
    # 488,244 B -- 650,992 base64 chars inside an 812,183 B page. Priced at 40,000 each they would
    # be 374 KB cheaper and would not show what each project composed. Dearest: resonance-engine
    # 60,864 (a whole spectrogram), hoar 50,858 and breakline 50,362. Re-check the fleet the next
    # time a card crosses 40 KB.
    #
    # Showing a project its own frame was not only cheaper than magnifying a patch of it, on the
    # one card re-cut since: flux-pond went 20,544 -> 15,320 B when it stopped being a 1024 px
    # golden blown up to 1162 and became a card painted at 2:1 (`tools/capture-card.mjs` there).
    # Upscaling buys no detail and costs bits.
    if size > 64_000:
        msg = (
            f"{repo}: thumbnail is {size:,} bytes, over the 64,000 budget. "
            f"Source was {source} at {image_path.stat().st_size:,} bytes. "
            "Either the source is enormous or the encoder settings are wrong."
        )
        raise SystemExit(msg)
    return f"{repo}: {source} -> {target.name} {size:,} B at {rgb.width}x{rgb.height} ({note})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repos",
        type=pathlib.Path,
        required=True,
        help="directory containing the project checkouts",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=pathlib.Path("thumbs"),
        help="where to write the .webp thumbnails",
    )
    args = parser.parse_args()

    # Import here so --help works without Pillow.
    import generate

    args.out.mkdir(parents=True, exist_ok=True)
    for repo in generate.REPOS:
        readme = args.repos / repo / "README.md"
        if not readme.is_file():
            msg = f"{repo}: expected README.md at {readme}"
            raise FileNotFoundError(msg)
        print(f"  {make_one(args.repos, repo, args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
