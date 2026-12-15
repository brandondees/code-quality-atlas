# SPDX-License-Identifier: MIT
"""The boot check that each model tier's route has an endpoint (D1178).

A tier's model is served through the same provider pin as the standard
model: `ATLAS_PROVIDERS`, or each funding source's own providers. A tier
model those providers do not serve used to fail at the first review
that asked for the tier. This check reads OpenRouter's endpoint lists at
boot, once per tier and route, and sorts what it finds:

- **refused**: the list was read and the route has no eligible endpoint
  for the tier's model. The service does not start.
- **unverified**: the list could not be read (a transport error, a
  non-200, an unreadable body, a model the catalog did not return). The
  service starts and its log names what was not checked: a boot must not
  depend on OpenRouter being reachable.

The reads are unauthenticated and send no completion. The standard
model's route is not checked here; it never was at boot, and every
review checks its own route before its first call.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from atlas_reviewer.budget import BudgetRefusedError
from atlas_reviewer.funding import KIND_OPENROUTER, FundingSource
from atlas_reviewer.http import Transport
from atlas_reviewer.model_tier import TIER_ENV, tier_models
from atlas_reviewer.openrouter import (
    ModelRoute,
    OpenRouterProvider,
    model_route,
)
from atlas_reviewer.ports import BoundaryError

# One endpoint read's socket timeout. A boot waits at most this long per
# request before the tier is reported unverified.
CHECK_TIMEOUT_S = 15.0


@dataclass(frozen=True)
class TierRouteCheck:
    """What the boot check found. Each line names the tier's variable
    and, with funding sources, the source; a refused line carries the
    endpoint selection's own reason."""

    refused: tuple[str, ...] = ()
    unverified: tuple[str, ...] = ()


def _routes(
    env: Mapping[str, str],
    model: str,
    standard: str,
    sources: Sequence[FundingSource] | None,
) -> list[tuple[str, ModelRoute]]:
    """The routes a review on `model` may take, each with the words that
    name it: the environment's one route, or one per funding source that
    may be picked (a source is picked by the standard model)."""
    base = model_route(env, model=model)
    if sources is None:
        return [("", base)]
    # An OpenCode Go source is not an OpenRouter route: its child runs on
    # the tenant-endpoint client, which applies no tier, so there is no
    # endpoint list to read for it (D1288).
    return [
        (
            f" on funding source {source.name}",
            ModelRoute(
                base.model_id,
                source.providers,
                base.allow_safety_retention,
                source.require_zdr,
            ),
        )
        for source in sources
        if source.allows(standard) and source.kind == KIND_OPENROUTER
    ]


def check_tier_routes(
    env: Mapping[str, str],
    transport: Transport,
    standard: str,
    sources: Sequence[FundingSource] | None = None,
) -> TierRouteCheck:
    """Read the endpoint list for every tier model on every route a
    review may take, and report the routes with no eligible endpoint and
    the routes that could not be checked."""
    refused: list[str] = []
    unverified: list[str] = []
    for tier, model in tier_models(env).items():
        for where, route in _routes(env, model, standard, sources):
            provider = OpenRouterProvider(transport, "", timeout_s=CHECK_TIMEOUT_S)
            provider.configure(route)
            name = f"{TIER_ENV[tier]}{where}"
            try:
                provider.load_terms()
            except BudgetRefusedError as exc:
                refused.append(f"{name}: {exc}")
            except BoundaryError as exc:
                unverified.append(f"{name}: {exc}")
    return TierRouteCheck(tuple(refused), tuple(unverified))
