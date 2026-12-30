# SPDX-License-Identifier: MIT
"""The installation secrets store (config slice S10, part A; D81 §7
decision 9 and the 5:51 PM CT amendment): the encrypted per-installation
records, the fails-closed reads, the key that never appears in a repr or
an error, the part-B API (store, rotate, revoke, cap, consent, delete),
and the retention sweep. Offline: temp files and the real `cryptography`
Fernet with obviously fake keys."""

import json
import os
import shutil
import stat
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from atlas_reviewer.budget import (
    CAP_REACHED,
    STORE_UNAVAILABLE,
    DailySpend,
    no_installation_cap,
    skip_reason,
)
from atlas_reviewer.installation_store import (
    CONSENT_REQUIRED,
    DEFAULT_RETENTION_DAYS,
    ENV_RETENTION_DAYS,
    ENV_STORE_KEY,
    ChangeNotConfirmedError,
    ConsentNotAcknowledgedError,
    InstallationRecord,
    InstallationStore,
    InstallationStoreError,
    TenantCredentials,
    installation_id,
    retention_days,
    store_root,
)

KEY_A = Fernet.generate_key().decode("ascii")
KEY_B = Fernet.generate_key().decode("ascii")
TENANT_KEY = "sk-tenant-fixture-not-a-real-key"
NOW = datetime(2026, 11, 19, 12, 0, 0, tzinfo=UTC)


def _store(
    tmp_path: Path,
    key: str | None = KEY_A,
    env: dict[str, str] | None = None,
    *,
    clock=lambda: NOW,
):
    environment = dict(env or {})
    if key is not None:
        environment[ENV_STORE_KEY] = key
    store = InstallationStore.open(tmp_path, environment)
    store.clock = clock
    return store


def _seed_raw(tmp_path: Path, ident: str, payload: dict[str, object], key=KEY_A):
    """One record file written directly, the way a crashed operator
    error would leave one: the store's own envelope, encrypted under
    `key`, bypassing the store's API."""
    from atlas_reviewer.ledger import make_private_dirs

    root = store_root(tmp_path)
    make_private_dirs(root)
    envelope = {
        "version": 1,
        "record": Fernet(key.encode("ascii"))
        .encrypt(json.dumps(payload).encode("utf-8"))
        .decode("ascii"),
    }
    (root / f"{ident}.json").write_text(json.dumps(envelope), encoding="utf-8")


def _credentials_record(store, ident="12345", consent=True):
    # The consent acknowledgement is part of the fixture now: the
    # credentials commit requires it on the record at write time. The
    # consent-less calls are the ones whose subject is the refusal.
    if consent:
        store.record_consent(ident, at=NOW)
    return store.store_credentials(
        ident,
        "https://models.example.invalid/api/v1",
        TENANT_KEY,
        "openai/gpt-4o",
    )


# ------------------------------------------------------- opening the store


def test_an_unconfigured_store_answers_none_and_never_raises(tmp_path):
    store = _store(tmp_path, key=None)
    assert store.configured is False
    assert store.load("12345") is None
    assert store.installation_cap()("12345") is None


def test_a_key_with_no_records_on_disk_is_the_unconfigured_store(tmp_path):
    store = _store(tmp_path, key=None)
    assert store.fernet is None
    assert store.broken_reason == ""


def test_a_missing_key_with_records_on_disk_fails_closed(tmp_path):
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "https://models.example.invalid/api/v1",
            "key": TENANT_KEY,
            "model": "openai/gpt-4o",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
        },
    )
    reopened = _store(tmp_path, key=None)
    assert reopened.broken_reason != ""
    with pytest.raises(InstallationStoreError) as exc:
        reopened.load("12345")
    assert ENV_STORE_KEY in str(exc.value)
    assert TENANT_KEY not in str(exc.value)


def test_an_invalid_key_fails_closed_naming_the_variable(tmp_path):
    store = _store(tmp_path, key="not-a-fernet-key")
    assert store.configured is False
    with pytest.raises(InstallationStoreError) as exc:
        store.load("12345")
    assert ENV_STORE_KEY in str(exc.value)


# ------------------------------------------------------------ the records


def test_stored_credentials_round_trip_through_the_store(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    record = store.load("12345")
    assert record is not None
    assert record.has_credentials
    assert record.base_url == "https://models.example.invalid/api/v1"
    assert record.model == "openai/gpt-4o"
    credentials = record.credentials()
    assert credentials.key == TENANT_KEY


def test_storing_credentials_again_rotates_the_key(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    store.store_credentials(
        "12345",
        "https://models.example.invalid/api/v1",
        "sk-rotated-fixture-key",
        "openai/gpt-4o",
    )
    record = store.load("12345")
    assert record is not None
    assert record.credentials().key == "sk-rotated-fixture-key"


def test_revoking_keeps_the_cap_and_consent_and_drops_the_credentials(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    store.set_cap("12345", Decimal("12.00"))
    store.record_consent("12345", at=NOW)
    store.revoke_credentials("12345")
    record = store.load("12345")
    assert record is not None
    assert not record.has_credentials
    assert record.daily_cap_usd == Decimal("12.00")
    assert record.consent_acknowledged_at == NOW
    with pytest.raises(InstallationStoreError):
        record.credentials()


def test_revoking_a_missing_record_writes_nothing(tmp_path):
    """The no-op the docstring promises: a revoke of an installation the
    store has no record for answers None and materializes nothing — no
    empty record, no file (kills the materialize-an-empty-record
    mutant, which left a recordless installation's empty file and a
    phantom revoke record behind)."""
    store = _store(tmp_path)
    assert store.revoke_credentials("12345") is None
    assert store.load("12345") is None
    assert not (store_root(tmp_path) / "12345.json").exists()


def test_a_cap_can_be_set_without_credentials(tmp_path):
    store = _store(tmp_path)
    store.set_cap("12345", Decimal("5.00"))
    record = store.load("12345")
    assert record is not None
    assert record.daily_cap_usd == Decimal("5.00")
    assert not record.has_credentials


def test_clearing_the_cap_removes_it(tmp_path):
    store = _store(tmp_path)
    store.set_cap("12345", Decimal("5.00"))
    store.set_cap("12345", None)
    record = store.load("12345")
    assert record is not None
    assert record.daily_cap_usd is None


def test_a_cap_must_be_a_positive_dollar_amount(tmp_path):
    store = _store(tmp_path)
    for bad in (Decimal(0), Decimal(-1), Decimal("nan"), "5", True):
        with pytest.raises(InstallationStoreError):
            store.set_cap("12345", bad)  # type: ignore[arg-type]
    assert store.load("12345") is None


def test_recording_consent_stamps_the_acknowledgement(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    store.record_consent("12345", at=NOW)
    record = store.load("12345")
    assert record is not None
    assert record.consent_acknowledged_at == NOW


def test_delete_removes_the_whole_record(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    store.set_cap("12345", Decimal("5.00"))
    store.delete("12345")
    assert store.load("12345") is None
    # Deleting an installation with no record is already true.
    store.delete("12345")


@pytest.mark.parametrize("record_present", [True, False])
def test_delete_removes_a_crashed_writes_temp_file_too(tmp_path, record_present):
    """Issue #1408: the temp file of a write that died before its rename
    holds the whole encrypted record, key included, and an uninstall must
    not leave it. Another installation's files are untouched."""
    store = _store(tmp_path)
    _credentials_record(store)
    store.set_cap("67890", Decimal(5))
    root = store_root(tmp_path)
    shutil.copy(root / "12345.json", root / "12345.json.writing")
    shutil.copy(root / "67890.json", root / "67890.json.writing")
    if not record_present:
        (root / "12345.json").unlink()
    store.delete("12345")
    assert sorted(p.name for p in root.iterdir() if p.is_file()) == [
        "67890.json",
        "67890.json.writing",
    ]


def test_delete_on_an_unconfigured_store_is_a_no_op(tmp_path):
    store = _store(tmp_path, key=None)
    store.delete("12345")


def test_delete_on_a_broken_store_fails_closed(tmp_path):
    store = _store(tmp_path, key="not-a-fernet-key")
    with pytest.raises(InstallationStoreError):
        store.delete("12345")


# --------------------------------------------------------- failing closed


def test_a_corrupt_record_fails_closed_with_the_reason_named(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    path = store_root(tmp_path) / "12345.json"
    path.write_text("{not the store's document", encoding="utf-8")
    with pytest.raises(InstallationStoreError) as exc:
        store.load("12345")
    assert "corrupt" in str(exc.value)


def test_a_record_under_the_wrong_key_fails_closed(tmp_path):
    store = _store(tmp_path, key=KEY_A)
    _credentials_record(store)
    reopened = _store(tmp_path, key=KEY_B)
    with pytest.raises(InstallationStoreError) as exc:
        reopened.load("12345")
    assert "did not decrypt" in str(exc.value)
    assert TENANT_KEY not in str(exc.value)


@pytest.mark.skipif(
    hasattr(os, "getuid") and os.getuid() == 0,
    reason="a chmod-based refusal is a no-op for uid 0",
)
def test_an_unreadable_record_fails_closed_with_the_reason_named(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    path = store_root(tmp_path) / "12345.json"
    path.chmod(0o000)
    try:
        with pytest.raises(InstallationStoreError) as exc:
            store.load("12345")
        assert "could not be read" in str(exc.value)
    finally:
        path.chmod(0o600)


def test_a_plaintext_file_with_the_key_in_it_never_echoes_the_key(tmp_path):
    """The fail-closed message is fixed text about the document, never
    its contents: a key that reached the disk in the clear stays there."""
    from atlas_reviewer.ledger import make_private_dirs

    make_private_dirs(store_root(tmp_path))
    path = store_root(tmp_path) / "12345.json"
    path.write_text(json.dumps({"leaked": TENANT_KEY}), encoding="utf-8")
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError) as exc:
        store.load("12345")
    assert TENANT_KEY not in str(exc.value)


def test_an_installation_id_must_be_digits_so_a_path_cannot_escape(tmp_path):
    for bad in ("", "../x", "a/b", "12 3", "١٢٣", "0", "-1", "9" * 65):
        with pytest.raises(InstallationStoreError):
            installation_id(bad)
    assert installation_id("12345") == "12345"


def test_written_records_are_private_and_leave_no_temporary_behind(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    root = store_root(tmp_path)
    assert (stat.S_IMODE(root.stat().st_mode)) == 0o700
    record_path = root / "12345.json"
    assert (stat.S_IMODE(record_path.stat().st_mode)) == 0o600
    # The lock directory is the store's own; no `.writing` temp survives
    # a completed write.
    assert sorted(p.name for p in root.iterdir()) == ["12345.json", "locks"]


# ----------------------------------------------------- keys never surface


def test_the_record_repr_and_str_never_carry_the_key(tmp_path):
    store = _store(tmp_path)
    record = _credentials_record(store)
    for text in (repr(record), str(record)):
        assert TENANT_KEY not in text
        assert "key=<redacted>" in text


def test_the_credentials_repr_never_carries_the_key():
    credentials = TenantCredentials(
        "https://models.example.invalid/api/v1", TENANT_KEY, "openai/gpt-4o"
    )
    for text in (repr(credentials), str(credentials)):
        assert TENANT_KEY not in text
        assert "key=<redacted>" in text


def test_the_store_object_repr_carries_no_key_material(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    assert TENANT_KEY not in repr(store)
    assert KEY_A not in repr(store)


def test_a_half_revoked_record_is_not_credentials(tmp_path):
    """A record whose fields do not all carry values has no credentials:
    `has_credentials` needs all three, so a torn write (or a seeded
    record) can never hand out an empty key as if it were one."""
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "https://models.example.invalid/api/v1",
            "key": "",
            "model": "",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
        },
    )
    store = _store(tmp_path)
    record = store.load("12345")
    assert record is not None
    assert not record.has_credentials
    with pytest.raises(InstallationStoreError):
        record.credentials()


# ---------------------------------------------------- the process lock


def test_a_record_write_takes_and_releases_a_per_installation_file_lock(
    tmp_path,
):
    """The cross-process serialization (r1 review of #776, Nit 6): the
    read-modify-write holds an advisory `fcntl.flock` on the
    installation's lock file and releases it, so part B's settings-page
    process serializes against the service's instead of losing an
    update. After a completed write the lock is free."""
    import fcntl

    store = _store(tmp_path)
    _credentials_record(store)
    lock_path = store_root(tmp_path) / "locks" / "12345.lock"
    assert lock_path.exists()
    # A second exclusive acquisition succeeds only because the store
    # released the lock when the write returned.
    fd = os.open(lock_path, os.O_WRONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def test_a_write_waits_for_a_held_file_lock_and_then_lands(tmp_path):
    """Two writers serialize: while another holder keeps the
    installation's flock, the store's read-modify-write blocks, and it
    completes -- with its own update intact -- once the holder
    releases."""
    import fcntl
    import threading

    store = _store(tmp_path)
    lock_path = store_root(tmp_path) / "locks"
    from atlas_reviewer.ledger import make_private_dirs

    make_private_dirs(lock_path)
    held = os.open(lock_path / "12345.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        done = threading.Event()

        def write():
            store.record_consent("12345", at=NOW)
            store.store_credentials(
                "12345",
                "https://models.example.invalid/api/v1",
                TENANT_KEY,
                "openai/gpt-4o",
            )
            done.set()

        worker = threading.Thread(target=write)
        worker.start()
        # Generous margins: the writer is still blocked well past a fast
        # unsynchronized write would take, and lands once released.
        assert not done.wait(0.3)
        fcntl.flock(held, fcntl.LOCK_UN)
        assert done.wait(5.0)
        worker.join(5.0)
        record = store.load("12345")
        assert record is not None
        assert record.credentials().key == TENANT_KEY
    finally:
        os.close(held)


def test_a_lock_the_kernel_refuses_is_the_named_store_error(tmp_path, monkeypatch):
    """`flock` itself can fail after the lock file opened (ENOLCK, a
    filesystem without flock). The write answers the named store error
    that the open failure answers, with the exception's type name and
    nothing else from it. Without the wrap the raw OSError escapes and
    `pytest.raises(InstallationStoreError)` fails."""
    import errno
    import fcntl

    store = _store(tmp_path)

    def refuse(fd, operation):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", refuse)
    with pytest.raises(InstallationStoreError) as exc:
        _credentials_record(store)
    assert str(exc.value) == (
        "the installation state directory cannot be locked: OSError"
    )


# ------------------------------------------------------- credential checks


def test_a_stored_base_url_must_be_https_with_a_host(tmp_path):
    store = _store(tmp_path)
    for bad in (
        "http://models.example.invalid/api/v1",
        "ftp://models.example.invalid",
        "https://user:pass@models.example.invalid/api/v1",
        "https://models.example.invalid/api/v1?x=1",
        "https://models.example.invalid/api/v1?",
        "https://models.example.invalid/api/v1#",
        "https://models.example.invalid/api v1",
        "https://models.example.invalid/api/v1\n",
        "https://models.example.invalid/api/v1\u00e9",
        "",
    ):
        with pytest.raises(InstallationStoreError):
            store.store_credentials("12345", bad, TENANT_KEY, "openai/gpt-4o")
    assert store.load("12345") is None


def test_a_stored_model_must_be_a_visible_model_id(tmp_path):
    store = _store(tmp_path)
    for bad in ("", "openai/gpt 4o", "openai/gpt-4o\n", "x" * 201):
        with pytest.raises(InstallationStoreError):
            store.store_credentials(
                "12345", "https://models.example.invalid/api/v1", TENANT_KEY, bad
            )
    assert store.load("12345") is None


# ------------------------------------------------------ the cap interface


def test_the_store_backed_cap_refuses_when_the_days_total_reaches_it(tmp_path):
    store = _store(tmp_path)
    store.set_cap("12345", Decimal("10.00"))
    spend = DailySpend(tmp_path, Decimal("100.00"), cap_for=store.installation_cap())
    spend.record("o/r", Decimal("10.00"), 1)
    message, gap = spend.refusal("o/r", "12345")
    assert message == CAP_REACHED
    assert gap == ""


def test_an_unset_cap_means_none_applies(tmp_path):
    store = _store(tmp_path)
    spend = DailySpend(tmp_path, Decimal("100.00"), cap_for=store.installation_cap())
    spend.record("o/r", Decimal("99.00"), 1)
    message, gap = spend.refusal("o/r", "12345")
    assert message == ""
    assert gap == ""


def test_a_broken_store_refuses_the_budget_check_with_its_own_text(tmp_path):
    store = _store(tmp_path, key="not-a-fernet-key")
    spend = DailySpend(tmp_path, Decimal("100.00"), cap_for=store.installation_cap())
    message, gap = spend.refusal("o/r", "12345")
    assert message == STORE_UNAVAILABLE
    assert "not a valid Fernet key" in gap


def test_the_skip_reason_labels_the_two_refusals_apart():
    assert skip_reason(CAP_REACHED) == "daily-budget"
    assert skip_reason(STORE_UNAVAILABLE) == "installation-store"
    assert skip_reason("skipped: daily budget reached") == "daily-budget"


def test_an_unconfigured_deployment_keeps_the_none_cap(tmp_path):
    """A deployment that never adopted the store behaves exactly as S9
    left it: no cap applies, no refusal appears."""
    store = _store(tmp_path, key=None)
    spend = DailySpend(tmp_path, Decimal("100.00"), cap_for=store.installation_cap())
    assert spend.refusal("o/r", "12345") == ("", "")
    assert spend.refusal("o/r", "") == ("", "")
    fallback = DailySpend(tmp_path, Decimal("100.00"), cap_for=no_installation_cap)
    assert fallback.refusal("o/r", "12345") == ("", "")


# -------------------------------------------------------- consent refusal


def test_credentials_without_consent_refuse_the_tenant_path(tmp_path):
    """The gate the settings page's acknowledgement feeds (D81 §7
    decision 3): credentials present, consent absent -- the tenant path
    is refused with the consent named, and the error is the store
    error the runner turns into the review's named failure. The
    consent-less record is seeded raw: the store's own commit refuses
    consent-less credentials, so the API cannot build this state."""
    store = _store(tmp_path)
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "https://models.example.invalid/api/v1",
            "key": TENANT_KEY,
            "model": "openai/gpt-4o",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
        },
    )
    record = store.load("12345")
    assert record is not None
    assert record.consent_acknowledged_at is None
    with pytest.raises(ConsentNotAcknowledgedError):
        _require_consent(record)


def _require_consent(record: InstallationRecord) -> None:
    if record.consent_acknowledged_at is None:
        raise ConsentNotAcknowledgedError(CONSENT_REQUIRED)


# ------------------------------------------------------- retention sweep


def _gone(installation: str) -> bool:
    """GitHub's answer for an installation that was uninstalled."""
    return True


def _saved_long_ago(tmp_path, days=DEFAULT_RETENTION_DAYS + 1):
    """A store whose one record was last saved `days` ago."""
    then = NOW - timedelta(days=days)
    store = _store(tmp_path)
    store.clock = lambda: then
    _credentials_record(store)
    store.set_cap("12345", Decimal(3))
    store.clock = lambda: NOW
    return store


@pytest.mark.parametrize("answer", [False, None], ids=["installed", "cannot tell"])
def test_the_sweep_keeps_an_old_record_unless_the_uninstall_is_confirmed(
    tmp_path, answer
):
    """Issue #1407: the window measures the admin's last save, so an
    installation set up once and reviewed every day passed it and lost its
    key, cap and limits at the next boot."""
    store = _saved_long_ago(tmp_path)
    asked = []

    def check(installation):
        asked.append(installation)
        return answer

    assert store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=check) == (0, 0)
    assert asked == ["12345"]
    record = store.load("12345")
    assert record is not None and record.key == TENANT_KEY
    assert record.daily_cap_usd == Decimal(3)


def test_the_sweep_does_not_ask_about_a_record_inside_the_window(tmp_path):
    store = _saved_long_ago(tmp_path, days=DEFAULT_RETENTION_DAYS)
    asked = []
    store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=asked.append)
    assert asked == []


def test_a_record_saved_while_the_sweep_asks_is_kept(tmp_path):
    """The check runs outside the lock, so the settings page may save in
    the meantime; the record read again under the lock is what counts."""
    store = _saved_long_ago(tmp_path)

    def saved_meanwhile(installation):
        store.set_cap(installation, Decimal(4))
        return True

    assert store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=saved_meanwhile) == (
        0,
        0,
    )
    record = store.load("12345")
    assert record is not None and record.daily_cap_usd == Decimal(4)


def test_the_sweep_deletes_records_past_the_window_and_keeps_fresh_ones(
    tmp_path,
):
    store = _store(tmp_path)
    store.record_consent("11111", at=NOW)
    stale = store.store_credentials(
        "11111", "https://stale.example.invalid", TENANT_KEY, "openai/gpt-4o"
    )
    store.record_consent("22222", at=NOW)
    fresh = store.store_credentials(
        "22222", "https://fresh.example.invalid", TENANT_KEY, "openai/gpt-4o"
    )
    # Rewrite the stale record's updated_at into the past, through the
    # store's own document shape.
    store._write_record(
        "11111",
        lambda _current: InstallationRecord(
            "11111",
            stale.base_url,
            stale.key,
            stale.model,
            None,
            None,
            NOW - timedelta(days=DEFAULT_RETENTION_DAYS + 1),
        ),
    )
    assert fresh.updated_at == NOW
    removed, skipped = store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone)
    assert (removed, skipped) == (1, 0)
    assert store.load("11111") is None
    assert store.load("22222") is not None


def test_the_sweep_skips_a_stray_or_temporary_file_and_still_sweeps(tmp_path):
    """A crash mid-write leaves `<id>.json.writing`; a stray file can be
    anything. Neither halts the sweep -- a sweep that died on one stray
    file would stop catching missed webhooks every boot after it -- and
    neither is deleted: this store removes only what it wrote. Both are
    named in the returned count."""
    store = _store(tmp_path)
    store.record_consent("11111", at=NOW)
    stale = store.store_credentials(
        "11111", "https://stale.example.invalid", TENANT_KEY, "openai/gpt-4o"
    )
    store._write_record(
        "11111",
        lambda _current: InstallationRecord(
            "11111",
            stale.base_url,
            stale.key,
            stale.model,
            None,
            None,
            NOW - timedelta(days=DEFAULT_RETENTION_DAYS + 1),
        ),
    )
    root = store_root(tmp_path)
    (root / "11111.json.writing").write_text("{torn", encoding="utf-8")
    (root / "stray").write_text("anything", encoding="utf-8")
    removed, skipped = store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone)
    assert (removed, skipped) == (1, 2)
    assert store.load("11111") is None
    assert (root / "11111.json.writing").exists()
    assert (root / "stray").exists()


def test_the_sweep_skips_a_record_shaped_name_that_fails_the_ids_checks(
    tmp_path,
):
    """The r2 residual (m2'): the skip is the id's *whole* validation,
    not just its digit check -- `0.json` (a positive-integer failure)
    and an over-long digit name both raise `installation_id`, and both
    are named and skipped like any other stray, never halting the sweep
    and never deleted."""
    store = _store(tmp_path)
    store.record_consent("11111", at=NOW)
    stale = store.store_credentials(
        "11111", "https://stale.example.invalid", TENANT_KEY, "openai/gpt-4o"
    )
    store._write_record(
        "11111",
        lambda _current: InstallationRecord(
            "11111",
            stale.base_url,
            stale.key,
            stale.model,
            None,
            None,
            NOW - timedelta(days=DEFAULT_RETENTION_DAYS + 1),
        ),
    )
    root = store_root(tmp_path)
    (root / "0.json").write_text("{}", encoding="utf-8")
    (root / f"{'9' * 65}.json").write_text("{}", encoding="utf-8")
    removed, skipped = store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone)
    assert (removed, skipped) == (1, 2)
    assert store.load("11111") is None
    assert (root / "0.json").exists()
    assert (root / f"{'9' * 65}.json").exists()


def test_the_sweep_leaves_a_record_it_cannot_read(tmp_path):
    store = _store(tmp_path)
    _credentials_record(store)
    (store_root(tmp_path) / "12345.json").write_text("junk", encoding="utf-8")
    assert store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone) == (0, 0)


def test_the_sweep_needs_a_window_of_at_least_one_day(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.sweep(NOW, 0, uninstalled=_gone)


def test_the_retention_window_defaults_to_the_decided_setting():
    assert retention_days({}) == DEFAULT_RETENTION_DAYS
    assert retention_days({ENV_RETENTION_DAYS: "7"}) == 7
    with pytest.raises(ValueError) as exc:
        retention_days({ENV_RETENTION_DAYS: "0"})
    assert ENV_RETENTION_DAYS in str(exc.value)
    with pytest.raises(ValueError) as exc:
        retention_days({ENV_RETENTION_DAYS: "fortnight"})
    assert ENV_RETENTION_DAYS in str(exc.value)


def test_a_lock_that_cannot_open_is_a_named_store_error(tmp_path, monkeypatch):
    """A lock file that cannot be created or opened (a read-only state
    volume) is a store that cannot be used: the named store error, not
    a bare OSError (kills the let-it-propagate mutant, which crashed
    the caller past its own handling)."""
    import atlas_reviewer.installation_store as store_module

    store = _store(tmp_path)

    def no_dirs(*args, **kwargs):
        raise OSError("read-only file system")

    monkeypatch.setattr(store_module, "make_private_dirs", no_dirs)
    with pytest.raises(InstallationStoreError, match="cannot be locked"):
        store.load("12345")
    with pytest.raises(InstallationStoreError, match="cannot be locked"):
        store.set_cap("12345", None)


def test_credentials_without_consent_are_refused_at_commit(tmp_path):
    """The consent acknowledgement must be on the record when the
    credentials commit: a recordless installation is refused with the
    named error and writes nothing (kills the trust-the-caller mutant,
    which built the credential record with no consent on it -- the
    window a concurrent `installation.deleted` delivery would have
    left open)."""
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError, match="consent"):
        store.store_credentials(
            "12345",
            "https://models.example.invalid/api/v1",
            TENANT_KEY,
            "openai/gpt-4o",
        )
    assert store.load("12345") is None
    assert not (store_root(tmp_path) / "12345.json").exists()


def test_the_review_limits_are_set_without_credentials_and_survive_other_writes(
    tmp_path,
):
    """D1169: the two defaults are installation state in their own
    right, and no other write drops them."""
    store = _store(tmp_path)
    record = store.set_review_limits("12345", Decimal("15.00"), 5400)
    assert (record.review_ceiling_usd, record.review_wall_s) == (Decimal("15.00"), 5400)
    assert not record.has_credentials
    store.set_cap("12345", Decimal(5))
    _credentials_record(store)
    store.revoke_credentials("12345")
    loaded = store.load("12345")
    assert loaded is not None
    assert loaded.review_ceiling_usd == Decimal("15.00")
    assert loaded.review_wall_s == 5400
    assert loaded.daily_cap_usd == Decimal(5)


def test_setting_the_review_limits_keeps_the_cap_and_clears_with_none(tmp_path):
    store = _store(tmp_path)
    store.set_cap("12345", Decimal("7.50"))
    store.set_review_limits("12345", Decimal(12), None)
    cleared = store.set_review_limits("12345", None, None)
    assert cleared.daily_cap_usd == Decimal("7.50")
    assert cleared.review_ceiling_usd is None
    assert cleared.review_wall_s is None


@pytest.mark.parametrize(
    ("ceiling", "wall"),
    [
        (Decimal(0), None),
        (Decimal(-1), None),
        (Decimal("NaN"), None),
        (5, None),
        (None, 0),
        (None, -5),
        (None, 1_000_000),
        (None, 60.0),
        (None, True),
    ],
)
def test_an_unusable_review_limit_is_refused_and_nothing_is_written(
    tmp_path, ceiling, wall
):
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError):
        store.set_review_limits("12345", ceiling, wall)
    assert store.load("12345") is None


def test_a_record_written_before_the_review_limits_existed_still_reads(tmp_path):
    """The limits joined the record after records were on disk: the old
    six-field document reads as "none set" instead of failing closed as
    corrupt, which would refuse every review of that installation."""
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "",
            "key": "",
            "model": "",
            "daily_cap_usd": "5",
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
        },
    )
    record = _store(tmp_path).load("12345")
    assert record is not None
    assert record.daily_cap_usd == Decimal(5)
    assert record.review_ceiling_usd is None
    assert record.review_wall_s is None


@pytest.mark.parametrize(
    "extra",
    [
        {"review_ceiling_usd": "0"},
        {"review_ceiling_usd": 12},
        {"review_wall_s": "600"},
        {"review_wall_s": 0},
        {"review_wall_s": True},
        {"surprise": 1},
    ],
)
def test_a_record_with_an_unusable_review_limit_fails_closed(tmp_path, extra):
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "",
            "key": "",
            "model": "",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
            **extra,
        },
    )
    with pytest.raises(InstallationStoreError, match="corrupt"):
        _store(tmp_path).load("12345")


def test_the_tier_floor_is_set_cleared_and_survives_other_writes(tmp_path):
    """D1173."""
    store = _store(tmp_path)
    assert store.set_tier_floor("12345", "strong").model_tier_floor == "strong"
    store.set_review_limits("12345", Decimal(15), None)
    store.set_cap("12345", Decimal(5))
    loaded = store.load("12345")
    assert loaded is not None
    assert loaded.model_tier_floor == "strong"
    assert loaded.review_ceiling_usd == Decimal(15)
    assert store.set_tier_floor("12345", None).model_tier_floor is None
    assert store.load("12345").review_ceiling_usd == Decimal(15)


def test_the_mode_cap_is_set_cleared_and_survives_other_writes(tmp_path):
    """D1304."""
    store = _store(tmp_path)
    assert store.set_review_mode_cap("12345", "quick").review_mode_cap == "quick"
    store.set_tier_floor("12345", "strong")
    store.set_cap("12345", Decimal(5))
    loaded = store.load("12345")
    assert loaded is not None
    assert (loaded.review_mode_cap, loaded.model_tier_floor) == ("quick", "strong")
    assert store.set_review_mode_cap("12345", None).review_mode_cap is None


@pytest.mark.parametrize("cap", ["turbo", "", "DEEP", 2])
def test_an_unknown_mode_cap_is_refused_and_nothing_is_written(tmp_path, cap):
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError, match="review-mode cap"):
        store.set_review_mode_cap("12345", cap)
    assert store.load("12345") is None


@pytest.mark.parametrize("raw", ["turbo", 3, ""])
def test_a_record_with_an_unknown_mode_cap_fails_closed(tmp_path, raw):
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "",
            "key": "",
            "model": "",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
            "review_mode_cap": raw,
        },
    )
    with pytest.raises(InstallationStoreError, match="corrupt"):
        _store(tmp_path).load("12345")


@pytest.mark.parametrize("floor", ["opus", "", "STRONG", 2, "vendor/large-1"])
def test_an_unknown_tier_floor_is_refused_and_nothing_is_written(tmp_path, floor):
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError, match="model-tier floor"):
        store.set_tier_floor("12345", floor)
    assert store.load("12345") is None


@pytest.mark.parametrize("raw", ["opus", 3, ""])
def test_a_record_with_an_unknown_tier_floor_fails_closed(tmp_path, raw):
    _seed_raw(
        tmp_path,
        "12345",
        {
            "base_url": "",
            "key": "",
            "model": "",
            "daily_cap_usd": None,
            "consent_acknowledged_at": None,
            "updated_at": NOW.isoformat(),
            "model_tier_floor": raw,
        },
    )
    with pytest.raises(InstallationStoreError, match="corrupt"):
        _store(tmp_path).load("12345")


def test_a_stored_key_is_kept_stripped_and_an_unusable_one_is_refused(tmp_path):
    """Issue #1388: neither caller of the store can keep a bad paste."""
    store = _store(tmp_path)
    store.record_consent("12345", at=NOW)
    url, model = "https://models.example.invalid/v1", "openai/gpt-4o"
    for bad in ("sk\nkey", "\u201csk\u201d", "  ", "k" * 4097):
        with pytest.raises(InstallationStoreError, match="API key: ") as exc:
            store.store_credentials("12345", url, bad, model)
        assert bad.strip() == "" or bad not in str(exc.value)
    assert store.store_credentials("12345", url, f"{TENANT_KEY}\n", model).key == (
        TENANT_KEY
    )


def _damaged(tmp_path: Path, how: str) -> None:
    """A record file whose damage is not a torn write (issue #1406)."""
    raw = {
        "not UTF-8": b"\xff\xfe{\x00damaged",
        "a token that is not ASCII": '{"version": 1, "record": "\u00e9"}'.encode(),
        "nested past any limit": b"[" * 200_000,
        "an oversized number": b'{"version": ' + b"9" * 5000 + b"}",
        "NUL": b"\x00" * 64,
    }[how]
    (store_root(tmp_path) / "5.json").write_bytes(raw)


@pytest.mark.parametrize(
    "how",
    [
        "not UTF-8",
        "a token that is not ASCII",
        "nested past any limit",
        "an oversized number",
        "NUL",
    ],
)
def test_a_damaged_record_is_the_named_error_and_the_sweep_goes_on(tmp_path, how):
    old = NOW - timedelta(days=DEFAULT_RETENTION_DAYS + 1)
    store = _store(tmp_path, clock=lambda: old)
    store.record_consent("5")
    store.record_consent("7")
    _damaged(tmp_path, how)
    with pytest.raises(InstallationStoreError, match="record for 5 is corrupt"):
        store.load("5")
    assert store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone) == (1, 0)
    assert store.load("7") is None
    assert (store_root(tmp_path) / "5.json").exists()


def test_a_change_whose_directory_does_not_sync_says_it_was_applied(
    tmp_path, monkeypatch
):
    store = _store(tmp_path)
    store.record_consent("5")

    def full(_fd):
        raise OSError(5, "Input/output error")

    real = os.fsync
    monkeypatch.setattr(
        "atlas_reviewer.installation_store.os.fsync",
        lambda fd: full(fd) if stat.S_ISDIR(os.fstat(fd).st_mode) else real(fd),
    )
    with pytest.raises(ChangeNotConfirmedError, match="change was applied"):
        store.set_cap("5", Decimal(9))
    record = store.load("5")
    assert record is not None and record.daily_cap_usd == Decimal(9)
    with pytest.raises(ChangeNotConfirmedError, match="change was applied"):
        store.delete("5")
    assert store.load("5") is None


def test_the_sweep_leaves_a_file_that_only_starts_with_an_id(tmp_path):
    """The likeliest such file is an operator's backup."""
    old = NOW - timedelta(days=DEFAULT_RETENTION_DAYS + 1)
    store = _store(tmp_path, clock=lambda: old)
    store.record_consent("5")
    root = store_root(tmp_path)
    for name in ("5.bak", "5.txt", "5"):
        (root / name).write_text("mine", encoding="utf-8")
    assert store.sweep(NOW, DEFAULT_RETENTION_DAYS, uninstalled=_gone) == (1, 3)
    assert sorted(path.name for path in root.iterdir() if path.is_file()) == [
        "5",
        "5.bak",
        "5.txt",
    ]


def test_a_keyless_store_that_cannot_be_listed_is_broken_not_empty(
    tmp_path, monkeypatch
):
    def denied(_self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "iterdir", denied)
    store = _store(tmp_path, key=None)
    assert "could not be listed (PermissionError)" in store.broken_reason
    with pytest.raises(InstallationStoreError, match=ENV_STORE_KEY):
        store.load("5")


def test_records_saved_after_a_keyless_start_break_the_store(tmp_path):
    """The settings page saves the first record while the service runs
    without the key: reviews must not go on on the operator's own."""
    from atlas_reviewer.service import _tenant_credentials_source

    keyless = _store(tmp_path, key=None)
    assert keyless.load("5") is None
    source = _tenant_credentials_source(keyless, {"ATLAS_GITHUB_INSTALLATION_ID": "5"})
    assert source() is None
    _credentials_record(_store(tmp_path), "5")
    for read in (
        lambda: keyless.load("5"),
        lambda: keyless.delete("5"),
        source,
    ):
        with pytest.raises(InstallationStoreError, match=ENV_STORE_KEY):
            read()


def test_a_base_url_that_does_not_parse_is_the_named_error(tmp_path):
    store = _store(tmp_path)
    store.record_consent("5")
    with pytest.raises(InstallationStoreError, match="not a usable URL"):
        store.store_credentials("5", "https://[bad", TENANT_KEY, "openai/gpt-4o")


_STORED = {
    "base_url": "",
    "key": "",
    "model": "",
    "daily_cap_usd": None,
    "consent_acknowledged_at": None,
    "updated_at": NOW.isoformat(),
}


@pytest.mark.parametrize(
    "extra",
    [
        {"daily_cap_usd": 5},
        {"daily_cap_usd": "ten"},
        {"daily_cap_usd": "0"},
        {"daily_cap_usd": "Infinity"},
        {"review_wall_s": True},
        {"model_tier_floor": "opus"},
    ],
)
def test_an_unusable_stored_value_is_the_corrupt_record_error(tmp_path, extra):
    _seed_raw(tmp_path, "12345", {**_STORED, **extra})
    with pytest.raises(InstallationStoreError) as exc:
        _store(tmp_path).load("12345")
    assert str(exc.value) == (
        "the installation record is corrupt: not a document this store wrote"
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"unknown": 1},
        {"key": None},
        {"updated_at": None},
        {"updated_at": 5},
        {"updated_at": "yesterday"},
        {"consent_acknowledged_at": "2026-01-01T00:00:00"},
    ],
)
def test_an_unusable_stored_shape_is_the_corrupt_error_naming_the_id(tmp_path, extra):
    _seed_raw(tmp_path, "12345", {**_STORED, **extra})
    with pytest.raises(InstallationStoreError) as exc:
        _store(tmp_path).load("12345")
    assert str(exc.value) == (
        "the installation record for 12345 is corrupt: not a document this store wrote"
    )


@pytest.mark.parametrize("value", [True, 5, 5.0, Decimal(0), Decimal("NaN")])
def test_a_dollar_setting_that_is_not_a_positive_decimal_is_refused(tmp_path, value):
    store = _store(tmp_path)
    with pytest.raises(InstallationStoreError, match="daily cap"):
        store.set_cap("12345", value)
    with pytest.raises(InstallationStoreError, match="per-review ceiling"):
        store.set_review_limits("12345", value, None)
    assert store.load("12345") is None
