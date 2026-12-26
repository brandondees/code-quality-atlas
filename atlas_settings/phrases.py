# SPDX-License-Identifier: MIT
"""Every fixed phrase the settings page refuses, answers, and shows
with (D90). One module holds them so a refusal reads the same words on
every path, tests can pin them, and the redaction-guard check can
enumerate the texts the page and its neighbors write into logs."""

from __future__ import annotations

from atlas_reviewer.budget import (
    BUDGET_REACHED,
    CAP_REACHED,
    STORE_UNAVAILABLE,
)
from atlas_reviewer.http import KEY_UNUSABLE
from atlas_reviewer.installation_store import (
    CHANGE_NOT_CONFIRMED,
    CONSENT_MISSING_AT_COMMIT,
    CONSENT_REQUIRED,
    SETTING_LABELS,
    STORE_BROKEN,
)

# The consent statement (plan §7 decision 3, verbatim from the plan's
# own sentence): what the acknowledgement covers, shown on the consent
# form and required before credentials are usable.
CONSENT_STATEMENT = "The PR diff is sent to the installation's own endpoint."

CONSENT_PROMPT = (
    "I acknowledge that reviews for this installation run on its own "
    "model endpoint and that the" + CONSENT_STATEMENT.removeprefix("The")
)

# Saving credentials while the consent is unacknowledged stores nothing
# and says why.
CONSENT_REFUSED = (
    "credentials cannot be saved until the installation admin "
    "acknowledges the data-policy consent on this page"
)

ADMIN_REFUSED = (
    "the settings page refused the request: the signed-in user is not "
    "an administrator of this installation"
)

GATE_REFUSED = (
    "the settings page refused: this installation covers no repository "
    "on the reviewer's allowlist"
)

CSRF_REFUSED = (
    "the form's cross-site request token was missing or stale; nothing was changed"
)

LOGIN_CHANGED = (
    "the GitHub account you signed in with goes by another name now; sign in again"
)

SESSION_EXPIRED = "the session expired; sign in again"

# The minutes are `app.LOGIN_WINDOW_S` and `app.WRITE_WINDOW_S`: past a whole
# window no earlier request counts. The tests pin them together.
RATE_LIMITED = "too many requests; wait 5 minutes and try again"

LOGIN_FAILED = "GitHub sign-in did not complete; try again"

GITHUB_CHECK_FAILED = (
    "GitHub could not confirm what this request needs; nothing was changed"
)

STORE_UNREAD_PREFIX = "the installation store could not be read: "

STORE_REFUSED_PREFIX = "the installation store refused the change: "

ENDPOINT_REFUSED_PREFIX = "the endpoint was refused: "

MODEL_REFUSED_PREFIX = "the model was refused: "

# The key-collision refusal, the page's own intake check (not a store
# condition): a key that would collide with the fixed log text is
# refused before the store is touched, with the typed endpoint and
# model prefilled back like every other intake refusal.
KEY_REFUSED_PREFIX = "the API key was refused: "
KEY_REFUSED = (
    "the API key was refused: it would collide with the service's own "
    "fixed log text, so nothing was stored"
)

DELETE_CONFIRM_WORD = "DELETE"

DELETE_CONFIRM_PROMPT = (
    f"type {DELETE_CONFIRM_WORD} to delete everything stored for this installation"
)

# What each removal takes and what it does not do (issue #1404): with no
# stored credentials a review does not stop, it runs on the operator's key
# (D89), so an admin who revokes to keep diffs at home has to know it.
_REVIEWS_GO_ON = (
    " Reviews of repositories on the operator's list then run on the "
    "operator's own key and model provider. To stop reviews, remove the App "
    "from the repository."
)
REVOKE_STATEMENT = (
    "This removes the key, the endpoint and the model. The other settings "
    "and the consent stay." + _REVIEWS_GO_ON
)
_LABELS = tuple(SETTING_LABELS.values())
DELETE_STATEMENT = (
    f"This removes the {', the '.join(_LABELS[:-1])} and the {_LABELS[-1]}."
    + _REVIEWS_GO_ON
)

DELETE_MISMATCH = "the confirmation word did not match; nothing was deleted"

CONSENT_UNCHECKED = "the acknowledgement checkbox was not checked; nothing was recorded"

CAP_STATEMENT = (
    "No cap set means no installation cap applies; the per-repo daily "
    "budget and the operator's max per review remain the outer bounds "
    "either way — whichever bound is stricter governs each review."
)

# The daily-cap refusal, the phrase `config.parse_daily_cap` raises with.
# The bound it names ($10000) is `config.MAX_CAP_USD`; the test pins the
# two together so they cannot drift.
CAP_REFUSED = (
    "the daily cap must be a dollar amount between $0.01 and $10000 "
    "with at most two decimal places, or empty to clear it (no cap set "
    "means none applies; the per-repo daily budget and the operator's "
    "max per review remain the outer bounds either way)"
)

# The review-limit defaults (D1169): what the two values do, and the
# refusals `config.parse_review_limits` raises with. The bounds they name
# are `config.MAX_CAP_USD` and the store's `MAX_REVIEW_WALL_S`; the test
# pins them together so they cannot drift.
LIMITS_STATEMENT = (
    "These apply to every repository this installation covers whose own "
    "REVIEW.md does not set that value; a repository's REVIEW.md line "
    "wins. The operator's max per review and longest review still bound "
    "both: a value past them is clamped when the review runs, and the "
    "review says so. A ceiling set here is used as given and does not "
    "grow with the size of the change. Leave a field empty for no default."
)
CEILING_REFUSED = (
    "the per-review ceiling must be a dollar amount between $0.01 and "
    "$10000 with at most two decimal places, or empty for no default. "
    "Nothing was changed"
)
WALL_REFUSED = (
    "the review time limit must be a whole number of seconds between 1 and "
    "999999, or empty for no default. Nothing was changed"
)

# The model-tier floor (D1173): what it does, and the refusal for a
# value that is not one of the page's own options.
TIER_FLOOR_STATEMENT = (
    "The lowest model tier a review of any repository this installation "
    "covers may run on. A repository's REVIEW.md may ask for a higher "
    "tier and cannot go below this one. The operator decides which model "
    "serves each tier; where the operator has set no model for a tier, "
    "the review runs on the standard model and says so. A review on this "
    "installation's own model endpoint uses that endpoint's one model."
)
# D1178: shown under the floor when the tier it names has no model in
# this page's own configuration. The page shares the service's
# environment shape but is its own process, so the text says whose
# configuration was read.
TIER_FLOOR_UNSERVED = (
    "This page's configuration names no model for the strong tier, so a "
    "review held to this floor runs on the standard model and its draft "
    "says so. The operator sets the strong tier's model."
)
# The review-mode cap (D1304): what it does, and the refusal for a value
# that is not one of the page's own options.
MODE_CAP_STATEMENT = (
    "The deepest review mode a review of any repository this installation "
    "covers may run in. A repository's REVIEW.md may ask for a deeper mode "
    "and is held to this cap, and the operator's own maximum still applies "
    "above it. Quick is the default; deep runs the review on the strong "
    "model tier. Each posted review names the mode it ran in and any cap "
    "that held it back."
)
MODE_CAP_REFUSED = (
    "the review-mode cap must be quick or deep, or no cap. Nothing was changed"
)
TIER_FLOOR_REFUSED = (
    "the model-tier floor must be fast, standard or strong, or no floor. "
    "Nothing was changed"
)

# What a change that was made is confirmed with, once (issue #1401). Never
# the key, and of the values only the cap.
CONSENT_SAVED = "Consent recorded"
CREDENTIALS_SAVED = "Key, endpoint and model saved"
CREDENTIALS_REVOKED = "Key revoked, and the endpoint and the model removed"
CAP_SAVED_PREFIX = "Daily cap set to $"
CAP_CLEARED = "Daily cap cleared"
LIMITS_SAVED = "Review limits saved"
TIER_FLOOR_SAVED = "Model tier floor saved"
MODE_CAP_SAVED = "Review mode cap saved"
DELETED = "Everything stored for this installation was deleted, and you were signed out"

# The fixed texts whose words a tenant key must not collide with (D89's
# r2 record, n-c: refusing colliding keys is part B's intake check). The
# service's fixed refusals are the log text that is guaranteed to
# exist; the residual beyond this enumerated set is named in D90.
REDACTION_GUARD_TEXTS: tuple[str, ...] = (
    CONSENT_STATEMENT,
    CONSENT_PROMPT,
    CONSENT_REFUSED,
    CONSENT_UNCHECKED,
    ADMIN_REFUSED,
    GATE_REFUSED,
    CSRF_REFUSED,
    LOGIN_CHANGED,
    SESSION_EXPIRED,
    RATE_LIMITED,
    LOGIN_FAILED,
    GITHUB_CHECK_FAILED,
    DELETE_CONFIRM_PROMPT,
    DELETE_STATEMENT,
    REVOKE_STATEMENT,
    DELETE_MISMATCH,
    CAP_STATEMENT,
    CAP_REFUSED,
    LIMITS_STATEMENT,
    CEILING_REFUSED,
    WALL_REFUSED,
    TIER_FLOOR_STATEMENT,
    TIER_FLOOR_UNSERVED,
    TIER_FLOOR_REFUSED,
    MODE_CAP_STATEMENT,
    MODE_CAP_REFUSED,
    CONSENT_SAVED,
    CREDENTIALS_SAVED,
    CREDENTIALS_REVOKED,
    CAP_SAVED_PREFIX,
    CAP_CLEARED,
    LIMITS_SAVED,
    TIER_FLOOR_SAVED,
    MODE_CAP_SAVED,
    DELETED,
    STORE_REFUSED_PREFIX,
    STORE_UNREAD_PREFIX,
    ENDPOINT_REFUSED_PREFIX,
    MODEL_REFUSED_PREFIX,
    KEY_REFUSED,
    KEY_REFUSED_PREFIX,
    KEY_UNUSABLE,
    CONSENT_REQUIRED,
    STORE_BROKEN,
    CHANGE_NOT_CONFIRMED,
    CONSENT_MISSING_AT_COMMIT,
    BUDGET_REACHED,
    CAP_REACHED,
    STORE_UNAVAILABLE,
)
