# shellcheck shell=bash
# SPDX-License-Identifier: MIT
# code-quality-atlas -- reads one `key: value` setting from a repo's
# .code-quality-atlas/preferences.md. The one parser for every hook that has a
# setting there: feedback-tier.sh sources it from this folder, the two
# lens-coverage hooks from here or, vendored, from their own folder
# (tooling/vendor-skills.sh --with-lens-coverage-hook copies it).
#
# _code_quality_atlas_preference FILE KEY "VALUE VALUE ..." prints the first
# `KEY: VALUE` line's value that is one of the listed ones, or nothing. Text in
# an HTML comment does not count (the template ships its examples that way), a
# trailing `# ...` note is dropped. Callers treat "nothing" as off.
#
# bash 3.2 compatible (macOS default).

_code_quality_atlas_preference() {
  local file=$1 key=$2 allowed=$3
  [ -f "$file" ] || return 0
  awk -v key="$key" -v allowed="$allowed" '
    BEGIN {
      n = split(allowed, names, " ")
      for (i = 1; i <= n; i++) known[names[i]] = 1
    }
    # A one-line comment first, so it cannot leave incomment stuck on.
    /<!--.*-->/ { next }
    /<!--/      { incomment = 1; next }
    /-->/       { incomment = 0; next }
    incomment   { next }
    {
      sub(/#.*$/, "")
      sub(/^[ \t]+/, "")
      if (index($0, key ":") != 1) next
      value = substr($0, length(key) + 2)
      gsub(/^[ \t]+|[ \t\r]+$/, "", value)
      if (value in known) { print value; exit }
    }
  ' "$file" 2>/dev/null
}
