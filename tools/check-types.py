#!/usr/bin/env python3
"""Type-check every project the front page advertises, against a ratchet.

The org's artifacts are plain JavaScript: the browser runs exactly what is on
disk, and nothing between the two has ever read the code. Observed 2026-12-17,
measuring before building anything: 277 findings across the 17 advertised repos
that have `src/*.js`, and the classes they fall into are the ones that break a
page rather than the ones that need ceremony --

    TS2339 property does not exist   171   a field name that was never assigned
    TS2304 cannot find name           40   an identifier no module defines
    TS2741 missing property            8   an object literal short of a field
    TS2551 typo, with a suggestion     6   'webkitAudioContext' for one
    TS2367 comparison cannot hold      5   two branches that can never meet
    TS2363/2365 arithmetic on a string  9   a value read where a number should be

against 3,111 implicit-`any` findings (TS7006/7005/7031/7008) and 1,100 "this
value may be null" (TS18047/18048/2531/2532), which are not lies about
behaviour but bills for typing every parameter in a canvas demo. So the profile
checks what a reader would call a bug and defers the two annotation flags, in
the open, in this file and in types.json. Observed 2026-12-17, counting the
compiler's own report lines; the total it recorded was 254.

The ratchet is a committed count per project, and equality is what passes: a
number that rises is a new defect, and a number that falls is debt repaid, which
has to be re-measured so the table cannot quietly rot into a licence. A project
with no `src/*.js` at all (termbrot is Rust) is recorded as `null` rather than
as zero, because "checked and clean" and "nothing to check" are different claims.

Run inside the pinned shell, where `tsc` is the pinned compiler and a run here
is the same statement as the run in CI:

    nix develop --command python3 tools/check-types.py --repos ..
    nix develop --command python3 tools/check-types.py --repos .. --rebaseline
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# The profile. `strict` first so a new flag in a future compiler arrives on by
# default, then the two exceptions this file's docstring measures. es2022 rather
# than es2020 because `Array.prototype.at` is in every browser that runs these
# artifacts, and `lib: es2020` calls that a defect.
TARGET = "es2022"
PROFILE_FLAGS: list[str] = [
    "--allowJs",
    "--checkJs",
    "--noEmit",
    "--target",
    TARGET,
    "--module",
    "esnext",
    "--moduleResolution",
    "bundler",
    "--lib",
    "es2022,dom",
    "--strict",
    "--noImplicitAny",
    "false",
    "--strictNullChecks",
    "false",
    # Two projects (cloudbase, hoar) gate themselves with a stricter tsconfig of
    # their own. `--ignoreConfig` keeps this run *this* profile rather than
    # theirs -- otherwise the compiler refuses the mix with TS5112 and a project
    # with a good local gate reports a finding it does not have.
    "--ignoreConfig",
]
PROFILE = f"strict minus noImplicitAny and strictNullChecks, target {TARGET}"

BASELINE = "types.json"
REMEASURE = (
    "nix develop --command python3 tools/check-types.py --repos <DIR> --rebaseline"
)


@dataclass(frozen=True, kw_only=True)
class Measurement:
    """What one project's source says about itself."""

    repo: str
    findings: int | None
    detail: list[str]

    @property
    def checked(self) -> bool:
        return self.findings is not None


def advertised_projects(repos: Path, generator: Path) -> list[str]:
    """The projects this page claims exist, from the generator that builds it.

    Asking the generator rather than globbing means this check covers exactly
    the artifacts a reader is sent to, and a project added to the wall is
    type-checked by the same commit that advertises it.
    """
    printed = subprocess.run(
        [sys.executable, str(generator), "--repos", str(repos), "--print-repos"],
        check=True,
        capture_output=True,
        text=True,
    )
    names = [line.strip() for line in printed.stdout.splitlines() if line.strip()]
    if not names:
        raise RuntimeError("the generator advertised no projects to check")
    return names


def sources(root: Path) -> list[Path]:
    """Every shipped source file of one project, plus its declaration seams.

    `src/` only, deliberately: the tools and tests are node scripts whose
    globals (`process`, `require`) are not in the browser lib this profile
    declares, so including them would buy findings about the harness while
    costing the pass that reads what a player loads. A project's `*.d.ts`
    travels with it: cloudbase declares `window.cloudbase`, the WebGL context
    unions and the pose descriptors in one file, and dropping it turned a project
    that passes its own strict gate into 62 findings here.
    """
    src = root / "src"
    if not src.is_dir():
        return []
    found = [p for pattern in ("*.js", "*.d.ts") for p in src.rglob(pattern)]
    return sorted(p for p in found if p.is_file())


def dirty_src(root: Path) -> list[str]:
    """The paths `sources()` would read that differ from the project's own commit.

    Observed 2026-12-18: four projects here carried uncommitted edits under
    `src/` from earlier sessions, and because those edits added imports the code
    had been missing, the compiler found 45 fewer defects than the same compiler
    finds in a clone. The ratchet reported "debt repaid" -- true of the tree,
    false of the repository -- and re-measuring from it wrote a table CI could
    not reproduce.

    An untracked file counts: a new `*.d.ts` is exactly the kind of seam that
    makes a project look clean here and dirty in CI. A directory that is not a
    checkout at all reports nothing, because there is no commit to be off.
    """
    ran = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain", "--", "src"],
        capture_output=True,
        text=True,
        check=False,
    )
    if ran.returncode != 0:
        return []
    return [line[3:].strip() for line in ran.stdout.splitlines() if line.strip()]


def measure(tsc: str, repo: str, root: Path) -> Measurement:
    files = sources(root)
    if not files:
        return Measurement(repo=repo, findings=None, detail=[])
    # Absolute paths: the compiler resolves a relative list against its own cwd.
    argv = [tsc, *PROFILE_FLAGS, *(str(p.relative_to(root)) for p in files)]
    # check=False, not an oversight: a compiler with findings exits non-zero, and
    # the findings are the result. A silent death is caught below, where the exit
    # status and an empty report disagree.
    #
    # cwd is the project and the files are given relative to it, because the
    # compiler prints what it was given: handed absolute paths it prints them
    # relative to its own working directory, which from the wall reads as
    # `../../../..src/app.js` and in CI as a clone path nobody is standing in.
    ran = subprocess.run(
        argv,
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [
        line for line in (ran.stdout + ran.stderr).splitlines() if "error TS" in line
    ]
    # A compiler that exits non-zero without saying where is a compiler that did
    # not run, and "no findings" is exactly what a silent death looks like.
    if not lines and ran.returncode != 0:
        raise RuntimeError(
            f"{repo}: tsc exited {ran.returncode} reporting no findings:\n"
            f"{(ran.stdout + ran.stderr).strip()}"
        )
    return Measurement(repo=repo, findings=len(lines), detail=lines)


def verdict(
    measured: list[Measurement], recorded: dict[str, int | None], names: list[str]
) -> list[str]:
    """Why the measured table does not match the ratchet, one line per project.

    Three ways it does not match, and all three are failures. More findings than
    the entry says is a new defect. Fewer is debt repaid, and a table that drifts
    below what the source says becomes a licence for the next finding. An entry
    for a project the page no longer advertises, or no entry for one it does,
    means the table describes some other org.
    """
    lines: list[str] = []
    for m in measured:
        if m.repo not in recorded:
            lines.append(
                f"FAIL {m.repo}: advertised project with no entry in {BASELINE}. "
                f"Measure it with:\n  {REMEASURE}"
            )
            continue
        allowed = recorded[m.repo]
        if m.findings == allowed:
            continue
        direction = (
            "debt repaid: re-measure and commit the lower number"
            if (m.findings is not None and allowed is not None and m.findings < allowed)
            else "new findings"
        )
        report = [
            (
                f"FAIL {m.repo}: {m.findings} finding(s), baseline says {allowed} -- "
                f"{direction}"
            )
        ]
        report.extend(f"  {line}" for line in m.detail[:20])
        if len(m.detail) > 20:
            report.append(f"  ... and {len(m.detail) - 20} more")
        # One element per project, details inside it: the caller counts these to
        # say how many projects disagree, and a keel with 15 findings was
        # reported as 19 of 20 projects because its findings were separate lines.
        lines.append("\n".join(report))
    for name in sorted(set(recorded) - set(names)):
        lines.append(
            f"FAIL {name}: an entry in {BASELINE} for a project this page no longer "
            f"advertises. Remove it with:\n  {REMEASURE}"
        )
    return lines


def read_baseline(path: Path) -> tuple[str, dict[str, int | None]]:
    document = json.loads(path.read_text())
    version = document["typescript"]
    projects = document["projects"]
    return version, projects


def write_baseline(path: Path, version: str, measured: list[Measurement]) -> None:
    document = {
        "typescript": version,
        "profile": PROFILE,
        "projects": {m.repo: m.findings for m in measured},
    }
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repos",
        required=True,
        type=Path,
        help="where the project checkouts live, as in ./check.sh --repos DIR",
    )
    parser.add_argument(
        "--rebaseline",
        action="store_true",
        help="write the measured counts into types.json (a developer action, "
        "never a CI step: it is how repaid debt is recorded, not how a "
        "regression is silenced)",
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    tsc = shutil.which("tsc")
    if tsc is None:
        print(
            "FAIL: tsc not found; run inside the pinned shell "
            "(nix develop --command ./check.sh) so the compiler is the pinned one.",
            file=sys.stderr,
        )
        return 1

    version = subprocess.run(
        [tsc, "--version"], check=True, capture_output=True, text=True
    ).stdout.strip()

    try:
        names = advertised_projects(args.repos, root / "tools" / "generate.py")
    except (subprocess.CalledProcessError, RuntimeError) as error:
        print(
            f"FAIL: cannot ask the page which projects exist: {error}", file=sys.stderr
        )
        return 1

    # A project the page advertises whose checkout is absent would otherwise be
    # recorded as "no src/*.js", which is the same line a Rust artifact earns.
    missing = [name for name in names if not (args.repos / name).is_dir()]
    if missing:
        print(
            f"FAIL: {len(missing)} advertised project(s) are not checked out under "
            f"{args.repos}: {', '.join(missing)}. Pass the directory the projects "
            f"live in, as in --repos ..",
            file=sys.stderr,
        )
        return 1

    uncommitted = {name: dirty_src(args.repos / name) for name in names}
    uncommitted = {name: paths for name, paths in uncommitted.items() if paths}
    if uncommitted:
        print(
            f"WARNING: {len(uncommitted)} project(s) do not match their own commit, so "
            f"what is measured here cannot be reproduced from the repository -- CI reads "
            f"clones, and a fall reported below may be a local edit rather than repaid "
            f"debt:",
            file=sys.stderr,
        )
        for name, paths in uncommitted.items():
            print(f"  {name:<18} {', '.join(paths)}", file=sys.stderr)
        if args.rebaseline:
            print(
                f"FAIL: refusing to write {BASELINE} from a tree that is not the "
                f"repository. Land or stash that work, or measure a clean set:\n"
                f"  git clone --branch main https://github.com/thaumapolis/NAME.git\n"
                f"and pass the directory holding those clones with --repos.",
                file=sys.stderr,
            )
            return 1

    measured = [measure(tsc, name, args.repos / name) for name in names]

    print(f"typescript {version} over {len(measured)} projects: {PROFILE}")
    for m in measured:
        state = "no src/*.js" if m.findings is None else f"{m.findings} finding(s)"
        print(f"  {m.repo:<18} {state}")

    baseline_path = root / BASELINE
    if args.rebaseline:
        write_baseline(baseline_path, version, measured)
        total = sum(m.findings or 0 for m in measured)
        print(f" wrote {BASELINE}: {total} findings across the org")
        return 0

    if not baseline_path.is_file():
        print(
            f"FAIL: {BASELINE} is missing, so nothing here is a baseline. "
            f"Create it with:\n  {REMEASURE}",
            file=sys.stderr,
        )
        return 1

    recorded_version, recorded = read_baseline(baseline_path)
    if recorded_version != version:
        print(
            f"  note: {BASELINE} was recorded against typescript "
            f"{recorded_version}; the counts below are still compared."
        )

    lines = verdict(measured, recorded, names)
    if lines:
        for line in lines:
            print(line, file=sys.stderr)
        total = sum(m.findings or 0 for m in measured)
        print(
            f"\n{len(lines)} project(s) disagree with {BASELINE}; org total {total} "
            f"findings.",
            file=sys.stderr,
        )
        return 1
    total = sum(m.findings or 0 for m in measured)
    print(f"  {BASELINE} holds: {total} findings org-wide, none new")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
