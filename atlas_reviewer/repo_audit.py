# SPDX-License-Identifier: MIT
"""Repo audit planning (docs/plans/2026-12-23-full-repo-reviews.md): what a
full repo review would cover and cost, decided before any model call.

A repo audit has no diff to bound it, so the unit of work is a **shard**:
a directory-sized group of files that fits one lens context. Shards are
ranked by risk so a budget cut always drops the least valuable work, a
tier (`smoke`, `standard`, `deep`) says how much of the ranking to cover
and with how many lenses, and a budget gate bounds the run by the
operator's per-run ceiling, the audits' share of the repo's daily cap
(PR reviews always go first), and a monthly backstop for audits alone.

Everything here is a setting with a default, never a constant of the
logic: the defaults are a starting point and are meant to change. They
are read from `ATLAS_AUDIT_*` operator variables (`AuditSettings.from_env`);
a repo-level override in REVIEW.md is a follow-up.

This module is planning only: it reads a file listing and returns an
`AuditPlan`. It makes no model call and spends nothing, so the estimate
can be posted, logged or refused before the first dollar goes out. A plan
that cannot cover everything says so (`skipped`, `notes`) rather than
reading as a clean pass: partial coverage is a valid, labelled result.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from atlas_reviewer.risk_policy import is_security_path

SMOKE = "smoke"
STANDARD = "standard"
DEEP = "deep"
# Ordered: a later tier covers more and costs more.
TIERS = (SMOKE, STANDARD, DEEP)

ENV_PREFIX = "ATLAS_AUDIT_"
# Bytes per token for the estimate; deliberately a little pessimistic.
BYTES_PER_TOKEN = 3.5

_DEFAULT_COVERAGE = {
    SMOKE: Decimal("0.10"),
    STANDARD: Decimal("0.40"),
    DEEP: Decimal(1),
}
# Measured on one real shard (2026-12-24): the picker plus the auto-included
# lenses ran 15 on every shard-sized diff, whatever the tier. The tiers differ
# in how much of the repo they cover; the run does not yet cap lenses per tier.
_DEFAULT_LENSES = {SMOKE: 15, STANDARD: 15, DEEP: 15}


def _decimal(
    env: Mapping[str, str],
    name: str,
    default: Decimal,
    *,
    lo: Decimal,
    hi: Decimal | None = None,
) -> Decimal:
    raw = env.get(ENV_PREFIX + name)
    if raw is None or raw == "":
        return default
    try:
        value = Decimal(raw)
    except ArithmeticError:
        raise ValueError(f"{ENV_PREFIX}{name} must be a number, not {raw!r}") from None
    if not value.is_finite() or value < lo or (hi is not None and value > hi):
        raise ValueError(f"{ENV_PREFIX}{name} is out of range: {raw!r}")
    return value


def _whole(
    env: Mapping[str, str], name: str, default: int, *, lo: int, hi: int | None = None
) -> int:
    """A setting that counts something. A fraction is refused: `int()` made
    half an hour's interval 0, which turned the check off (#1531)."""
    value = _decimal(
        env,
        name,
        Decimal(default),
        lo=Decimal(lo),
        hi=None if hi is None else Decimal(hi),
    )
    if value != value.to_integral_value():
        raise ValueError(
            f"{ENV_PREFIX}{name} must be a whole number, not {env[ENV_PREFIX + name]!r}"
        )
    return int(value)


@dataclass(frozen=True)
class AuditSettings:
    """Every tunable of a repo audit. Defaults are Brandon's starting
    choices of 2026-12-23 (half the daily cap, strong model held back);
    an operator changes any of them with an `ATLAS_AUDIT_*` variable."""

    tier: str = SMOKE
    run_ceiling_usd: Decimal = Decimal(6)
    daily_cap_usd: Decimal = Decimal(15)
    # The share of the daily cap a repo audit may use; PR reviews keep the rest.
    daily_share: Decimal = Decimal("0.5")
    monthly_backstop_usd: Decimal = Decimal(40)
    # Effective cost of one million input tokens on the standard model,
    # cache effects included; the strong model multiplies it.
    # Measured: $0.217 for 39,365 tokens at 15 lenses on Haiku 5.5 (BYOK).
    usd_per_mtok: Decimal = Decimal("0.37")
    strong_multiplier: Decimal = Decimal(20)
    # Whether a deep audit may use the strong model. Held off until the
    # Anthropic allowance resets (Jan 1); a deep audit then runs on the
    # standard model with a note.
    allow_strong: bool = False
    shard_tokens: int = 40_000
    min_interval_hours: int = 24
    coverage: Mapping[str, Decimal] = field(
        default_factory=lambda: dict(_DEFAULT_COVERAGE)
    )
    lenses: Mapping[str, int] = field(default_factory=lambda: dict(_DEFAULT_LENSES))
    exclude: tuple[str, ...] = (
        r"(^|/)(node_modules|vendor|third_party|dist|build|\.git)/",
        r"\.(lock|min\.js|map|png|jpg|jpeg|gif|svg|ico|pdf|zip|gz|woff2?)$",
        r"(^|/)(package-lock\.json|poetry\.lock|yarn\.lock)$",
    )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AuditSettings:
        """Read overrides; an unusable value is a `ValueError` naming it,
        the way the other operator variables fail at boot."""
        tier = env.get(ENV_PREFIX + "TIER") or SMOKE
        if tier not in TIERS:
            raise ValueError(f"{ENV_PREFIX}TIER must be one of {TIERS}, not {tier!r}")
        allow = (env.get(ENV_PREFIX + "ALLOW_STRONG") or "").lower()
        if allow not in ("", "0", "1", "true", "false"):
            raise ValueError(
                f"{ENV_PREFIX}ALLOW_STRONG must be true or false, not {allow!r}"
            )
        shard = _whole(env, "SHARD_TOKENS", 40_000, lo=1000)
        interval = _whole(env, "MIN_INTERVAL_HOURS", 24, lo=0)
        coverage = {
            t: _decimal(
                env,
                f"COVERAGE_{t.upper()}",
                _DEFAULT_COVERAGE[t],
                lo=Decimal("0.01"),
                hi=Decimal(1),
            )
            for t in TIERS
        }
        lenses = {
            t: _whole(env, f"LENSES_{t.upper()}", _DEFAULT_LENSES[t], lo=1, hi=60)
            for t in TIERS
        }
        # Extra path regexes to leave out (mirrors, generated copies, vendored
        # code), comma-separated outside `{}` and `[]`, as the REVIEW.md line
        # is; added to the built-in exclusions.
        extra = tuple(
            p.strip()
            for p in _split_patterns(env.get(ENV_PREFIX + "EXCLUDE") or "")
            if p.strip()
        )
        for pattern in extra:
            try:
                re.compile(pattern)
            except re.error:
                raise ValueError(
                    f"{ENV_PREFIX}EXCLUDE has an invalid regex: {pattern!r}"
                ) from None
        defaults = cls()
        return cls(
            tier=tier,
            run_ceiling_usd=_decimal(
                env, "RUN_CEILING_USD", Decimal(6), lo=Decimal("0.01")
            ),
            daily_cap_usd=_decimal(
                env, "DAILY_CAP_USD", Decimal(15), lo=Decimal("0.01")
            ),
            daily_share=_decimal(
                env, "DAILY_SHARE", Decimal("0.5"), lo=Decimal(0), hi=Decimal(1)
            ),
            monthly_backstop_usd=_decimal(
                env, "MONTHLY_USD", Decimal(40), lo=Decimal(0)
            ),
            usd_per_mtok=_decimal(
                env, "USD_PER_MTOK", Decimal("0.37"), lo=Decimal("0.0001")
            ),
            strong_multiplier=_decimal(
                env, "STRONG_MULTIPLIER", Decimal(20), lo=Decimal(1)
            ),
            allow_strong=allow in ("1", "true"),
            shard_tokens=shard,
            min_interval_hours=interval,
            coverage=coverage,
            lenses=lenses,
            exclude=defaults.exclude + extra,
        )


_EXCLUDE_LINE = re.compile(r"^audit_paths_exclude:[ \t]*(.*?)[ \t]*$", re.MULTILINE)
_COMMENT = re.compile(r"(^|[ \t])#.*$")


_BRACES = re.compile(r"\{[^{}]*\}")


def _split_patterns(value: str) -> list[str]:
    """Split on commas outside a `[...]` class or a `{...}` quantifier, and
    never on an escaped character, so `gen{1,3}/` and `[a,b]` stay whole and
    a `{` inside a class, after a backslash or never closed opens nothing.
    A `]` that comes first in a class is a literal, as `re` reads it
    (#1575)."""
    parts: list[str] = []
    cur: list[str] = []
    in_class = False
    first = 0  # where the open class's first member stands
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            cur.append(value[i : i + 2])
            i += 2
            continue
        if in_class:
            in_class = ch != "]" or i == first
        elif ch == "[":
            in_class = True
            first = i + (2 if value.startswith("^", i + 1) else 1)
        elif (closed := _BRACES.match(value, i)) is not None:
            cur.append(closed[0])
            i = closed.end()
            continue
        if ch == "," and not in_class:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return parts


def repo_excludes(review_md: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The path regexes a repo's REVIEW.md `audit_paths_exclude:` line adds
    (comma-separated outside `{}`/`[]`, so a pattern cannot contain a bare
    comma; a `#` starts a comment only after whitespace, so `^src/C#/` is
    kept whole; mirrors, generated copies), and the notes for any it
    could not use. An unusable pattern is dropped with a note, never
    silently: what it would have excluded is then audited, not hidden.
    The caller passes a trusted copy of the file (the merge base's, not the
    reviewed branch's)."""
    patterns: list[str] = []
    notes: list[str] = []
    for match in _EXCLUDE_LINE.finditer(review_md):
        value = _COMMENT.sub("", match.group(1))
        for raw in _split_patterns(value):
            pattern = raw.strip()
            if not pattern:
                continue
            try:
                re.compile(pattern)
            except re.error:
                notes.append(
                    f"REVIEW.md audit_paths_exclude: ignored invalid regex {pattern!r}"
                )
                continue
            patterns.append(pattern)
    return tuple(patterns), tuple(notes)


@dataclass(frozen=True)
class FileEntry:
    path: str
    size: int  # bytes


@dataclass(frozen=True)
class Shard:
    name: str
    paths: tuple[str, ...]
    tokens: int
    risk: int  # higher = reviewed first
    oversize: bool = False  # one file larger than shard_tokens


@dataclass(frozen=True)
class Skipped:
    shard: str
    # "budget", "tier-coverage", "too-large", "unreadable" or, in a refused
    # plan, "not-started".
    reason: str


@dataclass(frozen=True)
class AuditPlan:
    requested_tier: str
    tier: str  # the tier that will run, after step-down
    start: bool  # False: refuse to start, reasons in `notes`
    shards: tuple[Shard, ...]  # in the order they will be reviewed
    skipped: tuple[Skipped, ...]
    estimate_usd: Decimal
    budget_usd: Decimal  # what the gate allowed this run
    lenses_per_shard: int
    strong_model: bool
    notes: tuple[str, ...]
    excluded: tuple[str, ...] = ()
    """The files the exclude patterns left out, in path order. The default
    patterns also match first-party folders such as `src/build/`, so the
    plan counts and names them (#1531)."""

    @property
    def complete(self) -> bool:
        """True only for a run that starts and leaves nothing unreviewed but
        the `excluded` files."""
        return self.start and not self.skipped


# --- risk ranking ---------------------------------------------------------

_RISK_RULES: tuple[tuple[re.Pattern[str], int], ...] = (
    (
        re.compile(
            r"(^|/)(\.github/workflows/|dockerfile|docker-compose|terraform/|[^/]*\.tf$|k8s/|helm/|deploy|fly\.[^/]*\.toml)"
        ),
        30,
    ),
    (re.compile(r"(^|/)(migrations?|alembic|schema)(/|\.)"), 30),
    (
        re.compile(
            r"(^|/)(requirements[^/]*\.(txt|in)|package\.json|pyproject\.toml|go\.mod|cargo\.toml|gemfile)$"
        ),
        25,
    ),
    (re.compile(r"(^|/)(review\.md|agents\.md|claude\.md|skill\.md)$"), 20),
)
_PROSE = re.compile(r"\.(md|rst|txt|adoc)$")
_LOW_RISK = re.compile(r"(^|/)(tests?|spec|fixtures?|docs?|examples?)/|\.(md|rst|txt)$")


def file_risk(path: str) -> int:
    """A 0-100 reviewing priority from the path alone. Test, fixture and
    doc paths rank low but are never excluded: they are audited last."""
    low = path.lower()
    score = 10 + sum(points for rule, points in _RISK_RULES if rule.search(low))
    if not _PROSE.search(low) and is_security_path(path):
        score += 40
    if _LOW_RISK.search(low):
        score = max(1, score - 8)
    return min(score, 100)


# --- sharding -------------------------------------------------------------


def _tokens(size: int) -> int:
    return max(1, int(size / BYTES_PER_TOKEN))


def _excluded(path: str, settings: AuditSettings) -> bool:
    return any(re.search(p, path) for p in settings.exclude)


def build_shards(files: Iterable[FileEntry], settings: AuditSettings) -> list[Shard]:
    """Group files by directory, splitting a directory that would exceed
    `shard_tokens`, and rank the shards by risk (highest first), then by
    size, then name, so the result is deterministic."""
    groups: dict[str, list[FileEntry]] = {}
    for entry in sorted(files, key=lambda e: e.path):
        if _excluded(entry.path, settings):
            continue
        parts = entry.path.split("/")
        key = "/".join(parts[:2]) if len(parts) > 2 else "/".join(parts[:-1]) or "."
        groups.setdefault(key, []).append(entry)
    shards: list[Shard] = []
    for key, entries in groups.items():
        chunk: list[FileEntry] = []
        used = 0
        part = 0

        def flush(chunk: list[FileEntry], key: str = key, part_no: int = 0) -> None:
            if not chunk:
                return
            name = key if part_no == 0 else f"{key}#{part_no + 1}"
            shards.append(
                Shard(
                    name,
                    tuple(e.path for e in chunk),
                    sum(_tokens(e.size) for e in chunk),
                    max(file_risk(e.path) for e in chunk),
                )
            )

        for entry in entries:
            t = _tokens(entry.size)
            if t > settings.shard_tokens:
                # One file cannot fit a lens context: its own shard, never
                # planned, and listed as skipped (`too-large`) so the gap shows.
                flush(chunk, part_no=part)
                if chunk:
                    part += 1
                chunk, used = [], 0
                shards.append(
                    Shard(entry.path, (entry.path,), t, file_risk(entry.path), True)
                )
                continue
            if chunk and used + t > settings.shard_tokens:
                flush(chunk, part_no=part)
                part += 1
                chunk, used = [], 0
            chunk.append(entry)
            used += t
        flush(chunk, part_no=part)
    shards.sort(key=lambda s: (-s.risk, -s.tokens, s.name))
    return shards


# --- the gate and the plan -------------------------------------------------


def _cost(tokens: int, lenses: int, settings: AuditSettings, strong: bool) -> Decimal:
    rate = settings.usd_per_mtok * (settings.strong_multiplier if strong else 1)
    # Unrounded: the gate sums exact costs; only the display rounds.
    return Decimal(tokens) * lenses * rate / Decimal(1_000_000)


def _select(shards: Sequence[Shard], tier: str, settings: AuditSettings) -> list[Shard]:
    """The top of the ranking that the tier covers: a fraction of the
    total tokens, but never fewer than every shard at the highest risk
    band, so a security path is not dropped by a small tier."""
    total = sum(s.tokens for s in shards)
    target = total * settings.coverage[tier]
    picked: list[Shard] = []
    running = Decimal(0)
    for shard in shards:
        if running >= target and shard.risk < 40:
            break
        picked.append(shard)
        running += shard.tokens
    return picked


def shard_cost(
    shard: Shard, lenses: int, settings: AuditSettings, strong: bool
) -> Decimal:
    """The assumed cost of reviewing one shard, unrounded."""
    return _cost(shard.tokens, lenses, settings, strong)


def _trim(
    selection: Sequence[Shard],
    lenses: int,
    settings: AuditSettings,
    strong: bool,
    budget: Decimal,
) -> tuple[list[Shard], list[Skipped], Decimal]:
    """Keep shards in rank order until one does not fit, then drop it and
    everything below it: the cut always removes the least valuable work."""
    kept: list[Shard] = []
    skipped: list[Skipped] = []
    spent = Decimal(0)
    for position, shard in enumerate(selection):
        cost = _cost(shard.tokens, lenses, settings, strong)
        if spent + cost > budget:
            skipped.extend(Skipped(r.name, "budget") for r in selection[position:])
            break
        kept.append(shard)
        spent += cost
    return kept, skipped, spent


def _refusal_reason(
    ranked: Sequence[Shard],
    plannable: Sequence[Shard],
    settings: AuditSettings,
    hours_since_last: float | None,
) -> str:
    """Why no audit can start whatever the budget, or "" when one can."""
    if not ranked:
        return "no reviewable files after exclusions"
    if not plannable:
        return (
            f"every file is larger than one shard ({ENV_PREFIX}SHARD_TOKENS is "
            f"{settings.shard_tokens})"
        )
    if hours_since_last is not None and hours_since_last < settings.min_interval_hours:
        return f"last audit was {hours_since_last:.1f}h ago; minimum interval is {settings.min_interval_hours}h"
    return ""


def _run_budget(
    settings: AuditSettings,
    spent_today_usd: Decimal,
    spent_month_usd: Decimal,
    repo_cap_usd: Decimal | None,
) -> tuple[Decimal, str]:
    """What this run may spend, and which limit is used up when that is
    nothing ("" otherwise)."""
    cap = (
        settings.daily_cap_usd
        if repo_cap_usd is None
        else min(settings.daily_cap_usd, repo_cap_usd)
    )
    day_room = cap * settings.daily_share - spent_today_usd
    month_room = settings.monthly_backstop_usd - spent_month_usd
    budget = min(settings.run_ceiling_usd, day_room, month_room)
    if budget > 0:
        return budget, ""
    which = (
        "audit share of the daily cap" if day_room <= 0 else "monthly audit backstop"
    )
    return budget, which


def _choose_tier(
    plannable: Sequence[Shard],
    settings: AuditSettings,
    requested: str,
    strong_ok: bool,
    budget: Decimal,
) -> tuple[str, list[Shard], bool]:
    """The tier, its shards and whether it runs on the strong model: the
    most costly candidate up to `requested` whose estimate fits `budget`,
    or smoke, which is returned even over budget for `_trim` to cut."""
    # Most to least costly: deep on the strong model (if allowed), deep on
    # the standard model, then each lower tier. Allowing the strong model
    # therefore never reduces coverage compared with disallowing it.
    for tier in reversed(TIERS[1 : TIERS.index(requested) + 1]):
        picks = _select(plannable, tier, settings)
        for strong in (True, False) if tier == DEEP and strong_ok else (False,):
            estimate = sum(
                (
                    _cost(sh.tokens, settings.lenses[tier], settings, strong)
                    for sh in picks
                ),
                Decimal(0),
            )
            if estimate <= budget:
                return tier, picks, strong
    return SMOKE, _select(plannable, SMOKE, settings), False


def plan_audit(
    files: Iterable[FileEntry],
    settings: AuditSettings,
    *,
    tier: str | None = None,
    spent_today_usd: Decimal = Decimal(0),
    spent_month_usd: Decimal = Decimal(0),
    hours_since_last: float | None = None,
    mode_allows_strong: bool | None = None,
    repo_cap_usd: Decimal | None = None,
    unreadable: Sequence[str] = (),
) -> AuditPlan:
    """Decide what to run. Never raises on a budget shortfall: it steps
    the tier down, then trims shards from the bottom of the ranking, and
    says so. It refuses to start (`start=False`) only when the gate has
    no money for even the top shard, or the minimum interval has not
    passed, and the reason is in `notes`.

    `repo_cap_usd` is the service's effective daily cap for the repo
    (`ATLAS_REPO_DAILY_BUDGET_USD` or the installation's own); the audit
    share is taken from the lower of it and `settings.daily_cap_usd`, so
    a repo with a small real cap never gives an audit more than its share
    of that cap. Without it the settings value stands alone.

    `unreadable` names tracked files the caller could not size; each is
    listed as skipped (`unreadable`), so an incomplete inventory never
    reads as complete coverage."""
    requested = tier or settings.tier
    if requested not in TIERS:
        raise ValueError(f"unknown audit tier {requested!r}; expected one of {TIERS}")
    files = list(files)
    ranked = build_shards(files, settings)
    excluded = tuple(sorted(f.path for f in files if _excluded(f.path, settings)))
    notes: list[str] = []

    def refuse(why: str) -> AuditPlan:
        return AuditPlan(
            requested,
            requested,
            False,
            (),
            tuple(
                Skipped(s.name, "too-large" if s.oversize else "not-started")
                for s in ranked
            )
            + tuple(Skipped(path, "unreadable") for path in unreadable),
            Decimal(0),
            Decimal(0),
            0,
            False,
            (why, *notes),
            excluded,
        )

    plannable = [sh for sh in ranked if not sh.oversize]
    reason = _refusal_reason(ranked, plannable, settings, hours_since_last)
    if reason:
        return refuse(reason)

    budget, used_up = _run_budget(
        settings, spent_today_usd, spent_month_usd, repo_cap_usd
    )
    if used_up:
        return refuse(f"no budget left: {used_up} is used up")

    strong_ok = (
        settings.allow_strong
        if mode_allows_strong is None
        else (settings.allow_strong and mode_allows_strong)
    )
    chosen, selection, strong = _choose_tier(
        plannable, settings, requested, strong_ok, budget
    )
    if chosen != requested:
        notes.append(
            f"stepped down from {requested} to {chosen}: the {requested} estimate exceeds the ${budget:.2f} budget"
        )
    if chosen == DEEP and not strong:
        notes.append(
            "deep runs on the standard model: the strong model is not allowed for audits or does not fit the budget"
        )

    lenses = settings.lenses[chosen]
    kept, skipped, spent = _trim(selection, lenses, settings, strong, budget)
    # Shards are told apart by identity, not display name: a split part
    # ("src/lib#2") can share its name with a real directory.
    taken = {id(s) for s in kept} | {id(s) for s in selection[len(kept) :]}
    skipped.extend(
        Skipped(s.name, "too-large" if s.oversize else "tier-coverage")
        for s in ranked
        if id(s) not in taken
    )
    skipped.extend(Skipped(path, "unreadable") for path in unreadable)
    if not kept:
        return refuse(
            f"the budget of ${budget:.2f} cannot cover even the highest-risk shard"
        )
    if any(s.reason == "budget" for s in skipped):
        notes.append("budget ran out before every shard in the tier was covered")
    return AuditPlan(
        requested,
        chosen,
        True,
        tuple(kept),
        tuple(skipped),
        spent,
        budget,
        lenses,
        strong,
        tuple(notes),
        excluded,
    )


def _coverage_word(plan: AuditPlan) -> str:
    if not plan.complete:
        return ""
    if not plan.excluded:
        return " (complete)"
    return f" (complete, except {len(plan.excluded)} excluded file(s))"


def render_plan(plan: AuditPlan, *, full: bool = False) -> str:
    """The plan as text for the log or a tracking issue: coverage is always
    stated, so partial coverage never reads as a clean pass."""
    lines = [
        f"tier: {plan.tier}"
        + (
            f" (requested {plan.requested_tier})"
            if plan.tier != plan.requested_tier
            else ""
        ),
        f"start: {'yes' if plan.start else 'no'}",
        f"estimate: ${plan.estimate_usd:.4f} of ${plan.budget_usd:.2f} budget",
        f"lenses per shard: {plan.lenses_per_shard}; strong model: {'yes' if plan.strong_model else 'no'}",
        f"shards reviewed: {len(plan.shards)}; not reviewed: {len(plan.skipped)}"
        + _coverage_word(plan),
    ]
    lines += [f"note: {n}" for n in plan.notes]
    lines += [
        f"  review {s.name} (risk {s.risk}, ~{s.tokens} tokens)" for s in plan.shards
    ]
    shown = plan.skipped if full else plan.skipped[:20]
    lines += [f"  skip {s.shard}: {s.reason}" for s in shown]
    if len(shown) < len(plan.skipped):
        lines.append(
            f"  ... and {len(plan.skipped) - len(shown)} more skipped (--all-skipped lists them)"
        )
    if plan.excluded:
        paths = plan.excluded if full else plan.excluded[:20]
        lines.append(f"excluded by pattern: {len(plan.excluded)} file(s)")
        lines += [f"  exclude {path}" for path in paths]
        if len(paths) < len(plan.excluded):
            lines.append(
                f"  ... and {len(plan.excluded) - len(paths)} more excluded (--all-skipped lists them)"
            )
    return "\n".join(lines) + "\n"
