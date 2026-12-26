# SPDX-License-Identifier: MIT
# tooling/generate_synthesizer.py
"""Renders the synthesizer skill: the back half of composition, merging the
findings of the lenses the router picked into one deduplicated, ranked report
with a single verdict."""

from __future__ import annotations

from pathlib import Path

import yaml

from tooling.generate_common import (
    _escape_table_cell,
    _gen_trailer,
    _generate_composition,
)
from tooling.manifest import Manifest, Synthesizer


def mode_floor_policy(manifest: Manifest) -> str:
    """The synthesizer's per-mode severity-floor policy. Empty when no modes.
    `escalating` keeps today's round-based floor; any other value pins the floor
    at that severity level. A below-floor finding is dropped from the ranked,
    verdict-setting sections, not from the report altogether — it still
    surfaces in the Output format's Non-blocking (advisory) list (#370: the
    prior wording here ("omitted from the verdict" / "nothing below") said
    the opposite of what templates/REVIEW.md promises and
    commands/atlas-review-pr.md actually implements)."""
    if not manifest.modes:
        return ""
    lines = [
        "## Severity floor by mode",
        "",
        (
            "The merged report's severity floor depends on the active depth mode. "
            "Below the floor, a finding is dropped from the ranked, verdict-setting "
            "sections — not from the report: it still surfaces in the Non-blocking "
            "(advisory) list (see Output format below)."
        ),
        "",
        "| Mode | Floor | Effect |",
        "|---|---|---|",
    ]
    for mode in manifest.modes:
        floor = _escape_table_cell(mode.floor)
        if mode.floor == "escalating":
            effect = "round-based escalation — later re-review rounds raise the floor"
        else:
            effect = (
                f"pinned at {floor} — ranked sections report everything down to "
                f"{floor}; below that, the advisory list only"
            )
        lines.append(f"| **{mode.name}** | {floor} | {effect} |")
    return (
        "\n".join(lines).rstrip() + "\n\n"
    )  # block ends with a blank line; "" when no modes


def _when_to_use_and_fanout_section(sy: Synthesizer, router_name: str) -> str:
    """Header, "When to use", and "Fan-out model" — the synthesizer's role
    relative to the router and how fan-out can be mechanized or spread across
    repos."""
    return (
        f"# {sy.name}\n\n"
        "## When to use\n\n"
        f"{sy.description}\n\n"
        f"**Shape: composition.** Runs after `{router_name}` has picked the "
        "lenses and you have each lens's findings in hand; it produces the "
        "single review a human or agent actually reads. It adds no new "
        "findings of its own about the reviewed change — it only merges "
        "lens findings — though it does apply its own reviewer-discipline "
        "guards (below) to how that merge and the surrounding claims are "
        "made.\n\n"
        "## Fan-out model\n\n"
        "Fan-out is **advisory by default**: you run each lens the router named, "
        "collect its findings, then apply the steps below to merge them. The "
        "finding shape is fixed (see *Finding contract*) so a harness that can "
        "invoke lenses in parallel may **mechanize** the same merge — the dedupe "
        "and ranking rules are deterministic. Automated or by hand, the output "
        "is identical. The same fixed finding shape also lets an orchestrator "
        "fan out across **many repositories** — one agent per repo emitting "
        "findings in this contract — and aggregate them centrally (see the "
        "multi-repo runbook under *Going deeper*).\n\n"
    )


def _how_to_synthesize_section(severity: str, top: str, lens_file: str) -> str:
    """The 7-step synthesis procedure: collect, dedupe, reconcile, rank,
    verdict, coverage & limitations, process notes."""
    return (
        "## How to synthesize\n\n"
        "1. **Collect** — gather every lens's findings, tagging each with the "
        "lens that raised it. Fold in findings from any **companion reviewer** "
        "run alongside the atlas lenses — the built-in code-review skill, a "
        "framework review (e.g. BMAD), linter or scanner output, or human notes "
        "— tagging each with its source so the merge is non-exclusive rather than "
        'atlas-only. A source that reported "No findings" contributes nothing; '
        "do not pad the report on its behalf.\n"
        "2. **Dedupe** — two findings at the **same location with the same root "
        "cause** are one finding. Keep the most specific wording and attribute "
        "it to the category's **primary owner** (named in each lens's *Shared "
        "categories* note); list the other lens only if it adds a distinct "
        "angle. Never report a shared finding twice.\n"
        "3. **Reconcile** — when two lenses pull opposite ways, do not silently "
        "drop one. Surface the tension and apply the default below, noting the "
        "trade-off so the author can override with evidence.\n"
        f"4. **Rank** — order by severity ({severity}). A {top}-level finding "
        "floats to the top no matter which lens raised it; correctness, "
        "security, and data-loss findings outrank style and nits.\n"
        "5. **Verdict** — one line at the top: **block**, **approve with "
        f"changes**, or **approve**. A single {top} is enough to block; only "
        "nits left means approve. **Valence governs the verdict, not route.** A "
        "`defect` sets the verdict per its severity *even when its remediation "
        "decision is routed elsewhere* — a GPL-incompatible dependency is a "
        'blocking defect **and** a `route: legal` escalation, not an "approve" '
        "that quietly defers to legal. Route only changes *who decides the fix*, "
        "never whether the diff has a problem. Only `improvement` nits and "
        "**non-defect** routed findings (a product, design, or leadership "
        "judgment call with no defect behind it) are surfaced and escalated "
        "without setting the engineering verdict. Likewise a `pre-existing` defect "
        "noticed in touched code is surfaced and routed to the implementer "
        "*without* setting this PR's verdict — the diff did not introduce it. "
        "Same for a floor-tier finding the repo's `.code-quality-atlas/"
        "preferences.md` has `acknowledge`d (Q13): it still appears in the "
        "report, tagged `acknowledged deviation: <reason>`, but the "
        "acknowledgement alone does not drive the verdict to block — the team "
        "recorded and accepted it. A `suppress`ed preference-tier finding never "
        "reaches this report at all; only `acknowledge` (floor-tier) leaves a "
        "visible trace. A finding raised only by "
        "`checking-linked-issue-requirements` is optional in the same way: "
        "unless the base side's `REVIEW.md` says `review_issue_requirements: "
        "required`, it appears under its severity tagged `optional: not counted "
        "toward the verdict`, and the other findings set the verdict. One that "
        "another lens raised too counts as usual. A verdict that rests on a **falsifiable claim the review "
        "could not itself execute** (see *Reviewer discipline*: provisional "
        "claims) is never a plain **approve** — at most **approve with "
        "changes**, the change being the named verification. "
        "This holds even when every lens reported nothing: the provisional "
        "item is a verification the change still owes, not an invented "
        "finding. If every lens found nothing **and** no load-bearing claim "
        'is left unverified, the whole report is "No '
        'findings" — do not '
        "manufacture a harsher verdict than the findings justify.\n"
        "6. **State coverage & limitations** — close the report with what the "
        f"review did *not* establish: which lenses **actually had their `{lens_file}` "
        'opened this round** (that is what "ran" means here — not merely '
        "selected, see *Reviewer discipline* below), which were selected but "
        "never opened, and which the router did not select at all; anything that "
        "could not be verified from the diff alone (needs runtime behavior, "
        "production data, or repo-wide context); and any finding asserted "
        "without direct evidence. A confident verdict silent on "
        "its own blind spots manufactures false assurance — itself a defect of "
        "the review. Name the gaps so the reader knows the review's edges. Keep it "
        "to a few lines; if coverage was complete and nothing was unverifiable, "
        "say so in one line rather than padding. This block is **always present**, "
        'including on a "No findings" report.\n'
        "7. **Note the process** — close with 0-3 one-line observations on the "
        "*review process itself*, never on the reviewed code: a lens that "
        "should have run per the router's own criteria but didn't, a finding two "
        "lenses disagreed on with no entry in the tensions table below, or "
        "output that broke the finding contract. This is the suite's own "
        "self-improvement signal — every lens carries a one-line prompt to "
        "report a misfire here instead of inventing its own feedback format. "
        'When the process worked, write exactly "Process: clean" and stop — '
        "the same anti-invention discipline the lenses apply to findings, "
        "never a note manufactured to fill the section.\n\n"
    )


def _tensions_section(tension_rows: str) -> str:
    """The known-tensions table and the default for one not in it."""
    return (
        "## Reconciling lens tensions\n\n"
        "When the change trips one of these known opposing pairs, apply the "
        "default and state the trade-off:\n\n"
        "| Tension | About | Default resolution |\n"
        "|---|---|---|\n"
        f"{tension_rows}\n\n"
        "For a tension not in this table, prefer the **safer and simpler** "
        "option, and say what evidence would change the call.\n\n"
    )


def _finding_contract_section() -> str:
    """The normalized per-finding shape merging is built on, plus the three
    axes (surfacing/routing, valence, attribution) that govern what the merged
    report does with each finding. Static: no manifest input."""
    return (
        "## Finding contract\n\n"
        "Normalize every lens finding to this shape before merging — it is what "
        "makes dedupe and ranking mechanical:\n\n"
        "- **location** — a `file:line`/range; a bare file path with no line "
        "when a finding describes the whole file rather than one line (e.g. a "
        "repo-audit finding with no single anchor); a design-time "
        "`boundary:<from>→<to>` / `component:<name>` reference when a finding "
        "lives at an architecture boundary rather than a code line; or exactly "
        "`pull_request.body` when the finding is about the pull request's own "
        "description — a stale CI or stack line, a claim the code contradicts "
        "(the dedupe key, "
        "with root cause — two findings at the same location and root cause merge "
        "regardless of which lens raised them)\n"
        "- **evidence** — the verbatim source line(s) the finding rests on, quoted "
        "exactly as they currently read in the file (the quote-the-line gate: see "
        "*Reviewer discipline*). Required whenever `location` is a `file:line`/"
        "range, and required for a `pull_request.body` finding too — quoted "
        "exactly as the description reads; every quote is checked. A "
        "bare-file-path location (no single line to quote) or a "
        "design-time `boundary:`/`component:` finding is exempt.\n"
        "- **severity** — one of the levels above\n"
        "- **valence** — `defect` (something is wrong) or `improvement` (a correct "
        "thing could be better). Defects are the default and drive the verdict; "
        "improvements are opt-in, `nit`-severity, and `route: implementer`.\n"
        "- **route** — who decides: `eng` (the default — engineering owns it), "
        "`implementer` (the change's author applies/defers/ignores), or "
        "`product` / `design` / `legal` / `leadership` when the decision authority "
        "sits outside engineering.\n"
        "- **attribution** — `introduced` (the default — this change caused it) or "
        "`pre-existing` (a real defect already present in the code this PR "
        "touches). A `pre-existing` finding is surfaced for the author's awareness, "
        "`route: implementer`, and does **not** set this PR's verdict — the diff "
        "did not introduce it; keep it scoped to touched code, opt-in, and "
        "default-quiet.\n"
        "- **siblings** — other locations carrying the same defect *shape*, "
        "found by the shape sweep (see *Reviewer discipline*), with the pattern "
        "searched and the scope it covered; omitted when the defect has no "
        'reusable shape, and stated as "none found in <scope>" when the sweep '
        "ran and came back empty.\n"
        "- **lens** — which lens raised it (the primary owner after dedupe)\n"
        "- **finding** — what is wrong, concretely\n"
        "- **fix** — the suggested change, or the evidence needed to decide\n"
        "- **confidence** — optional, a number from 0 (least) to 1 (most): how "
        "confident the lens is in this finding. Give an honest value when you "
        "have one; it is never guessed when you don't. It never changes the "
        "verdict, a severity floor, routing, or what gets posted — it is "
        "recorded alongside the finding for later precision/recall scoring, "
        "nothing more.\n\n"
        "### Surfacing, routing, and valence\n\n"
        "Two axes sit alongside severity and govern what the merged report does "
        "with each finding:\n\n"
        "- **Detect-and-route (surfacing ≠ deciding).** A holistic review surfaces "
        "every reviewable finding with its evidence and routes the *decision* to "
        "the right owner via `route:`. It never silently drops a finding because "
        "\"that's not engineering's call,\" and never adjudicates a call that is "
        "not engineering's — legal exposure, a product trade-off, a leadership "
        "priority are surfaced under their route and escalated, not decided here. "
        "Routing names *who decides the remediation*; it never downgrades a "
        "finding's severity or valence. A finding that is both a `defect` and "
        "routed (a GPL dependency: `valence: defect, route: legal`) keeps its "
        "verdict weight in its severity section **and** carries the route tag for "
        "escalation. The only thing that stays out is a concern with no artifact "
        "at review time (market sizing, pricing, org politics); it re-enters once "
        "written into a decision record.\n"
        "- **Valence + anti-churn.** `defect` findings carry the strict "
        "anti-false-positive bar and set the verdict. `improvement` findings are "
        "admissible only when the team has opted up — the default is defect-only — "
        "and only as `nit`-severity, `route: implementer` suggestions the author "
        "may apply, defer, or ignore. Every improvement must clear a "
        "non-configurable **anti-churn floor**: it must genuinely improve (never a "
        "merely equivalent alternative) and must converge — no oscillation (A→B "
        "then B→A) and no lateral re-ordering once a dimension is as good as it can "
        "confidently be made. A team can turn improvement verbosity up; it cannot "
        "configure the suite to churn.\n"
        "- **Attribution (Boy-Scout, scoped).** A genuine defect this change did "
        "not introduce, but that sits in the code the PR *touches*, is surfaceable "
        "— tagged `pre-existing — not introduced by this change`. Like an "
        "improvement it is opt-in and default-quiet, `route: implementer`, and "
        "non-blocking: it never sets the verdict, because the diff did not cause "
        "it. Keep it scoped to touched code (a repo-wide sweep is the audits' job, "
        "not a diff review) and never let it expand the PR's scope; it only "
        "informs the author's fix-now / file-a-ticket / ignore call. This is the "
        "attribution axis — reviewable is not the same as introduced-here, just as "
        "it is not the same as who-decides (route) or defect-vs-improvement "
        "(valence). The one reach past touched code is the **shape sweep**: a "
        "targeted search for the exact construct behind a confirmed defect, "
        "not an open-ended audit. Its hits are listed as that finding's "
        "`siblings`, never as separate findings.\n\n"
    )


def _output_format_section(sy: Synthesizer, lens_file: str) -> str:
    """The literal report template plus the rules for omitting empty sections
    and what Non-blocking (advisory) is and isn't for."""
    return (
        "## Output format\n\n"
        "```text\n"
        "Verdict: <block | approve with changes | approve> — <one-line reason>\n\n"
        f"{sy.severity_order[0]}\n"
        "- <location> (`<evidence>`) — <finding> (<lens>). <fix>\n\n"
        f"{sy.severity_order[min(1, len(sy.severity_order) - 1)]}\n"
        "- <location> (`<evidence>`) — <finding> (<lens>) [route: legal]. <fix> "
        "— escalate the decision to <owner>\n\n"
        "Routed — non-defect decisions outside engineering\n"
        "- <location> (`<evidence>`) — <finding> (<lens>) "
        "[route: product|design|legal|leadership]."
        " <what must be decided, and by whom>\n\n"
        "Improvements — opt-in, optional\n"
        "- <location> (`<evidence>`) — <suggestion> (<lens>) [improvement, "
        "route: implementer]. <apply | defer | ignore>\n\n"
        "Pre-existing — noticed in touched code, not introduced here\n"
        "- <location> (`<evidence>`) — <defect> (<lens>) [pre-existing, "
        "route: implementer]. <fix now | file a ticket | ignore>\n\n"
        "Non-blocking (advisory) — below the floor, not actionable\n"
        "- <severity> · <location> — <one-clause description> (<lens>)\n\n"
        "Tensions\n"
        "- <lens> ↔ <lens>: <how it was resolved here>\n\n"
        "Coverage & limitations\n"
        f"- Lenses run ({lens_file} opened): <names>. Selected but not opened: "
        '<names, or "none">. Not selected: <names, or "none">.\n'
        "- Not verifiable from this diff: <what needs runtime, data, or repo-wide "
        'context to confirm, or "nothing">.\n\n'
        "Process notes\n"
        '- <one-line process observation>, or exactly "Process: clean" if none.\n'
        "```\n\n"
        "Omit any **findings** section with nothing in it — including **Routed**, "
        "**Improvements**, **Pre-existing** (the last two are absent entirely "
        "unless the team opted into improvement-valence / Boy-Scout surfacing), "
        "and **Non-blocking (advisory)**. **Coverage & limitations** and "
        "**Process notes** are the exceptions: both are always present, even on "
        'a "No findings" report. Keep each finding to one or two lines; the '
        "detail lives in the originating lens's output, not restated here. Every "
        "ranked finding's parenthesized `<evidence>` is the verbatim line quoted "
        "from *location* per the finding contract, except a bare-file-path or "
        "design-time `boundary:`/`component:` finding with no single line to "
        "quote. A finding with `siblings` appends them on the same line — `same "
        "shape also at <location>, <location> (searched <pattern> over "
        "<scope>)` — rather than splitting into separate findings; a sweep "
        "that ran and found nothing appends `shape searched (<pattern> over "
        "<scope>), none found` instead. The "
        "compressed Non-blocking (advisory) list omits evidence, staying a "
        "one-clause summary.\n\n"
        "**Non-blocking (advisory) is not a dumping ground for every below-floor "
        "observation** — it is specifically the findings a floor (mode or round) "
        "dropped from the ranked sections above; a mode with no floor "
        "configured (`manifest.modes` empty) never populates it. List each as "
        "*severity · location · one clause* — never restate a finding already "
        "ranked above at its full detail. This section is informational only: "
        "it never sets the verdict, is never posted as an inline review "
        "thread, and the implementer may apply, defer, or ignore each item "
        "freely.\n\n"
    )


def _reviewer_discipline_section(lens_file: str, lens_list: str) -> str:
    """The anti-inflation guards: standing disputes, the quote-the-line gate,
    provisional (unexecuted) claims, the shape sweep, and attributing a finding only to a lens
    whose own file was actually opened. No manifest input."""
    return (
        "## Reviewer discipline\n\n"
        "Synthesis must not inflate. Do not raise a finding no lens reported, do "
        'not upgrade a severity to seem thorough, and do not turn "No findings" '
        "into a verdict with changes. The merged report is exactly the union of "
        "real lens findings, deduplicated and ordered — nothing added. The one "
        "exception is a provisional item (below): an unverified load-bearing "
        "claim still caps the verdict at **approve with changes** when every "
        "lens reported nothing, because it is a verification the change owes, "
        "not a finding the synthesis invented.\n\n"
        "**Check standing disputes before affirming a claim.** Before "
        "**affirming** any claim you did not independently re-derive — your own "
        "earlier reasoning, a lens's conclusion, or a statement under review — "
        "scan for a standing dispute of that exact claim across **every surface "
        "a prior reviewer could have used to raise one**: top-level (issue-style) "
        "comments, inline comments anchored to a line, and full review "
        "submissions — including one posted as only a summary with no inline "
        "comments of its own, which produces no comment thread and is the easiest "
        'of the three to overlook if "scan the comment threads" is read as '
        "covering it. A platform that exposes these as separate calls (e.g. "
        "GitHub's issue comments, review-thread comments, and review objects, "
        "each a distinct API surface) requires checking all of them — treating "
        "any one as a stand-in for the rest is exactly how a standing dispute "
        "goes unseen. If one exists, treat the claim as "
        "**unresolved**, not settled: say so and re-derive it, rather than "
        "repeating it as correct. A standing dispute does not make the disputing "
        "comment automatically right either — you still adjudicate, you just may "
        "not skip the adjudication. This targets a sharper failure than a lens "
        "silently missing a check: a *confident, positive affirmation* of "
        "something already on the record as disputed, which reads as more "
        "authoritative than a miss and is easy to mistake for verification.\n\n"
        "**Quote the line before asserting a code-anchored finding (the "
        "quote-the-line gate).** Before including any finding whose `location` "
        "is a `file:line`/range, read that location's current content and copy "
        "the verbatim line(s) into its `evidence` field — not a remembered, "
        "inferred, or paraphrased version. A finding you cannot back with an "
        "exact quote from the file as it stands right now does not get asserted "
        "at that confidence: drop it, or if the underlying concern is still "
        "real, say what needs to be re-verified rather than presenting an "
        "unconfirmed location as settled. This is the same contact-with-the-"
        "real-code discipline the standing-disputes check above applies to "
        "claims, applied here as a schema requirement rather than a judgment "
        "call. A bare-file-path location or a design-time `boundary:`/"
        "`component:` finding is exempt — there is no one line to quote — "
        "while a `pull_request.body` finding quotes the description itself, "
        "the same gate against the text the controller held. A "
        'finding about code the diff *removes* is the one case where "current '
        "content\" is the wrong side to read: quote the line from the diff's "
        'deleted side instead, and name it as such (e.g. "removed at '
        '`file:line` in this diff") rather than reading the post-change file '
        "and concluding the line is gone — the current-file rule above still "
        "governs every finding about code that survives the change.\n\n"
        "**Hold a falsifiable claim you could not execute as provisional, not "
        "affirmed.** Some claims a verdict can rest on are about behavior no "
        "static read of the diff can observe: deploy-time behavior (a migration "
        '"auto-applies, no drift"), a numeric bound holding at real scale (a '
        "concurrency cap sized by a formula, a cache bounded by a per-item byte "
        'estimate), or a tool result ("type-checks clean, 0 errors", "confirmed '
        'dead code"). When such a claim is **load-bearing** — the change is only '
        "safe if it is true — and this review did not itself run, reproduce, or "
        "measure it, do not state it as fact, whether it came from the PR "
        "description, the author, a lens, or your own reasoning. Report it as "
        "**provisional pending verification**, naming exactly what would settle "
        "it (the command, measurement, or observation) and who can run it (CI "
        "on this head commit, the author, an operator with production access). "
        "Disclosing the limitation is not the same as accounting for it: a "
        '"taken from the PR\'s own stated run, not reproduced" caveat logged '
        "beside an otherwise-clean **approve** still ships the unverified claim "
        "as settled. An unverified load-bearing claim caps the verdict at "
        "**approve with changes**, with the verification as the change — and "
        "where the claim is the only thing standing between the change and a "
        "Blocker-class failure (data loss, a write path erroring in production), "
        "hold at **block** until it is verified. A reported run also verifies "
        'only what it actually covered: before accepting "0 errors" as '
        "evidence about a file, confirm that file was in the run's scope (a "
        "tool config that excludes it reports zero errors vacuously). A claim "
        "the review *did* reproduce — a check it ran itself, or a CI result "
        "visible on this exact head commit whose scope covers the code in "
        "question — is evidence, and is affirmed normally.\n\n"
        "**Sweep a confirmed defect's shape before closing it.** When a lens "
        "confirms a defect that has a nameable, reusable *shape* — a specific "
        'construct, not merely "this line is wrong" (a rate-limit record '
        "call reachable only on one branch, an auth header re-sent across a "
        "redirect, a shell pipeline without `pipefail`, a response path "
        "missing a header its siblings set) — search the repository for that "
        "same construct before reporting the finding: a targeted grep or "
        "AST-pattern query over the whole tree, not only the files the diff "
        "touches. List every other hit under the finding's `siblings`, each "
        "held to the quote-the-line gate, and state the pattern and the scope "
        "it covered, so a sweep that ran over only part of the tree reads as "
        "partial rather than complete. Siblings outside the diff are "
        "pre-existing: they are routed to the implementer (extend the fix now, "
        "or file one tracked follow-up that names every location) and do not "
        "set this change's verdict — **except** when the change says it closes "
        "that defect class (its title, description, or linked issue). Then a "
        "sibling it leaves in place makes that claim incomplete: report it as a "
        "defect in the claim, at most **approve with changes** on that basis "
        "alone (extend the fix, or narrow the claim and file the rest). A shape "
        "that cannot be searched for reliably (it depends on runtime values or "
        "cross-file data flow a text or AST query cannot see) is named under "
        "*Coverage & limitations* as not swept, never presented as swept "
        "clean.\n\n"
        "**Attribute a finding only to a lens whose bundle was actually opened "
        "this round.** Selecting a lens licenses it to run; it does not by "
        "itself produce a finding. A lens's one-line description in the "
        f"{lens_list} is specific enough to generate a fluent, "
        "plausible-sounding finding in that lens's voice without ever reading "
        f"its `{lens_file}` (issue #357) — indistinguishable, in the output, from a "
        "finding the lens actually derived from its checklist. Before including "
        f"a finding under a lens's name, confirm that lens's `{lens_file}` was read "
        "this round; if it was not, drop the finding and report that lens under "
        "*Coverage & limitations* as selected but not opened, rather than let a "
        "lens-styled fabrication stand in for it.\n\n"
    )


def _going_deeper_section(router_name: str) -> str:
    """Links out to the router and the two runbooks that give fan-out and the
    self-improvement loop their fuller context."""
    return (
        "## Going deeper\n\n"
        f"- [{router_name}](../{router_name}/SKILL.md) — the front half: picks "
        "which lenses to run before you synthesize their output.\n"
        "- [multi-repo audit runbook](https://github.com/brandondees/code-quality-atlas/blob/main/docs/runbooks/multi-repo-audit.md) — "
        "fan the suite out across many repositories with background agents and "
        "aggregate their findings through this contract.\n"
        "- [self-improvement loop](https://github.com/brandondees/code-quality-atlas/blob/main/docs/self-improvement-loop.md) — why "
        "Process notes exist, the opt-in feedback tiers a repo can turn on to "
        "keep them (`.code-quality-atlas/preferences.md`), and where the signal "
        "goes from there.\n"
    )


def build_synthesizer_md(manifest: Manifest, *, collapsed: bool = False) -> str:
    """The back half of composition: merges the findings of the lenses the
    router picked into one report — deduplicated, conflicts reconciled,
    severity-ranked, single verdict. Like the router, it is built entirely from
    the manifest (provenance carries no research sections), so regeneration is
    triggered by manifest edits, not docs drift. `collapsed` names the file and
    the list a lens has in that form (#1546)."""
    sy = manifest.synthesizer
    assert sy is not None, "callers guard on manifest.synthesizer is not None"
    front = {
        "name": sy.name,
        "description": sy.description,
        "provenance": {"taxonomy_version": manifest.taxonomy_version, "built_from": []},
    }
    fm = yaml.safe_dump(
        front, sort_keys=False, default_flow_style=False, allow_unicode=True
    ).strip()
    severity = " > ".join(f"**{s}**" for s in sy.severity_order)
    top, *_ = sy.severity_order
    tension_rows = "\n".join(
        f"| `{t.between[0]}` ↔ `{t.between[1]}` | {_escape_table_cell(t.about)} | "
        f"{_escape_table_cell(t.resolve)} |"
        for t in sy.tensions
    )
    router_name = manifest.router.name if manifest.router else "choosing-review-lenses"
    lens_file, lens_list = (
        ("body.md", "entrypoint's own Lenses list")
        if collapsed
        else ("SKILL.md", "router's catalog")
    )
    body = (
        _when_to_use_and_fanout_section(sy, router_name)
        + _how_to_synthesize_section(severity, top, lens_file)
        + _tensions_section(tension_rows)
        + _finding_contract_section()
        + _output_format_section(sy, lens_file)
        + mode_floor_policy(manifest)
        + _reviewer_discipline_section(lens_file, lens_list)
        + _going_deeper_section(router_name)
    )
    return f"---\n{fm}\n---\n\n{body}" + _gen_trailer()


def generate_synthesizer(manifest: Manifest, skills_root: str = "skills") -> Path:
    assert manifest.synthesizer is not None, (
        "callers guard on manifest.synthesizer is not None"
    )
    return _generate_composition(
        manifest, manifest.synthesizer.name, skills_root, build_synthesizer_md
    )
