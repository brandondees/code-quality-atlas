# SPDX-License-Identifier: MIT
"""D1266: Node end to end. The image's toolchain bin directory goes first
on PATH for setup commands, approved test commands and the grounding
pass; a declared checkout-relative setup output moves under the fixed
outputs root before the deny-all flip and is linked into each execution
copy, and a PR tree that already has that path refuses by name. The
shell fragments run here under a real `sh` against temporary trees; the
runner and bridge wiring runs against the fakes."""

import subprocess

from atlas_reviewer.bridge import Status, _stage_failure_note, run_bridge
from atlas_reviewer.bridge_staging import SourceTrees, Staged
from atlas_reviewer.domain import RunnerStatus
from atlas_reviewer.env_paths import (
    OUTPUT_COLLISION_EXIT,
    OUTPUTS_ROOT,
    link_outputs_step,
    relative_outputs,
    relocate_outputs_script,
    toolchain_path_preamble,
)
from atlas_reviewer.fakes import ExecRule, FakeSprites, MemoryLedger
from atlas_reviewer.interpreter import TrustedPython
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import SetupSpec, setup_command_script

from .helpers import HEAD, OLD, FakeClock, source_tarball
from .test_bridge_runs import framed, staged

NAME = "cqa-rev-20261213-120000-node01"


def sh(script):
    return subprocess.run(
        ["sh", "-c", script], capture_output=True, text=True, check=False
    )


def node_dir(base, version, executable=True):
    bin_dir = base / version / "bin"
    bin_dir.mkdir(parents=True)
    node = bin_dir / "node"
    node.write_text("#!/bin/sh\necho node\n")
    node.chmod(0o755 if executable else 0o644)
    return bin_dir


# ------------------------------------------------------------ toolchain


def test_the_preamble_picks_the_newest_version_by_number_not_by_text(tmp_path):
    node_dir(tmp_path / "nvm", "v9.11.2")
    newest = node_dir(tmp_path / "nvm", "v24.22.1")
    node_dir(tmp_path / "nvm", "v18.20.0")
    globs = (f"{tmp_path}/nvm/v*/bin",)
    done = sh(toolchain_path_preamble(globs) + 'printf %s "$atlas_tc_path"')
    assert done.stdout == f"{newest}:"


def test_the_preamble_skips_a_directory_without_an_executable_node(tmp_path):
    older = node_dir(tmp_path / "mise", "20.1.0")
    node_dir(tmp_path / "mise", "22.0.0", executable=False)
    globs = (f"{tmp_path}/nvm/v*/bin", f"{tmp_path}/mise/*/bin")
    done = sh(toolchain_path_preamble(globs) + 'printf %s "$atlas_tc_path"')
    assert done.stdout == f"{older}:"


def test_the_first_layout_with_node_wins_over_a_newer_one_later(tmp_path):
    nvm = node_dir(tmp_path / "nvm", "v18.1.0")
    node_dir(tmp_path / "mise", "24.1.0")
    globs = (f"{tmp_path}/nvm/v*/bin", f"{tmp_path}/mise/*/bin")
    done = sh(toolchain_path_preamble(globs) + 'printf %s "$atlas_tc_path"')
    assert done.stdout == f"{nvm}:"


def test_no_toolchain_leaves_the_path_exactly_as_it_was(tmp_path):
    globs = (f"{tmp_path}/absent/v*/bin",)
    done = sh(
        "PATH=/usr/bin:/bin; "
        + toolchain_path_preamble(globs)
        + 'PATH="$atlas_tc_path$PATH"; printf %s "$PATH"'
    )
    assert done.returncode == 0
    assert done.stdout == "/usr/bin:/bin"


def test_a_setup_command_finds_the_toolchain_first_on_path():
    script = setup_command_script(
        ("npm", "ci"), TrustedPython("/usr/bin/python3", "3.14.4"), "/tmp/n"
    )
    assert 'PATH="$atlas_tc_path$PATH"; export PATH;' in script
    assert script.index("atlas_tc_path=") < script.index("npm ci")


# -------------------------------------------------------------- outputs


def test_home_outputs_need_no_move_or_link():
    assert relative_outputs(("node_modules", "~/.cache/x", "a/b")) == (
        "node_modules",
        "a/b",
    )
    assert link_outputs_step("/s", ("~/.npm",)) == ""


def test_the_outputs_move_under_the_root_readable_by_others(tmp_path):
    neutral = tmp_path / "neutral"
    (neutral / "node_modules" / "left-pad").mkdir(parents=True)
    (neutral / "node_modules" / "left-pad" / "index.js").write_text("x")
    (neutral / "web" / "node_modules").mkdir(parents=True)
    root = tmp_path / "outputs"
    done = sh(
        relocate_outputs_script(
            str(neutral), ("node_modules", "web/node_modules", "~/.npm"), str(root)
        )
    )
    assert done.returncode == 0, done.stderr
    assert (root / "node_modules" / "left-pad" / "index.js").read_text() == "x"
    assert (root / "web" / "node_modules").is_dir()
    assert not (neutral / "node_modules").exists()
    assert (root / "node_modules" / "left-pad" / "index.js").stat().st_mode & 0o004


def test_an_output_the_setup_did_not_produce_exits_3_naming_it(tmp_path):
    (tmp_path / "neutral").mkdir()
    done = sh(
        relocate_outputs_script(
            str(tmp_path / "neutral"), ("node_modules",), str(tmp_path / "o")
        )
    )
    assert done.returncode == 3
    assert "the declared setup output node_modules was not produced" in done.stderr


def _link(scratch, outputs, root, before="true"):
    return sh(
        f"{before}\n{link_outputs_step(str(scratch), outputs, str(root))}\n"
        "echo stage=$?"
    )


def test_each_output_is_placed_into_the_copy_as_its_own_tree(tmp_path):
    root = tmp_path / "outputs"
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("x")
    (root / "web" / "node_modules").mkdir(parents=True)
    scratch = tmp_path / "copy"
    scratch.mkdir()
    done = _link(scratch, ("node_modules", "web/node_modules"), root)
    assert "stage=0" in done.stdout, done.stderr
    placed = scratch / "node_modules" / "left-pad" / "index.js"
    assert not (scratch / "node_modules").is_symlink()
    assert placed.read_text() == "x"
    # Hard links: the copy shares the root's file, not a second copy of it.
    assert (
        placed.stat().st_ino == (root / "node_modules/left-pad/index.js").stat().st_ino
    )
    # A parent the PR's tree does not have is created for the placement.
    assert (scratch / "web" / "node_modules").is_dir()
    # What a run adds in its copy never reaches the root.
    (scratch / "node_modules" / "marker").write_text("baseline")
    assert not (root / "node_modules" / "marker").exists()


def test_a_workspace_link_resolves_against_the_copys_own_package(tmp_path):
    """npm's workspace links are relative symlinks out of `node_modules`
    into the project; placed per copy, they resolve to the PR's own
    package in that copy, as in a real checkout."""
    root = tmp_path / "outputs"
    (root / "node_modules" / "@s").mkdir(parents=True)
    (root / "node_modules" / "@s" / "foo").symlink_to("../../packages/foo")
    scratch = tmp_path / "copy"
    (scratch / "packages" / "foo").mkdir(parents=True)
    (scratch / "packages" / "foo" / "index.js").write_text("pr's own")
    done = _link(scratch, ("node_modules",), root)
    assert "stage=0" in done.stdout, done.stderr
    assert (scratch / "node_modules/@s/foo/index.js").read_text() == "pr's own"


def test_a_failed_staging_stays_failed_and_links_nothing(tmp_path):
    scratch = tmp_path / "copy"
    scratch.mkdir()
    done = _link(scratch, ("node_modules",), tmp_path / "o", before="(exit 7)")
    assert "stage=7" in done.stdout
    assert not (scratch / "node_modules").exists()


def test_a_pr_file_at_or_under_an_output_collides(tmp_path):
    scratch = tmp_path / "copy"
    (scratch / "node_modules" / "evil").mkdir(parents=True)
    done = _link(scratch, ("node_modules",), tmp_path / "o")
    assert f"stage={OUTPUT_COLLISION_EXIT}" in done.stdout
    assert not (scratch / "node_modules").is_symlink()


def test_a_symlink_on_the_way_to_an_output_collides(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    scratch = tmp_path / "copy"
    scratch.mkdir()
    (scratch / "web").symlink_to(outside)
    done = _link(scratch, ("web/node_modules",), tmp_path / "o")
    assert f"stage={OUTPUT_COLLISION_EXIT}" in done.stdout
    assert list(outside.iterdir()) == []


def test_a_dangling_symlink_at_the_output_path_collides(tmp_path):
    scratch = tmp_path / "copy"
    scratch.mkdir()
    (scratch / "node_modules").symlink_to(tmp_path / "nowhere")
    done = _link(scratch, ("node_modules",), tmp_path / "o")
    assert f"stage={OUTPUT_COLLISION_EXIT}" in done.stdout


def test_the_collision_exit_is_named_only_when_outputs_were_declared():
    bare = Staged("/r", "/usr/bin/git", {})
    with_outputs = Staged("/r", "/usr/bin/git", {}, setup_outputs=("node_modules",))
    assert "could not be made (exit 86)" in _stage_failure_note(bare, 86)
    note = _stage_failure_note(with_outputs, 86)
    assert "declares as an output (node_modules)" in note
    assert "could not be made (exit 1)" in _stage_failure_note(with_outputs, 1)


# --------------------------------------------------------------- wiring


def _bridge(tmp_path, rules, outputs, calls):
    sprites = FakeSprites(
        rules=(
            *rules,
            ExecRule("npm ci", "", 0),
            ExecRule(
                "atlas-git",
                "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                "atlas-pytest:/usr/bin/python3:3.12.3\n"
                "atlas-shim:/usr/bin/python3:3.12.3\n",
                0,
            ),
            ExecRule(
                "atlas-staged",
                f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n",
                0,
            ),
            ExecRule("atlas-collect", "atlas-collect:0:", 0),
        )
    )
    results = []

    def body(bridge):
        results.append(bridge.staged.setup_outputs)
        for call in calls:
            results.append(bridge.call("run_tests", call))
        return "done"

    tree = source_tarball({"index.js": b"module.exports = 1\n"})
    report = run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(tree, tree, OLD, HEAD),
        body,
        redactor=Redactor(),
        changed=frozenset({"index.js"}),
        name=NAME,
        deadline_s=300.0,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        setup=SetupSpec((("npm", "ci"),), outputs=outputs, tolerate_failure=True),
    )
    return report, results, [argv[-1] for argv in sprites.argv_seen]


def test_the_outputs_move_before_the_flip_and_the_copy_links_them(tmp_path):
    report, results, scripts = _bridge(
        tmp_path,
        (
            ExecRule("__ATLAS_RUN__", staged() + framed(0, b"ok\n"), 0),
            ExecRule("was not produced", "", 0),
        ),
        ("node_modules", "~/.npm"),
        ({},),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    outputs, run = results
    assert outputs == ("node_modules", "~/.npm")
    assert run.status is Status.OK
    move = next(i for i, s in enumerate(scripts) if "was not produced" in s)
    probe = next(i for i, s in enumerate(scripts) if "atlas-git" in s)
    test_run = next(s for s in scripts if "__ATLAS_RUN__" in s)
    assert move < probe
    assert f"cp -al {OUTPUTS_ROOT}/node_modules" in test_run


def test_outputs_that_fail_to_move_withhold_the_tools_by_name(tmp_path):
    """The review path's tolerant spec (D1203): the run goes on, the
    outputs are not linked, and the tools say why."""
    report, results, _scripts = _bridge(
        tmp_path,
        (
            ExecRule(
                "was not produced",
                "the declared setup output node_modules was not produced",
                3,
            ),
        ),
        ("node_modules",),
        ({},),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    outputs, run = results
    assert outputs == ()
    assert run.status is not Status.OK
    assert "node_modules was not produced" in run.error.text


def test_a_colliding_pr_tree_refuses_the_call_by_name(tmp_path):
    report, results, _scripts = _bridge(
        tmp_path,
        (
            ExecRule("__ATLAS_RUN__", f"__ATLAS_STAGE__ {OUTPUT_COLLISION_EXIT}\n", 0),
            ExecRule("was not produced", "", 0),
        ),
        ("node_modules",),
        ({},),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    _outputs, run = results
    assert run.status is Status.UNAVAILABLE
    assert "declares as an output (node_modules)" in run.error.text


def test_placement_runs_after_the_copys_chmod_so_the_root_keeps_its_modes():
    """A hard link shares its inode: the copy's `chmod -R a+rwX` would
    make the root's files writable if the placement ran first."""
    from atlas_reviewer.bridge import ToolLimits, run_test_script
    from atlas_reviewer.bridge_args import Call, Rev

    staged = Staged(
        "/r",
        "/usr/bin/git",
        {Rev.HEAD: "c" * 40},
        shim_python=TrustedPython("/usr/bin/python3", "3.12.3"),
        pytest=TrustedPython("/usr/bin/python3", "3.12.3"),
        setup_outputs=("node_modules",),
    )
    script = run_test_script(
        staged,
        Call("run_tests", (("path", ""),)),
        ToolLimits(max_bytes=1000, timeout_s=60),
    )
    assert script.index("chmod -R a+rwX") < script.index("cp -al")
    assert script.count("chmod") == 1


def test_the_move_strips_write_bits_for_others(tmp_path):
    neutral = tmp_path / "neutral"
    (neutral / "node_modules").mkdir(parents=True)
    loose = neutral / "node_modules" / "loose.js"
    loose.write_text("x")
    loose.chmod(0o666)
    root = tmp_path / "outputs"
    done = sh(relocate_outputs_script(str(neutral), ("node_modules",), str(root)))
    assert done.returncode == 0, done.stderr
    assert (root / "node_modules" / "loose.js").stat().st_mode & 0o022 == 0
