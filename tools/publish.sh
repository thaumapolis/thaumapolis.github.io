#!/usr/bin/env bash
# Publish each named project's committed artifact at /<repo>/ on the org site,
# then prove the served bytes are the committed bytes.
#
# Why this is a script and not a line in the README: pages.yml copies a project's
# committed index.html, but it runs on *this* repository's triggers and on a
# best-effort schedule that GitHub does not honour (README, "Deploying"). A
# project can be committed, pushed and CI-green while its URL still serves the
# previous build, or nothing at all. `observed` 2026-12-03: that dispatch was
# documented and still skipped twice, and a reader met a 404 at /handpress/
# minutes after the build went green. The dispatch alone is easy; the digest
# comparison is the part that does not happen, so both are non-optional here.
#
# Deliberately NOT part of ./check.sh or the pinned dev shell: it needs a
# credential and outbound network, which the reproducibility environment
# intentionally does not have. It fails with a named tool if either is missing.
#
#   tools/publish.sh --repos DIR <repo> [<repo> ...]
#
# DIR is where the project checkouts live, as in ./check.sh --repos DIR. Nothing
# is published that is not the tip of the remote's own default branch, because
# that -- not the working copy -- is what the deploy clones.
set -uo pipefail

ORG=thaumapolis
WALL="$ORG/thaumapolis.github.io"
# The deploy is a clone of 16 repositories plus a Pages publish. Measured at
# 34 s and 39 s for the workflow itself, so ten minutes of waiting is slack, not
# an expected duration; past it, say so rather than hang.
POLL_LIMIT=120

REPOS=""
NAMES=()
while [[ $# -gt 0 ]]; do
  case $1 in
    --repos) REPOS="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) NAMES+=("$1"); shift ;;
  esac
done
if [[ -z $REPOS ]]; then
  echo "--repos DIR is required: that is where the project checkouts are." >&2
  echo "  tools/publish.sh --repos .. handpress" >&2
  exit 2
fi
if [[ ! -d $REPOS ]]; then
  echo "--repos points at a directory that does not exist: $REPOS" >&2
  exit 2
fi
if [[ ${#NAMES[@]} -eq 0 ]]; then
  echo "name at least one project to publish: tools/publish.sh --repos .. handpress" >&2
  exit 2
fi
for tool in gh git curl sha256sum; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done

# Precondition first, for every repo, before anything is dispatched -- the point
# is to catch "you published a commit that is not on GitHub" rather than to
# discover it in a digest mismatch a minute later.
declare -a DIRS=()
for name in "${NAMES[@]}"; do
  dir="$REPOS/$name"
  [[ -d $dir ]] || { echo "no checkout at $dir" >&2; exit 2; }
  head_sha=$(git -C "$dir" rev-parse HEAD) || exit 1
  # The remote's own answer about its default branch, rather than a local
  # refs/remotes/origin/HEAD that a clone may never have set. One call answers
  # both questions: its first line is "ref: refs/heads/<branch> HEAD" and its
  # second is "<sha> HEAD", so reading the first line by position yields the
  # literal word HEAD where the sha should be -- which rejected every repo,
  # pushed or not, on this script's first run.
  listing=$(git -C "$dir" ls-remote --symref origin HEAD) || exit 1
  default=$(awk '/^ref:/ {sub("refs/heads/", "", $2); print $2; exit}' <<<"$listing")
  remote_sha=$(awk '/^[0-9a-f]+[[:space:]]+HEAD$/ {print $1; exit}' <<<"$listing")
  if [[ -z $default || -z $remote_sha ]]; then
    echo "$name: could not read a default branch and sha from origin: $listing" >&2
    exit 1
  fi
  if [[ $head_sha != "$remote_sha" ]]; then
    echo "$name: origin/${default} is ${remote_sha:0:7} but HEAD is ${head_sha:0:7}." >&2
    echo "The deploy clones the remote, so push first -- otherwise this publishes something else." >&2
    exit 1
  fi
  if ! git -C "$dir" cat-file -e "HEAD:index.html" 2>/dev/null; then
    echo "$name: ${head_sha:0:7} commits no index.html, so there is nothing to serve at /$name/." >&2
    exit 1
  fi
  DIRS+=("$dir")
  echo "$name: origin/${default} tip ${head_sha:0:7} is HEAD, and it commits an index.html"
done

# The run this dispatch creates is the one that must be watched. Taking the top
# row of `gh run list` afterwards is not it: a scheduled run can land in between,
# and watching the wrong run reports success about something else.
# The run this dispatch creates is the one that must be watched. Taking the top row of
# `gh run list` afterwards is not it: a scheduled run can land in between, and watching
# the wrong run reports success about something else.
dispatch() {
  local before top _ id
  before=$(gh run list --repo "$WALL" --workflow pages.yml --limit 1 --json databaseId \
    --jq '.[0].databaseId') || return 1
  gh workflow run pages.yml --repo "$WALL" >/dev/null || return 1
  for _ in $(seq $POLL_LIMIT); do
    sleep 5
    top=$(gh run list --repo "$WALL" --workflow pages.yml --limit 1 --json databaseId \
      --jq '.[0].databaseId' 2>/dev/null) || continue
    if [[ -n $top && $top != null && $top -gt $before ]]; then id=$top; break; fi
  done
  [[ -n $id ]] || { echo "no new pages.yml run appeared in $((POLL_LIMIT * 5))s" >&2; return 1; }
  echo "$id"
}

watch_run() {
  echo "watching run $1"
  gh run watch "$1" --repo "$WALL" --exit-status --interval 15 >/dev/null
}

run_id=$(dispatch) || exit 1
if ! watch_run "$run_id"; then
  # `actions/deploy-pages@v4` intermittently answers `Found 0 artifact(s)` for the
  # artifact the previous step uploaded in the same job. GitHub-side, and it follows a
  # run rather than a commit: run 47146702186 repeated the identical error on a plain
  # `gh run rerun` (attempt 2, 16:13Z), while a fresh dispatch on the same commit --
  # 47148012336 -- deployed green a minute later. So retry by dispatching, once, and do
  # not rerun the run. Every other failure is reported rather than retried.
  if gh run view "$run_id" --repo "$WALL" --log-failed 2>/dev/null | grep -q "Found 0 artifact(s)"; then
    echo "run $run_id died on deploy-pages reporting zero artifacts (\"Found 0 artifact(s)\"), which is GitHub failing to read the artifact its own previous step uploaded; dispatching a fresh run once." >&2
    run_id=$(dispatch) || exit 1
    watch_run "$run_id" || {
      # Stop here rather than looping. GitHub's own advice with this error is to re-run
      # later, and `observed` 2026-12-03 16:06Z-17:02Z it arrives in a burst that defeats
      # attempts made a minute apart -- five red runs with the same signature, across both
      # `push` and `workflow_dispatch`, interleaved earlier in the hour with green ones.
      # Nothing is broken meanwhile: Pages keeps serving the last deployment that succeeded,
      # so the site is stale by one build, not wrong.
      echo "the fresh dispatch failed too: gh run view $run_id --repo $WALL --log-failed" >&2
      echo "Meanwhile /handpress/ still serves the last deployment that succeeded, so the artifact is stale by this build rather than broken. Re-run this command later: gh api is happy, Pages' artifact read is not." >&2
      exit 1
    }
  else
    echo "deploy run $run_id did not succeed: gh run view $run_id --repo $WALL --log-failed" >&2
    exit 1
  fi
fi

# The claim worth making is about the URL a visitor clicks, not about a green
# workflow: deploy-pages has previously reported success while serving an older
# build, and it has published "Found 0 artifact(s)" red.
STATUS=0
for dir in "${DIRS[@]}"; do
  name=$(basename "$dir")
  url="https://$ORG.github.io/$name/"
  code=$(curl -s -o /dev/null -w '%{http_code}' "$url")
  served=$(curl -s "$url" | sha256sum | cut -d' ' -f1)
  committed=$(git -C "$dir" show HEAD:index.html | sha256sum | cut -d' ' -f1)
  if [[ $code == 200 && $served == "$committed" ]]; then
    echo "OK  $url ${committed:0:16} ($code)"
  else
    printf 'FAIL %s http=%s served=%s committed=%s\n' "$url" "$code" "${served:0:16}" "${committed:0:16}" >&2
    # The failure worth naming is the one where nothing above is wrong. `observed`
    # 2026-12-13: run 49159327134 went green, its published artifact held the new
    # bytes, and /cloudbase/ still served the copy deployed three and a half hours
    # earlier -- the only input that had not changed was the commit the deploy ran
    # on, which is also Pages' build version. Say that, because "publish failed"
    # sends the next reader to the project instead of to this repository.
    echo "  The deploy ran on $(git rev-parse --short HEAD), which Pages may already have served: a dispatch on an unchanged HEAD here does not switch what is served. Commit here, then publish." >&2
    STATUS=1
  fi
done
[[ $STATUS -eq 0 ]] && echo "published: every URL above is the committed artifact"
exit $STATUS
