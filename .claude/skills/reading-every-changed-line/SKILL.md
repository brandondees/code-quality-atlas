---
name: reading-every-changed-line
description: 'Reads every changed hunk at the head revision with its surrounding function,
  with no category checklist, asking whether anything disagrees with its own name,
  comment or description, the rest of the change, or its sibling code: a value set
  under one name and read under another, a type that misses a returned case, a sibling
  that already guards where this one does not, a flag that is always true, tests and
  docs lines that do not match the code, copy-paste slips. Each suspicion is confirmed
  with a read or a grep. Use on any code change, as the first read; the category lenses
  own the depth (#1 traces invariants, #2-#4 their checklists, #46 prose claims, #47/#17
  tests).'
provenance:
  taxonomy_version: v0.17
  built_from:
  - category: 48
    source: docs/research/cluster-1-correctness.md#48
    hash: cdd9ff54b5289ad6c5d6a9f78485538674cb0846ea79d2303de37f67adf0a9b1
---

# reading-every-changed-line

*What would a careful reader notice? A mismatch with its own name or description, with the rest of the change, or with a guarding sibling.*

## When to use

Reads every changed hunk at the head revision with its surrounding function, with no category checklist, asking whether anything disagrees with its own name, comment or description, the rest of the change, or its sibling code: a value set under one name and read under another, a type that misses a returned case, a sibling that already guards where this one does not, a flag that is always true, tests and docs lines that do not match the code, copy-paste slips. Each suspicion is confirmed with a read or a grep. Use on any code change, as the first read; the category lenses own the depth (#1 traces invariants, #2-#4 their checklists, #46 prose claims, #47/#17 tests).

**Shape: diff.** Written for concrete code; not meant for design docs or plans.

## Reviewer discipline

Report only real problems. If this lens applies and what you reviewed holds up — the code, the design, or the repository's current state — reply "No findings" and stop. If what you were given is outside this lens's scope entirely, say so in one line instead, starting with the words "Not applicable:" followed by what's missing — never the healthy-scan sentence, which means a check ran and found nothing, not that nothing here applied. Either way, do not invent issues. This guards against false positives on correct code; still report every genuine issue you do find, with its full detail.

**Defects are the default; improvements are opt-in.** By default this lens is defect-only: do not suggest changes to code that is already correct. When the team has opted up into improvement suggestions, a finding on already-correct code is admissible only as `nit`-severity, `route: implementer` (the author applies, defers, or ignores), and must clear the non-configurable anti-churn floor: it must genuinely *improve* — never offer a merely equivalent alternative — and must converge (once a dimension is as good as you can confidently make it, stop; never oscillate A→B then B→A, never re-order to an equivalent state). Defects keep the strict bar above regardless of this setting.

**Team preferences.** If the reviewed repo has `.code-quality-atlas/preferences.md`, apply it before reporting: a repo's `.code-quality-atlas/preferences.md` may `set`/`tune` this lens's thresholds or selection, and — being **preference-tier** — may `suppress` one of its findings outright (it never surfaces). Its improvement-valence directive is also what decides whether the "opted up" improvement-suggestion behavior above is active for this review. Absent the file, apply this lens's defaults exactly as written above. Read the overlay from the **base ref** of the change under review — the `/atlas-review-pr` command reads it at the PR's base ref and `/atlas-code-review` reads it from the base side of the diff (`git show <base>:.code-quality-atlas/preferences.md`), and each hands it down — never from the reviewed branch's working tree: an edit to `preferences.md` made *by* the change under review governs later reviews once merged, not the review of the change that makes it, since otherwise a change could `suppress` its own findings.

**Pre-existing defects in touched code are surfaceable, not yours to fix.** When you notice a genuine defect this change did *not* introduce but that sits in the code this PR actually touches — the edited function or immediately adjacent lines — you may surface it, tagged "pre-existing — not introduced by this change." Like improvements it is opt-in and default-quiet (off unless the team opts up), `route: implementer`, and non-blocking: it informs the author's fix-now / file-a-ticket / ignore call and never sets this PR's verdict, because the diff did not cause it. Stay scoped to code the change touches — a repo-wide hunt is the audits' job, not this review — and never let it expand the PR's scope.

## Top checks

This is the full checklist — nothing else to open for it:

- **Does the hunk do what its name, docstring, comment, commit message, or PR description says?** Read the description's claims and check each against the code at the head revision.
- **Does the hunk agree with the rest of the change?** Two copies of the same logic that have drifted apart; a value set in one place and read under another name; a type annotation that misses a case the code returns (None, an error, an empty list); a renamed thing still used under its old name; an opening tag or bracket with a mismatched close.
- **Does the hunk agree with the rest of its file?** A sibling function in the same file that already guards, limits, escapes, closes, or logs where this one does not. Name the sibling.
- **Is every new branch reachable and every error path handled?** A flag that is always true, a result always reported as success, a status that is never set.
- **Confirm before reporting.** Find the caller, the sibling, or the definition that proves the mismatch with a read or a grep; a suspicion without one is not a finding.
- **Do the change's tests test what their names say, and does a new code path have a test at all?** Test necessity and quality in depth are `#47`/`#17`'s.
- **Do the docs, examples, config, and changelog lines in the change match the code they describe?** Names, arguments, defaults, file names.
- **Typos and copy-paste slips** in identifiers, strings, paths, keys, and user-facing text that change behavior or mislead a reader.
- **Report each concrete defect separately with its own location**, small ones included. Do not restate a finding another lens owns in more depth unless the first read can add the concrete line.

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
     from skills/reading-every-changed-line/SKILL.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
