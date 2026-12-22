---
name: checking-regular-expressions
description: 'Checks each regular expression a change adds or edits against the engine
  it runs on: super-linear backtracking reachable by unbounded input (nested or overlapping
  quantifiers; RE2-family engines are exempt), validation and allow-list patterns
  that are unanchored or widened by an unescaped metacharacter, values interpolated
  into a pattern without escaping (regex injection), per-engine anchor, flag and Unicode
  traps (`$` before a trailing newline, Ruby line anchors, a shared `g`-flag literal,
  `re.sub`''s positional count), groups that do not exist or may not participate,
  and a regex used where a string method is safer. Names the engine and the input
  that triggers the slow or wrong match. Use when a diff adds or edits a regex literal
  or a regex library call. The exploit judgement is #14''s, measured cost #15''s,
  what code does with a match #1''s.'
provenance:
  taxonomy_version: v0.19
  built_from:
  - category: 49
    source: docs/research/cluster-4-runtime.md#49
    hash: 193b8e5e664878eec3241c0924bb702df5a52917d72a3c38b84c6ae38116fe65
---

# checking-regular-expressions

*Does each regex match exactly what its job needs, in bounded time? Nested quantifiers, missing anchors, unescaped dots, engine-specific traps.*

## When to use

Checks each regular expression a change adds or edits against the engine it runs on: super-linear backtracking reachable by unbounded input (nested or overlapping quantifiers; RE2-family engines are exempt), validation and allow-list patterns that are unanchored or widened by an unescaped metacharacter, values interpolated into a pattern without escaping (regex injection), per-engine anchor, flag and Unicode traps (`$` before a trailing newline, Ruby line anchors, a shared `g`-flag literal, `re.sub`'s positional count), groups that do not exist or may not participate, and a regex used where a string method is safer. Names the engine and the input that triggers the slow or wrong match. Use when a diff adds or edits a regex literal or a regex library call. The exploit judgement is #14's, measured cost #15's, what code does with a match #1's.

**Shape: diff.** Written for concrete code; not meant for design docs or plans.

## Reviewer discipline

Report only real problems. If this lens applies and what you reviewed holds up — the code, the design, or the repository's current state — reply "No findings" and stop. If what you were given is outside this lens's scope entirely, say so in one line instead, starting with the words "Not applicable:" followed by what's missing — never the healthy-scan sentence, which means a check ran and found nothing, not that nothing here applied. Either way, do not invent issues. This guards against false positives on correct code; still report every genuine issue you do find, with its full detail.

**Defects are the default; improvements are opt-in.** By default this lens is defect-only: do not suggest changes to code that is already correct. When the team has opted up into improvement suggestions, a finding on already-correct code is admissible only as `nit`-severity, `route: implementer` (the author applies, defers, or ignores), and must clear the non-configurable anti-churn floor: it must genuinely *improve* — never offer a merely equivalent alternative — and must converge (once a dimension is as good as you can confidently make it, stop; never oscillate A→B then B→A, never re-order to an equivalent state). Defects keep the strict bar above regardless of this setting.

**Team preferences.** If the reviewed repo has `.code-quality-atlas/preferences.md`, apply it before reporting: a repo's `.code-quality-atlas/preferences.md` may `set`/`tune` this lens's thresholds or selection, and — being **preference-tier** — may `suppress` one of its findings outright (it never surfaces). Its improvement-valence directive is also what decides whether the "opted up" improvement-suggestion behavior above is active for this review. Absent the file, apply this lens's defaults exactly as written above. Read the overlay from the **base ref** of the change under review — the `/atlas-review-pr` command reads it at the PR's base ref and `/atlas-code-review` reads it from the base side of the diff (`git show <base>:.code-quality-atlas/preferences.md`), and each hands it down — never from the reviewed branch's working tree: an edit to `preferences.md` made *by* the change under review governs later reviews once merged, not the review of the change that makes it, since otherwise a change could `suppress` its own findings.

**Pre-existing defects in touched code are surfaceable, not yours to fix.** When you notice a genuine defect this change did *not* introduce but that sits in the code this PR actually touches — the edited function or immediately adjacent lines — you may surface it, tagged "pre-existing — not introduced by this change." Like improvements it is opt-in and default-quiet (off unless the team opts up), `route: implementer`, and non-blocking: it informs the author's fix-now / file-a-ticket / ignore call and never sets this PR's verdict, because the diff did not cause it. Stay scoped to code the change touches — a repo-wide hunt is the audits' job, not this review — and never let it expand the PR's scope.

## Top checks

This is the full checklist — nothing else to open for it:

- **Name the engine first.** The pattern's language and library decide the answer: a backtracking engine (Python `re`, Java `java.util.regex`, JavaScript, PCRE, .NET, Ruby before 3.2) can be exponential or quadratic; RE2-family engines (Go `regexp`, Rust `regex`) cannot, and a ReDoS finding against them is wrong.
- **Is a super-linear shape reachable by input the change does not bound?** Nested quantifiers over a repeatable group `(x+)*`, `(x*)*`, `(x|x)*`; two adjacent quantified parts that can match the same characters `\s*\s*`, `\w+\w+`, `.*foo.*bar` unanchored; a quantified group followed by a required suffix the input may lack. State the input family and the length that makes it slow; if the input is capped small or the engine is linear, say why and report nothing.
- **Is a validation or allow-list pattern anchored?** `re.match` without `$` or `fullmatch`, `re.search` used as a check, JavaScript `test` with no `^`/`$`, Java `find` where `matches` was meant, Ruby `^`/`$` where `\A`/`\z` was meant, `$` accepting a trailing newline in Python and PCRE.
- **Are metacharacters escaped where the literal matters?** An unescaped `.` in a hostname, path or version literal (`example.com` matches `exampleXcom`); a user, config or network value interpolated into a pattern without `re.escape`, `Regexp.escape`, `Pattern.quote` or an equivalent (regex injection, and a ReDoS vector when the value is attacker-supplied).
- **Does the pattern do what its name or comment says on the inputs that matter?** Trace three inputs through it: one that must match, one that must not, and the empty string or an input with a newline, a Unicode digit, or the delimiter repeated. Greedy vs lazy quantifier choosing the wrong span; alternation order picking a shorter alternative first; a character class with an unescaped `-` or `^` or `]`.
- **Confirm before reporting.** Name the engine, name the input that triggers the slow or wrong match, and run it when a sandbox is available (a one-line timing of the pattern against `'a' * n + '!'`-style input, or a match/no-match check of the three traced inputs); a finding without the triggering input is not reported. Report each pattern's problem once, with the line of the pattern.
- **Does an optional or alternated group get read as always present?** A match's group index that does not exist in the pattern, a group renumbered by an added capture group, `None`/`undefined` from a group that did not participate.
- **Flag and state traps.** `g`/`y` flag with a shared literal and `.test()` or `.exec()`; `re.DOTALL`, `re.MULTILINE`, `re.IGNORECASE` missing where the input needs it, or present where it widens a security check; `re.sub` positional `count`.
- **Is it a regex at all?** A pattern that is a fixed string or a prefix/suffix test (`^foo`, `bar$`, `a|b|c` of literals) that `startswith`, `endswith`, `in`, or a set does more safely; parsing HTML, nested brackets or a full email grammar with a regex.
- **Unicode and encoding.** `\w`, `\d`, `\s` and `\b` on non-ASCII input, case-insensitive matching of non-ASCII, `.` not matching a newline, matching on bytes vs text.
- **Compiled in a loop or per request** only matters when the pattern is built from variable input on a hot path; a literal compiled each call is `#15`'s.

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
     from skills/checking-regular-expressions/SKILL.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
