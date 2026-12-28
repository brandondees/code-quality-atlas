# SPDX-License-Identifier: MIT
"""GitHub App installation tokens: minted in-process, read-only, cached until
shortly before expiry, and the key never leaks into an error."""

import json
import threading
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from atlas_reviewer.fakes import StaticToken
from atlas_reviewer.github_auth import READ_PERMISSIONS, AppInstallationTokens
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.redact import Redactor

from .helpers import NOW, UNREADABLE_BODIES, FakeClock, cut_answer, fake_token

KEY = "-----BEGIN PRIVATE KEY-----\nfake-key-material\n-----END PRIVATE KEY-----"
URL = "https://api.github.com/app/installations/42/access_tokens"


class Minter:
    """Answers each mint with a fresh token expiring `ttl_s` after the clock."""

    def __init__(self, clock, ttl_s=3600, status=201, permissions=None, body=None):
        self.clock, self.ttl_s, self.status = clock, ttl_s, status
        self.permissions = permissions or dict(READ_PERMISSIONS)
        self.body = body
        self.requests = []
        self.timeouts = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.requests.append((method, url, dict(headers), json.loads(body)))
        self.timeouts.append(timeout_s)
        token = fake_token(f"ghs_{len(self.requests)}")
        expires = (self.clock.now() + timedelta(seconds=self.ttl_s)).isoformat()
        payload = self.body or {
            "token": token,
            "expires_at": expires,
            "permissions": self.permissions,
        }
        return HttpResponse(self.status, {}, json.dumps(payload).encode())


def tokens(transport, clock, encode=lambda claims, key: "signed-jwt", **kw):
    return AppInstallationTokens(
        transport, clock, app_id="5648875", private_key=KEY, installation_id=42,
        encode=encode, **kw,
    )  # fmt: skip


def test_mint_requests_read_only_permissions_for_one_repository():
    clock = FakeClock()
    t = Minter(clock)
    token = tokens(t, clock, repositories=("example-app",)).token()
    method, url, headers, body = t.requests[0]
    assert (method, url) == ("POST", URL)
    assert headers["Authorization"] == "Bearer signed-jwt"
    assert body == {
        "permissions": dict(READ_PERMISSIONS),
        "repositories": ["example-app"],
    }
    assert token.startswith("ghs_1")


def test_token_is_cached_until_five_minutes_before_expiry():
    clock = FakeClock()
    t = Minter(clock, ttl_s=3600)
    source = tokens(t, clock)
    first = source.token()
    clock.advance(3600 - 301)
    assert source.token() == first
    assert len(t.requests) == 1
    clock.advance(1)
    second = source.token()
    assert second != first
    assert len(t.requests) == 2
    assert source.secrets() == (KEY, first, second)


def test_jwt_claims_are_backdated_and_short_lived():
    seen = {}

    def encode(claims, key):
        seen.update(claims, key=key)
        return "signed-jwt"

    clock = FakeClock()
    tokens(Minter(clock), clock, encode=encode).token()
    now = int(NOW.timestamp())
    assert seen == {"iat": now - 60, "exp": now + 540, "iss": "5648875", "key": KEY}


def test_real_rs256_signature_verifies_with_the_public_key():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    clock = FakeClock()
    t = Minter(clock)
    AppInstallationTokens(
        t, clock, app_id="5648875", private_key=pem, installation_id=42
    ).token()
    signed = t.requests[0][2]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(
        signed,
        private.public_key(),
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "5648875"
    assert claims["exp"] - claims["iat"] == 600


def test_signing_failure_names_the_error_type_not_the_key():
    clock = FakeClock()
    with pytest.raises(BoundaryError) as info:
        AppInstallationTokens(
            Minter(clock), clock, app_id="1", private_key=KEY, installation_id=42
        ).token()
    assert "could not sign the GitHub App JWT" in str(info.value)
    assert "fake-key-material" not in str(info.value)
    assert info.value.__cause__ is None


@pytest.mark.parametrize(
    "minter,match",
    [
        ({"status": 401}, "HTTP 401"),
        ({"permissions": {"contents": "write", "checks": "read"}}, "not read-only: contents"),
        ({"body": {"token": "t", "expires_at": "2026-11-07T00:00:00Z"}}, "did not report"),
        ({"body": {"expires_at": "2026-11-07T00:00:00Z", "permissions": {}}}, "lacks token"),
        ({"body": {"token": "t", "expires_at": "soon", "permissions": {}}}, "not ISO 8601"),
        ({"body": {"token": "t", "expires_at": "2026-11-07T00:00:00", "permissions": {}}},
         "naive or already past"),
        ({"ttl_s": -1}, "naive or already past"),
    ],
)  # fmt: skip
def test_mint_failures_are_refused(minter, match):
    clock = FakeClock()
    with pytest.raises(BoundaryError, match=match):
        tokens(Minter(clock, **minter), clock).token()


@pytest.mark.parametrize(
    "raw", [b"<html>", b"[]", b'{"a": "\xff"}', *UNREADABLE_BODIES]
)
def test_unparseable_mint_responses_are_refused(raw):
    class Raw:
        def request(self, *args, **kwargs):
            return HttpResponse(201, {}, raw)

    with pytest.raises(BoundaryError, match="GitHub App token mint returned"):
        tokens(Raw(), FakeClock()).token()


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"app_id": "abc"}, "numeric"),
        # str.isdigit() alone passes a superscript digit (D1247, CQA006).
        ({"app_id": "\u00b2"}, "numeric"),
        ({"installation_id": 0}, "positive"),
        ({"permissions": {"contents": "write"}}, "only read"),
    ],
)
def test_bad_configuration_is_refused_before_any_request(kwargs, match):
    base = {"app_id": "1", "private_key": KEY, "installation_id": 42}
    with pytest.raises(ValueError, match=match):
        AppInstallationTokens(Minter(FakeClock()), FakeClock(), **{**base, **kwargs})


def test_minted_tokens_reach_the_redactor_as_they_are_minted():
    clock = FakeClock()
    source = tokens(Minter(clock), clock)
    redactor = Redactor((), sources=(source.secrets,))
    token = source.token()
    scrubbed = redactor(f"log line with {token} and {KEY}")
    assert token not in scrubbed.text
    assert "fake-key-material" not in scrubbed.text
    assert scrubbed.redaction_count == 2


def test_static_token_is_a_token_source():
    assert StaticToken("abc").token() == "abc"


def test_pull_request_write_is_minted_only_when_the_caller_accepts_it():
    clock = FakeClock()
    transport = Minter(clock, permissions={"pull_requests": "write"})
    source = tokens(
        transport,
        clock,
        permissions={"pull_requests": "write"},
        writable=frozenset({"pull_requests"}),
    )
    assert source.token().startswith("ghs_")
    assert transport.requests[0][3]["permissions"] == {"pull_requests": "write"}
    with pytest.raises(ValueError, match="only read"):
        tokens(
            Minter(clock),
            clock,
            permissions={"pull_requests": "write"},
        )
    broader = Minter(clock, permissions={"pull_requests": "write", "contents": "write"})
    with pytest.raises(BoundaryError, match="not read-only: contents"):
        tokens(
            broader,
            clock,
            permissions={"pull_requests": "write"},
            writable=frozenset({"pull_requests"}),
        ).token()
    dropped = Minter(clock, permissions={"pull_requests": "read"})
    with pytest.raises(BoundaryError, match="did not grant pull_requests=write"):
        tokens(
            dropped,
            clock,
            permissions={"pull_requests": "write"},
            writable=frozenset({"pull_requests"}),
        ).token()


# --- the shared mint lock and a worker's limit (issue #667) ----------------


def _on_a_thread(call):
    """Start `call` on a second thread; the list holds its result or the
    exception it raised once the thread has ended."""
    done: list[object] = []

    def body() -> None:
        try:
            done.append(call())
        except BoundaryError as exc:
            done.append(exc)

    thread = threading.Thread(target=body, daemon=True)
    thread.start()
    return thread, done


def test_a_limited_worker_is_refused_when_the_mint_lock_outlasts_its_limit():
    """Another thread holds the mint lock for longer than this worker's
    limit: `token()` raises instead of waiting on, sends no mint, and
    clears the worker's limit. A mutant that waits without a bound never
    returns here, so the join times out with nothing recorded."""
    clock = FakeClock()
    minter = Minter(clock)
    source = tokens(minter, clock)

    def limited():
        source.limit_timeout(0.05)
        try:
            return source.token()
        finally:
            assert not hasattr(source._timeout_override, "seconds")

    with source._lock:
        thread, done = _on_a_thread(limited)
        thread.join(timeout=5.0)
        assert len(done) == 1 and isinstance(done[0], BoundaryError), done
        assert "timed out waiting for another mint" in str(done[0])
    assert minter.requests == []
    # The refused wait did not leave the lock held.
    assert source.token().startswith("ghs_")


def test_a_worker_with_no_limit_waits_for_the_mint_lock():
    """No `limit_timeout` on the thread: `token()` waits for the holder
    and then mints. A mutant that bounds every wait by the default
    timeout still passes this; one that refuses a held lock outright
    records a BoundaryError before the release."""
    clock = FakeClock()
    minter = Minter(clock)
    source = tokens(minter, clock)
    with source._lock:
        thread, done = _on_a_thread(source.token)
        thread.join(timeout=0.2)
        assert thread.is_alive() and done == []
    thread.join(timeout=5.0)
    assert len(done) == 1 and str(done[0]).startswith("ghs_"), done
    assert minter.timeouts == [30.0]


def test_the_wait_for_the_mint_lock_comes_out_of_the_workers_limit(monkeypatch):
    """A limited worker that waited 2s of its 5s for the lock mints with
    the 3s left as its socket timeout, not with the whole 5s. A
    mutant that keeps the whole limit for the mint passes 5.0."""
    clock = FakeClock()
    minter = Minter(clock)
    source = tokens(minter, clock)
    waiting = threading.Event()
    readings = iter((100.0, 102.0))

    def monotonic() -> float:
        waiting.set()
        return next(readings)

    monkeypatch.setattr("atlas_reviewer.github_auth._monotonic", monotonic)

    def limited():
        source.limit_timeout(5.0)
        return source.token()

    with source._lock:
        thread, done = _on_a_thread(limited)
        assert waiting.wait(timeout=5.0)
    thread.join(timeout=5.0)
    assert len(done) == 1 and str(done[0]).startswith("ghs_"), done
    assert minter.timeouts == [3.0]


def test_a_negative_mint_limit_is_clamped_to_zero():
    """`limit_timeout(-1)` then one mint: the transport is handed a
    timeout of 0.0, not -1. The clamp guards the method
    itself: its one caller today, `ReviewPoster._request`, refuses a
    spent deadline before calling it, so no current caller passes a
    negative value. Without the clamp -1 reaches the transport."""
    clock = FakeClock()
    seen: list[float] = []

    class TimedMinter(Minter):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            seen.append(timeout_s)
            return super().request(method, url, headers, body, timeout_s, max_bytes)

    source = tokens(TimedMinter(clock), clock)
    source.limit_timeout(-1)
    source.token()
    assert seen == [0.0]


class GrantMinter(Minter):
    """Answers 422 to a mint naming any permission outside `granted`, the
    way GitHub refuses a token request for a permission the installation
    was never given."""

    def __init__(self, clock, granted):
        super().__init__(clock)
        self.granted = set(granted)

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        asked = json.loads(body)["permissions"]
        self.permissions = dict(asked)
        response = super().request(method, url, headers, body, timeout_s, max_bytes)
        if set(asked) - self.granted:
            return HttpResponse(422, {}, b'{"message": "not granted"}')
        return response


def test_a_refused_optional_read_is_dropped_and_the_mint_retried_once():
    """D1254: an installation without `checks`/`actions` read answers the
    whole mint with 422. With those reads optional, the mint is retried
    once without them, and later mints leave them out instead of asking
    again. Kills the no-retry mutant and the retry-every-mint mutant."""
    from atlas_reviewer.github_auth import OPTIONAL_READS

    clock = FakeClock()
    t = GrantMinter(clock, {"contents", "pull_requests", "metadata"})
    source = tokens(t, clock, optional=OPTIONAL_READS)
    assert source.token().startswith("ghs_2")
    assert [set(r[3]["permissions"]) for r in t.requests] == [
        set(READ_PERMISSIONS),
        {"contents", "pull_requests", "metadata"},
    ]
    assert source.dropped == frozenset({"checks", "actions"})
    clock.advance(3600)
    source.token()
    assert set(t.requests[-1][3]["permissions"]) == {
        "contents",
        "pull_requests",
        "metadata",
    }
    assert len(t.requests) == 3


def test_a_422_whose_body_was_cut_still_drops_the_optional_reads():
    """The status is the whole answer to a mint, so the fallback does not
    depend on the error body arriving."""
    from atlas_reviewer.github_auth import OPTIONAL_READS

    class Cut(GrantMinter):
        def request(self, *args, **kw):
            answer = super().request(*args, **kw)
            if answer.status == 422:
                raise cut_answer(422)
            return answer

    clock = FakeClock()
    t = Cut(clock, {"contents", "pull_requests", "metadata"})
    source = tokens(t, clock, optional=OPTIONAL_READS)
    assert source.token().startswith("ghs_2")
    assert source.dropped == frozenset({"checks", "actions"})


def test_a_refused_required_read_still_fails_the_mint():
    """Only the optional reads are dropped: an installation missing
    `contents` fails the mint after the one retry, and a token source with
    nothing optional does not retry at all."""
    from atlas_reviewer.github_auth import OPTIONAL_READS, MintError

    clock = FakeClock()
    t = GrantMinter(clock, {"pull_requests", "metadata"})
    refused = tokens(t, clock, optional=OPTIONAL_READS)
    with pytest.raises(MintError):
        refused.token()
    assert len(t.requests) == 2
    # A 422 on both attempts is not a missing optional read: nothing stays
    # dropped, so the next mint asks for every read again.
    assert refused.dropped == frozenset()
    with pytest.raises(MintError):
        refused.token()
    assert set(t.requests[2][3]["permissions"]) == set(READ_PERMISSIONS)
    plain = GrantMinter(clock, {"contents", "pull_requests", "metadata"})
    with pytest.raises(MintError):
        tokens(plain, clock).token()
    assert len(plain.requests) == 1


def test_a_non_422_mint_failure_is_not_retried_without_the_optional_reads():
    from atlas_reviewer.github_auth import OPTIONAL_READS, MintError

    clock = FakeClock()
    t = Minter(clock, status=500)
    source = tokens(t, clock, optional=OPTIONAL_READS)
    with pytest.raises(MintError):
        source.token()
    assert len(t.requests) == 1
    assert source.dropped == frozenset()
