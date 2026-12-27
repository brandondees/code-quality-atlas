#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# code-quality-atlas PostToolUse(Read|Skill) hook -- lens-coverage tracker
# (#357, Q23).
#
# Records, per session, which lens bundles have actually been read/loaded
# this run, in either of two ways a session can do that:
#   - the Skill tool, invoking a lens directly by name (the standalone
#     form's primary path -- and this repo's own self-vendored
#     configuration, per round-1 review on PR #398: every lens this repo's
#     own reviews resolve goes through Skill, never Read)
#   - the Read tool, on .../reference/lenses/<lens>/body.md (a collapsed
#     entrypoint's on-demand load) or .../skills/<lens>/SKILL.md (reading a
#     standalone lens's file directly instead of invoking it as a skill)
# This is the evidence half of the gate: gate-lens-coverage.sh (its
# PreToolUse companion) blocks a review post that attributes a finding to a
# lens this file never recorded as read -- the mechanical version of #357's
# fix, checked by the harness instead of trusted from the reviewer's own
# self-report.
#
# Registered with TWO separate matchers, both pointing at this same script:
# "Read" and "Skill" (mirroring how ../log-skill-invocation.sh is already
# registered on "Skill" specifically, proving Skill is matchable as its own
# tool name, distinct from Read). Each fires once per matching tool call and
# receives that call's hook JSON on stdin: {session_id, tool_name,
# tool_input: {file_path, ...} | {skill, args, ...}, ...} -- tool_input's
# shape depends on which tool actually fired, so this script branches on
# tool_name to know which shape to expect.
#
# Scope, stated plainly: this still doesn't see the cross-repo GitHub-API-
# fetch fallback (docs/runbooks/pr-review-automation.md -- when a repo has
# neither vendored skills nor account skills enabled), which fetches lens
# content via mcp__github__get_file_contents, a third tool this hook does
# not match -- gate-lens-coverage.sh fails open in that case (see its own
# header). Covering that path is a follow-up: match this hook on that tool
# too, keyed on its path argument.
#
# Writes nothing unless the repo turned the gate on (`lens-coverage-gate: on`
# in .code-quality-atlas/preferences.md), and then records only this suite's
# own skills (#1548). Turning the gate on in the middle of a session starts
# with no records, which the gate lets pass.
#
# Always exits 0 -- this hook only records evidence, it never blocks. A
# missing jq, an unwritable state dir, or malformed input degrades to "don't
# record this one," same discipline as ../log-skill-invocation.sh.
#
# bash 3.2 compatible (macOS default), matching tooling/keep-plugin-current.sh.

set -u

input="$(cat)"   # drain stdin unconditionally so the caller never blocks on a full pipe

# Anchor to the project root via $CLAUDE_PROJECT_DIR when the harness sets
# it (round-4 CodeRabbit review) -- a hook can run with a working directory
# other than the project root, and this and gate-lens-coverage.sh must
# agree on the same paths regardless. Falls back to the cwd when unset.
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
command -v _code_quality_atlas_preference >/dev/null || exit 0
[ "$(_code_quality_atlas_preference "$project_dir/.code-quality-atlas/preferences.md" lens-coverage-gate "on off")" = on ] || exit 0

command -v jq >/dev/null 2>&1 || exit 0

session_id="$(printf '%s' "$input" | jq -r '.session_id // empty' 2>/dev/null)"
[ -n "$session_id" ] || exit 0
# Defense in depth (Copilot review, PR #398, originally against the sibling
# gate-lens-coverage.sh -- same interpolation-into-a-path pattern here).
# session_id is harness-supplied, not attacker-controlled in this hook's
# actual threat model, but reject anything outside a safe charset before it
# reaches a path rather than trust that shape by assumption.
case "$session_id" in
  *[!A-Za-z0-9_-]*) exit 0 ;;
esac

tool_name="$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)"

lens=""
case "$tool_name" in
  Skill)
    # {skill, args, ...} -- the skill name IS the lens slug for a standalone
    # lens invoked directly.
    lens="$(printf '%s' "$input" | jq -r '.tool_input.skill // empty' 2>/dev/null)"
    ;;
  Read)
    file_path="$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty' 2>/dev/null)"
    [ -n "$file_path" ] || exit 0
    # Match either shape a lens bundle can be Read from:
    #   .../reference/lenses/<lens>/body.md -- collapsed entrypoint, on-demand load
    #   .../skills/<lens>/SKILL.md          -- standalone, read directly instead of via Skill
    case "$file_path" in
      # Both branches need a no-prefix variant too: a path can legitimately
      # start at "reference/lenses/..." or "skills/..." with nothing before
      # it (e.g. this repo's own top-level skills/<lens>/SKILL.md), not only
      # nested under some other prefix like .claude/ or
      # collapsed/skills/<entrypoint>/.
      reference/lenses/*/body.md | */reference/lenses/*/body.md)
        lens="${file_path%/body.md}"
        lens="${lens##*/reference/lenses/}"
        lens="${lens#reference/lenses/}"
        ;;
      skills/*/SKILL.md | */skills/*/SKILL.md)
        lens="${file_path%/SKILL.md}"
        lens="${lens##*/skills/}"
        lens="${lens#skills/}"
        ;;
      *)
        exit 0   # not a lens file -- nothing to record
        ;;
    esac
    ;;
  *)
    exit 0   # neither tool this hook is registered for -- shouldn't happen, but no-op rather than guess
    ;;
esac
[ -n "$lens" ] || exit 0

# Normalize and validate before this ever reaches the state file (round-4
# CodeRabbit review, PR #398):
#   - A plugin-installed lens's Skill invocation carries a `<plugin>:`
#     prefix (e.g. this repo's own plugin, installed rather than vendored,
#     is invoked as `code-quality-atlas:hunting-silent-failures`) -- strip
#     up to the last colon so only the bare slug is ever recorded, matching
#     what gate-lens-coverage.sh's citation parser looks for.
#   - Collapse a leading "./" path segment the case patterns above don't
#     strip on their own (e.g. skills/./checking-restraint/SKILL.md).
#   - Reject anything left that isn't lowercase-letters/digits/hyphens --
#     every real lens name in this suite, and the exact shape
#     gate-lens-coverage.sh's own known-lens pattern expects -- rather than
#     write untrusted-shaped content (an embedded newline, say) into a file
#     that hook treats as a trusted audit record.
lens="${lens##*:}"
lens="${lens#./}"
case "$lens" in
  *[!a-z0-9-]*) exit 0 ;;
esac
[ -n "$lens" ] || exit 0

# Any other skill, or another repo's skills/<name>/SKILL.md, is not this hook's
# business. The suite's own skills that are not lenses do count: they are never
# cited, but a session that loaded only the router and then credits a lens is
# what the gate is for, and the gate passes a session with no record at all.
case "$lens" in
  choosing-review-lenses | grounding-review-in-tool-output | synthesizing-review-findings) ;;
  reviewing-a-change | auditing-a-repository | reviewing-a-decision | reviewing-an-artifact) ;;
  *) grep -Fxq -- "$lens" "$hook_dir/lenses.txt" 2>/dev/null || exit 0 ;;
esac

state_dir="$project_dir/.claude/.atlas-lens-coverage"
state_file="$state_dir/$session_id.txt"
# A cloned repo can ship any of these as a link out of the tree; same check as
# ../lib/feedback-tier.sh makes for its log.
if [ -L "$project_dir/.claude" ] || [ -L "$state_dir" ] || [ -L "$state_file" ]; then
  printf 'atlas-lens-coverage: refusing to write %s (it or its folder is a symlink); this read was not recorded.\n' "$state_file" >&2
  exit 0
fi
mkdir -p "$state_dir" 2>/dev/null || exit 0

# One lens slug per line; dedupe on write so the gate hook stays a plain
# `grep -Fxq` with no need to de-duplicate on read.
if ! grep -Fxq "$lens" "$state_file" 2>/dev/null; then
  printf '%s\n' "$lens" >> "$state_file" 2>/dev/null
fi

exit 0
