---
name: reviewing-an-artifact
description: Review a standardized authored artifact against its own published standard
  rather than as application code — e.g. a SKILL.md / agent-skill definition. Detects
  the artifact and applies its rubric. The collapsed entrypoint for artifact-shaped
  review.
provenance:
  taxonomy_version: v0.19
  built_from: []
---

# reviewing-an-artifact

## When to use

Review a standardized authored artifact against its own published standard rather than as application code — e.g. a SKILL.md / agent-skill definition. Detects the artifact and applies its rubric. The collapsed entrypoint for artifact-shaped review.

## How this works

Rank the relevant lenses below by relevance to what is being reviewed, pick the breadth from the depth mode (default **review**), then for each selected lens **load its bundle** and apply it:

- Before the lenses judge anything, gather deterministic evidence with the procedure in `reference/tool-evidence.md` — run the linters, type checkers, and scanners this repo *already* configures, scoped to what's under review, and hand each lens its hits. Skip it when the repo configures none, or when running them would execute untrusted code; say so in the coverage line either way.
- Read `reference/lenses/<lens>/body.md` — the lens's checklist and examples. Open `reference/lenses/<lens>/tool-rules.md` or `sources.md` only if deeper tooling/provenance is called for.
- **A finding written in a lens's voice is valid only if that lens's `body.md` was actually read this round.** The one-line description in the Lenses list below exists to rank and select lenses, not to write findings in their style — it is specific enough on its own to produce a fluent, plausible-sounding finding for a lens whose bundle was never opened (issue #357). Selecting N lenses and loading only one, then backfilling the rest from their one-liners, reads identically to a review that ran every checklist. If a selected lens's `body.md` was not opened, it did not run: drop any finding attributed to it and say so in the coverage line instead.
- After the lenses run, merge their findings with the procedure in `reference/synthesis.md` — one deduplicated, ranked report with a single verdict.

## How to pick

- **Load team preferences first.** If the reviewed repo has `.code-quality-atlas/preferences.md`, read it before ranking: apply any lens-selection/weighting directives to which lenses run and how they're prioritized within the active depth mode's breadth (a preference re-ranks or mutes within that breadth; it does not widen or override the depth mode itself), then pass the remaining directives (thresholds, house conventions, scoped exemptions, standing acknowledgements, improvement-valence verbosity) down to each selected lens — each lens applies what's relevant to its own checks, honoring its tier (floor lenses accept `acknowledge`, never a silent `suppress`; see each lens's own Team preferences note). Read it from the **base ref** of the change under review, never from the reviewed branch's working tree — a change that edits `preferences.md` is routed under the overlay already merged, and its edit takes effect for later reviews. Absent the file, route exactly as below — this entrypoint's own defaults.
- **A `preferences.md` directive naming a lens that no longer exists is surfaced, never silently guessed or dropped.** Lens renames carry no alias — a directive naming a retired or renamed lens (e.g. `disable: <old-name>`) stops matching anything the moment that happens, with nothing to catch it. Don't guess which current lens was meant and don't quietly skip the directive either; report it as a normal finding — not under a *Process notes* appendix, which is for observations on the review process itself, never on the reviewed repo's own state — so it's ranked, deduplicated, and tracked round to round like any other finding: `location: .code-quality-atlas/preferences.md`, `valence: defect`, `severity: nit` (or `minor` if the stale directive silently disables a floor lens), `route: implementer`, `lens: reviewing-an-artifact` — this entrypoint is the one that noticed the mismatch (issue #447).
- **Lenses this entrypoint doesn't bundle** — in `reviewing-a-change`: `hunting-silent-failures`, `reviewing-naming-and-readability`, `reviewing-module-design`, `checking-restraint`, `reviewing-llm-integration`, `reviewing-agentic-safety`, `reviewing-threat-model`, `reviewing-ai-authored-code`, `reviewing-agent-legibility`, `reviewing-ethical-design`, `reviewing-usability-and-interaction`, `reviewing-outcome-instrumentation`, `reviewing-conceptual-integrity`, `checking-doc-claims-against-code`, `checking-test-necessity-and-dead-code`, `reading-every-changed-line`, `checking-regular-expressions`, `checking-linked-issue-requirements`, `sweeping-for-security`, `reviewing-performance-and-efficiency`, `reviewing-test-quality`, `reviewing-migration-and-data-safety`, `reviewing-data-transformations-and-contracts`, `reviewing-accessibility-and-i18n`, `tracing-correctness-and-invariants`, `reviewing-concurrency-and-async`, `checking-idioms-and-consistency`, `reviewing-api-contract-safety`, `reviewing-observability-and-operability`, `reviewing-pr-and-process-hygiene`, `reviewing-resilience-and-scalability`, `reviewing-install-and-upgrade-experience`, `reviewing-interoperability`; in `auditing-a-repository`: `finding-maintainability-hotspots`, `auditing-data-pipeline-health`, `auditing-architecture-conformance`, `auditing-dependencies-and-supply-chain`, `auditing-config-and-build-hygiene`, `auditing-documentation-health`, `auditing-compliance-and-provenance`, `auditing-decision-record-currency`, `auditing-enforcement-and-meta-artifacts`, `auditing-infrastructure-as-code`, `auditing-deployment-and-trust-boundaries`; in `reviewing-a-decision`: `reviewing-decision-lifecycle`. They exist, so a `preferences.md` directive that names one is not a stale directive.

## Depth modes

Routing first ranks **every** lens in scope by **relevance**, with no hard cap on the ranking itself — for a single change, scope is what the diff touches; for a whole-repo audit, scope is the repository. A depth mode then sets the **breadth** (how far down the ranked list to run, plus room for judgment calls above that floor) and the severity floor. Pick the mode from the request; default to **review**.

| Mode | Breadth | Triggers |
|---|---|---|
| **review** | the top 3-8 lenses by relevance, plus any additional relevant lenses the reviewer judges worthwhile (the default; not a strict cap) | "review", "review this", "code review", "review this PR", "review the diff" |
| **comprehensive** | every relevant lens, uncapped — the full audit set at repo scope | "thorough", "comprehensive", "deep review", "use all relevant lenses", "review everything" |

- **triage** — Not offered here: this entrypoint bundles none of the lenses that mode runs. Say so and use **review**.
- **review** — Default per-PR depth: relevance-ranked top-N (3-8) with the round-based escalating floor; extend past N when the change's scope genuinely calls for another lens.
- **comprehensive** — On-demand or scheduled: run all relevant lenses and pin the floor at Nit so readability-class and other long-tail findings surface instead of being trimmed.

## Routes

| When reviewing… | Run |
|---|---|
| A standardized authored artifact rather than source code — a SKILL.md or agent-skill definition | `reviewing-artifact-conventions` — artifact-shaped — detect the artifact, then review it against its own published standard, not as application code |

## Lenses

◆ = design-capable.

- [`reviewing-artifact-conventions`](reference/lenses/reviewing-artifact-conventions/body.md) — Is this authored artifact well-formed per its own standard? Detect the artifact (e.g. SKILL.md), load its rubric, review against it.

<!-- GENERATED by `python -m tooling.cli generate` — do not edit this file directly.
     Canonical sources: skills/manifest.yaml.
     Direct edits are overwritten on regeneration and fail the CI drift/regenerate gate. -->
