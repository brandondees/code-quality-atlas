# SPDX-License-Identifier: MIT
"""The settings page's server-rendered HTML: one layout, one settings
page, one error page. No client-side JavaScript, no third-party script,
font, or CDN — the page's only active surface is plain HTML forms
posted to the page's own `/settings/*` routes, and every dynamic value
is escaped on its way into the markup."""

from __future__ import annotations

import html
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from atlas_reviewer.model_tier import FAST, STRONG, TIERS
from atlas_reviewer.review_mode import MODES
from atlas_settings.phrases import (
    CAP_STATEMENT,
    CONSENT_PROMPT,
    CONSENT_STATEMENT,
    DELETE_CONFIRM_PROMPT,
    DELETE_STATEMENT,
    DELETED,
    LIMITS_STATEMENT,
    MODE_CAP_STATEMENT,
    REVOKE_STATEMENT,
    TIER_FLOOR_STATEMENT,
    TIER_FLOOR_UNSERVED,
)


@dataclass(frozen=True)
class StoredCredentials:
    """The stored-credentials fact as one value: a record exists, saved
    at this time, holding this endpoint and model. One optional value
    instead of four loose parameters — no combination exists where an
    endpoint shows without a key behind it. `saved_at` is the audit's
    own record of the last store-credentials write falling back to the
    record's timestamp; `None` means neither could answer — the audit
    line is lost and the record carries no time of its own — and the
    section still shows, with "not on record" in place of the time."""

    saved_at: datetime | None
    base_url: str
    model: str


@dataclass(frozen=True)
class SignedIn:
    """Who a page is rendered for, and the token that lets it sign out."""

    login: str
    csrf: str


# What `/login` is asked to have GitHub offer a choice of accounts. Without
# it GitHub signs in the account the browser already uses there.
OTHER_ACCOUNT_QUERY = "account=other"
_OTHER_ACCOUNT = (
    f'<a href="/login?{OTHER_ACCOUNT_QUERY}" rel="nofollow">'
    "Use another GitHub account</a>"
)


# A paragraph takes the focus only with a tab index.
_FOCUSED = ' tabindex="-1" autofocus'


def layout(
    title: str,
    body: str,
    flash: str | None = None,
    head: str = "",
    signed_in: SignedIn | None = None,
    notice: str = "",
) -> str:
    """One page: the stylesheet link, the flash line when a refusal rides
    the render, which the title says too, the notice line when a change was
    made, the body. The notice has the focus, because a screen reader
    announces no text that is there as the page loads. The flash is escaped
    like every other interpolated text — it is written by this page from
    fixed phrases, but the escape is not a judgment call."""
    flash_html = f'<p class="flash" role="status">{esc(flash)}</p>' if flash else ""
    if notice:
        flash_html += f'<p class="notice" role="status"{_FOCUSED}>{esc(notice)}</p>'
    if flash:
        title = f"Error: {title}"
    bar = (
        f"""
<form method="post" action="/settings/sign-out">
<input type="hidden" name="csrf" value="{esc_attr(signed_in.csrf)}">
<p>Signed in as <strong>{esc(signed_in.login)}</strong>
<button type="submit">Sign out</button></p>
</form>"""
        if signed_in is not None
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<link rel="stylesheet" href="/static/styles.css">{head}
</head>
<body>
<header><h1>Atlas reviewer — BYOK settings</h1>{bar}</header>
{flash_html}
<main>
{body}
</main>
</body>
</html>"""


def login_page() -> str:
    body = """<p>Sign in with GitHub to manage this installation's
reviewer settings. Only the installation's administrator — the org
owner, or the owner of the user account the App is installed on — may
use this page.</p>
<p><a href="/login" rel="nofollow">Sign in with GitHub</a></p>"""
    body += f"\n<p>{_OTHER_ACCOUNT}</p>"
    return layout("Sign in", body)


def signed_in_page() -> str:
    """The stop between GitHub and the settings (issue #1339). It holds
    nothing of the session, so anyone may open it."""
    return layout(
        "Signed in",
        '<p>You are signed in. <a href="/settings">Open the settings</a></p>',
        head='\n<meta http-equiv="refresh" content="0; url=/settings">',
    )


def deleted_page() -> str:
    body = '<p><a href="/">Sign in again</a></p>'
    return layout("Everything deleted", body, notice=DELETED)


def _marks(name: str, errors: Mapping[str, str]) -> str:
    """The attributes of a field a refusal is about: marked, tied to its
    message, and the first of them focused, which scrolls to it and has a
    screen reader read the message. The message being on the page as it
    loads announces nothing."""
    if name not in errors:
        return ""
    focus = " autofocus" if name == next(iter(errors)) else ""
    return f' aria-invalid="true" aria-describedby="{name}-error"{focus}'


def _message(name: str, errors: Mapping[str, str]) -> str:
    if name not in errors:
        return ""
    return f'\n<p class="field-error" id="{name}-error">{esc(errors[name])}</p>'


def error_page(
    title: str, message: str, signed_in: SignedIn | None = None, account: str = ""
) -> str:
    """`account` is the GitHub login a refusal is about."""
    body = f"<p>{esc(message)}</p>"
    if account:
        body += f"<p>GitHub account: <strong>{esc(account)}</strong>. "
        body += f"{_OTHER_ACCOUNT}</p>"
    body += '<p><a href="/">Start over</a></p>'
    return layout(title, body, signed_in=signed_in)


def settings_page(
    *,
    installation_id: str,
    account_login: str,
    account_type: str,
    allowlisted_repo_count: int,
    credentials: StoredCredentials | None,
    consent_acknowledged_at: datetime | None,
    daily_cap_usd: str | None,
    csrf: str,
    review_ceiling_usd: str | None = None,
    review_wall_s: int | None = None,
    model_tier_floor: str | None = None,
    review_mode_cap: str | None = None,
    served_tiers: frozenset[str] = frozenset(),
    flash: str | None = None,
    typed: Mapping[str, str] | None = None,
    errors: Mapping[str, str] | None = None,
    notice: str = "",
    signed_in: SignedIn | None = None,
) -> str:
    """The settings page itself. The key is never shown — not even
    partly — after it is saved; what is shown is that a key is set, when
    it was saved, the endpoint, and the model. `typed` is what a refused
    submit entered, by field name: those fields show it again, and the
    others show what is stored. `errors` is what a refusal says of each
    field it is about, in the page's order."""
    typed = typed or {}
    errors = errors or {}
    sections: list[str] = [
        _installation_section(
            installation_id, account_login, account_type, allowlisted_repo_count
        )
    ]
    sections.append(_credentials_section(credentials))
    sections.append(_consent_section(consent_acknowledged_at, csrf, errors))
    sections.append(_cap_section(daily_cap_usd, csrf, typed, errors))
    sections.append(
        _limits_section(review_ceiling_usd, review_wall_s, csrf, typed, errors)
    )
    sections.append(_tier_floor_section(model_tier_floor, csrf, served_tiers, errors))
    sections.append(_mode_cap_section(review_mode_cap, csrf, errors))
    sections.append(
        _credentials_form_section(
            csrf,
            credentials,
            consent_acknowledged_at,
            typed,
            errors,
        )
    )
    sections.append(_danger_section(csrf, credentials is not None, errors))
    return layout(
        "Installation settings",
        "\n".join(sections),
        flash=flash,
        signed_in=signed_in,
        notice=notice,
    )


def _installation_section(
    installation_id: str, account_login: str, account_type: str, repos: int
) -> str:
    covered = "1 repository" if repos == 1 else f"{repos} repositories"
    return f"""<section id="installation">
<h2>Installation</h2>
<table>
<tr><th scope="row">Installation</th><td>{esc(installation_id)}</td></tr>
<tr><th scope="row">Account</th><td>{esc(account_login)} ({esc(account_type)})</td></tr>
<tr><th scope="row">Allowlist coverage</th><td>{covered} on the reviewer's allowlist</td></tr>
</table>
</section>"""


def _credentials_section(credentials: StoredCredentials | None) -> str:
    if credentials is not None:
        status = (
            "<p>A key is stored. The key is never shown again after it "
            "is saved, not even partly.</p>"
            f"<p>Credentials last saved: {esc(_stamp(credentials.saved_at))}.</p>"
            f"<p>Endpoint: <code>{esc(credentials.base_url)}</code></p>"
            f"<p>Model: <code>{esc(credentials.model)}</code></p>"
        )
    else:
        status = "<p>No key is stored for this installation.</p>"
    return (
        f'<section id="credentials-state"><h2>Stored credentials</h2>{status}</section>'
    )


def _consent_section(
    consent_acknowledged_at: datetime | None, csrf: str, errors: Mapping[str, str]
) -> str:
    acknowledged = (
        f"<p>Consent acknowledged at {esc(_stamp(consent_acknowledged_at))}.</p>"
        if consent_acknowledged_at is not None
        else f"""<p><strong>Data policy:</strong> {esc(CONSENT_STATEMENT)}</p>
<form method="post" action="/settings/consent">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label><input type="checkbox" name="acknowledge" value="1" required{_marks("acknowledge", errors)}>
{esc(CONSENT_PROMPT)}</label>{_message("acknowledge", errors)}
<button type="submit">Record consent</button>
</form>"""
    )
    return f'<section id="consent"><h2>Data-policy consent</h2>{acknowledged}</section>'


def _cap_section(
    daily_cap_usd: str | None,
    csrf: str,
    typed: Mapping[str, str],
    errors: Mapping[str, str],
) -> str:
    current = (
        f"${esc(daily_cap_usd)} per UTC day"
        if daily_cap_usd is not None
        else "none set — no installation cap applies"
    )
    return f"""<section id="cap">
<h2>Daily cap</h2>
<p>Current cap: {current}</p>
<p>{esc(CAP_STATEMENT)}</p>
<form method="post" action="/settings/cap">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>Daily cap in USD — leave empty to clear the cap
<input type="text" name="cap_usd" inputmode="decimal"
 value="{esc_attr(typed.get("cap_usd", ""))}" placeholder="e.g. 5.00"{_marks("cap_usd", errors)}></label>{_message("cap_usd", errors)}
<button type="submit">Set cap</button>
</form>
</section>"""


def _limits_section(
    review_ceiling_usd: str | None,
    review_wall_s: int | None,
    csrf: str,
    typed: Mapping[str, str],
    errors: Mapping[str, str],
) -> str:
    """The review-limit defaults (D1169). Both fields are refilled, with
    the stored values or with what a refused submit typed, because one submit writes both: an admin changing
    one must not clear the other by leaving it empty."""
    ceiling = (
        f"${esc(review_ceiling_usd)} per review"
        if review_ceiling_usd is not None
        else "none set"
    )
    wall = f"{review_wall_s} seconds" if review_wall_s is not None else "none set"
    ceiling_field = typed.get("ceiling_usd", review_ceiling_usd or "")
    wall_field = typed.get(
        "wall_s", "" if review_wall_s is None else str(review_wall_s)
    )
    return f"""<section id="limits">
<h2>Review limits</h2>
<p>Default ceiling: {ceiling}</p>
<p>Default time limit: {wall}</p>
<p>{esc(LIMITS_STATEMENT)}</p>
<form method="post" action="/settings/limits">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>Ceiling per review in USD
<input type="text" name="ceiling_usd" inputmode="decimal"
 value="{esc_attr(ceiling_field)}" placeholder="e.g. 15.00"{_marks("ceiling_usd", errors)}></label>{_message("ceiling_usd", errors)}
<label>Time limit per review in seconds
<input type="text" name="wall_s" inputmode="numeric"
 value="{esc_attr(wall_field)}"
 placeholder="e.g. 5400"{_marks("wall_s", errors)}></label>{_message("wall_s", errors)}
<button type="submit">Set review limits</button>
</form>
</section>"""


# Fast is the lowest tier, so a fast floor raises nothing: the page
# offers only the floors that bind, and shows a stored fast as no floor.
_TIER_OPTIONS = ("", *TIERS[1:])


def _tier_floor_section(
    model_tier_floor: str | None,
    csrf: str,
    served_tiers: frozenset[str],
    errors: Mapping[str, str],
) -> str:
    """The model-tier floor (D1173): a closed list, so the page never
    renders a stored value it did not offer. D1178: the section names
    the tiers this page's configuration has a model for, and warns when
    the current floor is not one of them."""
    current = model_tier_floor if model_tier_floor in _TIER_OPTIONS else ""
    options = "".join(
        f'<option value="{option}"{" selected" if option == current else ""}>'
        f"{option or 'no floor'}</option>"
        for option in _TIER_OPTIONS
    )
    own = [tier for tier in (FAST, STRONG) if tier in served_tiers]
    models = (
        f"Tiers with a model of their own: {', '.join(own)}."
        if own
        else "No tier has a model of its own: every review runs on the standard model."
    )
    unserved = (
        f"\n<p><strong>{esc(TIER_FLOOR_UNSERVED)}</strong></p>"
        if current == STRONG and STRONG not in served_tiers
        else ""
    )
    return f"""<section id="tier-floor">
<h2>Model tier floor</h2>
<p>Current floor: {current or "none set"}</p>{unserved}
<p>{esc(TIER_FLOOR_STATEMENT)}</p>
<p>{models}</p>
<form method="post" action="/settings/tier-floor">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>Lowest model tier
<select name="tier_floor"{_marks("tier_floor", errors)}>{options}</select></label>{_message("tier_floor", errors)}
<button type="submit">Set tier floor</button>
</form>
</section>"""


def _mode_cap_section(
    review_mode_cap: str | None, csrf: str, errors: Mapping[str, str]
) -> str:
    """The review-mode cap (D1304): a closed list, so the page never
    renders a stored value it did not offer."""
    current = review_mode_cap if review_mode_cap in MODES else ""
    options = "".join(
        f'<option value="{option}"{" selected" if option == current else ""}>'
        f"{option or 'no cap'}</option>"
        for option in ("", *MODES)
    )
    return f"""<section id="mode-cap">
<h2>Review mode cap</h2>
<p>Current cap: {current or "none set"}</p>
<p>{esc(MODE_CAP_STATEMENT)}</p>
<form method="post" action="/settings/mode-cap">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>Deepest review mode
<select name="mode_cap"{_marks("mode_cap", errors)}>{options}</select></label>{_message("mode_cap", errors)}
<button type="submit">Set mode cap</button>
</form>
</section>"""


def _credentials_form_section(
    csrf: str,
    credentials: StoredCredentials | None,
    consent_acknowledged_at: datetime | None,
    typed: Mapping[str, str],
    errors: Mapping[str, str],
) -> str:
    # The endpoint and model are non-secret: they refill across a refused
    # submit, and a rotation opens with the stored ones, so a leaked key is
    # replaced by typing the key alone. The key is never prefilled — a
    # refused save must never be the thing that keeps a pasted key sitting
    # in a form.
    if consent_acknowledged_at is None:
        # The form stays hidden until the consent above is
        # acknowledged: a key pasted into a form whose submit the
        # server would refuse is a dropped secret and a re-typed one.
        return """<section id="credentials-form">
<h2>Add credentials</h2>
<p>The credentials form appears once the data-policy consent above is
acknowledged.</p>
</section>"""
    heading = "Rotate the key" if credentials is not None else "Add credentials"
    base_url = typed.get("base_url", credentials.base_url if credentials else "")
    model = typed.get("model", credentials.model if credentials else "")
    return f"""<section id="credentials-form">
<h2>{heading}</h2>
<p>The endpoint must be an <code>https://</code> URL whose host passes
the reviewer's egress checks. The model must have an entry in the
operator's price table; a model priced at zero is allowed. No test
model call is made.</p>
<form method="post" action="/settings/credentials">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>Endpoint base URL
<input type="url" name="base_url" autocomplete="off"
 value="{esc_attr(base_url)}"{_marks("base_url", errors)}></label>{_message("base_url", errors)}
<label>API key
<input type="password" name="key" autocomplete="new-password"{_marks("key", errors)}></label>{_message("key", errors)}
<label>Model
<input type="text" name="model" autocomplete="off"
 value="{esc_attr(model)}"{_marks("model", errors)}></label>{_message("model", errors)}
<button type="submit">Save credentials</button>
</form>
</section>"""


def _danger_section(csrf: str, has_credentials: bool, errors: Mapping[str, str]) -> str:
    # Revocation is deliberately one click, with no confirm step: it is
    # the leaked-key path, where every extra interaction is time the
    # attacker keeps the key. Deletion, which removes every setting and
    # the consent too, is the one behind the typed confirmation.
    revoke = (
        f"""<p>{esc(REVOKE_STATEMENT)}</p>
<form method="post" action="/settings/revoke">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<button type="submit" class="danger">Revoke the key</button>
</form>"""
        if has_credentials
        else ""
    )
    return f"""<section id="danger">
<h2>Revoke and delete</h2>
{revoke}
<p>{esc(DELETE_STATEMENT)}</p>
<form method="post" action="/settings/delete">
<input type="hidden" name="csrf" value="{esc_attr(csrf)}">
<label>{esc(DELETE_CONFIRM_PROMPT)}
<input type="text" name="confirm" autocomplete="off"{_marks("confirm", errors)}></label>{_message("confirm", errors)}
<button type="submit" class="danger">Delete everything</button>
</form>
</section>"""


def _stamp(moment: datetime | None) -> str:
    """A stamp in UTC, whatever offset the stored value carries; a naive
    or missing value is "not on record" — the store requires an offset,
    so a naive value reaching this far is already not a fact to show."""
    if moment is None or moment.tzinfo is None:
        return "not on record"
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def esc(value: str) -> str:
    """Element text: escaping the markup-significant characters. The
    quote attribute form is `esc_attr`, which also escapes the quote
    characters themselves."""
    return html.escape(value, quote=False)


def esc_attr(value: str) -> str:
    return html.escape(value, quote=True)
