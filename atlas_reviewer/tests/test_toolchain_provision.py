# SPDX-License-Identifier: MIT
"""Issue #819's provision path for the baked toolchain archive: the
runner uploads and extracts the archive on a fresh runner and only then
flips deny-all and proves it; staging finds the toolchain interpreter the
extract landed; and every fallback -- no archive, a stale one, a corrupt
one -- is today's declared setup phase. The corrupt-or-truncated archive
never leaves a half-installed guest running a review. Offline throughout:
fakes and the local runner, no Sprite, no network, no secret."""

import os
from pathlib import Path

from atlas_reviewer.bridge import Status, run_bridge
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.cli import TOOLCHAIN_ROOT as LIVE_TOOLCHAIN_ROOT
from atlas_reviewer.cli import _toolchain_wiring
from atlas_reviewer.domain import CleanupStatus, PrEvent, RunnerStatus
from atlas_reviewer.fakes import ExecRule, FakeSprites, MemoryLedger
from atlas_reviewer.interpreter import PYENV_VERSIONS
from atlas_reviewer.local_runner import LocalSprites
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import (
    TOOLCHAIN_ROOT,
    SetupSpec,
    ToolchainArchive,
    run_session,
)
from atlas_reviewer.toolchain import (
    TOOLCHAIN_ARCHIVE_MAX_BYTES,
    TOOLCHAIN_DIR,
    archive_file_name,
    pack_archive,
    spec_identity,
)

from .helpers import HEAD, OLD, FakeClock, source_tarball
from .test_bridge_runs import framed
from .test_bridge_runs import staged as staged_reply
from .test_setup_phase import DENY_EGRESS

EVENT = PrEvent("example-org/example-app", 42, HEAD)
NAME = "cqa-rev-20261123-120000-abc123"
SETUP_ECHO = ("echo", "atlas-setup-ran")
SPEC_COMMANDS = (
    ("{python}", "-m", "pip", "install", "--no-user", "-r", "requirements.txt"),
)
SPEC_FILES = {"requirements.txt": b"pytest==8.0.0\n"}
IDENTITY = spec_identity(SPEC_COMMANDS, SPEC_FILES)
TOOLCHAIN_PYTHON = f"{TOOLCHAIN_ROOT}/bin/python3"

# The clean-egress answer, and the extract verdict the real script prints
# -- the extract line plus the guest's own answer for the interpreter the
# payload's python resolves through, which the manifest records. The
# recorded base is the link's real resolution, because that is what the
# guest's `readlink -f` answers with.
BAKE_BASE = os.path.realpath("/usr/bin/python3")
EXTRACT_RULE = ExecRule(
    "atlas-toolchain:extracted",
    f"atlas-toolchain:extracted\natlas-toolchain-base:{BAKE_BASE}\n",
    0,
)


def ops(api):
    return [c[0] for c in api.calls]


def _scripts(api):
    return [argv[-1] for argv in api.argv_seen]


def _archive(tmp_path: Path, identity: str = IDENTITY) -> ToolchainArchive:
    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir(exist_ok=True)
    (tree / "bin").mkdir(exist_ok=True)
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    python_link = tree / "bin" / "python3"
    if not python_link.is_symlink():
        python_link.symlink_to("/usr/bin/python3")
    data = pack_archive(tree, identity, base_interpreter=BAKE_BASE)
    return ToolchainArchive(
        archive_file_name(identity), identity, data, BAKE_BASE, str(tree)
    )


def run_toolchain(api, toolchain, *, setup=None, deadline_s=120.0, **kw):
    def body(session):
        session.exec("body", "true")
        return "done"

    return run_session(
        api,
        MemoryLedger(),
        body,
        name=NAME,
        deadline_s=deadline_s,
        clock=FakeClock(),
        toolchain=toolchain,
        setup=setup,
        **kw,
    )


# --------------------------------------------------- the runner lifecycle


def test_a_lease_backend_retries_a_failed_lease_before_the_toolchain_extract(
    tmp_path,
):
    """Issue #1168, option (a), toolchain half: the provisioning lease was
    refused on a lease-wakefulness backend, and the archive's upload and
    extract are a quiet stretch (the long polls cover detached execs
    only), so the lease is asked for once more before the first toolchain
    call. Kills the mutant that drops the retry from the toolchain phase."""
    from atlas_reviewer.ports import WAKEFULNESS_LEASE, RefusedError

    class LeaseRefusedOnce(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

        def keep_awake(self, name, duration_ms):
            first = not [c for c in self.calls if c[0] == "keep_awake"]
            self._record("keep_awake", name, str(duration_ms))
            if first:
                raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    api = LeaseRefusedOnce(rules=DENY_EGRESS + (EXTRACT_RULE,))
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.COMPLETED, report.note
    sequence = ops(api)
    assert sequence.count("keep_awake") == 2, sequence
    second = [i for i, op in enumerate(sequence) if op == "keep_awake"][1]
    first_toolchain_call = next(
        i for i, op in enumerate(sequence) if op in ("exec", "write_file")
    )
    assert second < first_toolchain_call


def test_a_baked_toolchain_uploads_extracts_then_flips_and_proves(tmp_path):
    """The archive path's order: the upload and the extract run before the
    flip -- controller scripts over default-branch-derived content, no PR
    anywhere near -- then the flip, its read-back, the memory cap, the
    behavioral proof, and the body, all under the verified deny-all."""
    api = FakeSprites(rules=DENY_EGRESS + (EXTRACT_RULE,))
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.COMPLETED, report.note
    # The upload and the detached extract's execs -- its launch and its
    # completion poll -- run before the flip; everything after it denied.
    exec_order = [i for i, c in enumerate(api.calls) if c[0] == "exec"]
    flip_call = next(i for i, c in enumerate(api.calls) if c[0] == "set_network_policy")
    before = [
        api.policy_deny_at_exec[n] for n, i in enumerate(exec_order) if i < flip_call
    ]
    after = [
        api.policy_deny_at_exec[n] for n, i in enumerate(exec_order) if i > flip_call
    ]
    assert before and all(flag is False for flag in before)
    assert after and all(after)
    scripts = _scripts(api)
    # The archive rides one fs/write request (recorded among the calls,
    # not the execs); the first exec is its digest read-back, and the
    # archive's guest path is the runner's own -- concurrent runners do
    # not race one fixed upload path.
    assert "sha256sum /tmp/atlas-toolchain-" in scripts[0]
    assert ".tar.gz" in scripts[0]
    writes = [c for c in api.calls if c[0] == "write_file"]
    assert len(writes) == 1
    assert ".tar.gz" in writes[0][2]
    extract = next(
        script for script in scripts if "atlas-toolchain:extracted" in script
    )
    assert ".tar.gz" in extract
    # The extract carries the guest's own answer for the interpreter the
    # payload's python resolves through, matched against the manifest's
    # recorded base interpreter.
    assert "readlink" in extract
    # The behavioral egress proof is D95's contract on every provisioning
    # that ever had the image-default policy in force -- the archive path
    # included: the first exec after the flip is the proof, and a mutation
    # that drops it for this path fails here.
    assert "atlas-egress" in next(
        script
        for script in scripts[scripts.index(extract) :]
        if "atlas-egress" in script
    )
    sequence = ops(api)
    flip = sequence.index("set_network_policy")
    assert sequence[flip : flip + 3] == [
        "set_network_policy",
        "get_network_policy",
        "set_memory_limit",
    ]


def test_the_archive_path_never_runs_the_setup_phase(tmp_path):
    """A runner given both the archive and a spec provisions from the
    archive alone: no pip window opens, the setup commands never exec."""
    api = FakeSprites(rules=DENY_EGRESS + (EXTRACT_RULE,))
    report = run_toolchain(api, _archive(tmp_path), setup=SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert not any("atlas-setup-ran" in s for s in _scripts(api))
    assert api.policy_deny_at_exec[:2] == [False, False]


def test_a_failing_extract_fails_closed_and_destroys(tmp_path):
    """A corrupt or truncated archive -- or any extract the guest refuses
    -- does not leave a half-installed guest running the review: the run
    fails closed, the runner is destroyed verified, and no body exec
    happens."""
    api = FakeSprites(
        rules=(
            ExecRule(
                "atlas-toolchain:extracted",
                "__ATLAS_UNPACK_REFUSED__:unreadable\n",
                2,
            ),
        )
        + DENY_EGRESS
    )
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.FAILED
    assert "toolchain extract failed" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert "true" not in " ".join(_scripts(api))


def test_an_extract_that_gives_no_verdict_fails_closed(tmp_path):
    api = FakeSprites(
        rules=(ExecRule("atlas-toolchain:extracted", "", 0),) + DENY_EGRESS
    )
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.FAILED
    assert "gave no verdict" in report.note
    assert api.live_names() == ()


def test_an_unreadable_archive_fails_closed_before_any_exec(tmp_path):
    """The runner holds the archive to the same standards the controller's
    boundary parse did: an archive that is not a readable toolchain tar
    runs no exec at all."""
    api = FakeSprites(rules=DENY_EGRESS + (EXTRACT_RULE,))
    report = run_toolchain(
        api,
        ToolchainArchive(archive_file_name(IDENTITY), IDENTITY, b"garbage", "/x", "/y"),
    )
    assert report.status is RunnerStatus.FAILED
    assert "not a readable" in report.note
    assert not any(c[0] == "exec" for c in api.calls)
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_an_archive_over_the_byte_cap_fails_closed_before_any_exec():
    api = FakeSprites(rules=DENY_EGRESS + (EXTRACT_RULE,))
    report = run_toolchain(
        api,
        ToolchainArchive(
            archive_file_name(IDENTITY),
            IDENTITY,
            b"\0" * (64 * 1024 * 1024),
            "/x",
            "/y",
        ),
    )
    assert report.status is RunnerStatus.FAILED
    assert "over the" in report.note
    assert not any(c[0] == "exec" for c in api.calls)


def test_a_base_interpreter_the_guest_lacks_falls_back_to_the_setup(tmp_path):
    """The manifest's recorded base interpreter is held against the
    guest's own answer: a mismatch -- a bake from a host whose
    interpreter lives elsewhere -- is a mismatched archive, and with a
    declared spec the run falls back to today's setup phase while egress
    is still available, named on the record."""
    api = FakeSprites(
        rules=(
            ExecRule(
                "atlas-toolchain:extracted",
                "atlas-toolchain:extracted\n"
                "atlas-toolchain-base:/some/other/host/python3.11\n",
                0,
            ),
        )
        + DENY_EGRESS
        + (ExecRule("atlas-setup-ran", "", 0),)
    )
    report = run_toolchain(api, _archive(tmp_path), setup=SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert any("atlas-setup-ran" in s for s in _scripts(api))
    # The setup phase's execs ran before the flip, like any fallback's --
    # upload, extract, interpreter resolution and the setup command, none
    # denied -- and everything after the flip is denied.
    flip = ops(api).index("set_network_policy")
    pre_flip = [c for c in api.calls[:flip] if c[0] == "exec"]
    assert any("atlas-setup-ran" in c[2] for c in pre_flip)
    denies = api.policy_deny_at_exec
    assert len(pre_flip) == len([d for d in denies if not d])
    assert all(denies[len(pre_flip) :])


def test_a_base_interpreter_the_guest_lacks_fails_closed_without_a_spec(tmp_path):
    """A promised archive whose interpreter contract the guest cannot
    satisfy, with no declared setup to fall back to, is a failed run and
    a destroyed runner -- never a review on a half-provisioned guest."""
    api = FakeSprites(
        rules=(
            ExecRule(
                "atlas-toolchain:extracted",
                "atlas-toolchain:extracted\n"
                "atlas-toolchain-base:/some/other/host/python3.11\n",
                0,
            ),
        )
        + DENY_EGRESS
    )
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.FAILED
    assert "base interpreter" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert not any("true" in s for s in _scripts(api))


def test_an_extract_that_names_no_base_fails_closed_without_a_spec(tmp_path):
    api = FakeSprites(
        rules=(ExecRule("atlas-toolchain:extracted", "atlas-toolchain:extracted\n", 0),)
        + DENY_EGRESS
    )
    report = run_toolchain(api, _archive(tmp_path))
    assert report.status is RunnerStatus.FAILED
    assert "base interpreter" in report.note
    assert api.live_names() == ()


# ----------------------------------------------------- the local extract


def test_the_extract_lands_the_tree_at_the_toolchain_root(tmp_path):
    """Through the local runner, whose execs are real processes: the
    packed archive's tree lands under the extract root, manifest
    included, the payload's python resolves to the interpreter the
    manifest records, and the extract exec ran before the flip."""
    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir()
    (tree / "bin").mkdir()
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    (tree / "manifest-marker").write_bytes(b"payload\n")
    (tree / "bin" / "python3").symlink_to("/usr/bin/python3")
    base = os.path.realpath("/usr/bin/python3")
    archive = ToolchainArchive(
        archive_file_name(IDENTITY),
        IDENTITY,
        pack_archive(tree, IDENTITY, base_interpreter=base),
        base,
        str(tree),
    )
    root = str(tmp_path / "extracted")
    api = LocalSprites()
    report = run_toolchain(api, archive, toolchain_root=root)
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert (Path(root) / "manifest.json").exists()
    assert (Path(root) / "manifest-marker").read_bytes() == b"payload\n"
    flip = ops(api).index("get_network_policy")
    extract_positions = [
        i
        for i, c in enumerate(api.calls)
        if c[0] == "exec" and "atlas-toolchain:extracted" in c[2]
    ]
    # The create, the digest read-back exec (the fs/write upload itself
    # is not an exec), the socket probe and the hold's create, then the
    # extract: the fifth call this runner ever made, before the flip.
    assert extract_positions == [4]
    assert extract_positions[0] < flip
    # The guest's own answer matched the manifest's record: no setup
    # fallback ran.
    assert not any("atlas-setup-ran" in s for s in _scripts(api))


def test_a_re_sent_toolchain_extract_rebuilds_from_a_fresh_root(tmp_path):
    """The extract's retry shape, run for real: the script starts by
    removing its own root, so a re-sent extract -- the retry a verdict
    loss earns -- lands the same tree whole instead of layering onto a
    half-extracted one."""
    from atlas_reviewer.runner import (
        TOOLCHAIN_TAG,
        decode_exec_output,
        exec_argv,
        parse_exit,
        strip_start,
        toolchain_extract_script,
    )

    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir()
    (tree / "bin").mkdir()
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    (tree / "manifest-marker").write_bytes(b"payload\n")
    (tree / "bin" / "python3").symlink_to("/usr/bin/python3")
    base = os.path.realpath("/usr/bin/python3")
    archive = ToolchainArchive(
        archive_file_name(IDENTITY),
        IDENTITY,
        pack_archive(tree, IDENTITY, base_interpreter=base),
        base,
        str(tree),
    )
    archive_file = tmp_path / "toolchain.tar.gz"
    archive_file.write_bytes(archive.data)
    root = str(tmp_path / "extracted")
    api = LocalSprites()
    api.create(NAME)
    script = toolchain_extract_script(str(archive_file), root, base)
    for _ in range(2):
        raw = api.exec(NAME, exec_argv(script, 0), b"", 300.0)
        code, text = parse_exit(strip_start(decode_exec_output(raw)))
        assert code == 0, text
        assert f"{TOOLCHAIN_TAG}:extracted" in text
    assert (Path(root) / "manifest-marker").read_bytes() == b"payload\n"
    assert (Path(root) / "bin" / "pytest").exists()


# ------------------------------------------------------- the bridge chain


def test_the_archive_chain_stages_pytest_and_run_tests_returns_a_real_run(tmp_path):
    """The offline chain the issue's acceptance rests on: the baked
    archive uploads and extracts before the flip, the staging probe finds
    the interpreter the extract landed, and `run_tests` returns a real
    run -- exit 0 with pytest's own summary counts -- never the
    tool-missing gap. One fresh runner, one create: no setup phase, no
    checkpoint."""
    sprites = FakeSprites(
        rules=(
            EXTRACT_RULE,
            ExecRule(
                "atlas-git",
                (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{TOOLCHAIN_PYTHON}:3.13.17\n"
                    f"atlas-shim:{TOOLCHAIN_PYTHON}:3.13.17\n"
                ),
                0,
            ),
            ExecRule(
                "atlas-staged",
                f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n",
                0,
            ),
            ExecRule(
                "__ATLAS_RUN__",
                staged_reply() + framed(0, b"1 passed in 0.01s\n"),
                0,
            ),
        )
    )
    results = []

    def body(bridge):
        assert bridge.staged.pytest is not None, (
            "the probe must find the interpreter the extract landed"
        )
        results.append(bridge.call("run_tests", {}))
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(
            source_tarball(
                {
                    "calc.py": b"def total(xs):\n    return sum(xs)\n",
                    "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
                }
            ),
            source_tarball(
                {
                    "calc.py": b"def total(xs):\n    return sum(xs)\n",
                    "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
                }
            ),
            OLD,
            HEAD,
        ),
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name=NAME,
        deadline_s=300.0,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        toolchain=_archive(tmp_path),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    (run_tests,) = results
    assert run_tests.status is Status.OK
    (record,) = run_tests.runs
    assert record.exit == 0
    assert record.summary.render() == "1 passed"
    scripts = _scripts(sprites)
    extract_index = next(
        i for i, script in enumerate(scripts) if "atlas-toolchain:extracted" in script
    )
    poll_index = next(
        i for i, script in enumerate(scripts) if "atlas-detach-poll" in script
    )
    probe_index = next(i for i, script in enumerate(scripts) if "atlas-git" in script)
    run_index = next(i for i, script in enumerate(scripts) if "__ATLAS_RUN__" in script)
    assert extract_index < probe_index < run_index
    denied = [flagged for _name, flagged in sprites.policy_deny_named]
    # The detached extract's launch and its completion poll both ran
    # before the flip.
    assert denied[extract_index] is False and denied[poll_index] is False
    assert denied[probe_index] and denied[run_index]
    # From the extract's hold release on -- the exec that ends the
    # detached extract -- every exec, the flip's side included, is
    # denied.
    delete_index = max(i for i, s in enumerate(scripts) if "atlas-task-hold" in s)
    assert all(flagged for flagged in denied[delete_index + 1 :])
    assert [op for op, *_rest in sprites.calls].count("create") == 1


# -------------------------------------------------- the coordinator plumb


def test_the_coordinator_carries_the_toolchain_into_the_lens_runner(tmp_path):
    """The archive rides `review_lens` into the lens run's runner the way
    the setup spec does: the lens's own runner uploads and extracts it
    before its flip, recorded by the per-exec policy record."""
    from .agentic import final
    from .test_coordinator import review

    api = LocalSprites()
    result, _model, sprites = review(
        tmp_path,
        [final()],
        sprites=api,
        toolchain=_archive(tmp_path),
        toolchain_root=str(tmp_path / "toolchain"),
    )
    assert sprites is api
    denies = api.policy_deny_at_exec
    exec_order = [i for i, c in enumerate(api.calls) if c[0] == "exec"]
    flip_call = next(i for i, c in enumerate(api.calls) if c[0] == "set_network_policy")
    # The upload and the detached extract's execs -- launch and polls --
    # ran before the flip; every exec from the egress proof on ran under
    # verified deny-all. The poll count depends on when the extract
    # finishes, so the split is read off the flip, not counted.
    before = [denies[n] for n, i in enumerate(exec_order) if i < flip_call]
    after = [denies[n] for n, i in enumerate(exec_order) if i > flip_call]
    assert before and all(flag is False for flag in before)
    assert after and all(after)
    (lens,) = result.lenses
    assert lens.index == 1


# ------------------------------------------------------- the cli decision


def test_the_cli_takes_a_matching_archive_from_the_environment(tmp_path):
    path = tmp_path / archive_file_name(IDENTITY)
    path.write_bytes(_archive(tmp_path).data)
    archive, note, root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert archive is not None
    assert archive.identity == IDENTITY
    assert note == ""
    assert root == LIVE_TOOLCHAIN_ROOT


def test_the_cli_without_the_variable_is_todays_setup_path():
    assert _toolchain_wiring({}, SetupSpec(SPEC_COMMANDS, SPEC_FILES), None) == (
        None,
        "",
        LIVE_TOOLCHAIN_ROOT,
    )
    assert _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": "  "}, SetupSpec(SPEC_COMMANDS, SPEC_FILES), None
    ) == (None, "", LIVE_TOOLCHAIN_ROOT)


def test_a_dry_run_extracts_under_its_own_scratch(tmp_path):
    """The dry run's local runner cannot write the live extract root, so a
    dry run's extract lands under its own scratch directory instead."""
    path = tmp_path / archive_file_name(IDENTITY)
    path.write_bytes(_archive(tmp_path).data)
    _unused, _note, root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        str(tmp_path / "scratch"),
    )
    assert root == str(tmp_path / "scratch" / "toolchain")


def test_the_cli_names_a_stale_archive_and_falls_back(tmp_path):
    stale = spec_identity(SPEC_COMMANDS, {"requirements.txt": b"pytest==7.0.0\n"})
    path = tmp_path / archive_file_name(stale)
    path.write_bytes(_archive(tmp_path, stale).data)
    archive, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert archive is None
    assert stale in note and IDENTITY in note
    assert "setup phase" in note


def test_the_cli_names_an_unreadable_archive_and_falls_back(tmp_path):
    path = tmp_path / "atlas-toolchain-gone.tar.gz"
    path.write_bytes(b"garbage")
    archive, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert archive is None
    assert note


def test_the_cli_names_a_missing_file_and_falls_back():
    archive, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": "/nonexistent/atlas-toolchain.tar.gz"},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert archive is None
    assert "could not be read" in note


def test_the_cli_names_a_configured_archive_with_no_spec(tmp_path):
    path = tmp_path / "atlas-toolchain-x.tar.gz"
    path.write_bytes(b"whatever")
    archive, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)}, None, None
    )
    assert archive is None
    assert "no setup spec" in note


def test_an_archive_over_the_cap_is_named_before_its_bytes_are_read(tmp_path):
    """The cap check runs on the configured file's size before its bytes
    are read: an over-cap misconfiguration is refused without loading the
    file at all."""
    path = tmp_path / "atlas-toolchain-huge.tar.gz"
    with open(path, "wb") as handle:
        handle.seek(TOOLCHAIN_ARCHIVE_MAX_BYTES)
        handle.write(b"\0")
    archive, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert archive is None
    # The refusal is the size check's own note, not the unreadable
    # archive's: the file's size refused it before its bytes were read.
    assert note.startswith("the configured toolchain archive is over the")


def test_the_fallback_note_names_no_archive_content(tmp_path):
    path = tmp_path / "atlas-toolchain-x.tar.gz"
    path.write_bytes(b"secret-ish archive bytes")
    _archive_result, note, _root = _toolchain_wiring(
        {"ATLAS_TOOLCHAIN_ARCHIVE": str(path)},
        SetupSpec(SPEC_COMMANDS, SPEC_FILES),
        None,
    )
    assert "secret-ish archive bytes" not in note


def test_a_dangling_base_interpreter_fails_closed_without_a_spec(tmp_path):
    """`readlink -f` succeeds when only the path's last component is
    missing, printing the link's own target string -- so a guest that
    lacks the baked base interpreter would answer with exactly the
    manifest's record and pass the check vacuously. The extract's answer
    is therefore the resolved path only when it is an existing
    executable, and `absent` otherwise: a dangling base is a mismatched
    archive, which fails closed with no declared setup."""
    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir()
    (tree / "bin").mkdir()
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    # The shape the vacuous pass lives in: the link's parent exists,
    # only the final component is missing -- exactly where GNU
    # `readlink -f` succeeds and prints the link's own target string.
    (tree / "bin" / "python3").symlink_to("/usr/bin/python3.99")
    dangling = "/usr/bin/python3.99"
    archive = ToolchainArchive(
        archive_file_name(IDENTITY),
        IDENTITY,
        pack_archive(tree, IDENTITY, base_interpreter=dangling),
        dangling,
        str(tree),
    )
    api = LocalSprites()
    report = run_toolchain(api, archive, toolchain_root=str(tmp_path / "extracted"))
    assert report.status is RunnerStatus.FAILED, report.note
    assert "base interpreter" in report.note
    assert "absent" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


def test_a_refused_unpack_keeps_its_typed_refusal_and_exit(tmp_path):
    """The base query runs only after the unpack succeeded, inside the
    same `&&` chain: a refused or failed unpack keeps its nonzero exit
    and its typed refusal reason (`unpack_refusal`), instead of the
    script's last echo making the whole thing exit 0 with `base:absent`
    and the reason collapsing into `gave no verdict`."""
    import subprocess

    from atlas_reviewer.guest_unpack import EXTRACT_TIMEOUT_S
    from atlas_reviewer.runner import (
        TOOLCHAIN_UNPACK,
        exec_argv,
        toolchain_extract_script,
    )

    archive_path = tmp_path / "not-a-tar.tar.gz"
    archive_path.write_bytes(b"garbage, not a tarball")
    script = toolchain_extract_script(
        str(archive_path), str(tmp_path / "root"), "/usr/bin/python3", TOOLCHAIN_UNPACK
    )
    proc = subprocess.run(
        list(exec_argv(script, 0)),
        check=False,
        capture_output=True,
        timeout=EXTRACT_TIMEOUT_S * 3,
    )
    from atlas_reviewer.guest_unpack import unpack_refusal
    from atlas_reviewer.runner import decode_exec_output, parse_exit, strip_start

    code, text = parse_exit(strip_start(decode_exec_output(proc.stdout)))
    assert code != 0, text
    assert "atlas-toolchain:extracted" not in text
    assert "atlas-toolchain-base:" not in text
    assert unpack_refusal(text, TOOLCHAIN_UNPACK) is not None


def test_two_runners_upload_their_archives_to_distinct_guest_paths(tmp_path):
    """CI runs the suite's workers in parallel, and two local runners
    sharing one fixed guest archive path race their chunked uploads and
    extracts. The race this pins is the one that actually reproduced:
    the suite's tests share one runner-name constant, so two runs of the
    SAME name -- this test's two, and the nested end-to-end run's inner
    suite against the outer workers -- must still upload to two paths,
    which only the per-run nonce gives them."""
    paths = []
    for suffix in ("one", "two"):
        api = LocalSprites()

        def body(session):
            session.exec("body", "true")
            return "done"

        report = run_session(
            api,
            MemoryLedger(),
            body,
            name=NAME,
            deadline_s=120.0,
            clock=FakeClock(),
            toolchain=_archive(tmp_path),
            toolchain_root=str(tmp_path / f"extracted-{suffix}"),
        )
        assert report.status is RunnerStatus.COMPLETED, report.note
        (digest,) = [
            argv[-1]
            for argv in api.argv_seen
            if "atlas-toolchain" in argv[-1]
            and ".tar.gz" in argv[-1]
            and "sha256sum" in argv[-1]
        ]
        paths.append(digest.split("sha256sum ")[1].split()[0])
    assert paths[0] != paths[1]
    assert all(path.startswith("/tmp/atlas-toolchain-") for path in paths)


def test_a_reported_baked_interpreter_wins_over_a_newer_image_one(tmp_path):
    """The README's own claim -- the toolchain's pytest is the one
    `run_tests` and `mutate` find -- must hold when the image also
    carries a newer interpreter that reports pytest (a customized image,
    or the setup fallback having run on the same runner): the baked
    interpreter is the one whose packages the archive carries, so a
    reported baked interpreter is selected ahead of version ordering."""
    newer_pyenv = f"{PYENV_VERSIONS}/3.14.0/bin/python3"
    sprites = FakeSprites(
        rules=(
            EXTRACT_RULE,
            ExecRule(
                "atlas-git",
                (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{newer_pyenv}:3.14.0\n"
                    f"atlas-pytest:{TOOLCHAIN_PYTHON}:3.13.17\n"
                    f"atlas-shim:{TOOLCHAIN_PYTHON}:3.13.17\n"
                ),
                0,
            ),
            ExecRule(
                "atlas-staged",
                f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n",
                0,
            ),
        )
    )

    def body(bridge):
        assert bridge.staged.pytest is not None
        assert bridge.staged.pytest.path == TOOLCHAIN_PYTHON, (
            f"the image's newer interpreter won: {bridge.staged.pytest.path}"
        )
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(source_tarball(), source_tarball(), OLD, HEAD),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name=NAME,
        deadline_s=300.0,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        toolchain=_archive(tmp_path),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note


def test_a_recorded_base_that_resolves_to_the_same_executable_is_taken(
    tmp_path,
):
    """The manifest may record the interpreter by a path that is itself a
    symlink (`/usr/bin/python3` for a bake whose base is
    `/usr/bin/python3.12`): the guest resolves both the payload's python
    and the recorded path with `readlink -f`, and when the two resolve to
    the same executable the archive is taken -- the exact-comparison
    failure this replaces sent a compatible archive to the setup
    fallback, or failed closed with none declared. A recorded path the
    guest cannot resolve, or one resolving to a different executable,
    still takes the mismatch path."""
    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir()
    (tree / "bin").mkdir()
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    (tree / "bin" / "python3").symlink_to("/usr/bin/python3")
    recorded = "/usr/bin/python3"
    archive = ToolchainArchive(
        archive_file_name(IDENTITY),
        IDENTITY,
        pack_archive(tree, IDENTITY, base_interpreter=recorded),
        recorded,
        str(tree),
    )
    api = LocalSprites()
    report = run_toolchain(api, archive, toolchain_root=str(tmp_path / "extracted"))
    assert report.status is RunnerStatus.COMPLETED, report.note
    # The archive path was taken: no setup fallback ran.
    assert not any("atlas-setup-ran" in s for s in _scripts(api))


def test_a_recorded_base_resolving_elsewhere_still_mismatches(tmp_path):
    """The resolution allowance is not a blanket: a recorded path the
    guest resolves to a different executable than the payload's python
    resolves to is the mismatch it always was."""
    tree = tmp_path / TOOLCHAIN_DIR
    tree.mkdir()
    (tree / "bin").mkdir()
    (tree / "bin" / "pytest").write_bytes(b"#!/bin/sh\n")
    (tree / "bin" / "python3").symlink_to("/usr/bin/python3")
    recorded = "/nonexistent/python3.11"
    archive = ToolchainArchive(
        archive_file_name(IDENTITY),
        IDENTITY,
        pack_archive(tree, IDENTITY, base_interpreter=recorded),
        recorded,
        str(tree),
    )
    api = LocalSprites()
    report = run_toolchain(
        api, archive, toolchain_root=str(tmp_path / "extracted-other")
    )
    assert report.status is RunnerStatus.FAILED, report.note
    assert "base interpreter" in report.note
    assert api.live_names() == ()
