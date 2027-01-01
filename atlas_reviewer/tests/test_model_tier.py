# SPDX-License-Identifier: MIT
"""Model tiers (D1172): the operator names the models, the repo names a
tier, and a sensitive path raises it."""

from __future__ import annotations

from argparse import Namespace
from decimal import Decimal
from types import SimpleNamespace

import pytest

from atlas_reviewer import cli
from atlas_reviewer.model_tier import (
    ENV_FAST_WALL_FACTOR,
    ENV_MODEL_FAST,
    ENV_MODEL_STRONG,
    ENV_STRONG_WALL_FACTOR,
    FAST,
    STANDARD,
    STRONG,
    TierChoice,
    TierScale,
    choose_tier,
    matching_paths,
    price_factor,
    reading_pass_model,
    tier_models,
    tier_wall_factors,
    tiers_fit_sources,
)
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.repo_config import (
    CeilingRead,
    LensPreferencesRead,
    ModelTierRead,
    RepoConfig,
)

TIERED = {
    ENV_MODEL_FAST: "vendor/small-1",
    ENV_MODEL_STRONG: "vendor/large-1",
}
PATHS = ("src/app.py", "auth/session.py", "docs/readme.md")


def test_the_operators_tier_models_are_read_by_tier_name():
    assert tier_models({}) == {}
    assert tier_models({ENV_MODEL_FAST: "  ", ENV_MODEL_STRONG: ""}) == {}
    assert tier_models(TIERED) == {FAST: "vendor/small-1", STRONG: "vendor/large-1"}
    assert tier_models({ENV_MODEL_STRONG: " vendor/large-1 "}) == {
        STRONG: "vendor/large-1"
    }


@pytest.mark.parametrize("name", [ENV_MODEL_FAST, ENV_MODEL_STRONG])
def test_a_tier_model_that_is_not_a_model_id_names_its_variable(name):
    with pytest.raises(ValueError, match=name):
        tier_models({name: "large"})


def test_no_tier_line_and_no_sensitive_path_is_the_standard_tier_in_silence():
    assert choose_tier(None, (), PATHS, TIERED) == TierChoice(STANDARD, None, "")
    assert choose_tier(None, ("billing/*",), PATHS, TIERED) == TierChoice(
        STANDARD, None, ""
    )
    assert choose_tier(STANDARD, (), PATHS, TIERED) == TierChoice(STANDARD, None, "")


def test_the_repos_tier_picks_the_operators_model_for_it():
    fast = choose_tier(FAST, (), PATHS, TIERED)
    assert (fast.tier, fast.model) == (FAST, "vendor/small-1")
    assert "fast model tier" in fast.note
    assert "review_model_tier:" in fast.note
    strong = choose_tier(STRONG, (), PATHS, TIERED)
    assert (strong.tier, strong.model) == (STRONG, "vendor/large-1")


def test_a_sensitive_path_raises_any_tier_to_strong_and_counts_its_matches():
    for repo_tier in (None, FAST, STANDARD, STRONG):
        choice = choose_tier(repo_tier, ("AUTH/*", "*.py"), PATHS, TIERED)
        assert (choice.tier, choice.model) == (STRONG, "vendor/large-1")
        assert "2 changed file(s) match" in choice.note
        assert "review_strong_paths:" in choice.note
        # The note names counts and settings, never a path or a pattern.
        assert "auth" not in choice.note.lower()


def test_a_tier_the_operator_did_not_set_runs_on_the_standard_model_and_says_so():
    choice = choose_tier(STRONG, (), PATHS, {})
    assert (choice.tier, choice.model) == (STRONG, None)
    assert ENV_MODEL_STRONG in choice.note
    assert "ran on the standard model" in choice.note
    fast = choose_tier(FAST, (), PATHS, {ENV_MODEL_STRONG: "vendor/large-1"})
    assert fast.model is None
    assert ENV_MODEL_FAST in fast.note


def test_an_explicit_model_flag_and_a_tenant_endpoint_keep_their_model():
    flagged = choose_tier(STRONG, (), PATHS, TIERED, model_flag=True)
    assert flagged.model is None
    assert "--model names the model" in flagged.note
    tenant = choose_tier(None, ("auth/*",), PATHS, TIERED, tenant=True)
    assert tenant.model is None
    assert "the review's endpoint has one model" in tenant.note


def test_a_bad_tier_variable_is_raised_only_when_a_tier_is_asked_for():
    bad = {ENV_MODEL_STRONG: "large"}
    assert choose_tier(None, (), PATHS, bad).model is None
    with pytest.raises(ValueError, match=ENV_MODEL_STRONG):
        choose_tier(STRONG, (), PATHS, bad)


def test_path_matching_is_case_insensitive_and_crosses_directories():
    assert matching_paths(PATHS, ("src/*",)) == 1
    assert matching_paths(PATHS, ("*.PY",)) == 2
    assert matching_paths(("a/b/c/d.tf",), ("a/*.tf",)) == 1
    assert matching_paths(PATHS, ()) == 0


def test_every_source_serving_the_standard_model_must_serve_each_tier():
    def only_vendor(model):
        return model.startswith("vendor/")

    def anything(_model):
        return True

    def other(model):
        return model.startswith("other/")

    tiers = {STRONG: "elsewhere/large-1"}
    tiers_fit_sources("vendor/base-1", tiers, (anything, other))
    tiers_fit_sources("vendor/base-1", {}, (only_vendor,))
    tiers_fit_sources("vendor/base-1", {FAST: "vendor/small-1"}, (only_vendor,))
    with pytest.raises(ValueError, match=ENV_MODEL_STRONG):
        tiers_fit_sources("vendor/base-1", tiers, (anything, only_vendor))


def test_an_installation_floor_raises_a_lower_tier_and_leaves_a_higher_one():
    """D1173: the floor only raises, and a repo cannot go below it."""
    raised = choose_tier(None, (), PATHS, TIERED, floor=STRONG)
    assert (raised.tier, raised.model) == (STRONG, "vendor/large-1")
    assert "installation's settings-page tier floor is strong" in raised.note
    from_fast = choose_tier(FAST, (), PATHS, TIERED, floor=STRONG)
    assert from_fast.model == "vendor/large-1"
    kept = choose_tier(STRONG, (), PATHS, TIERED, floor=STANDARD)
    assert kept.model == "vendor/large-1"
    assert "review_model_tier:" in kept.note
    sensitive = choose_tier(None, ("auth/*",), PATHS, TIERED, floor=STANDARD)
    assert "review_strong_paths:" in sensitive.note


def test_a_standard_floor_stops_a_repo_from_choosing_fast_and_says_so():
    choice = choose_tier(FAST, (), PATHS, TIERED, floor=STANDARD)
    assert (choice.tier, choice.model) == (STANDARD, None)
    assert "tier floor is standard" in choice.note
    assert choose_tier(None, (), PATHS, TIERED, floor=STANDARD) == TierChoice(
        STANDARD, None, ""
    )


def test_a_fast_floor_and_no_floor_change_nothing():
    for floor in (None, FAST):
        assert choose_tier(None, (), PATHS, TIERED, floor=floor) == TierChoice(
            STANDARD, None, ""
        )
        assert choose_tier(FAST, (), PATHS, TIERED, floor=floor).model == (
            "vendor/small-1"
        )


def test_a_floor_with_no_model_or_on_a_tenant_endpoint_is_named_not_served():
    unset = choose_tier(None, (), PATHS, {}, floor=STRONG)
    assert unset.model is None
    assert ENV_MODEL_STRONG in unset.note
    tenant = choose_tier(None, (), PATHS, TIERED, floor=STRONG, tenant=True)
    assert tenant.model is None
    assert "has one model" in tenant.note


def test_a_change_wholly_inside_the_fast_paths_runs_on_the_fast_tier():
    """D1175: every changed file must match; the repo's own tier line
    does not hold a low-risk change on a higher tier."""
    docs = ("docs/a.md", "README.md")
    for repo_tier in (None, STRONG):
        choice = choose_tier(repo_tier, (), docs, TIERED, fast_paths=("docs/*", "*.md"))
        assert (choice.tier, choice.model) == (FAST, "vendor/small-1")
        assert "all 2 changed file(s)" in choice.note
        assert "review_fast_paths:" in choice.note
        assert "docs/" not in choice.note


def test_one_file_outside_the_fast_paths_keeps_the_repos_tier():
    mixed = ("docs/a.md", "src/app.py")
    assert choose_tier(None, (), mixed, TIERED, fast_paths=("docs/*",)) == TierChoice(
        STANDARD, None, ""
    )
    assert choose_tier(None, (), (), TIERED, fast_paths=("*",)).tier == STANDARD


def test_a_strong_path_and_the_floor_both_win_over_the_fast_paths():
    docs = ("docs/auth.md",)
    strong = choose_tier(None, ("*auth*",), docs, TIERED, fast_paths=("docs/*",))
    assert strong.model == "vendor/large-1"
    floored = choose_tier(
        None, (), docs, TIERED, fast_paths=("docs/*",), floor=STANDARD
    )
    assert (floored.tier, floored.model) == (STANDARD, None)
    assert "tier floor is standard" in floored.note
    assert "review_fast_paths:" in floored.note
    top = choose_tier(None, (), docs, TIERED, fast_paths=("docs/*",), floor=STRONG)
    assert top.model == "vendor/large-1"


def test_a_rename_or_copy_out_of_a_non_fast_path_is_not_low_risk():
    """A moved file is judged by both its paths: moving auth code into
    docs/ still changes auth code, so the repo's tier stands."""
    moved = (("docs/session.md", "src/auth/session.py"), "docs/a.md")
    assert choose_tier(None, (), moved, TIERED, fast_paths=("docs/*",)) == TierChoice(
        STANDARD, None, ""
    )
    within = (("docs/b.md", "docs/a.md"),)
    assert choose_tier(None, (), within, TIERED, fast_paths=("docs/*",)).tier == FAST


def test_a_rename_out_of_a_strong_path_still_runs_on_the_strong_tier():
    moved = (("docs/session.md", "auth/session.py"),)
    choice = choose_tier(None, ("auth/*",), moved, TIERED, fast_paths=("docs/*",))
    assert choice.model == "vendor/large-1"
    assert "1 changed file(s)" in choice.note


def test_the_price_factor_is_the_higher_ratio_rounded_up_and_never_below_one():
    """D1177."""
    one = (Decimal(3), Decimal(15))
    assert price_factor(one, (Decimal(15), Decimal(75))) == Decimal("5.00")
    assert price_factor(one, (Decimal(5), Decimal(16))) == Decimal("1.67")
    assert price_factor(one, (Decimal("0.25"), Decimal("1.25"))) == Decimal(1)
    assert price_factor(one, one) == Decimal(1)
    for bad in ((Decimal(0), Decimal(1)), (Decimal("NaN"), Decimal(1))):
        with pytest.raises(ValueError, match="standard model"):
            price_factor(bad, one)
    with pytest.raises(ValueError, match="tier's model"):
        price_factor(one, (Decimal(-1), Decimal(1)))


def test_the_operator_wall_factors_are_read_and_bounded():
    assert tier_wall_factors({}) == {}
    assert tier_wall_factors(
        {ENV_STRONG_WALL_FACTOR: " 2 ", ENV_FAST_WALL_FACTOR: ""}
    ) == {STRONG: 2.0}
    for raw in ("0.5", "11", "nan", "fast", "-1"):
        with pytest.raises(ValueError, match=ENV_STRONG_WALL_FACTOR):
            tier_wall_factors({ENV_STRONG_WALL_FACTOR: raw})


def test_a_tier_scale_only_raises():
    assert TierScale() == TierScale(STANDARD, Decimal(1), 1.0)
    for bad in (
        {"usd": Decimal("0.5")},
        {"wall": 0.9},
        {"wall": float("inf")},
        {"tier": "opus"},
    ):
        with pytest.raises(ValueError):
            TierScale(**bad)


class _Provider:
    """A live provider whose endpoint list has no row for ``unread``."""

    def __init__(self, unread: tuple[str, ...]) -> None:
        self.unread = unread
        self.route = SimpleNamespace(model_id="vendor/standard-1", providers=("p",))

    def configure(self, route) -> None:
        self.route = route

    def load_terms(self):
        if self.route.model_id in self.unread:
            raise BoundaryError("no eligible endpoint")
        rate = Decimal(1)
        return SimpleNamespace(input_rate=rate, completion_rate=rate), None


@pytest.mark.parametrize(
    ("asked", "unread", "tier", "model"),
    [
        ({}, ("vendor/large-1",), STANDARD, "vendor/standard-1"),
        ({"tier": FAST}, ("vendor/large-1",), FAST, "vendor/small-1"),
        ({"fast_paths": ("*",)}, ("vendor/large-1",), FAST, "vendor/small-1"),
        # As a review without the mode: its own endpoint check then refuses.
        (
            {"tier": FAST},
            ("vendor/large-1", "vendor/small-1"),
            FAST,
            "vendor/small-1",
        ),
        # Strong was asked for, so nothing falls back.
        ({"tier": STRONG}, ("vendor/large-1",), STRONG, "vendor/large-1"),
        ({"tier": FAST}, (), STRONG, "vendor/large-1"),
    ],
)
def test_a_mode_that_cannot_have_strong_leaves_the_review_its_own_model(
    asked, unread, tier, model
):
    """#1541: only a review on the standard tier fell back. One on the fast
    tier stayed on a route that could not be read, and lost every call."""
    args = Namespace(
        model=None, provider="openrouter", providers="amazon-bedrock",
        allow_safety_retention=False, no_require_zdr=False,
    )  # fmt: skip
    env = {
        ENV_MODEL_FAST: "vendor/small-1",
        ENV_MODEL_STRONG: "vendor/large-1",
        "ATLAS_REVIEW_MODE_MAX": "deep",
    }
    config = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(mode="deep", **asked),
    )
    provider = _Provider(unread)
    choice, scale = cli._model_tier(args, env, config, ("a.py",), provider)
    assert (choice.tier, provider.route.model_id) == (tier, model)
    assert choice.mode == "deep" and scale.tier == tier
    fell_back = f"so the review ran on the {tier} model" in choice.note
    assert fell_back == (tier != STRONG)
    if choice.model is not None:
        assert f"ran on the {tier} model tier, {model}" in choice.note


@pytest.mark.parametrize(
    ("value", "refused"),
    [
        ("", None),
        ("vendor/allowed-1", None),
        ("vendor/other-1", "does not allow"),
        ("not a model id", "not an OpenRouter model id"),
    ],
)
def test_the_reading_pass_model_is_held_to_the_funding_sources(value, refused):
    env = {"ATLAS_READING_PASS_MODEL": value}
    allows = (lambda model: model in {"vendor/standard", "vendor/allowed-1"},)
    if refused is None:
        assert reading_pass_model(env, "vendor/standard", allows) == value
    else:
        with pytest.raises(ValueError, match=refused):
            reading_pass_model(env, "vendor/standard", allows)
