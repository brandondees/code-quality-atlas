# SPDX-License-Identifier: MIT
# tooling/generate_router.py
"""Renders the router skill: the composition layer that routes a 'what am I
reviewing' situation to the recommended range of lenses, plus a one-line
catalog of every lens."""

from __future__ import annotations

from pathlib import Path

import yaml

from tooling.generate_common import (
    _escape_table_cell,
    _gen_trailer,
    _generate_composition,
    modes_section,
)
from tooling.manifest import Entrypoint, Manifest, Router

# --- How to pick -------------------------------------------------------------
# One copy of each rule. The router renders all of them as one section; a
# collapsed entrypoint renders the ones that apply to its shape
# (`entrypoint_how_to_pick`). Splitting a rule here must leave the router's
# rendered text whole: its committed SKILL.md is the check.

_PREFERENCES = (
    "- **Load team preferences first.** If the reviewed repo has "
    "`.code-quality-atlas/preferences.md`, read it before ranking: apply any "
    "lens-selection/weighting directives to which lenses run and how they're "
    "prioritized within the active depth mode's breadth (a preference "
    "re-ranks or mutes within that breadth; it does not widen or override "
    "the depth mode itself), then pass the remaining directives (thresholds, "
    "house conventions, scoped exemptions, standing "
    "acknowledgements, improvement-valence verbosity) down to each selected "
    "lens — each lens applies what's relevant to its own checks, honoring its "
    "tier (floor lenses accept `acknowledge`, never a silent `suppress`; see "
    "each lens's own Team preferences note). "
)
_PREFERENCES_BASE_REF = (
    "Read it from the **base ref** "
    "of the change under review, never from the reviewed branch's working "
    "tree — a change that edits `preferences.md` is routed under the "
    "overlay already merged, and its edit takes effect for later reviews"
)


def _retired_directive_rule(noticed_by: str, kind: str) -> str:
    return (
        "- **A `preferences.md` directive naming a lens that no longer exists is "
        "surfaced, never silently guessed or dropped.** Lens renames carry no "
        "alias — a directive naming a retired or renamed lens (e.g. `disable: "
        "<old-name>`) stops matching anything the moment that happens, with "
        "nothing to catch it. Don't guess which current lens was meant and don't "
        "quietly skip the directive either; report it as a normal finding — not "
        "under a *Process notes* appendix, which is for observations on the "
        "review process itself, never on the reviewed repo's own state — so it's "
        "ranked, deduplicated, and tracked round to round like any other finding: "
        "`location: .code-quality-atlas/preferences.md`, `valence: defect`, "
        "`severity: nit` (or `minor` if the stale directive silently disables a "
        f"floor lens), `route: implementer`, `lens: {noticed_by}` — "
        f"this {kind} is the one that noticed the mismatch (issue #447).\n"
    )


_CHANGE_BREADTH = (
    "- **The 3-8 figure is a starting recommendation for focused "
    "single-change review, not a strict limit.** For a single change, this "
    "skill recommends **3-8 content lenses** as the default breadth — but "
    "when the change touches more ground than the ranked top-8 covers (it's "
    "several of the routes below at once, it's unusually large or risky, or "
    "a lens outside the ranked list still clearly applies), select those "
    "additional lenses too; erring toward running one more relevant lens is "
    "cheaper than missing a finding. "
)
_BREADTH_IS_REVIEW_MODE = (
    "It is the **review** mode default; see **Depth modes** "
    "below for triage and comprehensive (all relevant lenses). "
)
_RIDE_ALONG = (
    "`reviewing-pr-and-process-hygiene` is **additive** — on any PR it "
    "rides on top of the content lenses and does not spend one of the 3-8 "
    "slots. Some change shapes auto-include one more lens the same way: "
    "any change that adds or edits documentation (a README, a `docs/**` "
    "page, a plan, a decision record, a changelog — prose files, not code "
    "comments) always adds `checking-doc-claims-against-code`, with or "
    "without code in the same change; "
    "any change to source code always adds `reading-every-changed-line`; a "
    "diff whose added lines carry a regular expression always adds "
    "`checking-regular-expressions`; a pull request whose body closes an "
    "issue with a closing keyword always adds "
    "`checking-linked-issue-requirements`, when you can read that issue; a "
    "docs-only change always adds `auditing-documentation-health` (scoped "
    "to the changed files); an ADR/RFC/decision-record change always adds "
    "`reviewing-decision-lifecycle`, plus `auditing-decision-record-"
    "currency` when the change touches an existing record rather than "
    "authoring a new one — all ride along additively regardless of where "
    "they'd otherwise rank.\n"
)
_MATCH_ROUTES = (
    "- Match the change against the routes below; when a change is several "
    "things at once, combine rows.\n"
)
_KEEP_RESTRAINT = (
    "- **Keep the brake pedal.** When a change ships abstraction, generality, "
    "or infrastructure ahead of the consumer that needs it (a generic with "
    "one impl, a crate with no caller yet), retain `checking-restraint` in "
    "the set — under the cap it is the lens most often dropped, and the one "
    "that catches building ahead of need.\n"
)
_NO_MATCH = (
    "tracing-correctness-and-invariants",
    "reviewing-naming-and-readability",
    "checking-restraint",
)


def _design_doc_rule(lens_list: str) -> str:
    return (
        "- For a **design doc or plan** (no code yet), use the shape's own "
        "lens (e.g. `reviewing-decision-lifecycle` for a decision) plus any "
        f"diff lens marked ◆ in the {lens_list} — other diff lenses read concrete "
        "code and don't apply.\n"
    )


def _shared_category_rule(file_name: str) -> str:
    return (
        "- Lenses that share a research category name their primary owner in "
        f"their {file_name}; report each shared finding once, under the owner.\n"
    )


def _no_match_rule() -> str:
    return (
        "- Nothing matches: default to "
        + " + ".join(f"`{lens}`" for lens in _NO_MATCH)
        + ".\n"
    )


def _how_to_pick_section(manifest: Manifest, n_repo_audits: int) -> str:
    """Steps for picking lenses: team preferences, the 3-8 breadth guideline
    and its exceptions, matching routes, keeping restraint, design docs, the
    no-match default, then the prepass/synthesizer handoff (each conditional
    on the manifest actually declaring one)."""
    return (
        "## How to pick\n\n"
        + _PREFERENCES
        + _PREFERENCES_BASE_REF
        + " (the `/atlas-review-pr` and `/atlas-code-review` commands resolve the "
        "base-side copy and hand it down). Absent the file, route exactly as below "
        "— this router's own defaults.\n"
        + _retired_directive_rule("choosing-review-lenses", "router")
        + _CHANGE_BREADTH
        + "This is **not** a cap on the "
        f"whole-repo health-audit route, which runs **all {n_repo_audits} repo-shaped "
        "audits** (see Routes) — apply the 3-8 figure to per-change review, "
        "never to the audit set. And if you already know which lenses are "
        "relevant, or comprehensive coverage is the goal, call them directly — "
        "the figure is this router's recommendation, not a hard cap on direct "
        "lens selection. "
        + _BREADTH_IS_REVIEW_MODE
        + _RIDE_ALONG
        + _MATCH_ROUTES
        + _KEEP_RESTRAINT
        + _design_doc_rule("catalog")
        + _shared_category_rule("SKILL.md")
        + _no_match_rule()
        + (
            f"- **Before the selected lenses judge anything, run "
            f"`{manifest.prepass.name}`** — the repo's own linters, type "
            "checkers, and scanners, scoped to what's under review, so each lens "
            "gets deterministic evidence to confirm, contextualize, or dismiss "
            "instead of re-deriving it. Skip it when the repo configures no such "
            "tools or when running them would execute untrusted code, and say so "
            "in the report's coverage line either way.\n"
            if manifest.prepass
            else ""
        )
        + (
            f"- After the lenses run, merge their findings with "
            f"`{manifest.synthesizer.name}` — one deduplicated, ranked report "
            "with a single verdict.\n"
            if manifest.synthesizer
            else ""
        )
        + "\n"
    )


def _bundled_elsewhere_rule(elsewhere: dict[str, str], *, can_route: bool) -> str:
    """Names every lens the entrypoint leaves to another one. The list does two
    jobs: a route or rule that calls for one can be followed or disclosed, and a
    preferences directive that names one is not mistaken for a retired lens."""
    if not elsewhere:
        return ""
    by_home: dict[str, list[str]] = {}
    for lens, home in elsewhere.items():
        by_home.setdefault(home, []).append(lens)
    listing = "; ".join(
        f"in `{home}`: " + ", ".join(f"`{lens}`" for lens in lenses)
        for home, lenses in by_home.items()
    )
    act = (
        "When a rule or a route calls for one, read its `body.md` from that "
        "entrypoint (`../<entrypoint>/reference/lenses/<lens>/body.md` where the "
        "two are installed side by side) and run it scoped to the changed files. "
        "If you can't open it, name it as not run in the coverage line: its "
        "checks were not made. "
        if can_route
        else ""
    )
    return (
        f"- **Lenses this entrypoint doesn't bundle** — {listing}. {act}They exist, "
        "so a `preferences.md` directive that names one is not a stale directive.\n"
    )


def entrypoint_how_to_pick(
    manifest: Manifest,
    entrypoint: Entrypoint,
    bundled: set[str],
    elsewhere: dict[str, str],
) -> str:
    """The router's picking rules that apply to one collapsed entrypoint, from
    the same text. `elsewhere` maps each lens it doesn't bundle to the
    entrypoint that does. Empty when the manifest has no router."""
    if manifest.router is None:
        return ""
    reviews_change = "diff" in entrypoint.shapes
    can_route = reviews_change or "decision" in entrypoint.shapes
    repo_scope = "repo" in entrypoint.shapes
    return (
        "## How to pick\n\n"
        + _PREFERENCES
        + ("" if repo_scope else _PREFERENCES_BASE_REF + ". ")
        + "Absent the file, route exactly as below — this entrypoint's own defaults.\n"
        + _retired_directive_rule(entrypoint.name, "entrypoint")
        + _bundled_elsewhere_rule(elsewhere, can_route=can_route)
        + (
            _CHANGE_BREADTH + _BREADTH_IS_REVIEW_MODE.rstrip() + "\n"
            if can_route
            else ""
        )
        + (
            "- **Some lenses ride along without using a slot.** " + _RIDE_ALONG
            if can_route
            else ""
        )
        + (_MATCH_ROUTES if can_route else "")
        + (_KEEP_RESTRAINT if "checking-restraint" in bundled else "")
        + (_design_doc_rule("Lenses list") if can_route else "")
        + (_shared_category_rule("`body.md`") if len(bundled) > 1 else "")
        + (_no_match_rule() if reviews_change and bundled.issuperset(_NO_MATCH) else "")
        + "\n"
    )


def _catalog_section(manifest: Manifest) -> str:
    """The four shape-grouped one-line lens catalogs (diff/repo/decision/
    artifact), each line's shape/exception rendered by the closure below."""

    # Repo-shaped lenses that also auto-include at diff scope (see the How to
    # pick auto-include callout) get a one-clause caveat here so the Catalog
    # doesn't read as though they never run against a single change.
    _diff_scoped_exception = {
        "auditing-documentation-health": (
            "also auto-included, diff-scoped, on a docs-only change — see How to pick"
        ),
    }

    def catalog(shape: str) -> str:
        lines = []
        for s in manifest.skills:
            if s.shape != shape:
                continue
            mark = " ◆" if s.design else ""
            exception = _diff_scoped_exception.get(s.name)
            suffix = f" ({exception})" if exception else ""
            lines.append(f"- `{s.name}`{mark} — {s.picker}{suffix}")
        return "\n".join(lines)

    return (
        "## Catalog\n\n"
        "◆ = design-capable (also works on design docs and plans).\n\n"
        "**Diff-shaped — run on a change:**\n\n"
        f"{catalog('diff')}\n\n"
        "**Repo-shaped — run on the whole repository, scheduled or on demand:**\n\n"
        f"{catalog('repo')}\n\n"
        "**Decision-shaped — run on a decision or plan (ADR, RFC, adoption, "
        "deprecation, capacity/DR design), not a diff:**\n\n"
        f"{catalog('decision')}\n\n"
        "**Artifact-shaped — run when a standardized non-source artifact is "
        "present; detect the artifact, then load and apply its rubric:**\n\n"
        f"{catalog('artifact')}\n"
    )


def _routes_table_section(r: Router) -> str:
    """The 'When reviewing… / Run' routing table itself."""
    rows = []
    for route in r.routes:
        run = ", ".join(f"`{lens}`" for lens in route.run)
        if route.note:
            run += f" — {_escape_table_cell(route.note)}"
        rows.append(f"| {_escape_table_cell(route.when)} | {run} |")
    routes_table = "\n".join(rows)
    return f"## Routes\n\n| When reviewing… | Run |\n|---|---|\n{routes_table}\n\n"


def build_router_md(manifest: Manifest) -> str:
    """The composition layer: routes a 'what am I reviewing' situation to the
    recommended range of lenses worth running, plus a one-line catalog of every
    lens. Built entirely from the manifest — provenance carries no research
    sections, so regeneration is triggered by manifest edits, not docs drift."""
    r = manifest.router
    assert r is not None, "callers guard on manifest.router is not None"
    # Derived, not hardcoded: the whole-repo audit route's count moved 8 -> 9 -> 10
    # as audits landed, and each bump previously had to be remembered by hand in
    # this prose. Counting the manifest keeps the sentence true by construction
    # the next time a repo-shaped lens is added.
    n_repo_audits = sum(1 for s in manifest.skills if s.shape == "repo")
    front = {
        "name": r.name,
        "description": r.description,
        "provenance": {"taxonomy_version": manifest.taxonomy_version, "built_from": []},
    }
    fm = yaml.safe_dump(
        front, sort_keys=False, default_flow_style=False, allow_unicode=True
    ).strip()
    body = (
        f"# {r.name}\n\n"
        "## When to use\n\n"
        f"{r.body or r.description}\n\n"
        + _how_to_pick_section(manifest, n_repo_audits)
        + modes_section(manifest)
        + _routes_table_section(r)
        + _catalog_section(manifest)
    )
    return f"---\n{fm}\n---\n\n{body}" + _gen_trailer()


def generate_router(manifest: Manifest, skills_root: str = "skills") -> Path:
    assert manifest.router is not None, "callers guard on manifest.router is not None"
    return _generate_composition(
        manifest, manifest.router.name, skills_root, build_router_md
    )
