# SPDX-License-Identifier: MIT
"""Repo audit planning: ranking, sharding, tier step-down, the budget gate."""

from __future__ import annotations

import io
import subprocess
from decimal import Decimal

import pytest

from atlas_reviewer import cli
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


def test_a_file_larger_than_a_shard_is_listed_as_too_large_not_planned():
    files = [FileEntry("src/huge.py", 900_000), FileEntry("src/auth/a.py", 5_000)]
    plan = plan_audit(files, AuditSettings(shard_tokens=40_000), tier=DEEP)
    assert all(not sh.oversize for sh in plan.shards)
    assert ("src/huge.py", "too-large") in {(x.shard, x.reason) for x in plan.skipped}
    assert not plan.complete


def test_a_refused_plan_is_never_complete_and_lists_every_shard():
    plan = plan_audit(_repo(), AuditSettings(), spent_today_usd=Decimal(100))
    assert not plan.start and not plan.complete
    assert len(plan.skipped) == len(build_shards(_repo(), AuditSettings()))
    assert "(complete)" not in render_plan(plan)


def test_budget_cut_stops_at_the_first_shard_that_does_not_fit():
    files = [FileEntry("p/auth/big.py", 100_000), FileEntry("p/docs/small.md", 1_000)]
    settings = AuditSettings(shard_tokens=40_000, run_ceiling_usd=Decimal("0.04"))
    plan = plan_audit(files, settings, tier=SMOKE)
    # the top (auth) shard costs ~$0.06 at 2 lenses, so nothing lower is kept
    assert not plan.start
    kept_low_after_high_dropped = [s for s in plan.shards if s.name == "p/docs"]
    assert not kept_low_after_high_dropped


def test_allowing_the_strong_model_never_reduces_coverage():
    files = _repo()
    base = AuditSettings(
        run_ceiling_usd=Decimal(12),
        monthly_backstop_usd=Decimal(1000),
        daily_cap_usd=Decimal(1000),
    )
    off = plan_audit(files, base, tier=DEEP)
    on = plan_audit(
        files, AuditSettings(**{**base.__dict__, "allow_strong": True}), tier=DEEP
    )
    assert len(on.shards) >= len(off.shards)


def test_security_keywords_match_whole_words_only():
    assert file_risk("src/author.py") < 40
    assert file_risk("src/tokenizer.py") < 40
    assert file_risk("skills/reviewing-ai-authored-code/SKILL.md") < 40
    assert file_risk("docs/session-log.md") < 40
    assert file_risk("src/auth/login.py") >= 40
    assert file_risk("src/Encryption.py") >= 40


def test_repo_cap_lowers_the_audit_share():
    settings = AuditSettings()  # 15 * 0.5 = 7.5
    plan = plan_audit(_repo(), settings, repo_cap_usd=Decimal(4))
    assert plan.budget_usd == Decimal(2)


def test_coverage_lenses_and_excludes_are_operator_settings():
    s = AuditSettings.from_env(
        {
            "ATLAS_AUDIT_COVERAGE_SMOKE": "0.2",
            "ATLAS_AUDIT_LENSES_DEEP": "12",
            "ATLAS_AUDIT_EXCLUDE": r"^collapsed/, \.claude/skills/",
        }
    )
    assert s.coverage[SMOKE] == Decimal("0.2") and s.lenses[DEEP] == 12
    shards = build_shards(
        [
            FileEntry("collapsed/x.md", 10),
            FileEntry(".claude/skills/a/b.md", 10),
            FileEntry("src/a.py", 10),
        ],
        s,
    )
    assert [x.name for x in shards] == ["src"]
    with pytest.raises(ValueError):
        AuditSettings.from_env({"ATLAS_AUDIT_EXCLUDE": "("})


def test_files_left_out_by_a_pattern_are_counted_and_named():
    """#1531: the default pattern also matches first-party folders, and the
    plan said "complete" while leaving them out."""
    files = [
        FileEntry("src/a.py", 10),
        FileEntry("src/build/deploy_auth.py", 10),
        FileEntry("build/x.py", 10),
    ]
    plan = plan_audit(files, AuditSettings(), tier=DEEP)
    assert plan.excluded == ("build/x.py", "src/build/deploy_auth.py")
    text = render_plan(plan)
    assert "complete, except 2 excluded file(s)" in text and "(complete)" not in text
    assert "exclude src/build/deploy_auth.py" in text
    many = [FileEntry("src/a.py", 10)]
    many += [FileEntry(f"build/{i:02}.py", 10) for i in range(25)]
    plan = plan_audit(many, AuditSettings(), tier=DEEP)
    assert render_plan(plan).count("  exclude ") == 20
    assert "and 5 more excluded" in render_plan(plan)
    assert render_plan(plan, full=True).count("  exclude ") == 25
    refused = plan_audit(files, AuditSettings(), hours_since_last=1)
    assert "excluded by pattern: 2 file(s)" in render_plan(refused)
    assert "(complete)" in render_plan(plan_audit(files[:1], AuditSettings()))


def test_only_oversized_files_are_refused_for_their_size_not_the_budget():
    plan = plan_audit([FileEntry("src/huge.py", 500_000)], AuditSettings())
    assert not plan.start
    assert "larger than one shard" in plan.notes[0]
    assert "budget" not in plan.notes[0]
    assert [(s.shard, s.reason) for s in plan.skipped] == [("src/huge.py", "too-large")]


def test_a_count_setting_refuses_a_fraction():
    for name in ("MIN_INTERVAL_HOURS", "LENSES_DEEP", "SHARD_TOKENS"):
        value = "1000.5" if name == "SHARD_TOKENS" else "2.5"
        with pytest.raises(ValueError, match=f"{name} must be a whole number"):
            AuditSettings.from_env({f"ATLAS_AUDIT_{name}": value})
    read = AuditSettings.from_env({"ATLAS_AUDIT_MIN_INTERVAL_HOURS": "2.0"})
    assert read.min_interval_hours == 2


def test_an_exclude_pattern_keeps_the_comma_in_its_quantifier():
    raw = r"^gen/v\d{1,3}/, ^out/"
    read = AuditSettings.from_env({"ATLAS_AUDIT_EXCLUDE": raw})
    assert read.exclude[-2:] == (r"^gen/v\d{1,3}/", "^out/")
    # A brace that never closes is a literal to `re`, and holds no comma.
    read = AuditSettings.from_env({"ATLAS_AUDIT_EXCLUDE": r"a{,^b/,gen{1,3}/,^c/"})
    assert read.exclude[-4:] == ("a{", "^b/", "gen{1,3}/", "^c/")


def test_render_all_skipped_lists_every_shard():
    plan = plan_audit(_repo(60), AuditSettings())
    assert "--all-skipped" in render_plan(plan)
    assert render_plan(plan, full=True).count("  skip ") == len(plan.skipped)


# --- the audit-plan command ------------------------------------------------


def _git_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "login.py").write_text("x = 1\n" * 50)
    (tmp_path / "README.md").write_text("hi\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


def _run(*argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), env=env or {}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_audit_plan_prints_a_plan_for_a_checkout(tmp_path):
    root = _git_repo(tmp_path)
    code, out, _ = _run("audit-plan", "--root", str(root))
    assert code == cli.EXIT_OK and "tier: smoke" in out and "review pkg" in out


def test_audit_plan_exits_incomplete_when_refused(tmp_path):
    root = _git_repo(tmp_path)
    code, out, _ = _run("audit-plan", "--root", str(root), "--spent-today", "100")
    assert code == cli.EXIT_INCOMPLETE and "start: no" in out
    code, _, _ = _run("audit-plan", "--root", str(root), "--hours-since-last", "1")
    assert code == cli.EXIT_INCOMPLETE


@pytest.mark.parametrize(
    "flag,value",
    [("--spent-today", "nan"), ("--spent-month", "-1"), ("--repo-cap", "abc")],
)
def test_audit_plan_rejects_unusable_amounts(tmp_path, flag, value):
    code, _, err = _run("audit-plan", "--root", str(_git_repo(tmp_path)), flag, value)
    assert code == cli.EXIT_USAGE and "audit-plan" in err


def test_audit_plan_reports_a_non_checkout_and_bad_settings(tmp_path):
    code, _, err = _run("audit-plan", "--root", str(tmp_path / "nowhere"))
    assert code == cli.EXIT_USAGE and "git checkout" in err
    code, _, err = _run(
        "audit-plan",
        "--root",
        str(_git_repo(tmp_path)),
        env={"ATLAS_AUDIT_TIER": "huge"},
    )
    assert code == cli.EXIT_USAGE


def test_split_part_name_colliding_with_a_real_directory_is_still_accounted():
    files = [
        FileEntry("src/lib/a.py", 140_000),
        FileEntry("src/lib/auth.py", 3_500),
        FileEntry("src/lib#2/z.py", 3_500),
    ]
    plan = plan_audit(files, AuditSettings(shard_tokens=40_000), tier=SMOKE)
    reviewed = {p for sh in plan.shards for p in sh.paths}
    unreviewed = {x.shard for x in plan.skipped}
    assert "src/lib#2/z.py" in reviewed or "src/lib#2" in unreviewed


def test_unreadable_files_are_listed_as_skipped():
    plan = plan_audit(_repo(), AuditSettings(), unreadable=["pkg/gone.py"])
    assert ("pkg/gone.py", "unreadable") in {(x.shard, x.reason) for x in plan.skipped}
    assert not plan.complete


def test_tiny_costs_are_summed_unrounded():
    files = [FileEntry(f"d{i}/f.py", 4) for i in range(100)]
    settings = AuditSettings(
        run_ceiling_usd=Decimal("0.0001"), usd_per_mtok=Decimal(1), shard_tokens=1000
    )
    plan = plan_audit(files, settings, tier=DEEP)
    assert plan.estimate_usd <= plan.budget_usd


def test_audit_plan_ignores_git_env_overrides_and_states_its_inputs(
    tmp_path, monkeypatch
):
    root = _git_repo(tmp_path)
    other = tmp_path.parent / (tmp_path.name + "-other")
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    code, out, _ = _run("audit-plan", "--root", str(root))
    assert code == cli.EXIT_OK and "review pkg" in out
    assert "minimum interval not checked" in out


def test_audit_plan_lists_a_tracked_file_it_cannot_size(tmp_path):
    root = _git_repo(tmp_path)
    (root / "pkg" / "login.py").unlink()
    _, out, _ = _run("audit-plan", "--root", str(root), "--all-skipped")
    assert "skip pkg/login.py: unreadable" in out
