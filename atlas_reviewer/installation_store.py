# SPDX-License-Identifier: MIT
"""The installation secrets store (config slice S10, part A; D81 §7
decision 9 and the 5:51 PM CT amendment): one encrypted record per App
installation, holding the tenant-supplied model credentials plus the
installation admin's daily cap and the consent acknowledgement.

Every record is encrypted at rest under an operator-held key read from
`ATLAS_INSTALLATION_STORE_KEY` (a Fernet key, `cryptography`'s
authenticated encryption -- already locked for `PyJWT[crypto]`; nothing
hand-rolled), and lives on the state volume at
`<state root>/installations/<installation id>.json`. Writes are atomic
(temp file, fsync, rename) and private (0700 directory, 0600 file), and
every read-modify-write, delete, and sweep step takes a per-installation
`fcntl.flock`, so the service process and part B's settings-page process
cannot lose an update under each other.

Every read **fails closed**: a store that is unreadable, corrupt, or
encrypted under the wrong key raises `InstallationStoreError` naming the
reason, and the caller refuses rather than falls back -- a tenant review
fails with the failure named plainly, never a clean-looking review, and
no operator-key path opens for it. A store the operator never configured
(key unset, no records on disk) is not a failure: no installation has
credentials, so no tenant path exists and no cap applies -- but a store
whose key is gone while records remain on disk **is** a failure, because
the records it cannot read may hold credentials the routing rule would
otherwise send to the operator's key.

Keys never appear in a repr, a log line, an exception message, or a
post: `InstallationRecord.__repr__` and `TenantCredentials.__repr__`
mask the key field, and no error path embeds record contents.

This module is part A's half of the surface: part B (the operator-hosted
settings page) stores and rotates credentials, revokes them, sets or
clears the cap, records the consent acknowledgement, and deletes
everything through the methods below; the review path reads records and
the daily cap through `load` and `installation_cap`; the
`installation.deleted` webhook deletes the record and the retention
sweep (`sweep`, window `ATLAS_INSTALLATION_RETENTION_DAYS`) catches a
missed event: it deletes a record unrefreshed past the window once GitHub
has confirmed the App is no longer installed there.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from atlas_reviewer.http import usable_key
from atlas_reviewer.ledger import make_private_dirs, sync_dir
from atlas_reviewer.model_tier import TIERS
from atlas_reviewer.review_mode import MODES

ENV_STORE_KEY = "ATLAS_INSTALLATION_STORE_KEY"
ENV_RETENTION_DAYS = "ATLAS_INSTALLATION_RETENTION_DAYS"
# The default retention window for the sweep that catches a missed
# `installation.deleted` webhook: 30 days. Not set in any deployment
# yet; the operator raises or lowers it explicitly.
DEFAULT_RETENTION_DAYS = 30
_STORE_VERSION = 1
_MAX_ID_CHARS = 64
_MAX_URL_CHARS = 2048
_MAX_MODEL_CHARS = 200
# The record document's own keys, so an unknown field fails closed
# instead of being carried silently.
_PAYLOAD_FIELDS = (
    "base_url",
    "key",
    "model",
    "daily_cap_usd",
    "consent_acknowledged_at",
    "updated_at",
)
# The review-limit defaults (D1169) joined the record after records were
# already on disk, so a document without them is still one this store
# wrote: it reads as "none set".
_OPTIONAL_PAYLOAD_FIELDS = (
    "review_ceiling_usd",
    "review_wall_s",
    "model_tier_floor",
    "review_mode_cap",
)
# What each of those fields is called to an admin, in the order the settings
# page names them. All of it goes with a delete, so a new field needs its line
# here; `updated_at` is the store's own stamp.
SETTING_LABELS = {
    "base_url": "endpoint",
    "key": "key",
    "model": "model",
    "daily_cap_usd": "daily cap",
    "review_ceiling_usd": "review ceiling",
    "review_wall_s": "review time limit",
    "model_tier_floor": "model tier floor",
    "review_mode_cap": "review mode cap",
    "consent_acknowledged_at": "consent",
}
# The longest review wall an installation may store, in seconds: the six
# digits a repo's own `review_wall_seconds:` line takes.
MAX_REVIEW_WALL_S = 999_999


class InstallationStoreError(RuntimeError):
    """The installation store failed and the caller must refuse: the
    message names the reason and never carries record contents."""


class ConsentNotAcknowledgedError(InstallationStoreError):
    """The installation has credentials but its admin has not yet
    acknowledged the data-policy consent (D81 §7 decision 3), so no
    tenant review may run: the PR diff would go to the installation's
    own endpoint."""


CHANGE_NOT_CONFIRMED = (
    "the change was applied, but the disk did not confirm it: a crash now "
    "could still undo it"
)


class ChangeNotConfirmedError(InstallationStoreError):
    """The record was replaced or deleted and only the directory's sync
    failed, so a caller must not tell anyone that nothing changed."""


CONSENT_REQUIRED = (
    "the installation admin has not acknowledged the data-policy consent "
    "on the settings page: the PR diff would be sent to the "
    "installation's own endpoint, and no tenant review may run until it is"
)

# The credentials commit's own consent rule: the acknowledgement must be
# on the record when the write commits, under the same per-installation
# lock the write holds -- the page's earlier check is advisory; this one
# closes the window a concurrent `installation.deleted` delivery would
# otherwise leave open.
CONSENT_MISSING_AT_COMMIT = (
    "the installation's credentials cannot be stored: the data-policy "
    "consent is not on record at write time"
)


def installation_id(raw: str) -> str:
    """The installation id validated for use as a file name: non-empty
    ASCII digits only, at most 64 of them, and a positive integer. The
    id GitHub sends is a number; anything else is refused, so a record
    path can never escape the store directory."""
    if (
        not raw
        or len(raw) > _MAX_ID_CHARS
        or not raw.isascii()
        or not raw.isdigit()
        or int(raw) < 1
    ):
        raise InstallationStoreError(
            "an installation id must be a positive integer of at most "
            f"{_MAX_ID_CHARS} digits"
        )
    return raw


def retention_days(env: Mapping[str, str]) -> int:
    """The retention sweep's window, `ATLAS_INSTALLATION_RETENTION_DAYS`,
    in days: the 30-day default when unset, and a `ValueError` naming
    the variable when a set value is not a positive integer -- an
    unusable operator setting stops the deployment at boot, the way the
    other operator loaders refuse."""
    raw = env.get(ENV_RETENTION_DAYS)
    if raw is None or raw == "":
        return DEFAULT_RETENTION_DAYS
    if not raw.isascii() or not raw.isdigit() or int(raw) < 1 or len(raw) > 9:
        raise ValueError(
            f"{ENV_RETENTION_DAYS} must be a positive whole number of days, not {raw!r}"
        )
    return int(raw)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class TenantCredentials:
    """The tenant-supplied model credentials one review runs on: the
    endpoint base URL, the key, and the chosen model. The key is never
    logged, posted, or repr'd."""

    base_url: str
    key: str
    model: str
    # An operator endpoint that names its models differently than the
    # price table does (OpenCode Go): the id the endpoint is asked for, and
    # whether each request carries an ``x-opencode-session`` header. Empty
    # and false for an installation's own endpoint.
    wire_model: str = ""
    session_header: bool = False

    def __repr__(self) -> str:
        return (
            f"TenantCredentials(base_url={self.base_url!r}, "
            f"key=<redacted>, model={self.model!r})"
        )


@dataclass(frozen=True)
class InstallationRecord:
    """One installation's stored state (D81 §7 decision 9, amended
    5:51 PM CT): the tenant-supplied credentials, the installation
    admin's daily cap, and the consent acknowledgement. A record whose
    credentials were revoked carries empty credential fields and
    `has_credentials` false; its cap and consent survive the revocation."""

    installation_id: str
    base_url: str
    key: str
    model: str
    daily_cap_usd: Decimal | None
    consent_acknowledged_at: datetime | None
    updated_at: datetime
    # The installation's review-limit defaults (D1169): the per-review
    # dollar ceiling and the review wall its repos run under when their
    # own `REVIEW.md` sets none. None means none set.
    review_ceiling_usd: Decimal | None = None
    review_wall_s: int | None = None
    # The lowest model tier the installation's reviews may run on
    # (D1173), one of `model_tier.TIERS`; None means no floor.
    model_tier_floor: str | None = None
    # The deepest review mode the installation's reviews may run in
    # (D1304), one of `review_mode.MODES`; None means no cap of its own.
    review_mode_cap: str | None = None

    @property
    def has_credentials(self) -> bool:
        return bool(self.base_url) and bool(self.key) and bool(self.model)

    def credentials(self) -> TenantCredentials:
        """The tenant credentials this record holds, refused when it
        does not hold them: the caller must have checked
        `has_credentials` first, and the store refuses instead of
        handing out an empty key."""
        if not self.has_credentials:
            raise InstallationStoreError("the installation has no stored credentials")
        return TenantCredentials(self.base_url, self.key, self.model)

    def __repr__(self) -> str:
        return (
            f"InstallationRecord(installation_id={self.installation_id!r}, "
            f"base_url={self.base_url!r}, key=<redacted>, "
            f"model={self.model!r}, "
            f"daily_cap_usd={self.daily_cap_usd!r}, "
            f"consent_acknowledged_at={self.consent_acknowledged_at!r}, "
            f"updated_at={self.updated_at!r}, "
            f"review_ceiling_usd={self.review_ceiling_usd!r}, "
            f"review_wall_s={self.review_wall_s!r}, "
            f"model_tier_floor={self.model_tier_floor!r}, "
            f"review_mode_cap={self.review_mode_cap!r})"
        )


@dataclass
class InstallationStore:
    """The per-installation encrypted records under one state root.

    Constructed through `open`. With no key set and no records on disk the
    store is unconfigured: no installation has credentials, so `load` answers
    None and `installation_cap` answers None for every id. Any other
    broken condition -- key unset with records on disk, an invalid key,
    an unreadable or corrupt record -- makes every read raise
    `InstallationStoreError`, so a broken store never opens the tenant
    path or the budget."""

    root: Path
    fernet: Fernet | None = None
    invalid_key: str = ""
    clock: Callable[[], datetime] = field(default_factory=lambda: _utc_now)

    @property
    def broken_reason(self) -> str:
        """Why every read is refused, or empty. Without a key the directory
        is looked at each time: the settings page can save the first record
        while the service runs, and a review must not then go on on the
        operator's key until the next restart."""
        if self.invalid_key or self.fernet is not None:
            return self.invalid_key
        return _records_without_key(self.root)

    @contextmanager
    def _process_lock(self, ident: str) -> Iterator[None]:
        """One advisory `fcntl.flock` per installation, held across every
        read-modify-write, delete, and sweep step that touches one
        record: the service process and part B's settings page are
        separate processes on the same state volume, and two concurrent
        read-modify-writes under only an in-process lock would lose an
        update -- a consent write lost under a rotation, or a rotation
        resurrecting a record the `installation.deleted` webhook just
        deleted. `flock` excludes across processes and across threads of
        one process (separate open file descriptions), so it is the one
        serialization this store needs."""
        try:
            make_private_dirs(self.root / "locks")
            fd = os.open(
                self.root / "locks" / f"{ident}.lock",
                os.O_WRONLY | os.O_CREAT,
                0o600,
            )
        except OSError as exc:
            # A lock file that cannot be opened for writing -- a
            # read-only volume, a vanished directory -- is a store that
            # cannot be used, not a crash: the named store error is what
            # both processes answer, and the settings page's own
            # store-unavailable refusal is built on it.
            raise InstallationStoreError(
                "the installation state directory cannot be locked: "
                f"{type(exc).__name__}"
            ) from exc
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError as exc:
                # A lock the kernel refuses (no locks left, a filesystem
                # without flock) is the same unusable store as a lock
                # file that cannot be opened. Only the acquire is
                # wrapped: an error raised under the lock stays its own.
                raise InstallationStoreError(
                    "the installation state directory cannot be locked: "
                    f"{type(exc).__name__}"
                ) from exc
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    @classmethod
    def open(cls, state_dir: Path, env: Mapping[str, str]) -> InstallationStore:
        """The store for one deployment.

        No key and no records on disk: the unconfigured store -- no
        tenant path, no caps, and nothing to fail. No key with records
        on disk, or a key that is not a valid Fernet key: the broken
        store, whose every read raises the named reason, because the
        records it cannot read may hold credentials the routing rule
        must not silently replace with the operator's key."""
        root = store_root(state_dir)
        raw = env.get(ENV_STORE_KEY, "")
        if not raw:
            return cls(root)
        try:
            fernet = Fernet(raw.encode("ascii"))
        except (ValueError, InvalidToken, UnicodeEncodeError):
            return cls(
                root,
                invalid_key=(
                    f"{ENV_STORE_KEY} is set but is not a valid Fernet key; "
                    "reviews fail closed until it is corrected"
                ),
            )
        return cls(root, fernet)

    @property
    def configured(self) -> bool:
        """True when the store can actually read and write records."""
        return self.fernet is not None

    def installation_cap(self) -> Callable[[str], Decimal | None]:
        """The cap provider `budget.DailySpend` takes (config slice S9/S10):
        an installation id in, its admin's daily cap or None when none is
        set. A store failure raises `InstallationStoreError`, which the
        budget's refusal turns into the fixed fail-closed refusal -- an
        unreadable store is not evidence that no cap applies."""
        return self._cap

    def _cap(self, installation: str) -> Decimal | None:
        record = self.load(installation)
        return None if record is None else record.daily_cap_usd

    def load(self, installation: str) -> InstallationRecord | None:
        """One installation's record, or None when it has none. A broken
        store raises `InstallationStoreError` naming the reason and
        never falls back; the unconfigured store (no key, no records on
        disk) has no records to return, so it answers None whatever id
        it is asked for."""
        if reason := self.broken_reason:
            raise InstallationStoreError(reason)
        if self.fernet is None:
            return None
        ident = installation_id(installation)
        with self._process_lock(ident):
            return self._read(ident)

    def store_credentials(
        self, installation: str, base_url: str, key: str, model: str
    ) -> InstallationRecord:
        """Create or rotate the installation's credentials (part B's
        store and rotate calls). The base URL must be an HTTPS URL with
        a hostname and no userinfo, query, or fragment -- the full
        egress check runs per connection, not here; the key and model
        must be of a usable shape, and the key is kept without the white
        space around it. A failed validation raises
        before anything is written. The data-policy consent
        acknowledgement must be on the record at commit time -- the
        check and the write run under the same per-installation lock,
        so a concurrent `installation.deleted` delivery cannot land a
        credential record with no consent on it."""
        ident = installation_id(installation)
        checked = check_base_url(base_url)
        checked_key = _check_key(key)
        checked_model = check_model(model)

        def compose(current: InstallationRecord | None) -> InstallationRecord:
            if current is None or current.consent_acknowledged_at is None:
                raise InstallationStoreError(CONSENT_MISSING_AT_COMMIT)
            return replace(
                current,
                base_url=checked,
                key=checked_key,
                model=checked_model,
                updated_at=self.clock(),
            )

        record = self._write_record(ident, compose)
        assert record is not None  # this compose never answers None
        return record

    def revoke_credentials(self, installation: str) -> InstallationRecord | None:
        """Remove the installation's credentials, keeping its cap and
        consent (part B's revoke). A record it has none for is a
        no-op: nothing is written and the answer is `None` -- a revoke
        cannot materialize an empty record out of nothing."""
        ident = installation_id(installation)
        return self._write_record(
            ident,
            lambda current: (
                None
                if current is None
                else replace(
                    current, base_url="", key="", model="", updated_at=self.clock()
                )
            ),
        )

    def set_cap(self, installation: str, cap_usd: Decimal | None) -> InstallationRecord:
        """Set or clear the installation admin's daily cap (part B's
        dial). The cap, when set, must be a positive finite dollar
        amount. A record may hold a cap with no credentials: the cap is
        installation-level state in its own right."""
        ident = installation_id(installation)
        if cap_usd is not None and (
            isinstance(cap_usd, bool)
            or not isinstance(cap_usd, Decimal)
            or not cap_usd.is_finite()
            or cap_usd <= 0
        ):
            raise InstallationStoreError(
                "the installation's daily cap must be a positive dollar "
                "amount or nothing"
            )
        record = self._write_record(
            ident,
            lambda current: replace(
                self._or_blank(ident, current),
                daily_cap_usd=cap_usd,
                updated_at=self.clock(),
            ),
        )
        assert record is not None  # this compose never answers None
        return record

    def set_review_limits(
        self,
        installation: str,
        ceiling_usd: Decimal | None,
        wall_s: int | None,
    ) -> InstallationRecord:
        """Set or clear the installation's review-limit defaults (D1169):
        the per-review dollar ceiling and the review wall its repos run
        under when their own `REVIEW.md` sets none. Each is a positive
        value or nothing, and the two are written together, so the
        settings form's one submit is one write. The store keeps what
        the admin typed; the review clamps it to the operator's bounds
        when it runs, because those bounds are the operator's to move."""
        ident = installation_id(installation)
        if ceiling_usd is not None and (
            isinstance(ceiling_usd, bool)
            or not isinstance(ceiling_usd, Decimal)
            or not ceiling_usd.is_finite()
            or ceiling_usd <= 0
        ):
            raise InstallationStoreError(
                "the installation's per-review ceiling must be a positive "
                "dollar amount or nothing"
            )
        if wall_s is not None and (
            isinstance(wall_s, bool)
            or not isinstance(wall_s, int)
            or not 0 < wall_s <= MAX_REVIEW_WALL_S
        ):
            raise InstallationStoreError(
                "the installation's review wall must be a whole number of "
                f"seconds from 1 to {MAX_REVIEW_WALL_S}, or nothing"
            )
        record = self._write_record(
            ident,
            lambda current: replace(
                self._or_blank(ident, current),
                review_ceiling_usd=ceiling_usd,
                review_wall_s=wall_s,
                updated_at=self.clock(),
            ),
        )
        assert record is not None  # this compose never answers None
        return record

    def set_review_mode_cap(
        self, installation: str, cap: str | None
    ) -> InstallationRecord:
        """Set or clear the installation's review-mode cap (D1304): the
        deepest mode its repos' reviews may run in, one of
        `review_mode.MODES`, or nothing. It only lowers: the operator's
        own maximum still holds above it."""
        ident = installation_id(installation)
        if cap is not None and (not isinstance(cap, str) or cap not in MODES):
            raise InstallationStoreError(
                "the installation's review-mode cap must be one of "
                f"{', '.join(MODES)}, or nothing"
            )
        record = self._write_record(
            ident,
            lambda current: replace(
                self._or_blank(ident, current),
                review_mode_cap=cap,
                updated_at=self.clock(),
            ),
        )
        assert record is not None  # this compose never answers None
        return record

    def set_tier_floor(
        self, installation: str, floor: str | None
    ) -> InstallationRecord:
        """Set or clear the installation's model-tier floor (D1173): the
        lowest tier its repos' reviews may run on, one of
        `model_tier.TIERS`, or nothing. The store keeps the tier's name;
        which model serves it is the operator's setting."""
        ident = installation_id(installation)
        if floor is not None and (not isinstance(floor, str) or floor not in TIERS):
            raise InstallationStoreError(
                "the installation's model-tier floor must be one of "
                f"{', '.join(TIERS)}, or nothing"
            )
        record = self._write_record(
            ident,
            lambda current: replace(
                self._or_blank(ident, current),
                model_tier_floor=floor,
                updated_at=self.clock(),
            ),
        )
        assert record is not None  # this compose never answers None
        return record

    def _or_blank(
        self, ident: str, current: InstallationRecord | None
    ) -> InstallationRecord:
        """The stored record, or the empty one a first write starts
        from: no credentials, no cap, no consent, no review limits."""
        if current is not None:
            return current
        return InstallationRecord(ident, "", "", "", None, None, self.clock())

    def record_consent(
        self, installation: str, at: datetime | None = None
    ) -> InstallationRecord:
        """Record the installation admin's consent acknowledgement (D81
        §7 decision 3), now unless the caller names the moment."""
        ident = installation_id(installation)
        moment = at if at is not None else self.clock()
        record = self._write_record(
            ident,
            lambda current: replace(
                self._or_blank(ident, current),
                consent_acknowledged_at=moment,
                updated_at=self.clock(),
            ),
        )
        assert record is not None  # this compose never answers None
        return record

    def delete(self, installation: str) -> None:
        """Delete the installation's stored state -- the credentials,
        the cap and the consent together (D81 §7 decision 8): the
        `installation.deleted` webhook's call. A `<id>.json.writing` file
        a crash left mid-write can hold the whole record, so it goes too;
        the lock held here proves no writer is using it. An installation
        with neither is already deleted; so is every installation of an
        unconfigured store, which by definition holds nothing."""
        ident = installation_id(installation)
        if reason := self.broken_reason:
            raise InstallationStoreError(reason)
        if self.fernet is None:
            return
        path = self._path(ident)
        with self._process_lock(ident):
            removed = False
            for stored in (path, _temp_path(path)):
                try:
                    stored.unlink()
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise InstallationStoreError(
                        f"the installation record could not be deleted: {exc}"
                    ) from exc
                removed = True
            if removed:
                _sync_dir(path.parent)

    def sweep(
        self,
        now: datetime,
        retention_days: int,
        *,
        uninstalled: Callable[[str], bool | None],
    ) -> tuple[int, int]:
        """Delete the records of installations that are gone: the sweep
        that catches a missed `installation.deleted` webhook (D81 §7
        decision 8). Two things must hold. The record's own `updated_at`
        is older than the retention window; reviews refresh nothing, so
        this alone is also true of an installation set up once and
        reviewed every day. And `uninstalled(installation id)` answers
        True, which only a confirmed uninstall may: False (still
        installed) and None (cannot tell) both keep the record, because
        deleting a tenant's key cannot be undone. It is asked outside the
        record's lock, since it may be a network call, and the record is
        read again under the lock before it is deleted. Returns `(removed,
        skipped)`: the records deleted, and the directory entries that
        are not one of this store's records -- a leftover
        `<id>.json.writing` temp from a crash mid-write, or any stray
        file -- which are skipped and named rather than allowed to halt
        the sweep: a sweep that dies on one stray file would stop
        catching missed webhooks every boot after it. A skipped entry is
        never deleted here: this store deletes only what it wrote, and
        the boot log names the count. A record that cannot be read is
        left alone too: its age cannot be established, and it is already
        unusable."""
        if retention_days < 1:
            raise ValueError("the retention window must be at least one day")
        if not self.configured:
            return 0, 0
        horizon = now - timedelta(days=retention_days)
        removed = 0
        skipped = 0
        for path in self._record_paths():
            # The entry's whole validation sits inside the skip: any
            # name that is not a valid record name -- a crash's leftover
            # `<id>.json.writing`, a stray file, `0.json`, or an
            # over-long digit string -- is named and skipped, and never
            # halts the sweep or gets deleted (r1 review of #776,
            # Minor 2; the r2 review's residual, m2': a digit stem that
            # fails the id's other checks raised here before this).
            try:
                ident = installation_id(path.stem)
            except InstallationStoreError:
                skipped += 1
                continue
            if path.name != f"{ident}.json":
                # An operator's `5.bak` is not installation 5's record.
                skipped += 1
                continue
            with self._process_lock(ident):
                expired = self._expired(ident, horizon)
            if not expired or uninstalled(ident) is not True:
                continue
            with self._process_lock(ident):
                if not self._expired(ident, horizon):
                    continue
                try:
                    path.unlink()
                except OSError as exc:
                    raise InstallationStoreError(
                        f"the installation record could not be deleted "
                        f"during the retention sweep: {exc}"
                    ) from exc
                _sync_dir(path.parent)
                removed += 1
        return removed, skipped

    def _expired(self, ident: str, horizon: datetime) -> bool:
        """Whether the record is there, readable, and unrefreshed since
        `horizon`. Call it with the installation's lock held."""
        try:
            record = self._read(ident)
        except InstallationStoreError:
            return False
        return record is not None and record.updated_at < horizon

    def _record_paths(self) -> tuple[Path, ...]:
        try:
            entries = sorted(self.root.iterdir())
        except FileNotFoundError:
            return ()
        except OSError as exc:
            raise InstallationStoreError(
                f"the installation store could not be listed: {exc}"
            ) from exc
        return tuple(path for path in entries if path.is_file())

    def _path(self, ident: str) -> Path:
        name = f"{ident}.json"
        # Path safety by construction: `ident` is ASCII digits only, so
        # the name cannot traverse. The assertion keeps a future change
        # to `installation_id` from silently reopening this.
        assert (self.root / name).name == name
        return self.root / name

    def _read(self, ident: str) -> InstallationRecord | None:
        """The decrypted record, or None when the installation has no
        file. Every failure is named and no caller ever sees a
        fallback."""
        assert self.fernet is not None
        path = self._path(ident)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise InstallationStoreError(
                f"the installation record for {ident} could not be read: {exc}"
            ) from exc
        try:
            envelope = json.loads(raw)
        except _UNREADABLE as exc:
            raise _corrupt(ident) from exc
        if (
            not isinstance(envelope, dict)
            or envelope.get("version") != _STORE_VERSION
            or not isinstance(envelope.get("record"), str)
        ):
            raise _corrupt(ident)
        token = envelope["record"]
        try:
            payload = json.loads(self.fernet.decrypt(token.encode("ascii")))
        except InvalidToken:
            raise InstallationStoreError(
                f"the installation record for {ident} did not decrypt under "
                f"{ENV_STORE_KEY}: the key is wrong or the record is corrupt"
            ) from None
        except _UNREADABLE as exc:
            raise _corrupt(ident) from exc
        except OSError as exc:
            raise InstallationStoreError(
                f"the installation record for {ident} could not be read: {exc}"
            ) from exc
        return _decode(ident, payload)

    def _write_record(
        self,
        ident: str,
        compose: Callable[[InstallationRecord | None], InstallationRecord | None],
    ) -> InstallationRecord | None:
        """Read-modify-write one record under its per-installation
        `fcntl.flock`: the composed record replaces the stored one
        atomically, and two writers -- the service process and, from
        part B on, the settings page's process -- cannot lose an update
        or resurrect a deleted record under each other. A compose that
        answers None writes nothing and the method answers None -- the
        no-op revoke's shape, decided inside the lock so a concurrent
        writer's record cannot be resurrected or lost by a pre-check
        outside it. A store that cannot encrypt -- unconfigured or
        broken -- refuses the write with the named reason."""
        if reason := self.broken_reason:
            raise InstallationStoreError(reason)
        if self.fernet is None:
            raise InstallationStoreError(STORE_BROKEN)
        with self._process_lock(ident):
            current = self._read(ident)
            record = compose(current)
            if record is None:
                return None
            path = self._path(ident)
            payload = {
                "base_url": record.base_url,
                "key": record.key,
                "model": record.model,
                "daily_cap_usd": (
                    None if record.daily_cap_usd is None else str(record.daily_cap_usd)
                ),
                "consent_acknowledged_at": _iso_or_none(record.consent_acknowledged_at),
                "updated_at": record.updated_at.isoformat(),
                "review_ceiling_usd": (
                    None
                    if record.review_ceiling_usd is None
                    else str(record.review_ceiling_usd)
                ),
                "review_wall_s": record.review_wall_s,
                "model_tier_floor": record.model_tier_floor,
                "review_mode_cap": record.review_mode_cap,
            }
            envelope = json.dumps(
                {
                    "version": _STORE_VERSION,
                    "record": self.fernet.encrypt(
                        json.dumps(payload).encode("utf-8")
                    ).decode("ascii"),
                }
            )
            tmp = _temp_path(path)
            try:
                make_private_dirs(path.parent)
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(envelope)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, path)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)
                raise InstallationStoreError(
                    f"the installation record for {ident} could not be written: {exc}"
                ) from exc
            _sync_dir(path.parent)
            return record


STORE_BROKEN = "the installation store is not configured"


def store_root(state_dir: Path) -> Path:
    """The store's directory on the state volume:
    `<state root>/installations/`."""
    return state_dir / "installations"


def _temp_path(path: Path) -> Path:
    """The file a record is written to before it is renamed into place."""
    return path.with_name(f"{path.name}.writing")


# What decoding and parsing a damaged record can raise: the decode errors
# are `ValueError`s, and nesting past the parser's limit is not.
_UNREADABLE = (ValueError, RecursionError)


def _records_without_key(root: Path) -> str:
    """Why a store with no key is broken: it holds records, or cannot be
    listed, which is no evidence that it holds none. Empty when it does
    hold none."""
    try:
        if not any(path.is_file() for path in root.iterdir()):
            return ""
        found = "holds records"
    except FileNotFoundError:
        return ""
    except OSError as exc:
        found = f"could not be listed ({type(exc).__name__})"
    return (
        f"{ENV_STORE_KEY} is not set, but the installation store on the state "
        f"volume {found}; reviews fail closed until the key is restored"
    )


def check_base_url(raw: str) -> str:
    """The tenant-supplied base URL as the store keeps it: HTTPS, a
    hostname, no userinfo, query or fragment, no character a request line
    cannot carry, and within the length bound. The per-connection egress
    check (`egress.py`) is the other half; this check keeps an unusable URL
    out of the store, and the settings page runs it at intake."""
    if not raw or len(raw) > _MAX_URL_CHARS:
        raise InstallationStoreError(
            f"the installation's endpoint base URL must be 1 to "
            f"{_MAX_URL_CHARS} characters"
        )
    if any(char.isspace() or not char.isprintable() for char in raw):
        raise InstallationStoreError(
            "the installation's endpoint base URL must not hold a space or a "
            "control character"
        )
    try:
        parts = urlsplit(raw)
    except ValueError:
        raise InstallationStoreError(
            "the installation's endpoint base URL is not a usable URL"
        ) from None
    if parts.scheme != "https":
        raise InstallationStoreError(
            "the installation's endpoint base URL must be an https:// URL"
        )
    if not parts.hostname:
        raise InstallationStoreError(
            "the installation's endpoint base URL must name a host"
        )
    if parts.username is not None or parts.password is not None:
        raise InstallationStoreError(
            "the installation's endpoint base URL must not carry userinfo"
        )
    if not parts.path.isascii():
        raise InstallationStoreError(
            "the installation's endpoint base URL must have an ASCII path"
        )
    if "?" in raw or "#" in raw:
        raise InstallationStoreError(
            "the installation's endpoint base URL must not carry a query or a fragment"
        )
    return raw


def _check_key(raw: str) -> str:
    try:
        return usable_key(raw)
    except ValueError as exc:
        raise InstallationStoreError(f"the installation's API key: {exc}") from None


def check_model(raw: str) -> str:
    if (
        not raw
        or len(raw) > _MAX_MODEL_CHARS
        or any(char.isspace() or ord(char) < 0x21 or ord(char) == 0x7F for char in raw)
    ):
        raise InstallationStoreError(
            "the installation's chosen model must be a model id of 1 to "
            f"{_MAX_MODEL_CHARS} visible characters"
        )
    return raw


def _iso_or_none(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _corrupt(ident: str) -> InstallationStoreError:
    return InstallationStoreError(
        f"the installation record for {ident} is corrupt: not a document "
        "this store wrote"
    )


def _decode(ident: str, payload: object) -> InstallationRecord:
    """The decrypted payload as a record, refusing a document whose
    shape the store does not write."""
    if (
        not isinstance(payload, dict)
        or not set(_PAYLOAD_FIELDS) <= set(payload)
        or not set(payload) <= set(_PAYLOAD_FIELDS) | set(_OPTIONAL_PAYLOAD_FIELDS)
    ):
        raise InstallationStoreError(
            f"the installation record for {ident} is corrupt: not a "
            "document this store wrote"
        )
    cap = _decode_cap(payload["daily_cap_usd"])
    consent = _decode_time(payload["consent_acknowledged_at"], ident, "consent")
    updated = _decode_time(payload["updated_at"], ident, "updated_at")
    if updated is None:
        # updated_at is written on every record; its absence is corruption.
        raise _corrupt(ident)
    for field_name in ("base_url", "key", "model"):
        value = payload[field_name]
        if not isinstance(value, str):
            raise InstallationStoreError(
                f"the installation record for {ident} is corrupt: not a "
                "document this store wrote"
            )
    return InstallationRecord(
        ident,
        payload["base_url"],
        payload["key"],
        payload["model"],
        cap,
        consent,
        updated,
        _decode_cap(payload.get("review_ceiling_usd")),
        _decode_wall(payload.get("review_wall_s")),
        _decode_tier(payload.get("model_tier_floor")),
        _decode_mode(payload.get("review_mode_cap")),
    )


def _decode_cap(raw: object) -> Decimal | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        )
    try:
        cap = Decimal(raw)
    except InvalidOperation:
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        ) from None
    if not cap.is_finite() or cap <= 0:
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        )
    return cap


def _decode_tier(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or raw not in TIERS:
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        )
    return raw


def _decode_mode(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or raw not in MODES:
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        )
    return raw


def _decode_wall(raw: object) -> int | None:
    if raw is None:
        return None
    if (
        isinstance(raw, bool)
        or not isinstance(raw, int)
        or not 0 < raw <= MAX_REVIEW_WALL_S
    ):
        raise InstallationStoreError(
            "the installation record is corrupt: not a document this store wrote"
        )
    return raw


def _decode_time(raw: object, ident: str, what: str) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InstallationStoreError(
            f"the installation record for {ident} is corrupt: not a "
            "document this store wrote"
        )
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        raise InstallationStoreError(
            f"the installation record for {ident} is corrupt: not a "
            "document this store wrote"
        ) from None
    if moment.tzinfo is None:
        raise InstallationStoreError(
            f"the installation record for {ident} is corrupt: not a "
            "document this store wrote"
        )
    return moment


def _sync_dir(path: Path) -> None:
    """The rename's or the unlink's directory entry, synced so a crash
    cannot undo a change the caller was told was made."""
    try:
        sync_dir(path)
    except OSError as exc:
        raise ChangeNotConfirmedError(CHANGE_NOT_CONFIRMED) from exc
