# SPDX-License-Identifier: MIT
import json
import os
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from atlas_reviewer.attestation import (
    ABANDONED,
    MAX_ABANDONED,
    Attempt,
    AttemptLedger,
    AttemptOutcome,
    Attestation,
    Cause,
    CheckedFinding,
    LensKey,
    LensState,
    RunAttempt,
    Settled,
    ToolUse,
    _outcome_from,
    _outcome_json,
    body_digest,
    check_acknowledgement,
    check_delivery,
    inject_body,
    next_step,
)
from atlas_reviewer.lens_contract import (
    Attribution,
    Finding,
    LensReply,
    LineRange,
    Route,
    Severity,
    Valence,
)
from atlas_reviewer.quotes import QuoteSource
from atlas_reviewer.service import MAX_REVIEW_INTERRUPTIONS

from .helpers import HEAD, FakeClock

LENS = "sweeping-for-security"
BODY = "# Sweeping for security\n\nCheck every input.\n"
DIGEST = body_digest(BODY)
KEY = LensKey("example-org/example-app", 7, HEAD, LENS, DIGEST)


def system_with(section):
    return f"controller instructions\n\n{section}\n\nfinding contract"


# ------------------------------------------------------------ delivery


def test_a_body_injected_whole_is_delivered():
    assert check_delivery(system_with(inject_body(LENS, BODY)), LENS, DIGEST)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda s: s.replace("Check every input.", "Check every input"),
        lambda s: s.replace("Check every input.\n", ""),
        lambda s: s.replace("=== lens body ends", "=== lens body ended"),
        lambda s: s.replace(LENS, "tracing-correctness-and-invariants"),
        lambda s: "controller instructions only",
    ],
    ids=["altered", "cut", "unclosed", "another-lens", "absent"],
)
def test_a_body_cut_altered_or_missing_is_not_delivered(tamper):
    sent = tamper(system_with(inject_body(LENS, BODY)))
    assert not check_delivery(sent, LENS, DIGEST)


def test_a_reply_acknowledges_only_its_own_lens_and_body():
    assert check_acknowledgement(LensReply(LENS, DIGEST, ()), LENS, DIGEST)
    assert not check_acknowledgement(LensReply("other", DIGEST, ()), LENS, DIGEST)
    assert not check_acknowledgement(LensReply(LENS, "b" * 64, ()), LENS, DIGEST)


# ------------------------------------------------------------- states


@pytest.mark.parametrize(
    ("attestation", "causes", "state", "retryable"),
    [
        (Attestation.ATTESTED, set(), LensState.CLEAN, False),
        (Attestation.ATTESTED, {Cause.QUOTES_FAILED}, LensState.PARTIAL, True),
        (Attestation.ATTESTED, {Cause.TOOL_GAP}, LensState.PARTIAL, False),
        (Attestation.ATTESTED, {Cause.NO_SOURCE_READ}, LensState.PARTIAL, False),
        (Attestation.ATTESTED, {Cause.FILES_UNREAD}, LensState.PARTIAL, False),
        (
            Attestation.UNACKNOWLEDGED,
            {Cause.UNPARSED, Cause.FILES_UNREAD},
            # D58: an unread file no longer cancels an UNPARSED retry.
            LensState.FAILED,
            True,
        ),
        (Attestation.MISACKNOWLEDGED, {Cause.FILES_UNREAD}, LensState.FAILED, False),
        (Attestation.UNACKNOWLEDGED, {Cause.TURN_CAP}, LensState.PARTIAL, False),
        (Attestation.UNACKNOWLEDGED, {Cause.LENS_CLOCK}, LensState.PARTIAL, False),
        (Attestation.UNACKNOWLEDGED, {Cause.UNPARSED}, LensState.FAILED, True),
        (Attestation.UNACKNOWLEDGED, {Cause.MODEL_ERROR}, LensState.FAILED, False),
        # Issue #664: a ZDR or pricing refusal is not a model failure; it
        # has its own cause and is not retried either.
        (Attestation.UNACKNOWLEDGED, {Cause.MODEL_REFUSED}, LensState.FAILED, False),
        (Attestation.UNACKNOWLEDGED, {Cause.TRANSPORT_ERROR}, LensState.FAILED, True),
        (
            Attestation.UNACKNOWLEDGED,
            {Cause.TRANSPORT_ERROR, Cause.FILES_UNREAD},
            LensState.FAILED,
            False,
        ),
        (Attestation.NOT_DELIVERED, set(), LensState.FAILED, True),
        (Attestation.MISACKNOWLEDGED, set(), LensState.FAILED, True),
        (Attestation.UNRECORDED, {Cause.ABANDONED}, LensState.FAILED, True),
    ],
)
def test_an_attempt_is_clean_only_when_attested_with_nothing_cut_short(
    attestation, causes, state, retryable
):
    outcome = AttemptOutcome(attestation, frozenset(causes))
    assert outcome.state is state
    assert outcome.retryable is retryable


@pytest.mark.parametrize(
    ("attestation", "causes", "covered"),
    [
        (Attestation.ATTESTED, {Cause.COMMAND_TIMEOUT}, True),
        (Attestation.ATTESTED, {Cause.LENS_CLOCK}, True),
        (Attestation.ATTESTED, {Cause.COMMAND_TIMEOUT, Cause.LENS_CLOCK}, True),
        (Attestation.UNACKNOWLEDGED, {Cause.LENS_CLOCK}, True),
        (Attestation.ATTESTED, {Cause.TOOL_GAP}, False),
        (Attestation.ATTESTED, {Cause.COMMAND_TIMEOUT, Cause.TOOL_GAP}, False),
        (Attestation.ATTESTED, {Cause.COMMAND_TIMEOUT, Cause.FILES_UNREAD}, False),
        (Attestation.MISACKNOWLEDGED, {Cause.COMMAND_TIMEOUT}, False),
        (Attestation.ATTESTED, set(), False),
        (Attestation.UNACKNOWLEDGED, set(), False),
    ],
    ids=[
        "command-timeout",
        "lens-clock",
        "both-timeouts",
        "clock-cut-no-reply",
        "tool-gap",
        "timeout-and-gap",
        "timeout-and-unread",
        "failed-attestation",
        "clean-is-not-a-partial",
        "partial-with-no-cause",
    ],
)
def test_the_timeout_partial_reads_only_lens_scoped_timeouts(
    attestation, causes, covered
):
    """The typed model behind #940's carve-out: an attempt is a
    timeout-partial exactly when its state is PARTIAL and every cause is
    a lens-scoped timeout -- a timed-out lens command or the lens's own
    wall clock. Anything else (an unavailable tool, unread files, a
    failed attestation, a clean run) is not; and a partial with an empty
    cause set -- the resume path's shape, cut short by nothing in
    particular -- is not a timeout partial either, whatever the subset
    check reads on the empty set."""
    outcome = AttemptOutcome(attestation, frozenset(causes))
    assert outcome.timeout_partial is covered


def test_a_checked_finding_is_verified_or_unverified_never_both():
    f = finding()
    assert CheckedFinding(f, QuoteSource.HEAD).verified
    assert not CheckedFinding(f, problem="not found").verified
    with pytest.raises(ValueError):
        CheckedFinding(f)
    with pytest.raises(ValueError):
        CheckedFinding(f, QuoteSource.HEAD, "not found")


@pytest.mark.parametrize(
    "fields",
    [
        {"head_sha": "abc"},
        {"body_sha256": "A" * 64},
        {"lens": "../x"},
        {"lens": ""},
        {"pr_number": 0},
    ],
)
def test_a_lens_key_names_one_body_on_one_head(fields):
    values = {
        "repo": KEY.repo,
        "pr_number": KEY.pr_number,
        "head_sha": KEY.head_sha,
        "lens": KEY.lens,
        "body_sha256": KEY.body_sha256,
        **fields,
    }
    with pytest.raises(ValueError):
        LensKey(**values)


# ------------------------------------------------------------- ledger


def finding(evidence="return sum(xs)", confidence=None):
    return Finding(
        LineRange("calc.py", 2, 2),
        Severity.MAJOR,
        Valence.DEFECT,
        Route.ENG,
        Attribution.INTRODUCED,
        "sums without rounding",
        "round",
        evidence,
        confidence=confidence,
    )


def outcome(**kw):
    base = {
        "attestation": Attestation.ATTESTED,
        "findings": (
            CheckedFinding(finding(), QuoteSource.REMOVED),
            CheckedFinding(
                finding("nowhere"), problem="the quote is not at that range"
            ),
        ),
        "tools": (ToolUse("diff_file", '{"offset": 0, "path": "calc.py"}', "ok"),),
        "turns": 3,
    }
    return AttemptOutcome(**{**base, **kw})


def ledger(tmp_path):
    return AttemptLedger(tmp_path / "state" / "attestations.jsonl", FakeClock())


def ledger_path(path):
    return AttemptLedger(path, FakeClock())


def test_two_ledgers_on_one_path_and_clock_compare_equal(tmp_path):
    """The lock is not a field a caller compares: two ledgers on the same
    path and clock are equal. A mutant that drops `compare=False` from
    the lock compares the two lock objects, which are never equal."""
    path = tmp_path / "state" / "attestations.jsonl"
    clock = FakeClock()
    assert AttemptLedger(path, clock) == AttemptLedger(path, clock)
    assert AttemptLedger(path, clock) != AttemptLedger(path.with_name("other"), clock)


def test_a_finished_attempt_reads_back_exactly(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(causes=frozenset({Cause.TOOL_GAP})), scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt == Attempt(1, outcome(causes=frozenset({Cause.TOOL_GAP})))


def test_a_timed_out_commands_names_ride_the_ledger_both_ways(tmp_path):
    """#940: the lens-scoped timeout's tool names are the attestation's
    own tuple, written per attempt and read back exactly -- the draft
    renders what the ledger carries, never a recount."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    timed = outcome(
        causes=frozenset({Cause.COMMAND_TIMEOUT}), timed_out_tools=("run_tests",)
    )
    book.finish(KEY, 1, timed, scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt == Attempt(1, timed)
    assert attempt.outcome.timed_out_tools == ("run_tests",)


def test_a_findings_confidence_rides_the_ledger_both_ways(tmp_path):
    """issue #907: a finding's `confidence` is written and read back
    through the ledger exactly as attested, the same shape the
    #940 timeout-tools round trip (above) proved for that field."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    confident = outcome(
        findings=(CheckedFinding(finding(confidence=0.75), QuoteSource.HEAD),)
    )
    book.finish(KEY, 1, confident, scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt == Attempt(1, confident)
    (checked,) = attempt.outcome.findings
    assert checked.finding.confidence == 0.75


def test_a_findings_unknown_confidence_round_trips_as_none(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    unknown = outcome(
        findings=(CheckedFinding(finding(confidence=None), QuoteSource.HEAD),)
    )
    book.finish(KEY, 1, unknown, scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    (checked,) = attempt.outcome.findings
    assert checked.finding.confidence is None


def test_a_ledger_line_from_before_confidence_existed_has_none(tmp_path):
    """A record a pre-#907 controller wrote has no `confidence` key on
    its finding at all -- not even a null -- and still reads back as
    unknown, the same convention `timed_out_tools` and `unread` use
    above for their own pre-existing fields."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    for item in finished["outcome"]["findings"]:
        del item["confidence"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert all(c.finding.confidence is None for c in attempt.outcome.findings)


def test_a_ledger_line_with_an_out_of_range_confidence_is_unknown_not_abandoned(
    tmp_path,
):
    """A damaged or hand-edited ledger value outside `[0, 1]` degrades to
    unknown, like the lens contract's own parser -- it is not treated as
    a torn record, unlike a bad `unread` list above, because confidence
    never gates correctness."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["findings"][0]["confidence"] = 7
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    again = ledger(tmp_path)
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome is not ABANDONED
    assert attempt.outcome.findings[0].finding.confidence is None
    assert again.damaged == 0


def test_a_ledger_line_from_before_the_timeout_field_has_no_timed_out_tools(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    del finished["outcome"]["timed_out_tools"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.timed_out_tools == ()


def test_the_unrunnable_tools_round_trip_and_an_old_line_has_none(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, replace(outcome(), unrunnable_tools=("mutate",)), scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.unrunnable_tools == ("mutate",)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    del finished["outcome"]["unrunnable_tools"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.unrunnable_tools == ()


def test_a_ledger_line_from_before_the_file_gate_has_no_unread_list(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    del finished["outcome"]["unread"]
    del finished["outcome"]["changed_files"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.unread == ()
    assert attempt.outcome.changed_files is None
    assert attempt.outcome.state is LensState.CLEAN


def test_a_ledger_line_with_a_bad_unread_list_is_abandoned(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["unread"] = "calc.py"
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    again = ledger(tmp_path)
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome is ABANDONED
    assert again.damaged == 1


def test_the_execution_counts_round_trip_and_are_checked(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(test_runs=2, mutants_survived=1), scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert (attempt.outcome.test_runs, attempt.outcome.mutants_survived) == (2, 1)
    # A ledger line from before the tools existed reads as zero.
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    del finished["outcome"]["test_runs"]
    del finished["outcome"]["mutants_survived"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert (attempt.outcome.test_runs, attempt.outcome.mutants_survived) == (0, 0)
    # A negative count is not a count.
    damaged = AttemptLedger(tmp_path / "state" / "damaged.jsonl", FakeClock())
    damaged.start(KEY, 1)
    damaged.finish(KEY, 1, outcome(), scrub=str)
    lines = damaged.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["test_runs"] = -1
    lines[-1] = json.dumps(finished)
    damaged.path.write_text("\n".join(lines) + "\n")
    again = ledger_path(tmp_path / "state" / "damaged.jsonl")
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome is ABANDONED


def test_a_boolean_count_in_the_ledger_is_abandoned(tmp_path):
    """The reader rejects a boolean where a count belongs (`True` is an
    `int` in Python, so the check is explicit) -- a ledger line carrying
    `true` for either execution count, or for `changed_files`, reads as
    damaged, not as a number."""
    for field in ("test_runs", "mutants_survived", "changed_files"):
        damaged = AttemptLedger(tmp_path / "state" / f"bool-{field}.jsonl", FakeClock())
        damaged.start(KEY, 1)
        damaged.finish(KEY, 1, outcome(), scrub=str)
        lines = damaged.path.read_text().splitlines()
        finished = json.loads(lines[-1])
        finished["outcome"][field] = True
        lines[-1] = json.dumps(finished)
        damaged.path.write_text("\n".join(lines) + "\n")
        again = ledger_path(tmp_path / "state" / f"bool-{field}.jsonl")
        (attempt,) = again.attempts(KEY)
        assert attempt.outcome is ABANDONED, field


# Outcome fields the ledger reader checks, each with a value it must refuse
# and the message that names the field.
_REFUSED_FIELDS = [
    ("turns", True, "turns must be an integer"),
    ("turns", "1", "turns must be an integer"),
    ("unread", "a.py", "unread must be a list of strings"),
    ("unread", [1], "unread must be a list of strings"),
    ("resume", [["a.py", 0]], "resume must be a list of [path, positive offset] pairs"),
    ("changed_files", -1, "changed_files must be an integer"),
    ("changed_files", "1", "changed_files must be an integer"),
    ("test_runs", -1, "test_runs must be a non-negative integer"),
    ("mutants_survived", None, "mutants_survived must be a non-negative integer"),
    ("nudges", [None], "nudges must be a list of strings"),
    ("noted_tools", [""], "noted_tools must be a list of non-empty strings"),
    ("timed_out_tools", "x", "timed_out_tools must be a list of non-empty strings"),
    ("unrunnable_tools", "x", "unrunnable_tools must be a list of non-empty strings"),
    ("diff_prefix", None, "diff_prefix must be a string"),
    ("page_masks", 2, "page_masks must be a string"),
    ("setup_failed", 1, "setup_failed must be a boolean"),
    ("dropped", "note", "dropped must be a list of strings"),
    ("dropped", [1], "dropped must be a list of strings"),
]


@pytest.mark.parametrize(("field", "value", "message"), _REFUSED_FIELDS)
def test_the_reader_names_the_field_it_refuses(field, value, message):
    data = {**_outcome_json(outcome(), str), field: value}
    with pytest.raises(TypeError) as refused:
        _outcome_from(data)
    assert str(refused.value) == message


def test_the_ledger_file_is_private_and_holds_the_key_and_head(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    assert stat.S_IMODE(book.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(book.path.parent.stat().st_mode) == 0o700
    (line,) = book.path.read_text().splitlines()
    record = json.loads(line)
    assert record["key"]["head_sha"] == HEAD
    assert record["key"]["body_sha256"] == DIGEST
    assert record["event"] == "started"


def test_writing_a_record_again_changes_nothing_and_the_first_finish_counts(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    book.finish(KEY, 1, outcome(attestation=Attestation.MISACKNOWLEDGED), scrub=str)
    assert len(book.path.read_text().splitlines()) == 2
    assert book.attempts(KEY) == (Attempt(1, outcome()),)


def test_a_second_finish_already_in_the_file_does_not_replace_the_first(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(attestation=Attestation.MISACKNOWLEDGED), scrub=str)
    other = ledger(tmp_path / "other")
    other.finish(KEY, 1, outcome(), scrub=str)
    with book.path.open("a") as fh:
        fh.write(other.path.read_text())
    (attempt,) = book.attempts(KEY)
    assert attempt.outcome.attestation is Attestation.MISACKNOWLEDGED


def test_an_attempt_that_started_and_never_finished_is_abandoned(tmp_path):
    ledger(tmp_path).start(KEY, 1)
    assert ledger(tmp_path).attempts(KEY) == (Attempt(1, ABANDONED),)


def test_a_torn_last_line_is_skipped_counted_and_does_not_spoil_the_next(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    with book.path.open("a") as fh:
        fh.write('{"v": 1, "key_id": "' + KEY.id + '", "attempt": 1, "event": "fin')
    book.start(KEY, 2)
    assert book.attempts(KEY) == (Attempt(1, ABANDONED), Attempt(2, ABANDONED))
    assert book.damaged == 1


def test_a_record_from_another_version_or_shape_is_damaged_not_trusted(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    good = json.loads(book.path.read_text())
    finished = {**good, "event": "finished", "outcome": {"attestation": "ATTESTED"}}
    with book.path.open("a") as fh:
        for bad in ({**good, "v": 2}, {**good, "attempt": True}, finished):
            fh.write(json.dumps(bad) + "\n")
    assert book.attempts(KEY) == (Attempt(1, ABANDONED),)
    assert book.damaged == 3


@pytest.mark.skipif(
    not Path("/proc/self/fd").is_dir(),
    reason="/proc/self/fd is how this test maps an fsynced fd to a path",
)
def test_the_file_is_written_before_it_is_synced(tmp_path, monkeypatch):
    events: list[tuple[str, Path]] = []
    real_write, real_fsync = os.write, os.fsync

    def write(fd, data):
        events.append(("write", Path(os.readlink(f"/proc/self/fd/{fd}"))))
        return real_write(fd, data)

    def fsync(fd):
        events.append(("fsync", Path(os.readlink(f"/proc/self/fd/{fd}"))))
        return real_fsync(fd)

    monkeypatch.setattr(os, "write", write)
    monkeypatch.setattr(os, "fsync", fsync)
    book = ledger(tmp_path)
    book.start(KEY, 1)
    file_ops = [op for op, path in events if path == book.path]
    assert file_ops.index("write") < file_ops.index("fsync")


@pytest.mark.skipif(
    not Path("/proc/self/fd").is_dir(),
    reason="/proc/self/fd is how this test maps an fsynced fd to a path",
)
def test_created_parent_directories_are_synced(tmp_path, monkeypatch):
    synced: list[Path] = []
    real_fsync = os.fsync

    def fsync(fd):
        synced.append(Path(os.readlink(f"/proc/self/fd/{fd}")))
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    path = tmp_path / "outer" / "inner" / "attestations.jsonl"
    AttemptLedger(path, FakeClock()).start(KEY, 1)
    assert path in synced
    assert path.parent in synced
    assert path.parent.parent in synced
    assert tmp_path in synced


def test_start_and_finish_sync_the_file_and_its_directory(tmp_path, monkeypatch):
    synced = []
    real_fsync = os.fsync

    def spy(fd):
        synced.append(os.fstat(fd).st_ino)
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    book = ledger(tmp_path)
    book.start(KEY, 1)
    file_ino, dir_ino = book.path.stat().st_ino, book.path.parent.stat().st_ino
    assert file_ino in synced
    assert dir_ino in synced
    synced.clear()
    book.finish(KEY, 1, outcome(), scrub=str)
    assert file_ino in synced
    assert dir_ino in synced


def test_an_unattested_attempt_read_back_through_the_ledger_is_never_clean(tmp_path):
    book = ledger(tmp_path)
    written = AttemptOutcome(
        Attestation.UNACKNOWLEDGED,
        findings=(CheckedFinding(finding(), QuoteSource.HEAD),),
    )
    book.finish(KEY, 1, written, scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.attestation is Attestation.UNACKNOWLEDGED
    assert attempt.outcome.state is LensState.PARTIAL
    assert attempt.outcome.findings


@pytest.mark.parametrize(
    "field",
    [
        "finding",
        "fix",
        "evidence",
        "siblings",
        "location",
        "problem",
        "detail",
        "args",
        "dropped",
    ],
)
def test_every_text_field_is_scrubbed_before_it_reaches_the_file(tmp_path, field):
    flagged = "ghp_" + "Ab1" * 12
    found = finding()
    source: QuoteSource | None = QuoteSource.HEAD
    problem = ""
    detail = ""
    args = '{"offset": 0, "path": "calc.py"}'
    dropped: tuple[str, ...] = ()
    if field == "finding":
        found = replace(found, finding=f"leaks {flagged}")
    elif field == "fix":
        found = replace(found, fix=flagged)
    elif field == "evidence":
        found = replace(found, evidence=flagged)
    elif field == "siblings":
        found = replace(found, siblings=flagged)
    elif field == "location":
        found = replace(found, location=LineRange(f"{flagged}.py", 2, 2))
    elif field == "problem":
        source, problem = None, f"saw {flagged}"
    elif field == "detail":
        detail = f"saw {flagged}"
    elif field == "args":
        args = f'{{"path": "{flagged}"}}'
    elif field == "dropped":
        dropped = (f"raw severity {flagged!r}",)
    checked = (
        CheckedFinding(found, source)
        if source is not None
        else CheckedFinding(found, problem=problem)
    )
    ledger(tmp_path).finish(
        KEY,
        1,
        AttemptOutcome(
            Attestation.ATTESTED,
            findings=(checked,),
            tools=(ToolUse("diff_file", args, "ok"),),
            detail=detail,
            dropped=dropped,
        ),
        scrub=lambda text: text.replace(flagged, "[flagged]"),
    )
    raw = (tmp_path / "state" / "attestations.jsonl").read_text()
    assert flagged not in raw
    assert "[flagged]" in raw


def test_a_findings_text_is_scrubbed_before_it_reaches_the_file(tmp_path):
    flagged = "ghp_" + "Ab1" * 12
    book = ledger(tmp_path)
    book.finish(
        KEY,
        1,
        outcome(
            findings=(
                CheckedFinding(
                    replace(finding(), finding=f"leaks {flagged}"), QuoteSource.HEAD
                ),
            ),
            detail="",
        ),
        scrub=lambda text: text.replace(flagged, "[flagged]"),
    )
    raw = book.path.read_text()
    assert flagged not in raw
    assert "[flagged]" in raw


def test_values_are_scrubbed_before_they_reach_the_file(tmp_path):
    flagged = "ghp_" + "Ab1" * 12
    book = ledger(tmp_path)
    book.finish(
        KEY,
        1,
        outcome(
            findings=(
                CheckedFinding(finding(f'token = "{flagged}"'), QuoteSource.HEAD),
            ),
            detail=f"saw {flagged}",
        ),
        scrub=lambda text: text.replace(flagged, "[flagged]"),
    )
    raw = book.path.read_text()
    assert flagged not in raw
    assert "[flagged]" in raw


def test_attempts_are_kept_per_lens_body_and_head(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    other_body = LensKey(KEY.repo, KEY.pr_number, KEY.head_sha, LENS, body_digest("v2"))
    other_head = LensKey(KEY.repo, KEY.pr_number, "f" * 40, LENS, DIGEST)
    assert book.attempts(other_body) == ()
    assert book.attempts(other_head) == ()


def test_attempts_are_numbered_from_one(tmp_path):
    with pytest.raises(ValueError):
        ledger(tmp_path).start(KEY, 0)


# -------------------------------------------------------- retry policy

RETRYABLE = AttemptOutcome(Attestation.MISACKNOWLEDGED)
QUOTES = AttemptOutcome(Attestation.ATTESTED, frozenset({Cause.QUOTES_FAILED}))
CLEAN = AttemptOutcome(Attestation.ATTESTED)
CUT = AttemptOutcome(Attestation.UNACKNOWLEDGED, frozenset({Cause.TURN_CAP}))


def test_the_first_attempt_runs_unforced():
    step = next_step(())
    assert step == RunAttempt(1)
    assert not step.forced


@pytest.mark.parametrize("last", [CLEAN, CUT])
def test_an_outcome_that_is_not_retryable_settles_at_once(last):
    assert next_step((Attempt(1, last),)) == Settled(last, 1, escalated=False)


@pytest.mark.parametrize("first", [RETRYABLE, QUOTES])
def test_a_retryable_outcome_is_retried_once_with_the_body_forced(first):
    step = next_step((Attempt(1, first),))
    assert step == RunAttempt(2)
    assert step.forced
    assert step.retry_of is first


def _numbered(*outcomes):
    return tuple(Attempt(n, o) for n, o in enumerate(outcomes, 1))


@pytest.mark.parametrize("count", [1, 2])
def test_an_abandoned_attempt_uses_up_no_retry(count):
    """#1527: two interruptions settled every lens in flight as failed, so
    the third run the service allows started none of them."""
    step = next_step(_numbered(*[ABANDONED] * count))
    assert step == RunAttempt(count + 1)
    assert not step.forced


@pytest.mark.parametrize(
    "history",
    [(ABANDONED, QUOTES), (QUOTES, ABANDONED), (ABANDONED, QUOTES, ABANDONED)],
)
def test_a_real_failure_gets_one_retry_whatever_was_abandoned_around_it(history):
    step = next_step(_numbered(*history))
    assert step == RunAttempt(len(history) + 1)
    # It is told what the finished attempt got wrong, not the interruption.
    assert step.retry_of is QUOTES
    done = next_step(_numbered(*history, RETRYABLE))
    assert done == Settled(RETRYABLE, len(history) + 1, escalated=True)


@pytest.mark.parametrize("history", [(), (QUOTES,)])
def test_abandoned_attempts_are_bounded_like_the_services_own_reruns(history):
    assert MAX_ABANDONED == MAX_REVIEW_INTERRUPTIONS
    attempts = _numbered(*history, *[ABANDONED] * MAX_ABANDONED)
    assert next_step(attempts) == Settled(ABANDONED, len(attempts), escalated=True)


def test_a_verified_finding_survives_abandoned_attempts():
    kept = quotes_failed(verified(finding()))
    step = next_step(_numbered(kept, ABANDONED, CLEAN))
    assert [c.finding for c in step.outcome.findings] == [finding()]
    assert step.outcome.state is LensState.CLEAN


@pytest.mark.parametrize("second", [RETRYABLE, QUOTES])
def test_a_second_retryable_outcome_escalates_and_is_never_clean(second):
    step = next_step((Attempt(1, RETRYABLE), Attempt(2, second)))
    assert step == Settled(second, 2, escalated=True)
    assert step.outcome.state in (LensState.PARTIAL, LensState.FAILED)


def test_a_retry_that_comes_back_clean_settles_clean():
    step = next_step((Attempt(1, QUOTES), Attempt(2, CLEAN)))
    assert step == Settled(CLEAN, 2, escalated=False)


def test_with_no_retries_the_first_retryable_outcome_escalates():
    assert next_step((Attempt(1, RETRYABLE),), retries=0) == Settled(RETRYABLE, 1, True)


def test_a_controller_that_crashed_mid_attempt_resumes_the_count_not_a_fresh_one(
    tmp_path,
):
    ledger(tmp_path).start(KEY, 1)
    restarted = ledger(tmp_path)
    assert next_step(restarted.attempts(KEY)) == RunAttempt(2)
    restarted.start(KEY, 2)
    again = ledger(tmp_path)
    assert next_step(again.attempts(KEY)) == RunAttempt(3)
    again.start(KEY, 3)
    last = ledger(tmp_path)
    assert next_step(last.attempts(KEY)) == Settled(ABANDONED, 3, escalated=True)


def test_a_lens_that_already_finished_is_not_run_again_for_the_same_head_and_body(
    tmp_path,
):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    step = next_step(ledger(tmp_path).attempts(KEY))
    assert step == Settled(outcome(), 1, escalated=False)


# ------------------------------------------------- merged retry findings


def verified(f, source=QuoteSource.HEAD):
    return CheckedFinding(f, source)


def unverified(f):
    return CheckedFinding(f, problem="the quote is not at that range")


def quotes_failed(*findings):
    return AttemptOutcome(
        Attestation.ATTESTED, frozenset({Cause.QUOTES_FAILED}), findings=findings
    )


def test_a_verified_finding_survives_an_empty_retry():
    step = next_step(
        (Attempt(1, quotes_failed(verified(finding()))), Attempt(2, CLEAN))
    )
    assert (step.escalated, step.attempts) == (False, 2)
    assert step.outcome.state is LensState.CLEAN
    assert step.outcome.causes == frozenset()
    assert [c.finding for c in step.outcome.findings] == [finding()]
    assert all(c.verified for c in step.outcome.findings)


def test_a_verified_finding_survives_a_weaker_retry():
    step = next_step(
        (Attempt(1, quotes_failed(verified(finding()))), Attempt(2, quotes_failed(unverified(finding()))))
    )  # fmt: skip
    assert step.escalated is True
    assert step.outcome.state is LensState.PARTIAL
    assert Cause.QUOTES_FAILED in step.outcome.causes
    assert [(c.verified, c.finding) for c in step.outcome.findings] == [
        (True, finding())
    ]


def test_a_finding_the_retry_restates_stays_the_retry_s_copy():
    restated = replace(finding(), fix="round once, at the end")
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(finding()))),
            Attempt(2, AttemptOutcome(Attestation.ATTESTED, findings=(verified(restated),))),
        )
    )  # fmt: skip
    assert [c.finding for c in step.outcome.findings] == [restated]


def test_a_restatement_is_deduplicated_across_case_and_whitespace():
    loosened = replace(finding(), finding="Sums  Without Rounding")
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(finding()))),
            Attempt(2, AttemptOutcome(Attestation.ATTESTED, findings=(verified(loosened),))),
        )
    )  # fmt: skip
    assert [c.finding for c in step.outcome.findings] == [loosened]


def test_findings_alike_but_for_their_evidence_are_both_kept():
    requoted = replace(finding(), evidence="return sum(round(x, 3) for x in xs)")
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(requoted))),
            Attempt(2, AttemptOutcome(Attestation.ATTESTED, findings=(verified(finding()),))),
        )
    )  # fmt: skip
    assert [c.finding for c in step.outcome.findings] == [finding(), requoted]


def test_a_finding_the_retry_does_not_restate_is_kept_after_the_retry_s_own():
    other = replace(
        finding(), location=LineRange("calc.py", 3, 3), finding="drops the last item"
    )
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(finding()))),
            Attempt(2, quotes_failed(verified(other))),
        )
    )
    assert [c.finding for c in step.outcome.findings] == [other, finding()]
    assert all(c.verified for c in step.outcome.findings)


def test_an_unverified_finding_from_the_first_attempt_is_not_carried():
    step = next_step(
        (Attempt(1, quotes_failed(unverified(finding()))), Attempt(2, CLEAN))
    )
    assert step.outcome.findings == ()
    assert step.outcome.state is LensState.CLEAN


def test_a_retry_that_never_attests_keeps_the_lens_failed():
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(finding()))),
            Attempt(2, AttemptOutcome(Attestation.UNACKNOWLEDGED, frozenset({Cause.UNPARSED}))),
        )
    )  # fmt: skip
    assert step.escalated is True
    assert step.outcome.state is LensState.FAILED
    assert step.outcome.causes == frozenset({Cause.UNPARSED})
    # The verified finding stays on the outcome; the draft reports only
    # what an attested outcome carries (see `mint`).
    assert [c.finding for c in step.outcome.findings] == [finding()]


def test_an_unattested_first_attempt_carries_nothing_into_the_merge():
    step = next_step(
        (
            Attempt(1, AttemptOutcome(Attestation.UNACKNOWLEDGED, frozenset({Cause.UNPARSED}))),
            Attempt(2, CLEAN),
        )
    )  # fmt: skip
    assert step.outcome.findings == ()
    assert step.outcome.state is LensState.CLEAN


def test_an_unattested_first_attempt_carries_no_findings_even_real_ones():
    """The attested-only skip, pinned against a ledger line that carries
    findings on an attempt that never attested: production does not write
    one, but the merge must not trust one either."""
    unattested = AttemptOutcome(
        Attestation.UNACKNOWLEDGED,
        frozenset({Cause.UNPARSED}),
        findings=(verified(finding()),),
    )
    step = next_step((Attempt(1, unattested), Attempt(2, CLEAN)))
    assert step.outcome.findings == ()
    assert step.outcome.state is LensState.CLEAN


@pytest.mark.parametrize(
    ("part", "changed"),
    [
        ("location", replace(finding(), location=LineRange("calc.py", 3, 3))),
        ("severity", replace(finding(), severity=Severity.NIT)),
        ("valence", replace(finding(), valence=Valence.IMPROVEMENT)),
        ("attribution", replace(finding(), attribution=Attribution.PRE_EXISTING)),
    ],
    ids=["location", "severity", "valence", "attribution"],
)
def test_findings_alike_but_for_one_key_part_are_both_kept(part, changed):
    """Each key part is load-bearing: two verified findings that differ
    only in it are two findings, so dropping the part from the identity
    would collapse them and lose the earlier one."""
    step = next_step(
        (
            Attempt(1, quotes_failed(verified(changed))),
            Attempt(2, AttemptOutcome(Attestation.ATTESTED, findings=(verified(finding()),))),
        )
    )  # fmt: skip
    assert [c.finding for c in step.outcome.findings] == [finding(), changed]


def test_a_settled_single_attempt_keeps_its_own_duplicate_findings():
    clean = AttemptOutcome(
        Attestation.ATTESTED, findings=(verified(finding()), verified(finding()))
    )
    step = next_step((Attempt(1, clean),))
    assert len(step.outcome.findings) == 2


# ------------------------------------------------- D73: digest and references


def test_a_reassessed_outcome_reads_back_exactly(tmp_path):
    """A re-assessment's recorded withdrawals and revisions survive the
    file: each a `[label, reason]` pair and an `[index, label, reason]`
    triple, written back as tuples with the index an integer (the mutant
    that drops either field from the round-trip loses the re-assessment's
    effect on every later review and fails here)."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(
        KEY,
        1,
        outcome(withdrawn=(("P1", "the check now passes"),), revises=((2, "P2", "the run failed"),)),
        scrub=str,
    )  # fmt: skip
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.withdrawn == (("P1", "the check now passes"),)
    assert attempt.outcome.revises == ((2, "P2", "the run failed"),)


def test_an_ordinary_outcome_reads_back_without_reassessment_references(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.withdrawn == ()
    assert attempt.outcome.revises == ()


def test_the_digest_recorded_with_a_finish_reads_back(tmp_path):
    """The evidence snapshot's digest (D73) is stored with the finished
    attempt and read back by key, so the reuse path can compare it against
    a later review's snapshot."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str, evidence_digest="a" * 64)
    assert ledger(tmp_path).evidence_digest(KEY) == "a" * 64


def test_the_digest_reads_from_the_last_finished_attempt(tmp_path):
    """Two finishes: the digest the reuse path compares against is the
    last attempt's, so a re-assessment's own digest supersedes the lens
    run's."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str, evidence_digest="a" * 64)
    book.start(KEY, 2)
    book.finish(KEY, 2, outcome(), scrub=str, evidence_digest="b" * 64)
    assert ledger(tmp_path).evidence_digest(KEY) == "b" * 64


def test_no_digest_is_stored_when_none_was_passed(tmp_path):
    """A finish without a digest -- a caller that gathers no snapshot, or
    a ledger line from before D73 -- reads as None: "cannot be shown to be
    current"."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str, evidence_digest=None)
    assert ledger(tmp_path).evidence_digest(KEY) is None


def test_an_unfinished_attempt_records_no_digest(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    assert ledger(tmp_path).evidence_digest(KEY) is None


def test_a_malformed_reassessment_reference_refuses_the_line(tmp_path):
    """A withdrawn entry that is not a `[label, reason]` pair, or a revises
    entry whose index is not an integer from 1, is a damaged line the way
    a torn write is: the attempt reads as abandoned and fails closed."""
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(withdrawn=(("P1", "why"),)), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["withdrawn"] = [["P1"]]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.causes == {Cause.ABANDONED}


def test_where_a_diff_chain_stopped_survives_the_ledger(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(
        KEY, 1, outcome(unread=("calc.py",), resume=(("calc.py", 160),)), scrub=str
    )
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.resume == (("calc.py", 160),)


def test_a_ledger_line_from_before_the_resume_offsets_has_none(tmp_path):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    del finished["outcome"]["resume"]
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    (attempt,) = ledger(tmp_path).attempts(KEY)
    assert attempt.outcome.resume == ()


@pytest.mark.parametrize(
    "bad",
    ["calc.py", [["calc.py"]], [["calc.py", "160"]], [["calc.py", 0]], [[1, 160]],
     [["calc.py", True]]],
)  # fmt: skip
def test_a_ledger_line_with_bad_resume_offsets_is_abandoned(tmp_path, bad):
    book = ledger(tmp_path)
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome(), scrub=str)
    lines = book.path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["resume"] = bad
    lines[-1] = json.dumps(finished)
    book.path.write_text("\n".join(lines) + "\n")
    again = ledger(tmp_path)
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome is ABANDONED
    assert again.damaged == 1


def test_a_turn_that_spent_its_whole_output_cap_is_retried_once_even_with_files_unread():
    from atlas_reviewer.limit_stop import hit

    length = AttemptOutcome(
        Attestation.UNACKNOWLEDGED,
        frozenset({Cause.OUTPUT_CAP, Cause.FILES_UNREAD}),
        limit_hit=hit("max_output_tokens", 16000, "finish_reason=length"),
    )
    assert length.length_stopped and length.retryable
    # A configured cap the model cannot honour is not a served length stop,
    # so a retry would fail the same way and is not offered.
    misconfigured = AttemptOutcome(
        Attestation.UNACKNOWLEDGED,
        frozenset({Cause.OUTPUT_CAP, Cause.FILES_UNREAD}),
        limit_hit=hit("max_output_tokens", 128_000, 64_000),
    )
    assert not misconfigured.length_stopped and not misconfigured.retryable
    # The retry is made once and the second length stop escalates.
    step = next_step(
        (Attempt(1, length), Attempt(2, length)),
    )
    assert isinstance(step, Settled) and step.escalated
    assert isinstance(next_step((Attempt(1, length),)), RunAttempt)
