# SPDX-License-Identifier: MIT
"""Fixed cause labels for a lens that did not run (D1213).

A lens that never reached its first model call used to render only
"no attempt was recorded" (issue #926 kept the runner's own error text
out of the post, since it can quote URLs and runner output). That kept
the post safe but left the cause in the trace and stderr alone: on #1093
every lens was refused for two days because the runner's deny-all egress
check failed, and nothing an operator reads first said so.

This module is the closed vocabulary that closes that gap without
reopening #926: each label and each sentence is controller text, chosen
from the exception's type or the controller's own reason constant, never
from the failure's message. The labels go to the lens-summary records
and the check run; the sentences replace the bare "no attempt was
recorded" in the draft and the post.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

# Runner failures, classified by exception type (`runner.failure_class`).
EGRESS_NOT_ENFORCED = "egress-not-enforced"
RUNNER_DEADLINE = "runner-deadline"
EXEC_TIMEOUT = "exec-timeout"
RUNNER_FAILED = "runner-failed"
# The source tree refused before any runner was created (archive limits).
SOURCE_REFUSED = "source-refused"
# The run's tool limits refused before any runner was created.
TOOL_LIMITS_REFUSED = "tool-limits-refused"
# A runner that completed but left no attempt, or no runner report at all.
NO_ATTEMPT = "no-attempt"
# The coordinator's own fixed NOT RUN reasons.
HALTED = "halted"
DEADLINE = "deadline"
NO_LENS_BODY = "no-lens-body"
SANDBOX_REFUSED = "sandbox-refused"
SPRITE_CAPACITY = "sprite-capacity"
CREDIT_REFUSED = "credit-refused"
OTHER = "other"

CAUSES = frozenset(
    {
        EGRESS_NOT_ENFORCED,
        RUNNER_DEADLINE,
        EXEC_TIMEOUT,
        RUNNER_FAILED,
        SOURCE_REFUSED,
        TOOL_LIMITS_REFUSED,
        NO_ATTEMPT,
        HALTED,
        DEADLINE,
        NO_LENS_BODY,
        SANDBOX_REFUSED,
        SPRITE_CAPACITY,
        CREDIT_REFUSED,
        OTHER,
    }
)

_RUNNER_REASONS = {
    EGRESS_NOT_ENFORCED: (
        "not run: its runner's network lockdown did not hold (deny-all "
        "egress was not enforced), so the lens was refused before its "
        "first model call"
    ),
    RUNNER_DEADLINE: (
        "not run: its runner reached the review deadline before the lens's "
        "first model call"
    ),
    EXEC_TIMEOUT: (
        "not run: a runner command stopped answering before the lens's first model call"
    ),
    SOURCE_REFUSED: (
        "not run: the pull request's source tree was refused before a "
        "runner was created (unreadable, or over the archive limits)"
    ),
    TOOL_LIMITS_REFUSED: (
        "not run: the run's tool limits were refused before a runner was created"
    ),
}


def runner_reason(failure: str, step: str = "") -> str:
    """The fixed NOT RUN reason for a lens whose runner failed before its
    first model call. `step` is the failing span's controller label
    (`phase / step`), named only for a failure with no reason of its own;
    an unknown failure label gets the generic sentence."""
    known = _RUNNER_REASONS.get(failure)
    if known:
        return known
    if step:
        return (
            f"not run: its runner failed at `{step}` before the lens's first model call"
        )
    return "not run: its runner failed before the lens's first model call"


def dominant(causes: Iterable[str]) -> tuple[str, int, int]:
    """The most common known cause among `causes`, how many lenses share
    it, and how many there are in all. Empty label when there are none.
    Unknown labels count toward the total and never win."""
    listed = [c for c in causes if c]
    known = Counter(c for c in listed if c in CAUSES)
    if not known:
        return "", 0, len(listed)
    cause, count = max(known.items(), key=lambda item: (item[1], item[0]))
    return cause, count, len(listed)
