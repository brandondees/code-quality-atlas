# SPDX-License-Identifier: MIT
"""Mint short-lived GitHub App installation tokens in the controller.

Flow (https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation):
sign an RS256 JWT with the App private key (`iss` = App ID, lifetime <= 10
minutes), then `POST /app/installations/{id}/access_tokens`. The request
asks for read permissions and, when given, a single repository, so the
token is narrower than whatever the App itself was granted. A response
granting a non-read permission is refused, except a ``write`` on a
permission named in ``writable`` (the service poster passes
``pull_requests`` so it can create one COMMENT review).

Tokens are cached until `REFRESH_MARGIN_S` before their `expires_at`. The
private key and every token stay inside this object: they are exposed only
through `secrets()`, which feeds the redactor, and never appear in an
error message.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import jwt

from atlas_reviewer.http import HttpResponse, Transport, known_answer, safe_url
from atlas_reviewer.ports import BoundaryError, Clock

_monotonic = time.monotonic


class MintError(BoundaryError):
    """A token mint that GitHub refused. ``response`` is the HTTP result,
    so the caller can tell a rate limit from an auth failure."""

    def __init__(self, message: str, response: HttpResponse) -> None:
        super().__init__(message)
        self.response = response


class PermissionRefusedError(BoundaryError):
    """A mint whose token came back without a write the caller asked for
    -- the App does not grant the permission, and retrying cannot change
    that. A subclass of `BoundaryError`, so every existing handler keeps
    working; the status layer's check-run tier reads the subtype to tell
    this permanent refusal from a mint response it merely failed to
    read."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


API_URL = "https://api.github.com"
JWT_BACKDATE_S = 60
JWT_LIFETIME_S = 540
REFRESH_MARGIN_S = 300
READ_PERMISSIONS: Mapping[str, str] = {
    "contents": "read",
    "checks": "read",
    "actions": "read",
    "pull_requests": "read",
    # The collaborator-permission lookup behind the requester policy's
    # `permission:` entries (issue #1052) rides the repository Metadata
    # read every App installation already holds; naming it in the mint
    # keeps the request explicit about what the token is for.
    "metadata": "read",
}
# The reads a review can do without (D1254): CI check runs and workflow
# logs, and the issue-thread comments. An installation that was not
# granted one of them answers the whole mint with 422, so a mint that
# names them as optional retries once without them; the readers behind
# them already degrade to a named omission on the 403 they then get.
OPTIONAL_READS = frozenset({"checks", "actions", "issues"})
# Creating a pull-request review requires write. Write on a GitHub App
# permission includes read on that same permission.
POST_PERMISSIONS: Mapping[str, str] = {"pull_requests": "write"}
POST_WRITABLE = frozenset({"pull_requests"})
# The status layer's check-run tier (issue #910) asks for `checks: write`
# from the same installation: the App's documented grant names
# `pull_requests: write` as the only write (`deploy-service.md`), so this
# mint is expected to be refused until the App grants it, and the status
# publisher degrades to its comment path on that refusal. A mint that
# *is* served upgrades the tier without any setting.
STATUS_CHECK_PERMISSIONS: Mapping[str, str] = {"checks": "write"}
STATUS_CHECK_WRITABLE = frozenset({"checks"})
# The posting token's own scope stays pull_requests only; the diff the
# placements are built from is GitHub's comparison endpoint, whose
# fine-grained permission is Contents read -- a different token asks for
# exactly that, from the same App installation (the App itself already
# grants contents read for the parent's read-token mint), so a private
# repository's inline comments do not depend on the posting token's
# scope (docs.github.com, "Permissions required for fine-grained
# personal access tokens", the Contents table's compare row).
DIFF_READ_PERMISSIONS: Mapping[str, str] = {"contents": "read"}

Encoder = Callable[[Mapping[str, Any], str], str]


def normalize_pem_key(raw: str) -> str:
    """A private key as the PEM signer needs it: an env store that cannot
    hold newlines delivers the key with literal ``\n`` sequences, which
    are replaced when the raw value has none of the real ones. The one
    home for this shape, used by the poster, the CLI and the head-change
    classifier alike, so the three cannot drift."""
    return raw.replace("\\n", "\n") if "\n" not in raw else raw


def rs256(claims: Mapping[str, Any], key: str) -> str:
    return jwt.encode(dict(claims), key, algorithm="RS256")


@dataclass(frozen=True)
class _Cached:
    token: str
    expires_at: datetime


class AppInstallationTokens:
    """A `TokenSource` for one installation, optionally one repository."""

    def __init__(
        self,
        transport: Transport,
        clock: Clock,
        *,
        app_id: str,
        private_key: str,
        installation_id: int,
        permissions: Mapping[str, str] = READ_PERMISSIONS,
        repositories: Sequence[str] = (),
        writable: frozenset[str] = frozenset(),
        optional: frozenset[str] = frozenset(),
        api_url: str = API_URL,
        encode: Encoder = rs256,
        timeout_s: float = 30.0,
    ) -> None:
        if not (app_id.isascii() and app_id.isdigit()):
            raise ValueError("GitHub App ID must be numeric")
        if installation_id < 1:
            raise ValueError("installation id must be positive")
        if any(
            level != "read" and not (level == "write" and name in writable)
            for name, level in permissions.items()
        ):
            raise ValueError("only read permissions may be requested")
        self._transport, self._clock = transport, clock
        self._app_id, self._key = app_id, private_key
        self._installation_id = installation_id
        self._permissions = dict(permissions)
        self._writable = frozenset(writable)
        self._optional = frozenset(optional) & {
            name for name, level in permissions.items() if level == "read"
        }
        self._dropped: frozenset[str] = frozenset()
        self._repositories = tuple(repositories)
        self._api_url = api_url.rstrip("/")
        self._encode, self._timeout_s = encode, timeout_s
        # Per thread. Workers share one token source, and one worker's
        # deadline must not shorten another's mint.
        self._timeout_override = threading.local()
        self._cached: _Cached | None = None
        self._minted: list[str] = []
        self._lock = threading.Lock()

    def limit_timeout(self, seconds: float) -> None:
        """The next `token()` on this thread waits at most ``seconds``:
        for another thread's mint to release the shared lock, and then
        for its own mint with what the wait left. The poster's attempt
        deadline is what passes this in. The lock wait is bounded by it;
        the remainder is the mint's socket timeout, which bounds each
        socket operation and not the mint's whole exchange. Another
        thread keeps its own value."""
        self._timeout_override.seconds = max(0.0, seconds)

    def _mint_timeout(self) -> float:
        override = getattr(self._timeout_override, "seconds", None)
        if override is None:
            return self._timeout_s
        return override

    def _acquire(self) -> None:
        """Take the mint lock. A thread that called `limit_timeout` waits
        for a held lock at most that long, is refused when the wait runs
        out, and keeps only the remainder for its own mint. A thread with
        no limit waits as long as the holder takes."""
        if self._lock.acquire(blocking=False):
            return
        override = getattr(self._timeout_override, "seconds", None)
        if override is None:
            self._lock.acquire()
            return
        started = _monotonic()
        if not self._lock.acquire(timeout=min(override, threading.TIMEOUT_MAX)):
            raise BoundaryError(
                "GitHub App token mint: timed out waiting for another mint"
            )
        self._timeout_override.seconds = max(0.0, override - (_monotonic() - started))

    def token(self) -> str:
        try:
            self._acquire()
            try:
                if self._cached is None or self._stale(self._cached):
                    self._cached = self._mint()
                    self._minted.append(self._cached.token)
                return self._cached.token
            finally:
                self._lock.release()
        finally:
            if hasattr(self._timeout_override, "seconds"):
                del self._timeout_override.seconds

    @property
    def dropped(self) -> frozenset[str]:
        """The optional reads the installation refused and later mints
        leave out (D1254); empty when every requested read was served."""
        return self._dropped

    def secrets(self) -> tuple[str, ...]:
        with self._lock:
            return (self._key, *self._minted)

    def _stale(self, cached: _Cached) -> bool:
        margin = timedelta(seconds=REFRESH_MARGIN_S)
        return cached.expires_at - self._clock.now() <= margin

    def _jwt(self) -> str:
        now = int(self._clock.now().timestamp())
        claims = {
            "iat": now - JWT_BACKDATE_S,
            "exp": now + JWT_LIFETIME_S,
            "iss": self._app_id,
        }
        try:
            return self._encode(claims, self._key)
        except Exception as exc:  # noqa: BLE001 -- key errors must not echo the key
            raise BoundaryError(
                f"could not sign the GitHub App JWT ({type(exc).__name__})"
            ) from None

    def _mint(self) -> _Cached:
        """One mint. A 422 -- the installation was not granted a permission
        the body names -- is retried once without the optional reads still
        in it (D1254), and they stay left out of every later mint: the
        grant does not change mid-process, and a second 422 per mint would
        only repeat the refusal."""
        try:
            return self._mint_with(self._requested(self._dropped))
        except MintError as exc:
            remaining = self._optional - self._dropped
            if exc.response.status != 422 or not remaining:
                raise
            # Recorded only once the retry is served: a 422 for another
            # cause (a repository the installation cannot reach) fails the
            # retry too, and must not leave the reads dropped after the
            # cause is fixed.
            cached = self._mint_with(self._requested(self._dropped | remaining))
            self._dropped = self._dropped | remaining
            return cached

    def _requested(self, dropped: frozenset[str]) -> dict[str, str]:
        return {
            name: level
            for name, level in self._permissions.items()
            if name not in dropped
        }

    def _mint_with(self, permissions: Mapping[str, str]) -> _Cached:
        url = f"{self._api_url}/app/installations/{self._installation_id}/access_tokens"
        body: dict[str, Any] = {"permissions": dict(permissions)}
        if self._repositories:
            body["repositories"] = list(self._repositories)
        headers = {
            "Authorization": f"Bearer {self._jwt()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "code-quality-atlas-reviewer",
            "Content-Type": "application/json",
        }
        try:
            resp = self._transport.request(
                "POST", url, headers, json.dumps(body).encode(), self._mint_timeout()
            )
        except BoundaryError as exc:
            # The status alone decides what a refused mint means.
            resp = known_answer(exc)
        if resp.status != 201:
            raise MintError(
                f"GitHub App token mint: HTTP {resp.status} for {safe_url(url)}",
                resp,
            )
        return self._parse(resp.body, permissions)

    def _parse(self, raw: bytes, permissions: Mapping[str, str]) -> _Cached:
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BoundaryError("GitHub App token mint returned non-JSON") from None
        if not isinstance(data, dict):
            raise BoundaryError("GitHub App token mint returned a non-object")
        token, expires = data.get("token"), data.get("expires_at")
        if not isinstance(token, str) or not token or not isinstance(expires, str):
            raise BoundaryError("GitHub App token mint lacks token or expires_at")
        granted = data.get("permissions")
        _require_read_only(granted, self._writable)
        missing = sorted(
            name
            for name, level in permissions.items()
            if level == "write"
            and (not isinstance(granted, dict) or granted.get(name) != "write")
        )
        if missing:
            raise PermissionRefusedError(
                f"minted token did not grant {', '.join(missing)}=write"
            )
        return _Cached(token, _expiry(expires, self._clock.now()))


def _require_read_only(granted: object, writable: frozenset[str] = frozenset()) -> None:
    if not isinstance(granted, dict):
        raise BoundaryError("GitHub App token mint did not report its permissions")
    accepted = {
        name for name, level in granted.items() if level == "write" and name in writable
    }
    extra = sorted(
        name
        for name, level in granted.items()
        if level != "read" and name not in accepted
    )
    if extra:
        raise BoundaryError(f"minted token is not read-only: {', '.join(extra)}")


def _expiry(raw: str, now: datetime) -> datetime:
    try:
        expires = datetime.fromisoformat(raw)
    except ValueError:
        raise BoundaryError("GitHub App token expires_at is not ISO 8601") from None
    if expires.tzinfo is None or expires <= now:
        raise BoundaryError("GitHub App token expires_at is naive or already past")
    return expires
