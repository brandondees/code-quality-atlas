#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# tooling/vendor-skills.sh
#
# Vendor the suite's skills into a TARGET repo's .claude/skills/ so they load in
# that repo's Claude Code sessions — including web/cloud, where marketplace plugins
# do NOT load (see docs/distribution.md). Committing the bodies is the one path the
# cloud docs confirm ("skills committed to the cloned repository"); it fetches
# nothing at runtime.
#
# Copies each skill's runtime resources — SKILL.md, reference/, examples.md — and
# excludes the dev-only evals/. Idempotent: re-running refreshes in place. A marker
# (.claude/skills/.atlas-vendored) records which skills this tool placed and the
# source commit, so --prune can safely remove only previously-vendored skills that
# have since left the suite — never the target repo's own skills.
#
# The vendored content (docs/ and skills/, per LICENSE) is CC BY 4.0, which
# requires attribution on redistribution — satisfied by a link back to this
# repository. Each run writes/refreshes a NOTICE file alongside the vendored
# skills so that attribution travels with the copy.
#
# Usage:
#   tooling/vendor-skills.sh <target-repo-dir>               # vendor/refresh
#   tooling/vendor-skills.sh <target-repo-dir> --collapsed   # vendor the 4 collapsed entrypoints instead
#   tooling/vendor-skills.sh <target-repo-dir> --prune       # also drop stale vendored skills
#   tooling/vendor-skills.sh <target-repo-dir> --force       # overwrite a colliding non-vendored dir
#   tooling/vendor-skills.sh <target-repo-dir> --dry-run     # report what would happen, touch nothing
#   tooling/vendor-skills.sh <target-repo-dir> --uninstall   # remove everything this tool vendored, and stop
#   tooling/vendor-skills.sh <target-repo-dir> --with-lens-coverage-hook
#                                                             # also vendor the #357/Q23
#                                                             # lens-coverage enforcement hook
#
# After running, review and commit the .claude/skills/ changes in the target repo.
#
# bash 3.2 compatible (macOS default).

set -euo pipefail

# check_requirements/repo_root/collect_skill_names (issue #392).
# shellcheck source=lib/skills-common.sh
source "$(cd "$(dirname "$0")" && pwd)/lib/skills-common.sh"

REQUIRED_PROGRAMS=("git")

TARGET=""
PRUNE=0
FORCE=0
DRY_RUN=0
UNINSTALL=0
WITH_LENS_COVERAGE_HOOK=0
# Set when the hook was asked for but refused: the skills are still finished, and
# the run ends non-zero.
LENS_COVERAGE_HOOK_REFUSED=0
SUBDIR=".claude/skills"
MARKER_NAME=".atlas-vendored"
# Where the attribution files go when the target repo has its own under the
# usual names (write_attribution).
OWN_NOTICE_NAME="NOTICE-code-quality-atlas.md"
OWN_LICENSE_NAME="LICENSE-CC-BY-4.0-code-quality-atlas"
# Bumped only if the marker's line shape changes in a way an older reader
# would misparse (#377) -- the per-line `[a-z0-9-]+` validation below is the
# actual safety net for that; this is a secondary, explicit signal.
MARKER_FORMAT=1
# Which tree to vendor: the 49 standalone skills (default) or the 4 collapsed
# entrypoints (--collapsed).
SKILLS_SUBDIR="skills"
# Destination for --with-lens-coverage-hook's two scripts, relative to the
# target repo root. Deliberately NOT under .claude/skills/ (SUBDIR) — that
# tree's contents are Skill-tool-loaded bundles governed by the
# .atlas-vendored marker/--prune machinery above; the hook scripts are
# neither, so they get their own destination and their own (much simpler)
# no-prune vendoring below.
HOOK_SUBDIR=".claude/hooks/lens-coverage"

usage() {
  cat <<'EOF'
Usage: tooling/vendor-skills.sh <target-repo-dir> [--collapsed] [--prune] [--force] [--dry-run] [--uninstall] [--with-lens-coverage-hook]

Copies skills/<name>/{SKILL.md, reference/, examples.md} (no evals/) into
<target-repo-dir>/.claude/skills/<name>/. Run the clone's script from any
directory; pass the OTHER repo as the argument ("." for the current directory).

Arguments:
  target-repo-dir   Repo to vendor the suite into (its .claude/skills/ is written)

Options:
  --collapsed   Vendor the 4 collapsed entrypoints (collapsed/skills/) instead of
                the 49 standalone skills (skills/)
  --prune       Remove skills previously vendored by this tool that are no longer
                in the suite (safe: only touches names recorded in the marker)
  --force       Overwrite a target directory at a colliding skill name even if
                it wasn't vendored by a prior run of this tool (default: skip
                it with a warning and a non-zero exit; see the marker check
                in vendor_one)
  --dry-run     Report what would be vendored/pruned/skipped without writing,
                deleting, or overwriting anything
  --uninstall   Remove every skill this tool previously vendored into the
                target (from the .atlas-vendored marker), plus the marker,
                NOTICE.md, and LICENSE-CC-BY-4.0 it wrote -- and stop there;
                no vendoring runs in the same invocation. Only removes a
                directory that still carries this tool's generated-marker
                comment (same ownership check --prune uses; pass --force to
                remove a name the marker lists but that check rejects). Does
                NOT retract --with-lens-coverage-hook's separate wiring into
                the target's .claude/settings.json (that flag has no
                --prune/--uninstall equivalent yet -- remove the
                PostToolUse(Read)/PostToolUse(Skill)/PreToolUse entries and
                .claude/hooks/lens-coverage/ by hand). Combine with
                --dry-run to preview.
  --with-lens-coverage-hook
                Also vendor the #357/Q23 lens-coverage enforcement hook: two
                scripts copied to .claude/hooks/lens-coverage/, plus
                PostToolUse(Read)/PostToolUse(Skill)/PreToolUse hook wiring
                merged (not clobbered) into the target repo's
                .claude/settings.json.
                Explicit opt-in, separate from the hook's OWN opt-in
                enforcement gate (a `lens-coverage-gate: on` line in the
                target repo's .code-quality-atlas/preferences.md) --
                writing hook execution into a consumer's settings.json is a
                more sensitive action than copying skill markdown, so this
                is never vendored implicitly. Requires jq. No --prune
                equivalent yet: turning this flag off on a later run does
                NOT retract already-vendored hook wiring (see
                vendor_lens_coverage_hook's own header).
  -h, --help    Show this help

External tools:
  git
  jq   (only required when --with-lens-coverage-hook is passed)

Examples:
  tooling/vendor-skills.sh ~/code/my-service
  tooling/vendor-skills.sh ~/code/my-service --dry-run
  tooling/vendor-skills.sh ~/code/my-service --prune
  tooling/vendor-skills.sh ~/code/my-service --uninstall
  tooling/vendor-skills.sh ~/code/my-service --with-lens-coverage-hook
EOF
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --collapsed) SKILLS_SUBDIR="collapsed/skills" ;;
      --prune) PRUNE=1 ;;
      --force) FORCE=1 ;;
      --dry-run) DRY_RUN=1 ;;
      --uninstall) UNINSTALL=1 ;;
      --with-lens-coverage-hook) WITH_LENS_COVERAGE_HOOK=1 ;;
      -h | --help)
        usage
        exit 0
        ;;
      -*)
        printf 'Error: Unknown option: %s\n\n' "$1" >&2
        usage >&2
        exit 1
        ;;
      *)
        if [ -n "$TARGET" ]; then
          printf 'Error: unexpected extra argument: %s\n\n' "$1" >&2
          usage >&2
          exit 1
        fi
        TARGET=$1
        ;;
    esac
    shift
  done

  if [ -z "$TARGET" ]; then
    printf 'Error: a target repo directory is required.\n\n' >&2
    usage >&2
    exit 1
  fi
  if [ ! -d "$TARGET" ]; then
    printf 'Error: target is not a directory: %s\n' "$TARGET" >&2
    exit 1
  fi
  # Made absolute here, before main() changes directory to the suite's root: a
  # relative target means a folder under the caller's directory (#1553).
  # Physical, so a symlink to the suite's own clone still compares equal to it.
  TARGET=$(CDPATH='' cd -- "$TARGET" && pwd -P)
}

# repo_root and collect_skill_names come from lib/skills-common.sh (sourced
# above).

contains() {
  local needle=$1
  shift
  local item
  for item in "$@"; do
    [ "$item" = "$needle" ] && return 0
  done
  return 1
}

# #377: confirms $target's parent directory really resolves to $dest_root
# before anything deletes it -- defense in depth alongside the marker-line
# validation below (is_bare_skill_name), independent of it: if a future
# edit ever weakens or removes that validation, this still refuses to
# delete outside dest_root rather than trusting the string concatenation
# that built $target. Aborts loudly rather than deleting anything on any
# resolution failure or mismatch.
confirm_child_of_dest_root() {
  local target=$1 dest_root=$2
  local parent
  parent=$(cd "$(dirname -- "$target")" 2>/dev/null && pwd -P) || {
    printf 'Error: refusing to delete %s -- cannot resolve its parent directory.\n' "$target" >&2
    return 1
  }
  local resolved_root
  resolved_root=$(cd "$dest_root" 2>/dev/null && pwd -P) || {
    printf 'Error: refusing to delete %s -- cannot resolve dest root %s.\n' "$target" "$dest_root" >&2
    return 1
  }
  if [ "$parent" != "$resolved_root" ]; then
    printf 'Error: refusing to delete %s -- its resolved parent (%s) is not %s.\n' \
      "$target" "$parent" "$resolved_root" >&2
    return 1
  fi
}

# #377: a marker line must be a bare skill name (the manifest's own name
# shape) -- anything else (a path, a traversal segment like "../../victim",
# a future field an older copy of this script doesn't understand) is dropped
# with a warning rather than fed into OLD_NAMES, where it would otherwise
# reach the --prune `rm -rf` below or the vendor_one collision check.
is_bare_skill_name() {
  case "$1" in
    '' | *[!a-z0-9-]*) return 1 ;;
    *) return 0 ;;
  esac
}

# #377 review (CodeRabbit, Copilot): the marker is target-repo content this
# tool does not fully trust (is_bare_skill_name above only rules out a
# malformed *shape* like a traversal segment) -- a well-formed but falsely
# claimed name (e.g. "checking-restraint" listed in the marker for a
# directory this tool never actually vendored) still passed the collision
# check in vendor_one and the --prune loop unmodified. Independent evidence
# that a directory really is this tool's own output: its SKILL.md carries
# the exact generated-marker comment append_generated_marker writes, which
# nothing but this script has reason to write. A directory recorded in the
# marker but missing that comment is treated as NOT owned by this tool,
# regardless of what the marker claims.
is_tool_vendored_skill_dir() {
  local dest=$1
  [ -f "$dest/SKILL.md" ] || return 1
  grep -qF '<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh' "$dest/SKILL.md" 2>/dev/null
}

# #377: the target repo a maintainer runs this against, and the state of
# .claude/skills/ inside it, are exactly what this tool deletes or overwrites
# -- not only under --prune/--force. An ordinary refresh already does
# `rm -rf` + recreate for every tool-owned skill directory in vendor_one, so
# the risk described below isn't confined to those two flags (Copilot review
# on PR #400: the original wording undersold this). Warn, never abort --
# some legitimate targets (e.g. a scratch directory in a test) aren't git
# working trees at all -- so the run isn't silent about the two things that
# would otherwise make a bad delete or overwrite unrecoverable.
check_target_git_state() {
  local abs_target=$1 subdir=$2
  if ! git -C "$abs_target" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    printf 'Warning: %s does not look like a git working tree -- there is no version-control safety net if this run deletes or overwrites something unexpected (every tool-owned skill directory is recreated on refresh; --prune and --force widen what counts as tool-owned further).\n' "$abs_target" >&2
    return 0
  fi
  if [ -n "$(git -C "$abs_target" status --porcelain -- "$subdir" 2>/dev/null)" ]; then
    printf 'Warning: %s has uncommitted changes under %s -- review them before continuing, since this tool cannot tell your own edits there from ones it is about to overwrite or delete on refresh (more so with --prune or --force).\n' \
      "$abs_target" "$subdir" >&2
  fi
}

# #377: the *source* repo's tree state and the $sha stamped into NOTICE.md/
# the marker are two separate claims that can silently disagree -- a dirty
# source tree means the content actually copied may not match what commit
# $sha's blobs contain, and an unpushed commit means the NOTICE.md link to
# github.com/.../blob/$sha/... 404s until it's pushed. Both are warnings,
# mirroring package-account-zips.sh's existing unresolvable-SHA warning
# below rather than failing the run outright.
check_source_repo_provenance() {
  local sha=$1
  git rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 0
  if [ -n "$(git status --porcelain -- "$SKILLS_SUBDIR" LICENSE-CC-BY-4.0 2>/dev/null)" ]; then
    printf 'Warning: this source repo has uncommitted changes under %s or LICENSE-CC-BY-4.0 -- the content just vendored may not match commit %s exactly.\n' "$SKILLS_SUBDIR" "$sha" >&2
  fi
  if [ "$sha" != "unknown" ] && ! git branch -r --contains "$sha" 2>/dev/null | grep -q .; then
    printf 'Warning: commit %s does not appear on any remote-tracking branch -- NOTICE.md links to a GitHub blob URL at this commit that may 404 until it is pushed.\n' "$sha" >&2
  fi
}

# Appends a trailing, do-not-edit marker to a vendored SKILL.md/examples.md —
# the two files an agent asked to "fix lens X" is actually likely to open and
# edit directly (SKILL.md is literally what the Skill tool resolves and
# loads; examples.md is the other hand-editable runtime file), unlike the
# directory-level .atlas-vendored marker / NOTICE.md that don't sit next to
# either. Appended at the very END of the file, never before SKILL.md's
# frontmatter fence, so it can never interfere with frontmatter parsing.
# reference/*.md deliberately does NOT get this — it's assembled output an
# agent has no reason to hand-edit in the first place (unlike SKILL.md/
# examples.md, which read as ordinary editable prose), so marking it would
# multiply the sync-test's stripping logic for no realistic benefit (#374
# scoped the fix to the two files agents actually edit by hand).
append_generated_marker() {
  local file=$1 name=$2 src_filename=$3
  {
    printf '\n<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh\n'
    printf '     from %s/%s/%s in code-quality-atlas.\n' "$SKILLS_SUBDIR" "$name" "$src_filename"
    printf '     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->\n'
  } >>"$file"
}

# Record $1=name in $2=dest_root's marker as soon as its SKILL.md is written
# and stamped, not only in write_marker_and_summary's full rewrite at the end
# of the run: a run that stops in between (a failed hook step, say) would
# otherwise leave a directory no rerun refreshes and no --uninstall removes
# (#1341). A run cut off before that one file is finished still leaves a
# directory only --force replaces. On a first run this is a marker with names
# and no header yet, which load_old_names reads the same way; the end-of-run
# rewrite adds the header.
record_vendored_name() {
  local name=$1 dest_root=$2
  if [ "${#OLD_NAMES[@]}" -gt 0 ] && contains "$name" "${OLD_NAMES[@]}"; then
    return 0
  fi
  printf '%s\n' "$name" >>"${dest_root:?}/$MARKER_NAME"
}

vendor_one() {
  local name=$1 dest_root=$2
  local src="$SKILLS_SUBDIR/$name"
  # Guard dest_root directly, not just the concatenated dest: "$dest_root/$name"
  # is never empty even when dest_root is (it's still "/$name"), so a dest-only
  # guard can't catch an empty dest_root widening the delete to a rooted path.
  local dest="${dest_root:?}/$name"

  # Refuse to clobber a pre-existing, non-tool-managed directory at this skill
  # name: if $dest already exists but isn't recorded in the marker from a
  # prior run of this tool (OLD_NAMES, populated by main() before this loop),
  # a target repo's own unrelated content there would otherwise be silently
  # destroyed by the unconditional `rm -rf` below (#175). --force overrides.
  # #377 review: the marker claiming a name is not enough by itself -- it's
  # target-repo content this tool doesn't fully trust, so a forged-but-valid
  # marker line also requires the directory's own SKILL.md to actually carry
  # this tool's generated-marker comment (is_tool_vendored_skill_dir) before
  # it's treated as already owned.
  if [ -e "$dest" ] && [ "$FORCE" -ne 1 ]; then
    local already_owned=1
    if [ "${#OLD_NAMES[@]}" -gt 0 ] && contains "$name" "${OLD_NAMES[@]}" && is_tool_vendored_skill_dir "$dest"; then
      already_owned=0
    fi
    if [ "$already_owned" -ne 0 ]; then
      printf 'Warning: %s already exists and was not vendored by a prior run of this tool; skipping (pass --force to overwrite it).\n' "$dest" >&2
      SKIPPED_COLLISIONS+=("$name")
      return 0
    fi
  fi

  # #377: --dry-run reports what a real run would do (including the
  # collision check above, so a skipped-due-to-collision name is reported
  # accurately) without touching the filesystem at all.
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '(dry-run) would vendor: %s\n' "$name"
    return 0
  fi

  rm -rf "${dest:?}"
  mkdir -p "$dest"
  cp "$src/SKILL.md" "$dest/SKILL.md"
  append_generated_marker "$dest/SKILL.md" "$name" "SKILL.md"
  record_vendored_name "$name" "$dest_root"
  if [ -f "$src/examples.md" ]; then
    cp "$src/examples.md" "$dest/examples.md"
    append_generated_marker "$dest/examples.md" "$name" "examples.md"
  fi
  [ -d "$src/reference" ] && cp -R "$src/reference" "$dest/reference"
  return 0
}

# write_attribution always signs a notice with this phrase, so without it the
# file was never this tool's, or someone has edited it since.
is_our_notice() {
  # Literal markdown backticks, not an unexpanded command substitution.
  # shellcheck disable=SC2016
  grep -qF 'by `tooling/vendor-skills.sh`.' "$1" 2>/dev/null
}

# The license is only ever a copy of ours, byte for byte.
is_our_license() {
  cmp -s "LICENSE-CC-BY-4.0" "$1"
}

# Copy the license and record in the marker that this run wrote it. A run that
# stops before write_marker_and_summary leaves no `# source=` line, so this one
# is how do_uninstall tells the license from a file the target repo already had
# (#1341). The end-of-run rewrite drops it; `# source=` then says the same.
write_license() {
  local dest_root=$1 license_name=$2
  cp "LICENSE-CC-BY-4.0" "$dest_root/$license_name"
  grep -q '^# license=' "$dest_root/$MARKER_NAME" 2>/dev/null ||
    printf '# license=LICENSE-CC-BY-4.0\n' >>"$dest_root/$MARKER_NAME"
}

# The skill content copied by vendor_one is CC BY 4.0 (LICENSE-CC-BY-4.0), which
# requires attribution on redistribution. Vendor the actual license text
# alongside the notice — not just a link to it — so a target repo's copy is
# self-contained and doesn't depend on a live fetch from GitHub to see the
# terms it's actually operating under (issue #1157, filed against a consumer
# repo whose copy had only the link).
#
# A NOTICE.md or license that this tool did not write stays as it is (#1551),
# whatever the marker says, as it may have been put there since the last run:
# ours then goes beside it under a name of its own, which is also how
# do_uninstall tells later that the plain-named file is the target repo's.
write_attribution() {
  local dest_root=$1 sha=$2
  local notice="$dest_root/NOTICE.md" license_name="LICENSE-CC-BY-4.0"
  if [ -e "$dest_root/$OWN_NOTICE_NAME" ] ||
    { [ -f "$notice" ] && ! is_our_notice "$notice"; }; then
    printf 'Warning: %s was not written by this tool; keeping it and writing %s instead.\n' "$notice" "$OWN_NOTICE_NAME" >&2
    notice="$dest_root/$OWN_NOTICE_NAME"
  fi
  if [ -e "$dest_root/$OWN_LICENSE_NAME" ] ||
    { [ -f "$dest_root/$license_name" ] && ! is_our_license "$dest_root/$license_name"; }; then
    printf 'Warning: %s was not written by this tool; keeping it and writing %s instead.\n' "$dest_root/$license_name" "$OWN_LICENSE_NAME" >&2
    license_name="$OWN_LICENSE_NAME"
  fi
  if [ "$sha" = "<self>" ]; then
    # Self-vendoring (main()'s marker_sha): there is no separate upstream
    # commit to pin a link to -- the content and this notice are written by
    # the same commit that carries them, in the very repository being
    # attributed. Naming a specific SHA here would be false the instant it's
    # written (#382), so this case gets its own prose instead of a formatted
    # $sha substitution.
    cat >"$notice" <<EOF
# Attribution notice

The skill content in this directory was vendored from this same repository's
own \`skills/\` directory (a self-vendored copy — see
\`commands/atlas-review-pr.md\` step 4 and
\`tests/test_self_vendored_skills_sync.py\`) by \`tooling/vendor-skills.sh\`.
The names actually vendored are recorded in \`.atlas-vendored\`, alongside
this notice.

It is licensed under CC BY 4.0. The full license text is vendored alongside
this notice as \`$license_name\`, copied verbatim from
[LICENSE-CC-BY-4.0](https://github.com/brandondees/code-quality-atlas/blob/main/LICENSE-CC-BY-4.0)
at the repository root. This notice satisfies the attribution requirement for
this vendored copy; do not remove either file while the content remains here.

Any other subdirectory here NOT listed in \`.atlas-vendored\` (e.g. a skill
this repo's own maintainers placed here directly, not through this tool)
is not covered by this notice and carries its own license/attribution —
see that subdirectory's own files, not this one (issue #375).
EOF
    write_license "$dest_root" "$license_name"
    return 0
  fi
  cat >"$notice" <<EOF
# Attribution notice

The skill content in this directory was vendored from
[brandondees/code-quality-atlas](https://github.com/brandondees/code-quality-atlas)
(commit \`$sha\`) by \`tooling/vendor-skills.sh\`. The names actually
vendored are recorded in \`.atlas-vendored\`, alongside this notice.

It is licensed under CC BY 4.0. The full license text is vendored alongside
this notice as \`$license_name\`, copied verbatim from the source
repository at the commit above (see also
[LICENSE-CC-BY-4.0](https://github.com/brandondees/code-quality-atlas/blob/$sha/LICENSE-CC-BY-4.0)
in the source repository, pinned to the same commit so the linked text
matches what was actually vendored). This notice satisfies the attribution
requirement for this vendored copy; do not remove either file while the
content remains here.

Any other subdirectory here NOT listed in \`.atlas-vendored\` (e.g. a skill
the target repo's own maintainers placed here directly, not through this
tool) is not covered by this notice and carries its own license/attribution
— see that subdirectory's own files, not this one (issue #375).
EOF
  write_license "$dest_root" "$license_name"
}

# Ensure one PostToolUse/PreToolUse hook entry exists in a settings.json
# object, without disturbing anything else already there. Idempotent: checks
# for an existing hooks-array entry whose (matcher, command) PAIR already
# matches before appending a new one -- re-running this is a no-op once
# vendored, and dedupe is keyed on the pair (not command alone) precisely so
# the same script can still be wired under two different matchers, as
# track-lens-reads.sh is (see the jq filter's own comment below for the
# concrete bug that shipped from deduping on command alone). An entry an
# earlier version of this script wrote, with a path relative to the working
# directory, is rewritten in place to $command rather than joined by a second
# one (#1552). Reads the
# current settings JSON on stdin, writes the updated JSON to stdout; the
# caller is responsible for atomically replacing the file
# (vendor_lens_coverage_hook does, via a temp-file-then-mv write).
merge_settings_hook() {
  local event=$1 matcher=$2 script=$3
  local relative="$HOOK_SUBDIR/$script"
  # Literal: Claude Code sets the variable when it runs the hook.
  # shellcheck disable=SC2016
  local command='"$CLAUDE_PROJECT_DIR"/'"$relative"
  jq --arg event "$event" --arg matcher "$matcher" --arg command "$command" --arg relative "$relative" '
    .hooks = (.hooks // {}) |
    .hooks[$event] = (.hooks[$event] // []) |
    .hooks[$event] |= map(
      if (.hooks | type) == "array"
      then .hooks |= map(if .command == $relative then .command = $command else . end)
      else . end
    ) |
    # Dedupe on the (matcher, command) PAIR, not command alone -- the same
    # script legitimately gets wired under two different matchers (e.g.
    # track-lens-reads.sh under both "Read" and "Skill"), and deduping by
    # command alone would make the second call a no-op, silently dropping
    # that matcher entry (round-1 review on PR #398, caught by re-running
    # this vendoring against a scratch target and finding only one
    # PostToolUse entry where two were expected).
    ( .hooks[$event] | any(.matcher == $matcher and (.hooks[]?.command == $command)) ) as $exists |
    if $exists then .
    else .hooks[$event] += [{matcher: $matcher, hooks: [{type: "command", command: $command}]}]
    end
  '
}

# Vendors the #357/Q23 lens-coverage enforcement hook into a target repo:
# the scripts and lens list under hooks/lens-coverage/, plus the settings.json wiring
# that makes them fire. This is deliberately NOT part of the main skill-
# vendoring loop above (vendor_one/the .atlas-vendored marker/--prune) --
# those exist to manage Skill-tool-loaded content; this writes hook
# EXECUTION wiring into the target's own settings.json, a different and more
# sensitive kind of change, gated behind its own explicit
# --with-lens-coverage-hook flag rather than happening implicitly.
#
# Committed, non-plugin settings.json hooks were confirmed to actually fire
# in a Claude Code cloud/routine session on 2026-09-01 (docs/open-questions.md
# Q23) -- that result is what makes vendoring this into a target's own
# settings.json (rather than only the plugin's hooks.json, which never loads
# in cloud at all per distribution.md) worth doing.
#
# The commands written into settings.json start with "$CLAUDE_PROJECT_DIR",
# which Claude Code sets for every hook. A path relative to the working
# directory stops resolving once a session runs `cd src`: the shell then exits
# 127, which does not block a tool call, so the gate turned itself off (#1552).
#
# No --prune equivalent: unlike the skill marker above, there's no record of
# "hook entries this tool previously added" to safely reverse. Turning
# --with-lens-coverage-hook off on a later run leaves prior runs' vendored
# scripts and settings.json entries in place; removing them is a manual step
# for now. Stated here as a known gap, not silently accepted.
vendor_lens_coverage_hook() {
  local abs_target=$1
  local hook_src="hooks/lens-coverage"
  local hook_dest="$abs_target/$HOOK_SUBDIR"
  local settings_file="$abs_target/.claude/settings.json"

  # Write to the file a symlinked settings.json points at, so the link stays.
  # The -e also ends the walk at a dangling or circular link.
  local link
  while [ -L "$settings_file" ] && [ -e "$settings_file" ]; do
    link=$(readlink "$settings_file")
    case "$link" in
      /*) settings_file=$link ;;
      *) settings_file="$(dirname -- "$settings_file")/$link" ;;
    esac
  done
  # Not outside the target, though: that file may be the one every project
  # reads, and a repo can commit such a link. Checked before anything is copied.
  local target_dir settings_dir
  mkdir -p "$abs_target/.claude"
  target_dir="$(cd -- "$abs_target" && pwd -P)"
  settings_dir="$(cd -- "$(dirname -- "$settings_file")" && pwd -P)"
  case "$settings_dir/" in
    "${target_dir%/}"/*) ;;
    *)
      printf 'Error: %s/.claude/settings.json leads into %s, outside the target; no hook was installed. Merge the lens-coverage hook in by hand -- see hooks/lens-coverage/ in code-quality-atlas.\n' "$abs_target" "$settings_dir" >&2
      # Nothing is half-installed here, so let main() prune and write the marker
      # before it fails.
      LENS_COVERAGE_HOOK_REFUSED=1
      return 0
      ;;
  esac

  if ! mkdir -p "$hook_dest" \
    || ! cp "$hook_src/track-lens-reads.sh" "$hook_dest/track-lens-reads.sh" \
    || ! cp "$hook_src/gate-lens-coverage.sh" "$hook_dest/gate-lens-coverage.sh" \
    || ! cp "$hook_src/lenses.txt" "$hook_dest/lenses.txt" \
    || ! cp "hooks/lib/preference.sh" "$hook_dest/preference.sh" \
    || ! chmod +x "$hook_dest/track-lens-reads.sh" "$hook_dest/gate-lens-coverage.sh"; then
    printf 'Error: failed to install the lens-coverage hook scripts into %s; %s left untouched.\n' "$hook_dest" "$settings_file" >&2
    return 1
  fi

  local current='{}'
  if [ -f "$settings_file" ]; then
    if ! current="$(cat "$settings_file")" || ! printf '%s' "$current" | jq -e . >/dev/null 2>&1; then
      printf 'Error: %s exists but is not valid JSON; refusing to touch it. Merge the lens-coverage hook in by hand -- see hooks/lens-coverage/ in code-quality-atlas.\n' "$settings_file" >&2
      return 1
    fi
  fi

  # This whole function is called as a BARE statement in main() (no `if`,
  # no `|| exit 1`) specifically so `set -e` applies normally to every
  # command in it, including the plain mkdir/cp/chmod above and the mv
  # below -- calling it any other way suspends errexit for the function's
  # entire body, which is exactly what let an internal jq failure here
  # previously go uncaught, silently continue to `> "$settings_file"`, and
  # print a false success message (Copilot review, PR #398, confirmed by
  # reproduction: a settings.json with a non-array `.hooks.PostToolUse`
  # shape made the merge jq error, and the unguarded write truncated the
  # target to an EMPTY file before jq could report that error -- real data
  # loss). A round-3 follow-up review found that first fix incomplete: it
  # added explicit checks around the merge/write below, but the mkdir/cp/
  # chmod block above and the mv below were still unguarded and still hit
  # the identical silent-false-success failure mode on their own (confirmed
  # by reproduction: an obstructed hook_dest made five commands fail while
  # the run still reported success and wrote full hook wiring into
  # settings.json for scripts that were never copied) -- calling the
  # function bare, as it is now, closes every such gap at once rather than
  # requiring a guard at each site; the explicit checks below stay because
  # they give a clear, specific error message instead of a bare abort.
  local updated
  if ! updated="$(printf '%s' "$current" \
      | merge_settings_hook "PostToolUse" "Read" "track-lens-reads.sh" \
      | merge_settings_hook "PostToolUse" "Skill" "track-lens-reads.sh" \
      | merge_settings_hook "PreToolUse" "mcp__github__pull_request_review_write|mcp__github__add_comment_to_pending_review" "gate-lens-coverage.sh")" \
     || ! printf '%s' "$updated" | jq -e . >/dev/null 2>&1; then
    printf 'Error: failed to merge the lens-coverage hook wiring into %s -- an existing .hooks entry may have an unexpected shape (expected an array under .hooks.<Event>). Left untouched; merge it in by hand -- see hooks/lens-coverage/ in code-quality-atlas.\n' "$settings_file" >&2
    return 1
  fi

  # Atomic write: stage in a temp file in the same directory (so the final
  # `mv` is a same-filesystem rename, not a copy), then move it into place.
  # A failure between here and the mv leaves the existing settings_file
  # (if any) completely untouched, instead of truncated.
  local tmp_settings
  tmp_settings="$(mktemp "${settings_file}.XXXXXX")" || {
    printf 'Error: could not create a temp file to stage %s\n' "$settings_file" >&2
    return 1
  }
  # mktemp makes the file private. Keep the mode of the one it replaces, or
  # give a new one the usual mode (`=rw` without a "who" follows the umask).
  if ! { if [ -f "$settings_file" ]; then cp -p "$settings_file" "$tmp_settings"; else chmod '=rw' "$tmp_settings"; fi; } \
    || ! printf '%s\n' "$updated" | jq . > "$tmp_settings"; then
    rm -f "$tmp_settings"
    printf 'Error: failed writing the merged settings JSON; %s left untouched.\n' "$settings_file" >&2
    return 1
  fi
  if ! mv "$tmp_settings" "$settings_file"; then
    rm -f "$tmp_settings"
    printf 'Error: failed to move the merged settings JSON into place at %s.\n' "$settings_file" >&2
    return 1
  fi

  # The tracker writes one state file per session under this directory
  # (never meant to be committed); append the ignore entry to the target's
  # own .gitignore, idempotently, same as this repo's own (round-1 review on
  # PR #398 -- nothing previously ignored this path here or in a vendored
  # target). Non-fatal on failure, deliberately: settings_file (the part
  # that actually makes the gate enforce anything) is already written and
  # correct by this point, so a .gitignore hiccup is a hygiene nit, not a
  # reason to report the whole run as failed.
  local gitignore_file="$abs_target/.gitignore" ignore_line=".claude/.atlas-lens-coverage/"
  if [ ! -f "$gitignore_file" ] || ! grep -Fxq "$ignore_line" "$gitignore_file"; then
    # Decide the leading newline BEFORE opening the redirect below -- doing
    # the `-s` check inside the same `{ ... } >> "$gitignore_file"` block
    # reads and writes the same file in one pipeline (shellcheck SC2094);
    # computing it into a plain variable first sidesteps that entirely.
    local leading_newline=""
    [ -s "$gitignore_file" ] && leading_newline=1
    if ! {
      [ -n "$leading_newline" ] && printf '\n'
      printf '# Per-session lens-coverage state (code-quality-atlas hooks/lens-coverage/) -- ephemeral, never committed\n%s\n' "$ignore_line"
    } >> "$gitignore_file"; then
      printf 'Warning: could not update %s to ignore .claude/.atlas-lens-coverage/ -- add it by hand.\n' "$gitignore_file" >&2
    fi
  fi

  printf 'Vendored lens-coverage hook -> %s (wiring merged into %s, %s updated)\n' "$hook_dest" "$settings_file" "$gitignore_file"
}

# --uninstall (#389): remove everything this tool previously vendored into
# TARGET and stop there -- no vendoring runs in the same invocation. Reads
# OLD_NAMES from the marker (already populated by main() before this is
# called) and reuses the same tool-ownership check (is_tool_vendored_skill_dir)
# --prune's stale-removal already relies on, so this never deletes a
# directory it didn't actually vendor. A name the ownership check rejects is
# left in place (and kept in a rewritten marker) unless --force says
# otherwise, mirroring --prune's own SKIPPED_STALE_NAMES handling.
do_uninstall() {
  local dest_root=$1 marker=$2
  if [ ! -f "$marker" ]; then
    printf 'Nothing to uninstall: no %s found (this tool has not vendored into %s).\n' \
      "$marker" "$dest_root"
    return 0
  fi

  local removed=0
  local skipped_names=()
  local old target
  # Guarded on count, like every other "${ARR[@]}" expansion of a possibly-
  # empty array in this script (OLD_NAMES in compute_stale_names,
  # SKIPPED_COLLISIONS in vendor_all_skills/main, marker_names in
  # write_marker_and_summary): under `set -u` on bash <4.4 (this script
  # targets 3.2/macOS), "${OLD_NAMES[@]}" on a zero-element array raises
  # 'unbound variable' instead of iterating zero times. OLD_NAMES is empty
  # whenever the marker exists but names zero skills (e.g. only header/
  # format-comment lines, or every line was malformed) -- the early
  # file-existence check above does not rule that out.
  if [ "${#OLD_NAMES[@]}" -gt 0 ]; then
    for old in "${OLD_NAMES[@]}"; do
      target="${dest_root:?}/$old"
      [ -e "$target" ] || continue
      if [ "$FORCE" -ne 1 ] && ! is_tool_vendored_skill_dir "$target"; then
        printf 'Warning: %s is listed in the marker but does not look like something this tool vendored (no generated-marker comment in its SKILL.md)%s; pass --force to remove it anyway, or delete it by hand if you are sure.\n' \
          "$target" "$([ "$DRY_RUN" -eq 1 ] && printf ' -- would skip in a real run' || printf ' -- skipping deletion')" >&2
        skipped_names+=("$old")
        continue
      fi
      if [ "$DRY_RUN" -eq 1 ]; then
        printf '  - (dry-run) would remove: %s\n' "$target"
      else
        confirm_child_of_dest_root "$target" "$dest_root" || exit 1
        rm -rf "$target"
        printf '  - removed: %s\n' "$old"
      fi
      removed=$((removed + 1))
    done
  fi

  local notice="$dest_root/NOTICE.md" license="$dest_root/LICENSE-CC-BY-4.0"
  # Ownership check for the two attribution files, same reasoning as
  # is_tool_vendored_skill_dir above but for flat files instead of a skill
  # directory (CodeRabbit finding on #389): write_attribution always signs
  # NOTICE.md with this exact phrase, so its absence means either the file
  # was never written by this tool, or a user edited it since -- in either
  # case, deleting it without --force would remove content this tool doesn't
  # actually own. A missing NOTICE.md counts as "ours" (nothing to protect).
  local attribution_is_ours=1
  # A copy of ours beside it means the plain-named file is the target repo's.
  local own_notice="$dest_root/$OWN_NOTICE_NAME" own_license="$dest_root/$OWN_LICENSE_NAME"
  if [ -e "$notice" ] && ! is_our_notice "$notice"; then
    if [ -e "$own_notice" ]; then notice=; else attribution_is_ours=0; fi
  fi
  if [ -e "$own_license" ]; then license=; fi
  # A finished run always wrote the license, and one that stopped partway
  # (#1341) says so in the marker if it got that far. With neither line, a
  # license that is there was there before, whether or not a notice is. One
  # with another text is not ours either, whatever the marker says.
  if [ -n "$license" ] && [ -e "$license" ] && [ "$FORCE" -ne 1 ] &&
    { ! grep -Eq '^# (source|license)=' "$marker" || ! is_our_license "$license"; }; then
    printf 'Warning: leaving %s in place -- this tool did not write it, so it looks like your own file; delete it by hand if not.\n' \
      "$license" >&2
    license=
  fi
  local clear_attribution=0
  if [ "${#skipped_names[@]}" -eq 0 ] && { [ "$attribution_is_ours" -eq 1 ] || [ "$FORCE" -eq 1 ]; }; then
    clear_attribution=1
  fi

  if [ "$DRY_RUN" -eq 1 ]; then
    if [ "$clear_attribution" -eq 1 ]; then
      local file
      for file in "$notice" "$own_notice" "$license" "$own_license"; do
        [ -n "$file" ] && [ -e "$file" ] && printf '  - (dry-run) would remove: %s\n' "$file"
      done
      printf '  - (dry-run) would remove marker: %s\n' "$marker"
    elif [ "$attribution_is_ours" -ne 1 ]; then
      printf 'Warning: %s does not look like something this tool wrote (missing its attribution signature)%s; pass --force to remove it anyway, or delete it by hand if you are sure.\n' \
        "$notice" ' -- would skip in a real run' >&2
    fi
    printf '(dry-run) would remove %s skill(s) -- no files were actually removed. Re-run without --dry-run to apply.\n' \
      "$removed"
    return 0
  fi

  if [ "$clear_attribution" -ne 1 ]; then
    # Either some skill names stayed, or the attribution files aren't ours to
    # remove -- rewrite the marker with whatever names stayed (possibly none)
    # rather than delete it outright, so a later --uninstall (or --prune)
    # still knows what's left instead of silently orphaning the record
    # (#377's own reasoning for why --prune rewrites rather than deletes
    # wholesale). NOTICE.md/LICENSE-CC-BY-4.0 stay too in this case.
    if [ "$attribution_is_ours" -ne 1 ]; then
      printf 'Warning: %s does not look like something this tool wrote (missing its attribution signature) -- leaving it%s in place; pass --force to remove what is left anyway, or delete it by hand if you are sure.\n' \
        "$notice" "${license:+ and $license}" >&2
    fi
    # Read before the redirect below truncates the marker. Without these
    # lines the next --uninstall takes the license for the target repo's own.
    local ownership_lines
    ownership_lines=$(grep -E '^# (source|license)=' "$marker") || ownership_lines=
    {
      printf '# code-quality-atlas vendored skills — do not hand-edit; regenerate with tooling/vendor-skills.sh\n'
      printf '# format=%s\n' "$MARKER_FORMAT"
      [ -z "$ownership_lines" ] || printf '%s\n' "$ownership_lines"
      local old
      # Guarded on count (same bash-3.2 "${ARR[@]}" nounset hazard as the
      # OLD_NAMES loop above) -- skipped_names is legitimately empty right
      # here whenever every OLD_NAMES entry was genuinely tool-vendored and
      # got removed cleanly, but clear_attribution is still 0 because the
      # attribution files themselves were hand-edited (the comment above
      # already says "possibly none"; this just makes the empty case not
      # crash under set -u).
      if [ "${#skipped_names[@]}" -gt 0 ]; then
        for old in "${skipped_names[@]}"; do
          printf '%s\n' "$old"
        done
      fi
    } >"$marker"
    printf 'Uninstalled %s skill(s) from %s; left %s name(s) in place (see warnings above).\n' \
      "$removed" "$dest_root" "${#skipped_names[@]}" >&2
    return 1
  fi

  rm -f ${notice:+"$notice"} "$own_notice" ${license:+"$license"} "$own_license" "$marker"
  # Remove the vendored root itself only if uninstalling emptied it -- other,
  # non-tool-managed content may share the same .claude/skills/ directory.
  if [ -d "$dest_root" ] && [ -z "$(ls -A "$dest_root" 2>/dev/null)" ]; then
    rmdir "$dest_root"
  fi
  printf 'Uninstalled %s skill(s) from %s.\n' "$removed" "$dest_root"
}

# main()'s seven jobs (#449), split into named steps in call order. Each sets
# its outputs as plain (non-`local`) script-scope variables that main() and
# later steps read without re-resolving anything -- the same *mechanism*
# already used for SKILL_NAMES/OLD_NAMES/SKIPPED_COLLISIONS/SKIPPED_STALE_NAMES,
# though not their naming convention: those four (and every other
# script-scope global here -- TARGET, PRUNE, DRY_RUN, SUBDIR, MARKER_NAME,
# MARKER_FORMAT, HOOK_SUBDIR, ...) are UPPERCASE, while the seven new
# cross-function globals below (abs_target, dest_root, marker, marker_sha,
# stale_names, pruned, skipped_invalid_marker_lines) are lowercase, matching
# the parameter names several of them are also passed as into later steps
# (e.g. write_marker_and_summary's `local marker=$1 marker_sha=$2 pruned=$3`
# intentionally shadows the script-scope global of the same name for the
# duration of that call) -- read each one as script-scope unless the
# function you're in declares it `local` itself.

# Step 1: derive the destination paths from $TARGET (absolute since
# parse_args) and (unless --dry-run or --uninstall) create the destination
# directory. Sets abs_target, dest_root, marker.
resolve_target_paths() {
  abs_target=$TARGET
  dest_root="$abs_target/$SUBDIR"
  marker="$dest_root/$MARKER_NAME"
  check_target_git_state "$abs_target" "$SUBDIR"
  # #377/#389: --dry-run must not create so much as an empty directory, and
  # neither must --uninstall on a target with nothing vendored (dest_root
  # not existing yet is exactly how do_uninstall below knows there's nothing
  # to do -- creating it here first would defeat that check).
  [ "$DRY_RUN" -eq 1 ] || [ "$UNINSTALL" -eq 1 ] || mkdir -p "$dest_root"
}

# Step 2: read previously-vendored names (for safe prune) from the marker at
# $marker, if present. Sets OLD_NAMES, skipped_invalid_marker_lines.
# #377: only a bare skill name (is_bare_skill_name) is trusted -- anything
# else is a malformed or maliciously-planted line (e.g. "../../victim") and
# must never reach OLD_NAMES, since OLD_NAMES feeds both the --prune `rm -rf`
# in prune_stale_skills and vendor_one's collision check.
load_old_names() {
  OLD_NAMES=()
  skipped_invalid_marker_lines=0
  local marker_format=""
  if [ -f "$marker" ]; then
    local line
    while IFS= read -r line; do
      case "$line" in
        '# format='*) marker_format=${line#'# format='} ;;
        '#'*) ;;     # comment/header
        '') ;;       # blank
        *)
          if is_bare_skill_name "$line"; then
            OLD_NAMES+=("$line")
          else
            printf 'Warning: ignoring malformed marker line in %s (not a bare skill name -- expected only a-z, 0-9, -): %s\n' \
              "$marker" "$line" >&2
            skipped_invalid_marker_lines=$((skipped_invalid_marker_lines + 1))
          fi
          ;;
      esac
    done <"$marker"
    if [ -n "$marker_format" ] && [ "$marker_format" != "$MARKER_FORMAT" ]; then
      printf 'Warning: %s declares format=%s; this tool understands format=%s. Proceeding -- unrecognized lines are dropped above, never treated as skill names -- but the marker may carry fields this version does not know about.\n' \
        "$marker" "$marker_format" "$MARKER_FORMAT" >&2
    fi
  fi
}

# Step 3 (skipped on --uninstall, see main()): resolve the source commit SHA
# and the sentinel/pinned value to stamp into the marker and NOTICE.md. Takes
# $1=root $2=abs_target. Sets marker_sha.
resolve_source_sha() {
  local root=$1 abs_target=$2
  local sha
  sha=$(git rev-parse --short HEAD 2>/dev/null || printf 'unknown')
  if [ "$sha" = "unknown" ]; then
    printf 'Warning: could not resolve a git commit SHA (no .git found?) -- every\n' >&2
    printf '  NOTICE.md will pin a dead license link to .../blob/unknown/LICENSE-CC-BY-4.0\n' >&2
  fi
  check_source_repo_provenance "$sha"

  # This repo also vendors itself (commands/atlas-review-pr.md step 4;
  # tests/test_self_vendored_skills_sync.py), so $abs_target can equal $root.
  # Stamping the real $sha there is provably false the moment it's written:
  # a commit's own hash isn't known until after it's made, so the marker
  # always names a commit whose tree is one commit short of the one that
  # carries it -- and worse, nothing caught it drifting further once vendoring
  # was simply skipped for several commits (#382). Use a sentinel instead of a
  # SHA that can never actually be current for a source vendoring into itself.
  marker_sha="$sha"
  if [ "$abs_target" = "$root" ]; then
    marker_sha="<self>"
  fi
}

# Step 4: copy every skill in SKILL_NAMES into $1=dest_root, then write the
# attribution files (unless --dry-run) with $2=marker_sha. Sets
# SKIPPED_COLLISIONS (populated by vendor_one when it skips a name it doesn't
# own, #175).
vendor_all_skills() {
  local dest_root=$1 marker_sha=$2
  SKIPPED_COLLISIONS=()

  local name
  for name in "${SKILL_NAMES[@]}"; do
    vendor_one "$name" "$dest_root"
  done
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '(dry-run) would vendor %s skill(s) -> %s\n' \
      "$((${#SKILL_NAMES[@]} - ${#SKIPPED_COLLISIONS[@]}))" "$dest_root"
  else
    write_attribution "$dest_root" "$marker_sha"
    printf 'Vendored %s skill(s) -> %s\n' \
      "$((${#SKILL_NAMES[@]} - ${#SKIPPED_COLLISIONS[@]}))" "$dest_root"
  fi
}

# Step 5: vendor the #357/Q23 lens-coverage hook into $1=abs_target, if
# --with-lens-coverage-hook was passed; a no-op otherwise.
maybe_vendor_lens_coverage_hook() {
  local abs_target=$1
  [ "$WITH_LENS_COVERAGE_HOOK" -eq 1 ] || return 0
  if [ "$DRY_RUN" -eq 1 ]; then
    # #377: --dry-run's whole point is touching nothing -- the hook
    # vendoring writes real files and merges into the target's own
    # settings.json, so it must not run for real here.
    printf '(dry-run) would vendor the lens-coverage hook -> %s (and merge wiring into %s/.claude/settings.json)\n' \
      "$abs_target/$HOOK_SUBDIR" "$abs_target"
  else
    # Called as a bare statement, deliberately -- see the function's own
    # header for why testing its exit status here (an `if`, or `|| exit 1`
    # as this line previously read) would suspend `set -e` for the ENTIRE
    # function body, not just this call. Left untested, a failure inside
    # the function (an explicit `return 1`, or any unguarded command) exits
    # this whole script immediately with that same status, exactly like an
    # ordinary top-level command failing under `set -e` -- no explicit
    # check needed here at all. maybe_vendor_lens_coverage_hook itself is
    # likewise called as a bare statement from main(), so that propagation
    # still reaches all the way out.
    vendor_lens_coverage_hook "$abs_target"
  fi
}

# Step 6: names present in the old marker (OLD_NAMES) but no longer in this
# run's SKILL_NAMES. Sets stale_names -- computed once and shared by
# prune_stale_skills and its own no-prune notice (previously only reachable
# via --prune's own inline check, so a refresh with no --prune silently left
# withdrawn lenses on disk with no indication anything was stale).
compute_stale_names() {
  stale_names=()
  if [ "${#OLD_NAMES[@]}" -gt 0 ]; then
    local old
    for old in "${OLD_NAMES[@]}"; do
      contains "$old" "${SKILL_NAMES[@]}" || stale_names+=("$old")
    done
  fi
}

# Step 7: remove stale_names from $1=dest_root when --prune was passed
# (otherwise just note what a --prune run would remove). Sets pruned,
# SKIPPED_STALE_NAMES.
# #377 review: names --prune skips because the target directory doesn't
# carry this tool's own generated-marker comment -- a forged-but-valid stale
# marker line must not authorize deleting a target-owned directory that
# merely happens to share its name. SKIPPED_STALE_NAMES is populated only on
# a real (non --dry-run) run; excluded from the marker rewrite in
# write_marker_and_summary so a name this run declined to touch is never
# silently dropped from the record.
prune_stale_skills() {
  local dest_root=$1
  pruned=0
  SKIPPED_STALE_NAMES=()
  if [ "$PRUNE" -eq 1 ] && [ "${#stale_names[@]}" -gt 0 ]; then
    local old target
    for old in "${stale_names[@]}"; do
      target="${dest_root:?}/$old"
      if [ -e "$target" ] && [ "$FORCE" -ne 1 ] && ! is_tool_vendored_skill_dir "$target"; then
        printf 'Warning: %s is listed as stale in the marker but does not look like something this tool vendored (no generated-marker comment in its SKILL.md)%s; pass --force to remove it anyway, or delete it by hand if you are sure.\n' \
          "$target" "$([ "$DRY_RUN" -eq 1 ] && printf ' -- would skip in a real run' || printf ' -- skipping deletion')" >&2
        [ "$DRY_RUN" -eq 1 ] || SKIPPED_STALE_NAMES+=("$old")
        continue
      fi
      if [ "$DRY_RUN" -eq 1 ]; then
        printf '  - (dry-run) would prune stale: %s\n' "$old"
      else
        # #377: defense in depth beyond is_bare_skill_name above -- refuse
        # to delete anything whose resolved parent isn't actually dest_root.
        confirm_child_of_dest_root "$target" "$dest_root" || exit 1
        rm -rf "$target"
        printf '  - pruned stale: %s\n' "$old"
      fi
      pruned=$((pruned + 1))
    done
  elif [ "$PRUNE" -ne 1 ] && [ "${#stale_names[@]}" -gt 0 ]; then
    # #377: previously silent -- a refresh with no --prune kept re-listing
    # withdrawn lenses in the marker forever with no indication anything
    # was stale or that --prune would remove them.
    # A name the other form still ships was not withdrawn: the target holds
    # both forms after a switch (#1551).
    local other_form="standalone" other_subdir="skills" name
    [ "$SKILLS_SUBDIR" != "skills" ] || { other_form="collapsed" other_subdir="collapsed/skills"; }
    local other_names=() withdrawn=()
    for name in "${stale_names[@]}"; do
      if [ -f "$other_subdir/$name/SKILL.md" ]; then
        other_names+=("$name")
      else
        withdrawn+=("$name")
      fi
    done
    [ "${#other_names[@]}" -eq 0 ] || printf 'Note: %s previously-vendored skill(s) belong to the %s form and were left in place: %s -- a repo needs one form; re-run with --prune to remove them.\n' \
      "${#other_names[@]}" "$other_form" "${other_names[*]}"
    [ "${#withdrawn[@]}" -eq 0 ] || printf 'Note: %s previously-vendored skill(s) are no longer in the suite and were left in place: %s -- re-run with --prune to remove them.\n' \
      "${#withdrawn[@]}" "${withdrawn[*]}"
  fi
}

# Step 8 (final): rewrite the marker at $1=marker with $2=marker_sha and
# print the run summary, or (on --dry-run) just say nothing was written.
# $3=pruned feeds the summary line's "(pruned N)" suffix.
write_marker_and_summary() {
  local marker=$1 marker_sha=$2 pruned=$3
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '(dry-run) no files were written, deleted, or overwritten. Re-run without --dry-run to apply.\n'
    return 0
  fi

  # Rewrite the marker: everything vendored this run, plus any name from the
  # previous marker not covered by this run and not just pruned above.
  # Previously this unconditionally overwrote the marker with only
  # SKILL_NAMES, so switching modes (standalone <-> --collapsed) against the
  # same target silently dropped the other form's names from the marker —
  # orphaning those directories beyond --prune's reach (issue #112).
  # Names skipped this run due to a collision (#175) are excluded: this tool
  # does not own that directory, so the marker must not claim it does.
  local marker_names=() name
  for name in "${SKILL_NAMES[@]}"; do
    if [ "${#SKIPPED_COLLISIONS[@]}" -gt 0 ] && contains "$name" "${SKIPPED_COLLISIONS[@]}"; then
      continue
    fi
    marker_names+=("$name")
  done
  if [ "${#stale_names[@]}" -gt 0 ]; then
    # Keep a stale name recorded when it wasn't actually removed this run
    # -- either because this wasn't a --prune run at all, or (#377 review)
    # because --prune declined to delete it (SKIPPED_STALE_NAMES: no
    # generated-marker evidence of real ownership). Only a name genuinely
    # deleted above is dropped from the marker.
    local old
    for old in "${stale_names[@]}"; do
      if [ "$PRUNE" -eq 1 ] && ! { [ "${#SKIPPED_STALE_NAMES[@]}" -gt 0 ] && contains "$old" "${SKIPPED_STALE_NAMES[@]}"; }; then
        continue  # actually pruned this run
      fi
      marker_names+=("$old")
    done
  fi

  {
    printf '# code-quality-atlas vendored skills — do not hand-edit; regenerate with tooling/vendor-skills.sh\n'
    printf '# format=%s\n' "$MARKER_FORMAT"
    printf '# source=brandondees/code-quality-atlas@%s\n' "$marker_sha"
    # Guard the empty case explicitly: unlike the pre-#175 code (marker_names
    # was always seeded from the never-empty SKILL_NAMES), a run where every
    # skill collides with non-tool-managed content and OLD_NAMES is also
    # empty (e.g. the target's first-ever vendoring attempt) now leaves
    # marker_names genuinely empty. Expanding "${marker_names[@]}" directly
    # in that state is a bash 3.2 `set -u` nounset hazard (fixed in bash 4.4+
    # but this script targets 3.2/macOS) — mirror the same guard already used
    # for OLD_NAMES/SKIPPED_COLLISIONS elsewhere in this script.
    if [ "${#marker_names[@]}" -gt 0 ]; then
      for name in "${marker_names[@]}"; do
        printf '%s\n' "$name"
      done
    fi
  } >"$marker"

  printf 'Source: code-quality-atlas@%s' "$marker_sha"
  [ "$pruned" -gt 0 ] && printf ' (pruned %s)' "$pruned"
  if [ "$WITH_LENS_COVERAGE_HOOK" -eq 1 ] && [ "$LENS_COVERAGE_HOOK_REFUSED" -eq 0 ]; then
    printf '\nNext: review and commit %s, %s, .claude/settings.json and .gitignore in the target repo.\n' \
      "$SUBDIR" "$HOOK_SUBDIR"
    printf 'The lens-coverage gate stays off until .code-quality-atlas/preferences.md there has the line: lens-coverage-gate: on\n'
  else
    printf '\nNext: review and commit %s in the target repo.\n' "$SUBDIR"
  fi
}

main() {
  parse_args "$@"
  # jq is only needed to merge (not clobber) the target's .claude/settings.json
  # for --with-lens-coverage-hook -- every other path in this script has never
  # needed it, so it stays out of the always-required list.
  [ "$WITH_LENS_COVERAGE_HOOK" -eq 1 ] && REQUIRED_PROGRAMS+=("jq")
  check_requirements || exit 1

  local root
  root=$(repo_root) || exit 1
  cd "$root"
  collect_skill_names || exit 1

  resolve_target_paths
  load_old_names

  if [ "$UNINSTALL" -eq 1 ]; then
    do_uninstall "$dest_root" "$marker"
    return
  fi

  resolve_source_sha "$root" "$abs_target"
  vendor_all_skills "$dest_root" "$marker_sha"
  maybe_vendor_lens_coverage_hook "$abs_target"
  compute_stale_names
  prune_stale_skills "$dest_root"
  write_marker_and_summary "$marker" "$marker_sha" "$pruned"

  if [ "$skipped_invalid_marker_lines" -gt 0 ]; then
    printf 'Ignored %s malformed marker line(s) in %s -- see the warning(s) above.\n' \
      "$skipped_invalid_marker_lines" "$marker" >&2
  fi

  if [ "${#SKIPPED_COLLISIONS[@]}" -gt 0 ]; then
    printf 'Skipped %s skill(s) due to a pre-existing, non-tool-managed directory: %s\n' \
      "${#SKIPPED_COLLISIONS[@]}" "${SKIPPED_COLLISIONS[*]}" >&2
    return 1
  fi
  [ "$LENS_COVERAGE_HOOK_REFUSED" -eq 0 ]
}

main "$@"
