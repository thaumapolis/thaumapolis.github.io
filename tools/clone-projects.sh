#!/usr/bin/env bash
#
# Clone every project the wall advertises, into projects/<repo>.
#
# One script rather than two copies, because both workflows have to clone the same set exactly the
# same way: the generator orders the page by each clone's own first commit and refuses a shallow
# one, so a loop that drifts between check.yml and pages.yml edits the page instead of the check.
# The set itself comes from the generator, never from a list here -- a hardcoded list drifted
# the first time a project was added, and the deploy died looking for a clone nothing had made.
#
# The retry is not decoration. Observed 2026-12-18, run 50391620911: cloning flux-pond hung for
# five minutes and died with `fatal: unable to access ... SSL connection timeout`, which took the
# whole wall's check down with it -- and because the step that prints the offline proof runs
# `if: always()`, the log's last line was `.tmp/offline-proof.json: No such file or directory`
# rather than the cause. Twenty-two clones on every push and every nightly makes that a matter of
# when, not if.
#
# GIT_HTTP_LOW_SPEED_* is what makes a hung transfer fail in seconds instead of minutes, so the
# retry actually happens inside the run rather than after the job timeout.
set -euo pipefail
export GIT_HTTP_LOW_SPEED_LIMIT=1024 GIT_HTTP_LOW_SPEED_TIME=20
ORG=thaumapolis

clone_once() {
  local repo=$1 branch
  branch=$(git ls-remote --symref "https://github.com/${ORG}/${repo}.git" HEAD \
    | awk '/^ref:/ {sub("refs/heads/", "", $2); print $2}')
  if [[ -z $branch ]]; then
    echo "  ${repo}: no HEAD symref advertised" >&2
    return 1
  fi
  git clone --branch "${branch}" "https://github.com/${ORG}/${repo}.git" "projects/${repo}" || return 1
  echo "${branch}" > "projects/${repo}/.default_branch"
}

mkdir -p projects
for repo in $(python3 tools/generate.py --repos . --print-repos); do
  for try in 1 2 3; do
    if clone_once "${repo}"; then continue 2; fi
    echo "  ${repo}: attempt ${try} failed, retrying" >&2
    rm -rf "projects/${repo}"
    sleep $((try * 10))
  done
  echo "FATAL: ${repo} could not be cloned after 3 attempts" >&2
  exit 1
done
