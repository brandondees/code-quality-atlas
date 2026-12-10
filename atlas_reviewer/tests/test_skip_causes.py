# SPDX-License-Identifier: MIT
"""A lens that did not run names a fixed cause, never its failure's text."""

from __future__ import annotations

from atlas_reviewer import skip_causes
from atlas_reviewer.coordinator import (
    NO_ATTEMPT_REASON,
    SPRITE_QUEUE_REASON,
    LensResult,
    _with_runner_cause,
    not_run_cause,
)
from atlas_reviewer.domain import CleanupStatus, PrEvent, RunnerReport, RunnerStatus
from atlas_reviewer.fakes import FakeSprites
from atlas_reviewer.ports import BoundaryError, StreamTimeoutError
from atlas_reviewer.runner import (
    DeadlineExceededError,
    PolicyNotEnforcedError,
    failure_class,
)
from atlas_reviewer.service_post import post_key, render_comment, shared_skip_cause
from atlas_reviewer.service_run import ReviewReport, _lens_summaries
from atlas_reviewer.service_status import INCOMPLETE, NO_LENS, check_summary
from atlas_reviewer.telemetry import Telemetry, failure_step

from .helpers import FakeClock
from .test_runner_lifecycle import OK_RULES, run

EVENT = PrEvent("example-org/example-app", 7, "a" * 40)
GUEST_TAIL = "OPEN: 1.1.1.1:443 CONNECTED"


def _failed(failure: str, step: str = "") -> RunnerReport:
    return RunnerReport(
        RunnerStatus.FAILED,
        CleanupStatus.DESTROYED_VERIFIED,
        "runner",
        f"the deny-all flip did not hold: {GUEST_TAIL}",
        failure,
        step,
    )


def test_a_runner_failure_is_classed_by_its_type_alone():
    assert failure_class(PolicyNotEnforcedError("x")) == "egress-not-enforced"
    assert failure_class(DeadlineExceededError("x")) == "runner-deadline"
    assert failure_class(StreamTimeoutError("x")) == "exec-timeout"
    assert failure_class(BoundaryError("the deny-all flip")) == "runner-failed"


def test_a_read_back_that_is_not_deny_all_reports_its_class_and_step():
    api = FakeSprites(rules=OK_RULES, policy_read_back={"rules": []})
    report = run(api).report
    assert report.status is RunnerStatus.FAILED
    assert report.failure == "egress-not-enforced"
    assert report.failure_step == "egress / read back"


def test_a_span_names_the_step_it_labelled():
    telemetry = Telemetry(FakeClock())
    error = BoundaryError("boom")

    def fail() -> None:
        raise error

    try:
        telemetry.span("egress", "read back", fail)
    except BoundaryError:
        pass
    assert failure_step(error) == "egress / read back"
    assert failure_step(BoundaryError("never labelled")) == ""


def test_an_egress_failure_replaces_no_attempt_and_keeps_the_guest_text_out():
    bare = LensResult("lens", 1, None, None, reason=NO_ATTEMPT_REASON)
    named = _with_runner_cause(
        bare, _failed("egress-not-enforced", "egress / read back")
    )
    assert named.cause == "egress-not-enforced"
    assert "network lockdown did not hold" in named.reason
    assert "1.1.1.1" not in named.reason
    assert not_run_cause(named) == "egress-not-enforced"


def test_an_unclassed_runner_failure_names_its_step():
    bare = LensResult("lens", 1, None, None, reason=NO_ATTEMPT_REASON)
    named = _with_runner_cause(bare, _failed("runner-failed", "upload / tarball"))
    assert named.reason == (
        "not run: its runner failed at `upload / tarball` before the lens's "
        "first model call"
    )


def test_a_completed_runner_or_a_settled_reason_keeps_its_own_reason():
    bare = LensResult("lens", 1, None, None, reason=NO_ATTEMPT_REASON)
    done = RunnerReport(
        RunnerStatus.COMPLETED, CleanupStatus.DESTROYED_VERIFIED, "runner", "ok"
    )
    assert _with_runner_cause(bare, done) is bare
    assert not_run_cause(bare) == "no-attempt"
    queued = LensResult("lens", 1, None, None, reason=SPRITE_QUEUE_REASON)
    assert _with_runner_cause(queued, _failed("egress-not-enforced")) is queued
    assert not_run_cause(queued) == "sprite-capacity"
    credit = LensResult("lens", 1, None, None, reason="not started: key out of credit")
    assert not_run_cause(credit) == "credit-refused"
    assert not_run_cause(LensResult("lens", 1, None, None, reason="?")) == "other"


def test_dominant_counts_known_labels_only():
    assert skip_causes.dominant([]) == ("", 0, 0)
    assert skip_causes.dominant(["x", "y"]) == ("", 0, 2)
    assert skip_causes.dominant(["deadline", "deadline", "halted"]) == (
        "deadline",
        2,
        3,
    )


def _report(*causes: str, ran: int = 0) -> ReviewReport:
    records: list[dict[str, str | int]] = [
        {"lens": f"ran-{n}", "state": "clean", "attestation": "acknowledged"}
        for n in range(ran)
    ]
    records += [
        {"lens": f"lens-{n}", "state": "not_run", "attempts": 0, "cause": cause}
        for n, cause in enumerate(causes)
    ]
    reason = skip_causes.runner_reason("egress-not-enforced")
    return ReviewReport(
        tuple(f"ran-{n}" for n in range(ran)),
        tuple(f"lens-{n}: {reason}" for n in range(len(causes))),
        "",
        (),
        (),
        (),
        "COMMENT",
        coverage_complete=False,
        lens_summaries=_lens_summaries({"lens_summary": records}),
    )


def test_the_post_names_a_cause_every_skipped_lens_shares():
    report = _report(*["egress-not-enforced"] * 14)
    assert shared_skip_cause(report) == ("egress-not-enforced", 14, 14)
    body = render_comment(report, post_key(EVENT), lambda item: item)
    assert (
        "All 14 lenses that did not run stopped for one cause: "
        "`egress-not-enforced`." in body
    )
    assert "network lockdown did not hold" in body


def test_a_majority_cause_is_named_with_its_share():
    report = _report("deadline", "deadline", "halted", ran=2)
    assert shared_skip_cause(report) == ("deadline", 2, 3)
    body = render_comment(report, post_key(EVENT), lambda item: item)
    assert "2 of 3 lenses that did not run stopped for one cause" in body


def test_no_shared_cause_line_for_one_lens_or_an_even_split():
    for report in (
        _report("deadline"),
        _report("deadline", "deadline", "halted", "halted"),
        _report(ran=3),
    ):
        assert shared_skip_cause(report)[0] == ""
        body = render_comment(report, post_key(EVENT), lambda item: item)
        assert "stopped for one cause" not in body


def test_the_check_summary_names_only_a_known_cause():
    no_lens = check_summary(EVENT, NO_LENS, "egress-not-enforced")
    assert no_lens.endswith(
        "Most lenses that did not run stopped for one cause: `egress-not-enforced`."
    )
    assert "stopped for one cause" not in check_summary(EVENT, INCOMPLETE, "")
    assert "PR text" not in check_summary(EVENT, INCOMPLETE, "PR text")


def test_the_lens_summary_parse_keeps_the_cause():
    (record,) = _lens_summaries(
        {"lens_summary": [{"lens": "a", "state": "not_run", "cause": "deadline"}]}
    )
    assert record["cause"] == "deadline"


def test_a_refusal_before_any_runner_never_says_a_runner_failed():
    for failure in ("source-refused", "tool-limits-refused"):
        reason = skip_causes.runner_reason(failure, "upload / size check")
        assert "before a runner was created" in reason
        assert "its runner failed" not in reason
