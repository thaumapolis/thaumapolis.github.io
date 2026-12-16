#!/usr/bin/env python3
"""Prove the types phase can fail, and can tell a clean project from an empty one.

`tools/check-types.py` reports a count per project, and a count is only evidence
if two things hold: the compiler actually read the source (a pass over files it
ignored prints the same zero as a project with nothing wrong), and a number that
moves in either direction is refused (a ratchet that only stops growth is a
number nobody maintains). Both are asserted here, on fixtures, in about a second.

    nix develop --command python3 tools/check-types-selftest.py
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

CLEAN_JS = """/** @param {number} a @param {number} b @returns {number} */
export function add(a, b) {
  return a + b;
}
export const total = add(2, 3);
"""

# A field read off a shape the JSDoc declares. Not an object literal in the same
# file: TypeScript lets a `const` object in JavaScript grow the members assigned
# to it (an evolving type), so adding one is not a finding -- measured, not
# assumed. Declared shapes are where the name class lives, and these two cases
# cover both halves of it: a name like no field at all (TS2339) and a name one
# letter off a real one (TS2551, "did you mean").
TYPO_JS = """/**
 * @param {{width: number, height: number}} panel
 * @returns {number}
 */
export function area(panel) {
  return panel.width * panel.zzz;
}
/** @param {{wells: number}} state */
export function tick(state) {
  return state.well;
}
"""


def load_tool() -> object:
    """Import check-types.py, whose hyphenated name rules out `import`."""
    path = Path(__file__).resolve().parent / "check-types.py"
    spec = importlib.util.spec_from_file_location("check_types", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    # Registered before execution: a dataclass with a stringized annotation
    # (this tree runs Python 3.14, where `from __future__ import annotations` is
    # the norm) resolves its own module through sys.modules while processing
    # kw_only fields, and an unregistered module raises AttributeError there
    # rather than importing.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    tool = load_tool()
    measurement = tool.Measurement  # type: ignore[attr-defined]
    failures: list[str] = []

    def expect(condition: bool, what: str) -> None:
        if not condition:
            failures.append(what)

    # --- the ratchet's three directions -------------------------------------
    clean = measurement(repo="clean", findings=0, detail=[])
    dirty = measurement(
        repo="clean", findings=3, detail=["src/a.js(2,1): error TS2339"]
    )
    repaid = measurement(repo="clean", findings=0, detail=[])
    rust = measurement(repo="termbrot", findings=None, detail=[])

    expect(
        tool.verdict([clean], {"clean": 0}, ["clean"]) == [],  # type: ignore[attr-defined]
        "a project at its baseline was reported as a failure",
    )
    over = tool.verdict([dirty], {"clean": 0}, ["clean"])  # type: ignore[attr-defined]
    expect(
        any(line.startswith("FAIL") and "new findings" in line for line in over),
        "growth past the baseline passed",
    )
    expect(
        any("TS2339" in line for line in over),
        "a failing project printed no finding, so the log would say nothing",
    )
    under = tool.verdict([repaid], {"clean": 4}, ["clean"])  # type: ignore[attr-defined]
    expect(
        len(under) == 1 and "debt repaid" in under[0],
        "a lowered count passed unremarked",
    )
    unlisted = tool.verdict([clean], {}, ["clean"])  # type: ignore[attr-defined]
    expect(
        any("no entry" in line for line in unlisted),
        "an advertised project with no baseline entry passed",
    )
    stale = tool.verdict([], {"clean": 0}, ["other"])  # type: ignore[attr-defined]
    expect(
        any("no longer" in line for line in stale),
        "an entry for a project nobody advertises passed",
    )
    # A Rust artifact recorded as `null` and a JS project measured at zero are
    # different claims, and collapsing them would let a project whose src/ was
    # deleted keep its clean badge.
    expect(
        len(tool.verdict([rust], {"termbrot": 0}, ["termbrot"])) == 1,  # type: ignore[attr-defined]
        "nothing-to-check was accepted for zero findings",
    )
    expect(
        tool.verdict([rust], {"termbrot": None}, ["termbrot"]) == [],  # type: ignore[attr-defined]
        "a project with no source failed its null entry",
    )

    # --- the compiler really reads the files --------------------------------
    tsc = tool.shutil.which("tsc")  # type: ignore[attr-defined]
    if tsc is None:
        failures.append(
            "tsc is not on PATH, so this self-test cannot prove the compiler reads anything"
        )
    else:
        with tempfile.TemporaryDirectory(prefix="check-types-selftest.") as tmp:
            scratch = Path(tmp)
            for name, body in (("clean", CLEAN_JS), ("typo", TYPO_JS)):
                source = scratch / name / "src"
                source.mkdir(parents=True)
                (source / "a.js").write_text(body)
            quiet = tool.measure(tsc, "clean", scratch / "clean")  # type: ignore[attr-defined]
            loud = tool.measure(tsc, "typo", scratch / "typo")  # type: ignore[attr-defined]
            expect(
                quiet.findings == 0,
                f"a plain module reported {quiet.findings} finding(s): "
                f"{quiet.detail[:3]}, so the profile is not the one the baseline records",
            )
            expect(
                loud.findings is not None and loud.findings > 0,
                "a field no shape declares passed clean, so nothing is being read",
            )
            for code in ("TS2339", "TS2551"):
                expect(
                    loud.findings is not None
                    and any(code in line for line in loud.detail),
                    f"the profile does not report {code}, so that defect would pass: "
                    f"{loud.detail}",
                )
            print(
                f"ok compiler reads source: clean fixture 0, typo fixture "
                f"{loud.findings} finding(s) ({loud.detail[0].split(': ')[-1] if loud.detail else '?'})"
            )

    if failures:
        for line in failures:
            print(f"FAIL {line}", file=sys.stderr)
        return 1
    print(
        "ok ratchet: growth, repayment, missing entry, stale entry and null-vs-0 all fail loudly"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
