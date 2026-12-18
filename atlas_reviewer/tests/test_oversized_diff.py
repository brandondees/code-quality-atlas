# SPDX-License-Identifier: MIT
"""What stops a paged read of a large diff (Q26; the parity gate's
requirement 2, "full diff, any size"). The pull request is generated to
a multiple of a window the test names (`oversized.py`), the bridge runs
for real, and the reader is behind the production input-token meter, so
each test records the first limit a read of that size meets.

A diff past the bridge's fixed session budget was stopped by that
budget before any model window: the budget now follows the diff (D1084)
and the same read finishes. A diff larger than the window stopped on the
input cap with the lens's work discarded: read diff pages are now masked
in the conversation once their file is read (D1085), and the same read
finishes -- with masking off it stops as it did. What masking does not
reach is pinned too: the meter prices a turn's new bytes at one token
each, so a reader that batches pages on a narrow window is refused
before any file is whole and nothing is maskable yet.
"""

import json
import re
from dataclasses import replace
from decimal import Decimal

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
    DEFERRED_PAGE_NOTE,
    PAGE_MASK_KEEP_RECENT,
    AgenticLimits,
    AssistantCalls,
    FinalReply,
    LensJob,
    Spend,
    ToolCalls,
    ToolRequest,
    ToolResults,
    UserText,
    _fewest_oldest,
    _ResultRef,
    finding_contract,
    run_attempt,
)
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.quotes import read_sources
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import RunnerStatus

from .agentic import BODY, DIGEST, LENS, final, finding
from .helpers import FakeClock, LocalSprites
from .oversized import BYTES_PER_TOKEN, COST, WindowedReader, oversized_pr

WIDE = 1_000_000
NARROW = 200_000
PAGE = DEFAULT_LIMITS["diff_file"].max_bytes


def diff_of(window: int, share: float):
    """A pull request whose diff is `share` of `window`, in tokens at the
    fixture's density."""
    return oversized_pr(int(window * BYTES_PER_TOKEN * share))


def read(
    tmp_path, pr, window, *, session_limits=None, pages_per_turn=4,
    limits=None, reader=WindowedReader,
):  # fmt: skip
    """One attempt of one lens over `pr` on the owner's default review
    limits; `session_limits=None` is the budget the coordinator derives."""
    limits = AgenticLimits() if limits is None else limits
    model = reader(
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
            job, bridge, model, Spend(limits.resolve()), clock,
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

UNMASKED = AgenticLimits(page_mask_share=0)
NOTE = "[controller note]"


def test_a_diff_larger_than_the_window_is_read_in_full(tmp_path):
    """Q26's open half, closed (D1085). A diff one and a half windows
    long, read a page a turn: every earlier page used to be resent each
    turn until the input cap refused the request. The pages of a file
    whose chain is complete are now replaced in the conversation by a
    controller note, the bound never reaches the cap, and the lens
    attests full coverage from the controller's own read record."""
    pr = diff_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.causes == frozenset()
    assert outcome.unread == ()
    assert outcome.limit_hit is None
    assert model.peak_bound <= model.input_cap
    assert "read diff page(s)" in outcome.page_masks
    assert f"{model.input_cap}-token input room" in outcome.page_masks


def test_with_masking_off_the_same_diff_stops_on_the_input_cap(tmp_path):
    """`page_mask_share` 0 is the conversation that only grows: the same
    read is refused before the request that would pass the cap, and the
    attempt ends with nothing -- no finalize turn fits a history that is
    itself over the cap."""
    pr = diff_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1, limits=UNMASKED)
    assert outcome.attestation is Attestation.UNACKNOWLEDGED
    assert outcome.causes == {Cause.FILES_UNREAD, Cause.INPUT_CAP}
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.limit == "max_input_tokens"
    assert outcome.findings == ()
    assert outcome.page_masks == ""
    assert model.peak_bound > model.input_cap


def test_a_wide_window_reads_a_diff_larger_than_itself_in_batches(tmp_path):
    """The same result on a million-token window, four pages a turn: 3.7
    MB of diff, which the input cap stopped with half the files unread."""
    pr = diff_of(WIDE, 1.5)
    outcome, model = read(tmp_path, pr, WIDE)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.unread == ()
    assert model.peak_bound <= model.input_cap
    assert outcome.page_masks


def test_a_wide_window_is_masked_near_the_pricing_line_not_near_half_of_it(tmp_path):
    """The page mask measures itself against at most `page_mask_tokens`
    of the model's room: on a million-token window a paged conversation
    used to grow to half a million tokens before the first mask, and the
    Haiku endpoint bills a call's every token at five times once its
    prompt passes 100,000. A 200,000-token cap masks at about 100,000
    and the read still finishes; with no cap (the default) the peak is
    the old one."""
    pr = diff_of(WIDE, 1.5)
    capped, capped_model = read(
        tmp_path / "capped",
        pr,
        WIDE,
        limits=AgenticLimits(page_mask_tokens=200_000),
    )
    assert capped.attestation is Attestation.ATTESTED
    assert capped.unread == ()
    uncapped, uncapped_model = read(tmp_path / "uncapped", pr, WIDE)
    assert uncapped.attestation is Attestation.ATTESTED
    assert capped_model.peak_bound < 0.5 * uncapped_model.peak_bound
    assert capped_model.peak_bound <= 250_000
    assert "200000-token mask room (the model's 984000-token input room" in (
        capped.page_masks
    )


def test_a_batching_reader_on_a_narrow_window_is_slowed_not_refused(tmp_path):
    """The meter bounds a turn's new bytes at one token each until a
    response reports them, so four pages in one turn are bounded at about
    two and a half times what they cost, and on a diff one and a half
    windows long the third request was refused with every file still
    mid-chain (D1085's first limit). The controller now answers the
    calls past the room with a note asking for the page next turn
    (D1091): no request passes the cap and the read finishes."""
    pr = diff_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=4)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.unread == ()
    assert model.peak_bound <= model.input_cap
    assert "diff_file call(s) were answered with a note" in outcome.page_masks
    deferred = [
        text
        for request in model.requests
        for message in request.messages
        if isinstance(message, ToolResults)
        for text in message.results
        if text == DEFERRED_PAGE_NOTE
    ]
    assert deferred
    # The note is controller text: nothing from the pull request.
    assert "ledger" not in DEFERRED_PAGE_NOTE


def test_the_first_page_of_a_turn_is_never_deferred(tmp_path):
    """A deferral needs a page already fetched in the same turn. Every
    tool turn the model was served therefore brought at least one page,
    so a lens that asks one page at a time is never slowed, and a
    conversation with no room for even one page stops on the input cap
    as before instead of looping on notes."""
    pr = diff_of(NARROW, 1.5)
    _outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=4)
    turns = [
        message.results
        for message in model.requests[-1].messages
        if isinstance(message, ToolResults)
    ]
    assert turns
    for results in turns:
        assert results[0] != DEFERRED_PAGE_NOTE
    _serial, one = read(tmp_path / "serial", pr, NARROW, pages_per_turn=1)
    assert DEFERRED_PAGE_NOTE not in json.dumps(
        [m.results for m in one.requests[-1].messages if isinstance(m, ToolResults)]
    )


def test_a_page_a_turn_read_longer_than_the_turn_cap_finishes(tmp_path):
    """A turn that brings a new later page of a file's diff is not
    counted against the turn cap (D1091): 3.7 MB a page a turn is 120
    reading turns on a 50-turn cap, 112 of them past a file's first
    page, and before this the attempt stopped at turn 50 with five of
    eight files unread."""
    pr = diff_of(WIDE, 1.5)
    outcome, model = read(tmp_path, pr, WIDE, pages_per_turn=1)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.unread == ()
    assert model.turns > AgenticLimits().resolve().max_turns


def test_only_a_page_the_chain_takes_past_a_files_first_is_left_out_of_the_caps():
    """A file's first page is the reading the caps were set with, so a
    turn that brings only first pages is counted, and a diff whose files
    each fit one page counts as it always did. A later page is left out
    when it is the one the page before it named, once. The same page
    again, or an offset no page named, is counted like any other turn,
    so neither a re-read loop nor a walk over made-up offsets gets past
    the caps."""
    from atlas_reviewer.bridge import BridgeResult, Status
    from atlas_reviewer.lens_loop import _count_read_turn, _Progress

    changed = frozenset({"a.py"})
    spend = Spend(AgenticLimits().resolve())
    p = _Progress(changed=changed)

    def turn(offset, next_offset):
        args = json.dumps({"offset": offset, "path": "a.py"})
        result = BridgeResult(
            "diff_file", args, Status.OK, "x", None, 1, 1, 1,
            next_offset is not None, 0.0, next_offset=next_offset,
        )  # fmt: skip
        p.pages.note(result, changed)
        _count_read_turn(p, spend)
        return p.read_turns, spend.read_calls

    assert turn(0, 100) == (0, 0)
    assert turn(1, 2) == (0, 0)  # an offset no page named
    assert turn(100, 200) == (1, 1)
    assert turn(100, 200) == (1, 1)  # the same page again
    assert turn(200, None) == (2, 2)
    assert turn(300, 400) == (2, 2)  # past the end of a finished file


def test_a_cut_page_that_names_no_later_offset_is_not_a_page_taken():
    """The chain counts a later page only when it moves: a truncated
    result whose next offset is not past its own leaves the chain where
    it was, so repeating it is never a new page."""
    from atlas_reviewer.bridge import BridgeResult, Status
    from atlas_reviewer.lens_loop import _DiffPages

    changed = frozenset({"a.py"})
    pages = _DiffPages()

    def note(offset, next_offset):
        args = json.dumps({"offset": offset, "path": "a.py"})
        pages.note(
            BridgeResult(
                "diff_file",
                args,
                Status.OK,
                "x",
                None,
                1,
                1,
                1,
                True,
                0.0,
                next_offset=next_offset,
            ),
            changed,
        )

    note(0, 100)
    for _ in range(3):
        note(100, 100)
    assert (pages.later_pages, pages.need["a.py"]) == (0, 100)
    note(100, 200)
    assert (pages.later_pages, pages.need["a.py"]) == (1, 200)


def test_the_call_cap_counts_every_call_but_the_diff_reading_ones():
    """`max_calls` refuses on the calls made less the diff-reading ones,
    and its stop says how many were left out; the calls themselves stay
    in the total the review reports."""
    spend = Spend(replace(AgenticLimits().resolve(), max_calls=2))
    assert spend.reserve(Decimal("0.01")) is None
    assert spend.reserve(Decimal("0.01")) is None
    refused = spend.reserve(Decimal("0.01"))
    assert refused is not None and refused.limit == "max_calls"
    spend.exempt_read_call()
    assert spend.reserve(Decimal("0.01")) is None
    assert (spend.calls, spend.counted_calls) == (3, 2)
    refused = spend.reserve(Decimal("0.01"))
    assert refused is not None
    assert "1 diff-reading call(s) not counted" in refused.observed


def test_a_batched_read_the_window_has_room_for_finishes_with_or_without_masking(
    tmp_path,
):
    """On a diff 0.6 of the window, four pages a turn was refused where a
    page a turn finished: the reported baseline kept counting every page
    at its measured cost while the new batch was bounded at a token a
    byte. The diff fits the window, so masking is not what it needs: with
    the calls past the room deferred a turn (D1091) the batched read
    finishes with masking off as well as on."""
    pr = diff_of(NARROW, 0.6)
    masked, _ = read(tmp_path / "masked", pr, NARROW, pages_per_turn=4)
    unmasked, model = read(
        tmp_path / "unmasked", pr, NARROW, pages_per_turn=4, limits=UNMASKED
    )
    for outcome in (masked, unmasked):
        assert outcome.attestation is Attestation.ATTESTED
        assert outcome.unread == ()
    assert model.peak_bound <= model.input_cap
    assert unmasked.page_masks.startswith("1 diff_file call(s) were answered")


# ------------------------------------------------------ what a mask may touch


def _page_history(model):
    """Each served request's diff pages in conversation order, as
    `(path, text as first shown, text in this request)`."""
    first_shown: dict[tuple[int, int], str] = {}
    history = []
    for request in model.requests:
        pages = []
        calls: tuple[ToolRequest, ...] = ()
        for at, message in enumerate(request.messages):
            if isinstance(message, AssistantCalls):
                calls = message.calls
            elif isinstance(message, ToolResults):
                for index, (call, text) in enumerate(
                    zip(calls, message.results, strict=True)
                ):
                    shown = first_shown.setdefault((at, index), text)
                    pages.append((call.args["path"], shown, text))
        history.append(pages)
    return history


@pytest.mark.parametrize("window, pages_per_turn", [(NARROW, 1), (WIDE, 4)])
def test_a_mask_keeps_the_newest_pages_and_every_page_of_a_file_still_open(
    tmp_path, window, pages_per_turn
):
    """The three rules a mask keeps, read off every request the model was
    served: a result is whole the first time it is sent; the newest
    `PAGE_MASK_KEEP_RECENT` pages are always whole; and a page is masked
    only when its file's last page -- the one that was not cut -- was
    already in an earlier request, one the model answered. The request
    that first carries a file's last page still carries the whole file."""
    pr = diff_of(window, 1.5)
    # The window's own room is what this test reads, so the token cap
    # that would narrow a wide window is off here.
    _outcome, model = read(
        tmp_path,
        pr,
        window,
        pages_per_turn=pages_per_turn,
        limits=AgenticLimits(page_mask_tokens=0),
    )
    history = _page_history(model)
    assert any(text.startswith(NOTE) for pages in history for _, _, text in pages)
    seen = 0
    finished: set[str] = set()
    for pages in history:
        for _path, shown, text in pages[seen:]:
            assert text == shown and not text.startswith(NOTE)
        seen = len(pages)
        assert not any(
            text.startswith(NOTE) for _, _, text in pages[-PAGE_MASK_KEEP_RECENT:]
        )
        for path, _shown, text in pages:
            if text.startswith(NOTE):
                assert path in finished
        finished = {
            path for path, shown, _ in pages if "next page at offset" not in shown
        }


def test_the_note_that_replaces_a_page_repeats_nothing_from_the_pull_request(tmp_path):
    """The placeholder is controller text: the page's size and how to get
    it back, never the path or a byte of the diff -- the model's own call
    above it still names the file."""
    pr = diff_of(NARROW, 1.5)
    _outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1)
    notes = {
        text
        for pages in _page_history(model)
        for _, _, text in pages
        if text.startswith(NOTE)
    }
    assert notes
    for note in notes:
        assert "ledger" not in note and "untrusted-data" not in note
        assert "diff_file again with the same path and offset" in note
        assert len(note.encode()) < 400


class _NoBound(WindowedReader):
    """A model that names its input room but no bound for a request."""

    input_tokens_bound = None  # type: ignore[assignment]


def test_a_model_that_names_no_input_bound_is_never_masked(tmp_path):
    pr = diff_of(NARROW, 1.5)
    outcome, _model = read(tmp_path, pr, NARROW, pages_per_turn=1, reader=_NoBound)
    assert outcome.causes == {Cause.FILES_UNREAD, Cause.INPUT_CAP}
    assert outcome.page_masks == ""


def _rereader(times: int):
    class Rereader(WindowedReader):
        """Reads everything, then asks again for the first page of the
        first file `times` times before its final reply."""

        left = times
        rereading = False

        def _note(self, request):
            if not self.rereading:
                return super()._note(request)
            # A second look is not a new chain to follow.
            return not isinstance(request.messages[-1], ToolResults)

        def turn(self, request):
            reply = super().turn(request)
            nudged = len(request.messages) > 1 and not isinstance(
                request.messages[-1], ToolResults
            )
            if isinstance(reply, FinalReply) and self.left and not nudged:
                self.left -= 1
                self.rereading = True
                again = ToolRequest("diff_file", {"path": self.paths[0], "offset": 0})
                return ToolCalls((again,), COST)
            return reply

    return Rereader


def test_one_second_look_at_a_masked_page_is_not_a_duplicate_call(tmp_path):
    """A repeat of a masked page returns text the lens no longer holds.
    The first one is forgiven: with the original read that is three
    identical calls, the duplicate-calls threshold, and no nudge fires --
    and the page comes back whole."""
    pr = diff_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1, reader=_rereader(2))
    assert outcome.attestation is Attestation.ATTESTED
    assert "duplicate-calls" not in outcome.nudges
    last = model.requests[-1].messages[-1]
    assert isinstance(last, ToolResults)
    assert "total_000000 = ledger.settle" in last.results[0]


def test_repeating_a_masked_page_past_its_one_second_look_is_still_a_stall(tmp_path):
    pr = diff_of(NARROW, 1.5)
    outcome, _model = read(tmp_path, pr, NARROW, pages_per_turn=1, reader=_rereader(3))
    assert "duplicate-calls" in outcome.nudges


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


def test_the_draft_and_the_ledger_record_what_was_masked(tmp_path):
    """End to end through `review_lens` on a diff larger than the window:
    the review is covered in full, and the lens's line in the draft says
    how many pages were replaced -- the record a later reader needs to
    know the lens did not hold the whole diff at once."""
    from atlas_reviewer.coordinator import render_draft

    from .test_coordinator import review

    pr = diff_of(NARROW, 1.5)
    model = WindowedReader(
        tuple(sorted(pr.changed)), LENS, DIGEST, NARROW, pages_per_turn=1
    )
    result, _model, _sprites = review(
        tmp_path, [], model=model, the_diff=pr.diff, the_trees=pr.trees,
        limits=AgenticLimits(),
    )  # fmt: skip
    assert result.coverage_complete
    record = result.lenses[0].outcome.page_masks
    assert "read diff page(s)" in record
    assert record in render_draft(result, Redactor())
    stored = (tmp_path / "state" / "attestations.jsonl").read_text()
    assert record in stored


def test_a_repeat_made_before_the_mask_is_not_forgiven_by_it():
    """The credit covers one repeat after the page was masked. A call
    already made twice when its page is masked keeps that duplicate on
    its count, and only the next repeat is the second look."""
    from atlas_reviewer.attestation import ToolUse
    from atlas_reviewer.lens_loop import _max_repeat, _Progress

    key = ("diff_file", '{"path": "a.py"}')
    use = ToolUse(key[0], key[1], "OK")
    p = _Progress(tools=[use, use])
    assert _max_repeat(p) == 2
    p.reread_credit[key] = 2  # masked after two calls
    assert _max_repeat(p) == 2
    p.tools.append(use)  # the one second look
    assert _max_repeat(p) == 2
    p.tools.append(use)
    assert _max_repeat(p) == 3


def test_an_attempt_that_fails_its_calls_after_a_mask_still_records_the_mask(tmp_path):
    """The mask record rides on every way an attempt ends. A model that
    starts failing every call once pages have been masked ends the
    attempt on a model error, and the outcome still says what was
    replaced in the conversation before that."""

    class FailsAfterAMask(WindowedReader):
        def turn(self, request):
            if any(
                isinstance(message, ToolResults)
                and any(text.startswith(NOTE) for text in message.results)
                for message in request.messages
            ):
                raise BoundaryError("OpenRouter HTTP 503")
            return super().turn(request)

    pr = diff_of(NARROW, 1.5)
    outcome, _model = read(
        tmp_path, pr, NARROW, pages_per_turn=1, reader=FailsAfterAMask
    )
    assert Cause.MODEL_ERROR in outcome.causes
    # The page count depends on the system prompt's size; the record is
    # what this pins.
    assert re.match(r"\d+ read diff page\(s\)", outcome.page_masks)


# ------------------------------------------- a file larger than the window


def one_file_of(window: int, share: float):
    return oversized_pr(int(window * BYTES_PER_TOKEN * share), files=1)


def test_a_single_file_larger_than_the_window_is_read_in_full(tmp_path):
    """Q26's single-file case (D1092). One file whose diff is one and a
    half windows: no chain ever completes while its early pages are still
    the oldest, so the finished-files rule frees nothing and the read
    used to stop on the input cap. The last resort masks the older pages
    of the file still being read, and the lens reaches its end."""
    pr = one_file_of(NARROW, 1.5)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.unread == ()
    assert outcome.limit_hit is None
    assert model.peak_bound <= model.input_cap
    assert "reached into a file still being read" in outcome.page_masks


def test_the_same_single_file_stops_on_the_input_cap_with_masking_off(tmp_path):
    pr = one_file_of(NARROW, 1.5)
    outcome, _model = read(tmp_path, pr, NARROW, pages_per_turn=1, limits=UNMASKED)
    assert outcome.causes == {Cause.FILES_UNREAD, Cause.INPUT_CAP}
    assert outcome.page_masks == ""


def test_a_file_still_open_is_masked_only_when_finished_files_cannot_help(tmp_path):
    """Finished files are always masked first: a read whose files each
    fit the window never reaches into an open one."""
    pr = diff_of(NARROW, 1.5)
    outcome, _model = read(tmp_path, pr, NARROW, pages_per_turn=1)
    assert outcome.page_masks
    assert "reached into a file still being read" not in outcome.page_masks


def test_the_newest_pages_of_an_open_file_stay_whole(tmp_path):
    pr = one_file_of(NARROW, 1.5)
    _outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1)
    history = _page_history(model)
    assert any(t.startswith(NOTE) for pages in history for _, _, t in pages)
    for pages in history:
        assert not any(t.startswith(NOTE) for _, _, t in pages[-PAGE_MASK_KEEP_RECENT:])


# ---------------------------- the room check prices the calls still to run


@pytest.mark.parametrize("files, share", [(12, 3), (16, 4), (24, 2), (30, 3)])
def test_a_turn_asking_for_every_file_at_once_is_deferred_not_refused(
    tmp_path, files, share
):
    """D1093. Every changed file asked for in one turn on a 200,000-token
    window. The room check priced the calls not yet run as empty
    results, but each is answered with the deferral note at the least:
    the notes were past the cap and the attempt ended with nothing. The calls still to run are now priced as the note."""
    pr = oversized_pr(int(NARROW * BYTES_PER_TOKEN * share), files=files)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=files)
    assert outcome.attestation is Attestation.ATTESTED
    assert outcome.unread == ()
    assert not outcome.causes
    assert outcome.limit_hit is None
    assert model.peak_bound <= model.input_cap


# ------------------------------------------- the input room's reserve

HELD = "[controller note] This tool result"


class _AlsoReadsHead(WindowedReader):
    """Reads the whole diff, then every changed file at HEAD from four
    starting lines, one `read_file` call a turn, then finalizes with one
    finding quoted from the first file's first line. The HEAD reads are
    not diff pages, so no page mask frees them."""

    starts = (1, 301, 601, 901)

    def turn(self, request):
        reply = super().turn(request)
        if not isinstance(reply, FinalReply):
            return reply
        if len(request.messages) > 1 and isinstance(request.messages[-1], UserText):
            return self._found()
        made = sum(
            call.tool == "read_file"
            for message in request.messages
            if isinstance(message, AssistantCalls)
            for call in message.calls
        )
        plan = [(path, start) for path in self.paths for start in self.starts]
        if made >= len(plan):
            return self._found()
        path, start = plan[made]
        call = ToolRequest("read_file", {"path": path, "start": start})
        return ToolCalls((call,), COST)

    def _found(self):
        return final(
            finding(
                location="ledger/part_000.py:1",
                evidence="total_000000 = ledger.settle(account_000000, amount_000000)",
            )
        )


def _results(request):
    return [
        text
        for message in request.messages
        if isinstance(message, ToolResults)
        for text in message.results
    ]


def test_an_input_cap_stop_keeps_what_the_lens_found(tmp_path):
    """A lens that reads a window of diff and then keeps reading files
    at HEAD passes the input room on results no page mask frees. The
    attempt used to end on the refusal with no reply. Now the oldest
    answered results make room for one finalize turn, the reply is
    judged, and the outcome is partial on the input cap."""
    pr = diff_of(NARROW, 1.0)
    outcome, model = read(tmp_path, pr, NARROW, pages_per_turn=1, reader=_AlsoReadsHead)
    assert outcome.attestation is Attestation.ATTESTED
    (kept,) = outcome.findings
    assert kept.source is not None, kept.problem
    assert kept.finding.location.path == "ledger/part_000.py"
    assert outcome.causes == {Cause.INPUT_CAP}
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.limit == "max_input_tokens"
    assert outcome.nudges == ("input-room",)
    assert "older tool result(s) were replaced" in outcome.page_masks
    assert model.peak_bound <= model.input_cap


def test_the_reserve_takes_only_results_the_lens_was_already_shown(tmp_path):
    """The finalize request carries the newest result whole: it had not
    been in an answered request, so replacing it would drop text the
    lens never saw. The results replaced are the oldest still whole,
    and the nudge is the last message."""
    pr = diff_of(NARROW, 1.0)
    _outcome, model = read(
        tmp_path, pr, NARROW, pages_per_turn=1, reader=_AlsoReadsHead
    )
    last = model.requests[-1]
    assert isinstance(last.messages[-1], UserText)
    assert "max_input_tokens is at its edge" in last.messages[-1].text
    whole = [not text.startswith("[controller") for text in _results(last)]
    assert whole[-1]
    assert whole == sorted(whole)
    held = sum(text.startswith(HELD) for text in _results(last))
    assert 0 < held < len(whole)
    before = _results(model.requests[-2])
    assert not any(text.startswith(HELD) for text in before)


def test_with_masking_off_the_reserve_is_off_too(tmp_path):
    pr = diff_of(NARROW, 0.6)
    outcome, _model = read(
        tmp_path, pr, NARROW, pages_per_turn=1, limits=UNMASKED,
        reader=_AlsoReadsHead,
    )  # fmt: skip
    assert outcome.attestation is Attestation.UNACKNOWLEDGED
    assert Cause.INPUT_CAP in outcome.causes
    assert outcome.findings == ()
    assert outcome.page_masks == ""


class _HeadNoBound(_AlsoReadsHead):
    input_tokens_bound = None  # type: ignore[assignment]


def test_a_model_that_names_no_bound_still_stops_on_the_input_cap(tmp_path):
    pr = diff_of(NARROW, 0.6)
    outcome, _model = read(tmp_path, pr, NARROW, pages_per_turn=1, reader=_HeadNoBound)
    assert outcome.attestation is Attestation.UNACKNOWLEDGED
    assert Cause.INPUT_CAP in outcome.causes
    assert outcome.page_masks == ""


def test_a_read_that_fits_is_never_held_back(tmp_path):
    """The reserve fires only on a request bounded past the room. The
    reads the page mask carries end clean, with no input-room nudge."""
    for n, pr in enumerate((diff_of(NARROW, 1.5), one_file_of(NARROW, 1.5))):
        outcome, _model = read(tmp_path / str(n), pr, NARROW, pages_per_turn=1)
        assert outcome.causes == frozenset()
        assert outcome.nudges == ()
        assert "older tool result(s)" not in outcome.page_masks


def test_the_fewest_oldest_results_are_found_by_halving():
    refs = [_ResultRef(n, 0, 10) for n in range(7)]
    asked = []

    def fits(taken):
        asked.append(len(taken))
        return len(taken) >= 3

    assert _fewest_oldest(refs, fits) == refs[:3]
    assert len(asked) <= 4
    assert _fewest_oldest(refs, lambda taken: False) is None
    assert _fewest_oldest(refs, lambda taken: True) == []


class _ByteModel:
    """Names an input room and bounds a request at its results' bytes."""

    def __init__(self, room):
        self.room = room

    def prefix_room_tokens(self):
        return self.room

    def input_tokens_bound(self, request):
        return sum(
            len(text)
            for message in request.messages
            if isinstance(message, ToolResults)
            for text in message.results
        )


def _three_results(**progress):
    """A conversation of three 1,000-byte results, the first two already
    answered, against a 2,500-token room: one result over."""
    from atlas_reviewer.lens_loop import TurnRequest, _Progress

    call = ToolRequest("read_file", {"path": "a.py"})
    messages = [UserText("review")]
    for letter in "abc":
        messages += [AssistantCalls((call,)), ToolResults((letter * 1000,))]
    p = _Progress(sent_messages=5, **progress)
    return p, messages, _ByteModel(2500), TurnRequest("system", (), ())


def test_with_a_finalize_already_owed_results_are_taken_and_no_nudge_is_added():
    """One reserve an attempt. When a limit has already asked for the
    finalize, the oldest answered result still makes room for that turn,
    the attempt is still marked with the input cap, and no second nudge
    joins the conversation."""
    from atlas_reviewer.lens_loop import _hold_back_for_input

    p, messages, model, frame = _three_results(limit_nudged=True)
    before = len(messages)
    _hold_back_for_input(p, AgenticLimits().resolve(), messages, model, frame)
    assert len(messages) == before
    assert [text.startswith(HELD) for text in _results(frame_of(messages))] == [
        True,
        False,
        False,
    ]
    assert p.held_back_results == 1
    assert p.input_held
    assert Cause.INPUT_CAP in p.causes
    assert "input-room" not in p.nudges
    assert p.reserve_hit is None


def test_with_nothing_owed_the_same_conversation_gets_the_nudge():
    from atlas_reviewer.lens_loop import _hold_back_for_input

    p, messages, model, frame = _three_results()
    _hold_back_for_input(p, AgenticLimits().resolve(), messages, model, frame)
    assert isinstance(messages[-1], UserText)
    assert p.nudges == ["input-room"]
    assert p.limit_nudged
    assert p.reserve_hit is not None
    assert p.reserve_hit.limit == "max_input_tokens"


def test_when_every_answered_result_is_not_enough_nothing_is_changed():
    """The unanswered result alone is past the room: taking the others
    cannot help, so the conversation is left for the input cap's stop."""
    from atlas_reviewer.lens_loop import _hold_back_for_input

    p, messages, model, frame = _three_results()
    model.room = 900
    kept = list(messages)
    _hold_back_for_input(p, AgenticLimits().resolve(), messages, model, frame)
    assert messages == kept
    assert p.held_back_results == 0
    assert not p.input_held
    assert p.causes == set()


def frame_of(messages):
    from atlas_reviewer.lens_loop import TurnRequest

    return TurnRequest("system", tuple(messages), ())
