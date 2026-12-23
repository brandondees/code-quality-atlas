# SPDX-License-Identifier: MIT
"""Repo audit planning: ranking, sharding, tier step-down, the budget gate."""

from __future__ import annotations

from decimal import Decimal

import pytest

from atlas_reviewer.repo_audit import (
    DEEP,
    SMOKE,
    STANDARD,
    AuditSettings,
    FileEntry,
    build_shards,
    file_risk,
    plan_audit,
    render_plan,
)


def _repo(n_dirs: int = 12, size: int = 60_000) -> list[FileEntry]:
    files = [FileEntry(f"pkg/mod{i}/code.py", size) for i in range(n_dirs)]
    files.append(FileEntry("pkg/auth/login.py", size))
    files.append(FileEntry("docs/guide.md", size))
    files.append(FileEntry("node_modules/x/index.js", size))
    return files


def test_security_paths_outrank_docs_and_excluded_files_vanish():
    assert (
        file_risk("pkg/auth/login.py")
        > file_risk("pkg/util.py")
        > file_risk("docs/guide.md")
    )
    shards = build_shards(_repo(), AuditSettings())
    assert shards[0].name == "pkg/auth"
    assert all("node_modules" not in p for s in shards for p in s.paths)


def test_large_directory_is_split_into_shards():
    files = [FileEntry(f"src/a/f{i}.py", 100_000) for i in range(10)]
    settings = AuditSettings(shard_tokens=40_000)
    shards = build_shards(files, settings)
    assert len(shards) > 1
    assert sorted(p for s in shards for p in s.paths) == sorted(f.path for f in files)


def test_smoke_covers_top_slice_and_never_drops_a_security_shard():
    plan = plan_audit(_repo(), AuditSettings(), tier=SMOKE)
    assert plan.start and plan.tier == SMOKE
    assert "pkg/auth" in {s.name for s in plan.shards}
    assert plan.skipped and not plan.complete


def test_tier_steps_down_when_estimate_exceeds_budget():
    settings = AuditSettings(run_ceiling_usd=Decimal("0.5"))
    plan = plan_audit(_repo(), settings, tier=DEEP)
    assert plan.tier != DEEP
    assert any("stepped down" in n for n in plan.notes)
    assert plan.estimate_usd <= plan.budget_usd


def test_deep_stays_on_standard_model_unless_allowed():
    rich = AuditSettings(
        run_ceiling_usd=Decimal(1000), monthly_backstop_usd=Decimal(10_000)
    )
    plan = plan_audit(_repo(), rich, tier=DEEP)
    assert plan.tier == DEEP and not plan.strong_model
    assert any("standard model" in n for n in plan.notes)
    strong = plan_audit(
        _repo(),
        AuditSettings(
            run_ceiling_usd=Decimal(10_000),
            monthly_backstop_usd=Decimal(10_000),
            daily_cap_usd=Decimal(100_000),
            allow_strong=True,
        ),
        tier=DEEP,
    )
    assert strong.strong_model


def test_pr_reviews_come_first_daily_share_gate():
    settings = AuditSettings()  # share 0.5 of $15 = $7.50
    plan = plan_audit(_repo(), settings, spent_today_usd=Decimal("7.50"))
    assert not plan.start
    assert "daily cap" in plan.notes[0]
    partial = plan_audit(
        _repo(), settings, spent_today_usd=Decimal("7.40"), tier=STANDARD
    )
    assert partial.budget_usd == Decimal("0.10")


def test_monthly_backstop_and_min_interval_refuse_with_reason():
    settings = AuditSettings()
    assert (
        "monthly" in plan_audit(_repo(), settings, spent_month_usd=Decimal(40)).notes[0]
    )
    recent = plan_audit(_repo(), settings, hours_since_last=2)
    assert not recent.start and "minimum interval" in recent.notes[0]


def test_nothing_reviewable_refuses():
    plan = plan_audit([FileEntry("node_modules/a.js", 5)], AuditSettings())
    assert not plan.start


def test_unknown_tier_raises():
    with pytest.raises(ValueError):
        plan_audit(_repo(), AuditSettings(), tier="bogus")


def test_settings_from_env_reads_overrides_and_rejects_bad_values():
    s = AuditSettings.from_env(
        {
            "ATLAS_AUDIT_DAILY_SHARE": "0.25",
            "ATLAS_AUDIT_ALLOW_STRONG": "true",
            "ATLAS_AUDIT_TIER": "standard",
        }
    )
    assert s.daily_share == Decimal("0.25") and s.allow_strong and s.tier == "standard"
    for bad in (
        {"ATLAS_AUDIT_DAILY_SHARE": "2"},
        {"ATLAS_AUDIT_RUN_CEILING_USD": "abc"},
        {"ATLAS_AUDIT_TIER": "huge"},
        {"ATLAS_AUDIT_ALLOW_STRONG": "maybe"},
    ):
        with pytest.raises(ValueError):
            AuditSettings.from_env(bad)


def test_render_states_coverage():
    text = render_plan(plan_audit(_repo(), AuditSettings()))
    assert "shards reviewed" in text and "not reviewed" in text
