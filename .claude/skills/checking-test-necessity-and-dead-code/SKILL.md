---
name: checking-test-necessity-and-dead-code
description: 'Checks that what a change adds or leaves behind earns its place: tests
  that cannot fail (no assertion, assert the mock''s canned return, dead branches),
  duplicate tests, tests of the framework, tests left on removed behaviour; and dead
  code proven by a reference search: callers the diff removes, new functions, parameters,
  flags or config keys nothing references, unreachable branches. Exempts entry points,
  framework- registered handlers and public API. Use when a change adds or edits tests,
  removes or replaces a code path, or adds helpers or flags. Test quality is #17''s,
  speculative design #11''s, comments #7''s.'
provenance:
  taxonomy_version: v0.18
  built_from:
  - category: 47
    source: docs/research/cluster-5-verification.md#47
    hash: 6aa48a1d0163d5972563983ed59e849547f4213b3808e34a55a6fac8fab8afd3
---

# checking-test-necessity-and-dead-code

*Does everything earn its place? Tests that cannot fail or repeat another, code with no remaining caller, unreachable branches, dead flags.*

## When to use

Checks that what a change adds or leaves behind earns its place: tests that cannot fail (no assertion, assert the mock's canned return, dead branches), duplicate tests, tests of the framework, tests left on removed behaviour; and dead code proven by a reference search: callers the diff removes, new functions, parameters, flags or config keys nothing references, unreachable branches. Exempts entry points, framework- registered handlers and public API. Use when a change adds or edits tests, removes or replaces a code path, or adds helpers or flags. Test quality is #17's, speculative design #11's, comments #7's.

**Shape: diff.** Written for concrete code; not meant for design docs or plans.

## Reviewer discipline

Report only real problems. If this lens applies and what you reviewed holds up — the code, the design, or the repository's current state — reply "No findings" and stop. If what you were given is outside this lens's scope entirely, say so in one line instead, starting with the words "Not applicable:" followed by what's missing — never the healthy-scan sentence, which means a check ran and found nothing, not that nothing here applied. Either way, do not invent issues. This guards against false positives on correct code; still report every genuine issue you do find, with its full detail.

**Defects are the default; improvements are opt-in.** By default this lens is defect-only: do not suggest changes to code that is already correct. When the team has opted up into improvement suggestions, a finding on already-correct code is admissible only as `nit`-severity, `route: implementer` (the author applies, defers, or ignores), and must clear the non-configurable anti-churn floor: it must genuinely *improve* — never offer a merely equivalent alternative — and must converge (once a dimension is as good as you can confidently make it, stop; never oscillate A→B then B→A, never re-order to an equivalent state). Defects keep the strict bar above regardless of this setting.

**Team preferences.** If the reviewed repo has `.code-quality-atlas/preferences.md`, apply it before reporting: a repo's `.code-quality-atlas/preferences.md` may `set`/`tune` this lens's thresholds or selection, and — being **preference-tier** — may `suppress` one of its findings outright (it never surfaces). Its improvement-valence directive is also what decides whether the "opted up" improvement-suggestion behavior above is active for this review. Absent the file, apply this lens's defaults exactly as written above. Read the overlay from the **base ref** of the change under review — the `/atlas-review-pr` command reads it at the PR's base ref and `/atlas-code-review` reads it from the base side of the diff (`git show <base>:.code-quality-atlas/preferences.md`), and each hands it down — never from the reviewed branch's working tree: an edit to `preferences.md` made *by* the change under review governs later reviews once merged, not the review of the change that makes it, since otherwise a change could `suppress` its own findings.

**Pre-existing defects in touched code are surfaceable, not yours to fix.** When you notice a genuine defect this change did *not* introduce but that sits in the code this PR actually touches — the edited function or immediately adjacent lines — you may surface it, tagged "pre-existing — not introduced by this change." Like improvements it is opt-in and default-quiet (off unless the team opts up), `route: implementer`, and non-blocking: it informs the author's fix-now / file-a-ticket / ignore call and never sets this PR's verdict, because the diff did not cause it. Stay scoped to code the change touches — a repo-wide hunt is the audits' job, not this review — and never let it expand the PR's scope.

## Top checks

This is the full checklist — nothing else to open for it:

- **Orphaned by this diff.** For every symbol the diff stops calling (a removed call site, a replaced code path, a deleted branch), search the checkout for remaining references — by name, by string and config forms, in tests and docs. Zero remaining references is a finding: the definition, its tests, its config key, its flag, its docs go with it. This is the commonest real dead code and the diff points straight at it.
- **Added but never referenced.** For each new function, class, method, parameter, option, config key, flag, constant, or export the diff adds, search for a caller outside its own definition and its own tests. A symbol referenced only by its own tests is dead code kept alive by tests. Exempt by construction: entry points, framework-registered handlers, published public API, reflection or serialization targets; say so when you exempt one rather than skipping silently.
- **Unreachable branch.** A condition the types, an earlier guard, or a validator makes constant; code after an unconditional `return`/`raise`/`continue`; a `default`/`else` for a state the code upstream cannot produce; a `catch` for an exception the body cannot throw. Cite the guard that makes it unreachable. A defensive branch at a trust boundary (input from outside the process) is not dead.
- **The test that cannot fail.** No assertion; an assertion on a canned mock value the code under test never reads or returns (`svc.save(x); assert repo.save.return_value == 5`); an assertion inside a branch or loop the test's data never enters; `assert True`/truthy-on-an-object; an expected value computed by the same expression as the code under test. Name one plausible mutation of the code under test (flip the comparison, drop the branch, return a constant) that the test would still pass.
- **The duplicate test.** A new test or parametrized row that drives the same branch with equivalent inputs as an existing one and asserts the same outcome; a copy-pasted test with a changed name. Name the existing test. Rows that cover a different boundary are not duplicates.
- **A test of someone else's behaviour.** Tests that assert the framework, the language, the standard library, or a third-party client does what its documentation says; tests of trivial getters, constants, or generated code. Keep a test that pins how *this repo* configures the thing.
- **Tests that keep dead code alive.** When the diff removes a code path, the tests of it must go in the same change (or fail to compile). A test left asserting removed behaviour is a finding; a deleted test while the behaviour it pinned stays is `#17`'s missing-coverage finding, not this lens's — route it.
- **Coverage is not the reason.** A test added "to raise coverage" whose only effect is executing lines without constraining their results is the tautological case above; a coverage number in the PR description is not evidence the test is necessary.
- **A flag, option, or config key with one value.** A feature flag no code path reads, an option with a single caller passing a single value, an env var nothing reads — dead configuration is dead code with a surface area. Search config, deployment manifests, and docs before reporting; external consumers may set it.
- **Severity follows what the dead thing can do.** Dead code that is security-relevant (an authorization or validation path that is never reached, a flag that gates protection), or a "regression test" for a bug fix that cannot fail, is Major. A dead helper or a duplicate test is Minor. Never a Blocker on its own.
- **Say what the search covered, and what it could not.** "Searched for `fetch_retry`, `FETCH_RETRY`, and `fetch-retry` across the checkout including tests, config and docs: only its definition and `test_fetch_retry.py`" is a finding. "Seems unused" is not. A symbol that may have consumers in another repository or a plugin is reported as "no caller in this checkout", with that caveat, not as proven dead.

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
     from skills/checking-test-necessity-and-dead-code/SKILL.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
