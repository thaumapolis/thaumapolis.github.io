"""Assert what the preview check says about a published URL, with no network.

`check_preview` in generate.py is the only place the wall forms an opinion about
https://thaumapolis.github.io/<repo>/, and its job is to separate three states
that look alike from outside: the URL is broken, the URL serves the previous
build, and the URL serves exactly what the project has committed. A reader's
report of a 404 at /handpress/ on 2026-12-05 turned out to be none of these --
the URL served the committed bytes -- and it took a hand-run probe to say so.

The states are therefore asserted here, against a stubbed fetcher, so they hold
offline and in CI alike. Drift is expected to be non-fatal (see the comment in
`check_preview`), which is itself an assertion below rather than an accident.
"""

from __future__ import annotations

import dataclasses
import io
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import generate

ARTIFACT = b"<!doctype html>\n<html><body>the committed build</body></html>"
PREVIOUS = b"<!doctype html>\n<html><body>an older build</body></html>"
NOT_HTML = b"\x89PNG\r\n\x1a\nnothing to do with a page"


@dataclasses.dataclass(frozen=True, kw_only=True)
class Scenario:
    """One served-response shape and the verdict it must produce.

    `served` is None when the request itself fails, which is how a Pages 404
    arrives: HTTPError subclasses URLError, so it never reaches the body.
    """

    why: str
    committed: bytes | None
    served: bytes | None
    note_start: str
    error_substring: str | None


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        why="serves the committed artifact",
        committed=ARTIFACT,
        served=ARTIFACT,
        note_start="OK ",
        error_substring=None,
    ),
    Scenario(
        why="serves an older build than the checkout",
        committed=ARTIFACT,
        served=PREVIOUS,
        note_start="STALE ",
        error_substring=None,
    ),
    Scenario(
        why="checkout has no artifact to compare against",
        committed=None,
        served=ARTIFACT,
        note_start="OK ",
        error_substring=None,
    ),
    Scenario(
        why="serves something that is not HTML",
        committed=ARTIFACT,
        served=NOT_HTML,
        note_start="",
        error_substring="did not serve HTML",
    ),
    Scenario(
        why="URL does not load, as a Pages 404 does",
        committed=ARTIFACT,
        served=None,
        note_start="",
        error_substring="did not load",
    ),
)


def _project(preview: str | None) -> generate.Project:
    return generate.Project(
        repo="handpress",
        title="Handpress",
        tagline="Setting type on a bench",
        preview=preview,
        default_branch="main",
        first_commit=None,
        last_commit=None,
        commits=1,
        span="Nov 2026",
        has_thumb=False,
        kind="Workshop",
    )


def _run(scenario: Scenario) -> tuple[str | None, str]:
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp)
        if scenario.committed is not None:
            (checkout / "handpress").mkdir()
            (checkout / "handpress" / "index.html").write_bytes(scenario.committed)
        if scenario.served is None:
            fetch = mock.patch(
                "urllib.request.urlopen",
                side_effect=urllib.error.HTTPError(
                    "https://example.invalid/handpress/",
                    404,
                    "Not Found",
                    None,
                    None,
                ),
            )
        else:
            body = scenario.served
            fetch = mock.patch("urllib.request.urlopen", return_value=io.BytesIO(body))
        with fetch:
            return generate.check_preview(
                _project("https://example.invalid/handpress/"), checkout
            )


def _check_no_preview() -> str | None:
    """A project with no browser artifact must contribute nothing to a run."""
    project, error, note = generate.check_preview(
        _project(None), Path(tempfile.gettempdir())
    )
    if error is not None or note != "":
        return f"{project.repo}: a project with no preview must be silent"
    return None


def main() -> int:
    failures: list[str] = [f for f in [_check_no_preview()] if f is not None]
    for scenario in SCENARIOS:
        project, error, note = _run(scenario)
        label = f"{scenario.why} ({project.repo})"
        if scenario.error_substring is None:
            if error is not None:
                failures.append(f"{label}: expected no error, got {error!r}")
            elif not note.startswith(scenario.note_start):
                failures.append(
                    f"{label}: verdict {note!r} does not start with "
                    f"{scenario.note_start!r}"
                )
            else:
                print(f"PASS {label}: {note}")
        else:
            if error is None:
                failures.append(
                    f"{label}: expected an error containing "
                    f"{scenario.error_substring!r}, got verdict {note!r}"
                )
            elif scenario.error_substring not in error:
                failures.append(
                    f"{label}: error {error!r} lacks {scenario.error_substring!r}"
                )
            else:
                print(f"PASS {label}: {error}")
    if failures:
        for failure in failures:
            print(f"FAIL {failure}", file=sys.stderr)
        return 1
    print(f"{len(SCENARIOS) + 1} preview verdicts as expected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
