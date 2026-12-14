# thaumapolis.github.io

Source of the organisation front page at **<https://thaumapolis.github.io/>**.

An organisation's root Pages site publishes from a repository named exactly `<org>.github.io` — here `thaumapolis.github.io`. This repo was created as `.github` instead, on the mistaken belief that the name also selects the front page. It does not: `.github` is the special repository for community health content, and as a Pages source it publishes to `thaumapolis.github.io/.github/` — a project site, not the root. Renaming the repository moved it to the root; no workflow or generator change was needed. The forfeit is the `.github` role, since the two names are mutually exclusive.

What gets published is generated, so this repo holds a generator rather than a gallery: **no project description or URL is written down here**, and the only pictures are cut from screenshots each project nominates for itself.

## What the page is

A list of the organisation's projects ordered by the first commit each one has, **newest first**, so the thing worked on most recently is the thing a visitor sees first. Each card carries the date range its commits span, its commit count, and a link to open it. Above the grid, a contents bar names every project with its kind, so the page can be navigated and summarised without scrolling it — the card list now runs to several viewports on a desktop and many more on a phone, and until 2026-11-12 no link on the page went anywhere on it. The kind prefixes are dropped below 640px, where they duplicated the card label instead of summarising the set.

Beside the opening words sit the **two most recent frames**, each a link to its own project. Before them the first screen of the front page was a lede on the left and nothing on the right, and the first picture on the page sat 606 px down a 900 px window: a visitor read the introduction, the tally and the contents bar before being shown anything the organisation has made. The tiles are cut from the same committed thumbnails the cards use, so a project still nominates exactly one picture, and they carry no date or commit count because those are the facts the pixel goldens pin (see [Checking it](#checking-it)) — a caption with a number in it would break a baseline on an unrelated commit, which teaches someone to re-accept a baseline without looking at it. Two rather than one, because one showed the newest frame twice on one screen; two rather than three, because three made the column taller than the copy beside it and pushed the first card down, which is the opposite of what a first picture is for.

Each card shows the project's own screenshot where it has one, and a generated SVG motif where it does not. The motif is drawn in the project's colour from what the project is — a waterline for the pond, pipes for the organ, a ridge for the tower — so a card with no screenshot still reads as a thing rather than an empty box. One card of the twenty uses a motif today: termbrot, a terminal renderer that publishes no image and has no frame that would mean anything on a wall.

A screenshot is a freeze of something that moves, so the choice matters, and it is not this repo's to make. See [Card images](#card-images).

## How it works

`tools/generate.py` reads each project's own README and derives its title, description and preview link from it, then emits `index.html`. `--repos` points at a directory of checkouts; `--out` says where the page goes. `--skip-preview-checks` is for offline development and prints a warning, because a page built with it may advertise a dead link.

Deriving rather than hand-writing is about drift. A hand-kept index restates facts that live in other repositories, and this workspace has already spent a session chasing an organisation name copied into a README, a test and a shell script. Here there is one copy of each fact: the project's README. Edit that and the front page follows at the next build.

The build **fails loudly** rather than publishing something plausible with a hole in it: a missing project, a README with no title or descriptive paragraph, an advertised preview link that stops serving HTML, a shallow clone, or an embedded font that is not a font.

### The offline claim is demonstrated, not asserted

The lede says every project is "one file that asks for nothing else — no build, no network, no storage". `tools/offline-proof.mjs` makes that an observation: each artifact that advertises a preview is loaded in a `sandbox="allow-scripts"` frame with every non-routed request aborted, and must paint a canvas, produce DOM, and report **zero** external request attempts. Which projects are covered is read from the READMEs by the same `_PREVIEW_RE` the generator uses, so the list cannot drift from what the page actually links to.

The proof runs in **both Firefox and Chromium on every pass**, which is two engines' worth of work for one claim, and the reason is a difference between the engines rather than a hedge. An engine can be unable to host an artifact without the artifact being broken: the toolchain's Firefox has no WebGL2 at all — `getContext('webgl2')` returns null, and stays null with `webgl.enable-webgl2`, `webgl.force-enabled` and `gfx.webrender.all` forced on (measured 2026-12-12) — so cloudbase not painting there says something about that Firefox build and nothing about the game. A project declares what it needs from an engine in its own README, as `<!-- Requires: webgl2 -->`, and the rule that buys is both halves of one sentence: **an artifact must pass in every engine that can host it, and at least one engine must be able to host it.** Taking the union instead — pass somewhere, ship it — would let a regression in one engine hide behind the other, which is the failure mode this whole file is written against. The combined verdict lands in `.tmp/offline-proof.json`, which the CI step prints.

The hard part was not the assertion, it was making the test capable of failing. Three things had to be true at once — the inline script must run, the frame must deny storage, and the harness must distinguish a loaded artifact from a silent one — and the first two arrangements got each of those wrong in a way that still reported success:

- `page.setContent` leaves the parent on an opaque `null` origin where storage is denied **for every frame regardless of the sandbox**, so a "hostile" control there proves nothing. Both parent and artifact are therefore served from a routed `http:` origin.
- A frame holding both `srcdoc` and `src` keeps `srcdoc` authoritative and fetches nothing from `src`.
- An `http:` parent that sets `f.src` to a `file:` URL issues **no request at all** and reports no error, so all six projects read as "silent" with an empty explanation. This cost the most time, because it looked like the artifacts were broken.

Each frame now reports its own state over `postMessage` and **silence fails the run**, since "no page errors" is also what a frame that never executed the artifact looks like. Two controls gate the verdict: the sandboxed frame must deny Web Storage, and the same frame *without* the `sandbox` attribute must allow it — without the second, a denial is not attributable to the sandbox. Verified to go red for each reason it claims to: removing the `sandbox` attribute (control collapses), and dropping the self-report (all six fail as silent rather than passing).

One honest limit: the frame reports `indexedDB` as **accessible**, which matches what a `sandbox="allow-scripts"` frame really exposes. No artifact here touches it, but "no storage" means Web Storage and cookies, not literally every persistence API.

### Ordering

Order comes from each project's first commit, read from its clone. The GitHub API's `created_at` is not used: it is repo creation, not when the work started, and it disagrees with the first commit on several projects — enough to reorder the page, which it does to `nebulabrot`.

This makes full history load-bearing, so the workflow clones without `--depth`. A shallow clone reports one commit and one date, so every project looks a day old and the chronology silently becomes a tie — and the page still publishes, because nothing else notices. `tools/generate.py` therefore refuses to build against a shallow clone. Verified against real one-commit clones, which it rejects with a message naming the repos and the fix.

`ORDER` used to be a hand-maintained list that fixed the display order. It is now `REPOS`, which says only what must exist; position follows from the history.

### Fonts

The page embeds its own two faces as base64 WOFF2, generated from DejaVu Sans by a subsetter and committed as `faces/*.base64`.

This is not decoration. A `system-ui` stack resolves to whatever the visitor's machine provides, so the layout being designed is not the layout anyone sees; and this container ships one font, so an unembedded page renders differently locally, in CI and on a phone. `tools/generate.py` checks the characters the page can emit against the faces that are actually embedded, and says which glyph is missing — see the note in `tests/` about what that check does not cover.

## Checking it

`./check.sh --repos ..` runs lint, the card thumbnails, the build and the golden screenshots. It fetches every advertised preview URL as it goes, which is what makes it the command that answers "is the wall honest right now"; it needs outbound network and a site that has been deployed, so a first publish is checked by `pages.yml` instead (see [Adding a project](#adding-a-project)). Run it inside the pinned toolchain:

```console
$ nix develop --command ./check.sh --repos ..
```

Every phase runs or fails the build; a phase that cannot run is a red result, never a skip. Concretely verified to fail on: a missing baseline, a missing `PLAYWRIGHT_ENTRY`, a missing artifact, a shallow clone, and a visual change (measured 100% of pixels differing for a colour change, and card heights changing for a clipped control). The offline-claim phase is verified to fail when the `sandbox` attribute is removed and when a frame stops reporting.

The goldens exist because the generator's own assertions were not enough. Those all passed while the page was clipping buttons off the bottom of cards and stacking a layout written to be horizontal — only pixels catch that class. Each golden also asserts observable behaviour on the live page: no horizontal overflow, no card clipping its own controls, the embedded face actually in use, and that every project the page claims to list is present with a date range, a commit count and a card image that loaded.

Those content checks matter because the pixels alone are the wrong tool for facts. Commit counts and date ranges come from the projects' history, so a baseline goes stale the moment any project commits — the failure looks like a rendering regression and invites someone to re-accept a baseline that has stopped asserting anything. The page publishes a manifest of what it rendered; the suite reads it and verifies every claim against the project's own README, so a stale or lying manifest fails rather than being rubber-stamped. Verified to fail by mutation on: a dropped card, a blanked commit count, a corrupted embedded image, and a manifest that disagrees with a README.

Baselines live per engine (`tests/golden/firefox/`) with no cross-engine fallback. **Firefox is the only engine that launches in-sandbox**; Chromium renders only under an escalation and WebKit fails either way. Cross-engine baselines are therefore possible here, at the cost of one approval per session rather than never. `--update` rewrites baselines and prints them for review — nothing here should accept a baseline that nobody has looked at.

`tools/check-live-cards.py` asks one question from outside, as the last step of `pages.yml`: are the cards the world is looking at the cards that are committed? It fetches the deployed page and compares each card's inlined image byte for byte with `thumbs/<repo>.webp`. No local check can see that state — `check.sh` proves the committed page matches the committed thumbs, and `check.yml` proves those thumbs match what each project nominates — and a stale card is not a broken link, so nothing about a wall that stopped updating looks like a failure. Verified to go red two ways (`observed 2026-12-14`): pointed at a `thumbs/` in which flux-pond's card is replaced by another project's, it names the card and exits 1; and against a page holding no card ids it fails rather than reporting zero comparisons, because a Pages 404 is HTML too and "nothing to check" is not a verdict.

## Card images

A project nominates the picture its card shows with one inert line in its README:

```markdown
<!-- Front page image: docs/images/artifact.png -->
```

The path is relative to the project's own root. It is an HTML comment because the line has to be invisible to someone reading the README and still machine-readable here; `tools/generate.py` owns the pattern and `tools/make_thumbs.py` imports it, so there is one definition of the convention rather than two that can disagree.

The frame lies on a **matte** (`THUMB_MATTE` in `tools/generate.py`, the same colour the cutter paints behind a frame that is not 2:1) inside a hairline. That is not decoration: several nominated frames are dark instruments under a dark sky, and against a `#080c12` page the difference between a card and a black hole is whether the rectangle has an edge — `observed` 2026-12-05, Aurelia's card measured 13 of 255 against the page's 11, so its card read as an empty panel until the matte gave it a boundary. The pixels inside the frame are still shown as they are; nothing is brightened to sit on the theme.

The declared file must also be embedded in that README as a markdown image. That rule is the whole reason the cards can be trusted: the declaration then points at a picture the project already shows its own readers, rather than at any file in the tree. It replaced a heuristic that took the first image in the README, which failed twice in ways that only showed up after looking at the rendered page — it put a near-empty mid-bow frame on Aurelia's card, and it silently demoted Ridgeline, whose README links no images at all despite having committed golden frames. Choosing from the filesystem is a guess; a file the README shows is a statement.

Thumbnails are cut to the largest 2:1 view of the declared frame and written out at WebP q80 — at 1162 px, the device width of the widest panel (581 CSS px at device-pixel-ratio 2), or at the crop's own width when the frame is narrower — and committed to `thumbs/`. Composition is the project's decision and resolution is this file's: a card that wants a close-up declares a close-up. It used to be neither: `CROP_WIDTH` pinned the crop at 840 source px, so any source wider than that was shown as a patch magnified 1.38x, which is how the blur survived the raise of `ENCODE_WIDTH`. `observed 2026-12-14`, on seven of the nineteen cards: hoar kept 7% of its screenshot, and resonance-engine and keystone — each captured at exactly 2:1 by its own tooling so that nothing would be cut — were cut to 9% and 18%. They are committed rather than fetched at build time so the published page remains one file with no external requests, and so building it needs no imaging library. Regenerate deliberately:

```console
$ nix develop --command ./tools/make_thumbs.py --repos ..
```

A declared file that is missing, not embedded, absurdly large, or given as a URL fails the build. It does not fall back to the previous thumbnail, because a card quietly showing a stale frame is how an index starts lying. A crop narrower than 1162 px is written at its own width and named on the console rather than magnified to the constant, and the per-card size budget (64,000 B) is asserted rather than hoped for. **A project that redraws its declared figure makes this repository's card stale, and the failure shows up two steps later.** `observed 2026-12-05`: handpress re-cut `docs/thumb.jpg` on 2026-12-04, and the next `./check.sh` here rewrote `thumbs/handpress.webp` and then failed its own pixel goldens in one band (0.59-0.83% of pixels) sitting exactly over that card, because the thumb phase runs before the screenshots. That is the guard working, not a defect in the new picture: commit the rewritten card and the refreshed baselines as one change, and read the band before deciding the new card is the one you want. The band is the bounding box of the differing pixels, which locates it without a browser (`%@` in ImageMagick terms) and which the pinned shell computes with Pillow: `magick` is not installed there, `observed 2026-12-11`.

The framing override in `tools/make_thumbs.py` (`FRAMING`) exists for sources a centre crop reads badly on, and each entry carries its reason. It is deliberately not a smart crop: twelve of the nineteen projects ask for it, each with its reason in the table, and per-project judgement is less machinery and more honest than an algorithm that decides silently.

## Adding a project

Append its repository name to `REPOS` in `tools/generate.py`. That is the only edit: the workflow's clone loop is generated from the same list (`generate.py --print-repos`), so there is one definition of what the org publishes and a repo the script does not know about is never cloned. Until 2026-11-29 this page told readers to edit a second, hand-maintained list in `.github/workflows/pages.yml`; adding `keystone` is when the drift was noticed. Position on the page needs no edit — it comes from the project's own history.

A project needs a `# Title` line and a descriptive first paragraph in its README. A browser preview must be advertised as an `https://thaumapolis.github.io/<repo>/` URL, and is fetched to confirm it serves — after the deploy that creates the path, in the same run. That URL is not external hosting: `pages.yml` copies each cloned project's committed `index.html` to `site/<repo>/index.html` in the same deploy that publishes this page, so an advertised link and the repository's artifact are the same file, and the build's fetch hits the URL a visitor clicks. It costs freshness: an artifact is as current as the last deploy of this repository, and that deploy is not on a timer anyone controls — see [Deploying](#deploying). Projects without a browser artifact — the CLI tools — are listed with a Source link and no preview, which is stated rather than hidden.

**A new project's URL is created by the deploy that adds it, so the link check runs after the deploy, not before.** `pages.yml` generates the page with `--skip-preview-checks`, deploys, and then runs `generate.py --verify-previews-only`, which fetches every advertised URL and compares the bytes with the clone the deploy copied. Before a deploy the check cannot tell a dead link from a link this very deploy is about to create: adding `soapfilm` to `REPOS` failed the whole page's build with `preview URL did not load (HTTP Error 404)` on `/soapfilm/`, the path that build was there to publish, so nothing deployed and the URL could never appear — a guard that could only be satisfied by editing the list twice. `observed 2026-12-09`. Moving it costs nothing that was being checked and buys one thing that was not: the comparison is now against the site this run published, where a pre-deploy fetch could only ever report on the *previous* deploy. A green deploy therefore means the page a visitor lands on has no dead `Open it` link and no artifact older than the repository it came from.

**The site answers its own 404s.** `generate.py` writes `404.html` beside the front page — the same page with a notice above the masthead — and Pages serves it for any path the site does not have, including a project URL still waiting for the deploy above. Derived rather than authored, so its faces, palette and project list cannot disagree with the wall, and because being lost is the worst moment to be shown a different site. The three golden scenes assert the notice is the first thing in `<main>`, says *deploy* and *newest first*, links to `/` absolutely (a relative href resolves against the address that just failed), and still lists every card and every artifact; the front page is asserted not to carry the notice. `observed 2026-12-03`: before this, a reader who reached an unpublished `/handpress/` got GitHub's blank 404 with nothing to click.

To give a new project a colour and a motif, add entries to `ACCENTS` and `_KIND`; to give it a screenshot instead, add the `Front page image:` line described under [Card images](#card-images). An unlisted project still renders, with a neutral colour and a generic wave: a missing label degrades the page, it does not break the build.

Give it a one-word kind in `_KIND` as well — it appears on the card, in the contents bar, and selects the wording used when the project has no browser preview, so it is worth choosing from the project's own vocabulary rather than inventing a taxonomy (`stem` is a "Bench", not an "Instrument", because its README calls it a bench of stopped flue pipes).

**Each fetch prints one verdict per project, because "the link is broken" is three different claims.** Broken -- no response, or a body that is not HTML -- fails the build. Current prints `OK handpress: 225,829 B served, byte-identical to the 225,829 B artifact in the checkout`. Drift prints `STALE ... 192,374 B served against 225,829 B in the checkout, so the URL is live but not current`, and **does not fail**: it is the normal state between a project pushing and this repository next deploying, which is what `tools/publish.sh` exists to close. A gate that reddened daily would be ignored, and the line's value is the case that is *not* normal -- a deploy that ran and still did not copy one project, which is what the served-size mismatch behind the 404 report of 2026-12-03 turned out to be.

The three states are asserted offline in `tools/check-preview-verdict.py`, against a stubbed `urllib.request.urlopen`: a live test can only ever observe whatever the world happens to be serving, so the states that cannot be provoked on demand are the ones that need a stub. `observed 2026-12-05`: another report of a 404 at `/handpress/` was neither broken nor stale -- the served bytes hashed equal to the project's committed `index.html` -- and that is now readable in the deploy log rather than by a hand-run probe with a credential.

## Deploying

Two workflows, deliberately separate. `.github/workflows/pages.yml` publishes: it runs the generator and deploys. `.github/workflows/check.yml` verifies: it runs the whole of `check.sh`, including the browser phases, with `permissions: contents: read` so it cannot publish anything even if someone wanted it to. Its one exception is `--skip-link-checks`: a per-push check must not assert anything about the live site, because on the commit that adds a project the deploy that would create its path is still running.

The split exists because when the offline-claim phase was added to `check.sh`, it turned out to be running **nowhere that gates publication** — `pages.yml` calls `generate.py` directly, so a check in `check.sh` was green locally and absent from CI. Making the publishing workflow also run the browser suite would either slow every deploy down or invite making a check non-fatal so deploys keep working. Red in `check.yml` blocks nothing that is live; it says a claim on the page has stopped being true.

`pages.yml` builds and publishes to Pages: the front page at `/`, and every project's own `index.html` at `/<repo>/`. It runs on push, on `workflow_dispatch`, and on a two-hourly schedule, because the inputs live in other repositories: a project can change its README without touching this one, and the page should follow without anyone remembering.

**That schedule is not a bound, and any interval quoted here as a freshness promise is false.** `observed 2026-12-03`: the ten scheduled runs of `pages` from 22 Nov to 1 Dec started at 12:38Z, 14:55Z, 14:47Z, 14:29Z, 13:57Z, 13:56Z, 13:07Z, 13:28Z, 15:35Z and 22:45Z — none near the minute the cron then declared (`17 4 * * *`) — and no scheduled run started at all after 01 Dec 22:45Z, while push and `workflow_dispatch` runs kept succeeding. What that costs was visible at 07:47Z on 03 Dec: `/handpress/` was still serving the previous build (192,374 B against the 193,113 B committed), because the last deploy of this repository had finished ten hours earlier. So the true statement about `/<repo>/` is *as current as the last deploy by any trigger*, and publishing a build you just pushed is a step rather than a hope:

```
tools/publish.sh --repos .. handpress
```

**A dispatch that does not move this repository's `HEAD` does not change what is served.** `observed 2026-12-13`: `tools/publish.sh --repos .. cloudbase` at 20:23Z dispatched `pages.yml`, run 49159327134 went green, and the `github-pages` artifact it published -- downloaded afterwards with `gh run download` -- held cloudbase's new 104,579-byte `index.html`. `/cloudbase/` kept serving 99,562 bytes, the build deployed at 16:47Z, eight minutes later and still. The one thing that had not changed was the commit the deploy ran on: `pages_build_version` in the deployment payload was `81dda906...`, this repository's own `HEAD`, which Pages had already served at 16:47Z. Then, minutes later, `main` moved by one commit (`f1f7059`) and the same URL served `befd2d255a9b5d3b` -- byte-identical to cloudbase's committed `index.html` -- with no change to the project at all. One variable, both directions: Pages will not switch content for a build version it has already served, so **publishing a project's artifact needs a commit here**, and `publish.sh` now says so instead of reporting a bare digest mismatch. *Trigger: a green deploy whose downloaded artifact is correct and whose URL is not.*

`observed 2026-12-03`: a bare dispatch took 34 s (`07:55:22Z -> 07:55:56Z`, success), and afterwards `curl -s https://thaumapolis.github.io/handpress/ | sha256sum` equalled the digest of the committed `index.html`. Run it whenever a project's artifact changes. The two-hourly cron stays because it is the only unattended path and costs about 40 s of a read-only build, but it is best-effort: GitHub decides when, and whether.

**That step is a script, not a sentence, because the sentence got skipped.** With the dispatch documented in this README, `handpress` shipped twice without it, and a reader met the 404 page minutes after the project's own build went green. `tools/publish.sh --repos DIR <repo>…` therefore refuses to start unless each named project's `HEAD` is the tip of its remote's default branch — the remote, not the working copy, is what the deploy clones — then dispatches, watches the run its own dispatch created rather than whatever `gh run list` puts on top (a scheduled run can land in between), and finishes by comparing the digest served at `/<repo>/` with the committed `index.html`. Green means the URL a visitor clicks *is* the artifact, which a green workflow does not establish on its own. It needs a credential and outbound network, so it is deliberately outside `check.sh` and the pinned dev shell: the reproducibility environment has neither, on purpose. `observed 2026-12-03`: publish run 47117777030 answered `OK https://thaumapolis.github.io/handpress/ cb760cb577920403 (200)`.

Credentials come from GitHub's own per-run `GITHUB_TOKEN`, scoped to `contents: read`, `pages: write`, `id-token: write` — the minimum `actions/deploy-pages` needs. No personal access token is read, stored or logged by anything in this repository.

## Verified, and what is not

- Built and rendered locally at 1280x900, 390x844 and 844x390; viewed in all three. Desktop, portrait and landscape baselines are committed.
- Chronology verified against real git history for all eight projects, including the `nebulabrot` case where the API would have ordered it wrong.
- Preview link fetching, and therefore the whole CI-only path, cannot run in this container: it has no DNS. It has only ever been exercised by CI.
- The glyph-coverage assertion is skipped when `fonttools` is unavailable, which includes the CI runner. Only CI would notice a regression in what CI itself builds; the always-on check is that each embedded face is genuine WOFF2.
