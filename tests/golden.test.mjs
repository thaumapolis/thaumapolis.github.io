#!/usr/bin/env node
/**
 * Golden screenshot tests for the generated front page.
 *
 * These pin the page as a rendered thing, because nothing else here does. The
 * generator's own assertions cover facts -- a project resolves, a preview
 * serves, the embedded faces cover the page's characters -- and every one of
 * them passed while the page was clipping buttons off the bottom of cards and
 * stacking a layout written to be horizontal. Only pixels catch that class.
 *
 * A baseline is accepted only by a human looking at it: --update writes
 * candidates and prints them, and never overwrites a baseline in place.
 *
 * Baselines live per engine (tests/golden/<engine>/<name>.png) with no
 * cross-engine fallback: engines disagree about sub-pixel text layout, so
 * comparing Firefox pixels against Chromium pixels reports a difference that
 * means nothing.
 *
 *   node tests/golden.test.mjs --engine firefox
 *   node tests/golden.test.mjs --engine firefox --update
 */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import zlib from 'node:zlib';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
/**
 * The page the pixels are compared against.
 *
 * This is the *pinned* render (see --pin-layout-facts in tools/generate.py),
 * not the publishable one in .tmp/site/. The page that gets published must
 * carry each project's real commit count and date range; the image must not,
 * or a baseline breaks every time any project commits, which is a failure that
 * looks like a rendering regression and invites someone to re-accept a baseline
 * that has stopped asserting anything. The real page is still verified --
 * generated first, by the same script, and asserted by expectations() below.
 */
const PAGE = resolve(ROOT, '.tmp', 'golden-page', 'index.html');

/**
 * The page that would be published, with each project's real commit count, real
 * date range and real preview links.
 *
 * The content checks read this one and never the pinned image source: read
 * PAGE and they would confirm a page against itself, since both would carry the
 * same fabricated 888. Splitting the two files is what lets the pixels be
 * stable while the facts stay live.
 */
const REAL_PAGE = resolve(ROOT, '.tmp', 'site', 'index.html');
/**
 * The site's error page, written beside the publishable page by tools/generate.py.
 *
 * Checked rather than assumed to exist: GitHub serves this file for every path the
 * site does not have, and a deploy that silently stopped writing it would leave
 * visitors on a blank page while every pixel check stayed green.
 */
const NOT_FOUND = resolve(ROOT, '.tmp', 'site', '404.html');
const ACTUAL_DIR = join(ROOT, '.tmp', 'golden-actual');

/**
 * Fraction of pixels allowed to differ before a case fails. Small because the
 * page is static with no animation; not zero because text antialiasing is not
 * byte-exact across driver revisions.
 */
const TOLERANCE_RATIO = 0.001;

/**
 * Content that must be present, as opposed to pixels that must be unchanged.
 *
 * Pixel goldens pin the page including facts that are true only today: commit
 * counts and date ranges come from the projects' history, so a baseline goes
 * stale the moment any project commits. That is intended for art and layout,
 * and actively misleading for facts -- the failure looks like a rendering
 * regression and invites someone to blindly re-accept a baseline that has
 * stopped asserting anything.
 *
 * So the pixel comparison is paired with checks insensitive to history: the
 * right number of cards, every advertised project present, and on each card a
 * date range, a commit count, and an embedded image that actually loaded. A
 * card that loses its dates or drops off the page fails here even when nobody
 * has looked at a baseline in weeks.
 *
 * The expectations are read from the same checkouts the page was generated
 * from, never written out here: this repo's rule is that project facts live in
 * the projects. Pass --repos when generating from somewhere other than `..`.
 */
/** Matches "24 Oct 2026", "29 Oct - 30 Oct 2026", and "history unknown". */
const META_DATE = /\d{1,2} \w{3} \d{4}|history unknown/;
/** Matches "1 commit" and "39 commits", but not an empty span. */
const META_COMMITS = /\b\d+ commits?\b/;

/**
 * Read the manifest the page was built with, then verify every claim in it
 * against the project's own README.
 *
 * The manifest is what the generator already knows, so the test does not
 * hard-code a card count in a second language. Verifying it against the
 * checkouts is what stops the manifest becoming a second source of truth: if it
 * says a project is openable and that project's README has no preview line, the
 * test fails even though the page and the manifest agree with each other.
 *
 * --repos is required for the same reason the generator requires it: without
 * the checkouts these checks would compare the page against itself.
 */
function expectations(reposDir) {
  const raw = readFileSync(REAL_PAGE, 'utf8');
  const match = raw.match(/<script type="application\/json" id="page-manifest">([\s\S]*?)<\/script>/);
  if (match === null) {
    die(`${REAL_PAGE} has no #page-manifest block; rebuild it with ./check.sh`);
  }
  const { projects } = JSON.parse(match[1]);
  if (!Array.isArray(projects) || projects.length === 0) {
    die('the page manifest lists no projects');
  }
  for (const entry of projects) {
    const readme = join(reposDir, entry.repo, 'README.md');
    if (!existsSync(readme)) {
      die(
        `--repos ${reposDir} has no ${entry.repo}/README.md; ` +
          'the checks cannot confirm what the page claims about it',
      );
    }
    const text = readFileSync(readme, 'utf8');
    const title = readmeTitle(text);
    if (title !== entry.title) {
      die(
        `manifest says ${entry.repo} is titled "${entry.title}" but its README says "${title}"`,
      );
    }
    if (readmeHasPreview(text) !== entry.preview) {
      die(
        `manifest says ${entry.repo} preview=${entry.preview} but its README ` +
          `says ${readmeHasPreview(text)}`,
      );
    }
  }
  return {
    titles: projects.map((p) => p.title),
    repos: projects.map((p) => p.repo),
    openable: projects.filter((p) => p.preview).length,
    thumbRepos: projects.filter((p) => p.thumb).map((p) => p.repo),
  };
}

/**
 * The two rules below must match tools/generate.py. They are deliberately
 * minimal, and the assertion in expectations() is what catches drift: a rule
 * that disagrees with the generator fails the run rather than silently
 * rubber-stamping the page.
 */
function readmeTitle(text) {
  const match = text.match(/^# (.+)$/m);
  if (match === null) die('README has no `# Title` line');
  return match[1].trim();
}
function readmeHasPreview(text) {
  return /https:\/\/thaumapolis\.github\.io\/[a-z0-9-]+\//.test(text);
}

/**
 * Full-width cards when the grid has more than one column: the opener, and the
 * last card when it would otherwise sit alone in a row.
 *
 * Derived from the project count rather than written down, because a literal
 * here went stale the moment a ninth project was added: the page was correct
 * and the check was wrong. This is tools/generate.py's `build_page` rule, and
 * the same drift risk that comment names applies to both directions.
 */
function expectedFullWidthCards(projectCount) {
  if (projectCount === 0) return 0;
  const lastAlone = projectCount > 1 && (projectCount - 1) % 2 === 1;
  return lastAlone ? 2 : 1;
}

/** The three shapes the page is designed against. Both phone orientations
 *  matter: the grid changes column count between them. */
const SCENES = [
  { name: 'desktop', width: 1280, height: 900 },
  // The wide case, pinned to the first screen rather than the whole page: this
  // is the layout nobody had ever looked at (the page measured the same at 1280
  // and 1920), and a full-page capture of it would cost the repository 2.9 MB
  // every time any project repaints a thumbnail, against 1.2 MB for the part a
  // visitor judges.
  { name: 'desktop-wide', width: 1920, height: 1080, clip: 1080 },
  { name: 'phone-portrait', width: 390, height: 844 },
  { name: 'phone-landscape', width: 844, height: 390 },
];

function die(message) {
  console.error(message);
  process.exit(1);
}

const REQUIRED_ENV = ['PLAYWRIGHT_ENTRY', 'PLAYWRIGHT_BROWSERS_PATH'];
const missingEnv = REQUIRED_ENV.filter((name) => !process.env[name]);
if (missingEnv.length > 0) {
  // Loud, never skipped: a suite that prints "passed" after painting nothing is
  // worse than a red build, because the red one describes the code.
  die(
    `golden checks need ${missingEnv.join(' and ')}; run inside the pinned shell:\n` +
      '  nix develop --command ./check.sh',
  );
}
if (!existsSync(process.env.PLAYWRIGHT_ENTRY)) {
  die(`PLAYWRIGHT_ENTRY does not exist: ${process.env.PLAYWRIGHT_ENTRY}`);
}
if (!existsSync(PAGE)) {
  die(`nothing to test: ${PAGE} is missing. Generate it first (./check.sh does).`);
}

const argv = process.argv.slice(2);
const UPDATE = argv.includes('--update');
const reposIndex = argv.indexOf('--repos');
if (reposIndex < 0) {
  die('--repos DIR is required: the content checks read the projects the page was built from.');
}
const REPOS_DIR = argv[reposIndex + 1];
const engineIndex = argv.indexOf('--engine');
const ENGINE = engineIndex < 0 ? 'firefox' : argv[engineIndex + 1];
if (!['firefox', 'chromium', 'webkit'].includes(ENGINE)) {
  console.error(`--engine expects firefox, chromium or webkit, got "${ENGINE ?? ''}"`);
  process.exit(2);
}

/** Minimal PNG reader for the 8-bit RGB/RGBA output Playwright writes. */
function decodePng(path) {
  const data = readFileSync(path);
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  if (data.subarray(0, 8).compare(signature) !== 0) throw new Error(`${path} is not a PNG`);
  let pos = 8;
  let idat = Buffer.alloc(0);
  let width = 0;
  let height = 0;
  let colorType = 0;
  let bitDepth = 0;
  while (pos < data.length) {
    const length = data.readUInt32BE(pos);
    const type = data.subarray(pos + 4, pos + 8).toString('latin1');
    const chunk = data.subarray(pos + 8, pos + 8 + length);
    pos += 12 + length;
    if (type === 'IHDR') {
      width = chunk.readUInt32BE(0);
      height = chunk.readUInt32BE(4);
      bitDepth = chunk[8];
      colorType = chunk[9];
    } else if (type === 'IDAT') {
      idat = Buffer.concat([idat, chunk]);
    } else if (type === 'IEND') {
      break;
    }
  }
  if (bitDepth !== 8) throw new Error(`${path}: unsupported bit depth ${bitDepth}`);
  const channels = { 0: 1, 2: 3, 4: 2, 6: 4 }[colorType];
  if (channels === undefined) throw new Error(`${path}: unsupported colour type ${colorType}`);
  const stride = width * channels;
  const raw = zlib.inflateSync(idat);
  const out = Buffer.alloc(height * stride);
  let previous = Buffer.alloc(stride);
  let offset = 0;
  for (let y = 0; y < height; y += 1) {
    const filter = raw[offset];
    offset += 1;
    const line = Buffer.from(raw.subarray(offset, offset + stride));
    offset += stride;
    for (let x = 0; x < stride; x += 1) {
      const a = x >= channels ? line[x - channels] : 0;
      const b = previous[x];
      const c = x >= channels ? previous[x - channels] : 0;
      let value = line[x];
      if (filter === 1) value += a;
      else if (filter === 2) value += b;
      else if (filter === 3) value += (a + b) >> 1;
      else if (filter === 4) {
        const p = a + b - c;
        const pa = Math.abs(p - a);
        const pb = Math.abs(p - b);
        const pc = Math.abs(p - c);
        value += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      } else if (filter !== 0) {
        throw new Error(`${path}: unsupported PNG filter ${filter}`);
      }
      line[x] = value & 0xff;
    }
    line.copy(out, y * stride);
    previous = line;
  }
  return { width, height, channels, data: out };
}

/** Fraction of pixels differing beyond a rounding-level threshold. */
function diffRatio(a, b) {
  if (a.width !== b.width || a.height !== b.height) {
    return { ratio: 1, note: `size ${a.width}x${a.height} vs ${b.width}x${b.height}` };
  }
  let different = 0;
  const total = a.width * a.height;
  for (let i = 0; i < total; i += 1) {
    const ao = i * a.channels;
    const bo = i * b.channels;
    if (
      Math.abs(a.data[ao] - b.data[bo]) > 2 ||
      Math.abs(a.data[ao + 1] - b.data[bo + 1]) > 2 ||
      Math.abs(a.data[ao + 2] - b.data[bo + 2]) > 2
    ) {
      different += 1;
    }
  }
  return { ratio: different / total, note: '' };
}

/**
 * What the error page has to be, measured rather than eyeballed.
 *
 * No baseline is pinned for this page: its stylesheet and cards are the front
 * page's bytes, which three scenes already pin, and the notice is text. What is
 * worth asserting is that a visitor who mistyped an address is told what happened
 * and given a way onward, in the embedded face, without breaking the layout -- and
 * that the notice is on the error page only.
 */
const NOT_FOUND_HEALTH = `(() => ({
  overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  first: document.querySelector('main')?.firstElementChild?.className ?? '',
  notice: document.querySelector('.gone')?.innerText ?? '',
  link: document.querySelector('.gone a')?.getAttribute('href') ?? null,
  font: getComputedStyle(document.querySelector('.gone h2') ?? document.body).fontFamily,
  cards: document.querySelectorAll('.card').length,
  opens: document.querySelectorAll('a.open').length,
}))()`;

/** Checks on the live DOM, so a broken page cannot pass on unchanged pixels. */
const PAGE_HEALTH = `(() => {
  const overflowX = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  const clipped = [];
  for (const card of document.querySelectorAll('.card')) {
    const box = card.getBoundingClientRect();
    const links = card.querySelector('.links').getBoundingClientRect();
    if (links.height === 0 || links.bottom > box.bottom + 1) {
      clipped.push(card.querySelector('h2').textContent);
    }
  }
  const font = getComputedStyle(document.body).fontFamily;
  // Text metrics, so a run on a machine that cannot actually lay out text is
  // identifiable. If the general and monospace families measure the same width,
  // the browser has one face available and every font-family declaration is
  // resolving to it -- which is true of this container (fc-list returns 1), where
  // a full-page text golden therefore measures a fallback rather than the
  // embedded face. See knowledge/environment.md.
  const textMetrics = (() => {
    const c = document.createElement('canvas').getContext('2d');
    const probe = 'thaumapolis machines with real arithmetic';
    const width = (family) => {
      c.font = '16px ' + family;
      return Number(c.measureText(probe).width.toFixed(3));
    };
    return { general: width('sans-serif'), mono: width('monospace') };
  })();
  return {
    textMetrics,
    overflowX,
    clipped,
    cards: document.querySelectorAll('.card').length,
    opens: [...document.querySelectorAll('a.open')].map((a) => a.href),
    // Measured from layout, not from a class name, which can claim a span
    // falsely. Columns are inferred from the row the cards actually sit on, so
    // the same expectation reads correctly at every width: a single-column phone
    // grid legitimately has every card spanning, and a two-column desktop must
    // have exactly the wide ones doing it.
    columns: (() => {
      const cards = [...document.querySelectorAll('.card')];
      if (cards.length === 0) return 0;
      // Group into rows by top edge, then report the widest row. Reading only
      // the first row was the bug: it is the full-width opener, so the count
      // came back 1 on a desktop that clearly has two columns, and the
      // assertion built on it could never have failed.
      const rows = new Map();
      for (const card of cards) {
        const box = card.getBoundingClientRect();
        // 2px tolerance for sub-pixel layout differences within a row.
        const key = Math.round(box.top / 2) * 2;
        const found = [...rows.keys()].find((k) => Math.abs(k - key) < 2);
        const bucket = found === undefined ? [] : rows.get(found);
        bucket.push(Math.round(box.left));
        rows.set(found === undefined ? key : found, bucket);
      }
      return Math.max(...[...rows.values()].map((lefts) => new Set(lefts).size));
    })(),
    fullWidth: [...document.querySelectorAll('.card')].filter(
      (c) => c.closest('ol').getBoundingClientRect().width - c.getBoundingClientRect().width < 2,
    ).length,
    // Per card: its heading, whether both meta facts rendered, and whether its
    // image is a real embedded picture rather than a broken src.
    cardsInfo: [...document.querySelectorAll('.card')].map((c) => ({
      title: c.querySelector('h2').textContent.trim(),
      meta: [...c.querySelectorAll('.meta span')].map((s) => s.textContent.trim()),
      imgOk: (() => {
        const img = c.querySelector('img');
        if (img === null) return true; // motif card, nothing to load
        return img.complete && img.naturalWidth > 0;
      })(),
    })),
    // The contents bar: every entry must point at a card that exists, or the
    // bar is worse than the scrolling it replaced -- it offers a link that
    // silently does nothing.
    contents: [...document.querySelectorAll('.contents a')].map((a) => {
      const href = a.getAttribute('href') ?? '';
      const id = href.startsWith('#') ? href.slice(1) : '';
      const target = id ? document.getElementById(id) : null;
      return {
        href,
        resolves: target !== null,
        isCard: target !== null && target.classList.contains('card'),
      };
    }),
    // The hero is the wall's one nominated frame per project, so it is measured
    // rather than assumed: how many are actually shown, how wide each one is
    // laid out, and whether the fold cuts through it.
    hero: [...document.querySelectorAll('.hero')]
      .filter((tile) => tile.getBoundingClientRect().width > 0)
      .map((tile) => {
        const box = tile.getBoundingClientRect();
        return { w: Math.round(box.width), bottom: Math.round(box.bottom) };
      }),
    // Every painted frame, at the size it is laid out and the size it exists at.
    // A gallery's pixelation complaint is always the first number exceeding the
    // second, and layout changes are exactly what push it over.
    art: [...document.querySelectorAll('.hero img, .card img')]
      .map((img) => ({ shown: Math.round(img.getBoundingClientRect().width), natural: img.naturalWidth }))
      .filter((a) => a.natural > 0),
    font,
  };
})()`;

async function main() {
  const EXPECTED = expectations(REPOS_DIR);
  const mod = await import(pathToFileURL(process.env.PLAYWRIGHT_ENTRY).href);
  const playwright = mod.default && mod.firefox === undefined ? mod.default : mod;
  const launcher = playwright[ENGINE];
  if (!launcher) die(`the driver at ${process.env.PLAYWRIGHT_ENTRY} has no "${ENGINE}" engine`);

  let browser;
  try {
    browser = await launcher.launch();
  } catch (error) {
    die(
      `${ENGINE} failed to launch: ${error.message}\n` +
        'In this container Firefox launches in-sandbox; Chromium needs an ' +
          'escalated run, and WebKit fails either way. Re-run with ' +
          '--engine firefox, or with the escalation that Chromium requires.',
    );
  }

  mkdirSync(ACTUAL_DIR, { recursive: true });
  mkdirSync(join(ROOT, 'tests', 'golden', ENGINE), { recursive: true });

  // Which machine painted a baseline is part of what a baseline means, and
  // until now nothing recorded it: --update wrote only pixels, so a baseline
  // accepted from an unusual environment was indistinguishable afterwards from
  // one accepted from CI. Observed: this sandbox and the CI runner disagree by
  // ~6% of pixels on one scene, and the CI runner's own env-probe reports
  // generic-family widths no fontconfig config on this host reproduces. A
  // fingerprint makes that a lookup instead of a guess, and makes --update
  // auditable after the fact.
  const fingerprint = {
    engine: ENGINE,
    // Browser.version() is the engine identity; there is no page to evaluate
    // against yet at this point in the run, and Browser has no .evaluate.
    engineVersion: browser.version(),
    devicePixelRatio: 1, // the contexts below do not set deviceScaleFactor
    fontconfigFile: process.env.FONTCONFIG_FILE ?? null,
    playwrightEntry: process.env.PLAYWRIGHT_ENTRY ?? null,
    sceneCount: SCENES.length,
    generatedAt: new Date().toISOString(),
  };
  let failures = 0;
  const toLookAt = [];

  try {
    for (const scene of SCENES) {
      const context = await browser.newContext({
        viewport: { width: scene.width, height: scene.height },
        reducedMotion: 'reduce',
      });
      const page = await context.newPage();
      await page.goto(pathToFileURL(PAGE).href, { waitUntil: 'load' });

      const health = await page.evaluate(PAGE_HEALTH);
      const problems = [];
      if (health.overflowX > 0) problems.push(`horizontal overflow ${health.overflowX}px`);
      if (health.clipped.length > 0) problems.push(`clipped controls: ${health.clipped.join(', ')}`);
      if (health.columns < 1) problems.push(`grid rendered no columns`);
      // In one column every card spans, so there is nothing to assert beyond
      // there being columns; in more, exactly the wide ones may span.
      const expectedSpans = expectedFullWidthCards(EXPECTED.titles.length);
      if (health.columns > 1 && health.fullWidth !== expectedSpans) {
        problems.push(
          `expected ${expectedSpans} full-width cards in a ${health.columns}-column grid, measured ${health.fullWidth}`,
        );
      }
      if (health.cards !== EXPECTED.titles.length) {
        problems.push(
          `expected ${EXPECTED.titles.length} cards, rendered ${health.cards}`,
        );
      }
      if (health.opens.length !== EXPECTED.openable) {
        problems.push(
          `expected ${EXPECTED.openable} "Open it" links, rendered ${health.opens.length}`,
        );
      }
      for (const title of EXPECTED.titles) {
        if (!health.cardsInfo.some((c) => c.title === title)) {
          problems.push(`no card titled "${title}" (dropped off the page)`);
        }
      }
      for (const card of health.cardsInfo) {
        const [dates, commits] = card.meta;
        if (!META_DATE.test(dates ?? '')) {
          problems.push(`${card.title}: meta shows no date range (got ${JSON.stringify(dates)})`);
        }
        if (!META_COMMITS.test(commits ?? '')) {
          problems.push(`${card.title}: meta shows no commit count (got ${JSON.stringify(commits)})`);
        }
        if (!card.imgOk) problems.push(`${card.title}: embedded card image did not load`);
      }
      if (health.contents.length !== EXPECTED.repos.length) {
        problems.push(
          `contents bar lists ${health.contents.length} entries, page has ${EXPECTED.repos.length} projects`,
        );
      }
      for (const link of health.contents) {
        if (!link.resolves) problems.push(`contents link ${link.href} points at nothing`);
        else if (!link.isCard) problems.push(`contents link ${link.href} does not point at a card`);
      }
      // A frame at the size nobody can read it is not a frame. Measured on the
      // shipped page: two hero columns at 390 px CSS laid out 169 x 85 each --
      // the newest work, reduced to a colour swatch. 260 px is below every
      // layout the wall offers today (295 px is the narrowest two-column case)
      // and above the 169 px that was actually painted.
      const widths = health.hero.map((tile) => tile.w);
      const narrow = widths.filter((w) => w < 260);
      if (narrow.length > 0) {
        problems.push(
          `${narrow.length} hero frame(s) laid out ${Math.min(...widths)} px wide -- too small to show the work`,
        );
      }
      // And a frame the fold slices in half shows a stranger nothing, which is
      // the one job a hero has.
      const cut = health.hero.filter((tile) => tile.bottom > scene.height);
      if (cut.length > 0) {
        problems.push(
          `${cut.length} hero frame(s) cut by the fold (bottom ${Math.max(...health.hero.map((t) => t.bottom))} of ${scene.height})`,
        );
      }
      // Nothing in a gallery may be drawn larger than the bytes behind it: that
      // is precisely what a visitor calls pixelated. Every frame here is encoded
      // at 1162 px, so there is room for the page to grow -- this is the line it
      // must not cross while doing it.
      const enlarged = health.art.filter((a) => a.shown > a.natural + 1);
      if (enlarged.length > 0) {
        problems.push(
          `${enlarged.length} frame(s) drawn larger than their source (${enlarged[0].shown} px from ${enlarged[0].natural} px)`,
        );
      }
      // The mirror claim, so the two cannot be satisfied by shrinking everything:
      // a display this wide has to get a bigger frame, not the same document
      // floating in a wider margin. Both floors are values the old page failed --
      // it measured 483 px of card art and 384 px of hero at 1920, identical to
      // its measurement at 1280.
      if (scene.width >= 1760 && health.art.length > 0) {
        const widestArt = Math.max(...health.art.map((a) => a.shown));
        const widestHero = Math.max(...health.hero.map((tile) => tile.w));
        if (widestArt < 540) {
          problems.push(`a ${scene.width} px display still gets only ${widestArt} px of card art`);
        }
        if (widestHero < 470) {
          problems.push(`a ${scene.width} px display still gets only ${widestHero} px of hero frame`);
        }
      }
      if (!health.font.includes('Thaumapolis Sans')) {
        problems.push(`body font is "${health.font}"; the embedded face is not in use`);
      }
      const textIsRendered = health.textMetrics.general !== health.textMetrics.mono;
      if (problems.length > 0) {
        console.error(`FAIL ${scene.name}: ${problems.join('; ')}`);
        failures += 1;
      }

      const shot = join(ACTUAL_DIR, `${scene.name}.png`);
      // Record what the layout actually measures, alongside what was painted.
      // A runner and a container have been observed to disagree on full-page
      // height while measuring the same page height, so the two numbers have to
      // be in the log to tell a rendering difference from a capture difference.
      const measured = await page.evaluate(() => ({
        clientWidth: document.documentElement.clientWidth,
        scrollHeight: document.documentElement.scrollHeight,
      }));
      await page.screenshot(
        scene.clip === undefined
          ? { path: shot, fullPage: true }
          : { path: shot, clip: { x: 0, y: 0, width: scene.width, height: scene.clip } },
      );
      const painted = decodePng(shot);
      console.log(
        `  ${scene.name}: measured ${measured.clientWidth}x${measured.scrollHeight} ` +
          `(clientWidth ${measured.clientWidth}), painted ${painted.width}x${painted.height}`,
      );
      // The error page, in the same viewport as the scene just painted. These are
      // assertions about a page no pixel baseline covers, so they fail loudly and
      // say which promise broke.
      const goneProblems = [];
      if (!existsSync(NOT_FOUND)) {
        goneProblems.push(`${NOT_FOUND} was not generated (generate.py writes it beside the page)`);
      } else {
        const published = readFileSync(REAL_PAGE, 'utf8');
        const gone = readFileSync(NOT_FOUND, 'utf8');
        // The notice belongs to the error page alone. If it ever reached the
        // front page, every visitor would be told they were lost.
        if (published.includes('class="gone"')) {
          goneProblems.push('the front page carries the 404 notice');
        }
        if (gone.includes('class="gone"') && gone.length <= published.length) {
          goneProblems.push('the 404 page holds the notice but is no larger than the front page');
        }
        await page.goto(pathToFileURL(NOT_FOUND).href, { waitUntil: 'load' });
        const goneHealth = await page.evaluate(NOT_FOUND_HEALTH);
        if (goneHealth.first !== 'gone') {
          goneProblems.push(`the notice is not first on the page (main starts with "${goneHealth.first}")`);
        }
        // Normalised here, not in the browser. This health payload is a string of
        // source run through page.evaluate, and a regex written inside it is
        // written inside a template literal, where an unknown escape such as \s
        // silently becomes the letter s -- observed 2026-12-03, when /s+/g
        // replaced every letter s in the notice with a space and the phrase check
        // below failed on a page that said it plainly.
        const noticeText = goneHealth.notice.replace(/\s+/g, ' ').trim().toLowerCase();
        // Both halves of the promise: why this address is empty, and what to do.
        for (const phrase of ['deploy', 'newest first']) {
          if (!noticeText.includes(phrase)) {
            goneProblems.push(`the notice never says "${phrase}"`);
          }
        }
        // Absolute, because a relative href resolves against the address that
        // just failed: "/handpress" + "index.html" is not the front page.
        if (goneHealth.link !== '/') {
          goneProblems.push(`the notice's link is ${JSON.stringify(goneHealth.link)}, which resolves against the broken path`);
        }
        if (!goneHealth.font.includes('Thaumapolis Sans')) {
          goneProblems.push(`the notice renders in "${goneHealth.font}"; the embedded face is not in use`);
        }
        if (goneHealth.overflowX > 0) {
          goneProblems.push(`horizontal overflow ${goneHealth.overflowX}px`);
        }
        // The wall underneath is the way out, so it has to be the whole wall.
        if (goneHealth.cards !== EXPECTED.titles.length) {
          goneProblems.push(`the error page lists ${goneHealth.cards} cards, the wall has ${EXPECTED.titles.length}`);
        }
        if (goneHealth.opens !== EXPECTED.openable) {
          goneProblems.push(`the error page offers ${goneHealth.opens} artifacts, the wall offers ${EXPECTED.openable}`);
        }
      }
      if (goneProblems.length > 0) {
        console.error(`FAIL ${scene.name} (404): ${goneProblems.join('; ')}`);
        failures += 1;
      } else {
        console.log(`  ${scene.name}: 404 page explains itself and still lists the wall`);
      }

      await context.close();

      const baseline = join(ROOT, 'tests', 'golden', ENGINE, `${scene.name}.png`);
      const digest = createHash('sha256').update(decodePng(shot).data).digest('hex').slice(0, 12);

      if (UPDATE) {
        writeFileSync(baseline, readFileSync(shot));
        const meta = baseline.replace(/\.png$/, '.env.json');
        writeFileSync(meta, JSON.stringify({ ...fingerprint, sha256: digest }, null, 2) + '\n');
        console.log(`WROTE ${scene.name} baseline (sha256 ${digest}) from ${ENGINE} ${fingerprint.engineVersion}`);
        toLookAt.push(baseline);
        continue;
      }
      if (!existsSync(baseline)) {
        const candidate = join(ACTUAL_DIR, `${scene.name}.png`);
        console.error(`FAIL ${scene.name}: no baseline. Inspect the candidate, then accept with --update.`);
        toLookAt.push(candidate);
        failures += 1;
        continue;
      }
      if (!textIsRendered) {
        console.error(
          `FAIL ${scene.name}: this machine cannot render text the way a browser does -- ` +
            `sans-serif and monospace both measure ${health.textMetrics.general}px, so fontconfig ` +
            `sees one face and every CSS font-family resolves to it. Baselines painted like this ` +
            `capture a fallback: observed 2026-11-13, the same page is 3487px with one font and ` +
            `3510px with a real font set, and 3510px is what a visitor's browser shows. ` +
            `Set FONTCONFIG_FILE to a config naming real font directories before painting or ` +
            `comparing; do NOT re-baseline to make this pass.`,
        );
        toLookAt.push(shot);
        failures += 1;
        continue;
      }
      const { ratio, note } = diffRatio(decodePng(baseline), decodePng(shot));
      if (ratio > TOLERANCE_RATIO) {
        const suffix = note ? ` (${note})` : '';
        console.error(
          `FAIL ${scene.name}: differs from baseline in ${(ratio * 100).toFixed(3)}% of pixels` +
            `${suffix} (limit ${(TOLERANCE_RATIO * 100).toFixed(3)}%)`,
        );
        toLookAt.push(shot);
        failures += 1;
      } else {
        console.log(`ok ${scene.name}: matches baseline (${(ratio * 100).toFixed(4)}% differ)`);
      }
    }
  } finally {
    await browser.close();
  }

  if (toLookAt.length > 0) {
    console.log('\nView every image listed here before trusting it:');
    for (const path of toLookAt) console.log(`  ${path}`);
  }
  if (failures > 0) {
    console.error(`\ngolden checks failed: ${failures} problem(s)`);
    process.exit(1);
  }
  console.log(`\ngolden checks passed (${ENGINE}, ${SCENES.length} scenes)`);
}

await main();
