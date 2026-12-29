# SPDX-License-Identifier: MIT
"""The per-tenant daily spend bounds (config slice S9, D81): the
append-only per-repo-per-day ledger, its percent-encoded file names, the
UTC reset, the stricter-of-the-two refusal, and the named, bounded
check-then-act race. Offline: temp files only."""

import errno
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import budget as budget_module
from atlas_reviewer.budget import (
    BUDGET_REACHED,
    CAP_REACHED,
    DEFAULT_REPO_DAILY_BUDGET_USD,
    ENV_REPO_DAILY_BUDGET_USD,
    LEDGER_UNREADABLE,
    SKIP_BUDGET_REASON,
    STORE_UNAVAILABLE,
    DailySpend,
    known_bill_usd,
    no_installation_cap,
    repo_daily_budget_usd,
    skip_reason,
    spend_file,
    spend_segment,
)

DAY = date(2026, 11, 19)


def _spend(tmp_path, *, budget=Decimal("100.00"), cap=no_installation_cap, today=None):
    return DailySpend(
        tmp_path,
        budget,
        cap_for=cap,
        today=(lambda: DAY) if today is None else today,
    )


# --------------------------------------------------------- the file names


def test_a_segment_escapes_every_byte_outside_letters_and_digits():
    assert spend_segment("brandondees") == "brandondees"
    assert spend_segment("a-b") == "a%2Db"
    assert spend_segment("a/b") == "a%2Fb"
    assert spend_segment("a%b") == "a%25b"
    assert spend_segment("a b") == "a%20b"
    assert spend_segment("café") == "caf%C3%A9"
    assert spend_segment("") == ""


def test_two_distinct_owner_repo_pairs_never_share_a_spend_file(tmp_path):
    """The done-when, pinned at the file level: the joining `-` is
    unambiguous because a literal `-` inside a segment always reads
    `%2D`, so `a-b/c` and `a/b-c` name different files."""
    first = spend_file(tmp_path, "a-b/c", DAY)
    second = spend_file(tmp_path, "a/b-c", DAY)
    assert first != second
    assert first.name == "a%2Db-c-2026-11-19.jsonl"
    assert second.name == "a-b%2Dc-2026-11-19.jsonl"
    # And the encoding is injective: no two names collide.
    assert spend_segment("a%2Db-c") != spend_segment("a-b%2Fc")


def test_the_spend_file_lives_under_the_state_roots_spend_directory(tmp_path):
    path = spend_file(tmp_path, "o/r", DAY)
    assert path == tmp_path / "spend" / "o-r-2026-11-19.jsonl"


# ------------------------------------------------------------- the ledger


def test_no_file_reads_as_zero_and_no_gap(tmp_path):
    assert _spend(tmp_path).committed("o/r") == (Decimal(0), "")


def test_a_recorded_review_is_the_days_committed_total(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("0.0100"), 2, at=_at(1))
    spend.record("o/r", Decimal("1.2300"), 5, at=_at(2))
    total, gap = spend.committed("o/r")
    assert total == Decimal("1.2400")
    assert gap == ""


def _at(minute: int) -> datetime:
    return datetime(2026, 11, 19, 0, minute, tzinfo=UTC)


def test_the_total_survives_a_restart(tmp_path):
    """A fresh ledger instance over the same state root reads the total
    the previous process appended -- the total is the file, not memory."""
    _spend(tmp_path).record("o/r", Decimal("2.5000"), 4)
    total, gap = _spend(tmp_path).committed("o/r")
    assert total == Decimal("2.5000")
    assert gap == ""


def test_the_total_resets_at_the_utc_boundary(tmp_path):
    """The date in the file name makes the reset structural: a new UTC day
    is a new file, and the old day's total does not carry over."""
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("99.0000"), 1)
    next_day = DailySpend(tmp_path, Decimal("100.00"), today=lambda: date(2026, 11, 20))
    assert next_day.committed("o/r") == (Decimal(0), "")
    # The old day's file still holds its own total.
    assert spend.committed("o/r") == (Decimal("99.0000"), "")


def test_two_repos_never_share_a_total(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("1.0000"), 1)
    spend.record("a/b", Decimal("50.0000"), 1)
    assert spend.committed("o/r") == (Decimal("1.0000"), "")
    assert spend.committed("a/b") == (Decimal("50.0000"), "")


def test_an_unreadable_record_makes_the_total_unknown_and_the_gap_names_it(tmp_path):
    """A spend file this service cannot parse must never open the budget:
    the total reads unknown and the caller refuses, with the gap that
    says so."""
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.write_text('{"committed_usd": "1.00"}\nnot json at all\n', encoding="utf-8")
    total, gap = _spend(tmp_path).committed("o/r")
    assert total is None
    assert "unreadable record" in gap
    assert "line 2" in gap


def test_a_negative_or_non_numeric_amount_is_an_unreadable_record(tmp_path):
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.write_text(
        '{"committed_usd": "-1.00"}\n{"committed_usd": 5}\n', encoding="utf-8"
    )
    total, gap = _spend(tmp_path).committed("o/r")
    assert total is None
    assert "line 1" in gap


def test_an_unreadable_spend_file_is_a_gap(tmp_path):
    """A file the OS will not read (here: a directory where the file
    should be) is an unknown total, not a zero."""
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.mkdir()
    total, gap = _spend(tmp_path).committed("o/r")
    assert total is None
    assert "could not be read" in gap


def test_a_record_cannot_be_negative(tmp_path):
    with pytest.raises(ValueError):
        _spend(tmp_path).record("o/r", Decimal("-0.01"), 1)


def test_a_negative_call_count_writes_nothing(tmp_path):
    """A negative call count is refused before the append, on both
    record paths. Kills checking only the amount."""
    spend = _spend(tmp_path)
    with pytest.raises(ValueError, match="call count"):
        spend.record("o/r", Decimal(1), -3)
    with pytest.raises(ValueError, match="call count"):
        spend.record_once("o/r", Decimal(1), -3, "attempt")
    assert spend.committed("o/r") == (Decimal(0), "")


def test_a_non_utf8_ledger_is_unreadable(tmp_path):
    """Bytes that are not UTF-8 are an unreadable ledger, for the day's
    total and for the per-source grouping. Kills catching only OSError."""
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe")
    spend = _spend(tmp_path)
    total, gap = spend.committed("o/r")
    assert total is None
    assert "could not be read" in gap
    groups, source_gap = spend.by_source("o/r")
    assert groups is None
    assert "could not be read" in source_gap


# ------------------------------------------------------- the daily budget


def test_the_budget_defaults_to_the_decided_hundred_dollars():
    assert repo_daily_budget_usd({}) == Decimal("100.00")
    assert DEFAULT_REPO_DAILY_BUDGET_USD == Decimal("100.00")


def test_the_budget_reads_the_operator_variable():
    assert repo_daily_budget_usd({ENV_REPO_DAILY_BUDGET_USD: "40"}) == Decimal(40)


def test_an_empty_budget_variable_reads_as_unset():
    assert repo_daily_budget_usd({ENV_REPO_DAILY_BUDGET_USD: ""}) == Decimal("100.00")


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "Infinity"])
def test_an_unusable_budget_value_is_refused_naming_the_variable(raw):
    with pytest.raises(ValueError, match=ENV_REPO_DAILY_BUDGET_USD):
        repo_daily_budget_usd({ENV_REPO_DAILY_BUDGET_USD: raw})


def test_a_ledger_refuses_a_non_positive_budget():
    with pytest.raises(ValueError):
        DailySpend(Path("."), Decimal(0))


# --------------------------------------------------------- the refusals


def test_under_the_budget_no_refusal_names(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("99.9900"), 1)
    assert spend.refusal("o/r", "") == ("", "")


def test_a_repo_that_has_spent_its_budget_is_refused_with_the_plain_record(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("100.0000"), 1)
    message, gap = spend.refusal("o/r", "")
    assert message == BUDGET_REACHED == "skipped: daily budget reached"
    assert gap == ""


def test_a_repo_over_its_budget_is_refused_the_same_way(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("125.0000"), 2)
    assert spend.refusal("o/r", "") == (BUDGET_REACHED, "")


def test_another_repo_is_not_refused_by_one_repos_spending(tmp_path):
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("125.0000"), 2)
    assert spend.refusal("a/b", "") == ("", "")


def test_the_total_is_compared_against_the_ledgers_own_budget(tmp_path):
    spend = _spend(tmp_path, budget=Decimal("10.00"))
    spend.record("o/r", Decimal("10.0000"), 1)
    assert spend.refusal("o/r", "") == (BUDGET_REACHED, "")


# -------------------------------------------- the installation's daily cap


def _cap(caps: dict[str, Decimal]):
    return caps.get


def test_an_unset_cap_means_none_applies(tmp_path):
    """When no cap is set, none applies: the per-repo daily budget
    remains the bound (D81's 5:13 PM CT answer, the stated default)."""
    spend = _spend(tmp_path, cap=_cap({}))
    spend.record("o/r", Decimal("99.0000"), 1)
    assert spend.refusal("o/r", "1234") == ("", "")


def test_an_installation_over_its_cap_is_refused_the_cap_way(tmp_path):
    spend = _spend(tmp_path, cap=_cap({"1234": Decimal("50.00")}))
    spend.record("o/r", Decimal("50.0000"), 1)
    message, gap = spend.refusal("o/r", "1234")
    assert message == CAP_REACHED == "skipped: installation daily cap reached"
    assert gap == ""


def test_an_installation_without_a_cap_is_not_refused_by_one_that_has_one(tmp_path):
    spend = _spend(tmp_path, cap=_cap({"1234": Decimal("50.00")}))
    spend.record("o/r", Decimal("50.0000"), 1)
    assert spend.refusal("o/r", "5678") == ("", "")


def test_the_stricter_of_cap_and_budget_governs_each_check(tmp_path):
    """A cap below the budget binds first; a cap above it never binds
    before the budget does."""
    tight = _spend(tmp_path, cap=_cap({"1234": Decimal("10.00")}))
    tight.record("o/r", Decimal("10.0000"), 1)
    assert tight.refusal("o/r", "1234") == (CAP_REACHED, "")
    loose = _spend(tmp_path / "loose", cap=_cap({"1234": Decimal("500.00")}))
    loose.record("o/r", Decimal("100.0000"), 1)
    assert loose.refusal("o/r", "1234") == (BUDGET_REACHED, "")


def _for_installation(tmp_path, installation, *, cap="5.00", budget="100.00"):
    return DailySpend(
        tmp_path,
        Decimal(budget),
        cap_for=lambda _installation: Decimal(cap),
        today=lambda: DAY,
        installation=installation,
    )


def test_the_cap_holds_the_installations_repos_together(tmp_path):
    """Issue #1380: the cap read one repo's total, so three repos could
    each spend a $5 cap in a day."""
    spend = _for_installation(tmp_path, "42")
    spend.record("org/a", Decimal("3.00"), 1)
    assert spend.refusal("org/b", "42") == ("", "")
    assert spend.record_once("org/b", Decimal("2.00"), 1, "k") == (True, "")
    for repo in ("org/a", "org/b", "org/c"):
        assert spend.refusal(repo, "42") == (CAP_REACHED, "")


def test_the_daily_budget_still_counts_one_repo_only(tmp_path):
    spend = _for_installation(tmp_path, "42", cap="500.00", budget="10.00")
    spend.record("org/a", Decimal("10.00"), 1)
    assert spend.refusal("org/a", "42") == (BUDGET_REACHED, "")
    assert spend.refusal("org/b", "42") == ("", "")


def test_the_cap_leaves_out_another_installation_and_another_day(tmp_path):
    _for_installation(tmp_path, "7").record("other/repo", Decimal("5.00"), 1)
    yesterday = DailySpend(
        tmp_path, today=lambda: date(2026, 11, 18), installation="42"
    )
    yesterday.record("org/a", Decimal("5.00"), 1)
    spend = _for_installation(tmp_path, "42")
    assert spend.refusal("org/a", "42") == ("", "")
    assert spend.refusal("other/repo", "7") == (CAP_REACHED, "")


def test_a_line_that_names_no_installation_counts_against_the_cap(tmp_path):
    """Lines written before the field existed stay valid, and count: the
    change can only make the cap refuse earlier."""
    old = DailySpend(tmp_path, today=lambda: DAY)
    old.record("org/a", Decimal("3.00"), 1)
    assert "installation" not in old.file("org/a").read_text(encoding="utf-8")
    spend = _for_installation(tmp_path, "42")
    spend.record("org/b", Decimal("2.00"), 1)
    assert '"installation": "42"' in spend.file("org/b").read_text(encoding="utf-8")
    assert spend.refusal("org/c", "42") == (CAP_REACHED, "")
    assert spend.committed("org/a") == (Decimal("3.00"), "")


def test_another_repos_unreadable_file_holds_the_cap_and_not_the_budget(tmp_path):
    spend = _for_installation(tmp_path, "42")
    spend.record("org/a", Decimal("1.00"), 1)
    damaged = spend_file(tmp_path, "org/b", DAY)
    damaged.write_text("garbage\n", encoding="utf-8")
    message, gap = spend.refusal("org/a", "42")
    assert message == LEDGER_UNREADABLE
    assert damaged.name in gap and "unreadable record" in gap
    # No cap: only the repo's own file matters.
    uncapped = _spend(tmp_path)
    assert uncapped.refusal("org/a", "42") == ("", "")
    assert uncapped.refusal("org/b", "42")[0] == LEDGER_UNREADABLE


def test_an_unknown_total_refuses_and_carries_the_gap(tmp_path):
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.write_text("garbage\n", encoding="utf-8")
    message, gap = _spend(tmp_path).refusal("o/r", "")
    assert message == LEDGER_UNREADABLE == "skipped: spend ledger unreadable"
    assert skip_reason(message) == "spend-ledger"
    assert "unreadable record" in gap


def _failing_write(monkeypatch, *, kept: int = 20):
    """`os.write` as a full disk leaves it: the first bytes land, the rest
    raises. Returns the undo."""
    real = os.write
    calls: list[int] = []

    def write(fd, data):
        calls.append(fd)
        if len(calls) % 2:
            return real(fd, bytes(data)[:kept])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("atlas_reviewer.budget.os.write", write)
    return lambda: monkeypatch.setattr("atlas_reviewer.budget.os.write", real)


def test_a_failed_append_leaves_the_file_as_it_was(tmp_path, monkeypatch):
    """Issue #1381: the first bytes of a line the disk could not hold took
    the next review's line with them, and the repo was refused all day."""
    spend = _spend(tmp_path)
    undo = _failing_write(monkeypatch)
    with pytest.raises(OSError, match="No space left"):
        spend.record("o/r", Decimal("1.0000"), 1)
    undo()
    assert spend.file("o/r").read_bytes() == b""
    spend.record("o/r", Decimal("2.0000"), 1)
    assert spend.committed("o/r") == (Decimal("2.0000"), "")
    assert spend.refusal("o/r", "42") == ("", "")
    assert len(spend.file("o/r").read_text(encoding="utf-8").splitlines()) == 1


def test_a_bill_the_disk_could_not_take_still_holds_the_bounds(tmp_path, monkeypatch):
    """A volume that stays full must not leave the budget open: the file
    reads whole and says less than was spent."""
    spend = _spend(tmp_path, cap=_cap({"42": Decimal("90.00")}))
    undo = _failing_write(monkeypatch)
    for _ in range(3):
        assert spend.refusal("o/r", "42") == ("", "")
        with pytest.raises(OSError):
            spend.record("o/r", Decimal("30.0000"), 1)
    assert spend.refusal("o/r", "42") == (CAP_REACHED, "")
    with pytest.raises(OSError):
        spend.record("o/r", Decimal("30.0000"), 1)
    undo()
    assert spend.refusal("o/r", "42") == (BUDGET_REACHED, "")
    # The bill is that repository's, and that day's.
    assert spend.refusal("a/b", "") == ("", "")


def test_bills_the_disk_could_not_take_hold_the_cap_over_every_repo(
    tmp_path, monkeypatch
):
    spend = _for_installation(tmp_path, "42", cap="5.00")
    _failing_write(monkeypatch)
    for repo in ("org/a", "org/b"):
        with pytest.raises(OSError):
            spend.record(repo, Decimal("3.00"), 1)
    assert spend.refusal("org/c", "42") == (CAP_REACHED, "")
    # Another installation's cap is not held by them.
    assert spend.refusal("org/c", "43") == ("", "")


def test_a_once_only_bill_is_not_held_and_written_both(tmp_path, monkeypatch):
    spend = _spend(tmp_path)
    undo = _failing_write(monkeypatch)
    for _ in range(2):
        with pytest.raises(OSError):
            spend.record_once("o/r", Decimal("60.0000"), 1, "attempt")
    assert spend.refusal("o/r", "") == ("", "")
    undo()
    assert spend.record_once("o/r", Decimal("60.0000"), 1, "attempt") == (True, "")
    assert spend.refusal("o/r", "") == ("", "")
    assert spend.committed("o/r") == (Decimal("60.0000"), "")


def test_a_retry_that_knows_less_does_not_lower_a_held_bill(tmp_path, monkeypatch):
    """The review's final bill could not be written. A recovery then settles
    the same attempt from its last progress record, which is smaller."""
    spend = _spend(tmp_path)
    undo = _failing_write(monkeypatch)
    for usd in ("100.0000", "40.0000"):
        with pytest.raises(OSError):
            spend.record_once("o/r", Decimal(usd), 1, "attempt")
        assert spend.refusal("o/r", "") == (BUDGET_REACHED, "")
    undo()
    assert spend.record_once("o/r", Decimal("40.0000"), 1, "attempt") == (True, "")
    assert spend.committed("o/r") == (Decimal("100.0000"), "")


def test_a_bill_whose_write_failed_when_whole_is_counted_once_after_a_retry(
    tmp_path, monkeypatch
):
    spend = _spend(tmp_path)
    real = budget_module._append_line

    def append(path, line):
        real(path, line)
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(budget_module, "_append_line", append)
    with pytest.raises(OSError):
        spend.record_once("o/r", Decimal("60.0000"), 1, "attempt")
    assert spend.record_once("o/r", Decimal("60.0000"), 1, "attempt") == (False, "")
    assert spend.refusal("o/r", "") == ("", "")


class _Meanwhile:
    """Runs `work` on a second thread from inside the first one's call. The
    first goes on once the second is done or is waiting for the ledger's
    lock, so the interleaving is the same on every run."""

    def __init__(self, spend, work):
        self._lock = threading.RLock()
        self._first = threading.get_ident()
        self._settled = threading.Event()
        self._pool = ThreadPoolExecutor(1)
        self._work = work
        self._running = None
        object.__setattr__(spend, "_ledger_lock", self)

    def __enter__(self):
        if self.on_second_thread():
            self._settled.set()
        return self._lock.__enter__()

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)

    def on_second_thread(self):
        return threading.get_ident() != self._first

    def start(self):
        if self.on_second_thread() or self._running is not None:
            return
        self._running = self._pool.submit(self._work)
        self._running.add_done_callback(lambda _: self._settled.set())
        assert self._settled.wait(timeout=30)

    def result(self):
        assert self._running is not None, "the second thread never started"
        with self._pool:
            return self._running.result(timeout=30)


def test_two_workers_settling_one_attempt_write_it_once(tmp_path, monkeypatch):
    spend = _spend(tmp_path)

    def settle():
        return spend.record_once("o/r", Decimal("60.0000"), 1, "attempt")

    other = _Meanwhile(spend, settle)
    real = DailySpend._has_key

    def has_key(self, repo, key):
        found = real(self, repo, key)
        other.start()
        return found

    monkeypatch.setattr(DailySpend, "_has_key", has_key)
    assert settle() == (True, "")
    assert other.result() == (False, "")
    assert spend.committed("o/r") == (Decimal("60.0000"), "")


def test_a_bill_settled_while_another_append_is_undone_is_not_lost(
    tmp_path, monkeypatch
):
    """The part-written line read as an unreadable ledger, and the bill was
    neither written nor held."""
    spend = _spend(tmp_path)

    def settle():
        return spend.record_once("o/r", Decimal("60.0000"), 1, "second")

    other = _Meanwhile(spend, settle)
    real = os.write

    def write(fd, data):
        if other.on_second_thread():
            return real(fd, data)
        if os.fstat(fd).st_size:
            other.start()
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(fd, bytes(data)[:20])

    monkeypatch.setattr("atlas_reviewer.budget.os.write", write)
    with pytest.raises(OSError, match="No space left"):
        spend.record_once("o/r", Decimal("50.0000"), 1, "first")
    assert other.result() == (True, "")
    assert spend.committed("o/r") == (Decimal("60.0000"), "")
    assert spend.refusal("o/r", "") == (BUDGET_REACHED, "")


# The two bounds a held bill counts against, $100 either way.
_BOUNDS = pytest.mark.parametrize(
    ("budget", "cap", "read", "reached"),
    [
        ("100.00", None, "committed", BUDGET_REACHED),
        ("900.00", "100.00", "installation_committed", CAP_REACHED),
    ],
)


def _holding(tmp_path, monkeypatch, usd, budget, cap, today=lambda: DAY):
    """A ledger that holds one bill the disk now has room for, and the retry
    that writes it."""
    spend = DailySpend(
        tmp_path,
        Decimal(budget),
        cap_for=_cap({"42": Decimal(cap)} if cap else {}),
        today=today,
        installation="42",
    )

    def retry():
        return spend.record_once("o/r", Decimal(usd), 1, "attempt")

    undo = _failing_write(monkeypatch)
    with pytest.raises(OSError):
        retry()
    undo()
    return spend, retry


@_BOUNDS
def test_a_bill_on_its_way_to_the_file_is_not_counted_twice(
    tmp_path, monkeypatch, budget, cap, read, reached
):
    spend, retry = _holding(tmp_path, monkeypatch, "60.0000", budget, cap)
    admission = _Meanwhile(spend, lambda: spend.refusal("o/r", "42"))
    real = budget_module._append_line

    def append(path, line):
        real(path, line)
        admission.start()

    monkeypatch.setattr(budget_module, "_append_line", append)
    assert retry() == (True, "")
    assert admission.result() == ("", "")


@_BOUNDS
def test_a_bill_on_its_way_to_the_file_is_not_missed(
    tmp_path, monkeypatch, budget, cap, read, reached
):
    spend, retry = _holding(tmp_path, monkeypatch, "100.0000", budget, cap)
    settling = _Meanwhile(spend, retry)
    real = getattr(DailySpend, read)

    def total(self, name, **of):
        found = real(self, name, **of)
        settling.start()
        return found

    monkeypatch.setattr(DailySpend, read, total)
    assert spend.refusal("o/r", "42") == (reached, "")
    assert settling.result() == (True, "")
    assert spend.committed("o/r") == (Decimal("100.0000"), "")


@_BOUNDS
def test_midnight_during_a_check_does_not_mix_two_days(
    tmp_path, monkeypatch, budget, cap, read, reached
):
    """One bill is on the disk and one is held. A check that read the two for
    different days would miss a part."""
    days = [DAY]
    spend, _ = _holding(
        tmp_path,
        monkeypatch,
        "60.0000",
        budget,
        cap,
        today=lambda: days.pop(0) if len(days) > 1 else days[0],
    )
    spend.record("o/r", Decimal("40.0000"), 1)
    days[:] = [DAY, *[date(2026, 11, 20)] * 2]
    if read == "committed":
        assert spend._spent("o/r") == (Decimal("100.0000"), "")
    else:
        assert spend._installation_spent("42") == (Decimal("100.0000"), "")


def test_a_torn_last_line_does_not_take_the_next_one_with_it(tmp_path):
    """A crash part-way through a line: the day stays refused, since what
    that line said is unknown, and the lines after it stay readable."""
    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("1.0000"), 1)
    with spend.file("o/r").open("ab") as handle:
        handle.write(b'{"recorded_at": "202')
    spend.record("o/r", Decimal("2.0000"), 1)
    lines = spend.file("o/r").read_text(encoding="utf-8").splitlines()
    assert lines[1] == '{"recorded_at": "202'
    assert json.loads(lines[2])["committed_usd"] == "2.0000"
    message, gap = spend.refusal("o/r", "")
    assert message == LEDGER_UNREADABLE and "line 2" in gap


# ------------------------------------- the named, bounded check-then-act race


def test_concurrent_admissions_overcommit_by_at_most_in_flight_times_the_max(
    tmp_path,
):
    """The race is accepted, not locked (D81): N admissions that each read
    the total before any of them commits all pass, and the reviews they
    started can push the day's total past the budget by at most the
    in-flight reviews times each one's per-review ceiling -- at the
    decided values, 32 in-flight reviews x the $25 operator max = $800
    past the $100 budget. The next admission after the spend is committed
    is the one refused."""
    spend = _spend(tmp_path)
    admissions = 32
    operator_max = Decimal("25.00")
    # The day is already nearly spent when the burst lands: $99.99
    # committed, one cent under the budget.
    spend.record("o/r", Decimal("99.9900"), 4)
    # Every concurrent admission reads that same uncommitted total and
    # passes; none of them records before the others read.
    for _ in range(admissions):
        assert spend.refusal("o/r", "") == ("", "")
    # Each in-flight review then settles at its per-review worst case.
    for _ in range(admissions):
        spend.record("o/r", operator_max, 1)
    total, gap = spend.committed("o/r")
    assert gap == ""
    # The committed total is at most budget + in-flight x max -- at the
    # decided values $100 + 32 x $25 = $900, i.e. at most $800 past the
    # budget -- and never more, whatever the deliveries' timing.
    assert total == Decimal("899.9900")
    assert total <= Decimal("100.00") + admissions * operator_max
    # The refusal applies to the next admission after the total is
    # committed.
    assert spend.refusal("o/r", "") == (BUDGET_REACHED, "")


def test_the_same_bound_holds_past_an_installations_cap(tmp_path):
    """With the cap the stricter bound ($100 against a $500 budget), the
    same race bound holds past the cap: 32 in-flight reviews x the $25
    operator max, and the next admission after the spend is committed is
    the one refused, by the cap."""
    spend = _spend(
        tmp_path, budget=Decimal("900.00"), cap=_cap({"1234": Decimal("100.00")})
    )
    admissions = 32
    operator_max = Decimal("25.00")
    # The cap is already nearly spent when the burst lands.
    spend.record("o/r", Decimal("99.9900"), 4)
    for _ in range(admissions):
        assert spend.refusal("o/r", "1234") == ("", "")
    for _ in range(admissions):
        spend.record("o/r", operator_max, 1)
    total, gap = spend.committed("o/r")
    assert gap == ""
    assert total <= Decimal("100.00") + admissions * operator_max
    assert spend.refusal("o/r", "1234") == (CAP_REACHED, "")


def test_the_fixed_reason_label_is_the_skips_one():
    assert SKIP_BUDGET_REASON == "daily-budget"


def test_a_cap_provider_that_cannot_read_the_store_refuses_fail_closed(tmp_path):
    """The S10 store-backed cap provider raises `InstallationStoreError`
    when it cannot read the record; the refusal is its own fixed text
    with the store's reason as the gap -- an unreadable store is an
    unknown cap, and an unknown cap never opens the budget."""
    from atlas_reviewer.installation_store import InstallationStoreError

    def broken(_installation):
        raise InstallationStoreError(
            "the installation record did not decrypt under the store key"
        )

    spend = _spend(tmp_path, cap=broken)
    message, gap = spend.refusal("o/r", "1234")
    assert message == STORE_UNAVAILABLE
    assert "did not decrypt" in gap
    assert skip_reason(message) == "installation-store"
    assert no_installation_cap("anything") is None


# ------------------------------------------------- the once-only record (M1)


def test_record_once_appends_once_per_key(tmp_path):
    spend = _spend(tmp_path)
    assert spend.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (True, "")
    assert spend.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (False, "")
    # A different attempt's key is a different spend and is recorded.
    assert spend.record_once("o/r", Decimal("2.00"), 1, "attempt-2") == (True, "")
    total, gap = spend.committed("o/r")
    assert total == Decimal("3.00")
    assert gap == ""


def test_record_once_knows_a_key_from_an_earlier_day(tmp_path):
    """A settle before midnight and a recovery after it are one bill; a
    repository whose name starts the same has its own."""
    first = DailySpend(tmp_path, today=lambda: date(2026, 12, 1))
    later = DailySpend(tmp_path, today=lambda: date(2026, 12, 3))
    assert first.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (True, "")
    assert later.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (False, "")
    assert later.committed("o/r") == (Decimal(0), "")
    assert later.record_once("o/r-2", Decimal("1.00"), 1, "attempt-1") == (True, "")


@pytest.mark.parametrize("reads", range(5))
def test_record_once_knows_a_key_when_midnight_falls_in_the_lookup(tmp_path, reads):
    before, after = date(2026, 12, 1), date(2026, 12, 2)
    first = DailySpend(tmp_path, today=lambda: before)
    assert first.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (True, "")
    days = iter([before] * reads)
    later = DailySpend(tmp_path, today=lambda: next(days, after))
    assert later.record_once("o/r", Decimal("1.00"), 1, "attempt-1") == (False, "")


def test_record_once_does_not_append_to_an_unreadable_ledger(tmp_path):
    path = spend_file(tmp_path, "o/r", DAY)
    path.parent.mkdir(parents=True)
    path.write_text("garbage\n", encoding="utf-8")
    appended, gap = _spend(tmp_path).record_once("o/r", Decimal("1.00"), 1, "k")
    assert appended is False
    assert "unreadable record" in gap


def test_a_ledger_line_names_its_funding_source_only_when_it_has_one(tmp_path):
    """A source is recorded and grouped. A line with no source omits the
    field and groups as unattributed. The groups sum to the day's total.
    A name that is not a source name is not written. Kills always writing
    ``"source": ""``, and dropping the name."""
    import json

    from atlas_reviewer.budget import spend_file

    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("0.40"), 1)
    spend.record("o/r", Decimal("1.25"), 2, source="subs-a")
    spend.record("o/r", Decimal("1.25"), 1, source="subs-a")
    spend.record("o/r", Decimal("0.10"), 1, source="subs-b")
    text = spend.file("o/r").read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert "source" not in lines[0]
    assert lines[1]["source"] == "subs-a"
    assert lines[2]["source"] == "subs-a"
    assert lines[3]["source"] == "subs-b"
    groups, gap = spend.by_source("o/r")
    assert gap == ""
    assert groups == (
        ("", Decimal("0.40")),
        ("subs-a", Decimal("2.50")),
        ("subs-b", Decimal("0.10")),
    )
    total, total_gap = spend.committed("o/r")
    assert total_gap == ""
    assert total == sum(amount for _name, amount in groups)
    with pytest.raises(ValueError, match="source"):
        spend.record("o/r", Decimal(1), 1, source="Not A Name")
    assert spend.committed("o/r") == (total, "")
    path = spend_file(tmp_path, "o/r", DAY)
    path.write_text(path.read_text(encoding="utf-8") + "garbage\n", encoding="utf-8")
    unreadable, why = spend.by_source("o/r")
    assert unreadable is None
    assert "unreadable" in why
    missing, missing_gap = spend.by_source("no/file")
    assert missing == ()
    assert missing_gap == ""


def test_a_source_that_is_not_a_name_does_not_say_the_budget_holds(tmp_path):
    """A line with a valid bill and a source that is not a source name
    makes the report unreadable, and the message names the source. The
    day's total still adds the bill. Kills telling the operator the
    budget is blocked when the total is known."""
    import json

    spend = _spend(tmp_path)
    spend.record("o/r", Decimal("1.00"), 1)
    path = spend.file("o/r")
    line = json.loads(path.read_text(encoding="utf-8"))
    line["source"] = "Nope"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    groups, gap = spend.by_source("o/r")
    assert groups is None
    assert "unreadable source" in gap
    assert "budget holds" not in gap
    total, total_gap = spend.committed("o/r")
    assert total_gap == ""
    assert total == Decimal("1.00")


def test_record_once_keeps_the_source_on_the_one_line_it_writes(tmp_path):
    spend = _spend(tmp_path)
    assert spend.record_once(
        "o/r", Decimal("1.10"), 2, "attempt-1", source="subs-a"
    ) == (True, "")
    assert spend.record_once("o/r", Decimal(9), 1, "attempt-1", source="subs-b") == (
        False,
        "",
    )
    groups, gap = spend.by_source("o/r")
    assert gap == ""
    assert groups == (("subs-a", Decimal("1.10")),)


def test_record_once_needs_a_key(tmp_path):
    with pytest.raises(ValueError):
        _spend(tmp_path).record_once("o/r", Decimal("1.00"), 1, "")


def test_the_ledger_write_completes_a_partial_write(tmp_path, monkeypatch):
    """N6: a short `os.write` count is written to completion before the
    file is closed, so a truncated line -- which the reader would fail
    closed on -- cannot be left behind."""
    import os as _os

    from atlas_reviewer import budget

    real_write = _os.write
    writes: list[int] = []

    def short_then_whole(fd, data):
        if not writes:
            writes.append(len(data))
            return real_write(fd, data[: len(data) // 2])
        return real_write(fd, data)

    monkeypatch.setattr(budget.os, "write", short_then_whole)
    _spend(tmp_path).record("o/r", Decimal("1.0000"), 1)
    total, gap = _spend(tmp_path).committed("o/r")
    assert gap == ""
    assert total == Decimal("1.0000")
    assert len(writes) == 1


# ----------------------------------------------- the bounds' check order (M2)


def test_when_both_bounds_are_spent_the_record_names_the_budget(tmp_path):
    """D86's ordering call, pinned: the budget is checked first, so a
    total at or over both bounds reads as the budget's refusal."""
    spend = _spend(tmp_path, cap={"1234": Decimal("10.00")})
    spend.record("o/r", Decimal("100.0000"), 1)
    assert spend.refusal("o/r", "1234") == (BUDGET_REACHED, "")


def test_the_probe_steps_sizing_never_loosens_a_review_s_cap():
    """D25's hard ceilings survive the probe steps' own limits. A review's
    limits -- the default, and anything a review path builds -- still
    refuse a fourth call and a budget over the review ceiling, and the
    refusal still reads "per review"; the one construction past the
    ceilings is the named non-review flag the probe's sizing passes, and
    a step budget's own refusal reads "per step". Fails on revert, where
    the flag does not exist and the step-sized construction cannot be
    built at all; it also fails on any "fix" that widened the ceilings
    for reviews instead, where these refusals stop raising."""
    from atlas_reviewer.budget import BudgetRefusedError, CallLimits, ReviewBudget

    assert CallLimits().per_review is True
    assert CallLimits().max_calls == 3
    with pytest.raises(ValueError, match="at most 3 model calls per review"):
        CallLimits(max_calls=4)
    with pytest.raises(ValueError, match="budget is capped at"):
        CallLimits(budget_usd=Decimal("3.01"))
    # The probe's step sizing is the one named escape, and its budget's
    # own refusal says what it governs.
    step = CallLimits(max_calls=10, budget_usd=Decimal("10.00"), per_review=False)
    budget = ReviewBudget(step)
    for _ in range(step.max_calls):
        budget.reserve(Decimal("0.01"))
    with pytest.raises(BudgetRefusedError, match="call cap reached: 10 model calls"):
        budget.reserve(Decimal("0.01"))
    assert budget.refusals[-1].endswith("model calls per step, retries included")
    # A review budget's refusal is unchanged, word for word.
    review = ReviewBudget(CallLimits(max_calls=2))
    review.reserve(Decimal("0.01"))
    review.reserve(Decimal("0.01"))
    with pytest.raises(BudgetRefusedError, match="per review"):
        review.reserve(Decimal("0.01"))


@pytest.mark.parametrize(
    ("settled", "held", "billed"),
    [("0.10", "0.03", "0.07"), ("0.10", "0.10", "0"), ("0.03", "0.10", "0")],
)
def test_a_known_bill_is_settled_less_held_and_never_below_zero(settled, held, billed):
    assert known_bill_usd(Decimal(settled), Decimal(held)) == Decimal(billed)
