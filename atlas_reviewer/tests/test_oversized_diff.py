# SPDX-License-Identifier: MIT
"""What stops a paged read of a large diff (Q26; the parity gate's
requirement 2, "full diff, any size"). The pull request is generated to
a multiple of a window the test names (`oversized.py`), the bridge runs
for real, and the reader is behind the production input-token meter, so
each test records the first limit a read of that size meets.

Three results are pinned here. A diff past the bridge's fixed session
budget was stopped by that budget before any model window: the budget
now follows the diff (D1084) and the same read finishes. A diff larger
than the window still stops on the input cap with the lens's work
discarded -- Q26's open half, pinned as it stands today so the change
that closes it has a test to turn. And the meter prices a turn's new
bytes at one token each, so a reader that batches pages is refused on a
diff a page-at-a-time reader finishes.
"""

import pytest

from atlas_reviewer.attestation import Attestation, Cause
from atlas_reviewer.bridge import (
    DEFAULT_LIMITS,
    DEFAULT_SESSION,
    SessionLimits,
    run_bridge,
    session_for_diff,
)
from atlas_reviewer.fakes import MemoryLedger
from atlas_reviewer.lens_loop import (
    AgenticLimits,
    LensJob,
    Spend,
    finding_contract,
    run_attempt,
)
from atlas_reviewer.quotes import read_sources
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import RunnerStatus

from .agentic import BODY, DIGEST, LENS
from .helpers import FakeClock, LocalSprites
from .oversized import BYTES_PER_TOKEN, WindowedReader, oversized_pr

WIDE = 1_000_000
NARROW = 200_000
PAGE = DEFAULT_LIMITS["diff_file"].max_bytes


def diff_of(window: int, share: float):
    """A pull request whose diff is `share` of `window`, in tokens at the
    fixture's density."""
    return oversized_pr(int(window * BYTES_PER_TOKEN * share))


def read(tmp_path, pr, window, *, session_limits=None, pages_per_turn=4):
    """One attempt of one lens over `pr` on the owner's default review
    limits; `session_limits=None` is the budget the coordinator derives."""
    model = WindowedReader(
        tuple(sorted(pr.changed)), LENS, DIGEST, window, pages_per_turn=pages_per_turn
    )
    clock = FakeClock()
    job = LensJob(
        LENS, BODY, DIGEST, finding_contract(),
        "Review target (from the operator): example-org/example-app#7",
        pr.changed, read_sources(pr.head_tarball, pr.diff, pr.changed),
        "f00dfeedf00dfeed", diff=pr.diff,
    )  # fmt: skip
    out = {}

    def body(bridge):
        started = clock.monotonic()
        out["outcome"] = run_attempt(
            job, bridge, model, Spend(AgenticLimits().resolve()), clock,
            review_deadline=started + 3600, review_started=started,
            sleep=clock.advance,
        )  # fmt: skip
        return "done"

    if session_limits is None:
        session_limits = session_for_diff(pr.diff_bytes, len(pr.changed))
    report = run_bridge(
        LocalSprites(), MemoryLedger(), pr.trees, body, redactor=Redactor(),
        changed=pr.changed, name="cqa-oversized", deadline_s=9000, clock=clock,
        root=str(tmp_path / "bridge"), session_limits=session_limits,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    return out["outcome"], model


# ------------------------------------------------- the session budget


def test_the_fixed_session_budget_stopped_a_read_the_window_had_room_for(tmp_path):
    """The measurement behind D1084: a 1.4 MB diff, 0.6 of a
    million-token window, read on the fixed 1 MiB budget. The bridge
    refuses with the window barely half used."""
    pr = diff_of(WIDE, 0.6)
    outcome, model = read(tmp_path, pr, WIDE, session_limits=DEFAULT_SESSION)
    assert outcome.causes == {Cause.FILES_UNREAD, Cause.TOOL_GAP}
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.limit == "session_limits"
    assert outcome.unread
    assert model.peak_bound < 0.6 * model.input_cap


def test_a_budget_that_follows_the_diff_reads_the_same_diff_in_full(tmp_path):
    pr = diff_of(WIDE, 0.6)
    assert pr.diff_bytes > DEFAULT_SESSION.max_output_bytes
    outcome, _model = read(tmp_path, pr, WIDE)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.causes == frozenset()
    assert outcome.unread == ()
    assert outcome.limit_hit is None


def test_the_budget_adds_one_whole_read_of_the_diff_to_the_base():
    scaled = session_for_diff(10 * PAGE + 1, 3)
    assert scaled.max_output_bytes == DEFAULT_SESSION.max_output_bytes + 10 * PAGE + 1
    # Eleven pages hold the bytes, and each file's last page may be short.
    assert scaled.max_calls == DEFAULT_SESSION.max_calls + 11 + 3
    assert scaled.max_test_runs == DEFAULT_SESSION.max_test_runs
    assert scaled.max_mutants == DEFAULT_SESSION.max_mutants


def test_no_diff_leaves_the_base_budget_as_it_is():
    base = SessionLimits(max_calls=7, max_output_bytes=4096)
    assert session_for_diff(0, 0, base=base) == base


@pytest.mark.parametrize(
    "args", [(-1, 1), (1, -1), (1.5, 1), (True, 1), (1, True)]
)  # fmt: skip
def test_a_size_that_is_not_a_count_is_refused(args):
    with pytest.raises(ValueError, match="non-negative integers"):
        session_for_diff(*args)


def test_a_page_of_no_bytes_is_refused():
    with pytest.raises(ValueError, match="at least one byte"):
        session_for_diff(1, 1, page_bytes=0)


# ------------------------------------------------------ the input cap


def test_a_diff_larger_than_the_window_stops_on_the_input_cap(tmp_path):
    """Q26 as it stands. Every earlier page is resent each turn, so a
    diff one and a half windows long is refused before the next request
    is sent, and the attempt ends with nothing: no finalize turn can fit
    a history that is itself over the cap. When history is masked this
    test changes to assert the read finishes."""
    pr = diff_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW)
    assert outcome.attestation is Attestation.UNACKNOWLEDGED
    assert outcome.causes == {Cause.FILES_UNREAD, Cause.INPUT_CAP}
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.limit == "max_input_tokens"
    assert outcome.findings == ()
    assert model.peak_bound > model.input_cap


def test_a_batching_reader_is_refused_on_a_diff_a_serial_reader_finishes(tmp_path):
    """The meter bounds a turn's new bytes at one token each until a
    response reports them, so four pages in one turn are bounded at
    about two and a half times what they cost. On a diff 0.6 of the
    window, a page a turn finishes; four pages a turn is refused."""
    pr = diff_of(NARROW, 0.6)
    serial, _ = read(tmp_path / "serial", pr, NARROW, pages_per_turn=1)
    batched, _ = read(tmp_path / "batched", pr, NARROW, pages_per_turn=4)
    assert serial.attestation is Attestation.ATTESTED
    assert serial.unread == ()
    assert batched.causes == {Cause.FILES_UNREAD, Cause.INPUT_CAP}


# ------------------------------------------------- through the coordinator


def test_the_coordinator_gives_each_lens_the_budget_its_diff_needs(tmp_path):
    """End to end through `review_lens`: the same 1.4 MB diff the fixed
    budget stopped is covered in full, with no session-limit refusal."""
    from .test_coordinator import review

    pr = diff_of(WIDE, 0.6)
    model = WindowedReader(tuple(sorted(pr.changed)), LENS, DIGEST, WIDE)
    result, _model, _sprites = review(
        tmp_path, [], model=model, the_diff=pr.diff, the_trees=pr.trees,
        limits=AgenticLimits(),
    )  # fmt: skip
    assert result.coverage_complete
    assert model.turns > 1
