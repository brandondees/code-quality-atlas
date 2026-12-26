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
#   2. the commit Claude Code recorded for this install path (needs jq);
#   3. the cache folder's own name, when it is a commit prefix.
#
# bash 3.2 compatible (macOS default).

_code_quality_atlas_build_id() {
  local root top sha records name
  root="$(cd -- "$1" 2>/dev/null && pwd -P)" || return 0
  top="$(git -C "$root" rev-parse --show-toplevel 2>/dev/null)"
  if [ -n "$top" ] && { [ "$root" = "$top" ] || [ "$root" = "$top/collapsed" ]; }; then
    git -C "$root" rev-parse HEAD 2>/dev/null
    return 0
  fi

  records="${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/plugins/installed_plugins.json"
  if [ -f "$records" ] && command -v jq >/dev/null 2>&1; then
    sha="$(jq -r --arg given "${1%/}" --arg real "$root" '
      [.plugins[]?[]? | select(.installPath == $given or .installPath == $real)
        | .gitCommitSha // empty][0] // empty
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
