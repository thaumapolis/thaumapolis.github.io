#!/usr/bin/env bash
# Acceptance checklist for the front page. Every phase runs or fails the build:
# a phase that cannot run is a red result, never a skip. Printing ALL CHECKS
# PASSED after executing nothing would describe the page as verified when
# nothing was.
#
# Run inside the pinned toolchain:  nix develop --command ./check.sh
#
#   ./check.sh                  all phases, goldens compared
#   ./check.sh --update-goldens rewrite goldens (developer action, never CI)
#   ./check.sh --repos DIR      where the project checkouts live
set -uo pipefail
cd "$(dirname "$0")"

# The projects this page describes are not vendored, so a local run has to be
# told where they are. CI clones them; nothing here guesses a path.
REPOS=""
ENGINE=firefox
UPDATE_GOLDENS=0
# Preview URLs are fetched by the generator, which is the point of a local run: a
# green build means every advertised "Open it" link serves, right now, on the live
# site. Offline that fetch cannot succeed, so there is a switch to say so out loud
# instead of leaving someone to conclude the generator is broken.
#
# It never defaults to on. The two CI workflows each make one choice about it out
# loud: check.yml passes it, because a per-push check cannot fetch a path that the
# deploy on the same push is what creates; pages.yml does not, and runs the same
# check after the deployment, where the answer means something.
SKIP_LINK_CHECKS=0
while [[ $# -gt 0 ]]; do
  case $1 in
    --repos) REPOS="${2:-}"; shift 2 ;;
    --engine) ENGINE="${2:-}"; shift 2 ;;
    --update-goldens) UPDATE_GOLDENS=1; shift ;;
    --skip-link-checks) SKIP_LINK_CHECKS=1; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [[ -z $REPOS ]]; then
  echo "--repos DIR is required: the page is generated from those checkouts." >&2
  echo "Typical local invocation, from inside the shared workspace:" >&2
  echo "  ./check.sh --repos .." >&2
  exit 2
fi
if [[ ! -d $REPOS ]]; then
  echo "--repos points at a directory that does not exist: $REPOS" >&2
  exit 2
fi
case $ENGINE in firefox|chromium|webkit) ;; *) echo "--engine must be firefox, chromium or webkit" >&2; exit 2 ;; esac

NODE=${NODE:-$(command -v node || true)}
PYTHON=${PYTHON:-$(command -v python3 || true)}
RUFF=${RUFF:-$(command -v ruff || true)}
STATUS=0
report() { printf '\n== %s ==\n' "$1"; }
fail() { printf 'FAIL: %s\n' "$1" >&2; STATUS=1; }

for tool in python3 node; do
  if [[ $tool == python3 && -z $PYTHON ]]; then fail "python3 not found"; fi
  if [[ $tool == node && -z $NODE ]]; then fail "node not found (goldens need it; nix develop provides it)"; fi
done
[[ $STATUS -ne 0 ]] && { printf '\nchecks did not run\n'; exit 1; }

# A workflow that does not parse produces no jobs and no log, so the failure
# looks like the browser suite broke rather than the YAML. Parse it here, where
# someone is about to push it.
report "workflows parse"
if ! "$PYTHON" tools/check-workflows.py; then
  fail "workflow YAML (an unparseable workflow runs nothing and logs nothing)"
fi

# What the wall claims about each project's published URL. Stubbed fetcher, so
# this runs with no network: broken, stale and current are three states a reader
# cannot tell apart from the outside, and all three are asserted here.
report "preview verdict"
if ! "$PYTHON" tools/check-preview-verdict.py; then
  fail "check-preview-verdict (the verdict about a project URL is wrong)"
fi

report "lint (ruff)"
if [[ -z $RUFF ]]; then
  fail "ruff not found; run inside the pinned shell so the check is the same locally and in CI"
else
  "$RUFF" check --output-format=concise tools/ || fail "ruff check"
  "$RUFF" format --check tools/ || fail "ruff format"
fi

# Every project's shipped source, read by a compiler. The artifacts are plain
# JavaScript, so until now nothing between an editor and a browser had ever read
# them: 277 findings across the org appeared the first time anything did, and the
# classes they fall into -- a property that was never assigned, a name no module
# defines, a comparison that cannot hold -- are the ones that break a page.
#
# The ratchet is one committed count per project and equality is what passes, so
# this phase covers the projects that do not yet gate themselves without waiting
# for them to. It runs here rather than per project because the wall is the one
# place every advertised artifact is present at once.
report "types (tsc, ratcheted)"
if ! "$PYTHON" tools/check-types.py --repos "$REPOS"; then
  fail "check-types (an artifact does not type-check, or types.json no longer matches what its source says)"
fi

# The phase above prints numbers, and a number is only evidence if the compiler
# read something and if the ratchet refuses to move. Both are asserted here, on
# fixtures, so a check-types.py that silently checks nothing reddens the wall
# instead of reporting a clean org.
report "types self-test"
if ! "$PYTHON" tools/check-types-selftest.py; then
  fail "check-types-selftest (the types phase cannot prove what it actually checks)"
fi

# Card images. Deliberately a build-time step whose absence is visible: the
# generator embeds whatever is committed in thumbs/, so an unregenerated thumb
# means a card still shows a screenshot the project no longer nominates. Running
# the tool is how that drift is caught -- it fails on a declared file that is
# missing or not embedded, and rewrites what should be byte-identical when
# nothing has changed.
report "card thumbnails"
if ! "$PYTHON" tools/make_thumbs.py --repos "$REPOS"; then
  fail "make_thumbs (a declared front page image is missing, not embedded, or over budget)"
fi

# The build itself. This is also the phase that proves the ordering claim: it
# prints each project's first commit, which comes from the clones, and fails on
# a shallow one rather than publishing a page where everything looks days old.
report "generate"
mkdir -p .tmp/site
GENERATE_ARGS=(--repos "$REPOS" --out .tmp/site/index.html)
[[ $SKIP_LINK_CHECKS -eq 1 ]] && GENERATE_ARGS+=(--skip-preview-checks)
if ! "$PYTHON" tools/generate.py "${GENERATE_ARGS[@]}"; then
  fail "generate (see above)"
fi

# Rendering checks. A page that generated successfully is not the same as a page
# that lays out: clipping, overflow and a silently unused @font-face all look
# fine as bytes on disk.
#
# The pixels are compared against a page whose per-card commit counts and date
# text are pinned, because both are printed inline and change rendered text
# width. Observed 2026-11-24: one project went 4 -> 10 commits between CI's
# clone and the checkout that painted the baselines, and the goldens then failed
# at 100% of pixels on a page that was laid out identically. A baseline that
# changes whenever another repository commits is asserting history, not layout.
#
# Pinned from .tmp/site/index.html -- the page this run just generated and
# verified -- so which projects are openable is fixed by that verified page
# rather than re-read from disk. openability is layout-affecting (with no
# preview a card gains a note that wraps its links row, measured at 13px), so
# this is the one place it must agree; the content checks in the golden tests
# still assert it against the live READMEs, so a preview link that really
# disappears fails the run.
#
# The masthead keeps the real project count, openable count, commit total and
# date range, so the image never shows a fabricated headline number.
report "goldens ($ENGINE)"
if [[ ! -f .tmp/site/index.html ]]; then
  fail "no artifact to test"
else
  # Pin the page that was just generated and verified, rather than generating a
  # second time. A second read of the repositories can see different facts than
  # the first -- a project committed between the two reads is enough -- and then
  # the image would be pinned from a page nobody checked.
  if ! "$PYTHON" tools/generate.py --repos "$REPOS" --from-page .tmp/site/index.html \
      --out .tmp/golden-page/index.html --pin-layout-facts; then
    fail "pin the verified page for the goldens"
  fi
  ARGS=(--engine "$ENGINE" --repos "$REPOS")
  [[ $UPDATE_GOLDENS -eq 1 ]] && ARGS+=(--update)
  "$NODE" tests/golden.test.mjs "${ARGS[@]}" || fail "golden checks"
fi

# The page's central claim, demonstrated rather than asserted. Each artifact is
# loaded in a sandboxed frame with every non-routed request aborted, and the
# frame reports its own state: silence is a failure, because "no errors" is also
# what a frame that never ran the artifact looks like. Two controls gate it --
# the sandboxed frame must deny storage, and the same frame WITHOUT the sandbox
# attribute must allow it, or a denial says nothing about the sandbox.
# Both engines, every run. An engine can be unable to host an artifact without the artifact being
# broken: the toolchain Firefox has no WebGL2 at all, so a WebGL2 artifact that never paints there
# is evidence about Firefox and not about the artifact. Each project declares what it needs in its
# README as `<!-- Requires: webgl2 -->`, and the rule that declaration buys is both halves of this:
# an artifact must pass in every engine that can host it, and at least one engine must be able to
# host it. Taking the union of the engines would let a regression in one hide behind the other.
#
# The goldens stay on $ENGINE (--engine). The proof does not follow it: what the proof claims is
# about network and storage, and the more engines that can say it out loud, the better.
report "offline claim (firefox + chromium)"
PROOF_ENGINES=(firefox chromium)
PROOF_JSON=.tmp/offline-proof.json
PROOF_ENV=()
if [[ -z ${PLAYWRIGHT_ENTRY:-} ]]; then
  # Resolve the driver the same way the golden tests do, rather than assuming a
  # path: a wrong guess here reads as "playwright is missing".
  RESOLVED=$("$NODE" -e 'process.stdout.write(require.resolve("playwright"))' 2>/dev/null || true)
  if [[ -z $RESOLVED ]]; then
    fail "offline-proof (PLAYWRIGHT_ENTRY is unset and playwright is not resolvable)"
  else
    PROOF_ENV=(PLAYWRIGHT_ENTRY="$RESOLVED")
  fi
fi
if [[ ${#PROOF_ENV[@]} -gt 0 || -n ${PLAYWRIGHT_ENTRY:-} ]]; then
  proofs=()
  for engine in "${PROOF_ENGINES[@]}"; do
    json=".tmp/offline-proof-${engine}.json"
    if ! env ${PROOF_ENV[@]+"${PROOF_ENV[@]}"} "$NODE" tools/offline-proof.mjs \
        --repos "$REPOS" --engine "$engine" --out "$json" > ".tmp/offline-proof-${engine}.log" 2>&1; then
      # A non-zero exit is what a failing artifact produces, and that run still writes its JSON.
      # Only a toolchain failure -- an engine that will not start -- leaves nothing to read, and
      # that is caught below rather than by trusting the exit status.
      echo "  $engine exited non-zero; its log follows" >&2
      sed "s/^/    /" ".tmp/offline-proof-${engine}.log" >&2
    fi
    if [[ -s $json ]]; then
      proofs+=("$json")
    else
      fail "offline-proof ($engine produced no result, so its engine was never asked)"
    fi
  done
  # One combined verdict, and one combined file, which is what the CI step prints into the log.
  "$NODE" -e '
    const fs = require("fs");
    const out = process.argv[1];
    const runs = process.argv.slice(2).map((p) => JSON.parse(fs.readFileSync(p, "utf8")));
    const byRepo = new Map();
    for (const run of runs) {
      if (!run.controls.sandboxed_ok || !run.controls.unsandboxed_ok) {
        console.log("  " + run.engine + ": the sandbox controls did not behave, so nothing in this run is evidence");
        byRepo.set("!" + run.engine, []);
      }
      for (const p of run.projects) {
        if (!byRepo.has(p.repo)) byRepo.set(p.repo, []);
        byRepo.get(p.repo).push({ engine: run.engine, hosted: p.hosted !== false, ok: p.ok === true, needs: p.needs ?? null, p });
      }
    }
    let bad = 0;
    const combined = { engines: runs.map((r) => ({ engine: r.engine, caps: r.engineCaps })), projects: [] };
    for (const [repo, seen] of byRepo) {
      const hosted = seen.filter((s) => s.hosted);
      const broken = hosted.filter((s) => !s.ok);
      if (repo.startsWith("!") || hosted.length === 0) {
        console.log("  " + repo.padEnd(17) + (hosted.length === 0
          ? "NO ENGINE CAN HOST IT: " + seen.map((s) => s.engine + " (needs " + s.needs + ")").join(" ")
          : seen[0].engine + ": sandbox controls failed"));
        bad += 1;
      } else if (broken.length > 0) {
        console.log("  " + repo.padEnd(17) + "FAILED in " + broken.map((s) => s.engine).join(", ") + " " +
          JSON.stringify(broken.map((s) => ({ reason: s.p.reason, requests: s.p.blockedRequests, errors: s.p.pageErrors }))));
        bad += 1;
      } else {
        const p = hosted[0].p;
        console.log("  " + repo.padEnd(17) + "canvas=" + p.canvases + " painted=" + p.painted +
          " external requests=" + p.blockedRequests + "   hosted by " + hosted.map((s) => s.engine).join(","));
      }
      combined.projects.push({ repo, needs: seen[0].needs, hostedBy: hosted.map((s) => s.engine),
        ok: hosted.length > 0 && broken.length === 0 });
    }
    combined.verdict = bad === 0 ? "demonstrated" : "NOT demonstrated";
    fs.writeFileSync(out, JSON.stringify(combined, null, 2));
    console.log("  " + combined.projects.length + " artifacts across " + runs.map((r) =>
      r.engine + " (webgl2 " + Boolean(r.engineCaps && r.engineCaps.webgl2) + ")").join(", "));
    if (bad > 0) process.exit(1);
  ' "$PROOF_JSON" "${proofs[@]}" \
    || fail "offline-proof (an artifact needed the network, needed storage, or never ran)"
fi

report "result"
if [[ $STATUS -eq 0 ]]; then
  echo "ALL CHECKS PASSED"
else
  echo "checks failed"
fi
exit $STATUS
