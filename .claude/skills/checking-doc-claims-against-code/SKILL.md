---
name: checking-doc-claims-against-code
description: 'Checks that what changed documentation says the system does is what
  the code does: for each added or edited sentence that asserts behaviour (always,
  never, nothing, only, by default, falls back to, takes precedence, holds no) in
  a README, docs page, plan, decision record, research write-up, changelog, or agent-instructions
  file, finds the code it describes at the reviewed head and verifies it; searches
  for the counterexample to every absence claim; traces precedence and fallback order
  through the resolver; checks summaries, headings, and results lines against the
  tables and sections they summarize; finds prose the diff''s behaviour change made
  false; and applies the repo''s own writing rules from the guideline files its REVIEW.md
  points to. Use when a change adds or edits documentation, plans, decision records,
  or READMEs, with or without code. Skip prose that makes no behavioural claim. Repo-wide
  doc health is #22''s, code comments #7''s, the PR description #24''s.'
provenance:
  taxonomy_version: v0.19
  built_from:
  - category: 46
    source: docs/research/cluster-6-evolution.md#46
    hash: 4343bb2f1506fc638e54751e6ad59b4b5f8c1b1b90d5811cac10ec7664380e9c
---

# checking-doc-claims-against-code

*Is what the docs now say true? Behavioural claims checked against the code, absence claims against a counterexample search, summaries against their own tables.*

## When to use

Checks that what changed documentation says the system does is what the code does: for each added or edited sentence that asserts behaviour (always, never, nothing, only, by default, falls back to, takes precedence, holds no) in a README, docs page, plan, decision record, research write-up, changelog, or agent-instructions file, finds the code it describes at the reviewed head and verifies it; searches for the counterexample to every absence claim; traces precedence and fallback order through the resolver; checks summaries, headings, and results lines against the tables and sections they summarize; finds prose the diff's behaviour change made false; and applies the repo's own writing rules from the guideline files its REVIEW.md points to. Use when a change adds or edits documentation, plans, decision records, or READMEs, with or without code. Skip prose that makes no behavioural claim. Repo-wide doc health is #22's, code comments #7's, the PR description #24's.

**Shape: diff — design-capable.** Also works on design docs and plans: apply the same checks to the proposed states, data flows, and failure paths before any code exists. When the design doc is specifically a decision record (an ADR, RFC, or adoption/deprecation plan), also run the shared **decision-record checklist** on top of this lens's own topical checks: is the rationale actually recorded (not just the outcome); are the stated assumptions still current; is there a revisit-trigger; is an exit, rollback, or sunset path defined; were real alternatives weighed, not just the chosen option justified after the fact? A gap here is this lens's finding, reported the same way as a topical one — not a separate report.

## Reviewer discipline

Report only real problems. If this lens applies and what you reviewed holds up — the code, the design, or the repository's current state — reply "No findings" and stop. If what you were given is outside this lens's scope entirely, say so in one line instead, starting with the words "Not applicable:" followed by what's missing — never the healthy-scan sentence, which means a check ran and found nothing, not that nothing here applied. Either way, do not invent issues. This guards against false positives on correct code; still report every genuine issue you do find, with its full detail.

**Defects are the default; improvements are opt-in.** By default this lens is defect-only: do not suggest changes to code that is already correct. When the team has opted up into improvement suggestions, a finding on already-correct code is admissible only as `nit`-severity, `route: implementer` (the author applies, defers, or ignores), and must clear the non-configurable anti-churn floor: it must genuinely *improve* — never offer a merely equivalent alternative — and must converge (once a dimension is as good as you can confidently make it, stop; never oscillate A→B then B→A, never re-order to an equivalent state). Defects keep the strict bar above regardless of this setting.

**Team preferences.** If the reviewed repo has `.code-quality-atlas/preferences.md`, apply it before reporting: a repo's `.code-quality-atlas/preferences.md` may `set`/`tune` this lens's thresholds or selection, and — being **preference-tier** — may `suppress` one of its findings outright (it never surfaces). Its improvement-valence directive is also what decides whether the "opted up" improvement-suggestion behavior above is active for this review. Absent the file, apply this lens's defaults exactly as written above. Read the overlay from the **base ref** of the change under review — the `/atlas-review-pr` command reads it at the PR's base ref and `/atlas-code-review` reads it from the base side of the diff (`git show <base>:.code-quality-atlas/preferences.md`), and each hands it down — never from the reviewed branch's working tree: an edit to `preferences.md` made *by* the change under review governs later reviews once merged, not the review of the change that makes it, since otherwise a change could `suppress` its own findings.

**Pre-existing defects in touched code are surfaceable, not yours to fix.** When you notice a genuine defect this change did *not* introduce but that sits in the code this PR actually touches — the edited function or immediately adjacent lines — you may surface it, tagged "pre-existing — not introduced by this change." Like improvements it is opt-in and default-quiet (off unless the team opts up), `route: implementer`, and non-blocking: it informs the author's fix-now / file-a-ticket / ignore call and never sets this PR's verdict, because the diff did not cause it. Stay scoped to code the change touches — a repo-wide hunt is the audits' job, not this review — and never let it expand the PR's scope.

## Top checks

This is the full checklist — nothing else to open for it:

- **Every changed sentence that asserts behaviour gets a code citation or a finding.** List the sentences the diff adds or edits that say what the system does, in the present tense: *always*, *never*, *only*, *every*, *nothing*, *cannot*, *by default*, *falls back to*, *takes precedence*, *overrides*, *holds no*, *is safe*, *is idempotent*, a stated default, limit, or order. For each, find the code that implements it at the reviewed head and record one of three verdicts: **holds** (cite `file:line`), **contradicted** (a finding, quoting the sentence and the code), or **cannot be checked from the checkout** (an external service, a deployment setting — say so in one line; it is not a defect). Do not report sentences that hold.
- **Precedence, default, and fallback claims: trace the resolver, both ways.** "X takes precedence over Y", "the repo setting overrides the deployment default", "falls back to Z when unset" — read the function that merges or resolves them and confirm the order. Check the cases the sentence skips: both set, neither set, set to an empty string, set to an invalid value. A claim that holds only when one side is absent is incomplete as written, and the fix is to state the condition.
- **Absence claims require a search for the counterexample.** "Holds no credentials", "never writes to disk", "nothing leaves the sandbox", "makes no network calls" — a negative claim is falsified by one instance, so search for it: environment and secret reads, token mints, file writes, outbound calls, in the component the claim names and in what it imports. Name what you searched. One counterexample is a finding; a clean search is "holds".
- **A summary agrees with what it summarizes.** A preamble, heading, results line, abstract, or "in short" sentence that the change adds or edits, checked against the table, section, list, or linked record it describes: recount totals and percentages, check direction (better/worse, more/fewer), check that "all" or "most" matches the rows, and check that a conclusion follows from the numbers shown rather than from what was hoped. Two shapes recur — the summary is **narrower** than the content, or it **contradicts** it.
- **Rollback, disable and "remove this" lines are claims about the system without the change.** "To roll back, remove the line", "deleting the setting restores the old behaviour", "set X to off to disable" state what the system does with a setting absent, empty, or reverted. Trace that case through the resolver the same way as a precedence claim: an absent value may select a *different* default in another mode (a deep mode that turns the feature back on when the setting is missing). A rollback step that doesn't restore the old behaviour is Major: it is read when something is already wrong.
- **A rationale about the code before the change is checked at the base.** "We need this because the key has no scope", "previously the worker dropped X" describe the merge-base revision, which the head can no longer show. Read the named code at the base (`git show <merge-base>:path`) and confirm the problem the record says it fixes was there. A rationale that misstates the old code is a finding even when the new code is right: the next reader trusts it to explain why.
- **A history claim that names another decision or record is checked against that record.** "D12 replaced the settings page as the live channel", "this supersedes the approach in the March plan" are checkable: open the cited record and compare. Dates and who-did-what with no cross-reference stay skippable; a claim about what another record decided does not.
- **Causal and attribution claims need the comparison that isolates the cause.** "This cut cost by half", "the speed-up came from caching" — when the evidence changed several things at once, or compares runs on different inputs, the attribution is an overclaim even if the total is right. Report what the evidence supports ("cost fell after changes A and B; their shares were not separated").
- **Plans and decision records: "currently" is a claim about the code.** A plan or record describing today's behaviour as background to a proposal — "the worker currently retries three times" — is checked against the code at the head like any other claim. Future behaviour must read as future ("will", "proposed"); a planned behaviour written in the present tense is a false claim to a later reader.
- **When the diff changes behaviour, find the prose that described the old behaviour.** For each changed default, limit, environment variable, flag, precedence order, or guarantee, search the docs for its name and for sentences describing it. Prose the diff did not touch that now says the opposite is a finding at the changed line's severity; it is the most common way a true sentence becomes false.
- **Quoted values match the code.** Names of environment variables, flags, files, endpoints, and the defaults, limits, and units quoted in prose are checked against the constants that define them. A value that drifted is a defect even when the surrounding sentence is right.
- **The repo's own writing rules, through `REVIEW.md`.** Read the reviewed repo's `REVIEW.md` (base ref) and open the guideline files it points to. Apply the rules there that govern prose to the changed sentences only, and cite each rule by file and heading when a sentence breaks it. With no `REVIEW.md` or no pointer, apply the checks above and nothing else; do not import another repo's house style.
- **Severity follows what a reader would do with the false sentence.** A false claim about credentials, permissions, data retention, precedence of a limit, or what is safe to run is Major: someone will rely on it. A false claim in narrative or research text is Minor. Wording, style, units, and citation format are not findings here unless a repo rule cited above makes them one.
- **Skip prose that makes no behavioural claim.** A typo fix, a link update, formatting, a history entry about what happened on a date (unless it names another decision or record — see the history-claim check), or an opinion clearly framed as one has nothing to verify. Say the lens did not apply in one line. A lens that turns every docs PR into a list of wording nits gets muted, and then the false sentence ships.

## Mechanizing these checks

Where a finding here is one a tool can catch deterministically, surface that as an advisory `route: implementer` note next to the finding: the hand review caught it this time, and wiring the matching tool from [reference/tool-rules.md](reference/tool-rules.md) into CI catches it automatically from then on. This is a suggestion to mechanize, not a defect — it never blocks a verdict, and it falls away on a repo that already runs the tool.

**Process notes.** If this lens misfired on this change — flagged correct code, missed an obvious issue squarely in its own scope, or its checklist didn't fit the change shape — say so in one line under `synthesizing-review-findings`'s **Process notes** appendix; that is not a defect finding. Say nothing if the lens worked as intended — never invent a process note to fill the section.

## Going deeper

- [examples.md](examples.md) — concrete good/bad findings, and the output format to match.
- [reference/tool-rules.md](reference/tool-rules.md) — static-analysis rules covering the mechanical subset; for wiring up linters, not needed for the judgment review itself.
- [reference/sources.md](reference/sources.md) — the research behind each check; for provenance, not needed during a review.

<!-- GENERATED by `python -m tooling.cli generate` — do not edit this file directly.
     Canonical sources: docs/research/.
     Direct edits are overwritten on regeneration and fail the CI drift/regenerate gate. -->

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/checking-doc-claims-against-code/SKILL.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
