# shellcheck shell=bash
# SPDX-License-Identifier: MIT
# code-quality-atlas -- which commit of the suite is this plugin copy? Used by
# route.sh (the session note) and feedback-tier.sh (`plugin_sha` in the log).
#
# _code_quality_atlas_build_id ROOT prints the commit, or nothing when it can't
# be told. Claude Code copies a plugin into its cache without the .git folder,
# so git alone finds nothing there, or, in a home folder that is itself a
# repository, that repository's commit (#1547). In order:
#   1. git, only when ROOT is a checkout of the suite (or its collapsed/ form);
#   2. the commit Claude Code recorded for this install path (needs jq), when
#      all records of the path name the same one;
#   3. the cache folder's own name, when it is a commit prefix.
#
# bash 3.2 compatible (macOS default).

# Git in ROOT's own repository, not one that the caller's environment names.
_code_quality_atlas_git() {
  env -u GIT_DIR -u GIT_WORK_TREE git -C "$@" 2>/dev/null
}

_code_quality_atlas_build_id() {
  local root top sha records name
  root="$(cd -- "$1" 2>/dev/null && pwd -P)" || return 0
  top="$(_code_quality_atlas_git "$root" rev-parse --show-toplevel)"
  if [ -n "$top" ] && { [ "$root" = "$top" ] || [ "$root" = "$top/collapsed" ]; }; then
    _code_quality_atlas_git "$root" rev-parse HEAD
    return 0
  fi

  records="${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/plugins/installed_plugins.json"
  if [ -f "$records" ] && command -v jq >/dev/null 2>&1; then
    sha="$(jq -r --arg given "${1%/}" --arg real "$root" '
      [.plugins[]?[]? | select(.installPath == $given or .installPath == $real)
        | .gitCommitSha // empty] | unique | select(length == 1)[0]
    ' "$records" 2>/dev/null)"
  fi
  if [ -z "${sha:-}" ]; then
    name="${root##*/}"
    case "$name" in
      *[!0-9a-f]* | ? | ?? | ??? | ???? | ????? | ??????) ;;
      *) sha="$name" ;;
    esac
  fi
  [ -z "${sha:-}" ] || printf '%s\n' "$sha"
}
