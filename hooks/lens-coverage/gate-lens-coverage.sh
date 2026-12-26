#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# code-quality-atlas PreToolUse hook -- lens-coverage gate (#357, Q23).
#
# Blocks a review post that attributes a finding to a lens whose body.md/
# SKILL.md was never loaded (via Skill or Read) this session -- see
# track-lens-reads.sh, the PostToolUse(Read|Skill) companion that builds
# the evidence this hook checks against. This exists because #357 found a
# live session that loaded one
# lens's bundle and fabricated findings for several more, styled from their
# one-line routing-table descriptions rather than their actual checklists --
# and nothing caught it, because the only "coverage" claim in play was the
# reviewer's own say-so.
#
# Registered with a matcher covering the tool(s) that actually post review
# content, e.g.:
#   mcp__github__pull_request_review_write|mcp__github__add_comment_to_pending_review
# KEEP THAT MATCHER IN SYNC with whatever GitHub MCP server/tool names the
# reviewing session actually uses -- this is a stated, known limitation, not
# a silent one: a differently-named posting tool is simply not gated.
#
# Design choices, stated explicitly:
#   - Infra failure (no jq, malformed hook JSON, no state file yet because no
#     lens has been read at all) fails OPEN -- exit 0, never block on our own
#     breakage or on a repo where lens content isn't vendored/available
#     locally (see track-lens-reads.sh's stated scope gap for the GitHub-API-
#     fetch fallback case). With the gate on, a missing jq or lens list says
#     so on stderr: the repo asked for a check it is not getting.
#   - A cited name counts only if it is one of this suite's lenses, read from
#     lenses.txt beside this script (generated from skills/manifest.yaml by
#     tooling.cli generate) -- never from the skill folders on this machine:
#     a plugin install keeps those outside the project, and a repo's own
#     skill named `docs` made "fix(docs)" read as a citation (#1549).
#   - Only a clean, positive signal -- a real lens slug cited with zero
#     matching recorded read -- fails CLOSED (exit 2, blocking the tool call,
#     per Claude Code's PreToolUse blocking contract), with the reason on
#     stderr so the agent can self-correct: load the missing bundle, or drop
#     the attribution if the finding didn't actually come from that lens.
#
# Opt-in and off by default, deliberately -- unlike the telemetry hooks
# (log-skill-invocation.sh, queue-session-retro.sh) which only ever no-op or
# log, THIS hook can block a real tool call, and it hasn't been through this
# repo's own eval-first bar (D8) the way a shipped lens has -- five manual
# scenarios during drafting, no adversarial/cross-model gate. Mirrors the
# Q17/D17 precedent (stage 1 approved, later stages held for evidence): ship
# it inert, let a repo turn it on deliberately, promote to on-by-default only
# once it's run for real without false blocks. Turn on with a
# `lens-coverage-gate: on` line in `.code-quality-atlas/preferences.md`.
#
# bash 3.2 compatible (macOS default), matching tooling/keep-plugin-current.sh.

set -u

input="$(cat)"

# Anchor every project-relative path below to $CLAUDE_PROJECT_DIR when the
# harness sets it (round-4 CodeRabbit review, PR #398) -- a hook can run
# with a working directory other than the project root, and this and
# track-lens-reads.sh must agree on the same state path regardless. Falls
# back to the existing cwd-relative behavior when unset, so every
# already-verified path (this repo's own tests included, which never set
# it) is unaffected.
project_dir="${CLAUDE_PROJECT_DIR:-.}"

hook_dir="$(dirname -- "$0")"
# Beside this script in a vendored copy, in ../lib in the plugin.
for lib in "$hook_dir/preference.sh" "$hook_dir/../lib/preference.sh"; do
  if [ -f "$lib" ]; then
    # shellcheck source=../lib/preference.sh
    source "$lib"
    break
  fi
done
if ! command -v _code_quality_atlas_preference >/dev/null; then
  printf 'atlas-lens-coverage: %s/preference.sh is missing; this post was not checked.\n' "$hook_dir" >&2
  exit 0
fi
# opt-in, default off -- see this header
[ "$(_code_quality_atlas_preference "$project_dir/.code-quality-atlas/preferences.md" lens-coverage-gate "on off")" = on ] || exit 0

lens_list="$hook_dir/lenses.txt"
if ! command -v jq >/dev/null 2>&1; then
  printf 'atlas-lens-coverage: the gate is on, but jq is not on PATH; this post was not checked.\n' >&2
  exit 0
fi
if [ ! -s "$lens_list" ]; then
  printf 'atlas-lens-coverage: the gate is on, but %s is missing; this post was not checked.\n' "$lens_list" >&2
  exit 0
fi

session_id="$(printf '%s' "$input" | jq -r '.session_id // empty' 2>/dev/null)"
[ -n "$session_id" ] || exit 0
# Defense in depth (Copilot review, PR #398): session_id is interpolated
# straight into a filesystem path below. It's harness-supplied, not
# attacker-controlled in the threat models this hook actually runs under --
# but reject anything outside a safe charset before it ever reaches a path,
# rather than trust that shape by assumption. A rejected session_id is the
# same as an empty one: fail open, this hook only records/gates evidence.
case "$session_id" in
  *[!A-Za-z0-9_-]*) exit 0 ;;
esac

state_file="$project_dir/.claude/.atlas-lens-coverage/$session_id.txt"
# No reads recorded yet this session: nothing to check against, and the
# common case on a repo where the suite isn't vendored/enabled locally at
# all. Fail open rather than block every review on an environment gap this
# hook didn't create.
[ -f "$state_file" ] || exit 0

# Every string leaf anywhere in tool_input, regardless of which posting
# tool's shape this is -- a single inline comment's `body`, a batch
# `comments[]`, or a full review `body` -- so this doesn't need to know each
# posting tool's exact schema.
posted_text="$(printf '%s' "$input" | jq -r '[.tool_input | .. | strings] | join("\n")' 2>/dev/null)"
[ -n "$posted_text" ] || exit 0

# The finding-line convention (skills/synthesizing-review-findings/examples.md):
# "... (lens-slug)", or several for a finding more than one lens raised. Take
# every bracketed group (and what is left of an outer one without its inner
# one), split it as a list, cut a note after a colon or a dash, then keep only
# the items that are exactly a lens name. A slash splits only with spaces around
# it, so a path is no citation.
one_line="$(printf '%s' "$posted_text" | tr '\n' ' ')"
cited_lenses="$(
  printf '%s\n' "$one_line" "$(printf '%s' "$one_line" | sed 's/([^()]*)//g')" \
    | grep -oE '\([^()]*\)' \
    | sed -E 's/[()`*]//g; s: (and|/) :,:g' \
    | tr ',;+&' '\n' \
    | sed -E 's/(:| - | – | — ).*$//; s/^[[:space:]]+//; s/[[:space:]]+$//' \
    | grep -Fx -f "$lens_list" \
    | sort -u
)"
[ -n "$cited_lenses" ] || exit 0   # nothing that resolves to a real lens -- e.g. a plain ACK comment

read_lenses="$(cat "$state_file" 2>/dev/null)"

missing=""
while IFS= read -r slug; do
  [ -n "$slug" ] || continue
  if ! printf '%s\n' "$read_lenses" | grep -Fxq "$slug"; then
    missing="$missing $slug"
  fi
done <<EOF
$cited_lenses
EOF

if [ -n "$missing" ]; then
  printf 'atlas-lens-coverage: this post attributes finding(s) to%s, but that lens'"'"'s body.md/SKILL.md was never loaded this session. Load reference/lenses/<lens>/body.md, invoke skills/<lens>/SKILL.md as a Skill, or Read it directly, for each lens before attributing a finding to it, or drop the attribution if the finding did not actually come from that lens'"'"'s checklist. If the post only lists lenses that did not run, write that list without brackets: a lens name in brackets reads as an attribution.\n' "$missing" >&2
  exit 2
fi

exit 0
