# SPDX-License-Identifier: MIT
# tests/test_vendor_skills.py
"""Regression tests for tooling/vendor-skills.sh's marker bookkeeping (issue
#112), --with-lens-coverage-hook (issue #357/Q23, #398), and marker-line
trust boundary, --dry-run, and provenance/UX gaps (issue #377)."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tooling" / "vendor-skills.sh"
# How many skills a vendoring run copies: one per skills/<name>/SKILL.md,
# derived so adding a lens does not break the uninstall counts below.
N_SKILLS = len(list((ROOT / "skills").glob("*/SKILL.md")))


def run_vendor(target, *extra_args):
    result = subprocess.run(
        [str(SCRIPT), str(target), *extra_args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result


def marker_names(target):
    marker = target / ".claude" / "skills" / ".atlas-vendored"
    return {
        line
        for line in marker.read_text().splitlines()
        if line and not line.startswith("#")
    }


def test_switching_to_collapsed_preserves_standalone_names_in_marker(tmp_path):
    """Before the fix, vendoring standalone then --collapsed into the same
    target overwrote the marker with only the 4 collapsed names, silently
    losing record of the ~35 standalone directories left on disk — a later
    --prune could never find them."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    standalone_names = marker_names(target)
    expected_standalone_names = {
        p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")
    }
    assert standalone_names == expected_standalone_names, (
        "the marker must record exactly the skills/*/SKILL.md directories — "
        "a threshold check here would miss a narrowed vendoring glob "
        f"(missing: {expected_standalone_names - standalone_names}, "
        f"extra: {standalone_names - expected_standalone_names})"
    )

    run_vendor(target, "--collapsed")
    names_after_collapsed = marker_names(target)

    collapsed_dir = target / ".claude" / "skills"
    collapsed_entrypoints = {
        p.name
        for p in collapsed_dir.iterdir()
        if p.is_dir() and (p / "SKILL.md").exists()
    } - standalone_names
    assert collapsed_entrypoints, "collapsed run should add new entrypoint dirs"

    # The marker must still remember every standalone name so --prune can
    # find them, even though this run only vendored the collapsed set.
    assert standalone_names <= names_after_collapsed
    assert collapsed_entrypoints <= names_after_collapsed

    # The now-orphaned standalone directories are still on disk, untouched.
    for name in standalone_names:
        assert (collapsed_dir / name).is_dir()


def test_prune_after_mode_switch_removes_orphaned_standalone_dirs(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    standalone_names = marker_names(target)
    run_vendor(target, "--collapsed")
    run_vendor(target, "--collapsed", "--prune")

    collapsed_dir = target / ".claude" / "skills"
    final_names = marker_names(target)

    # Now that --prune has actually removed them, they must be gone from
    # both disk and the marker — not lingering forever as in the pre-fix
    # behavior.
    for name in standalone_names:
        assert not (collapsed_dir / name).exists()
        assert name not in final_names


def notice_text(target):
    return (target / ".claude" / "skills" / "NOTICE.md").read_text()


def test_vendor_writes_attribution_notice(tmp_path):
    """The vendored content is CC BY 4.0 (issue #134); each run must write an
    attribution notice alongside it, naming the source repo and the vendored
    commit, with the license link pinned to that same commit (not a moving
    branch, so the linked text matches what was actually vendored)."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    notice = notice_text(target)
    assert "brandondees/code-quality-atlas" in notice
    assert "CC BY 4.0" in notice

    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    sha = result.stdout.strip()
    assert sha in notice
    assert f"blob/{sha}/LICENSE-CC-BY-4.0" in notice


def test_vendor_refreshes_attribution_notice_on_rerun(tmp_path):
    """A second run must rewrite NOTICE.md (refresh), not leave a stale one from
    an earlier commit — mirroring how vendor_one refreshes the skill dirs.

    An mtime comparison here is true by construction (a fresh write's mtime
    is never earlier than the previous one) and would pass even if the second
    run short-circuited on an already-existing NOTICE.md and never touched
    it. Prove an actual rewrite instead: put a stale notice there after the
    first run, then assert the second run writes the correct one back — that's
    only possible if the script actually rewrites the file every run. The
    stale text is signed as this tool's own; without that it is somebody
    else's file and stays (#1551)."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    correct_notice = notice_text(target)

    notice_path = target / ".claude" / "skills" / "NOTICE.md"
    notice_path.write_text(
        "stale content (commit `0000000`) by `tooling/vendor-skills.sh`.\n"
    )

    run_vendor(target)
    assert notice_text(target) == correct_notice, (
        "a second run must rewrite this tool's NOTICE.md — it left the "
        "stale content in place instead of overwriting it"
    )


def test_collapsed_vendor_also_writes_attribution_notice(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target, "--collapsed")
    notice = notice_text(target)
    assert "brandondees/code-quality-atlas" in notice


def license_file(target):
    return target / ".claude" / "skills" / "LICENSE-CC-BY-4.0"


def test_vendor_writes_license_file_matching_source(tmp_path):
    """A target repo's vendored skills once carried an attribution notice
    that only *linked* to the license at the pinned commit, with no local
    copy — so the notice's own promise ("the license text matches what was
    actually vendored") depended on a live fetch from GitHub rather than
    anything actually shipped alongside the skills. Vendor the real license
    text so a target repo's copy is self-contained."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)

    vendored = license_file(target)
    assert vendored.is_file()
    assert vendored.read_bytes() == (ROOT / "LICENSE-CC-BY-4.0").read_bytes()


def test_collapsed_vendor_also_writes_license_file(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target, "--collapsed")

    vendored = license_file(target)
    assert vendored.is_file()
    assert vendored.read_bytes() == (ROOT / "LICENSE-CC-BY-4.0").read_bytes()


def test_attribution_notice_references_the_vendored_license_file(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    notice = notice_text(target)
    assert "LICENSE-CC-BY-4.0" in notice
    # The link to the pinned-commit source stays too, as a cross-check.
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    sha = result.stdout.strip()
    assert f"blob/{sha}/LICENSE-CC-BY-4.0" in notice


def run_vendor_raw(target, *extra_args):
    # check=False: callers inspect result.returncode themselves (both
    # success and expected-failure cases), matching run_vendor's pattern.
    return subprocess.run(
        [str(SCRIPT), str(target), *extra_args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_vendor_skips_preexisting_non_tool_managed_directory(tmp_path):
    """Regression for #175: vendor_one used to `rm -rf` the destination
    directory for every skill name unconditionally, with no check for
    whether the target repo already had unrelated content there before this
    tool ever ran. A target repo's own pre-existing, hand-authored skill
    directory sharing a name with one of the suite's skills (e.g.
    checking-restraint) must survive a first vendoring run untouched, not be
    silently destroyed."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    colliding = skills_dir / "checking-restraint"
    colliding.mkdir(parents=True)
    (colliding / "SKILL.md").write_text("# hand-authored, not vendored\n")
    (colliding / "my-private-notes.txt").write_text("do not delete\n")

    result = run_vendor_raw(target)
    assert result.returncode != 0, (
        "a run that skips a collision must exit non-zero so it's visible, "
        f"not silently succeed: stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "checking-restraint" in result.stderr
    assert "skipping" in result.stderr.lower() or "skipped" in result.stderr.lower()

    # The pre-existing content must be completely untouched.
    assert (colliding / "SKILL.md").read_text() == "# hand-authored, not vendored\n"
    assert (colliding / "my-private-notes.txt").read_text() == "do not delete\n"

    # Every other (non-colliding) skill must still have been vendored normally.
    other_skill_dirs = [
        p
        for p in skills_dir.iterdir()
        if p.is_dir() and p.name != "checking-restraint" and (p / "SKILL.md").exists()
    ]
    assert len(other_skill_dirs) > 1

    # The marker must not claim ownership of the directory this run skipped,
    # so a later --prune can never be misled into treating it as tool-owned.
    assert "checking-restraint" not in marker_names(target)


def test_vendor_force_overwrites_preexisting_directory(tmp_path):
    """--force is the explicit escape hatch for #175's collision guard: with
    it, a colliding directory is overwritten (the pre-#175 behavior), the run
    succeeds, and the marker does claim the name going forward."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    colliding = skills_dir / "checking-restraint"
    colliding.mkdir(parents=True)
    (colliding / "SKILL.md").write_text("# hand-authored, not vendored\n")

    run_vendor(target, "--force")

    assert (colliding / "SKILL.md").read_text() != "# hand-authored, not vendored\n"
    assert "checking-restraint" in marker_names(target)


def test_vendor_does_not_skip_directory_it_already_owns(tmp_path):
    """A second, ordinary re-run (refresh) must not treat a name this tool
    already vendored on a prior run as a collision — only genuinely
    non-tool-managed pre-existing content should trigger the #175 guard."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)
    first_names = marker_names(target)
    assert "checking-restraint" in first_names

    result = run_vendor_raw(target)
    assert result.returncode == 0, (
        f"a plain refresh of tool-owned content must not fail: {result.stderr!r}"
    )
    assert "skipping" not in result.stderr.lower()


def test_vendor_all_collisions_leaves_marker_names_empty_without_crashing(tmp_path):
    """Regression for a follow-up gap in #175's own fix: when EVERY current-run
    skill name collides with pre-existing, non-tool-managed content and there
    is no prior marker (OLD_NAMES empty too — e.g. a target's first-ever
    vendoring attempt), marker_names ends up genuinely empty. The marker-write
    loop must handle that without unbound-variable trouble under `set -u` (the
    script targets bash 3.2, where `"${arr[@]}"` on a zero-element array
    raises 'unbound variable' unlike bash >=4.4) — mirror the guard already
    used for OLD_NAMES/SKIPPED_COLLISIONS elsewhere in main(). Uses --collapsed
    so only the 4 entrypoint names need to collide, not all 37."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    for name in (
        "reviewing-a-change",
        "auditing-a-repository",
        "reviewing-a-decision",
        "reviewing-an-artifact",
    ):
        d = skills_dir / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"mine: {name}\n")

    result = run_vendor_raw(target, "--collapsed")
    assert result.returncode == 1, (
        f"all-collide run must still exit non-zero (visible), not crash: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "unbound variable" not in result.stderr
    assert "Vendored 0 skill(s)" in result.stdout

    marker = skills_dir / ".atlas-vendored"
    assert marker.exists()
    assert marker_names(target) == set()

    # Every pre-existing directory must still be completely untouched.
    for name in (
        "reviewing-a-change",
        "auditing-a-repository",
        "reviewing-a-decision",
        "reviewing-an-artifact",
    ):
        assert (skills_dir / name / "SKILL.md").read_text() == f"mine: {name}\n"


def _source_functions_only():
    """The script's functions/vars, without the trailing `main "$@"` call, so
    a caller can invoke individual functions (e.g. vendor_one) directly.

    The real script locates tooling/lib/skills-common.sh relative to its own
    $0, which only resolves correctly when bash reads it from a real file.
    This helper instead inlines the whole script into a `bash -c '...'`
    string (see callers below), where $0 is "bash" itself -- so the dynamic
    source line is rewritten to an absolute path the test already knows,
    rather than trying to preserve $0 through that indirection.
    """
    lines = SCRIPT.read_text().splitlines()
    assert lines[-1].strip() == 'main "$@"', (
        "script's last line changed shape; update this helper"
    )
    text = "\n".join(lines[:-1])
    source_line = 'source "$(cd "$(dirname "$0")" && pwd)/lib/skills-common.sh"'
    assert source_line in text, "script's lib-sourcing line changed; update this helper"
    return text.replace(source_line, f'source "{ROOT}/tooling/lib/skills-common.sh"')


# A fake `rm` shadowing the real binary as a shell function (bash resolves a
# bare command name to a function before PATH lookup). Regardless of whether
# the guard under test holds, no `rm` invocation in these tests can ever touch
# a real path — the mock only logs what it *would* have deleted. This matters
# specifically because these tests exist to exercise the failure mode where a
# guard regresses and an absolute system path (e.g. "/etc") is computed; a
# real `rm -rf` there would be catastrophic on whatever machine runs pytest.
_MOCK_RM = 'rm() { printf "MOCK_RM_CALLED:%s\\n" "$*" >&2; return 1; }'


def test_vendor_one_aborts_instead_of_deleting_rooted_path_on_empty_dest_root():
    """Regression for the SC2115 hardening (#157): vendor_one's original fix
    guarded `${dest:?}`, but dest is built as "$dest_root/$name" — string
    concatenation with a literal "/" means dest can never actually be empty
    even when dest_root is (it becomes "/$name" instead), so a dest-only
    guard can't catch this. The fix now guards dest_root directly at the
    point dest is built. Prove it: with dest_root empty and name="etc", a
    dest-only guard would let `rm -rf "/etc"` through; the fixed script must
    abort before `rm` (mocked below, never the real binary) is ever called."""
    bash_script = f"""
set -euo pipefail
{_MOCK_RM}
{_source_functions_only()}
vendor_one "etc" ""
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0, (
        f"vendor_one should have aborted on empty dest_root; "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "MOCK_RM_CALLED" not in result.stderr, (
        "the guard should abort before rm is ever reached, mocked or not: "
        f"stderr={result.stderr!r}"
    )


# The literal guarded expression from the prune loop in tooling/vendor-skills.sh
# (main()'s --prune branch). #377 moved the `${dest_root:?}` guard out of the
# `rm -rf` call itself and into this separate `target=` assignment (so the
# same resolved target can also be checked by confirm_child_of_dest_root
# before deletion) — kept as a module-level constant, cross-checked against
# the live script by test_prune_guard_expression_matches_script below, so a
# future edit to the real guard's syntax fails loudly here instead of leaving
# this test silently exercising an expression the script no longer has.
_PRUNE_TARGET_GUARD_LINE = '      target="${dest_root:?}/$old"'


def test_prune_guard_expression_matches_script():
    """Guards against this test file drifting from the real prune loop: if
    someone edits the guard in tooling/vendor-skills.sh without updating the
    hand-typed expression below, this fails and says so explicitly."""
    script_text = SCRIPT.read_text()
    assert _PRUNE_TARGET_GUARD_LINE in script_text, (
        "tooling/vendor-skills.sh's prune-loop target guard no longer matches "
        f"the expression this test exercises ({_PRUNE_TARGET_GUARD_LINE!r}); "
        "update both together"
    )


def test_prune_rm_guard_aborts_on_empty_dest_root():
    """Companion regression for the prune loop's own `${dest_root:?}` guard
    (the pattern vendor_one's fix above was brought in line with): an empty
    dest_root there must abort rather than expand to `rm -rf "/$old"`. Uses
    the exact expression from tooling/vendor-skills.sh (kept in sync by
    test_prune_guard_expression_matches_script above) with `rm` mocked, so a
    regressed guard would be caught here rather than deleting a real path."""
    bash_script = f"""
set -euo pipefail
{_MOCK_RM}
dest_root=""
old="etc"
{_PRUNE_TARGET_GUARD_LINE.strip()}
rm -rf "$target"
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert "dest_root" in result.stderr
    assert "MOCK_RM_CALLED" not in result.stderr, (
        "the guard should abort before rm is ever reached, mocked or not: "
        f"stderr={result.stderr!r}"
    )


# --- #377: the marker's trust boundary, --dry-run, and provenance/UX gaps ---


def test_prune_rejects_path_traversal_marker_line(tmp_path):
    """Regression for #377's reproduction: the marker is a generated,
    do-not-hand-edit file a reviewer skims rather than reads closely. A
    planted (or malformed) line like "../../src" must never reach OLD_NAMES
    -- and therefore never reach the --prune `rm -rf` -- even though nothing
    about the marker's own format previously stopped it. Plants a real
    victim directory one level above the target repo, exactly mirroring the
    issue's own reproduction (a marker line of "../../src" deleting
    <target>/../src)."""
    target = tmp_path / "target-repo"
    target.mkdir()

    run_vendor(target)

    marker = target / ".claude" / "skills" / ".atlas-vendored"
    victim = tmp_path / "src"
    victim.mkdir()
    (victim / "important.txt").write_text("must survive\n")

    with marker.open("a") as f:
        f.write("../../src\n")

    result = run_vendor_raw(target, "--prune")
    assert result.returncode == 0, result.stderr
    assert "ignoring malformed marker line" in result.stderr
    assert "../../src" in result.stderr

    # The victim, one level above the target repo, must be completely
    # untouched.
    assert victim.is_dir()
    assert (victim / "important.txt").read_text() == "must survive\n"

    # The malformed line must not survive the marker rewrite either.
    assert "../../src" not in marker.read_text()


def test_refresh_without_prune_also_rejects_a_traversal_marker_line(tmp_path):
    """Same as above but without --prune: the malformed line must be dropped
    (and warned about) on an ordinary refresh too, not only when --prune is
    passed -- OLD_NAMES feeds vendor_one's collision check as well as the
    prune loop, so an unvalidated entry there could also mislead that check."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)

    marker = target / ".claude" / "skills" / ".atlas-vendored"
    with marker.open("a") as f:
        f.write("/etc/passwd\n")

    result = run_vendor_raw(target)
    assert result.returncode == 0, result.stderr
    assert "ignoring malformed marker line" in result.stderr
    assert "/etc/passwd" in result.stderr
    assert "/etc/passwd" not in marker.read_text()


def test_forged_marker_name_does_not_bypass_the_collision_check_on_refresh(tmp_path):
    """Regression for a Major finding from Copilot and CodeRabbit on this
    PR: is_bare_skill_name only rules out a malformed *shape* (a traversal
    segment, an absolute path). A well-formed but falsely claimed marker
    line -- a real skill name the marker lists as previously vendored, for
    a directory this tool never actually touched -- previously still
    satisfied vendor_one's #175 collision check (`contains "$name"
    "${OLD_NAMES[@]}"` alone) and got silently `rm -rf`'d and overwritten
    without --force. Plants exactly that: a hand-authored
    "checking-restraint" directory (no generated-marker comment in its
    SKILL.md, i.e. never actually vendored) alongside a marker that falsely
    claims it was."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    colliding = skills_dir / "checking-restraint"
    colliding.mkdir(parents=True)
    (colliding / "SKILL.md").write_text(
        "# hand-authored, never vendored by this tool\n"
    )
    (colliding / "my-private-notes.txt").write_text("do not delete\n")
    marker = skills_dir / ".atlas-vendored"
    marker.write_text(
        "# code-quality-atlas vendored skills — do not hand-edit; regenerate with tooling/vendor-skills.sh\n"
        "# format=1\n"
        "checking-restraint\n"
    )

    result = run_vendor_raw(target)
    assert result.returncode != 0, (
        "a forged marker claim must not let this run silently succeed while "
        f"overwriting non-owned content: stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "checking-restraint" in result.stderr
    assert "skipping" in result.stderr.lower() or "skipped" in result.stderr.lower()

    # The critical assertion: the hand-authored content must be completely
    # untouched, exactly like the #175 regression this mirrors.
    assert (
        colliding / "SKILL.md"
    ).read_text() == "# hand-authored, never vendored by this tool\n"
    assert (colliding / "my-private-notes.txt").read_text() == "do not delete\n"


def test_forged_stale_marker_name_does_not_authorize_prune_deletion(tmp_path):
    """Same forgery, on the --prune path instead of the collision path: a
    marker line naming a real skill the current run doesn't vendor (so it's
    "stale") for a directory this tool never actually touched must not let
    --prune delete it. confirm_child_of_dest_root alone doesn't catch this
    -- the forged name's path is a perfectly legitimate child of dest_root;
    it's real ownership evidence (is_tool_vendored_skill_dir) that's needed
    here, the same fix as the collision-check regression above."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    victim = skills_dir / "not-actually-vendored"
    victim.mkdir(parents=True)
    (victim / "SKILL.md").write_text("# hand-authored, never vendored by this tool\n")
    marker = skills_dir / ".atlas-vendored"
    marker.write_text(
        "# code-quality-atlas vendored skills — do not hand-edit; regenerate with tooling/vendor-skills.sh\n"
        "# format=1\n"
        "not-actually-vendored\n"
    )

    result = run_vendor_raw(target, "--prune")
    assert result.returncode == 0, result.stderr
    assert "not-actually-vendored" in result.stderr
    assert "does not look like something this tool vendored" in result.stderr

    # The critical assertion: survives untouched, and stays recorded in the
    # marker rather than being silently dropped now that it wasn't deleted.
    assert victim.is_dir()
    assert (
        victim / "SKILL.md"
    ).read_text() == "# hand-authored, never vendored by this tool\n"
    assert "not-actually-vendored" in marker_names(target)


def test_dry_run_creates_nothing(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    result = run_vendor_raw(target, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert not (target / ".claude").exists()
    assert "(dry-run) would vendor" in result.stdout


def test_dry_run_does_not_modify_an_existing_vendored_target(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)

    marker = target / ".claude" / "skills" / ".atlas-vendored"
    before_marker = marker.read_text()
    before_mtime = marker.stat().st_mtime_ns
    skill_md = target / ".claude" / "skills" / "checking-restraint" / "SKILL.md"
    before_skill = skill_md.read_text()

    result = run_vendor_raw(target, "--dry-run")
    assert result.returncode == 0, result.stderr

    assert marker.read_text() == before_marker
    assert marker.stat().st_mtime_ns == before_mtime
    assert skill_md.read_text() == before_skill


def test_dry_run_prune_reports_without_deleting(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    run_vendor(target, "--collapsed")  # leaves standalone names orphaned in the marker

    collapsed_dir = target / ".claude" / "skills"
    assert (collapsed_dir / "checking-restraint").is_dir()

    result = run_vendor_raw(target, "--collapsed", "--dry-run", "--prune")
    assert result.returncode == 0, result.stderr
    assert "(dry-run) would prune stale: checking-restraint" in result.stdout
    assert (collapsed_dir / "checking-restraint").is_dir()  # untouched


def test_refresh_without_prune_notes_stale_names(tmp_path):
    """#377 UX gap: a refresh with no --prune previously re-listed withdrawn
    lenses in the marker forever with no indication anything was stale or
    that --prune would remove them."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    run_vendor(target, "--collapsed")

    result = run_vendor_raw(target, "--collapsed")
    assert result.returncode == 0, result.stderr
    assert "checking-restraint" in result.stdout
    assert "re-run with --prune to remove them" in result.stdout


# --- #389: --uninstall removes everything this tool vendored and stops --
# there was previously no teardown path at all (--prune only drops names
# that fell out of the current vendoring run, while still vendoring the
# rest).


def test_uninstall_removes_every_vendored_skill_and_the_marker(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    marker = skills_dir / ".atlas-vendored"
    assert (skills_dir / "checking-restraint").is_dir()
    assert marker.exists()

    result = run_vendor_raw(target, "--uninstall")
    assert result.returncode == 0, result.stderr
    assert f"Uninstalled {N_SKILLS} skill(s)" in result.stdout

    # Every vendored skill, the marker, and the attribution files are gone;
    # an emptied .claude/skills/ is removed too.
    assert not skills_dir.exists()


def test_uninstall_dry_run_reports_without_deleting(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"

    result = run_vendor_raw(target, "--uninstall", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "(dry-run) would remove: " in result.stdout
    assert f"would remove {N_SKILLS} skill(s)" in result.stdout
    assert "no files were actually removed" in result.stdout

    # Untouched.
    assert (skills_dir / "checking-restraint").is_dir()
    assert (skills_dir / ".atlas-vendored").exists()


def test_uninstall_nothing_vendored_is_a_no_op(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()

    result = run_vendor_raw(target, "--uninstall")
    assert result.returncode == 0, result.stderr
    assert "Nothing to uninstall" in result.stdout
    # Must not create .claude/skills/ just to report there's nothing there.
    assert not (target / ".claude").exists()


def test_uninstall_marker_present_but_names_empty_does_not_crash(tmp_path):
    """Sibling gap to test_vendor_all_collisions_leaves_marker_names_empty_without_crashing
    above, but in do_uninstall rather than write_marker_and_summary: that fix
    guarded marker_names, but do_uninstall's own `for old in "${OLD_NAMES[@]}"`
    (and the skipped_names rewrite loop further down the same function) were
    left unguarded. A marker file that EXISTS but names zero skills -- header/
    format-comment lines only, as here, or every data line malformed -- leaves
    OLD_NAMES genuinely empty going into --uninstall; `[ ! -f "$marker" ]`
    above only rules out a missing file, not an empty one. Under `set -u` on
    bash <4.4 (the script targets bash 3.2/macOS), "${OLD_NAMES[@]}" on a
    zero-element array raises 'unbound variable' rather than iterating zero
    times -- not reproducible on the bash >=4.4 this suite runs under, so this
    only asserts the observable contract (clean, non-crashing completion)."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / ".atlas-vendored").write_text(
        "# code-quality-atlas vendored skills — do not hand-edit; "
        "regenerate with tooling/vendor-skills.sh\n"
        "# format=1\n"
    )

    result = run_vendor_raw(target, "--uninstall")
    assert result.returncode == 0, result.stderr
    assert "unbound variable" not in result.stderr
    assert "Uninstalled 0 skill(s)" in result.stdout
    # Nothing left to vendor into this target -- the emptied marker/dir are
    # cleaned up exactly as a genuinely-empty uninstall should.
    assert not skills_dir.exists()


def test_uninstall_leaves_a_non_tool_vendored_directory_in_place(tmp_path):
    """Same ownership check --prune's stale-removal relies on
    (is_tool_vendored_skill_dir): a marker line naming a directory that no
    longer carries this tool's generated-marker comment must not be deleted
    by --uninstall either, and must survive in a rewritten marker rather
    than being silently dropped."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    victim = skills_dir / "checking-restraint"
    # Overwrite with hand-authored content carrying none of this tool's
    # generated-marker comment, simulating a user who edited it in place.
    (victim / "SKILL.md").write_text("# hand-edited, no longer tool-owned\n")

    result = run_vendor_raw(target, "--uninstall")
    assert result.returncode == 1
    assert "does not look like something this tool vendored" in result.stderr
    assert "left 1 name(s) in place" in result.stderr.lower()

    assert victim.is_dir()
    assert (victim / "SKILL.md").read_text() == "# hand-edited, no longer tool-owned\n"
    assert marker_names(target) == {"checking-restraint"}
    # Every other, still-tool-owned skill was actually removed.
    assert not (skills_dir / "tracing-correctness-and-invariants").exists()


def test_uninstall_force_removes_a_non_tool_vendored_directory_too(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    victim = skills_dir / "checking-restraint"
    (victim / "SKILL.md").write_text("# hand-edited, no longer tool-owned\n")

    result = run_vendor_raw(target, "--uninstall", "--force")
    assert result.returncode == 0, result.stderr
    assert not skills_dir.exists()


def test_uninstall_leaves_a_hand_edited_notice_in_place(tmp_path):
    """CodeRabbit finding on #389: NOTICE.md/LICENSE-CC-BY-4.0 have no
    per-directory ownership marker the way a skill's SKILL.md does, so
    --uninstall must check NOTICE.md's own attribution signature before
    deleting either file -- otherwise a user who hand-edited NOTICE.md (or
    replaced it) after a real vendoring run would have it silently deleted
    once every skill directory it listed was gone or already removed."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    notice = skills_dir / "NOTICE.md"
    license_file = skills_dir / "LICENSE-CC-BY-4.0"
    notice.write_text("# hand-edited, no longer this tool's attribution text\n")

    result = run_vendor_raw(target, "--uninstall")
    assert result.returncode == 1
    assert "does not look like something this tool wrote" in result.stderr

    # Every skill directory was still removed -- only the attribution files
    # (and the marker recording that nothing else is left) are protected.
    assert not (skills_dir / "checking-restraint").exists()
    assert (
        notice.read_text() == "# hand-edited, no longer this tool's attribution text\n"
    )
    assert license_file.exists()
    assert (skills_dir / ".atlas-vendored").exists()


def test_uninstall_force_removes_a_hand_edited_notice_too(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    (skills_dir / "NOTICE.md").write_text("# hand-edited\n")

    result = run_vendor_raw(target, "--uninstall", "--force")
    assert result.returncode == 0, result.stderr
    assert not skills_dir.exists()


def test_uninstall_dry_run_warns_about_hand_edited_notice_without_deleting(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    notice = skills_dir / "NOTICE.md"
    notice.write_text("# hand-edited\n")

    result = run_vendor_raw(target, "--uninstall", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "does not look like something this tool wrote" in result.stderr
    assert notice.read_text() == "# hand-edited\n"
    assert (skills_dir / "checking-restraint").is_dir()


def test_marker_has_format_header(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    marker = target / ".claude" / "skills" / ".atlas-vendored"
    assert "# format=1" in marker.read_text().splitlines()


def test_marker_format_mismatch_warns(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    marker = target / ".claude" / "skills" / ".atlas-vendored"
    marker.write_text(marker.read_text().replace("# format=1", "# format=99"))

    result = run_vendor_raw(target)
    assert result.returncode == 0, result.stderr
    assert "format=99" in result.stderr
    assert "format=1" in result.stderr


def test_warns_when_target_is_not_a_git_worktree(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    result = run_vendor_raw(target)
    assert result.returncode == 0, result.stderr
    assert "does not look like a git working tree" in result.stderr


def _init_git_repo(path):
    subprocess.run(["git", "init", "-q"], cwd=str(path), check=True)
    subprocess.run(
        ["git", "config", "user.email", "t@example.com"], cwd=str(path), check=True
    )
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(path), check=True)


def test_warns_when_target_has_uncommitted_skills_changes(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    _init_git_repo(target)

    run_vendor(target)
    subprocess.run(["git", "add", "-A"], cwd=str(target), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(target), check=True)

    # Append rather than replace: keeps the trailing generated-marker
    # comment intact, so this exercises only the git-dirty warning, not the
    # #377-review ownership check (is_tool_vendored_skill_dir) that a
    # wholesale rewrite would also -- correctly -- trip as a collision.
    skill_md = target / ".claude" / "skills" / "checking-restraint" / "SKILL.md"
    skill_md.write_text(skill_md.read_text() + "\n<!-- dirty edit for this test -->\n")

    result = run_vendor_raw(target)
    assert result.returncode == 0, result.stderr
    assert "uncommitted changes" in result.stderr


def test_no_warning_for_a_clean_git_target(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    _init_git_repo(target)

    run_vendor(target)
    subprocess.run(["git", "add", "-A"], cwd=str(target), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(target), check=True)

    result = run_vendor_raw(target)
    assert result.returncode == 0, result.stderr
    assert "does not look like a git working tree" not in result.stderr
    assert "uncommitted changes" not in result.stderr


def test_is_bare_skill_name_accepts_only_the_manifest_name_shape():
    """Direct unit test of the trust-boundary predicate itself (#377):
    exactly what feeds OLD_NAMES, which in turn feeds the --prune `rm -rf`
    and vendor_one's collision check."""
    bash_script = f"""
set -euo pipefail
{_source_functions_only()}
for name in "checking-restraint" "auditing-config-and-build-hygiene" "a" "a1-2" "a-b-c-9"; do
  is_bare_skill_name "$name" || {{ printf 'REJECTED:%s\\n' "$name"; exit 1; }}
done
for bad in "../../victim" "/etc/passwd" "UPPER" "with space" "trailing/slash" "dot.name" ".."; do
  if is_bare_skill_name "$bad"; then
    printf 'ACCEPTED:%s\\n' "$bad"
    exit 1
  fi
done
printf 'OK\\n'
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert result.stdout.strip() == "OK"


def test_is_bare_skill_name_rejects_empty_string():
    # A bare empty argument, exercised separately from the loop above since
    # an empty string in a bash for-loop word list is easy to get wrong.
    bash_script = f"""
set -euo pipefail
{_source_functions_only()}
is_bare_skill_name ""
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0


def test_confirm_child_of_dest_root_rejects_a_mismatched_parent(tmp_path):
    """Direct unit test of the defense-in-depth check (#377): unreachable
    through main()'s own flow today (is_bare_skill_name already rules out
    anything that could mismatch), which is exactly why it needs its own
    test rather than only integration coverage through main(). Tests the
    function in isolation -- it never calls rm itself (main()'s prune loop
    does, only after this check passes), so there's no rm call to mock or
    assert against here; the real proof is the returncode and message below,
    plus the integration-level test_prune_rejects_path_traversal_marker_line,
    which does exercise a real rm call (atlas review round-1 finding on this
    PR, dropping a vacuous MOCK_RM assertion this test previously carried)."""
    dest_root = tmp_path / "dest_root"
    dest_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    bash_script = f"""
set -euo pipefail
{_source_functions_only()}
confirm_child_of_dest_root "{outside}/victim" "{dest_root}"
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert "refusing to delete" in result.stderr


def test_confirm_child_of_dest_root_accepts_a_true_child(tmp_path):
    dest_root = tmp_path / "dest_root"
    dest_root.mkdir()

    bash_script = f"""
set -euo pipefail
{_source_functions_only()}
confirm_child_of_dest_root "{dest_root}/some-skill" "{dest_root}"
"""
    result = subprocess.run(
        ["bash", "-c", bash_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"


# --- #398: the --with-lens-coverage-hook errexit-suspension / atomic-write regressions ---


def test_with_lens_coverage_hook_never_corrupts_a_settings_json_it_cannot_merge_into(
    tmp_path,
):
    """Regression for a Copilot-review finding on PR #398: a target's
    .claude/settings.json with a valid-but-unexpected .hooks shape (an
    object instead of an array under an event name -- itself a malformed
    Claude Code settings.json, but a plausible hand-authored mistake) made
    merge_settings_hook's jq error. vendor_lens_coverage_hook is called as
    `... || exit 1` in main(), and bash suspends errexit for the whole
    duration of a function invoked as the non-final part of an `||` list --
    so the jq failure did not stop execution, and the unguarded
    `... | jq . > "$settings_file"` truncated the target to an EMPTY file
    before ever reporting the error. Confirmed real data loss, not
    theoretical, before the fix (explicit checks + an atomic temp-file-then-
    mv write) landed."""
    target = tmp_path / "target-repo"
    settings_dir = target / ".claude"
    settings_dir.mkdir(parents=True)
    original = (
        '{\n  "hooks": {\n    "PostToolUse": {"matcher": "Read", "hooks": []}\n  }\n}\n'
    )
    (settings_dir / "settings.json").write_text(original)

    result = run_vendor_raw(target, "--with-lens-coverage-hook")
    assert result.returncode != 0, (
        "a merge that can't proceed must fail visibly, not silently succeed: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "settings.json" in result.stderr

    # The critical assertion: the pre-existing file must be byte-for-byte
    # untouched, not truncated/emptied/partially written.
    assert (settings_dir / "settings.json").read_text() == original

    # No stray temp file left behind from the aborted atomic write.
    leftovers = list(settings_dir.glob("settings.json.*"))
    assert leftovers == [], f"temp file(s) not cleaned up: {leftovers}"


def test_with_lens_coverage_hook_ships_the_files_the_gate_needs(tmp_path):
    """The gate reads its lens names from a list beside it (#1549), and its
    setting through the parser beside it (#1548), so a vendored copy without
    either would check nothing."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target, "--with-lens-coverage-hook")
    vendored = target / ".claude" / "hooks" / "lens-coverage"
    for source in ("lens-coverage/lenses.txt", "lib/preference.sh"):
        shipped = ROOT / "hooks" / source
        assert (vendored / shipped.name).read_text() == shipped.read_text()


def _hook_commands(target):
    settings = json.loads((target / ".claude" / "settings.json").read_text())
    return [
        (event, entry["matcher"], hook["command"])
        for event, entries in settings["hooks"].items()
        for entry in entries
        for hook in entry["hooks"]
    ]


def test_vendored_gate_still_blocks_from_a_subfolder(tmp_path):
    """#1552: the stored command was relative to the working directory, so
    after `cd src` the shell exited 127, and only exit 2 blocks a post."""
    target = tmp_path / "target repo"
    (target / "src").mkdir(parents=True)
    result = run_vendor(target, "--with-lens-coverage-hook")
    assert ".claude/settings.json and .gitignore" in result.stdout
    assert "lens-coverage-gate: on" in result.stdout
    prefs = target / ".code-quality-atlas" / "preferences.md"
    prefs.parent.mkdir()
    prefs.write_text("lens-coverage-gate: on\n")
    state = target / ".claude" / ".atlas-lens-coverage" / "s1.txt"
    state.parent.mkdir()
    state.write_text("checking-restraint\n")
    (gate,) = [c for event, _, c in _hook_commands(target) if event == "PreToolUse"]
    post = {"session_id": "s1", "tool_input": {"body": "x (hunting-silent-failures)"}}
    result = subprocess.run(
        ["sh", "-c", gate],
        cwd=target / "src",
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(target)},
        input=json.dumps(post),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2, result.stderr


def test_rerun_rewrites_the_old_relative_hook_commands(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target, "--with-lens-coverage-hook")
    fresh = _hook_commands(target)
    assert len(fresh) == 3
    settings = target / ".claude" / "settings.json"
    old = settings.read_text().replace('\\"$CLAUDE_PROJECT_DIR\\"/', "")
    assert '"command": ".claude/hooks/lens-coverage/' in old
    settings.write_text(old)
    run_vendor(target, "--with-lens-coverage-hook")
    assert _hook_commands(target) == fresh


def test_settings_json_keeps_its_mode_and_stays_a_symlink(tmp_path):
    target = tmp_path / "target-repo"
    (target / ".claude").mkdir(parents=True)
    shared = target / "shared" / "settings.json"
    shared.parent.mkdir()
    shared.write_text('{"model": "opus"}\n')
    shared.chmod(0o664)
    settings = target / ".claude" / "settings.json"
    settings.symlink_to("../shared/settings.json")
    run_vendor(target, "--with-lens-coverage-hook")
    assert settings.is_symlink()
    assert json.loads(shared.read_text())["model"] == "opus"
    assert len(_hook_commands(target)) == 3
    assert stat.S_IMODE(shared.stat().st_mode) == 0o664


@pytest.mark.parametrize("linked", ["settings.json", ".claude"])
def test_a_settings_json_outside_the_target_is_not_written_to(tmp_path, linked):
    """A committed link to ~/.claude/settings.json would wire the hooks, by a
    path inside each project, into every project of this user."""
    home = tmp_path / "home" / ".claude"
    home.mkdir(parents=True)
    (home / "settings.json").write_text("{}\n")
    target = tmp_path / "target-repo"
    target.mkdir()
    if linked == ".claude":
        (target / ".claude").symlink_to(home, target_is_directory=True)
    else:
        (target / ".claude").mkdir()
        (target / ".claude" / linked).symlink_to(home / "settings.json")
    result = run_vendor_raw(target, "--collapsed", "--with-lens-coverage-hook")
    assert result.returncode != 0
    assert "outside the target; no hook was installed" in result.stderr
    assert (home / "settings.json").read_text() == "{}\n"
    assert not (target / ".claude" / "hooks").exists()
    # The skills are finished all the same, marker included.
    marker = (target / ".claude" / "skills" / ".atlas-vendored").read_text()
    assert "# source=" in marker
    assert "settings.json and .gitignore" not in result.stdout


def test_a_new_settings_json_is_not_private_to_its_owner(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target, "--with-lens-coverage-hook")
    mode = stat.S_IMODE((target / ".claude" / "settings.json").stat().st_mode)
    assert mode == stat.S_IMODE((target / ".gitignore").stat().st_mode)


def test_with_lens_coverage_hook_leaves_no_settings_json_when_script_install_fails(
    tmp_path,
):
    """Round-3 atlas review on PR #398: the fix above guarded the merge/
    write path but not vendor_lens_coverage_hook's mkdir/cp/chmod block
    above it, which sits in the same function called as `... || exit 1` in
    main() -- bash suspends errexit for a function's ENTIRE body when it's
    invoked as the non-final part of an `||` list, so a failed copy there
    hit the identical silent-false-success failure mode independently:
    confirmed by reproduction (an obstructed hook_dest made mkdir/cp/chmod
    fail loudly on stderr while the run still printed "Vendored
    lens-coverage hook -> ..." and exited 0, having written full
    PostToolUse/PreToolUse wiring into settings.json for two scripts that
    were never actually copied -- an installed-and-working claim for a
    gate that silently was not there at all).

    Fixed by calling vendor_lens_coverage_hook as a bare, untested statement
    (closing the whole errexit-suspension class at once, per the review's
    preferred fix over patching each site) plus an explicit guard around
    the copy block for a clear error message. This reproduces the exact
    obstruction shape from that review: hook_dest already exists as a
    plain file, so mkdir/cp/chmod all fail."""
    target = tmp_path / "target-repo"
    hook_dest = target / ".claude" / "hooks" / "lens-coverage"
    hook_dest.parent.mkdir(parents=True)
    hook_dest.write_text("not a directory\n")

    result = run_vendor_raw(target, "--collapsed", "--with-lens-coverage-hook")
    assert result.returncode != 0, (
        "a failed hook-script install must fail visibly, not report success "
        f"while leaving settings.json wired to scripts that don't exist: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "Vendored lens-coverage hook ->" not in result.stdout, (
        "must not claim success once the copy step failed"
    )

    # The critical assertion: no settings.json was ever written -- the
    # operator must never be told the gate is installed when it is absent.
    assert not (target / ".claude" / "settings.json").exists()


# --- #1341: a run that stops partway still records what it copied ---

COLLAPSED_NAMES = {
    p.parent.name for p in (ROOT / "collapsed/skills").glob("*/SKILL.md")
}


def test_failed_hook_step_leaves_skills_a_rerun_refreshes_and_uninstall_removes(
    tmp_path,
):
    """Regression for #1341: the marker was written only at the very end, so
    a first run whose hook step failed on an invalid settings.json left its
    copied skills unrecorded. After the JSON was fixed, the rerun skipped
    every one as "not vendored by a prior run of this tool", and --uninstall
    removed the license files but none of the skills."""
    target = tmp_path / "target-repo"
    settings = target / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{not json\n")
    skills_dir = target / ".claude" / "skills"
    args = ("--collapsed", "--with-lens-coverage-hook")

    failed = run_vendor_raw(target, *args)
    assert failed.returncode != 0
    assert "is not valid JSON" in failed.stderr
    assert settings.read_text() == "{not json\n"
    assert marker_names(target) == COLLAPSED_NAMES

    settings.write_text("{}\n")
    # Prove the rerun really refreshes a directory the failed run left.
    stale = skills_dir / min(COLLAPSED_NAMES) / "stale-file.txt"
    stale.write_text("from the failed run\n")
    rerun = run_vendor(target, *args)
    assert f"Vendored {len(COLLAPSED_NAMES)} skill(s)" in rerun.stdout
    assert "skipping" not in rerun.stderr
    assert not stale.exists()
    marker_lines = (skills_dir / ".atlas-vendored").read_text().splitlines()
    assert any(line.startswith("# source=") for line in marker_lines)
    # One line a name: the rerun rewrites the early record, not adds to it.
    assert sorted(x for x in marker_lines if not x.startswith("#")) == sorted(
        COLLAPSED_NAMES
    )

    uninstalled = run_vendor(target, "--uninstall")
    assert f"Uninstalled {len(COLLAPSED_NAMES)} skill(s)" in uninstalled.stdout
    assert not skills_dir.exists()


def test_uninstall_after_a_run_that_stopped_before_the_attribution_files(tmp_path):
    """#1341's other interruption points: a run that stops right after the
    copies, before NOTICE.md or anything later is written, must also leave
    the copied skills recorded, and never claim a directory it skipped."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    # A directory where the notice file goes makes its write fail.
    (skills_dir / "NOTICE.md").mkdir(parents=True)
    mine = min(COLLAPSED_NAMES)
    (skills_dir / mine).mkdir()
    (skills_dir / mine / "SKILL.md").write_text("# hand-authored\n")

    failed = run_vendor_raw(target, "--collapsed")
    assert failed.returncode != 0
    assert "NOTICE.md" in failed.stderr
    assert marker_names(target) == COLLAPSED_NAMES - {mine}

    # A second run that stops at the same point adds no duplicate lines.
    assert run_vendor_raw(target, "--collapsed").returncode != 0
    marker_lines = (skills_dir / ".atlas-vendored").read_text().splitlines()
    assert sorted(marker_lines) == sorted(COLLAPSED_NAMES - {mine})

    (skills_dir / "NOTICE.md").rmdir()
    run_vendor(target, "--uninstall")
    assert [p.name for p in skills_dir.iterdir()] == [mine]
    assert (skills_dir / mine / "SKILL.md").read_text() == "# hand-authored\n"


def test_uninstalling_a_partial_run_keeps_a_license_that_was_already_there(tmp_path):
    """A run that stopped before the attribution files never wrote the
    license, so --uninstall must not delete one the target repo had."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    (skills_dir / "NOTICE.md").mkdir(parents=True)
    license_file = skills_dir / "LICENSE-CC-BY-4.0"
    license_file.write_text("the target repo's own copy\n")

    assert run_vendor_raw(target, "--collapsed").returncode != 0
    assert license_file.read_text() == "the target repo's own copy\n"
    (skills_dir / "NOTICE.md").rmdir()
    result = run_vendor(target, "--uninstall")
    assert "leaving" in result.stderr
    assert [p.name for p in skills_dir.iterdir()] == ["LICENSE-CC-BY-4.0"]


def test_a_run_that_stopped_between_the_notice_and_the_license_keeps_the_license(
    tmp_path,
):
    """The notice is this tool's, but the run never got to the license: the
    one that is there is the target repo's. A signed notice alone must not
    let --uninstall delete it."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    # A directory where the license file goes, holding one of the same name
    # as a directory, makes the copy fail after the notice is written.
    (skills_dir / "LICENSE-CC-BY-4.0" / "LICENSE-CC-BY-4.0").mkdir(parents=True)
    assert run_vendor_raw(target, "--collapsed").returncode != 0
    assert "tooling/vendor-skills.sh" in (skills_dir / "NOTICE.md").read_text()

    (skills_dir / "LICENSE-CC-BY-4.0" / "LICENSE-CC-BY-4.0").rmdir()
    (skills_dir / "LICENSE-CC-BY-4.0").rmdir()
    license_file = skills_dir / "LICENSE-CC-BY-4.0"
    license_file.write_text("the target repo's own copy\n")
    result = run_vendor(target, "--uninstall")
    assert "leaving" in result.stderr
    assert [p.name for p in skills_dir.iterdir()] == ["LICENSE-CC-BY-4.0"]
    assert license_file.read_text() == "the target repo's own copy\n"


def test_uninstalling_a_run_that_stopped_after_the_license_removes_it(tmp_path):
    """The other side: this run wrote the license and then stopped, so the
    marker says so and --uninstall leaves nothing behind, also when the
    notice is gone by then."""
    target = tmp_path / "target-repo"
    skills_dir = target / ".claude" / "skills"
    skills_dir.mkdir(parents=True)
    (target / ".claude" / "settings.json").write_text("{not json\n")
    failed = run_vendor_raw(target, "--collapsed", "--with-lens-coverage-hook")
    assert failed.returncode != 0
    assert (skills_dir / "LICENSE-CC-BY-4.0").is_file()
    assert "# source=" not in (skills_dir / ".atlas-vendored").read_text()

    (skills_dir / "NOTICE.md").unlink()
    result = run_vendor(target, "--uninstall")
    assert "leaving" not in result.stderr
    assert not skills_dir.exists()


def test_uninstalling_again_after_a_kept_notice_still_removes_the_license(tmp_path):
    """An --uninstall that leaves an edited NOTICE.md rewrites the marker.
    That marker still says the run finished, so once the notice is gone the
    next --uninstall removes the license this tool wrote."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    skills_dir = target / ".claude" / "skills"
    (skills_dir / "NOTICE.md").write_text("edited\n")
    assert run_vendor_raw(target, "--uninstall").returncode == 1

    (skills_dir / "NOTICE.md").unlink()
    result = run_vendor(target, "--uninstall")
    assert "leaving" not in result.stderr
    assert not skills_dir.exists()


def test_collect_skill_names_sorts_under_the_c_locale(tmp_path):
    """`collect_skill_names` is sourced and called directly, against a
    temp skills/ tree and a `sort` shim first on PATH that records the
    LC_ALL it was run with and then runs the real sort. The names come
    back in byte order (`-l` before `i`), and the sort ran with
    LC_ALL=C, which is what keeps the order the same on a machine whose
    own locale collates differently (issue #829). Where the glob already
    expands in C order the order assertion alone cannot fail: dropping
    `LC_ALL=C` from the sort fails the recorded-locale assertion, and
    dropping the sort leaves the shim's record unwritten."""
    import shutil

    real_sort = shutil.which("sort")
    assert real_sort is not None
    for name in ("reviewing-agentic-safety", "reviewing-agent-legibility", "b", "a"):
        (tmp_path / "skills" / name).mkdir(parents=True)
        (tmp_path / "skills" / name / "SKILL.md").write_text("x\n")
    (tmp_path / "skills" / "no-skill-file").mkdir()
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    record = tmp_path / "sort-locale"
    shim = shim_dir / "sort"
    shim.write_text(
        "#!/bin/sh\n"
        f'printf \'%s\' "${{LC_ALL-unset}}" > "{record}"\n'
        f'exec "{real_sort}" "$@"\n'
    )
    shim.chmod(0o755)
    result = subprocess.run(
        [
            "bash",
            "-c",
            (
                f'PATH="{shim_dir}:$PATH"; SKILLS_SUBDIR=skills; '
                f'source "{ROOT}/tooling/lib/skills-common.sh"; '
                'collect_skill_names && printf "%s\\n" "${SKILL_NAMES[@]}"'
            ),
        ],
        cwd=str(tmp_path),
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "en_US.UTF-8"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "a",
        "b",
        "reviewing-agent-legibility",
        "reviewing-agentic-safety",
    ]
    assert record.read_text() == "C"


# --- #1553: whose directory a relative path belongs to. These run a copy of
# the suite: before the fix each one changed the clone the script lives in.


@pytest.fixture
def suite(tmp_path):
    clone = tmp_path / "atlas"
    for part in ("tooling", "skills", "hooks", "docs"):
        shutil.copytree(ROOT / part, clone / part)
    shutil.copy(ROOT / "LICENSE-CC-BY-4.0", clone)
    _init_git_repo(clone)
    subprocess.run(["git", "add", "-A"], cwd=clone, check=True)
    subprocess.run(["git", "commit", "-qm", "suite"], cwd=clone, check=True)
    return clone


def _run_copy(clone, cwd, *args):
    result = subprocess.run(
        [str(clone / "tooling" / SCRIPT.name), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result


def _changed_paths(clone):
    return subprocess.run(
        ["git", "status", "--porcelain", "-z"],
        cwd=clone,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_a_dot_target_is_the_callers_repo_for_vendoring_and_uninstall(suite, tmp_path):
    repo = tmp_path / "my repo"
    repo.mkdir()
    _run_copy(suite, repo, ".")
    assert len(marker_names(repo)) == N_SKILLS
    _run_copy(suite, repo, ".", "--uninstall")
    assert not (repo / ".claude" / "skills").exists()
    assert _changed_paths(suite) == ""


def test_a_relative_target_name_is_resolved_from_the_callers_directory(suite, tmp_path):
    """`docs` also exists inside the clone, which is where the run used to go."""
    (tmp_path / "docs").mkdir()
    _run_copy(suite, tmp_path, "docs")
    assert len(marker_names(tmp_path / "docs")) == N_SKILLS
    assert _changed_paths(suite) == ""


def test_a_callers_own_skills_folder_is_not_taken_for_the_suite(suite, tmp_path):
    repo = tmp_path / "with-skills"
    (repo / "skills" / "their-own").mkdir(parents=True)
    (repo / "skills" / "their-own" / "SKILL.md").write_text("mine\n")
    _init_git_repo(repo)
    _run_copy(suite, repo, str(repo))
    assert len(marker_names(repo)) == N_SKILLS
    assert "their-own" not in marker_names(repo)


def test_a_symlink_to_the_clone_still_counts_as_the_clone(suite, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(suite, target_is_directory=True)
    _run_copy(suite, tmp_path, "link")
    marker = suite / ".claude" / "skills" / ".atlas-vendored"
    assert "@<self>" in marker.read_text()


# --- #1551: another project's attribution files, and what a stale name means.


def test_a_notice_and_license_already_there_survive_vendoring_and_uninstall(tmp_path):
    target = tmp_path / "target-repo"
    skills = target / ".claude" / "skills"
    skills.mkdir(parents=True)
    theirs = {"NOTICE.md": "their notice\n", "LICENSE-CC-BY-4.0": "their license\n"}
    for name, text in theirs.items():
        (skills / name).write_text(text)
    for _ in range(2):  # a rerun has the marker of the first run
        result = run_vendor(target, "--collapsed")
        assert "NOTICE.md was not written by this tool" in result.stderr
        assert {name: (skills / name).read_text() for name in theirs} == theirs
        ours = (skills / "NOTICE-code-quality-atlas.md").read_text()
        assert "`LICENSE-CC-BY-4.0-code-quality-atlas`" in ours
        assert (skills / "LICENSE-CC-BY-4.0-code-quality-atlas").read_text() == (
            ROOT / "LICENSE-CC-BY-4.0"
        ).read_text()
    run_vendor(target, "--uninstall")
    assert {p.name: p.read_text() for p in skills.iterdir()} == theirs


@pytest.mark.parametrize("rerun", [True, False], ids=["rerun", "no-rerun"])
@pytest.mark.parametrize("name", ["NOTICE.md", "LICENSE-CC-BY-4.0"])
def test_attribution_replaced_after_the_install_is_kept_too(tmp_path, name, rerun):
    """The marker says that this tool wrote a file of that name, not that it is
    still the same file."""
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target, "--collapsed")
    skills = target / ".claude" / "skills"
    (skills / name).write_text("theirs\n")
    if rerun:
        result = run_vendor(target, "--collapsed")
        assert f"{name} was not written by this tool" in result.stderr
        assert (skills / name).read_text() == "theirs\n"
    run_vendor_raw(target, "--uninstall")
    assert (skills / name).read_text() == "theirs\n"


def test_switching_forms_says_the_old_skills_belong_to_the_other_form(tmp_path):
    target = tmp_path / "target-repo"
    target.mkdir()
    run_vendor(target)
    to_collapsed = run_vendor(target, "--collapsed").stdout
    assert f"{N_SKILLS} previously-vendored skill(s) belong to the standalone" in (
        to_collapsed
    )
    assert "no longer in the suite" not in to_collapsed
    assert "belong to the collapsed form" in run_vendor(target).stdout
