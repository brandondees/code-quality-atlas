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
# trailing `# ...` note is dropped, and a list mark (`-`, `*`) before
# the key or quotes around the value make no difference. Callers treat "nothing"
# as off; a line that is there but has no listed value says so on stderr (#1551).
#
# bash 3.2 compatible (macOS default).

_code_quality_atlas_preference() {
  local file=$1 key=$2 allowed=$3
  [ -r "$file" ] || return 0
  awk -v key="$key" -v allowed="$allowed" '
    BEGIN {
      n = split(allowed, names, " ")
      for (i = 1; i <= n; i++) known[names[i]] = 1
    }
    {
      # Keep only what is outside HTML comments, however many a line holds.
      rest = $0; line = ""
      while (rest != "") {
        if (incomment) {
          at = index(rest, "-->")
          if (!at) break
          rest = substr(rest, at + 3); incomment = 0
        } else {
          at = index(rest, "<!--")
          if (!at) { line = line rest; break }
          line = line substr(rest, 1, at - 1)
          rest = substr(rest, at + 4); incomment = 1
        }
      }
      sub(/#.*$/, "", line)
      sub(/^[ \t]*([-*][ \t]+)?/, "", line)
      if (index(line, key ":") != 1) next
      value = substr(line, length(key) + 2)
      gsub(/^[ \t]+|[ \t\r]+$/, "", value)
      if (value ~ /^".*"$/ || value ~ /^\047.*\047$/) value = substr(value, 2, length(value) - 2)
      if (value in known) { found = 1; print value; exit }
      if (!misread) misread = key ": " value
    }
    END {
      if (misread && !found)
        printf "code-quality-atlas: \"%s\" in %s is not one of: %s. Treated as off.\n", misread, FILENAME, allowed > "/dev/stderr"
    }
  ' "$file"
}
