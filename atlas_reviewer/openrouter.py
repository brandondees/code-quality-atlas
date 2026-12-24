# SPDX-License-Identifier: MIT
"""Live OpenRouter model provider, pinned to the approved pilot settings.

- The model defaults to `anthropic/claude-haiku-5.5`. `ATLAS_MODEL` or
  `--model` selects another id; the previous default,
  `anthropic/claude-sonnet-5.5`, stays one such id. No `models` fallback list, no plugins, no
  web search. A response is accepted only from the configured id, or from
  a dated revision of that id (`<id>-YYYYMMDD`).
- Provider routing stays pinned (`provider.only`, `allow_fallbacks:
  false`, `require_parameters: true`, `data_collection: deny`) per
  https://openrouter.ai/docs/guides/routing/provider-selection (fetched
  2026-11-07). `allow_fallbacks`, `require_parameters`, and
  `data_collection` are not configurable. `zdr: true` is the default
  and is turned off by `ATLAS_REQUIRE_ZDR=false` or `--no-require-zdr`
  (D57). `max_price` is the highest prompt and completion price among
  the selected endpoint rows, not the catalog headline. `only` defaults
  by model (`_default_providers`): an Anthropic-family route
  (`anthropic/...`) pins the single endpoint `google-vertex/global`, so
  one lens's consecutive turns share that endpoint's prompt cache
  instead of spreading across every eligible Bedrock and Vertex
  endpoint, each of which keeps its own cache (issue #695: on the
  2026-11-14 trials, 72 of 146 Sonnet turns on #661 and 46 of 179 on
  #640 missed the previous turn's cache while all 358 Sonnet calls
  went to Bedrock under the bare-slug pin, and Haiku on Google Vertex
  missed none of its 217 turns). Three tags had a `safety_retention:
  false` ZDR row for both that Sonnet and that Haiku on the list
  fetched 2026-11-15: `google-vertex/global`, `google-vertex/europe`,
  and `amazon-bedrock/eu-west-1`. `google-vertex/global` is the
  cheapest of the three (cache read $0.10 and cache write $2.50 per
  million, against $0.11/$2.75 on both others), and it is region-unbound,
  where the other two are residency-bound. A cheaper or equal row
  outside that set does not qualify: the bare `amazon-bedrock` tag
  prices the same as `google-vertex/global` for Sonnet but has no
  Haiku row at all, and a bare slug expands to every eligible regional
  endpoint of that provider — the spreading this pin removes. The old
  four-slug default refused Haiku outright against that list (the bare
  `amazon-bedrock` and `google-vertex/us` slugs have no Haiku row), so
  the single-endpoint default is also what makes a default-config
  Haiku route runnable. Any other model keeps the slugs
  named by the 2026-11-07 public-list check (`PINNED_PROVIDERS`).
  `ATLAS_PROVIDERS` or `--providers` replaces either default, and a
  single slug is a valid pin. That page's "Base Slug
  Matching" says a bare provider slug in `only` matches every eligible
  endpoint of that provider, regions included.
  https://openrouter.ai/docs/guides/features/in-region-routing
  ("Regional Endpoints on the Global Domain") says a bare
  `amazon-bedrock` does not pin that provider's regional-surcharge
  endpoints, so those region slugs are not part of the default pin.
- Before any completion the public endpoint list is read, without the
  key. With the ZDR requirement on (the default) that is
  `GET /api/v1/endpoints/zdr`. The guide that names that URL is
  https://openrouter.ai/docs/guides/features/zdr (fetched 2026-11-12).
  It says the list includes Safety Retention endpoints. Each row's
  `safety_retention` boolean was on that list the same day. A requested
  slug is eligible only when every row for this model and that exact
  tag has `safety_retention: false`, and every child tag
  (`<slug>/...`) on the list for this model does too. A child that is
  Safety Retention refuses the parent, because `only` of the parent can
  expand to it. A slug with no exact row is refused, and the error names
  child tags when the list has them (`deepinfra` is not a tag;
  `deepinfra/fp8` is). A non-boolean flag refuses the slug. No
  completion is sent. `zdr: true` still follows the account's Safety
  Retention choice, so the client does not rely on that choice to drop
  a listed child. `ATLAS_ALLOW_SAFETY_RETENTION=true` or
  `--allow-safety-retention` opts in to those rows. The default is off.
  With the ZDR requirement off, the read is
  `GET /api/v1/models/{author}/{slug}/endpoints` instead, so a row that
  is not on the ZDR list can still be selected. That document has no
  `safety_retention` field. The ZDR list is still read, and a tag it
  marks `safety_retention: true` is refused unless the opt-in is on.
  An unreadable ZDR list refuses the call. `data_collection: deny`
  stays on either way. The list and the model
  catalog are read once per provider and reused for later completions
  in that review. The catalog confirms the model id. Prices, context
  and the completion limit come from the selected rows (D57).
- `reasoning` is sent only when every eligible row lists `reasoning` in
  `supported_parameters`. On the agentic path it carries the configured
  reasoning effort (`reasoning.effort`, `ATLAS_REASONING_EFFORT` or
  `--reasoning-effort`, default `medium`) and no token hint; an explicit
  `ATLAS_REASONING_MAX_TOKENS` sends that hint instead, the unified
  `reasoning` parameter accepting either `effort` or `max_tokens` but not
  both (https://openrouter.ai/docs/guides/best-practices/reasoning-tokens,
  fetched 2026-12-03), and the reservation depends on neither. The
  one-shot path keeps its token hint. The agentic path sends no
  `exclude`, so the response carries the turn's `reasoning_details`
  back, and the tool loop replays them unmodified and in order on that
  turn's assistant message in the next request (the same document's
  "Preserving Reasoning"); the blocks stay in memory only and reach no
  file, draft, trace or log, and a response without a non-empty array
  of reasoning-detail objects (none, an empty one, a non-array, or one
  carrying a non-object entry) produces the message the service always
  sent. `cache_control` is sent on every
  Anthropic-family route (`anthropic/...`) even when no row lists it:
  OpenRouter does not advertise the parameter, and a ZDR Bedrock
  endpoint still honors it (D57, amending D51). Other models keep the
  intersection. `max_tokens` is always sent, at the configured output
  cap, or at the cap a caller passes for one completion, which is then
  also what the bound check and the reservation price. A caller that
  asks for reasoning off (the bench judge) gets `reasoning:
  {"enabled": false}` in place of the hint, and a route whose rows do
  not all list `reasoning` refuses the call before it is sent.
  `require_parameters` stays true.
- `preflight()` must pass before any inference: it reads the key's own
  status (`GET /api/v1/key`) and refuses unless the key has credit
  left -- and, when a key ceiling is configured (`--key-ceiling-usd`
  or `ATLAS_KEY_CEILING_USD`), a hard credit limit of at most it. With
  no ceiling configured the key's own limit is not checked: a
  high-limit or unlimited key is accepted, and the per-review budgets
  (calls and dollars) remain the spend control. A key whose
  `include_byok_in_limit` is false or
  absent is accepted. A key ceiling is set only by `--key-ceiling-usd`
  or `ATLAS_KEY_CEILING_USD`: unset, there is none.
- The public catalog entry is fetched once per provider for the review
  and reused, without the key. Every limit is checked in code before a
  request is sent;
  each attempt, retries included, reserves its worst-case cost in a
  per-review `ReviewBudget` first, capped at the lower of the review
  budget and the key's remaining credit as read by the preflight. Actual usage and cost are read from the
  response's `usage` object.
- The key's own usage counter (`GET /api/v1/key`) is read once, by the
  preflight, and never after inference. It can lag a completion by about 90
  seconds (one owner-reported pilot observation, not checked against
  OpenRouter's documentation), so a $0 readback right after a call is
  expected and is not a mismatch with the per-response cost recorded here.
  Spend is reconciled from the response, never from that counter.
  Settlement rule. When `usage.is_byok` is boolean false, the call settles
  `usage.cost` and a reported `cost_details.upstream_inference_cost` is not
  added, with two over-counts: an upstream amount larger than `usage.cost`
  settles at that amount, and an upstream value that is present, not null
  and unreadable keeps the full reservation. A null or absent upstream
  settles `usage.cost`; with no usable `usage.cost` it is priced from the
  highest selected-endpoint rates, or, when the response reports cache
  read or write counts, with those counts at those endpoints' cache rates
  (`_prompt_cost`), and upstream is still not added. For any other
  `is_byok` value a reported upstream cost is added. A call with `is_byok`
  true and no upstream cost keeps its full reservation. A present,
  non-null, unreadable upstream value keeps the reservation on any
  response, including an explicitly non-BYOK one. A null upstream
  keeps the reservation unless `is_byok` is exactly false. The
  settlement line records the raw upstream value on an explicit
  non-BYOK call, cut to 200 characters.
  The SDK says that on a BYOK request `cost` is the OpenRouter fee only
  (https://openrouter.ai/docs/client-sdks/typescript/models/decisionsresponseusage,
  fetched 2026-11-11). The usage-accounting page calls `cost` the total
  charged to the account and does not say whether a non-BYOK `cost`
  already includes the upstream amount
  (https://openrouter.ai/docs/cookbook/administration/usage-accounting,
  fetched 2026-11-11) (verify). The rule is policy: on PR #585 (2026-11-11)
  the key charge equalled `usage.cost` and the previous sum settled twice
  that. A key whose `include_byok_in_limit` is not true passes preflight
  and the run is in no-BYOK mode: a response is used only when
  `usage.is_byok` is boolean false. True, a missing field, any other
  value, or an HTTP 200 whose body cannot be parsed raises
  `ByokRefusedError` after the call is settled, so the review stops
  before another model call. OpenRouter's usage cookbook shows
  `is_byok: false` on its Responses API example and omits the field from
  its Chat Completions example, and the SDK types it as optional
  (https://openrouter.ai/docs/cookbook/administration/usage-accounting,
  fetched 2026-11-11), so a missing field is not evidence the call was
  non-BYOK.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, NoReturn

from atlas_reviewer.attribution import Attribution
from atlas_reviewer.budget import (
    BudgetRefusedError,
    CallLimits,
    CallRecord,
    ReviewBudget,
    check_tokens,
    input_token_bound,
    worst_case_usd,
)
from atlas_reviewer.http import HttpResponse, Transport, safe_url
from atlas_reviewer.lens_loop import ReasoningSetting
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    ByokRefusedError,
    Json,
    KeyRefusedError,
    ResponseTooLargeError,
    body_excerpt,
    with_body_excerpt,
)
from atlas_reviewer.pricing import (
    KeyStatus,
    ModelTerms,
    PricingUnknownError,
    max_rate,
    money,
    optional_rate,
    parse_key_status,
    parse_model_terms,
    tiers,
)
from atlas_reviewer.prompt import Prompt

API_URL = "https://openrouter.ai/api/v1"
MODEL_ID = "anthropic/claude-haiku-5.5"
ENV_MODEL = "ATLAS_MODEL"
ENV_PROVIDERS = "ATLAS_PROVIDERS"
ENV_ALLOW_SAFETY_RETENTION = "ATLAS_ALLOW_SAFETY_RETENTION"
ENV_REQUIRE_ZDR = "ATLAS_REQUIRE_ZDR"
ENV_KEY_CEILING_USD = "ATLAS_KEY_CEILING_USD"
# Slugs named by the 2026-11-07 public-list check and the routing docs.
# Not an inventory of every Bedrock region: those were reported, not named.
# This is the non-Anthropic default pin, not a closed set of slugs a
# request may name.
PINNED_PROVIDERS = (
    "amazon-bedrock",
    "google-vertex/europe",
    "google-vertex/global",
    "google-vertex/us",
)
# One endpoint for every Anthropic-family route (issue #695): a bare
# provider slug matches every eligible endpoint of that provider and each
# endpoint keeps its own prompt cache, so the four-slug pin let a lens's
# turns alternate between independent caches. Of the three tags with a
# ZDR `safety_retention: false` row for both Sonnet and Haiku on
# the list fetched 2026-11-15 (this one, `google-vertex/europe`, and
# `amazon-bedrock/eu-west-1`), this is the only region-unbound one; on
# that list, at Sonnet's rates, it was also the cheapest (read $0.10,
# write $2.50 per million against $0.11/$2.75).
ANTHROPIC_PINNED_PROVIDERS = ("google-vertex/global",)
_MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9._+-]*/[a-z0-9][a-z0-9._+-]*$")
_PROVIDER_SLUG = re.compile(r"^[a-z0-9][a-z0-9._+-]*(?:/[a-z0-9][a-z0-9._+-]*)*$")
RETRYABLE = frozenset({408, 429, 500, 502, 503, 504})
# The statuses that refuse the key itself (D92, as its fix round 3
# settles the mapping): credit exhausted and the authentication refusal.
# A 403 is NOT here: OpenRouter also returns it for a request whose input
# was flagged, which is a per-request refusal of content, not a key
# problem -- one flagged lens call must not halt the review, so 403 stays
# a plain per-call BoundaryError.
KEY_REFUSAL_CAUSES = {
    401: KEY_AUTH_REFUSED,
    402: KEY_OUT_OF_CREDIT,
}
_PER_MILLION = Decimal(1_000_000)
# A numeric Retry-After above this waits this long; the 3-call cap still bounds
# how many waits a review can make.
_MAX_RETRY_WAIT = 8.0


# OpenRouter's spending caps (its "Budget errors" and "Handling 402
# errors" docs, read 2026-12-13): a 403 whose `error.metadata.limit_source`
# names one of these is a spent key limit or budget -- the key itself is
# refused until the window resets, unlike a flagged-content 403, which
# carries no such source -- and a 402 whose source is the in-flight
# budget is transient (concurrent requests' holds), not a dry key.
SPENT_LIMIT_SOURCES = frozenset(
    {
        "openrouter_key_limit",
        "openrouter_workspace_budget",
        "openrouter_guardrail_budget",
    }
)
IN_FLIGHT_LIMIT_SOURCE = "openrouter_in_flight_budget"
_LIMIT_SOURCE_SCAN_BYTES = 64 * 1024


def limit_source(body: bytes | None) -> str:
    """The error body's `error.metadata.limit_source`, or empty. Only the
    first `_LIMIT_SOURCE_SCAN_BYTES` are parsed; the body is discarded
    after the check and never reaches an error message."""
    if not body or len(body) > _LIMIT_SOURCE_SCAN_BYTES:
        return ""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return ""
    error = data.get("error") if isinstance(data, dict) else None
    metadata = error.get("metadata") if isinstance(error, dict) else None
    source = metadata.get("limit_source") if isinstance(metadata, dict) else None
    return source if isinstance(source, str) else ""


def credit_balance_too_low(body: bytes | None) -> bool:
    """Anthropic's out-of-credit 400, recognized only by both markers.

    The body is decoded for the check and then discarded. The error the
    caller raises carries neither the body nor the key."""
    if not body:
        return False
    text = body.decode("utf-8", errors="replace")
    return (
        "invalid_request_error" in text
        and "credit balance is too low" in text.casefold()
    )


def key_refusal_or_boundary(
    status: int,
    message: str,
    *,
    body: bytes | None = None,
    byok: bool = False,
) -> BoundaryError:
    """The error a non-200 chat-completion status raises (D92). A 401 or
    402 refused the key itself: a `KeyRefusedError`, a review error the
    review stops on at once and never retries, whose `review_error` is the
    fixed cause text the draft and the posted error name. On a BYOK
    source only, Anthropic's HTTP 400 ``invalid_request_error`` whose
    message says the credit balance is too low is that same out-of-credit
    refusal (D94). A 403 is a per-call boundary error, not a key refusal.
    Any other status, including that 400 on the pilot key, stays the
    plain boundary error it was. Two exceptions (D1254): a 403 whose body
    names a spent key limit or budget is the out-of-credit refusal, and a
    402 whose body names the in-flight budget is a per-call boundary
    error. The message is controller text -- a
    status and a safe URL, never a response body and never key material.
    The body's own words about the failure ride separately, as a short
    excerpt on `body_excerpt` (issue #926): the trace span and the
    internal failure details render it (scrubbed); the posted comment
    never carries lens failure text at all."""
    excerpt = body_excerpt(body)
    if byok and status == 400 and credit_balance_too_low(body):
        return with_body_excerpt(
            KeyRefusedError(message, review_error=KEY_OUT_OF_CREDIT), excerpt
        )
    source = limit_source(body) if status in {402, 403} else ""
    if status == 403 and source in SPENT_LIMIT_SOURCES:
        # D1254: a spent key limit or budget refuses every later call
        # too, so it stops the review and advances the funding source the
        # way a dry key does, instead of failing each lens call in turn.
        return with_body_excerpt(
            KeyRefusedError(message, review_error=KEY_OUT_OF_CREDIT), excerpt
        )
    if status == 402 and source == IN_FLIGHT_LIMIT_SOURCE:
        # D1254: other requests' holds filled the in-flight budget; the
        # key is not dry, so this one call fails and the source stays.
        return with_body_excerpt(BoundaryError(message), excerpt)
    cause = KEY_REFUSAL_CAUSES.get(status)
    if cause is None:
        return with_body_excerpt(BoundaryError(message), excerpt)
    return with_body_excerpt(KeyRefusedError(message, review_error=cause), excerpt)


@dataclass(frozen=True)
class ModelRoute:
    """The model and provider pin for one provider instance."""

    model_id: str
    providers: tuple[str, ...]
    allow_safety_retention: bool
    require_zdr: bool = True


@dataclass(frozen=True)
class SelectedEndpoints:
    """Eligible rows for the route, and the parameters they all list."""

    providers: tuple[str, ...]
    supported: frozenset[str]
    rows: tuple[Mapping[str, Any], ...]
    require_zdr: bool


def _model_id(raw: str) -> str:
    model = raw.strip()
    if _MODEL_ID.fullmatch(model) is None:
        raise BudgetRefusedError(
            f"refusing inference: {model!r} is not an OpenRouter model id"
        )
    return model


def _provider_slugs(slugs: Sequence[str]) -> tuple[str, ...]:
    """Drop duplicates. An empty list, or a slug that is not a provider
    tag, is refused before any request: `only: []` would drop the pin."""
    if not slugs:
        raise BudgetRefusedError("refusing inference: provider allowlist is empty")
    cleaned: list[str] = []
    for slug in slugs:
        text = slug.strip()
        if _PROVIDER_SLUG.fullmatch(text) is None:
            raise BudgetRefusedError(
                f"refusing inference: {slug!r} is not a provider slug"
            )
        if text not in cleaned:
            cleaned.append(text)
    return tuple(cleaned)


def _split_providers(raw: str) -> tuple[str, ...]:
    parts = [part.strip() for part in raw.split(",")]
    if any(part == "" for part in parts):
        raise BudgetRefusedError(
            "refusing inference: provider allowlist has an empty slug"
        )
    return _provider_slugs(parts)


def _bool_flag(value: bool) -> bool:
    if not isinstance(value, bool):
        raise BudgetRefusedError(
            "refusing inference: allow_safety_retention must be a boolean"
        )
    return value


def _safety_retention_flag(raw: str | None) -> bool:
    """Unset is off. Only `true` and `false` (any case) are values."""
    if raw is None or raw.strip() == "":
        return False
    value = raw.strip().lower()
    if value == "true":
        return True
    if value == "false":
        return False
    raise BudgetRefusedError(
        f"{ENV_ALLOW_SAFETY_RETENTION} must be true or false, not {raw!r}"
    )


def _require_zdr_flag(raw: str | None) -> bool:
    """Unset is on. Only `true` and `false` (any case) are values."""
    if raw is None or raw.strip() == "":
        return True
    value = raw.strip().lower()
    if value == "true":
        return True
    if value == "false":
        return False
    raise BudgetRefusedError(f"{ENV_REQUIRE_ZDR} must be true or false, not {raw!r}")


def model_route(
    env: Mapping[str, str],
    *,
    model: str | None = None,
    providers: str | None = None,
    allow_safety_retention: bool = False,
    require_zdr: bool | None = None,
) -> ModelRoute:
    """A model or provider flag wins over its environment variable. An
    empty flag is refused. An empty variable is unset, so the default
    stands: the slugs `_default_providers` names for the model — one
    endpoint for an Anthropic-family route, the four-slug pin otherwise.
    Safety Retention is on when the flag is set or
    `ATLAS_ALLOW_SAFETY_RETENTION` is true. The flag is store_true, so
    it cannot turn a true environment variable off. The ZDR requirement
    stays on unless `require_zdr` is false (`--no-require-zdr`) or
    `ATLAS_REQUIRE_ZDR` is false. The flag wins, so a true environment
    variable does not keep the requirement on."""
    _bool_flag(allow_safety_retention)
    if require_zdr is None:
        required = _require_zdr_flag(env.get(ENV_REQUIRE_ZDR))
    elif isinstance(require_zdr, bool):
        required = require_zdr
    else:
        raise BudgetRefusedError("refusing inference: require_zdr must be a boolean")
    if model is not None:
        if model.strip() == "":
            raise BudgetRefusedError("refusing inference: model id is empty")
        model_id = _model_id(model)
    else:
        raw_model = env.get(ENV_MODEL)
        model_id = (
            MODEL_ID
            if raw_model is None or raw_model.strip() == ""
            else _model_id(raw_model)
        )
    if providers is not None:
        if providers.strip() == "":
            raise BudgetRefusedError("refusing inference: provider allowlist is empty")
        slugs = _split_providers(providers)
    else:
        raw_providers = env.get(ENV_PROVIDERS)
        slugs = (
            _default_providers(model_id)
            if raw_providers is None or raw_providers.strip() == ""
            else _split_providers(raw_providers)
        )
    allow = allow_safety_retention or _safety_retention_flag(
        env.get(ENV_ALLOW_SAFETY_RETENTION)
    )
    return ModelRoute(model_id, slugs, allow, required)


def _default_providers(model_id: str) -> tuple[str, ...]:
    """The default `provider.only` slugs for one model id.

    An Anthropic-family route pins one endpoint, so a lens's consecutive
    turns share one prompt cache (issue #695). Every other model keeps the
    four-slug pin.
    """
    if model_id.startswith("anthropic/"):
        return ANTHROPIC_PINNED_PROVIDERS
    return PINNED_PROVIDERS


def _safety_flag(row: Json) -> bool | None:
    flag = row.get("safety_retention")
    if flag is True or flag is False:
        return flag
    return None


def _endpoint_rows(data: Json, model_id: str) -> list[Mapping[str, Any]]:
    """Rows from the ZDR list (`data` is an array) or from
    `GET /api/v1/models/{id}/endpoints` (`data.endpoints` is the array).

    Both documents are snake_case. `tag` is the provider slug.
    `provider_name` is a display name, such as ``Amazon Bedrock`` next
    to ``amazon-bedrock``, and is not read. A row for another model is
    ignored. A row with no model id on the nested document is this model.
    """
    payload = data.get("data")
    if isinstance(payload, list):
        rows: list[Mapping[str, Any]] = []
        for item in payload:
            if not isinstance(item, Mapping):
                raise PricingUnknownError("endpoint list has a non-object entry")
            rows.append(item)
        return rows
    if isinstance(payload, Mapping):
        listed = payload.get("id")
        if listed is not None and listed != model_id:
            raise PricingUnknownError(
                f"endpoint list is for {listed!r}, not {model_id!r}"
            )
        endpoints = payload.get("endpoints")
        if not isinstance(endpoints, list):
            raise PricingUnknownError("endpoint list has no endpoints array")
        rows = []
        for item in endpoints:
            if not isinstance(item, Mapping):
                raise PricingUnknownError("endpoint list has a non-object entry")
            row = dict(item)
            if row.get("model_id") in (None, model_id):
                row["model_id"] = model_id
                rows.append(row)
        return rows
    raise PricingUnknownError("endpoint list has no data array")


def _row_tag(row: Mapping[str, Any]) -> str | None:
    """The provider slug. `provider_name` is the display name, not a slug."""
    tag = row.get("tag")
    if isinstance(tag, str) and tag != "":
        return tag
    return None


def served_provider_slugs(
    rows: Sequence[Mapping[str, Any]], served: object
) -> tuple[str, ...]:
    """The endpoint rows' slugs the served response's provider text names.

    The text is untrusted and arrives here for its one parse: a string
    matches the rows whose `tag` or `provider_name` equals it exactly,
    in first-seen row order, and anything else -- a missing field, a
    non-string, an empty text -- matches nothing. A display name several
    rows share names all of them: the response text does not say which
    regional endpoint served the call, so the reader of the tuple decides
    what an ambiguous match is worth."""
    if not isinstance(served, str) or served == "":
        return ()
    found: list[str] = []
    for row in rows:
        tag = _row_tag(row)
        name = row.get("provider_name")
        named = served == tag or (
            isinstance(name, str) and name != "" and served == name
        )
        if named and tag is not None and tag not in found:
            found.append(tag)
    return tuple(found)


def _row_parameters(row: Mapping[str, Any]) -> frozenset[str]:
    params = row.get("supported_parameters")
    if not isinstance(params, list) or not all(isinstance(p, str) for p in params):
        return frozenset()
    return frozenset(params)


def select_endpoints(data: Json, route: ModelRoute) -> SelectedEndpoints:
    """Eligible rows for this route.

    With the ZDR requirement on, `data` is `GET /api/v1/endpoints/zdr`.
    With it off, `data` is `GET /api/v1/models/{id}/endpoints`. A slug is
    eligible when the list has at least one row for this model and that
    exact tag, and neither those rows nor any child tag (`<slug>/...`
    for the same model) is Safety Retention, unless the route opts in.
    On the ZDR list a missing or non-boolean `safety_retention` refuses
    the slug. On the full endpoint list a missing flag does not. A
    parent is refused when a child is Safety Retention, because
    `provider.only` of the parent can expand to that child. A slug with
    no exact row is refused, and the refusal names child tags when the
    list has them. `supported` intersects `supported_parameters` across
    the exact rows and those children. A parameter list that is missing
    or not a list of strings contributes an empty set, so the request
    omits `reasoning`. `cache_control` is not decided here: Anthropic-family
    routes send it anyway (D57). `max_tokens` is not optional.
    """
    items = _endpoint_rows(data, route.model_id)
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for item in items:
        if item.get("model_id") != route.model_id:
            continue
        tag = _row_tag(item)
        if tag is None:
            continue
        grouped.setdefault(tag, []).append(item)
    problems: list[str] = []
    chosen: list[Json] = []
    for tag in route.providers:
        rows = grouped.get(tag, [])
        children = sorted(child for child in grouped if child.startswith(tag + "/"))
        child_rows = [row for child in children for row in grouped[child]]
        if not rows:
            kind = "ZDR row" if route.require_zdr else "endpoint"
            if children:
                problems.append(
                    f"{tag} has no {kind} for {route.model_id}; pin an exact "
                    "tag (" + ", ".join(children[:8]) + ")"
                )
            else:
                problems.append(f"{tag} has no {kind} for {route.model_id}")
            continue
        scope = (*rows, *child_rows)
        if route.require_zdr and any(_safety_flag(row) is None for row in scope):
            problems.append(
                f"{tag} has a ZDR row whose safety_retention is not a boolean"
            )
            continue
        if not route.allow_safety_retention and any(
            _safety_flag(row) is True for row in scope
        ):
            problems.append(
                f"{tag} has a Safety Retention endpoint for {route.model_id}"
                + (
                    " (a child tag provider.only can expand to)"
                    if any(_safety_flag(row) is True for row in child_rows)
                    else ""
                )
            )
            continue
        chosen.extend(scope)
    if problems:
        if route.require_zdr:
            raise BudgetRefusedError(
                "refusing inference: no eligible zero-data-retention endpoint ("
                + "; ".join(problems)
                + "). zdr and data_collection deny stay on. Safety Retention "
                f"requires {ENV_ALLOW_SAFETY_RETENTION}=true or "
                "--allow-safety-retention."
            )
        raise BudgetRefusedError(
            "refusing inference: no eligible endpoint ("
            + "; ".join(problems)
            + "). data_collection deny stays on. Safety Retention "
            f"requires {ENV_ALLOW_SAFETY_RETENTION}=true or "
            "--allow-safety-retention."
        )
    supported = _parameter_intersection(chosen)
    return SelectedEndpoints(
        route.providers, supported, tuple(chosen), route.require_zdr
    )


def _parameter_intersection(rows: Sequence[Mapping[str, Any]]) -> frozenset[str]:
    sets = [_row_parameters(row) for row in rows]
    if not sets:
        return frozenset()
    return frozenset.intersection(*sets)


def _per_million(rate: Decimal, what: str) -> float:
    value = float(rate * _PER_MILLION)
    if not math.isfinite(value):
        raise PricingUnknownError(f"{what} is not a finite per-million price")
    return value


def _positive_count(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise PricingUnknownError(f"{what} is missing or not a positive integer")
    return value


def _refuse_marked_safety_retention(data: Json, route: ModelRoute) -> None:
    """A ZDR-list tag marked Safety Retention stays opt-in.

    The full endpoint list does not carry `safety_retention`. This
    checks the ZDR list for the pinned tags and their child tags.
    A tag that is not on that list is not marked, so it is allowed.
    The opt-in allows a marked tag. A present flag that is not a
    boolean refuses the call.
    """
    items = _endpoint_rows(data, route.model_id)
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for item in items:
        if item.get("model_id") != route.model_id:
            continue
        tag = _row_tag(item)
        if tag is None:
            continue
        grouped.setdefault(tag, []).append(item)
    problems: list[str] = []
    for tag in route.providers:
        children = sorted(child for child in grouped if child.startswith(tag + "/"))
        scope = [
            *grouped.get(tag, []),
            *[row for child in children for row in grouped[child]],
        ]
        for row in scope:
            if "safety_retention" in row and _safety_flag(row) is None:
                problems.append(
                    f"{tag} has a ZDR row whose safety_retention is not a boolean"
                )
                break
            if _safety_flag(row) is True and not route.allow_safety_retention:
                problems.append(
                    f"{tag} has a Safety Retention endpoint for {route.model_id}"
                )
                break
    if problems:
        raise BudgetRefusedError(
            "refusing inference: Safety Retention stays opt-in ("
            + "; ".join(problems)
            + f"). {ENV_ALLOW_SAFETY_RETENTION}=true or "
            "--allow-safety-retention is required. data_collection deny stays on."
        )


def _row_label(row: Mapping[str, Any], index: int) -> str:
    tag = row.get("tag")
    if isinstance(tag, str) and tag:
        return tag
    return f"row {index}"


def _labels_at(pairs: Sequence[tuple[str, int]], target: int) -> str:
    names: list[str] = []
    for label, value in pairs:
        if value == target and label not in names:
            names.append(label)
    return ", ".join(names)


def terms_from_endpoints(
    rows: Sequence[Mapping[str, Any]], model_id: str
) -> ModelTerms:
    """Prices and limits from the rows the route itself selected.

    Prompt and completion are the highest rate on any selected row,
    including that row's `pricing.overrides`, so `max_price` and the
    reservation cover a long-context tier as well as the base. Context
    and the completion limit are the smallest, so a tighter endpoint
    cannot be asked for more than it serves. `max_prompt_tokens`, when
    a row sets a positive integer, is the smallest such ceiling. A null
    is the same as a missing key: that row adds no prompt ceiling. A
    selected row with no pricing object, a zero required rate, or a
    missing limit refuses the call. Catalog headline numbers are not
    read here.
    """
    if not rows:
        raise PricingUnknownError("no endpoint rows to price")
    prompts: list[Decimal] = []
    completions: list[Decimal] = []
    contexts: list[tuple[str, int]] = []
    outputs: list[tuple[str, int]] = []
    prompt_caps: list[tuple[str, int]] = []
    requests: list[Decimal] = []
    reasonings: list[Decimal] = []
    cache_reads: list[Decimal] = []
    cache_writes: list[Decimal] = []
    for index, row in enumerate(rows):
        pricing = row.get("pricing")
        if not isinstance(pricing, Mapping):
            raise PricingUnknownError(f"endpoint row {index} has no pricing object")
        label = _row_label(row, index)
        try:
            row_tiers = tiers(pricing)
            prompt = max_rate(row_tiers, "prompt", required=True)
            completion = max_rate(row_tiers, "completion", required=True)
        except PricingUnknownError as exc:
            raise PricingUnknownError(f"endpoint row {index} ({label}): {exc}") from exc
        if prompt == 0:
            raise PricingUnknownError(f"endpoint row {index} pricing.prompt is zero")
        if completion == 0:
            raise PricingUnknownError(
                f"endpoint row {index} pricing.completion is zero"
            )
        prompts.append(prompt)
        completions.append(completion)
        contexts.append(
            (
                label,
                _positive_count(
                    row.get("context_length"),
                    f"endpoint row {index} context_length",
                ),
            )
        )
        outputs.append(
            (
                label,
                _positive_count(
                    row.get("max_completion_tokens"),
                    f"endpoint row {index} max_completion_tokens",
                ),
            )
        )
        # Live rows carry this key as null when the endpoint has no
        # separate prompt ceiling. Null is absence, not a bad number.
        prompt_cap = row.get("max_prompt_tokens")
        if prompt_cap is not None:
            prompt_caps.append(
                (
                    label,
                    _positive_count(
                        prompt_cap,
                        f"endpoint row {index} max_prompt_tokens",
                    ),
                )
            )
        try:
            requests.append(max_rate(row_tiers, "request", required=False))
            reasonings.append(max_rate(row_tiers, "internal_reasoning", required=False))
            write = optional_rate(
                row_tiers, "input_cache_write", "input_cache_write_1h"
            )
            read = optional_rate(row_tiers, "input_cache_read")
        except PricingUnknownError as exc:
            raise PricingUnknownError(f"endpoint row {index} ({label}): {exc}") from exc
        if write is not None:
            cache_writes.append(write)
        if read is not None:
            cache_reads.append(read)
    prompt_rate = max(prompts)
    completion_rate = max(completions)
    cache_write_rate = max(cache_writes) if cache_writes else None
    context_length = min(value for _label, value in contexts)
    completion_limit = min(value for _label, value in outputs)
    prompt_limit = min((value for _label, value in prompt_caps), default=None)
    return ModelTerms(
        model_id=model_id,
        input_rate=max(prompt_rate, cache_write_rate or Decimal(0)),
        prompt_rate=prompt_rate,
        completion_rate=completion_rate,
        reasoning_rate=max(reasonings) if reasonings else Decimal(0),
        request_fee=max(requests) if requests else Decimal(0),
        context_length=context_length,
        max_completion_tokens=completion_limit,
        cache_read_rate=max(cache_reads) if cache_reads else None,
        cache_write_rate=cache_write_rate,
        max_prompt_tokens=prompt_limit,
        context_limit_tags=_labels_at(contexts, context_length),
        completion_limit_tags=_labels_at(outputs, completion_limit),
        prompt_limit_tags=(
            "" if prompt_limit is None else _labels_at(prompt_caps, prompt_limit)
        ),
    )


def provider_preferences(
    providers: Sequence[str], terms: ModelTerms, *, require_zdr: bool
) -> dict[str, Any]:
    """The routing document.

    `allow_fallbacks` stays false, `require_parameters` stays true, and
    `data_collection` stays `deny`. `zdr` is sent only when the route
    requires zero data retention. `max_price` is the selected endpoints'
    highest prompt and completion rates. A rate that does not fit in a
    finite per-million JSON number is refused.
    """
    document: dict[str, Any] = {
        "only": list(providers),
        "allow_fallbacks": False,
        "require_parameters": True,
        "data_collection": "deny",
    }
    if require_zdr:
        document["zdr"] = True
    document["max_price"] = {
        "prompt": _per_million(terms.prompt_rate, "pricing.prompt"),
        "completion": _per_million(terms.completion_rate, "pricing.completion"),
    }
    return document


def sends_cache_control(model_id: str, supported: frozenset[str]) -> bool:
    """Whether this request carries an Anthropic cache breakpoint.

    OpenRouter does not list `cache_control` in `supported_parameters`
    for any endpoint, ZDR or not, so D51's intersection never sends it.
    A ZDR Bedrock endpoint for an Anthropic model still honors the
    breakpoint when the request sends it with `require_parameters`
    true (probed 2026-11-13). Anthropic-family model ids
    (`anthropic/...`) therefore always send it. Any other model keeps
    the intersection.
    """
    if model_id.startswith("anthropic/"):
        return True
    return "cache_control" in supported


def optional_parameters(
    supported: frozenset[str],
    reasoning: ReasoningSetting | None,
    *,
    model_id: str,
    exclude: bool = True,
) -> dict[str, Any]:
    """Parameters `require_parameters` would otherwise refuse.

    `reasoning` is included only when every selected endpoint lists it.
    The reasoning object, when sent, carries what the operator asked for:
    the configured effort, or, when an explicit token hint was set, that
    hint -- the unified `reasoning` parameter accepts either `effort` or
    `max_tokens`, not both
    (https://openrouter.ai/docs/guides/best-practices/reasoning-tokens,
    fetched 2026-12-03). A None setting sends no `reasoning` parameter at
    all: the adapter's own supported gate has already decided, and the
    two must agree. `exclude` is sent only when true: with it false
    the response carries the model's reasoning back, which the tool loop
    replays, and the tokens are billed either way. `cache_control`
    follows `sends_cache_control`.
    """
    extra: dict[str, Any] = {}
    if reasoning is not None and "reasoning" in supported:
        asked: dict[str, Any] = (
            {"max_tokens": reasoning.max_tokens}
            if reasoning.max_tokens is not None
            else {"effort": reasoning.effort}
        )
        if exclude:
            asked["exclude"] = True
        extra["reasoning"] = asked
    if sends_cache_control(model_id, supported):
        extra["cache_control"] = {"type": "ephemeral"}
    return extra


class OpenRouterProvider:
    def __init__(
        self,
        transport: Transport,
        api_key: str,
        *,
        limits: CallLimits | None = None,
        api_url: str = API_URL,
        timeout_s: float = 300.0,
        sleep: Callable[[float], None] = lambda _s: None,
        providers: Sequence[str] | None = None,
        model_id: str = MODEL_ID,
        allow_safety_retention: bool = False,
        key_ceiling: Decimal | None = None,
    ) -> None:
        self._transport = transport
        self._key = api_key
        # Set by the CLI from ATLAS_FUNDING_BYOK after construction. Unset
        # is the pilot's own behavior.
        self.byok_source = False
        # Set by the CLI once it knows the deployment and, for a review,
        # the pull request. The default still names the app.
        self.attribution = Attribution()
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._sleep = sleep
        self.budget = ReviewBudget(limits or CallLimits())
        self._key_status: KeyStatus | None = None
        self.key_ceiling = key_ceiling
        self._loaded: tuple[ModelRoute, ModelTerms, SelectedEndpoints] | None = None
        self._route = ModelRoute(MODEL_ID, PINNED_PROVIDERS, False)
        self.name = f"openrouter:{MODEL_ID}"
        self.configure(
            ModelRoute(
                _model_id(model_id),
                _provider_slugs(
                    providers
                    if providers is not None
                    else _default_providers(_model_id(model_id))
                ),
                _bool_flag(allow_safety_retention),
            )
        )

    def configure(self, route: ModelRoute) -> None:
        self._route = route
        self.name = f"openrouter:{route.model_id}"
        self._loaded = None

    def install_limits(self, limits: CallLimits) -> None:
        """Replace this provider's budget with one carrying `limits`,
        before the provider's first completion.

        The bench probe sizes the judge's and the verify step's own
        budgets from the calls their inputs need -- which the review's
        output determines for the judge -- and installs them here after
        the front preflight, which reads the key and the catalog and
        reserves nothing. A budget that has already recorded a call or a
        refusal is not replaced: re-capping a step mid-run is a
        programming error, refused fail closed."""
        if self.budget.calls or self.budget.refusals:
            raise BoundaryError(
                "the budget already carries calls or refusals; it is not replaced"
            )
        self.budget = ReviewBudget(limits)

    @property
    def route(self) -> ModelRoute:
        """The route the provider is configured with now."""
        return self._route

    @property
    def model_id(self) -> str:
        return self._route.model_id

    @property
    def _providers(self) -> tuple[str, ...]:
        return self._route.providers

    def preflight(self) -> KeyStatus:
        status = parse_key_status(
            self._get_json("/key", authed=True), allow_unlimited=True
        )
        if self.key_ceiling is not None:
            # The ceiling is opt-in (--key-ceiling-usd or the env): unset,
            # the key's own limit is not checked and the per-review
            # budgets remain the spend control.
            if status.limit is None:
                raise PricingUnknownError(
                    "the OpenRouter key has no credit limit (unlimited), "
                    f"over the ${self.key_ceiling} key ceiling configured "
                    "by --key-ceiling-usd or ATLAS_KEY_CEILING_USD"
                )
            if status.limit > self.key_ceiling:
                raise PricingUnknownError(
                    f"the OpenRouter key's credit limit ${status.limit} is over the "
                    f"${self.key_ceiling} key ceiling configured by "
                    "--key-ceiling-usd or ATLAS_KEY_CEILING_USD"
                )
        if status.limit_remaining is not None and status.limit_remaining <= 0:
            raise PricingUnknownError("the OpenRouter key has no credit remaining")
        self._key_status = status
        return status

    def usage_lines(self) -> tuple[str, ...]:
        line = f"model `{self.model_id}` via OpenRouter"
        found = self.routing()
        if found is not None:
            required, caching = found
            line += (
                f"; zdr required: {str(required).lower()}"
                f"; cache_control: {str(caching).lower()}"
            )
        facts = self.diagnosis()
        if facts is not None:
            line += (
                f"; endpoints: {facts['atlas.endpoint_tags']}"
                f"; context {facts['atlas.context_length']}"
                f" (set by {facts['atlas.context_limit_tags']})"
                f"; completion {facts['atlas.max_completion_tokens']}"
                f" (set by {facts['atlas.completion_limit_tags']})"
                f"; max_price prompt {facts['atlas.max_price_prompt']}"
                f" completion {facts['atlas.max_price_completion']}"
            )
        return (line, *self.budget.report())

    def diagnosis(self) -> dict[str, str] | None:
        """Selected tags and the terms those rows set, for logs and traces.

        None until the endpoint list has been read for the current route.
        """
        loaded = self._loaded
        if loaded is None or loaded[0] != self._route:
            return None
        terms = loaded[1]
        selected = loaded[2]
        tags: list[str] = []
        for row in selected.rows:
            tag = row.get("tag")
            if isinstance(tag, str) and tag and tag not in tags:
                tags.append(tag)
        prices = provider_preferences(
            selected.providers, terms, require_zdr=selected.require_zdr
        )["max_price"]
        return {
            "atlas.endpoint_tags": ", ".join(tags),
            "atlas.context_length": str(terms.context_length),
            "atlas.max_completion_tokens": str(terms.max_completion_tokens),
            "atlas.context_limit_tags": terms.context_limit_tags,
            "atlas.completion_limit_tags": terms.completion_limit_tags,
            "atlas.max_price_prompt": str(prices["prompt"]),
            "atlas.max_price_completion": str(prices["completion"]),
        }

    def routing(self) -> tuple[bool, bool] | None:
        """Whether this run required ZDR, and whether `cache_control` was sent.

        None until the endpoint list has been read for the current route.
        """
        loaded = self._loaded
        if loaded is None or loaded[0] != self._route:
            return None
        selected = loaded[2]
        return (
            selected.require_zdr,
            sends_cache_control(self.model_id, selected.supported),
        )

    def route_slugs(self) -> tuple[str, ...]:
        """The provider slugs this route's pin allows."""
        return self._route.providers

    def served_slugs(self, served: object) -> tuple[str, ...]:
        """The route's slugs a served response's provider text can name.

        The text is untrusted and this is its one parse: a slug matches
        the selected endpoint rows carried under that exact tag, and a
        display name matches through the rows' `provider_name`, which is
        the display the endpoint list ships beside each tag. Several
        regional endpoints can share one display name, and the response
        text does not say which region served the call, so the match is
        the set the rows name; the guard reads it fail-closed. No rows
        are loaded yet, or the text names no selected row, and the tuple
        is empty."""
        loaded = self._loaded
        if loaded is None or loaded[0] != self._route:
            return ()
        return served_provider_slugs(loaded[2].rows, served)

    def load_terms(self) -> tuple[ModelTerms, SelectedEndpoints]:
        """Endpoint prices and the selected rows for this route. No completion.

        The first call reads the catalog, to confirm the model id, and
        the endpoint list. Later calls on this provider reuse them.
        `configure` drops the snapshot. Prices and limits come from the
        selected rows. A non-200 list, a transport error, or an
        unreadable body raises and no completion is sent.
        """
        cached = self._loaded
        if cached is not None and cached[0] == self._route:
            return cached[1], cached[2]
        parse_model_terms(self._get_json(f"/model/{self.model_id}"), self.model_id)
        if self._route.require_zdr:
            document = self._get_json("/endpoints/zdr")
            selected = select_endpoints(document, self._route)
        else:
            document = self._get_json(f"/models/{self.model_id}/endpoints")
            # The full endpoint list has no safety_retention field. The
            # ZDR list still names those rows. An unreadable list refuses
            # the call before a completion is sent.
            zdr_list = self._get_json("/endpoints/zdr")
            selected = select_endpoints(document, self._route)
            _refuse_marked_safety_retention(zdr_list, self._route)
        terms = terms_from_endpoints(selected.rows, self.model_id)
        self._loaded = (self._route, terms, selected)
        return terms, selected

    def complete(
        self,
        prompt: Prompt,
        *,
        sampling: Mapping[str, float] | None = None,
        max_output_tokens: int | None = None,
        reasoning_off: bool = False,
    ) -> str:
        """One completion. `sampling` names request parameters the caller
        pins (the bench judge's `temperature` and `top_p`): each is sent
        on the request, and a parameter some selected endpoint does not
        list refuses the call before it is sent (#1147), never dropped.

        `max_output_tokens` replaces the budget's output cap for this call
        alone: it is the `max_tokens` sent, and the bound check and the
        reservation are priced from it, so a cap above the route's
        completion limit refuses before any request. `reasoning_off` sends
        `reasoning: {"enabled": false}` in place of the reasoning hint, and
        refuses the call when some selected endpoint does not list
        `reasoning`, since a route that cannot be told to stop thinking is
        not one the caller's pin holds on. A model with no reasoning
        parameter at all is refused the same way: the pin is the
        benchmark's, so a judge model that cannot be pinned is not used."""
        if self._key_status is None:
            self._refused(
                BudgetRefusedError("refusing inference: key preflight has not passed")
            )
        try:
            limits = self._call_limits(max_output_tokens)
            terms, selected = self.load_terms()
            body = self._body(
                prompt, terms, selected, sampling or {}, limits, reasoning_off
            )
        except BoundaryError as exc:
            # Every way this fails closed before a request is a refusal the
            # budget records (#664): a ZDR-list or catalog GET whose
            # transport failed is why no call was made, as an HTTP status
            # or a policy refusal already was.
            self._refused(exc)
        tokens = input_token_bound(prompt.system + prompt.user)
        try:
            check_tokens(tokens, terms, limits)
        except BudgetRefusedError as exc:
            self._refused(exc)
        worst = worst_case_usd(tokens, terms, limits)
        return self._attempts(body, terms, worst)

    def _call_limits(self, max_output_tokens: int | None) -> CallLimits:
        """The limits this one call is sent and priced under: the budget's
        own, or those with the output cap replaced. The reasoning hint
        stays below the cap so the limits remain valid; a cap too small to
        leave room for it refuses."""
        limits = self.budget.limits
        if max_output_tokens is None:
            return limits
        if max_output_tokens < 2:
            raise BudgetRefusedError(
                f"refusing inference: output cap {max_output_tokens} is below 2"
            )
        return replace(
            limits,
            max_output_tokens=max_output_tokens,
            reasoning_max_tokens=min(
                limits.reasoning_max_tokens, max_output_tokens - 1
            ),
        )

    def _refused(self, exc: BoundaryError) -> NoReturn:
        """Record a refusal that spent nothing and was not sent, then raise it."""
        self.budget.refusals.append(str(exc))
        raise exc

    def _attempts(self, body: bytes, terms: ModelTerms, worst: Decimal) -> str:
        if self._key_status is None:
            remaining: Decimal | None = Decimal(0)
        else:
            # None is an unlimited key: no key-side cap, the budget's own
            # ceiling governs.
            remaining = self._key_status.limit_remaining
        last: BoundaryError | None = None
        retry_after: str | None = None
        # A step budget bounds each completion's attempts at one planned
        # call plus its retry allowance, so one call's burst of retryable
        # failures cannot spend a later planned call's slots; a review's
        # limits keep the whole call cap as the bound, retries drawing
        # from it as they always have.
        per_call = self.budget.limits.attempts_per_call
        attempts = (
            self.budget.limits.max_calls
            if per_call is None
            else min(self.budget.limits.max_calls, per_call)
        )
        for attempt in range(attempts):
            if attempt:
                self._sleep(_retry_wait(retry_after, attempt))
            try:
                record = self.budget.reserve(worst, ceiling_usd=remaining)
            except BudgetRefusedError as refusal:
                raise (last or refusal) from refusal
            result = self._send(body, terms, record)
            if isinstance(result, str):
                return result
            last, retry_after = result
        raise last or BoundaryError("no model call was made")

    def _send(
        self, body: bytes, terms: ModelTerms, record: CallRecord
    ) -> str | tuple[BoundaryError, str | None]:
        url = f"{self._api_url}/chat/completions"
        try:
            resp = self._transport.request(
                "POST",
                url,
                self._headers(authed=True, json_body=True),
                body,
                self._timeout_s,
            )
        except ResponseTooLargeError as exc:
            # The body arrived and then exceeded the read cap. The
            # provider served it and may have billed it, so the
            # reservation is the bill (D43), the same rule the lens
            # adapter applies. It is not a hold.
            ReviewBudget.settle(record, f"response too large: {exc}")
            return exc, None
        except BoundaryError as exc:
            # Written and never answered: the reservation stays, and it
            # is a hold, not a bill (D58 item 5, D93).
            ReviewBudget.hold(record, f"transport error: {exc}")
            return exc, None
        if resp.status in RETRYABLE:
            ReviewBudget.release(record, f"HTTP {resp.status} (retryable)")
            retry = with_body_excerpt(
                BoundaryError(f"OpenRouter HTTP {resp.status} for {safe_url(url)}"),
                body_excerpt(resp.body),
            )
            return retry, resp.header("Retry-After")
        if resp.status != 200:
            ReviewBudget.release(record, f"HTTP {resp.status}")
            raise key_refusal_or_boundary(
                resp.status,
                f"OpenRouter HTTP {resp.status} for {safe_url(url)}",
                body=resp.body,
                byok=self.byok_source,
            )
        counts_byok = self._key_status.counts_byok if self._key_status else False
        return _completion(resp, terms, record, self.model_id, counts_byok=counts_byok)

    def _body(
        self,
        prompt: Prompt,
        terms: ModelTerms,
        selected: SelectedEndpoints,
        sampling: Mapping[str, float],
        limits: CallLimits,
        reasoning_off: bool,
    ) -> bytes:
        unsupported = sorted(set(sampling) - selected.supported)
        if unsupported:
            raise BoundaryError(
                "refusing inference: the route's endpoints do not all list "
                f"the pinned sampling parameter(s) {', '.join(unsupported)}"
            )
        if reasoning_off and "reasoning" not in selected.supported:
            raise BoundaryError(
                "refusing inference: the route's endpoints do not all list "
                "`reasoning`, so thinking cannot be turned off"
            )
        payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
            # Always the call's output cap, even when the endpoint does
            # not list max_tokens. The reservation prices this cap.
            "max_tokens": limits.max_output_tokens,
            "stream": False,
            "provider": provider_preferences(
                selected.providers, terms, require_zdr=selected.require_zdr
            ),
        }
        payload.update(
            optional_parameters(
                selected.supported,
                # The one-shot's `CallLimits` always carry the token hint,
                # so the one-shot request keeps its `max_tokens` form and
                # its `exclude`: no tool loop runs here to replay anything.
                None
                if reasoning_off
                else ReasoningSetting(max_tokens=limits.reasoning_max_tokens),
                model_id=self.model_id,
            )
        )
        if reasoning_off:
            payload["reasoning"] = {"enabled": False}
        payload.update(sampling)
        payload.update(self.attribution.body_fields())
        return json.dumps(payload).encode()

    def _headers(self, *, authed: bool, json_body: bool = False) -> dict[str, str]:
        headers = {
            "User-Agent": "code-quality-atlas-reviewer",
            "Accept": "application/json",
            **self.attribution.headers(),
        }
        if authed:
            headers["Authorization"] = f"Bearer {self._key}"
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _get_json(self, path: str, *, authed: bool = False) -> Json:
        url = f"{self._api_url}{path}"
        resp = self._transport.request(
            "GET", url, self._headers(authed=authed), None, self._timeout_s
        )
        if resp.status >= 500:
            # A server error, not a refusal (#689): the completion POST
            # path (`_send`) already keeps a 5xx as plain `BoundaryError`,
            # which `_refusal_cause` classifies as `MODEL_ERROR`. This GET
            # (the ZDR list, the model catalog, or the key preflight) used
            # to raise `PricingUnknownError` for any non-200, which
            # `_refusal_cause` classifies as `MODEL_REFUSED` -- mislabeling
            # a transient upstream failure as a policy refusal.
            raise BoundaryError(f"OpenRouter HTTP {resp.status} for {safe_url(url)}")
        if resp.status != 200:
            raise PricingUnknownError(
                f"OpenRouter HTTP {resp.status} for {safe_url(url)}"
            )
        return _json_object(resp.body, safe_url(url), PricingUnknownError)

    def decide_noul(
        self,
        *,
        model_id: str,
        provider: str,
        state: str,
        instructions: str,
        max_prompt_per_million: Decimal,
    ) -> NoulDecision:
        """One yes/no question to a decision model through OpenRouter's
        decisions endpoint (D1245, the sweep-order shadow). The route keeps
        the completion path's pins: one provider slug in `only`, no
        fallbacks, `zdr: true`, `data_collection: deny`, and a prompt
        `max_price`. The answer counts only from the pinned provider, with
        a reported cost and `is_byok` explicitly false (D25's rule);
        anything else raises `BoundaryError`, which the caller reads as
        "not answered"."""
        body = {
            "model": model_id,
            "state": state,
            "questions": {"q": {"type": "noul", "instructions": instructions}},
            "provider": {
                "only": [provider],
                "allow_fallbacks": False,
                "data_collection": "deny",
                "zdr": True,
                "max_price": {
                    "prompt": _per_million(
                        max_prompt_per_million / Decimal(1_000_000),
                        "the decision model's prompt price cap",
                    )
                },
            },
        }
        url = decisions_url(self._api_url)
        resp = self._transport.request(
            "POST",
            url,
            self._headers(authed=True, json_body=True),
            json.dumps(body).encode(),
            DECISION_TIMEOUT_S,
            max_bytes=DECISION_MAX_BYTES,
        )
        if resp.status != 200:
            raise BoundaryError(f"OpenRouter HTTP {resp.status} for {safe_url(url)}")
        return parse_noul_decision(
            _json_object(resp.body, safe_url(url), BoundaryError), provider
        )


def _retry_wait(header: str | None, attempt: int) -> float:
    """Seconds before the next attempt: a numeric Retry-After, capped, else
    exponential backoff. An HTTP-date or a negative value is not numeric."""
    backoff = 2.0**attempt
    if header is None:
        return backoff
    try:
        seconds = float(header.strip())
    except ValueError:
        return backoff
    if seconds < 0 or not math.isfinite(seconds):
        return backoff
    return min(seconds, _MAX_RETRY_WAIT)


def _json_object(raw: bytes, where: str, error: type[BoundaryError]) -> Json:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise error(f"non-JSON response from {where}") from None
    if not isinstance(data, dict):
        raise error(f"non-object response from {where}")
    return data


def _completion(
    resp: HttpResponse,
    terms: ModelTerms,
    record: CallRecord,
    model_id: str,
    *,
    counts_byok: bool,
) -> str:
    try:
        data = _json_object(resp.body, "OpenRouter chat completion", BoundaryError)
    except BoundaryError:
        ReviewBudget.settle(record, "unparseable response")
        if not counts_byok:
            raise ByokRefusedError(
                "refusing the review: this OpenRouter key does not count BYOK "
                "spend against its credit limit, and the response could not be "
                "parsed, so is_byok could not be checked"
            ) from None
        raise
    usage = data.get("usage")
    usage_obj = usage if isinstance(usage, dict) else {}
    record.input_tokens = _tokens(usage_obj, "prompt_tokens")
    record.output_tokens = _tokens(usage_obj, "completion_tokens")
    if not counts_byok:
        _refuse_unless_explicitly_non_byok(usage_obj, terms, record)
    actual, summary = _actual_cost(usage_obj, terms)
    served = data.get("model")
    if not isinstance(served, str) or not _is_configured_model(served, model_id):
        ReviewBudget.settle(record, f"rejected: served by {served!r}", actual, summary)
        raise BoundaryError(f"OpenRouter served {served!r}, not {model_id}")
    text, finish = _message(data)
    if not text.strip():
        ReviewBudget.settle(
            record, f"empty review (finish_reason={finish})", actual, summary
        )
        raise BoundaryError(f"model returned no review text (finish_reason={finish})")
    if finish != "stop":
        ReviewBudget.settle(
            record, f"incomplete review (finish_reason={finish})", actual, summary
        )
        if finish == "length":
            raise BoundaryError("model review stopped at the output-token limit")
        raise BoundaryError(f"model review did not finish (finish_reason={finish})")
    ReviewBudget.settle(record, f"ok (finish_reason={finish})", actual, summary)
    return text


def _is_configured_model(served: str, model_id: str) -> bool:
    """The configured id, or one dated revision of it. A different id, a
    second suffix, or a suffix that is not eight digits is rejected."""
    if served == model_id:
        return True
    return re.fullmatch(re.escape(model_id) + r"-\d{8}", served) is not None


def _message(data: Json) -> tuple[str, str]:
    choices = data.get("choices")
    first: Any = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    finish = first.get("finish_reason") if isinstance(first, dict) else None
    return (content if isinstance(content, str) else ""), str(finish)


def _refuse_unless_explicitly_non_byok(
    usage: Json, terms: ModelTerms, record: CallRecord
) -> None:
    """No-BYOK mode. Only boolean false is a non-BYOK response. True, a
    missing field, or any other value ends the review. The call is settled
    first, as a BYOK call would be, so an unreported upstream charge keeps
    the full reservation."""
    reason = _no_byok_reason(usage)
    if reason is None:
        return
    marked = usage if usage.get("is_byok") is True else {**usage, "is_byok": True}
    actual, summary = _actual_cost(marked, terms)
    ReviewBudget.settle(record, f"refused: {reason}", actual, summary)
    raise ByokRefusedError(
        "refusing the review: this OpenRouter key does not count BYOK spend "
        f"against its credit limit, and {reason}"
    )


def _no_byok_reason(usage: Json) -> str | None:
    if "is_byok" not in usage:
        return "the response usage has no is_byok field"
    flag = usage["is_byok"]
    if flag is False:
        return None
    if flag is True:
        return "the response usage.is_byok is true"
    return "the response usage.is_byok is not false"


def _prompt_cost(
    usage: Json, terms: ModelTerms, prompt_t: int
) -> tuple[Decimal | None, str]:
    """Price prompt tokens when `usage.cost` is absent.

    With no cache counts, every prompt token is charged at `input_rate`,
    which is already the higher of the prompt rate and any cache-write
    rate. When the response reports cache reads or writes, those counts
    are subsets of `prompt_tokens`: reads are charged at the catalog's
    cache-read rate (or the prompt rate when the catalog has none), and
    writes at the catalog's cache-write rate (or `input_rate` when the
    catalog has none). The rest are charged at the prompt rate when the
    write count is reported. When it is absent, a write could be hiding
    in the rest, so the rest is charged at `input_rate`. Counts that sum
    past `prompt_tokens` are not a usable split, and the turn stays
    unpriced."""
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        return prompt_t * terms.input_rate, ""
    if any(
        details.get(key) is not None and _tokens(details, key) is None
        for key in ("cached_tokens", "cache_write_tokens")
    ):
        return None, ""
    cached = _tokens(details, "cached_tokens")
    written = _tokens(details, "cache_write_tokens")
    if cached is None and written is None:
        return prompt_t * terms.input_rate, ""
    cached_n = 0 if cached is None else cached
    read_rate = (
        terms.prompt_rate if terms.cache_read_rate is None else terms.cache_read_rate
    )
    if written is None:
        if cached_n > prompt_t:
            return None, ""
        cost = cached_n * read_rate + (prompt_t - cached_n) * terms.input_rate
        return cost, f" cache_read={cached_n} cache_write=unreported"
    if cached_n + written > prompt_t:
        return None, ""
    fresh = prompt_t - cached_n - written
    write_rate = (
        terms.input_rate if terms.cache_write_rate is None else terms.cache_write_rate
    )
    cost = fresh * terms.prompt_rate + cached_n * read_rate + written * write_rate
    return cost, f" cache_read={cached_n} cache_write={written}"


def _output_cost(
    completion_t: int, reasoning_t: int | None, terms: ModelTerms
) -> Decimal | None:
    """Price the turn's output tokens when `usage.cost` is absent.

    The reported reasoning count is a subset of `completion_tokens` on the
    providers whose usage OpenRouter normalizes (OpenRouter's
    reasoning-tokens guide, fetched 2026-11-18: subtract
    `completion_tokens_details.reasoning_tokens` from `completion_tokens`
    to get the visible tokens; reasoning tokens "are considered output
    tokens and charged accordingly"), so a reported count inside the
    completion count splits it: the rest at the completion rate, the
    reasoning tokens at the reasoning rate -- or, when the catalog lists
    no reasoning rate, at the completion rate that absence stands for
    (reasoning tokens are billed as output tokens; a missing rate is not a
    free one). A count that claims to be
    larger than the completion count it sits in is not a usable split and
    reads as None -- the caller keeps the reservation, the way
    `_prompt_cost` treats counts that sum past `prompt_tokens`. With no
    reported count the whole completion count is priced at the higher of
    the two rates -- an upper bound that never undercounts a reasoning
    token billed above the completion rate and never exceeds the
    reservation's own per-token worst case (`budget.worst_case_usd` prices
    the same maximum), so a call whose reasoning count a response omits
    settles instead of keeping its full reservation as spent (issue #750:
    those keeps held the ceiling at a few calls on a large pull
    request)."""
    reasoning_rate = (
        terms.reasoning_rate if terms.reasoning_rate > 0 else terms.completion_rate
    )
    if reasoning_t is None:
        return completion_t * max(terms.completion_rate, reasoning_rate)
    if reasoning_t > completion_t:
        return None
    return (completion_t - reasoning_t) * terms.completion_rate + (
        reasoning_t * reasoning_rate
    )


def _tokens(usage: Json, key: str) -> int | None:
    value = usage.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _actual_cost(usage: Json, terms: ModelTerms) -> tuple[Decimal | None, str]:
    prompt_t, completion_t = (
        _tokens(usage, "prompt_tokens"),
        _tokens(usage, "completion_tokens"),
    )
    details = usage.get("completion_tokens_details")
    reasoning_t = (
        _tokens(details, "reasoning_tokens") if isinstance(details, dict) else None
    )
    summary = f"tokens in={prompt_t} out={completion_t} reasoning={reasoning_t}"
    # Policy: boolean false settles usage.cost. OpenRouter's docs do not
    # say whether that cost already includes the upstream amount (verify).
    # PR #585 (2026-11-11) charged usage.cost and the old sum settled twice
    # that. Ambiguity over-counts: an upstream amount above usage.cost, or
    # one that is present and unreadable, is never settled below what it
    # could cost.
    explicitly_non_byok = usage.get("is_byok") is False
    raw = _upstream_raw(usage)
    try:
        upstream = _upstream_cost(raw, null_is_absent=explicitly_non_byok)
    except PricingUnknownError:
        if explicitly_non_byok:
            summary += f" (upstream {_shown(raw)} unreadable)"
        return None, summary
    if usage.get("is_byok") is True and upstream is None:
        return None, f"{summary} (BYOK upstream cost not reported)"
    from_usage_cost = True
    try:
        base = money(usage["cost"], "usage.cost")
    except (KeyError, PricingUnknownError):
        from_usage_cost = False
        if prompt_t is None or completion_t is None:
            return None, summary
        prompt_cost, cache_note = _prompt_cost(usage, terms, prompt_t)
        if prompt_cost is None:
            return None, summary
        output_cost = _output_cost(completion_t, reasoning_t, terms)
        if output_cost is None:
            return None, summary
        if reasoning_t is None and terms.reasoning_rate > terms.completion_rate:
            summary += " (reasoning count unreported; output priced at the higher rate)"
        base = prompt_cost + output_cost + terms.request_fee
        rates = "endpoint rates" if cache_note else "the highest endpoint rates"
        summary = f"{summary}{cache_note} (cost computed at {rates})"
    if not explicitly_non_byok:
        if upstream is not None:
            base += upstream
    elif raw is not _ABSENT:
        if from_usage_cost and upstream is not None and upstream > base:
            summary += (
                f" (upstream {_shown(raw)} exceeds usage.cost {base}:"
                " settled at upstream)"
            )
            base = upstream
        else:
            summary += f" (upstream {_shown(raw)} reported, not added: is_byok false)"
    return base, summary


_ABSENT: Any = object()


def _upstream_raw(usage: Json) -> Any:
    """The reported `cost_details.upstream_inference_cost`, or `_ABSENT`."""
    details = usage.get("cost_details")
    if not isinstance(details, dict) or "upstream_inference_cost" not in details:
        return _ABSENT
    return details["upstream_inference_cost"]


def _upstream_cost(raw: Any, *, null_is_absent: bool) -> Decimal | None:
    """`raw` as money. Absent is None. A null is None only when the caller
    says so; any other value that cannot be read raises."""
    if raw is _ABSENT or (raw is None and null_is_absent):
        return None
    return money(raw, "usage.cost_details.upstream_inference_cost")


def _shown(raw: Any) -> str:
    return f"{raw!r:.200}"


# The decisions endpoint (D1245): one small JSON answer per call, so a short
# socket timeout and a tight body cap.
DECISION_TIMEOUT_S = 30.0
DECISION_MAX_BYTES = 64 * 1024


def decisions_url(api_url: str) -> str:
    """OpenRouter's decisions endpoint sits beside the versioned API, at
    `/api/alpha/decisions` (https://openrouter.ai/docs/guides/features/decisions,
    fetched 2026-12-12), so it is derived from the configured `/api/v1`
    base rather than appended to it."""
    base = api_url.rstrip("/")
    if not base.endswith("/v1"):
        raise BoundaryError(f"the API base {safe_url(base)} does not end in /v1")
    return f"{base[: -len('/v1')]}/alpha/decisions"


@dataclass(frozen=True)
class NoulDecision:
    """A decision model's yes/no answer: `probability` in [0, 1], and the
    cost OpenRouter charged for the call."""

    probability: float
    cost: Decimal


def parse_noul_decision(data: Json, provider: str) -> NoulDecision:
    """The answer to the single question `q`, accepted only when the
    serving provider is the pinned one (by name, case-insensitively: the
    response names `TypeSafe` for the `typesafe` slug), the usage reports
    a cost, and `is_byok` is exactly false. A refusal, a missing answer or
    a probability outside [0, 1] is "not answered"."""
    served = data.get("provider")
    if (
        not isinstance(served, str)
        or served.lower() != provider.split("/", maxsplit=1)[0].lower()
    ):
        raise BoundaryError(f"the decision came from {served!r}, not {provider!r}")
    usage = data.get("usage")
    if not isinstance(usage, dict):
        raise BoundaryError("the decision carries no usage")
    reason = _no_byok_reason(usage)
    if reason is not None:
        raise BoundaryError(f"refused decision: {reason}")
    cost = usage.get("cost")
    if (
        isinstance(cost, bool)
        or not isinstance(cost, (int, float))
        or not math.isfinite(cost)
        or cost < 0
    ):
        raise BoundaryError("the decision reports no cost")
    billed = Decimal(str(cost))

    def unanswered(message: str) -> BoundaryError:
        # The call was billed even though its answer is unusable: the
        # caller books `reported_cost` against its ceiling.
        error = BoundaryError(message)
        error.reported_cost = billed
        return error

    answers = data.get("answers")
    answer = answers.get("q") if isinstance(answers, dict) else None
    if not isinstance(answer, dict) or answer.get("type") != "noul":
        raise unanswered("the decision model did not answer the question")
    value = answer.get("noul")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise unanswered("the decision's answer is not a probability")
    if not 0.0 <= float(value) <= 1.0:
        raise unanswered("the decision's probability is outside [0, 1]")
    return NoulDecision(float(value), billed)
