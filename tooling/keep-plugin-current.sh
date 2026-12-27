#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# tooling/keep-plugin-current.sh
#
# Opt-in helper: keep a Claude Code plugin install current across EVERY scope.
#
# Plugin installs are git-SHA-pinned per scope in
# ~/.claude/plugins/installed_plugins.json and do NOT auto-update unless you turn
# on auto-update. An install declared in settings.json is cached the same way: a
# new session does not refresh it. This script is for a cached install you want to
# keep current without auto-update and without remembering to run
# `/plugin marketplace update` by hand. It refreshes the marketplace clone, then
# updates each install recorded there at its own scope (user, project, local),
# and says for each whether it moved.
#
# Known limit (#1490): the update compares plugin.json's `version`, not the
# commit. For a plugin whose version stays fixed, this one included, the
# installed copy stays as it was; this script then names it as behind instead of
# printing `Done.`. docs/install.md, "How updates reach you", has the reinstall
# that does move it.
#
# A Claude restart is still required to APPLY an update — this only stages the
# new version so the NEXT session is current.
#
# Usage:
#   tooling/keep-plugin-current.sh                       # default: this plugin
#   tooling/keep-plugin-current.sh <plugin@marketplace>  # any plugin
#   tooling/keep-plugin-current.sh --user-only [<p@m>]   # only the user-scope install
#
# Wire it up yourself (NOT shipped as an auto-running plugin hook — it runs
# update commands and so is deliberately left to the operator). Example: throttle
# it to ~once/day from your personal ~/.claude/settings.json SessionStart hook —
# see docs/install.md "Keeping an interactive install current" section.
#
# bash 3.2 compatible (macOS default).

set -u
# Set by a caller inside another repo, these would point every git call there.
unset GIT_DIR GIT_WORK_TREE

DEFAULT_PLUGIN="code-quality-atlas@code-quality-atlas"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
INSTALLED="$CLAUDE_DIR/plugins/installed_plugins.json"

user_only=0
plugin=""
for arg in "$@"; do
  case "$arg" in
    --user-only) user_only=1 ;;
    -h|--help)
      # Print the leading comment header (after shebang + SPDX), stripping "# ".
      # Reads until the first non-comment line, so there's no line range to keep
      # in sync as the header grows.
      awk 'NR<=2 {next} /^#/ {sub(/^# ?/, ""); print; next} {exit}' "$0"
      exit 0 ;;
    -*) printf 'Error: unknown option: %s\n' "$arg" >&2; exit 2 ;;
    *) plugin="$arg" ;;
  esac
done
[ -n "$plugin" ] || plugin="$DEFAULT_PLUGIN"

# marketplace is the part after the '@' (the marketplace name the plugin came from)
marketplace="${plugin#*@}"
if [ "$marketplace" = "$plugin" ]; then
  printf 'Error: expected <plugin@marketplace>, got: %s\n' "$plugin" >&2
  exit 2
fi

check_requirements() {
  local missing=0 bin
  for bin in claude jq; do
    if ! command -v "$bin" >/dev/null 2>&1; then
      printf 'Error: required command not found: %s\n' "$bin" >&2
      missing=1
    fi
  done
  return "$missing"
}
check_requirements || exit 1

# Single-instance guard (#389 dees-bot finding): the recommended SessionStart
# wiring in docs/install.md now writes its throttle stamp only after this
# script exits 0 (fixing a silent-failure bug), which widens the window
# during which several session starts in quick succession could each see a
# stale/missing stamp and launch their own concurrent run -- racing `claude
# plugin update` invocations and git operations against the same marketplace
# clone. `mkdir` is atomic even across processes/machines sharing $CLAUDE_DIR,
# and portable to bash 3.2/macOS with no extra dependency (no flock there).
# Best-effort only: a lock left behind by a killed process blocks future runs
# until removed by hand -- an accepted trade-off over the alternative (no
# guard at all).
# A nonzero exit here matters, not just for this script's own caller: the
# recommended SessionStart wrapper only writes its throttle stamp when this
# script exits 0, specifically so a run that did NOT complete an update never
# resets the throttle (issue #389 CodeRabbit round-2 finding -- an earlier
# version of this guard exited 0 on lock contention, which meant a session
# that merely detected another run in progress would still stamp the
# throttle on the wrapper's behalf, exactly the silent-reset bug the wrapper
# fix was meant to close, just moved here instead).
LOCK_DIR="$CLAUDE_DIR/.keep-plugin-current.lock"
if ! mkdir -p "$CLAUDE_DIR" 2>/dev/null; then
  printf 'Error: could not create %s\n' "$CLAUDE_DIR" >&2
  exit 1
fi
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  printf 'Error: another keep-plugin-current.sh run appears to be in progress (%s exists) -- skipping to avoid racing it. If no run is actually active (e.g. a previous run was killed), remove %s and retry.\n' "$LOCK_DIR" "$LOCK_DIR" >&2
  exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

# Each `claude` call can fail (network, auth, a bad scope). Track that instead of
# letting the final success line print unconditionally — an operator who restarts
# on a false "Done" would still be on the old version. We deliberately do NOT use
# `set -e`: one failing project scope must not abort the remaining updates.
fail=0

# One line per install to update: scope, project path (empty at user scope) and
# commit, split by a character no path holds. Capture jq's output (and, on
# failure, its stderr) first so its exit status is known: a malformed file must
# fail the run, never read as "no installs" (#389).
SEP=$'\x1f'
read_installs() {
  jq -r --arg k "$plugin" --argjson user_only "$user_only" --arg sep "$SEP" '
    .plugins[$k][]? | select($user_only == 0 or .scope == "user")
    | [.scope, .projectPath // "", .gitCommitSha // ""] | join($sep)
  ' "$INSTALLED" 2>&1
}

installs=""
if [ -f "$INSTALLED" ] && ! installs="$(read_installs)"; then
  printf 'Error: could not read the installs from %s: %s\n' "$INSTALLED" "$installs" >&2
  exit 1
fi
if [ -z "$installs" ]; then
  printf 'Nothing to update: %s is not installed%s.\n' "$plugin" \
    "$([ "$user_only" -eq 0 ] || printf ' at user scope')"
  exit 0
fi

printf 'Refreshing marketplace %s…\n' "$marketplace"
claude plugin marketplace update "$marketplace" \
  || { printf '  Error: marketplace refresh failed\n' >&2; fail=1; }

# The commit an up-to-date install is at. Empty when it cannot be told (no git,
# or a marketplace that is not a clone).
marketplace_head=""
clone="$(jq -r --arg m "$marketplace" '.[$m].installLocation // empty' \
  "$CLAUDE_DIR/plugins/known_marketplaces.json" 2>/dev/null)"
[ -n "$clone" ] || clone="$CLAUDE_DIR/plugins/marketplaces/$marketplace"
if [ -e "$clone/.git" ]; then
  marketplace_head="$(git -C "$clone" rev-parse HEAD 2>/dev/null)"
fi

# Whether commit $1 can be compared with it: a plugin whose marketplace entry
# names another repo is recorded at a commit of that repo, not of the clone.
in_marketplace() {
  [ -n "$marketplace_head" ] && git -C "$clone" cat-file -e "$1^{commit}" 2>/dev/null
}

changed=0
unchanged=0
behind=0
unknown=0
while IFS="$SEP" read -r scope proj old_sha; do
  where="$scope scope${proj:+: $proj}"
  if [ -n "$proj" ] && [ ! -d "$proj" ]; then
    printf 'skipped (project path missing): %s\n' "$proj" >&2
    continue
  fi
  printf 'Updating %s (%s)…\n' "$plugin" "$where"
  # </dev/null: the loop's own input must not be read by claude.
  if ! ( cd "${proj:-.}" && claude plugin update "$plugin" --scope "$scope" </dev/null ); then
    printf '  Error: update failed (%s)\n' "$where" >&2
    fail=1
    continue
  fi
  new_sha="$(read_installs | while IFS="$SEP" read -r s p sha; do
    if [ "$s" = "$scope" ] && [ "$p" = "$proj" ]; then printf '%s' "$sha"; break; fi
  done)"
  if [ -z "$new_sha" ]; then
    printf '  Cannot tell whether it moved: no commit is recorded for it.\n' >&2
    unknown=$((unknown + 1))
  elif in_marketplace "$new_sha" && [ "$new_sha" != "$marketplace_head" ]; then
    printf '  Still behind (%s): installed %.12s, marketplace %.12s.\n' "$where" "$new_sha" "$marketplace_head" >&2
    behind=$((behind + 1))
  elif [ "$new_sha" != "$old_sha" ]; then
    printf '  Updated: %.12s -> %.12s\n' "${old_sha:-unknown}" "$new_sha"
    changed=$((changed + 1))
  elif [ "$new_sha" = "$marketplace_head" ]; then
    printf '  Already current (%.12s).\n' "$new_sha"
    unchanged=$((unchanged + 1))
  else
    printf '  Did not move (%.12s); cannot tell whether there is a newer one: the marketplace clone has no such commit to compare.\n' "$new_sha" >&2
    unknown=$((unknown + 1))
  fi
done <<< "$installs"

if [ "$fail" -ne 0 ]; then
  printf 'Error: one or more updates failed -- you may still be on the old version (see errors above).\n' >&2
  exit 1
fi
if [ "$behind" -ne 0 ]; then
  # Not a failure: running this again would not move it, so the documented
  # once-a-day wrapper may write its stamp.
  printf 'Not current: %s install(s) above did not move. Uninstall and reinstall them; see docs/install.md, "How updates reach you".\n' "$behind" >&2
fi
if [ "$unknown" -ne 0 ]; then
  printf 'Cannot tell whether %s install(s) above are current. Restart Claude in case an update was staged.\n' "$unknown" >&2
fi
[ "$((behind + unknown))" -eq 0 ] || exit 0
if [ "$changed" -ne 0 ]; then
  printf 'Done. Restart Claude to apply staged updates.\n'
elif [ "$unchanged" -ne 0 ]; then
  printf 'Already current; nothing to apply.\n'
else
  printf 'Nothing updated: no install of %s has a project folder that still exists.\n' "$plugin" >&2
fi
