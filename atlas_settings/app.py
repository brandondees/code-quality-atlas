# SPDX-License-Identifier: MIT
"""The settings page's request handling (D90): routes, sessions, CSRF,
rate limits, the admin and gate re-verifications, and the write actions
that all go through part A's store API.

Only POST changes state, and every POST is a form post carrying the
session's CSRF token; GET never writes. The request handler applies the
decided security headers to every response, and any refusal is a fixed
phrase — no submitted value is echoed back except, escaped and in the
field it was typed in, the non-secret ones of a refused submit: the
endpoint, the model, the cap and the two limits."""

from __future__ import annotations

import dataclasses
import hmac
import urllib.parse
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from atlas_reviewer import egress
from atlas_reviewer.http import usable_key
from atlas_reviewer.installation_store import (
    STORE_BROKEN,
    ChangeNotConfirmedError,
    InstallationRecord,
    InstallationStore,
    InstallationStoreError,
)
from atlas_reviewer.model_tier import TIERS
from atlas_reviewer.review_mode import MODES
from atlas_reviewer.tenant_provider import PricingUnknownError
from atlas_settings import checks, pages
from atlas_settings.audit import AuditLog
from atlas_settings.config import (
    CapRejectedError,
    LimitsRejectedError,
    SettingsConfig,
    parse_daily_cap,
    parse_review_limits,
)
from atlas_settings.github import (
    GitHubClient,
    GitHubLoginChanged,
    GitHubRefused,
    GitHubUser,
    InstallationAccount,
    new_login_challenge,
)
from atlas_settings.phrases import (
    ADMIN_REFUSED,
    CAP_CLEARED,
    CAP_SAVED_PREFIX,
    CONSENT_REFUSED,
    CONSENT_SAVED,
    CONSENT_UNCHECKED,
    CREDENTIALS_REVOKED,
    CREDENTIALS_SAVED,
    CSRF_REFUSED,
    DELETE_CONFIRM_WORD,
    DELETE_MISMATCH,
    ENDPOINT_REFUSED_PREFIX,
    GATE_REFUSED,
    GITHUB_CHECK_FAILED,
    KEY_REFUSED,
    KEY_REFUSED_PREFIX,
    LIMITS_SAVED,
    LOGIN_CHANGED,
    LOGIN_FAILED,
    MODE_CAP_REFUSED,
    MODE_CAP_SAVED,
    MODEL_REFUSED_PREFIX,
    RATE_LIMITED,
    SESSION_EXPIRED,
    STORE_REFUSED_PREFIX,
    STORE_UNREAD_PREFIX,
    TIER_FLOOR_REFUSED,
    TIER_FLOOR_SAVED,
)
from atlas_settings.ratelimit import RateLimiter
from atlas_settings.sessions import (
    PRE_LOGIN_TTL_S,
    Session,
    SessionError,
    SessionStore,
    cleared_cookie_header,
    cookie_header,
)

# Rate limits (D90): sign-in per IP, writes per session and per IP. The two
# halves of a sign-in count apart (issue #1342), or starting ten would
# refuse the tenth its end.
LOGIN_LIMIT = 10
LOGIN_WINDOW_S = 300.0
WRITE_SESSION_LIMIT = 30
WRITE_IP_LIMIT = 120
WRITE_WINDOW_S = 300.0
# The bounded request body: the page's forms are a handful of fields.
MAX_BODY_BYTES = 8192

type Validator = Callable[[str], tuple[Decimal, Decimal]]

STYLES_ROOT = Path(__file__).resolve().parent / "static"


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    content_type: str = "text/html; charset=utf-8"
    location: str | None = None
    set_cookie: str | None = None
    headers: tuple[tuple[str, str], ...] = ()


class AuthorizationRefused(Exception):
    """A write or page was refused before the store was touched; the
    response carries the fixed phrase."""

    def __init__(self, response: Response) -> None:
        super().__init__(f"HTTP {response.status}")
        self.response = response


@dataclass
class SettingsApp:
    """The page's application logic, one instance per process.

    The egress resolver and the model validator are constructor seams:
    production passes nothing (the real guard and the real price-table
    read run), tests pass fakes, and neither seam can widen what the
    page accepts — a fake can only refuse."""

    config: SettingsConfig
    store: InstallationStore
    github: GitHubClient
    sessions: SessionStore
    limiter: RateLimiter
    audit: AuditLog
    # The operator's log, one line a call: what failed and why, which the
    # visitor is not told. Never a value from a request or an answer.
    log: Callable[[str], None]
    resolve: Callable[[str, int], egress.Pinned] | None = None
    validate_model_fn: Validator | None = None
    # The named seam for part B2 (the per-repo pre-approved command list,
    # D88's 12:05 PM CT update): part B2's management actions slot into
    # this dispatch beside these actions, on the same page and the same
    # session/admin/gate machinery. The third argument
    # is the allowlist coverage `post` verified for the request.
    write_actions: dict[str, Callable[[Session, dict[str, str], int], Response]] = (
        field(default_factory=dict)
    )

    # ---- GET -------------------------------------------------------

    def get(self, path: str, query: str, cookie: str, remote_addr: str) -> Response:
        if path in ("/", "/index.html"):
            session = self.sessions.get(cookie)
            if session is not None and session.signed_in:
                return self._redirect("/settings")
            return self._page(pages.login_page(), 200)
        if path == "/login":
            return self._start_login(query, cookie, remote_addr)
        if path == "/callback":
            return self._callback(query, cookie, remote_addr)
        if path == "/signed-in":
            return self._page(pages.signed_in_page(), 200)
        if path == "/settings":
            return self._settings_page(cookie)
        if path == "/static/styles.css":
            return self._stylesheet()
        return self._not_found(self.sessions.get(cookie))

    def head(self, path: str, query: str, cookie: str, remote_addr: str) -> Response:
        """A GET's answer, whose body the server leaves out. The two routes
        that act on a visit take none: a link checker must not start a
        sign-in or use up its code. The settings page keeps its confirmation
        for the visit that shows it."""
        if path in ("/login", "/callback"):
            return Response(405, b"", headers=(("Allow", "GET"),))
        if path == "/settings":
            return self._settings_page(cookie, shown=False)
        return self.get(path, query, cookie, remote_addr)

    # ---- POST ------------------------------------------------------

    def post(
        self,
        path: str,
        form: dict[str, str],
        cookie: str,
        remote_addr: str,
    ) -> Response:
        if not path.startswith("/settings/") or path.count("/") != 2:
            return self._not_found()
        action = path.removeprefix("/settings/")
        session = self.sessions.get(cookie)
        if session is None or not session.signed_in:
            return self._page(pages.error_page("Session expired", SESSION_EXPIRED), 403)
        # Signing out (issue #1374) is no write: it asks GitHub nothing and
        # has no limit, so it works for a user who may do nothing else here.
        signing_out = action == "sign-out"
        if not signing_out and (
            not self.limiter.allow(
                f"write-session:{session.sid}", WRITE_SESSION_LIMIT, WRITE_WINDOW_S
            )
            or not self.limiter.allow(
                f"write-ip:{remote_addr}", WRITE_IP_LIMIT, WRITE_WINDOW_S
            )
        ):
            return self._rate_limited(WRITE_WINDOW_S, session)
        submitted = form.get("csrf", "")
        # Compared as encoded bytes: `compare_digest` refuses non-ASCII
        # `str` outright, and a hostile token is not allowed to become
        # a 500 — it is just a mismatch (#794's review's sibling check).
        if not submitted or not hmac.compare_digest(
            submitted.encode("utf-8"), session.csrf.encode("utf-8")
        ):
            return self._error("Refused", CSRF_REFUSED, 403, session)
        if signing_out:
            self.sessions.destroy(session)
            return self._redirect("/", set_cookie=cleared_cookie_header())
        handler = self.actions().get(action)
        if handler is None:
            return self._not_found(session)
        try:
            # The admin check and the gate are re-verified on every
            # write, fail closed: any GitHub error refuses, never waves
            # the write through.
            user = GitHubUser(session.user_id or 0, session.login or "")
            self._require_admin_user(user, session)
            covered = self._require_gate(user, session)
        except AuthorizationRefused as refused:
            return refused.response
        try:
            # The gate's just-verified coverage rides along: a refusal
            # re-render shows the real count, not a hardcoded zero.
            return handler(session, form, covered)
        except AuthorizationRefused as refused:
            return refused.response

    def actions(self) -> dict[str, Callable[[Session, dict[str, str], int], Response]]:
        """Every write the page takes, by the last part of its address:
        the one table `post` serves from and the tests hold the page's
        forms to."""
        # The `covered` argument is the allowlist count `post` verified
        # moments before the handler ran; part B2's actions take it too.
        return {
            **self.write_actions,
            "consent": self._post_consent,
            "credentials": self._post_credentials,
            "revoke": self._post_revoke,
            "cap": self._post_cap,
            "limits": self._post_limits,
            "tier-floor": self._post_tier_floor,
            "mode-cap": self._post_mode_cap,
            "delete": self._post_delete,
        }

    # ---- actions ---------------------------------------------------

    def _post_consent(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        if form.get("acknowledge", "") != "1":
            return self._settings_render(
                session, CONSENT_UNCHECKED, 400, covered, fields=("acknowledge",)
            )
        self._write(
            session,
            "record-consent",
            lambda: self.store.record_consent(self.config.installation_id),
            covered,
        )
        return self._saved(session, CONSENT_SAVED)

    def _post_credentials(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        try:
            record = self._load_record()
        except InstallationStoreError as exc:
            return self._store_refused(session, exc, covered)
        if record is None or record.consent_acknowledged_at is None:
            # Saving credentials without consent stores nothing and says
            # why (D90): the refusal names the consent, never the form's
            # values.
            return self._settings_render(session, CONSENT_REFUSED, 403, covered)
        base_url = form.get("base_url", "").strip()
        key = form.get("key", "").strip()
        model = form.get("model", "").strip()
        # The form shows the endpoint the admin typed, minus anything
        # credential-bearing. The raw `base_url` stays what the checks
        # judge.
        typed = {"base_url": _shown_endpoint(base_url), "model": model}

        def refused(text: str, *fields: str) -> Response:
            return self._settings_render(
                session,
                text,
                400,
                covered,
                typed=typed,
                fields=fields,
            )

        if not base_url or not key or not model:
            given = (("base_url", base_url), ("key", key), ("model", model))
            return refused(
                "the endpoint, the key and the model are all required",
                *(name for name, value in given if not value),
            )
        try:
            checks.validate_endpoint(base_url, resolve=self.resolve)
        except egress.EgressRefused as exc:
            return refused(f"{ENDPOINT_REFUSED_PREFIX}{exc}", "base_url")
        try:
            model_fn = self.validate_model_fn or checks.validate_model
            model_fn(model)
        except PricingUnknownError as exc:
            return refused(f"{MODEL_REFUSED_PREFIX}{exc}", "model")
        try:
            usable_key(key)
        except ValueError as exc:
            return refused(f"{KEY_REFUSED_PREFIX}{exc}", "key")
        try:
            checks.check_key_against_controller_text(key)
        except InstallationStoreError:
            # The page's own intake check, not a store condition: a 400
            # with its own phrase, not a store-attributed 503.
            return refused(KEY_REFUSED, "key")
        # Every write goes through `_write`: the store refusal, the
        # unconfigured store, and the audit line are one path, so a
        # stored key can never be answered with a bare 500 as if
        # nothing happened, and an audit gap is answered with the
        # phrase that says the write landed.
        self._write(
            session,
            "store-credentials",
            lambda: self.store.store_credentials(
                self.config.installation_id, base_url, key, model
            ),
            covered,
            typed=typed,
        )
        return self._saved(session, CREDENTIALS_SAVED)

    def _post_revoke(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        del form
        self._write(
            session,
            "revoke-credentials",
            lambda: self.store.revoke_credentials(self.config.installation_id),
            covered,
        )
        return self._saved(session, CREDENTIALS_REVOKED)

    def _post_cap(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        typed = {"cap_usd": form.get("cap_usd", "")}
        try:
            cap = parse_daily_cap(typed["cap_usd"])
        except CapRejectedError as exc:
            return self._settings_render(
                session, str(exc), 400, covered, typed, fields=("cap_usd",)
            )
        self._write(
            session,
            "set-cap",
            lambda: self.store.set_cap(self.config.installation_id, cap),
            covered,
            typed,
        )
        return self._saved(
            session,
            CAP_CLEARED if cap is None else f"{CAP_SAVED_PREFIX}{_cap_text(cap)}",
        )

    def _post_limits(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        typed = {name: form.get(name, "") for name in ("ceiling_usd", "wall_s")}
        try:
            ceiling, wall = parse_review_limits(typed["ceiling_usd"], typed["wall_s"])
        except LimitsRejectedError as exc:
            # One submit writes both, so the field that was right comes back
            # as typed too: with its stored value there, correcting the other
            # one would quietly keep the old limit (issue #1400).
            return self._settings_render(
                session, str(exc), 400, covered, typed, fields=exc.fields
            )
        self._write(
            session,
            "set-review-limits",
            lambda: self.store.set_review_limits(
                self.config.installation_id, ceiling, wall
            ),
            covered,
            typed,
        )
        return self._saved(session, LIMITS_SAVED)

    def _post_tier_floor(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        raw = form.get("tier_floor", "").strip()
        if raw not in ("", *TIERS):
            return self._settings_render(
                session, TIER_FLOOR_REFUSED, 400, covered, fields=("tier_floor",)
            )
        floor = raw or None
        self._write(
            session,
            "set-tier-floor",
            lambda: self.store.set_tier_floor(self.config.installation_id, floor),
            covered,
        )
        return self._saved(session, TIER_FLOOR_SAVED)

    def _post_mode_cap(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        raw = form.get("mode_cap", "").strip()
        if raw not in ("", *MODES):
            return self._settings_render(
                session, MODE_CAP_REFUSED, 400, covered, fields=("mode_cap",)
            )
        cap = raw or None
        self._write(
            session,
            "set-review-mode-cap",
            lambda: self.store.set_review_mode_cap(self.config.installation_id, cap),
            covered,
        )
        return self._saved(session, MODE_CAP_SAVED)

    def _post_delete(
        self, session: Session, form: dict[str, str], covered: int
    ) -> Response:
        confirm = form.get("confirm", "").strip()
        # Compared as encoded bytes: `compare_digest` refuses non-ASCII
        # `str` outright, and a hostile confirm value is not allowed to
        # become a 500 — it is just a mismatch.
        if not hmac.compare_digest(
            confirm.encode("utf-8"), DELETE_CONFIRM_WORD.encode("utf-8")
        ):
            return self._settings_render(
                session, DELETE_MISMATCH, 400, covered, fields=("confirm",)
            )
        try:
            self._write(
                session,
                "delete-installation",
                lambda: self.store.delete(self.config.installation_id),
                covered,
                ends_session=True,
            )
        except AuthorizationRefused as refused:
            if refused.response.status == 500:
                # The two 500s `_write` raises, the audit gap and the
                # unconfirmed change: the delete landed either way. The session
                # ends with the delete it caused — the row is destroyed
                # and the cookie is cleared with it; an authenticated
                # session must not outlive the record it deleted.
                self.sessions.destroy(session)
                return Response(
                    refused.response.status,
                    refused.response.body,
                    content_type=refused.response.content_type,
                    set_cookie=cleared_cookie_header(),
                )
            return refused.response
        # The record is gone; the session ends with the delete too, so the
        # confirmation is this answer, not a page after it.
        self.sessions.destroy(session)
        return self._page(pages.deleted_page(), 200, set_cookie=cleared_cookie_header())

    def _saved(self, session: Session, notice: str) -> Response:
        """A change was made: the settings page, which says so once."""
        session.notice = notice
        return self._redirect("/settings")

    # ---- shared write plumbing -------------------------------------

    def _write(
        self,
        session: Session,
        action: str,
        write: Callable[[], object],
        covered: int,
        typed: Mapping[str, str] | None = None,
        *,
        ends_session: bool = False,
    ) -> None:
        """The store write first, then the audit line for it. An audit
        failure after a successful store write is answered with the
        fixed phrase that says the write was applied — never a message
        that could read as if nothing happened. A store that is not
        configured refuses the write before anything is touched: an
        unconfigured store reports success for nothing (its `delete` is
        a no-op by design for the webhook path), and the page must never
        tell an admin a write landed when it cannot have."""
        if not self.store.configured:
            raise AuthorizationRefused(
                self._store_refused(
                    session,
                    InstallationStoreError(STORE_BROKEN),
                    covered,
                    typed,
                )
            )
        unconfirmed = ""
        try:
            write()
        except ChangeNotConfirmedError as exc:
            # The store holds the change, so it is audited and told as made.
            unconfirmed = str(exc)
        except InstallationStoreError as exc:
            raise AuthorizationRefused(
                self._store_refused(session, exc, covered, typed)
            ) from exc
        try:
            self.audit.record(action, self.config.installation_id, session.user_id or 0)
        except OSError as exc:
            self._log_audit_failure(action, exc)
            raise AuthorizationRefused(
                self._error(
                    "Audit gap",
                    "the change was applied but could not be recorded in the audit log",
                    500,
                    None if ends_session else session,
                )
            ) from exc
        if unconfirmed:
            raise AuthorizationRefused(
                self._error(
                    "Not confirmed", unconfirmed, 500, None if ends_session else session
                )
            )

    def _store_refused(
        self,
        session: Session,
        exc: InstallationStoreError,
        covered: int,
        typed: Mapping[str, str] | None = None,
    ) -> Response:
        """The store's refusal, its reason carried as data: the store's
        messages are fixed text that never embed record contents. The
        render carries the coverage count `post` verified for this
        request and what the admin typed, like every other refusal
        render."""
        return self._settings_render(
            session,
            f"{STORE_REFUSED_PREFIX}{exc}",
            503,
            covered,
            typed=typed,
        )

    # ---- authorization ----------------------------------------------

    def _require_admin_user(
        self, user: GitHubUser, session: Session
    ) -> InstallationAccount:
        """The issue's admin rule, fail closed: for a user-account
        installation the signed-in user's id equals the installation
        account's id; for an organization the user's membership in that
        org is `admin` and `active`, checked with the App's installation
        token minted for Organization "Members: read". Any API error,
        timeout, or unexpected shape refuses. A login that is no longer the
        user's ends `session`: only a new sign-in reads the new one."""
        try:
            admin, account = self.github.admin_status(user)
        except GitHubLoginChanged as exc:
            self.sessions.destroy(session)
            raise AuthorizationRefused(
                self._page(
                    pages.error_page("Sign in again", LOGIN_CHANGED),
                    403,
                    set_cookie=cleared_cookie_header(),
                )
            ) from exc
        except GitHubRefused as exc:
            self._log_check_failure("administrator", exc)
            raise AuthorizationRefused(self._github_error_page(session)) from exc
        if not admin:
            raise AuthorizationRefused(
                self._error("Refused", ADMIN_REFUSED, 403, session, account=user.login)
            )
        return account

    def _require_gate(self, user: GitHubUser, session: Session) -> int:
        """The invite-only gate, fail closed, re-checked wherever the
        admin check is: the installation must cover at least one repo on
        the allowlist, and a read that cannot establish the coverage
        refuses the request rather than satisfying the gate."""
        try:
            repos = self.github.installation_repositories()
        except GitHubRefused as exc:
            self._log_check_failure("allowlist", exc)
            raise AuthorizationRefused(self._github_error_page(session)) from exc
        covered = sum(1 for name in repos if name in self.config.allowlist)
        if covered == 0:
            raise AuthorizationRefused(
                self._error("Refused", GATE_REFUSED, 403, session, account=user.login)
            )
        return covered

    def _rate_limited(self, window_s: float, session: Session | None) -> Response:
        return dataclasses.replace(
            self._error("Refused", RATE_LIMITED, 429, session),
            headers=(("Retry-After", str(int(window_s))),),
        )

    def _github_error_page(self, session: Session) -> Response:
        return self._error("Refused", GITHUB_CHECK_FAILED, 502, session)

    def _error(
        self,
        title: str,
        message: str,
        status: int,
        session: Session | None,
        *,
        account: str = "",
    ) -> Response:
        """An error page. It names who is signed in when `session` is a
        signed-in one, and offers another account when `account` is refused."""
        body = pages.error_page(
            title, message, signed_in=_signed_in(session), account=account
        )
        return self._page(body, status)

    def _log_check_failure(self, check: str, exc: GitHubRefused) -> None:
        """Why a check against GitHub failed, so that a setup mistake does
        not read like an outage: the refusal's fixed text, and GitHub's
        status or else the kind of error under it."""
        why = str(exc)
        if exc.status is not None:
            why += f" (HTTP {exc.status})"
        elif exc.__cause__ is not None:
            why += f" ({type(exc.__cause__).__name__})"
        self.log(f"GitHub check failed: {check}: {why}")

    def _log_audit_failure(self, action: str, exc: OSError) -> None:
        self.log(
            f"audit write failed: {action}: {type(exc).__name__} errno {exc.errno}"
        )

    # ---- flows ------------------------------------------------------

    def _start_login(self, query: str, cookie: str, remote_addr: str) -> Response:
        session = self.sessions.get(cookie)
        if not self.limiter.allow(
            f"login-ip:{remote_addr}", LOGIN_LIMIT, LOGIN_WINDOW_S
        ):
            return self._rate_limited(LOGIN_WINDOW_S, session)
        if session is not None and session.signed_in:
            # The answer replaces the cookie that names it, so nobody could
            # use or end this session any more.
            self.sessions.destroy(session)
        challenge = new_login_challenge()
        _session, value = self.sessions.start_login(challenge.state, challenge.verifier)
        url = self.github.authorize_url(
            challenge,
            self._redirect_uri(),
            choose_account=query == pages.OTHER_ACCOUNT_QUERY,
        )
        # Lax, not Strict: the binding's only job is to survive the
        # round trip through GitHub's authorize page, and the redirect
        # back is a cross-site top-level GET navigation — a Strict
        # cookie is not sent on one, so the callback would never see
        # the binding it issued.
        return Response(
            302,
            b"",
            location=url,
            set_cookie=cookie_header(value, samesite="Lax", max_age_s=PRE_LOGIN_TTL_S),
        )

    def _callback(self, query: str, cookie: str, remote_addr: str) -> Response:
        session = self.sessions.get(cookie)
        if not self.limiter.allow(
            f"callback-ip:{remote_addr}", LOGIN_LIMIT, LOGIN_WINDOW_S
        ):
            return self._rate_limited(LOGIN_WINDOW_S, session)
        params = urllib.parse.parse_qs(query, keep_blank_values=True)
        state = (params.get("state") or [""])[0]
        code = (params.get("code") or [""])[0]
        if (
            session is None
            or session.signed_in
            or session.state is None
            or not state
            # Compared as encoded bytes: `compare_digest` refuses
            # non-ASCII `str` outright, and a hostile state is not
            # allowed to become a 500 — it is just a mismatch.
            or not hmac.compare_digest(
                state.encode("utf-8"), session.state.encode("utf-8")
            )
        ):
            return self._error("Refused", LOGIN_FAILED, 403, session)
        if not code:
            return self._page(pages.error_page("Refused", LOGIN_FAILED), 400)
        assert session.verifier is not None
        try:
            user = self.github.exchange_code(
                code, session.verifier, self._redirect_uri()
            )
        except GitHubRefused as exc:
            self._log_check_failure("sign-in", exc)
            return self._page(pages.error_page("Refused", LOGIN_FAILED), 502)
        try:
            self._require_admin_user(user, session)
            self._require_gate(user, session)
        except AuthorizationRefused as refused:
            return refused.response
        try:
            signed_in, value = self.sessions.upgrade(session, user.id, user.login)
        except SessionError:
            # An overlapping callback consumed this pre-login session
            # first; the loser answers the same fixed refusal a forged
            # state gets, never a 500.
            return self._page(pages.error_page("Refused", LOGIN_FAILED), 403)
        try:
            self.audit.record("login", self.config.installation_id, user.id)
        except OSError as exc:
            self._log_audit_failure("login", exc)
            # A sign-in without its audit line is an untracked identity
            # holding an authenticated session; the session just created
            # is destroyed so none survives unrecorded.
            self.sessions.destroy(signed_in)
            return self._page(
                pages.error_page(
                    "Audit gap",
                    "the sign-in could not be recorded in the audit log; "
                    "you were not signed in",
                ),
                500,
            )
        # Not to `/settings`: a redirect belongs to the navigation GitHub's
        # page started, and a browser sends no Strict cookie on one. That page
        # opens `/settings` itself, a navigation from this site.
        return self._redirect("/signed-in", set_cookie=cookie_header(value))

    def _settings_page(self, cookie: str, *, shown: bool = True) -> Response:
        session = self.sessions.get(cookie)
        if session is None or not session.signed_in:
            return self._redirect("/login")
        assert session.user_id is not None and session.login is not None
        try:
            user = GitHubUser(session.user_id, session.login)
            account = self._require_admin_user(user, session)
            covered = self._require_gate(user, session)
        except AuthorizationRefused as refused:
            return refused.response
        try:
            record = self._load_record()
        except InstallationStoreError as exc:
            return self._error(
                "Store unavailable", f"{STORE_UNREAD_PREFIX}{exc}", 503, session
            )
        notice = session.notice
        if shown:
            session.notice = ""
        body = self._render_settings(
            account, covered, record, session, flash=None, notice=notice
        )
        return self._page(body, 200)

    def _settings_render(
        self,
        session: Session,
        flash: str,
        status: int,
        covered: int,
        typed: Mapping[str, str] | None = None,
        *,
        fields: Iterable[str] | Mapping[str, str] = (),
    ) -> Response:
        """A refused write re-rendered as the settings page with the
        fixed phrase. The authorization checks already ran in `post`;
        this render only reads the store, the audit, and the
        installation's account, and anything that cannot be read renders
        the plain error page instead. On a GitHub failure the account
        row renders with placeholder dashes — the refusal's own phrase
        is the message, and the render must not fail trying to name the
        account. `covered` is the allowlist count `post` verified for
        this request, so the coverage row shows the verified fact. `typed`
        is what the refused form's fields show again, by field name; the
        key is never in it. `fields` names the fields the refusal is about;
        a mapping has the words for each, where they are not `flash`."""
        errors = fields if isinstance(fields, Mapping) else dict.fromkeys(fields, flash)
        try:
            account = self.github.installation_account()
        except GitHubRefused as exc:
            self._log_check_failure("account", exc)
            account = InstallationAccount(0, "-", "-")
        try:
            record = self._load_record()
        except InstallationStoreError as exc:
            return self._error(
                "Store unavailable",
                f"{STORE_UNREAD_PREFIX}{exc}; nothing was changed",
                503,
                session,
            )
        body = self._render_settings(
            account,
            covered,
            record,
            session,
            flash=flash,
            typed=typed,
            errors=errors,
        )
        return self._page(body, status)

    # ---- rendering and record helpers -------------------------------

    def _render_settings(
        self,
        account: InstallationAccount,
        covered: int,
        record: InstallationRecord | None,
        session: Session,
        flash: str | None,
        typed: Mapping[str, str] | None = None,
        errors: Mapping[str, str] | None = None,
        notice: str = "",
    ) -> str:
        """The settings page from the record: the stored-credentials fact
        as the one value the page takes (or None), and what a refused
        submit had typed, refilled into its form."""
        credentials = (
            pages.StoredCredentials(
                saved_at=self._credentials_saved_at(record),
                base_url=record.base_url,
                model=record.model,
            )
            if record is not None and record.has_credentials
            else None
        )
        return pages.settings_page(
            installation_id=self.config.installation_id,
            account_login=account.login,
            account_type=account.type,
            allowlisted_repo_count=covered,
            credentials=credentials,
            consent_acknowledged_at=(
                record.consent_acknowledged_at if record is not None else None
            ),
            daily_cap_usd=(
                None
                if record is None or record.daily_cap_usd is None
                else _cap_text(record.daily_cap_usd)
            ),
            csrf=session.csrf,
            signed_in=_signed_in(session),
            review_ceiling_usd=(
                None
                if record is None or record.review_ceiling_usd is None
                else _cap_text(record.review_ceiling_usd)
            ),
            review_wall_s=None if record is None else record.review_wall_s,
            model_tier_floor=None if record is None else record.model_tier_floor,
            review_mode_cap=None if record is None else record.review_mode_cap,
            served_tiers=self.config.served_tiers,
            flash=flash,
            typed=typed,
            errors=errors,
            notice=notice,
        )

    def _load_record(self) -> InstallationRecord | None:
        return self.store.load(self.config.installation_id)

    def _credentials_saved_at(
        self, record: InstallationRecord | None
    ) -> datetime | None:
        """When the credentials were last saved: the audit's own record
        of the last store-credentials write, falling back to the
        record's `updated_at` (shown as "not on record" when neither
        answers — a lost audit line loses only the shown time)."""
        audited = self.audit.last_credentials_at(self.config.installation_id)
        if audited is not None:
            return audited
        return record.updated_at if record is not None else None

    def _redirect_uri(self) -> str:
        return self.config.base_url.rstrip("/") + "/callback"

    def _redirect(self, location: str, set_cookie: str | None = None) -> Response:
        return Response(303, b"", location=location, set_cookie=set_cookie)

    def _page(self, body: str, status: int, set_cookie: str | None = None) -> Response:
        return Response(status, body.encode("utf-8"), set_cookie=set_cookie)

    def _stylesheet(self) -> Response:
        css = (STYLES_ROOT / "styles.css").read_bytes()
        return Response(200, css, content_type="text/css; charset=utf-8")

    def _not_found(self, session: Session | None = None) -> Response:
        return self._error("Not found", "there is no such page", 404, session)


def _signed_in(session: Session | None) -> pages.SignedIn | None:
    if session is None or session.login is None:
        return None
    return pages.SignedIn(session.login, session.csrf)


def _cap_text(cap: object) -> str:
    """The stored cap as the page shows it — a schema-validated decimal
    the store already accepted, formatted plainly."""
    assert isinstance(cap, Decimal)
    return f"{cap:f}"


def parse_form(body: bytes) -> dict[str, str]:
    """The submitted form as single-value fields. The body is decoded
    leniently (a hostile byte sequence renders to replacement
    characters) and parsed with the stdlib parser; the values are
    untrusted everywhere they travel, which is why nothing renders them
    unescaped."""
    parsed = urllib.parse.parse_qs(
        body.decode("utf-8", errors="replace"), keep_blank_values=True
    )
    return {name: values[0] for name, values in parsed.items() if values}


def remote_address(client_address: tuple[str, int] | str) -> str:
    return client_address[0] if isinstance(client_address, tuple) else client_address


def _shown_endpoint(url: str) -> str:
    """The endpoint as a refused form may show it again. The page never
    returns a credential, and `user:password@host` holds one, as a query or
    a fragment may (`?api_key=…`): all three are dropped. A URL the parser
    cannot read, or an `@` outside the host part (no `https://` to read it
    by, or a `/` in the password), is not echoed at all; the refusal's
    phrase names the problem anyway."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    if "@" in url and "@" not in parts.netloc:
        return ""
    host = parts.netloc.rpartition("@")[2]
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))
