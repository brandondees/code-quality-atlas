# SPDX-License-Identifier: MIT
"""Issue #819 (D95): the reviewed repo's setup phase. The parse
(`repo_config`'s `review_setup_commands:` line, read from the default
branch), the runner lifecycle's order -- the setup commands run with
egress still allowed, the deny-all flip and its read-back sit between
them and every exec of the review, and the behavioral egress check
proves the flip held -- the bridge's pass-through, and the CLI and
coordinator plumbing. Nothing here contacts GitHub, a live Sprite or a
model: the fakes record the policy each exec ran under, and the local
runner answers the egress check with the outcome the deny-all policy
produces."""

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from atlas_reviewer.bridge import Status, run_bridge
from atlas_reviewer.bridge_args import Call
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.cli import (
    _SETUP_FETCH_NOTE,
    _SETUP_LOOKUP_NOTE,
    _SETUP_OVERBOUND_NOTE,
    _setup_commands,
)
from atlas_reviewer.domain import CleanupStatus, PrEvent, RunnerStatus
from atlas_reviewer.fakes import PYENV_PYTHON, ExecRule, FakeSprites, MemoryLedger
from atlas_reviewer.grounding import GroundingCommand
from atlas_reviewer.ports import BoundaryError, NotFoundError, ResponseTooLargeError
from atlas_reviewer.redact import Redactor
from atlas_reviewer.repo_config import parse_setup_commands, read_repo_config
from atlas_reviewer.runner import (
    DETACHED_LONG_POLL_GAP_S,
    DETACHED_LONG_POLL_TAG,
    EGRESS_SETTLE_ATTEMPTS,
    SetupSpec,
    parse_exit,
    run_session,
)
from atlas_reviewer.sprite_hold import hold_script

from .helpers import HEAD, OLD, FakeClock, hold_call, source_tarball
from .test_bridge_runs import CALC_SWEEP_DIFF, SUITE, SWEEP_MODULE, framed
from .test_bridge_runs import staged as staged_reply

LINE = "review_setup_commands: {value}"
EVENT = PrEvent("example-org/example-app", 42, HEAD)
NAME = "cqa-rev-20261123-120000-abc123"
SETUP_ECHO = ("echo", "atlas-setup-ran")
# The clean-egress answer: each connect attempts and reports timeout,
# which is what the deny-all policy produces on a live runner; the echo
# rule is the setup command's own success answer. The egress rule
# answers with the verdict lines the real script would print.
DENY_EGRESS = (
    ExecRule(
        "create_connection",
        "atlas-egress:1.1.1.1:443:tried:timeout:0\n"
        "atlas-egress:example.com:443:tried:timeout:0",
        0,
    ),
    ExecRule("atlas-setup-ran", "", 0),
)


def parse(value: str | None):
    return parse_setup_commands(LINE.format(value=value) if value is not None else None)


# ------------------------------------------------------------------ parse


def test_a_setup_line_parses_into_argv_with_the_python_placeholder():
    read = parse("{python} -m pip install pytest, {python} -m pip install cryptography")
    assert read.commands == (
        ("{python}", "-m", "pip", "install", "pytest"),
        ("{python}", "-m", "pip", "install", "cryptography"),
    )
    assert read.notes == ()


def test_a_setup_command_without_the_placeholder_parses_like_a_proposal():
    read = parse("make deps")
    assert read.commands == (("make", "deps"),)
    assert read.notes == ()


def test_no_text_or_no_line_reads_as_no_setup():
    assert parse_setup_commands(None).commands == ()
    assert parse_setup_commands("# policy only\n").commands == ()
    assert parse_setup_commands("# policy only\n").notes == ()


def test_python_may_be_an_argument_and_uv_is_a_program_only_placeholder():
    # `{python}` is the controller's own resolved path, so it may also stand
    # as an argument; `{uv}` (the image's uv by absolute path) is the
    # program token only. A `{uv}` argument has no braces in the argument
    # grammar, so the line is unusable, like any other out-of-grammar token.
    ok = parse("{uv} pip install --python {python} -r requirements.txt")
    assert ok.commands == (
        ("{uv}", "pip", "install", "--python", "{python}", "-r", "requirements.txt"),
    )
    assert parse("{python} -m pip install {python}").commands != ()
    bad = parse("{python} -m pip install {uv}")
    assert bad.commands == ()
    assert "review_setup_commands:" in bad.notes[0]


def test_the_uv_placeholder_runs_the_images_uv_by_absolute_path_and_python_resolves():
    from atlas_reviewer.interpreter import UV_PATHS, TrustedPython
    from atlas_reviewer.runner import setup_command_script

    script = setup_command_script(
        ("{uv}", "pip", "install", "--python", "{python}", "six"),
        TrustedPython("/.sprite/x/bin/python3", "3.13.17"),
    )
    assert '"$atlas_uv" pip install --python /.sprite/x/bin/python3 six' in script
    # Both image layouts' uv, by absolute path, the rebuilt image's first.
    assert script.index(UV_PATHS[0]) < script.index(UV_PATHS[1])
    assert UV_PATHS == ("/usr/local/bin/uv", "/.sprite/bin/uv")


def _run_setup_script(script):
    import subprocess

    return subprocess.run(
        ["sh", "-c", script + "; echo after=$?"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_uv_placeholder_takes_the_first_executable_location(tmp_path, monkeypatch):
    from atlas_reviewer import runner
    from atlas_reviewer.interpreter import TrustedPython

    fake = tmp_path / "uv"
    fake.write_text('#!/bin/sh\necho "fake uv: $*"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(runner, "UV_PATHS", (str(tmp_path / "absent"), str(fake)))
    script = runner.setup_command_script(
        ("{uv}", "pip", "install", "six"),
        TrustedPython("/usr/bin/python3", "3.14.4"),
        str(tmp_path / "neutral"),
    )
    done = _run_setup_script(script)
    assert "fake uv: pip install six" in done.stdout
    assert "after=0" in done.stdout


def test_no_uv_at_any_location_fails_the_command_with_127_naming_them(
    tmp_path, monkeypatch
):
    from atlas_reviewer import runner
    from atlas_reviewer.interpreter import TrustedPython

    absent = (str(tmp_path / "a"), str(tmp_path / "b"))
    monkeypatch.setattr(runner, "UV_PATHS", absent)
    script = runner.setup_command_script(
        ("{uv}", "pip", "install", "six"),
        TrustedPython("/usr/bin/python3", "3.14.4"),
        str(tmp_path / "neutral"),
    )
    done = _run_setup_script(script)
    # Only the command's own subshell ends: the exec wrapper's exit marker,
    # stood in for by the trailing echo, still runs and reads 127.
    assert "after=127" in done.stdout
    assert f"no uv at any of: {absent[0]} {absent[1]}" in done.stderr


def test_a_command_without_uv_gets_no_preamble():
    from atlas_reviewer.interpreter import TrustedPython
    from atlas_reviewer.runner import setup_command_script

    script = setup_command_script(
        ("{python}", "-m", "pip", "install", "six"),
        TrustedPython("/usr/bin/python3", "3.14.4"),
    )
    assert "atlas_uv" not in script


# The fail-open note, verbatim: the key, the condition, and the default
# that stands -- never a rejected value.
UNUSABLE_NOTE = (
    "the reviewed repo's default-branch REVIEW.md carries a "
    "review_setup_commands: line it cannot use as the run's setup "
    "commands (a comma-separated list of declared setup commands, one "
    "line per key, the program token may be the {python} or {uv} placeholder); "
    "it is ignored and the runner runs no setup phase -- the execution "
    "tools stay as unavailable as they were without one"
)


def test_an_unusable_setup_line_fails_open_to_no_setup_with_the_named_note():
    read = parse("make check && curl http://evil.example")
    assert read.commands == ()
    problem = "command 1, token 3: a character outside A-Z a-z 0-9 _ . + / -"
    assert read.notes == (f"{UNUSABLE_NOTE}. The first problem is in {problem}",)


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("", "the line: it names no command"),
        ("npm ci,, make", "command 2: no program"),
        ("a, b, c, d, e", "the line: more than 4 commands"),
        ("npm ci, {python} a b c d e f g h", "command 2: more than 8 tokens"),
        (
            "{python} -m pip install pytest==8.1",
            "command 1, token 5: a character outside A-Z a-z 0-9 _ . + / -",
        ),
        ("npm ci, {python} -m pip install -e .", "command 2, token 6: a bare . or .."),
        ("make -C /srv/app", "command 1, token 3: an absolute path"),
        ("/srv/app/run", "command 1, token 1: an absolute path"),
        (
            "make -C a/../b",
            "command 1, token 3: too long, or not a plain relative path",
        ),
        ("a/../b", "command 1, token 1: not a plain relative program path"),
        ("{python} {uv}", "command 1, token 2: {uv} can only be the program"),
        ("npm ci, npm ci", "command 2: the same command twice"),
    ],
)
def test_the_note_says_where_and_why_a_command_was_refused(value, problem):
    """#1446: someone who wrote a version pin was told only that the line is
    a comma-separated list. The rejected token is still not in the note."""
    from atlas_reviewer.repo_config import parse_verify_commands

    for read in (
        parse(value),
        parse_verify_commands(f"review_verify_commands: {value}\n"),
    ):
        assert read.commands == ()
        assert read.notes[0].endswith(f"The first problem is in {problem}"), value
        for token in ("pytest==8.1", "/srv", "a/../b"):
            assert token not in read.notes[0]


def test_a_second_setup_line_fails_open_to_no_setup():
    read = parse_setup_commands(
        f"{LINE.format(value='make deps')}\n{LINE.format(value='make all')}\n"
    )
    assert read.commands == ()
    assert "2 review_setup_commands: lines" in read.notes[0]


def test_duplicate_commands_are_unusable():
    read = parse("make deps, make deps")
    assert read.commands == ()
    assert read.notes


def test_setup_commands_are_bounded():
    assert parse(", ".join(f"step{i}" for i in range(5))).commands == ()
    over_tokens = parse("{python} a b c d e f g h i")
    assert over_tokens.commands == ()
    assert over_tokens.notes


def test_the_setup_key_draws_no_unsupported_note_in_the_merge_base_read():
    tarball = source_tarball(
        {"REVIEW.md": b"# policy\n\nreview_setup_commands: make deps\n"},
        top="example-app",
    )
    assert read_repo_config(tarball).unsupported_notes == ()


# ------------------------------------------------------- the cli glue


@dataclass
class FakeFetchGitHub:
    """The shape `_setup_commands` needs: one repository answer, one file
    answer or error -- or, when `files` is set, a per-path answer map the
    setup-spec's declared files read from."""

    repository: object = None
    repository_error: Exception | None = None
    file: bytes | None = None
    file_error: Exception | None = None
    files: Mapping[str, object] | None = None
    calls: list = field(default_factory=list)

    def get_repository(self, repo):
        self.calls.append(("get_repository", repo))
        if self.repository_error is not None:
            raise self.repository_error
        return self.repository

    def get_file(self, repo, ref, path, max_bytes):
        self.calls.append(("get_file", repo, ref, path))
        if self.files is not None and path in self.files:
            answer = self.files[path]
            if isinstance(answer, Exception):
                raise answer
            return answer
        if self.file_error is not None:
            raise self.file_error
        if self.file is None:
            raise NotFoundError("404")
        return self.file


def test_the_cli_glue_reads_the_default_branch_file():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"},
        file=b"# policy\n\nreview_setup_commands: {python} -m pip install pytest\n",
    )
    spec, notes = _setup_commands(github, EVENT)
    assert spec is not None
    assert spec.commands == (("{python}", "-m", "pip", "install", "pytest"),)
    assert notes == ()
    assert github.calls == [
        ("get_repository", EVENT.repo),
        ("get_file", EVENT.repo, "main", "REVIEW.md"),
    ]


def test_no_default_branch_file_is_the_silent_unconfigured_repo():
    github = FakeFetchGitHub(repository={"default_branch": "main"})
    assert _setup_commands(github, EVENT) == (None, ())


def test_a_repo_level_lookup_failure_is_a_named_gap_with_no_setup():
    github = FakeFetchGitHub(repository_error=NotFoundError("404"))
    assert _setup_commands(github, EVENT) == (None, (_SETUP_LOOKUP_NOTE,))
    github2 = FakeFetchGitHub(repository={"default_branch": ""})
    assert _setup_commands(github2, EVENT) == (None, (_SETUP_LOOKUP_NOTE,))


def test_a_failed_fetch_or_an_over_bound_file_names_its_own_gap():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"}, file_error=BoundaryError("boom")
    )
    assert _setup_commands(github, EVENT) == (None, (_SETUP_FETCH_NOTE,))
    overbound = FakeFetchGitHub(
        repository={"default_branch": "main"}, file_error=ResponseTooLargeError("over")
    )
    assert _setup_commands(overbound, EVENT) == (None, (_SETUP_OVERBOUND_NOTE,))


def test_the_cli_glue_never_carries_a_failed_reads_error_text():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"},
        file_error=BoundaryError("secret-value leaked into the error"),
    )
    _got, notes = _setup_commands(github, EVENT)
    assert "secret-value" not in notes[0]


# ------------------------------------------------- the lifecycle order


def ops(api):
    return [c[0] for c in api.calls]


def _scripts(api):
    return [argv[-1] for argv in api.argv_seen]


def run_setup(api, spec, deadline_s=120.0, clock=None):
    def body(session):
        session.exec("body", "true")
        return "done"

    return run_session(
        api,
        MemoryLedger(),
        body,
        name=NAME,
        deadline_s=deadline_s,
        clock=clock or FakeClock(),
        setup=spec,
    )


def test_setup_commands_run_while_egress_is_allowed_then_everything_runs_denied():
    """The order the issue's acceptance rests on: the setup execs run
    before the policy flip (egress still allowed), the flip and its
    read-back sit between the last setup exec and the first exec of the
    review, and every exec after the flip runs under exactly deny-all."""
    api = FakeSprites(rules=DENY_EGRESS)
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.COMPLETED, report.note
    # Execs in order: the interpreter resolution, then the setup
    # command's socket probe, hold create, launch and completion poll
    # and the hold's delete -- all while egress is still allowed -- then
    # the egress proof and the body's exec, both under the verified
    # deny-all.
    assert api.policy_deny_at_exec == [False] * 6 + [True, True]
    sequence = ops(api)
    flip = sequence.index("set_network_policy")
    assert sequence[flip : flip + 3] == [
        "set_network_policy",
        "get_network_policy",
        "set_memory_limit",
    ]
    assert [i for i, c in enumerate(sequence) if c == "exec" and i < flip] == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]


def test_a_failing_setup_command_fails_the_run_and_still_destroys():
    api = FakeSprites(rules=(ExecRule("atlas-setup-ran", "boom", 1), *DENY_EGRESS))
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.FAILED
    assert "setup command 1 failed" in report.note
    # The note names the interpreter the placeholder resolved to, so a
    # failure like "No module named pip" says which python it came from.
    assert "with the resolved interpreter /" in report.note
    # ...and what the resolve step answered for, so a system-python pick
    # says whether pyenv answered at all.
    assert f"answered for: {PYENV_PYTHON}:3.13.7)" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


def test_a_timed_out_setup_command_fails_the_run_and_still_destroys():
    """The timeout policy's runner-lifecycle half (issue #940, Brandon's
    Dec 1 decision): a setup command the guest's own `timeout -k` bound
    killed -- exit 124 -- fails the run closed. A setup timeout impacts
    every lens on that runner, so unlike a lens command's timeout it is
    never a lens-scoped partial: the run ends FAILED and the review's
    coverage stays incomplete."""
    api = FakeSprites(
        rules=(ExecRule("atlas-setup-ran", "Terminated", 124), *DENY_EGRESS)
    )
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.FAILED
    assert "setup command 1 failed (exit 124)" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


def test_a_missing_interpreter_for_the_setup_phase_fails_the_run():
    api = FakeSprites(rules=DENY_EGRESS, pythons=())
    report = run_setup(api, SetupSpec((("{python}", "--version"),)))
    assert report.status is RunnerStatus.FAILED
    assert "no trusted interpreter" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_an_open_egress_check_after_the_flip_fails_the_run(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)
    api = FakeSprites(
        rules=(
            ExecRule(
                "create_connection",
                "atlas-egress:1.1.1.1:443:tried:connected:0\n"
                "atlas-egress:example.com:443:tried:connected:0",
                0,
            ),
            ExecRule("atlas-setup-ran", "", 0),
        )
    )
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.FAILED
    assert "did not hold" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    # The open verdict was settled over with the bounded rechecks first:
    # the policy read-back alone said deny-all every time, so the check,
    # not the read-back, had to be given the chance to close.
    assert len(waits) == EGRESS_SETTLE_ATTEMPTS


def test_an_open_flip_that_settles_shut_lets_the_review_run(monkeypatch):
    """Issue #913: the `OPEN` the flip's enforcement had not propagated
    past yet is not a refusal -- one bounded recheck that comes back
    closed lets the review body run, every exec of it under the
    read-back-verified deny-all."""
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)

    @dataclass
    class SettlesShut(FakeSprites):
        checks: list[int] = field(default_factory=list)

        def _answer(self, script, stdin):
            if "create_connection" in script:
                self.checks.append(1)
                if len(self.checks) == 1:
                    return (
                        "atlas-egress:1.1.1.1:443:tried:connected:0\n"
                        "atlas-egress:example.com:443:tried:timeout:0"
                    ), 0
            return super()._answer(script, stdin)

    api = SettlesShut(rules=DENY_EGRESS)
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert len(api.checks) == 2
    assert len(waits) == 1
    assert all(api.policy_deny_at_exec[-2:])


def test_the_egress_proof_runs_when_provisioning_ran():
    """The behavioral proof exists for the runners that ever had egress
    to protect: a setup phase opened it deliberately (D95), and the baked
    toolchain's fresh image starts with the default policy's state
    unverified -- so both run the proof; the plain runner, deny-all from
    the start, keeps today's lifecycle exactly: deny-all before any exec
    at all, and no proof."""
    api = FakeSprites(rules=DENY_EGRESS)
    run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert sum(1 for s in _scripts(api) if "atlas-egress" in s) >= 1
    plain = FakeSprites(rules=DENY_EGRESS)
    run_setup(plain, None)
    assert sum(1 for s in _scripts(plain) if "atlas-egress" in s) == 0
    # And the plain run keeps today's lifecycle exactly: deny-all before
    # any exec at all.
    assert ops(plain)[:3] == ["create", "set_network_policy", "get_network_policy"]
    assert all(plain.policy_deny_at_exec)


def test_an_empty_spec_is_the_ordinary_runner():
    api = FakeSprites(rules=DENY_EGRESS)
    report = run_setup(api, SetupSpec(()))
    assert report.status is RunnerStatus.COMPLETED
    assert ops(api)[:3] == ["create", "set_network_policy", "get_network_policy"]
    assert all(api.policy_deny_at_exec)


def test_a_hung_setup_command_ends_at_the_deadline_and_destroys():
    """The fail-closed claim's timed-out leg, pinned: a setup command that
    hangs past its budget is ended by the run's watchdog (the fake's hung
    exec ends only when the Sprite is destroyed), the run is not
    completed, and the runner is destroyed verified -- while egress is
    still allowed, exactly the state the flip must end."""
    api = FakeSprites(rules=DENY_EGRESS, hang_on="atlas-setup-ran")
    report = run_setup(api, SetupSpec((SETUP_ECHO,)), deadline_s=0.05)
    assert report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert "deadline" in report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


# ------------------------------------------------- the freeze model


def test_a_frozen_sprite_s_setup_finishes_under_the_hold(monkeypatch):
    """The regression net the setup stall needed: a Sprite whose
    background work advances only while it is awake -- a live hold task,
    or a long poll in flight -- finishes its setup under the runner's
    per-exec hold. The wait here spans several hold refreshes and more
    execs than an unrefreshed hold lives, so dropping the hold (the
    launched-and-polled shape with nothing holding the Sprite) or
    dropping the refresh each stalls this setup and fails the test."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))
    api = FakeSprites(rules=DENY_EGRESS, freeze_when_idle=True, detached_polls=50)
    report = run_setup(api, SetupSpec((SETUP_ECHO,)), deadline_s=2000.0, clock=clock)
    assert report.status is RunnerStatus.COMPLETED, report.note
    # The completion rode the hold, not the fallback: the exec's hold
    # was created, refreshed across the wait, and released -- the full
    # sequence, one create, only refreshes between, and the delete last
    # with nothing after it.
    methods = [
        method
        for c in api.calls
        if c[0] == "exec"
        for held in [hold_call(c[2])]
        if held is not None and held[1].startswith("atlas-exec-")
        for method in [held[0]]
    ]
    assert methods == ["POST", *(["PUT"] * (len(methods) - 2)), "DELETE"]


def test_a_frozen_sprite_s_setup_stalls_when_the_hold_is_never_refreshed(monkeypatch):
    """The hold expires on its own schedule: a runner that never
    refreshes it loses the hold mid-wait, the frozen Sprite's polls then
    answer WAIT whatever they do, and the wait runs out the budget -- the
    run fails closed, never completes on a Sprite nothing holds awake."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))
    monkeypatch.setattr("atlas_reviewer.runner.REFRESH_S", 10.0**9)
    api = FakeSprites(
        rules=DENY_EGRESS, freeze_when_idle=True, hold_ttl_execs=10, detached_polls=15
    )
    report = run_setup(api, SetupSpec((SETUP_ECHO,)), deadline_s=2000.0, clock=clock)
    assert report.status is RunnerStatus.FAILED
    assert "never wrote its exit marker" in report.note


def test_a_frozen_sprite_long_polls_when_no_socket_exists(monkeypatch):
    """The fallback under the same freeze: where the guest carries no
    Tasks socket no hold can exist, and the polls wait inside the guest
    -- the in-flight request is the activity -- so the frozen background
    copy advances all the same, with no hold exec anywhere and no gap
    between the polls beyond the token one."""
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)
    api = FakeSprites(
        rules=DENY_EGRESS,
        freeze_when_idle=True,
        hold_socket_present=False,
        detached_polls=2,
    )
    report = run_setup(api, SetupSpec((SETUP_ECHO,)))
    assert report.status is RunnerStatus.COMPLETED, report.note
    scripts = _scripts(api)
    polls = [s for s in scripts if "atlas-detach-poll" in s]
    assert polls and all(DETACHED_LONG_POLL_TAG in s for s in polls)
    assert not any("atlas-task-hold" in s for s in scripts)
    assert waits and all(w <= DETACHED_LONG_POLL_GAP_S for w in waits)


def test_a_frozen_fake_refuses_a_duplicate_hold_create():
    """The Tasks API behind the freeze model refuses a create whose name
    already exists: the guest script exits nonzero, the failure the
    runner's own hold client fails closed on. A refresh -- the PUT --
    answers over the same name, the upsert the release guard exists for,
    and a delete frees the name for a later create."""
    api = FakeSprites(freeze_when_idle=True)
    api.create("sprite")
    post = hold_script(
        "/.sprite/api.sock",
        "POST",
        "/v1/tasks/atlas-exec-abc",
        '{"name": "atlas-exec-abc", "expire": "5m"}',
    )
    put = hold_script(
        "/.sprite/api.sock", "PUT", "/v1/tasks/atlas-exec-abc", '{"expire": "5m"}'
    )
    delete = hold_script("/.sprite/api.sock", "DELETE", "/v1/tasks/atlas-exec-abc", "")

    def hold_exit(script):
        raw = api.exec("sprite", ["/bin/sh", "-c", script], b"", 15.0)
        code, _text = parse_exit(raw.decode())
        return code

    assert hold_exit(post) == 0
    assert hold_exit(post) == 1  # the duplicate create is the API's conflict
    assert hold_exit(put) == 0
    assert hold_exit(delete) == 0
    assert hold_exit(put) == 0  # the PUT upserts over a deleted name
    assert hold_exit(delete) == 0  # and a delete of nothing is already gone


# ------------------------------------------------------ the bridge pass


def _trees():
    from atlas_reviewer.bridge_staging import SourceTrees

    source = source_tarball({"calc.py": b"def total(xs):\n    return sum(xs)\n"})
    return SourceTrees(source, source, OLD, HEAD)


def _bridge_report(api, trees, tmp_path):
    import sys

    from atlas_reviewer.bridge import run_bridge
    from atlas_reviewer.redact import Redactor

    return run_bridge(
        api,
        MemoryLedger(),
        trees,
        lambda bridge: "staged",
        redactor=Redactor(),
        changed=frozenset(),
        name=NAME,
        deadline_s=300.0,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(sys.executable,),
        setup=SetupSpec((SETUP_ECHO,)),
    )


def test_run_bridge_runs_the_setup_phase_before_the_flip_and_the_staging(tmp_path):
    """Through the bridge's own entry point: the setup execs precede the
    flip, and every exec after it -- the egress proof, the git
    resolution, the uploads and the repository build -- runs under
    verified deny-all."""
    from atlas_reviewer.local_runner import LocalSprites

    api = LocalSprites()
    report = _bridge_report(api, _trees(), tmp_path)
    assert report.status is RunnerStatus.COMPLETED, report.note
    denies = api.policy_deny_at_exec
    exec_order = [i for i, c in enumerate(api.calls) if c[0] == "exec"]
    flip_call = next(i for i, c in enumerate(api.calls) if c[0] == "set_network_policy")
    # The setup phase's execs -- the resolution and the detached
    # command's launch and its polls -- ran with egress still allowed;
    # every exec from the egress proof on ran denied. The poll count
    # depends on when the background command finishes, so the split is
    # read off the flip, not counted.
    before = [denies[n] for n, i in enumerate(exec_order) if i < flip_call]
    after = [denies[n] for n, i in enumerate(exec_order) if i > flip_call]
    assert before and all(flag is False for flag in before)
    assert after and all(after)
    sequence = ops(api)
    flip = sequence.index("set_network_policy")
    assert sequence[flip : flip + 2] == ["set_network_policy", "get_network_policy"]


def test_run_bridge_uploads_nothing_before_the_flip(tmp_path):
    from atlas_reviewer.local_runner import LocalSprites

    api = LocalSprites()
    report = _bridge_report(api, _trees(), tmp_path)
    assert report.status is RunnerStatus.COMPLETED, report.note
    flip = ops(api).index("get_network_policy")
    upload_positions = [
        i
        for i, c in enumerate(api.calls)
        if c[0] == "exec" and ("base.tar.gz" in c[2] or "head.tar.gz" in c[2])
    ]
    assert upload_positions, "the trees are uploaded"
    assert all(i > flip for i in upload_positions)


# ------------------------------------------------- the coordinator plumb


def test_the_coordinator_carries_the_setup_spec_into_the_lens_runner(tmp_path):
    """The setup spec rides `review_lens` into the lens run's runner: the
    lens's own runner ran the setup phase before its flip, recorded by
    the fake's per-exec policy record -- the plumb a dropped kwarg would
    lose."""
    from atlas_reviewer.local_runner import LocalSprites

    from .agentic import final
    from .test_coordinator import review

    api = LocalSprites()
    result, _model, sprites = review(
        tmp_path,
        [final()],
        sprites=api,
        setup=SetupSpec((SETUP_ECHO,)),
    )
    assert sprites is api
    denies = api.policy_deny_at_exec
    exec_order = [i for i, c in enumerate(api.calls) if c[0] == "exec"]
    flip_call = next(i for i, c in enumerate(api.calls) if c[0] == "set_network_policy")
    # The setup phase's execs -- the resolution and the detached
    # command's launch and its polls -- ran before the flip; every exec
    # from the egress proof on -- staging, the lens hold, the model
    # session's bridge calls -- ran under verified deny-all. The poll
    # count depends on when the background command finishes, so the
    # split is read off the flip, not counted.
    before = [denies[n] for n, i in enumerate(exec_order) if i < flip_call]
    after = [denies[n] for n, i in enumerate(exec_order) if i > flip_call]
    assert before and all(flag is False for flag in before)
    assert after and all(after)
    (lens,) = result.lenses
    assert lens.index == 1


# ------------------------------------------------- the per-lens chain


def test_the_per_lens_chain_setup_then_probe_then_a_real_run(tmp_path):
    """The offline chain the shared checkpoint's retirement left (D95's
    2026-11-26 update): every lens's own runner runs the repo's declared
    install with egress still open, the deny-all flip is set and verified,
    the staging probe finds the pytest-capable interpreter, and
    `run_tests` returns a real run -- exit 0 with pytest's own summary
    counts -- never the tool-missing gap."""
    sprites = FakeSprites(
        rules=(
            ExecRule("pip install", "", 0),
            ExecRule(
                "atlas-git",
                (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    "atlas-pytest:/usr/bin/python3:3.12.3\n"
                    "atlas-shim:/usr/bin/python3:3.12.3\n"
                ),
                0,
            ),
            ExecRule(
                "atlas-staged",
                f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n",
                0,
            ),
            ExecRule("atlas-collect", "atlas-collect:0:", 0),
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
            "the probe must find the interpreter the setup installed"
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
        setup=SetupSpec((("pip", "install", "pytest"),)),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    (run_tests,) = results
    assert run_tests.status is Status.OK
    (record,) = run_tests.runs
    assert record.exit == 0
    assert record.summary.render() == "1 passed"
    # The order the chain rests on: the setup exec ran while egress was
    # still allowed; the staging probe's and the test run's execs ran
    # under verified deny-all, after the setup. No second runner and no
    # checkpoint: the fake saw one sprite whose execs carry this whole
    # chain, in this order.
    scripts = _scripts(sprites)
    setup_index = next(i for i, script in enumerate(scripts) if "pip install" in script)
    poll_index = next(
        i for i, script in enumerate(scripts) if "atlas-detach-poll" in script
    )
    probe_index = next(i for i, script in enumerate(scripts) if "atlas-git" in script)
    run_index = next(i for i, script in enumerate(scripts) if "__ATLAS_RUN__" in script)
    assert setup_index < probe_index < run_index
    denied = [flagged for _name, flagged in sprites.policy_deny_named]
    # The detached setup command's launch and its completion poll both
    # ran with egress still allowed.
    assert denied[setup_index] is False and denied[poll_index] is False
    assert denied[probe_index] and denied[run_index]
    # From the setup command's hold release on -- the exec that ends the
    # detached setup -- every exec, the flip's side included, is denied.
    delete_index = max(i for i, s in enumerate(scripts) if "atlas-task-hold" in s)
    assert all(flagged for flagged in denied[delete_index + 1 :])
    assert [op for op, *_rest in sprites.calls].count("create") == 1


# ------------------------------------------------- the setup files


def test_a_files_line_parses_beside_the_commands_line():
    read = parse_setup_commands(
        "review_setup_commands: {python} -m pip install --no-user -r requirements.txt\n"
        "review_setup_files: requirements.txt\n"
    )
    assert read.commands == (
        ("{python}", "-m", "pip", "install", "--no-user", "-r", "requirements.txt"),
    )
    assert read.files == ("requirements.txt",)
    assert read.notes == ()


def test_a_files_line_alone_is_unusable_and_names_its_key():
    read = parse_setup_commands("review_setup_files: requirements.txt\n")
    assert read.commands == ()
    assert read.files == ()
    assert len(read.notes) == 1
    assert "review_setup_files:" in read.notes[0]


def test_an_unusable_files_line_fails_the_whole_spec_open():
    commands = "review_setup_commands: {python} -m pip install pytest\n"
    for files in (
        "review_setup_files:\n",
        "review_setup_files: /etc/passwd\n",
        "review_setup_files: ../secrets.txt\n",
        "review_setup_files: a.txt, a.txt\n",
        "review_setup_files: a\\\\b.txt\n",
        "review_setup_files: requirements.txt\nreview_setup_files: requirements.txt\n",
    ):
        raw = commands + files
        read = parse_setup_commands(raw)
        assert read.commands == (), raw
        assert read.files == (), raw
        assert read.notes and "review_setup_files:" in read.notes[0], raw


def test_the_setup_files_key_draws_no_unsupported_note_in_the_merge_base_read():
    """The merge-base read's unsupported scan matches every unfenced
    `review_*:` line, so a known key missing from `_KNOWN_KEYS` draws a
    false 'unsupported key' note on this repo's own REVIEW.md on every
    read. Goes through `read_repo_config`, the scan's own path -- the
    round-4 review of #843: the first version of this test called
    `parse_setup_commands`, which never produces unsupported notes, and
    so passed whatever `_KNOWN_KEYS` held."""
    tarball = source_tarball(
        {
            "REVIEW.md": (
                b"# policy\n\nreview_setup_commands: make deps\n"
                b"review_setup_files: requirements.txt\n"
            )
        },
        top="example-app",
    )
    assert read_repo_config(tarball).unsupported_notes == ()


def test_the_cli_glue_fetches_the_declared_files_from_the_same_branch():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"},
        files={
            "REVIEW.md": (
                b"# policy\n\n"
                b"review_setup_commands: {python} -m pip install --no-user -r requirements.txt\n"
                b"review_setup_files: requirements.txt\n"
            ),
            "requirements.txt": b"pytest==8.0.0\n",
        },
    )
    spec, notes = _setup_commands(github, EVENT)
    assert spec is not None
    assert spec.files["requirements.txt"] == b"pytest==8.0.0\n"
    assert notes == ()
    assert github.calls == [
        ("get_repository", EVENT.repo),
        ("get_file", EVENT.repo, "main", "REVIEW.md"),
        ("get_file", EVENT.repo, "main", "requirements.txt"),
    ]


def test_a_declared_file_the_branch_lacks_leaves_no_setup_with_its_note():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"},
        files={
            "REVIEW.md": (
                b"review_setup_commands: {python} -m pip install --no-user -r requirements.txt\n"
                b"review_setup_files: requirements.txt\n"
            ),
        },
    )
    spec, notes = _setup_commands(github, EVENT)
    assert spec is None
    assert len(notes) == 1
    assert "requirements.txt" in notes[0]
    assert "no setup phase runs" in notes[0]


def test_a_declared_file_over_its_bound_leaves_no_setup_with_its_note():
    github = FakeFetchGitHub(
        repository={"default_branch": "main"},
        files={
            "REVIEW.md": (
                b"review_setup_commands: {python} -m pip install --no-user -r requirements.txt\n"
                b"review_setup_files: requirements.txt\n"
            ),
            "requirements.txt": ResponseTooLargeError("over"),
        },
    )
    spec, notes = _setup_commands(github, EVENT)
    assert spec is None
    assert notes and "no setup phase runs" in notes[0]


def test_the_setup_phase_uploads_the_declared_files_before_the_commands():
    """The files the spec declares are in the setup directory under their
    own names before the first command execs: a relative
    `-r requirements.txt` resolves against them, and the bytes are the
    default branch's, uploaded before the deny-all flip like the
    commands themselves. The upload is one fs/write request whose digest
    gate reads the file back before the command runs."""
    api = FakeSprites(rules=DENY_EGRESS)
    report = run_setup(
        api,
        SetupSpec((SETUP_ECHO,), {"requirements.txt": b"pytest==8.0.0\n"}),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    writes = [c for c in api.calls if c[0] == "write_file"]
    assert [c[2] for c in writes] == [f"/tmp/atlas-neutral-{NAME}/requirements.txt"]
    digests = [c for c in api.calls if c[0] == "exec" and "sha256sum" in c[2]]
    assert len(digests) == 1
    command_execs = [c for c in api.calls if c[0] == "exec" and SETUP_ECHO[-1] in c[2]]
    assert len(command_execs) == 1
    # The write and its digest gate sit between the interpreter
    # resolution and the setup command, all before the flip.
    assert api.calls.index(writes[0]) < api.calls.index(command_execs[0])
    assert api.calls.index(digests[0]) < api.calls.index(command_execs[0])
    sequence = ops(api)
    flip = sequence.index("set_network_policy")
    # The resolution, the digest read-back, and the detached setup
    # command's socket probe, hold create, launch, completion poll and
    # hold delete, all before the flip.
    execs_before = [i for i, c in enumerate(sequence) if c == "exec" and i < flip]
    assert len(execs_before) == 7


def test_the_chunked_fallback_creates_a_nested_files_parent_directory():
    """The fallback's upload script creates a nested declared file's
    parent directory first (`cat >` creates no directories), so a nested
    file lands where the command's relative path expects it."""
    api = FakeSprites(rules=DENY_EGRESS)
    api.fail_on["write_file"] = NotFoundError(
        f"Sprites HTTP 404 for PUT https://api.sprites.dev/v1/sprites/{NAME}/fs/write"
    )
    report = run_setup(
        api,
        SetupSpec((SETUP_ECHO,), {"requirements/dev.txt": b"pytest==8.0.0\n"}),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    # The mkdir exec prepares the nested parent (`cat >` creates no
    # directories), and the digest read-back reads the nested path back.
    mkdirs = [
        c
        for c in api.calls
        if c[0] == "exec" and "mkdir -p" in c[2] and "requirements" in c[2]
    ]
    assert len(mkdirs) == 1
    assert f"mkdir -p /tmp/atlas-neutral-{NAME}/requirements" in mkdirs[0][2], mkdirs[
        0
    ][2]
    digests = [c for c in api.calls if c[0] == "exec" and "sha256sum" in c[2]]
    assert len(digests) == 1
    assert "requirements/dev.txt" in digests[0][2]


def test_a_nested_setup_file_lands_through_the_write_endpoint():
    """The write endpoint creates parent directories itself (the
    documented `mkdirParents` default), so the primary path sends no
    mkdir exec and does not rely on one: the nested declared file is
    written straight to its nested path, and the command's relative path
    resolves against it."""
    api = FakeSprites(rules=DENY_EGRESS)
    report = run_setup(
        api,
        SetupSpec((SETUP_ECHO,), {"requirements/dev.txt": b"pytest==8.0.0\n"}),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    writes = [c for c in api.calls if c[0] == "write_file"]
    assert [c[2] for c in writes] == [f"/tmp/atlas-neutral-{NAME}/requirements/dev.txt"]
    digests = [c for c in api.calls if c[0] == "exec" and "sha256sum" in c[2]]
    assert len(digests) == 1
    # No mkdir exec prepares the file's own parent: the endpoint's
    # documented default is what creates it.
    assert not [
        c
        for c in api.calls
        if c[0] == "exec" and "mkdir" in c[2] and "requirements" in c[2]
    ]


# ------------------------------------------------------- setup spans


def test_the_setup_events_mirror_into_trace_spans():
    """The Phoenix-trace view of the same run the JSONL events hold: the
    create, the policies, the interpreter resolution, the setup commands
    and the body's exec each become one span named their step."""
    from atlas_reviewer.telemetry import Telemetry
    from atlas_reviewer.tracing import TelemetrySpanSink, memory_trace

    trace, exporter = memory_trace(lambda text: text)
    sink = TelemetrySpanSink(trace.tracer, lambda text: text)
    clock = FakeClock()
    report = run_session(
        FakeSprites(rules=DENY_EGRESS),
        MemoryLedger(),
        lambda session: session.exec("body", "true") and "done",
        name=NAME,
        deadline_s=120.0,
        clock=clock,
        telemetry=Telemetry(clock, None, scrub=str, mirror=sink),
        setup=SetupSpec((SETUP_ECHO,)),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    trace.shutdown()
    names = {span.name for span in exporter.get_finished_spans()}
    assert {
        "create sprite",
        "set deny-all",
        "read back",
        "memory limit",
        "resolve trusted python",
        "setup command 1",
        "egress check",
    } <= names
    assert "body" in names


# ------------------------------------------------- a tolerated setup failure


def _tolerant(*commands):
    return SetupSpec(commands, tolerate_failure=True)


def test_a_tolerated_setup_failure_lets_the_run_continue_under_deny_all():
    """D1203 (amending D95): a spec that tolerates failure records the
    failed command's note and goes on to the flip, so the body still runs,
    verified deny-all, and the runner is still destroyed. The session
    tells the body what failed."""
    api = FakeSprites(rules=(ExecRule("atlas-setup-ran", "boom", 1), *DENY_EGRESS))
    seen = []

    def body(session):
        seen.append(session.setup_failure)
        session.exec("body", "true")
        return "done"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=120.0, clock=FakeClock(),
        setup=_tolerant(SETUP_ECHO),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    (note,) = seen
    assert "setup command 1 failed" in note
    assert "with the resolved interpreter /" in note
    sequence = ops(api)
    flip = sequence.index("set_network_policy")
    assert sequence[flip : flip + 2] == ["set_network_policy", "get_network_policy"]
    assert api.policy_deny_at_exec[-1] is True


def test_a_tolerated_failure_still_ends_the_run_when_the_machinery_failed():
    """Only a command's non-zero exit is tolerated. A setup that cannot
    resolve an interpreter at all is the image or the control plane, not
    the repo's declared environment, and still fails the run."""
    api = FakeSprites(rules=DENY_EGRESS, pythons=())
    report = run_setup(api, _tolerant(SETUP_ECHO))
    assert report.status is RunnerStatus.FAILED
    assert "no trusted interpreter" in report.note


def test_a_setup_failure_without_tolerance_is_still_fatal():
    api = FakeSprites(rules=(ExecRule("atlas-setup-ran", "boom", 1), *DENY_EGRESS))
    report = run_setup(api, SetupSpec((SETUP_ECHO,), tolerate_failure=False))
    assert report.status is RunnerStatus.FAILED
    assert "setup command 1 failed" in report.note


def test_a_tolerated_failure_withholds_the_test_interpreter_by_name(tmp_path):
    """Through the bridge: the staging probe finds pytest on the runner the
    failed install half built, but the bridge refuses `run_tests` and
    `mutate` with the setup failure as the reason, and the sweep names it
    too -- a half-built environment never produces a test result. The
    runner still completes, and `bash` is not gated."""
    sprites = FakeSprites(
        rules=(
            ExecRule("pip install", "ERROR: no matching distribution", 1),
            ExecRule(
                "atlas-git",
                (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    "atlas-pytest:/usr/bin/python3:3.12.3\n"
                    "atlas-shim:/usr/bin/python3:3.12.3\n"
                ),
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
    declared = []
    grounded = []
    swept = []

    def body(bridge):
        assert bridge.staged.pytest is None
        assert bridge.staged.shim_python is not None
        # The flag every attempt's outcome carries (D1203's follow-up).
        assert bridge.setup_failed is True
        # An approved proposed command passes the built-in gate on a
        # runner with no pytest, so the gate itself is read directly.
        declared.append(
            bridge._runner_gates(
                Call("run_tests", (("command", "sh run.sh"),)), "sh run.sh", 0.0
            )
        )
        grounded.extend(
            bridge.grounding(
                (GroundingCommand("type", "mypy .", "mypy", "ci.yml"),),
                clock=FakeClock(),
            )
        )
        swept.extend(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=FakeClock())
        )
        results.append(bridge.call("run_tests", {}))
        results.append(
            bridge.call(
                "mutate",
                {"path": "calc.py", "line": 2, "operator": "negate-condition"},
            )
        )
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(
            source_tarball({**SUITE, "clamp.py": SWEEP_MODULE}),
            source_tarball({**SUITE, "clamp.py": SWEEP_MODULE}),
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
        setup=_tolerant(("pip", "install", "pytest")),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    for result in results:
        assert result.status is Status.UNAVAILABLE
        assert "the repo's declared setup did not complete" in result.error.text
        assert "setup command 1 failed" in result.error.text
    # The proposed command, the grounding pre-pass and the sweep are held
    # back for the same reason: a declared mypy or pytest would report the
    # half-built environment's missing imports as findings.
    (gate,) = declared
    assert gate is not None and gate.status is Status.UNAVAILABLE
    assert "setup command 1 failed" in gate.error.text
    (ground,) = grounded
    assert "the repo's declared setup did not complete" in ground.note
    assert swept
    assert all(
        v.outcome == "inconclusive"
        and v.note.startswith("the repo's declared setup did not complete")
        and "so the sweep could not run it" not in v.note
        for v in swept
    )
