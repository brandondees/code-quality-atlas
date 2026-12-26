# shellcheck shell=bash
# SPDX-License-Identifier: MIT
# tooling/lib/skills-common.sh
#
# Shared helpers for tooling/vendor-skills.sh and tooling/package-account-zips.sh
# (issue #392): both scripts operate on the same skills/ (or collapsed/skills/)
# tree from the repo root and previously carried their own byte-for-byte
# copies of check_requirements/repo_root/collect_skill_names, with two
# different global names for the same "which tree" concept (SRC_SUBDIR vs
# SKILLS_SUBDIR) and two different messages for the same repo-root failure.
# Sourced, not executed directly -- has no shebang-invokable behavior of its
# own.
#
# Callers must, before sourcing this file:
#   - set REQUIRED_PROGRAMS to an array of external binaries this run needs
#   - set SKILLS_SUBDIR to "skills" or "collapsed/skills"
#   - define their own usage() (check_requirements calls it on failure; not
#     required to exist yet at source time, only by the time a caller
#     actually invokes check_requirements)
#
# bash 3.2 compatible (macOS default), matching both callers.

check_requirements() {
  local missing=0
  local program
  for program in "${REQUIRED_PROGRAMS[@]}"; do
    if ! command -v "$program" >/dev/null 2>&1; then
      printf 'Error: Required program %s is not installed or not on PATH. Please install it first.\n' "$program" >&2
      missing=1
    fi
  done
  if [ "$missing" -ne 0 ]; then
    printf '\n' >&2
    usage >&2
    return 1
  fi
}

# Echo the suite's root (physical path), or fail. Only the calling script's own
# location counts, and only when skills/manifest.yaml is there: the directory
# the caller stands in may be another git repository with a skills/ folder of
# its own, which is a target, never the source (#1553). $0 here resolves
# against the CALLING script's path, not this sourced file's -- sourcing a file
# into a shell does not change its $0.
repo_root() {
  local here
  here=$(CDPATH='' cd -- "$(dirname -- "$0")/.." 2>/dev/null && pwd -P)
  if [ -n "$here" ] && [ -f "$here/skills/manifest.yaml" ]; then
    printf '%s\n' "$here"
    return 0
  fi
  printf 'Error: could not locate the suite root (no skills/manifest.yaml at this script'"'"'s location).\n' >&2
  return 1
}

# A skill directory is any immediate child of $SKILLS_SUBDIR that holds a
# SKILL.md. Sets the global SKILL_NAMES array (bash 3.2: no mapfile).
#
# The names go through `LC_ALL=C sort` because a glob expands in the
# caller's collation order: under en_US.UTF-8 `reviewing-agentic-safety`
# comes before `reviewing-agent-legibility`, under C after it, so the
# marker's name list would differ by the machine that vendored (issue
# #829). The pin is on the sort, not a function-local LC_ALL: bash 3.2
# may not restore a local LC_ALL when the function returns.
collect_skill_names() {
  SKILL_NAMES=()
  local md name
  while IFS= read -r name; do
    SKILL_NAMES+=("$name")
  done < <(
    for md in "$SKILLS_SUBDIR"/*/SKILL.md; do
      [ -e "$md" ] || continue
      basename "$(dirname "$md")"
    done | LC_ALL=C sort
  )
  if [ "${#SKILL_NAMES[@]}" -eq 0 ]; then
    printf 'Error: no %s/*/SKILL.md found under %s\n' "$SKILLS_SUBDIR" "$(pwd)" >&2
    return 1
  fi
}
