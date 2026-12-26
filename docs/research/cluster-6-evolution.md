# Research — Cluster VI: Evolution & humans (Maintainability & Process)

> Part of code-quality-atlas phase-1 research (see ../taxonomy.md). Drafted 2026-06-08 (from model knowledge, web-less subagent); **web-verified 2026-06-09 from the main loop.** Standards spines (WCAG 2.2 SCs, Conventional Commits, Diátaxis, ADR, Keep a Changelog, SPDX/AGPL copyleft, REUSE, EAA, GDPR) and high-traffic tool rule IDs (axe-core, eslint-plugin-jsx-a11y, commitlint, the SmartBear/Cisco review-size study) are confirmed against live sources. Residual `(verify)` marks niche/less-stable tool rule names (some SonarQube squids, formatjs/i18next/html-validate plugin rules) to confirm at skill-build time.

---

## #21 Maintainability & evolvability

Scope: change amplification (one change → many edits); blast radius / ripple effects; refactorability (safe to change); tech-debt visibility & accounting; onboarding cost; bus factor / knowledge concentration.

### Key references

- **John Ousterhout — *A Philosophy of Software Design*** (2018/2021). `(verify)` URL.
  → mine: "change amplification" and "cognitive load" as named symptoms of complexity; the *deep module* (simple interface, substantial implementation) as the antidote — a diff that widens a shallow module's interface is a maintainability smell.
- **Martin Fowler — "Technical Debt Quadrant"** — martinfowler.com/bliki/TechnicalDebtQuadrant.html `(verify)`.
  → mine: two axes — reckless↔prudent and deliberate↔inadvertent — to *classify* a debt note, not just flag it. "Prudent/deliberate" debt is acceptable if tracked; "reckless/inadvertent" is the danger zone.
- **Martin Fowler — *Refactoring* (2nd ed.)** and "Is High Quality Software Worth the Cost?" `(verify)`.
  → mine: refactorability requires test coverage as a safety net; the "design stamina hypothesis" — internal quality pays off past a short payback period. A change to under-tested code raises blast-radius risk.
- **Meir Lehman — Laws of Software Evolution** (continuing change; increasing complexity) `(verify)`.
  → mine: software that is used *must* change, and absent deliberate work its complexity rises — so maintainability is a moving target, and "no change needed here" is itself a claim to check.
- **Adam Tornhill — *Your Code as a Crime Scene* / *Software Design X-Rays*; CodeScene** `(verify)`.
  → mine: behavioral code analysis — hotspots = high churn × high complexity; "knowledge maps" and bus-factor/abandoned-code via VCS authorship. Change-coupling (files that change together but don't reference each other) as a hidden-ripple signal.
- **Michael Feathers — *Working Effectively with Legacy Code*** `(verify)`.
  → mine: "legacy = code without tests"; *seams* and characterization tests as the precondition for safe change. A diff that adds behavior to untested code without first adding a pin-down test is risky.
- **Connascence (Meilir Page-Jones; connascence.io)** `(verify)`.
  → mine: a vocabulary for coupling strength (name → type → meaning → position → algorithm → execution-order → timing → value → identity) and *locality* (connascence across module boundaries is worse). Useful to name *why* a change amplifies.

### Tooling rules worth lifting

- **CodeScene** — *Hotspot* (high change-frequency × high complexity), *Change Coupling*, *Code Health* decline, *Knowledge Loss / off-boarded code*, *Brain Method / Brain Class* — VCS-aware maintainability signals. `(verify)` exact metric names.
- **SonarQube** — `Maintainability` rating (A–E), *Technical Debt Ratio* (remediation effort ÷ dev cost), *Code Smells* category, rule `java:S3776` Cognitive Complexity is too high, `java:S138` method too long. `(verify)` squids.
- **RuboCop** — `Metrics/AbcSize`, `Metrics/CyclomaticComplexity`, `Metrics/PerceivedComplexity`, `Metrics/MethodLength`, `Metrics/ClassLength` — proxies for change-difficulty.
- **Reek (Ruby)** — `FeatureEnvy`, `DataClump`, `TooManyInstanceVariables`, `RepeatedConditional` — smells that predict ripple edits.
- **ESLint** — `complexity`, `max-depth`, `max-lines`, `max-lines-per-function`, `max-params` — caps that bound per-unit change cost.
- **Lizard / radon (Python)** — cyclomatic complexity (CC), `radon mi` Maintainability Index, `radon cc` per-function — language-agnostic hotspot inputs.
- **PMD** — `CyclomaticComplexity`, `NPathComplexity`, `GodClass`, `ExcessiveImports`, `CouplingBetweenObjects` — fan-out / god-module ripple risk. `(verify)` rule names.
- **`git-of-theseus` / `hercules` / `git-quick-stats`** — repo-level churn, code age, and authorship/bus-factor analytics. `(verify)`.
- **TODO/FIXME/DEBT-tracking linters** (e.g. ESLint `no-warning-comments`, or a `todo-or-die`-style check) — surface *untracked* debt markers so debt is accounted, not invisible.

### Reviewable heuristics (skill-checklist seeds)

- **Change amplification:** did one conceptual change force edits in N>3 files/modules? If so, is that essential (one concept, many sites) or accidental (a missing abstraction / leaked detail)?
- **Shotgun surgery smell:** the same constant, enum case, validation, or shape is edited in multiple places in this diff — flag for consolidation.
- **Blast radius:** does the change touch a high fan-in module (many importers)? Is there a contract/compat note or test proving downstream callers still hold?
- **Refactorability gate:** is the changed code covered by tests *before* the change? If not, was a characterization/pin-down test added first?
- **Debt visibility:** new `TODO`/`FIXME`/`HACK` — does it link to a tracked issue and say *why* (Fowler quadrant: deliberate+prudent is OK if recorded)? Reject silent/untracked debt.
- **Knowledge concentration / bus factor:** does this PR touch a file with a single historical author or a long-abandoned area? Flag for a second reviewer / knowledge-spreading.
- **Onboarding cost:** would a new engineer understand *why* this exists from the code + nearby docs alone, or only from tribal knowledge?
- **Hidden coupling:** are two files that "shouldn't" know about each other being changed together again (change-coupling)? Name the implicit contract.
- **Connascence locality:** does the change introduce connascence (of position, meaning, value, timing…) that crosses a module boundary? Stronger/longer-distance connascence = higher amplification.
- **Reversibility:** is this change easy to undo, or does it bake in a one-way decision (data format, public API, migration)? One-way doors deserve more scrutiny.
- **Complexity trend:** does the diff raise cyclomatic/cognitive complexity of an already-hot function, or reduce it? Net direction matters more than absolute number.
- **Tidy-first economics (timing & sequencing):** if the diff mixes a structural tidying (rename, extract, reorder, dedupe) with a behavioral change, should the tidying land *first and separately* so the behavioral diff stays small and reviewable? Judge the *now / after / never* call by coupling-and-cohesion — tidy **now** when it removes coupling the change must otherwise fight, **defer** when the payoff is speculative, **never** on leaf/stable code — rather than tidying reflexively. (Beck, *Tidy First?*; the *sequencing* lives in #24, the *economics* here.)
- **Speculative generality (counterweight):** is added "flexibility" (config knobs, plugin points, abstract base) justified by a *present* second use, or is it pre-emptive and itself future maintenance cost?

---

## #22 Documentation & knowledge

Scope: API docs & docstrings; README / onboarding; architecture decision records (ADRs); runbooks; changelogs; usage examples & diagrams.

### Key references

- **Diátaxis (Daniele Procida) — https://diataxis.fr/**
  → mine: four distinct doc modes — **tutorials** (learning-oriented), **how-to guides** (task/goal-oriented), **reference** (information-oriented), **explanation** (understanding-oriented) — on two axes (action↔cognition, acquisition↔application). A doc that mixes modes (tutorial that drifts into reference) is a smell; missing a *whole quadrant* (e.g. no how-tos) is a gap.
- **Michael Nygard — "Documenting Architecture Decisions" (ADR, 2011)** — https://adr.github.io/ (overview: https://martinfowler.com/bliki/ArchitectureDecisionRecord.html)
  → mine: lightweight, immutable, append-only decision records with the fields **title, status, context, decision, consequences** (status: proposed/accepted/superseded). The *why* lives here, not in code comments. Superseding rather than editing preserves history.
- **Keep a Changelog — https://keepachangelog.com/ + Semantic Versioning — https://semver.org/**
  → mine: human-readable `CHANGELOG.md` grouped by Added/Changed/Deprecated/Removed/Fixed/Security, newest-first, `Unreleased` section; tie entries to SemVer bumps. "Don't let your friends dump git logs into changelogs" `(verify)` phrasing.
- **Google Developer Documentation Style Guide / "Docs as Code"** `(verify)`.
  → mine: docs live in the repo, reviewed in PRs, linted and built in CI; same change should update the doc that describes it. Treat doc drift like a failing test.
- **Write the Docs community / "documentation system" essays** `(verify)`.
  → mine: README-as-front-door checklist (what it is, why, install, minimal usage, where to go next); the "minimal runnable example" as the highest-leverage doc artifact.
- **The C4 model (Simon Brown) and Mermaid / PlantUML diagrams-as-code** `(verify)`.
  → mine: diagrams should be versioned text (Mermaid/PlantUML), not binary screenshots, so they're diffable and stay in sync; C4's Context→Container→Component levels give a "what level is this diagram" check.
- **AGENTS.md — open agent-instructions convention** — https://agents.md/ (introduced by OpenAI 2025-08; stewarded by the **Agentic AI Foundation** under the Linux Foundation since 2025-12, founded by Anthropic, OpenAI, and Block; adopted by tens of thousands of repos and the major coding agents).
  → mine: "a README for agents" — a repo-level Markdown file carrying build/test/lint commands, conventions, and layout for *automated* contributors, with **nearest-file-wins** precedence so monorepo subprojects ship tailored instructions. Establishes agent-facing docs as a first-class doc artifact — which means it inherits every doc obligation in this category, drift above all (a stale AGENTS.md actively misleads agents that, unlike humans, won't shrug it off).

### Tooling rules worth lifting

- **Vale (prose linter)** — style/terminology/readability rules over Markdown/docs; enforce a project glossary and banned terms. `(verify)`.
- **markdownlint** — `MD013` line length, `MD041` first line top-level heading, `MD034` bare URLs, `MD024` duplicate headings — structural doc hygiene. `(verify)` rule numbers.
- **ESLint `require-jsdoc` / `valid-jsdoc`** (deprecated in core) and **`eslint-plugin-jsdoc`** — `jsdoc/require-param`, `jsdoc/require-returns`, `jsdoc/check-param-names`, `jsdoc/require-description` — docstring completeness/accuracy vs. signature. `(verify)`.
- **Python — `pydocstyle` / Ruff `D` rules (pydocstyle)** — `D100` missing module docstring, `D103` missing function docstring, `D417` missing argument descriptions; **`interrogate`** for docstring *coverage* %. `(verify)`.
- **`darglint` (Python)** — checks docstring matches actual params/returns/raises (drift detector). `(verify)`.
- **Go — `golint`/`revive` `exported` rule** — exported identifiers must have a doc comment starting with the name; **`godoc`/`pkgsite`** renders it. `(verify)`.
- **Rust — `missing_docs` lint + `cargo doc`/rustdoc doctests** — examples in `///` docs are compiled and *run* as tests, preventing example rot. `(verify)`.
- **`adr-tools` (Nygard) / `log4brains`** — scaffold, number, and supersede ADRs; enforce the ADR template and an index. `(verify)`.
- **Doc-link / dead-link checkers** — `lychee`, `markdown-link-check` — fail CI on broken internal/external links. `(verify)`.
- **`commitlint` + `conventional-changelog` / `release-please` / `git-cliff`** — generate changelog entries from conventional commits, keeping CHANGELOG in lockstep with releases. `(verify)`.

### Reviewable heuristics (skill-checklist seeds)

- **API surface ↔ docs parity:** does every new/changed public function, endpoint, CLI flag, or config key have a docstring/doc updated in the same diff? Stale signature-vs-doc = drift.
- **Docstring accuracy:** do param names, types, return, and `raises`/`throws` in the docstring match the actual signature *after* this change? (params renamed but docstring not — flag.)
- **Diátaxis coverage:** for a new feature, is there at least the right *mode* of doc — a how-to for a task, reference for an API? Don't accept a tutorial as a substitute for reference.
- **README front-door:** does the README still answer what/why/install/minimal-example/next-steps after this change? New setup step but no README update = onboarding regression.
- **Runnable example:** does the example actually run against the new code (compiles, imports resolve, no removed API)? Prefer doctests/CI-checked snippets.
- **ADR for non-obvious decisions:** does an architecturally significant or surprising choice (new dependency, pattern, boundary, trade-off) have an ADR capturing context/decision/consequences? Code comments are not a substitute for the *why*.
- **Changelog discipline:** does a user-facing change add a CHANGELOG entry in the right category, and is the SemVer impact (patch/minor/major, esp. breaking) correct?
- **Runbook for operability:** for a new operational surface (job, queue, feature flag, alert), is there a runbook saying how to detect, diagnose, and remediate / roll back?
- **Diagrams as code & current:** are diagrams diffable text (Mermaid/PlantUML), and do they still reflect the components after this change, or are they now stale?
- **No orphaned/contradictory docs:** does this change delete or supersede docs it invalidates (removed endpoint still documented; deprecated path still in tutorial)?
- **Comment rot:** are nearby comments/docstrings that the change falsifies updated or removed (not left lying)?
- **Discoverability:** is the new doc linked from an index/nav/README, not just dropped in a folder?
- **Agent-instructions drift:** if the repo carries an agent-instructions file (AGENTS.md / CLAUDE.md / equivalent), does this change keep it true — build/test/lint commands still correct, conventions and layout still accurate, subproject files updated where nearest-file-wins applies? Same drift class as README rot, but higher blast radius: agents follow stale instructions literally (cross #24 agent-native parity).

---

## #46 Documentation claim accuracy (diff-time)

> **Promoted v0.15; lens built this phase.** Field-driven, not gap-hunted: a week of this repo's own pull requests, compared against what other reviewers and humans caught on the same heads, put **claims in prose that the code does not honour** at the top of the miss list — a README saying a worker holds no credentials when it does, a doc saying one limit takes precedence when the resolver applies the other, plan docs misstating what the code does today, and research summaries that disagreed with their own tables. The atlas review pass did comment on the same docs, but almost entirely about form (units, citation style), never about whether a sentence was true. `#22`'s heuristics name drift, but as a repo-wide audit question (*is the doc set healthy?*), not as a per-sentence verification step a diff review runs. This category is that step.
>
> **G1 single-owner & boundary.** `#46` owns one question: **for each sentence the change adds or edits that asserts how the system behaves, does the code at the reviewed head agree?** — plus its sibling, **does a summary the change adds or edits agree with what it summarizes?** It reads committed prose: READMEs, `docs/**`, plans and design docs, decision records, research write-ups, changelogs, and agent-instruction files. It does **not** own:
>
> - **`#22 auditing-documentation-health`** — the repo-wide, scheduled audit of the doc *set*: parity, coverage, orphaned docs, Diátaxis balance, stale diagrams. `#22` asks whether the docs as a whole still serve their readers; `#46` asks whether *this sentence, in this diff*, is true. A docs-only change still auto-includes `#22`, scoped to the changed files; both can run, and a stale-claim finding is reported once, under `#46`.
> - **`#7` comment accuracy (`reviewing-naming-and-readability`)** — comments and docstrings beside the code they describe. Prose that lives in a document is `#46`'s.
> - **`#24 reviewing-pr-and-process-hygiene`** — the PR *description* and its claims about the diff. `#46` reads what gets committed and outlives the PR.
> - **`#29 reviewing-decision-lifecycle`** — whether a decision is justified and recorded well. `#46` checks only the record's factual statements about current behaviour; whether the choice was wise is `#29`'s.
> - **`#34 reviewing-ai-authored-code`** — fabricated citations as a generation signature. `#46` checks the claim whoever wrote it, and owns the verdict when the claim is about this repo's own code.
>
> **Defect, not taste.** A behavioural claim the code contradicts is a defect with ordinary severity: a reader acts on it. Wording, tone, and structure are not this lens's subject, and a review that returns only wording nits on a docs-heavy change has missed the point of running it.
>
> **Repo-specific writing rules arrive through `REVIEW.md`.** Many repos already write down their own prose rules (this one keeps them as the standing authoring rules in [`README.md`](README.md)). The lens does not hard-code any repo's rules: it reads the reviewed repo's `REVIEW.md`, follows the guideline files that file points to, and applies whichever of their rules govern prose to the changed sentences, citing the rule by file and heading.

### Key references

- **Lin Tan, Ding Yuan, Gopal Krishna, Yuanyuan Zhou — "/\*iComment: Bugs or Bad Comments?\*/" (SOSP 2007)** → mine: the founding result that comment–code inconsistency is detectable and that each mismatch is either a bug in the code or a bug in the comment — the reviewer cannot tell which from the text alone and must report the disagreement, not guess the side. Natural-language rules about *how code must be used* (call X while holding lock Y) were the checkable kind. `(verify — rule classes against the paper)`
- **Shin Hwei Tan, Darko Marinov, Lin Tan, Gary T. Leavens — "@tComment: Testing Javadoc Comments to Detect Comment-Code Inconsistencies" (ICST 2012)** → mine: claims about behaviour at a boundary (null accepted or rejected, an exception thrown) can be turned into tests and run. The transfer is the habit, not the tool: a claim with a precondition in it is checked by finding the code path for that precondition. `(verify — exact claim classes covered)`
- **Fengcai Wen, Csaba Nagy, Gabriele Bavota, Michele Lanza — "A Large-Scale Empirical Study on Code-Comment Inconsistencies" (ICPC 2019)** → mine: inconsistencies are introduced when code changes and the prose beside it does not, which makes *the diff* the cheapest place to catch them: the reviewer knows which behaviour moved. `(verify — the study's headline figures before quoting any)`
- **Sheena Panthaplackel, Junyi Jessy Li, Milos Gligoric, Raymond J. Mooney — "Deep Just-In-Time Inconsistency Detection Between Comments and Source Code" (AAAI 2021)** → mine: "just-in-time" — check at the moment the code changes, against the prose that describes it — is the framing this lens adopts for documents as well as comments. Cited for the framing, not for a model to run.
- **Docs as code (Write the Docs community; Google's developer documentation practice)** → mine: docs live in the repo and are reviewed in the same PR as the code, so a doc defect is a review defect. Already mined by `#22`; the transfer here is narrower — a review that reads a doc diff owes it the same "does this do what it says" question it owes code.
- **This repo's standing authoring rules (`docs/research/README.md`)** → mine: two rules this lens applies to any repo, worded as review checks. *Behavioural claims need grounding*, and the question that catches the incomplete ones is "is this true **unconditionally**?" — superlatives and mechanism claims (*always*, *never*, *no X permits*) are each a promise about every case, falsified by one counterexample. *A summary must agree with what it summarizes* — the preamble, heading, or results line written from what the content should say and never re-read against what it does say.

### Tooling rules worth lifting

*(**Thin deterministic coverage, by construction.** Tools can keep a quoted identifier, a code sample, or a generated table honest; none can decide whether a sentence about behaviour is true. Report this lens as judgment-led coverage on every repo, and do not let a clean link-check or prose-lint run imply the claims were checked.)*

- **Generated reference sections** — tables of environment variables, flags, defaults, or limits rendered from the code or config schema that defines them, with a CI step that regenerates and diffs. This repo's `tooling.cli generate` / `drift` pair is the same pattern for skills. Where a doc quotes a value the code owns, generating the doc is the only mechanism that keeps it from drifting.
- **Embedded snippets from source** — tools that pull a code excerpt into Markdown from a tagged region of a real file (e.g. `mdsnippets`, `embedme`), so the doc's example is the code. `(verify — tool names and maintenance status)`
- **Doctests and executed examples** — Python `doctest`, Rust doctests, `pytest --doctest-glob` over Markdown: an example that runs is a claim that is checked. Covers examples, not prose.
- **Vale `existence` rules over absolutes** — a Vale style can flag *always*, *never*, *guaranteed*, *only*, *takes precedence* in changed docs as **prompts for verification**, not as errors: the word is not the defect, an unchecked one is. `(verify — rule-type name against your Vale version)`
- **Link and anchor checkers** (`lychee`, `markdown-link-check`) — keep a cited path or anchor resolvable; a resolvable citation can still be a false claim.
- **What is deliberately not here.** No tool decides whether "the worker holds no credentials" is true. That is a reviewer reading the worker's code for the counterexample.

### Reviewable heuristics (skill-checklist seeds)

- ★ **Every changed sentence that asserts behaviour gets a code citation or a finding.** List the sentences the diff adds or edits that say what the system does, in the present tense: *always*, *never*, *only*, *every*, *nothing*, *cannot*, *by default*, *falls back to*, *takes precedence*, *overrides*, *holds no*, *is safe*, *is idempotent*, a stated default, limit, or order. For each, find the code that implements it at the reviewed head and record one of three verdicts: **holds** (cite `file:line`), **contradicted** (a finding, quoting the sentence and the code), or **cannot be checked from the checkout** (an external service, a deployment setting — say so in one line; it is not a defect). Do not report sentences that hold.
- ★ **Precedence, default, and fallback claims: trace the resolver, both ways.** "X takes precedence over Y", "the repo setting overrides the deployment default", "falls back to Z when unset" — read the function that merges or resolves them and confirm the order. Check the cases the sentence skips: both set, neither set, set to an empty string, set to an invalid value. A claim that holds only when one side is absent is incomplete as written, and the fix is to state the condition.
- ★ **Absence claims require a search for the counterexample.** "Holds no credentials", "never writes to disk", "nothing leaves the sandbox", "makes no network calls" — a negative claim is falsified by one instance, so search for it: environment and secret reads, token mints, file writes, outbound calls, in the component the claim names and in what it imports. Name what you searched. One counterexample is a finding; a clean search is "holds".
- ★ **A summary agrees with what it summarizes.** A preamble, heading, results line, abstract, or "in short" sentence that the change adds or edits, checked against the table, section, list, or linked record it describes: recount totals and percentages, check direction (better/worse, more/fewer), check that "all" or "most" matches the rows, and check that a conclusion follows from the numbers shown rather than from what was hoped. Two shapes recur — the summary is **narrower** than the content, or it **contradicts** it.
- **Causal and attribution claims need the comparison that isolates the cause.** "This cut cost by half", "the speed-up came from caching" — when the evidence changed several things at once, or compares runs on different inputs, the attribution is an overclaim even if the total is right. Report what the evidence supports ("cost fell after changes A and B; their shares were not separated").
- **Plans and decision records: "currently" is a claim about the code.** A plan or record describing today's behaviour as background to a proposal — "the worker currently retries three times" — is checked against the code at the head like any other claim. Future behaviour must read as future ("will", "proposed"); a planned behaviour written in the present tense is a false claim to a later reader.
- **When the diff changes behaviour, find the prose that described the old behaviour.** For each changed default, limit, environment variable, flag, precedence order, or guarantee, search the docs for its name and for sentences describing it. Prose the diff did not touch that now says the opposite is a finding at the changed line's severity; it is the most common way a true sentence becomes false.
- **Quoted values match the code.** Names of environment variables, flags, files, endpoints, and the defaults, limits, and units quoted in prose are checked against the constants that define them. A value that drifted is a defect even when the surrounding sentence is right.
- **The repo's own writing rules, through `REVIEW.md`.** Read the reviewed repo's `REVIEW.md` (base ref) and open the guideline files it points to. Apply the rules there that govern prose to the changed sentences only, and cite each rule by file and heading when a sentence breaks it. With no `REVIEW.md` or no pointer, apply the checks above and nothing else; do not import another repo's house style.
- **Severity follows what a reader would do with the false sentence.** A false claim about credentials, permissions, data retention, precedence of a limit, or what is safe to run is Major: someone will rely on it. A false claim in narrative or research text is Minor. Wording, style, units, and citation format are not findings here unless a repo rule cited above makes them one.
- **Skip prose that makes no behavioural claim.** A typo fix, a link update, formatting, a history entry about what happened on a date (unless it names another decision or record — see the history-claim check), or an opinion clearly framed as one has nothing to verify. Say the lens did not apply in one line. A lens that turns every docs PR into a list of wording nits gets muted, and then the false sentence ships.
- ★ **Rollback, disable and "remove this" lines are claims about the system without the change.** "To roll back, remove the line", "deleting the setting restores the old behaviour", "set X to off to disable" state what the system does with a setting absent, empty, or reverted. Trace that case through the resolver the same way as a precedence claim: an absent value may select a *different* default in another mode (a deep mode that turns the feature back on when the setting is missing). A rollback step that doesn't restore the old behaviour is Major: it is read when something is already wrong.
- ★ **A rationale about the code before the change is checked at the base.** "We need this because the key has no scope", "previously the worker dropped X" describe the merge-base revision, which the head can no longer show. Read the named code at the base (`git show <merge-base>:path`) and confirm the problem the record says it fixes was there. A rationale that misstates the old code is a finding even when the new code is right: the next reader trusts it to explain why.
- ★ **A history claim that names another decision or record is checked against that record.** "D12 replaced the settings page as the live channel", "this supersedes the approach in the March plan" are checkable: open the cited record and compare. Dates and who-did-what with no cross-reference stay skippable; a claim about what another record decided does not.

---

## #23 Accessibility & i18n

Scope: WCAG conformance; semantic markup & ARIA; keyboard nav & focus; localization (no hardcoded strings, RTL, number/date/currency/unit formatting — correctness cross-links #4); responsive/edge layouts; design fidelity vs. spec.

### Key references

- **W3C — WCAG 2.2** — https://www.w3.org/TR/WCAG22/ — POUR: Perceivable, Operable, Understandable, Robust; conformance levels A / AA / AAA (AA is the common legal bar).
  → mine: AA is the common legal/contractual bar. High-value SCs to check: **1.1.1 Non-text Content** (alt text), **1.4.3 Contrast (Minimum)** (4.5:1 text / 3:1 large), **2.1.1 Keyboard** (all functionality via keyboard), **2.4.7 Focus Visible**, **2.4.3 Focus Order**, **4.1.2 Name, Role, Value**, **3.3.2 Labels or Instructions**, **1.3.1 Info and Relationships**, **2.5.3 Label in Name**, and 2.2-added **2.4.11 Focus Not Obscured (Minimum)** (AA), **2.5.8 Target Size (Minimum)** 24×24 CSS px (AA). *(SC numbers verified against w3.org/TR/WCAG22.)*
- **WAI-ARIA Authoring Practices Guide (APG)** `(verify)`.
  → mine: "first rule of ARIA — use native HTML if you can"; correct roles/states/keyboard interaction patterns for widgets (dialog, menu, combobox, tabs). Misused ARIA is worse than none.
- **MDN — Accessibility & Internationalization; `Intl` API** `(verify)`.
  → mine: use `Intl.NumberFormat`, `Intl.DateTimeFormat`, `Intl.PluralRules`, `Intl.Collator` instead of hand-rolled formatting; locale + currency are inputs, never hardcoded. Cross-links #4 (money/units correctness).
- **Unicode CLDR / ICU MessageFormat** `(verify)`.
  → mine: locale data (plural categories beyond singular/plural, date/number patterns, RTL) belongs to CLDR; pluralization and gender/select via ICU MessageFormat, not string concatenation. Don't assume two plural forms.
- **EN 301 549 / ADA / Section 508 / European Accessibility Act (EAA)**
  → mine: accessibility is frequently a *legal* requirement (cross-links #27), typically anchored to WCAG 2.x AA. The **EAA (EU Directive 2019/882) came into full effect 2025-06-28**, applying to products/services sold into the EU regardless of where the company is based — raising the stakes materially for consumer products.
- **Deque "axe" rules / WebAIM (contrast, screen-reader surveys)** `(verify)`.
  → mine: the most common real-world failures cluster in low contrast, missing alt, empty links/buttons, missing form labels, missing document language — prioritize checks there.

### Tooling rules worth lifting

- **axe-core** rule ids — `color-contrast`, `image-alt`, `label`, `button-name`, `link-name`, `html-has-lang`, `aria-required-attr`, `aria-roles`, `aria-allowed-attr`, `duplicate-id-aria`, `frame-title`, `list`, `region`, `landmark-one-main`. *(core ids verified at dequeuniversity.com/rules/axe; full set is ~90+ rules.)*
- **eslint-plugin-jsx-a11y** — `alt-text`, `anchor-is-valid`, `aria-props`, `aria-role`, `role-has-required-aria-props`, `no-noninteractive-element-interactions`, `click-events-have-key-events`, `no-autofocus`, `label-has-associated-control`, `tabindex-no-positive`. *(verified at github.com/jsx-eslint/eslint-plugin-jsx-a11y; static JSX checker — pair with @axe-core/react for rendered-DOM checks.)*
- **Lighthouse / Pa11y / Pa11y-CI** — automated axe/HTML_CodeSniffer audits in CI with score thresholds; WCAG2AA ruleset selection. `(verify)`.
- **i18n string-extraction linters** — `eslint-plugin-i18next` `no-literal-string`; `eslint-plugin-formatjs` (`enforce-id`, `no-literal-string-in-jsx` `(verify)`); `eslint-plugin-react-intl` — flag hardcoded user-facing strings.
- **`i18n-ally` / `i18next-parser` / Pontoon-style checks** — detect missing/extra/untranslated keys, interpolation mismatches between locales. `(verify)`.
- **`eslint-plugin-formatjs` `no-multiple-plurals` / ICU syntax validation** — catch broken MessageFormat / plural usage. `(verify)`.
- **CSS logical-properties lints / `stylelint`** — prefer `margin-inline`/`padding-block` over `left/right` for RTL safety; **`csslint`/`stylelint`** `unit-no-unknown`. `(verify)`.
- **HTML validators (Nu Html Checker / `html-validate`)** — `element-required-attributes`, `no-implicit-button-type`, heading-order, `wcag/h37` (img needs alt), `wcag/h30`. `(verify)`.
- **Storybook a11y addon / `@storybook/addon-a11y`** — per-component axe checks in dev/CI. `(verify)`.

### Reviewable heuristics (skill-checklist seeds)

- **Semantic-first:** is a real `<button>`/`<a>`/`<nav>`/`<main>`/heading used, or a `<div>` with a click handler? Native element = keyboard + role + focus for free.
- **Keyboard operable:** can every interactive element be reached and activated by Tab/Shift-Tab/Enter/Space/Escape/arrows as appropriate? No mouse-only handlers (click without key handler).
- **Focus management:** after opening a modal/menu/route change, does focus move sensibly and return on close? Is focus trapped in the dialog? Is `:focus-visible` styling present (not `outline:none` with no replacement)?
- **Name/role/value:** do icon-only buttons, inputs, and custom widgets have accessible names (label, `aria-label`, `aria-labelledby`)? No empty buttons/links.
- **Contrast:** does new text/UI meet 4.5:1 (or 3:1 large / non-text)? Check both themes if dark mode exists.
- **Images & media:** meaningful images have descriptive `alt`; decorative images have empty `alt=""`; videos have captions/transcript where required.
- **ARIA discipline:** is ARIA only used where native HTML can't express it, with all required states (e.g. `aria-expanded`, `aria-selected`) wired and *updated*? No redundant/conflicting roles.
- **No hardcoded user-facing strings:** is every new UI string going through the i18n catalog (no literal JSX/template text)? Includes aria-labels, placeholders, error messages, pluralized/templated text.
- **Pluralization & interpolation:** are plurals/gender handled via ICU/`Intl.PluralRules` (not `count + "s"`), and do interpolation placeholders match across all locale files?
- **Locale-aware formatting:** are numbers/dates/currency/units formatted via `Intl`/CLDR with explicit locale + currency, not hand-built strings or assumed `en-US`/`USD`? (cross-links #4 money/units correctness.)
- **RTL & expansion:** does layout use logical properties / direction-agnostic CSS, and tolerate ~30–40% text expansion and longer words without clipping/overlap? Mirrored icons where directional.
- **Responsive/edge layouts:** does it hold up at small/large viewports and long-content edge cases without loss of content or function? **The two criteria have different triggers and are easy to collapse into one:** **1.4.4 Resize Text** is text scaled to **200%**; **1.4.10 Reflow** is no two-dimensional scrolling at a **320 CSS px** viewport width (or 256 px height for horizontally-scrolling content), which is **400%** zoom on a 1280px screen. Cite the figure that belongs to the criterion — a fixed pixel width fails Reflow, not Resize Text.
- **Target size:** are interactive targets ≥24×24px (WCAG 2.2 2.5.8) with adequate spacing? `(verify)`.
- **Document language:** is `<html lang>` set/updated, and per-element `lang` on foreign-language runs?
- **Design fidelity vs. spec:** does the implementation match the design/spec for spacing, states (hover/focus/disabled/error), and content — flag silent deviations.

---

## #24 Process & collaboration

Scope: PR size & reviewability; commit atomicity & message hygiene; risk signaling in commits/PRs; ownership (CODEOWNERS); definition of done; agent-native parity.

### Key references

- **Conventional Commits 1.0.0** — https://www.conventionalcommits.org/en/v1.0.0/ (feat→MINOR, fix→PATCH, `!`/`BREAKING CHANGE:`→MAJOR).
  → mine: `type(scope)!: subject` + body + footer; types `feat`/`fix`/`docs`/`refactor`/`test`/`chore`/`perf`/`build`/`ci`; `!` or `BREAKING CHANGE:` footer signals SemVer-major. Machine-readable risk/intent → auto-changelog and release decisions (links #22).
- **Google Engineering Practices — "Code Review Developer Guide" (Small CLs; What to look for)** `(verify)`.
  → mine: prefer small, single-purpose changelists; review for design, functionality, complexity, tests, naming, comments; "approve when it definitely improves overall code health, even if not perfect."
- **SmartBear / Cisco code-review study** (10 months, 2,500 reviews, 3.2M LOC at Cisco) — smartbear.com "Best Practices for Peer Code Review".
  → mine: defect-detection density is highest **below 200 LOC** and falls off **above ~400 LOC**; best inspection rate **<300–500 LOC/hour** and within **60–90 min** before detection plummets (≈70–90% defect yield at that pace). Big PRs get rubber-stamped — size is itself a quality risk.
- **Tim Pope — "A Note About Git Commit Messages"** `(verify)`.
  → mine: imperative-mood subject ≤~50 chars, blank line, wrapped body explaining *why* not *what*; one logical change per commit. Atomic commits enable clean revert/bisect.
- **Chris Beams — "How to Write a Git Commit Message" (seven rules)** — https://cbea.ms/git-commit/ (50-char imperative subject, blank line, 72-wrapped body, why-not-how).
  → mine: the concrete subject/body rules; "If applied, this commit will <subject>." as the imperative test.
- **GitHub Docs — CODEOWNERS** `(verify)`.
  → mine: path-based required reviewers; ownership makes "who must approve this area" explicit and routes risk to the right people. Stale/missing CODEOWNERS = unowned blast radius.
- **Agent-native architecture (compound-engineering `agent-native-reviewer` prior art; "any action a user can take, an agent can too")** `(verify)`.
  → mine: parity check — new user-facing capabilities should also be reachable programmatically (API/CLI/tool), not UI-only, so agents and automation aren't second-class. (Project-specific principle; map to a reviewable check.)
- **AGENTS.md / Agentic AI Foundation (Linux Foundation, 2025-12)** — https://agents.md/ (see #22 for the doc-artifact side).
  → mine: industry grounding for treating agents as first-class contributors to the development process — the ecosystem now standardizes how repos onboard automated collaborators. Strengthens the agent-native-parity principle from "house rule" toward industry practice; the *docs* obligation lives in #22, the *process* stance (agents can do what contributors can do) lives here.
- **GitHub Docs — "Linking a pull request to an issue"** — https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue.
  → mine: a closing keyword (`close`/`closes`/`closed`/`fix`/`fixes`/`fixed`/`resolve`/`resolves`/`resolved`) only auto-closes the **single issue reference immediately following it**. A comma-separated list after one keyword (`Closes #12, #13, #14`) closes only #12 — #13/#14 still render as ordinary cross-referenced mentions (GitHub links and notifies on them), but carry no closing keyword of their own, so they stay open at merge. Each issue needs its own keyword (`Closes #12, closes #13, closes #14`, or one per line); this is a well-known, easy-to-miss GitHub parsing gotcha, not an obscure edge case.

### Tooling rules worth lifting

- **commitlint (`@commitlint/config-conventional`)** — `type-enum`, `subject-empty`, `subject-full-stop`, `header-max-length` (72), `body-leading-blank`, `footer-leading-blank` — enforce Conventional Commits. *(`@commitlint/config-conventional` `type-enum`: build, chore, ci, docs, feat, fix, perf, refactor, revert, style, test — verified.)*
- **gitlint** — `title-max-length`, `title-must-not-contain-word` (e.g. "WIP"), `body-min-length`, `title-imperative-mood` `(verify)` — Python-side commit hygiene.
- **Danger / Danger JS** — custom PR rules: warn on large diffs, missing tests for changed src, missing CHANGELOG entry, PR description present, no `fixup!`/`WIP` commits. `(verify)`.
- **GitHub branch protection / rulesets** — required reviews, required CODEOWNERS review, required status checks, linear history, signed commits, dismiss-stale-approvals. `(verify)`.
- **`pre-commit` framework hooks** — `no-commit-to-branch`, `check-merge-conflict`, `forbid-new-submodules`, `check-added-large-files`, conventional-commit hook — gate before push.
- **PR-size labelers** — `pascalgn/size-label-action` / GitHub `size/*` labels (XS–XXL by LOC) — make oversized PRs visible. `(verify)`.
- **`git-absorb` / autosquash (`--fixup`/`--autosquash`)** — keep history atomic when addressing review comments. `(verify)`.
- **`actionlint` / required-checks** — ensure CI/lint/test gates are part of "definition of done" enforcement, not optional.
- **CODEOWNERS validators** (e.g. `mszostok/codeowners-validator`) — detect unowned files, invalid owners, duplicate patterns — keep ownership real. `(verify)`.

### Reviewable heuristics (skill-checklist seeds)

- **PR size & focus:** is the PR small and single-purpose (roughly ≤~400 net LOC, one concern)? If it mixes refactor + feature + format churn, suggest splitting — mixed diffs hide bugs.
- **Atomic commits:** does each commit represent one logical change that builds and (ideally) passes tests on its own, enabling clean `revert`/`bisect`? No "fix typo"/"wip"/"address review" noise left in final history.
- **Commit message hygiene:** imperative-mood subject within length limit; body explains *why* and trade-offs, not a restatement of the diff; links the issue/ticket.
- **Conventional type & scope:** is the commit/PR typed correctly (`fix` vs `feat` vs `refactor`) — because it drives versioning and changelog?
- **Breaking-change signaling:** if the change alters a public API/contract/schema/config, is it marked breaking (`!` / `BREAKING CHANGE:`) and is the migration noted? Silent breaking changes are a top review failure.
- **Risk signaling:** does the PR description state blast radius, rollback plan, feature-flag status, and what was/wasn't tested? Risky areas (auth, money, migrations, concurrency) called out for closer review.
- ★ **Claims vs. evidence:** is every claim the PR makes checkable against evidence *in the diff*? "Fixes X" / "closes #N" wants a regression test that fails without the change; "faster" / "optimizes" wants a benchmark or profile, not an assertion; "no behavior change" / "pure refactor" wants the diff to be genuinely behavior-preserving (no logic quietly changed alongside the move). An unsupported claim is itself a finding — flag it and name the missing evidence rather than taking the description's word (generalizes the perf lens's profile-demand; cross #1 stated-intent, #15 perf, #17 tests).
- ★ **Closing-keyword syntax, one per issue:** when the PR body or a commit message links **more than one** issue with a closing keyword (`closes`/`fixes`/`resolves`, any tense), does **every** linked issue carry its **own** keyword — not a keyword followed by a bare comma/`and`-separated list? `Closes #12, #13, #14` only auto-closes #12; the rest silently stay open at merge. Correct forms repeat the keyword per issue (`Closes #12, closes #13, closes #14`, or one per line). Distinct from claims-vs-evidence above: this is a GitHub-parsing correctness check (does the stated linkage actually take effect), not a does-the-fix-have-a-test check — and it is the single most common way an AI-authored PR description silently under-delivers on "closes #A, #B, #C."
- **Ownership routing:** do touched paths have CODEOWNERS, and are the right owners requested? Unowned critical paths flagged.
- **Definition of done:** tests added/updated, docs/changelog updated, lint/type/CI green, no debug/console/commented-out code, no TODOs without tracked issues — all present before merge.
- **Reviewability aids:** PR description, screenshots/recordings for UI, and a self-review pass; large mechanical changes separated from logic changes so reviewers can focus.
- **No drive-by scope creep:** unrelated reformatting/renames bundled into a feature PR — flag to separate so the diff stays reviewable.
- **Structural vs. behavioral separation:** beyond "one purpose," are structure-only changes (renames, moves, extractions, formatting) kept in a *separate* commit/PR from behavior changes — even when both serve one feature — so each is independently reviewable and revertible? (Beck's tidy-first sequencing; the *economics* of when to tidy is #21.)
- **Acceptance-criteria traceability:** if a linked issue/ticket exists, does the PR deliver *no more* than it asked (no unrequested scope riding along)? The *no less* half (each requirement of a closed issue checked against the code) is **`#50`'s** since v0.19; this lens keeps the over-delivery half. An unlinked PR is a finding only when its scope and purpose aren't self-evident from the description — a self-describing change (typo fix, docs-only, tooling PR) needs no ticket; flag by *intent*, not mere absence of a link, so the signal stays on genuine under/over-delivery. This is **validation** (did we build the right thing), distinct from #1's "code matches the stated intent" and #29's decision soundness; the "no more" half cross-links checking-restraint.
- ★ **Agent-native parity:** does a new user-facing action also have a programmatic path (API/CLI/tool), and is it documented for automation — not UI-only?
- **Secrets / artifacts in commits:** no credentials, `.env`, large binaries, or generated files committed (links #14/#19).

---

## #50 Linked-issue requirements (diff-time)

> **Promoted v0.19; lens built this phase.** Field-driven: Brandon (2026-12-16) asked that the issue a pull request closes, comments included, be used as the change's scope, and D1298 now fetches those issues into every lens's first turn. No lens owns the item-by-item question that context makes answerable. `#24`'s acceptance-criteria heuristic names it, but that lens runs only when the PR body states verification results, and it carries the question as one bullet among twenty. The miss it targets is the one a code-only review cannot see: the change works, and it is not what was asked for.
>
> **G1 single-owner & boundary.** `#50` owns one question: **for each requirement the closed issue states, as its comments last refined it, that this pull request takes on, does the code at the head revision meet it?** It does **not** own:
>
> - **`#24 reviewing-pr-and-process-hygiene`**: closing-keyword syntax, unlinked PRs, and the *no more* half of traceability (unrequested scope riding along). `#50` is the *no less* half.
> - **`#1 tracing-correctness-and-invariants`**: whether the code that is there is correct. `#50` asks whether the requested behaviour is there at all; a requested behaviour that is present but buggy is `#1`'s.
> - **`#46 checking-doc-claims-against-code`**: sentences in the diff's own docs. `#50` reads the issue, which is not part of the diff.
> - **`#29 reviewing-decision-lifecycle`**: whether the issue asked for the right thing.
> - **`#11 checking-restraint`**: whether what was added beyond the ask is speculative.
>
> **Advisory by default.** Linking an issue does not prove the PR covers all of it: the issue may be split across several PRs, partly stale, or superseded by a later comment or another issue, and follow-up changes may be planned. So this lens's findings are optional (they never set the verdict) unless the repository's `REVIEW.md` says `review_issue_requirements: required`; `off` stops the lens. The lens still scopes before it judges (below), so an optional finding is one a reader can act on, not a guess.
>
> **Recall first.** An in-scope requirement the code visibly does not meet is a finding at any severity. A requirement the lens did not check against the code, or one the PR body defers, is not.

### Key references

- **GitHub Docs, "Linking a pull request to an issue"** — https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue `(verify exact claims before quoting)` → mine: a closing keyword (`closes`, `fixes`, `resolves`, any tense) links a PR to the issue it will close on merge; a bare reference or `Refs #N` does not. The closing keyword is the author's claim that the PR finishes the issue, so it is the trigger for this check, and a plain reference is not.
- **Orlena Gotel & Anthony Finkelstein, "An Analysis of the Requirements Traceability Problem" (ICRE 1994)** `(verify)` → mine: traceability is the ability to follow a requirement forward to what realises it; the common failure is the forward link that nobody checks after the requirement is written. The lens is that forward check for one PR.
- **ISO/IEC/IEEE 29148, Requirements engineering** `(verify)` → mine: a well-formed requirement is singular, verifiable and unambiguous; restating an issue's prose as singular, checkable items is the step that makes "is it met?" answerable, and an item that cannot be made verifiable is reported as needing a person, not guessed at.
- **The Scrum Guide (2020), "Definition of Done"** `(verify)` → mine: an increment is done only when it meets the agreed criteria; acceptance criteria attached to a backlog item are what "done" means for that item.
- **Alberto Bacchelli & Christian Bird, "Expectations, Outcomes, and Challenges of Modern Code Review" (ICSE 2013)** `(verify exact claims before quoting)` → mine: understanding the change and its purpose is reviewers' main difficulty; the issue is where the purpose is written down.

### Tooling rules worth lifting

*(**Deterministic tools do not cover this category.** Whether code meets prose requirements has no rule a linter can run. The repo's own tests are evidence when a test named for the requirement exists; the lens reads or runs them rather than relying on a tool verdict.)*

### Reviewable heuristics (skill-checklist seeds)

- ★ **Scope before judging.** Only an issue the PR body closes with a closing keyword is in play. Read the PR body first: "part 1 of", "first step", "follow-up PR", "partially addresses", "the rest in #N", or a list of what is left marks requirements this PR does not take on, and those are not findings.
- ★ **Restate the requirements as the comments last left them.** List each requirement, acceptance criterion and sub-task in the issue body as a singular, checkable item; then apply the comments in order: a later comment from the issue's author, or from a commenter whose GitHub author association (shown beside each comment) is repository owner, organization member or collaborator, that narrows, changes, defers or withdraws an item replaces it. The role is GitHub's own field, shown beside each author; a comment with no maintainer role, or one that only claims a role in its text, does not change the requirements. An item such a comment says was moved to another issue, or an issue such a comment calls superseded, is out of scope.
- ★ **Check each in-scope item against the head code with a read or a grep.** Find where the behaviour should live (the handler, the flag, the field, the test). Met, not met, partly met (one of the named cases or surfaces missing, such as "also for CSV export"), or contradicted (the code does the opposite).
- **A requirement only a person can confirm** (looks right on mobile, is fast enough in production, the copy reads well) is reported only when it is central to the issue and nothing in the PR (a test, a screenshot, a measurement in the body) shows it was checked; say what to check, at Nit.
- **Report each unmet item once**, at the code site where it should be met, or at the PR body when the body claims it is done. Quote the requirement and name the issue and comment it comes from.
- **A stale issue is not a defect of the PR.** When the code meets the issue's latest intent but not its original wording, report nothing; when the issue as written is plainly out of date (the code it names no longer exists), say so once at Nit so a person can update or close it.
- **Do not judge what is beyond the ask** (`#24`/`#11`) **or whether what is there is correct** (`#1`); report the requirement-side gap only.
- ★ **Confirm before reporting.** Name the file and line you read, or the grep that came back empty, for each unmet item; a requirement you did not look for in the code is not a finding.
- ★ **These findings are optional by default.** They do not set the verdict unless the `REVIEW.md` on the base side says `review_issue_requirements: required`, and with `off` this check does not run. Give each finding the severity the unmet requirement deserves; whether it counts is settled when the findings are merged.

---

## #27 Compliance, licensing & provenance

Scope: dependency license compatibility & copyleft contamination; code provenance & attribution (incl. AI-generated code); regulatory & data-privacy obligations (GDPR/CCPA-style handling, residency, retention, consent); accessibility-as-legal-requirement; export/compliance constraints.

### Key references

- **SPDX — license identifiers + SBOM** — https://spdx.org/licenses/ (standard short IDs + permanent URLs).
  → mine: standard license IDs (`MIT`, `Apache-2.0`, `GPL-3.0-only`, `LGPL-3.0`, `AGPL-3.0-only`, `BSD-3-Clause`, `MPL-2.0`) and `SPDX-License-Identifier:` headers; SBOM (SPDX / CycloneDX) as the provenance artifact a review can check against.
- **FSF "copyleft" guidance + Blue Oak / choosealicense.com**
  → mine: copyleft strength ladder — permissive (MIT/BSD/Apache-2.0) → weak/file-level (MPL-2.0, LGPL) → strong (GPL) → network/strong (AGPL). **AGPL triggers on *network interaction*, not just distribution** — the classic SaaS surprise: modifying AGPL software and offering it as a service obliges you to provide its source to users who interact with it. Apache-2.0 carries an explicit patent grant; GPLv2-only ↔ Apache-2.0 is a known incompatibility.
- **OpenChain / OWASP Dependency-Track + CycloneDX** `(verify)`.
  → mine: continuous SBOM-based license + vulnerability + policy monitoring; treat license policy as a gate, not a one-time audit. (Vuln side cross-links #18.)
- **GDPR (EU 2016/679) & CCPA/CPRA**
  → mine: lawful basis + consent, **data minimization**, purpose limitation, storage-limitation/**retention**, data-subject rights (access/erasure/portability), **data residency**/cross-border transfer, breach-notification timelines. Code that collects/stores/transfers PII must map to these (cross-links #14 PII handling, #16 telemetry).
- **REUSE Specification (FSFE)** — https://reuse.software/spec/ (`reuse lint` makes per-file SPDX+copyright machine-checkable).
  → mine: every file should declare copyright + SPDX license (header or `.license` sidecar); `reuse lint` makes provenance machine-checkable. A new source file with no license header is a provenance gap.
- **DCO (Developer Certificate of Origin) / `Signed-off-by` + AI-codegen provenance debates** `(verify)`.
  → mine: contributor attestation of right-to-contribute; the open question of attribution/licensing for AI-generated code and training-data provenance — at minimum, label AI-assisted contributions and run license/secret/IP checks on them as untrusted input.
- **Accessibility-as-law: ADA / Section 508 / EN 301 549 / EAA (EU 2019/882, in force 2025-06-28)**
  → mine: WCAG 2.x AA conformance is the de facto legal yardstick (cross-links #23) — a11y findings can carry legal, not just UX, weight.

### Tooling rules worth lifting

- **`license-checker` / `license-checker-rseidelsohn` (npm)** — enumerate dependency licenses; `--failOn` / `--onlyAllow` to block disallowed licenses (e.g. GPL/AGPL) in a permissive project. `(verify)`.
- **FOSSA / Snyk / WhiteSource(Mend) / Black Duck** — license-policy gates, copyleft/contamination alerts, attribution-report generation, IP-snippet matching. `(verify)`.
- **ScanCode Toolkit + ScanCode.io** — detect licenses/copyrights/origin in source (provenance), emit SPDX. `(verify)`.
- **`reuse lint` (REUSE)** — fail when files lack SPDX license + copyright headers. `(verify)`.
- **`pip-licenses` (Python) / `cargo-deny` (Rust) / `go-licenses` (Go) / `licensee` (GitHub's repo license detector)** — per-ecosystem license inventory + allow/deny lists; `cargo-deny` also bans yanked/duplicate/vuln crates. `(verify)`.
- **License-list match mode: evaluate the expression, never search its text.** Several of the tools above default to, or offer, a convenience partial/substring/case-insensitive-contains match mode (e.g. `pip-licenses --partial-match`) that tests a list entry against a package's *whole* reported license string. That string can be a compound SPDX expression, and its operators decide the answer: with `OR` the recipient chooses one of the licenses, with `AND` all of them apply (SPDX specification, license expressions annex).
  - **One rule for allow-lists and deny-lists:** `A OR B` is acceptable when at least one operand is; `A AND B` only when every operand is. An identifier with a `WITH` exception is an identifier of its own. So `GPL-3.0-only OR MIT` may pass an allow-list containing only `MIT` (the project takes it under MIT) and need not trip a deny-list containing `GPL-3.0-only`; `GPL-3.0-only AND MIT` must fail both.
  - **A tool that cannot evaluate expressions** must compare the whole string and send anything not listed to a person, so it fails closed. That holds up a harmless `OR` package until someone lists it, which is a cost, not a compliance gap. A substring match fails open: it lets `GPL-3.0-only AND MIT` through an `MIT`-only allow-list.

  Flag a substring-matched allow-list, a deny-list that compares whole strings and passes what it does not recognise, and a gate that treats `AND` like `OR`, wherever they appear — npm, Python, Go, Rust, or a hand-rolled equivalent (code-quality-atlas issues #487 and #1543). Do not flag a dual-licensed (`OR`) package that an expression-aware gate accepts; recording which license was chosen is an optional note.
- **Syft + Grype / Trivy / OWASP Dependency-Track** — generate SBOM (SPDX/CycloneDX) and run license **and** vuln policy; Trivy `--license-full` license scanning. `(verify)`.
- **DCO bot / `Signed-off-by` enforcement (`commit-msg` hook, GitHub DCO app)** — gate contributions on origin attestation. `(verify)`.
- **Secret scanners as provenance/compliance gate** — Gitleaks, TruffleHog, `detect-secrets` — block committed credentials/PII (overlaps #14) that create regulatory exposure.
- **Privacy/PII linters** — e.g. `semgrep` registry rules for PII logging / hardcoded keys; `eslint-plugin-no-secrets`; data-flow rules flagging PII to logs/3rd-party (overlaps #16/#25). `(verify)` exact rule ids.

### Reviewable heuristics (skill-checklist seeds)

- **New dependency license check:** does an added dependency (and its transitive tree) carry a license compatible with the project's distribution model? Block/strongly-flag GPL/AGPL pulled into a permissive or proprietary product.
- **License-check match mode:** if the diff adds or edits a dependency-license allow-list/deny-list or SBOM-policy gate, does it evaluate SPDX expressions, or fail closed when it can't? `A OR B` lets the recipient choose, so it is acceptable when at least one operand is; `A AND B` only when all are. A substring/"partial"/"contains" mode passes a disallowed license inside a combined expression (`GPL-3.0-only AND MIT` clearing an "MIT"-only allow-list): flag it as a compliance gap (cross-links #18 supply-chain). A tool that can't parse expressions must match the whole string and send anything unlisted to a person. A dual license such as `GPL-3.0-only OR MIT` that an expression-aware gate accepts under MIT is not a finding.
- **Copyleft contamination / linkage:** does the change *link* or *combine* with copyleft code in a way that triggers obligations (esp. AGPL over a network service)? Static vs. dynamic linking and "mere aggregation" matter — flag for legal if unsure.
- **License/attribution preservation:** are upstream license texts, copyright notices, and NOTICE files retained when vendoring/copying code? Removed attribution = violation.
- **Provenance of copied code:** does this diff include code pasted from Stack Overflow, a blog, another repo, or AI generation without attribution/license clarity? Treat as untrusted: verify license, run secret/IP scan, label it.
- **Per-file license header:** do new source files have an `SPDX-License-Identifier` + copyright (REUSE)? Missing header = provenance gap.
- **PII data-flow:** does new code collect, store, log, or transmit personal data? If so — lawful basis/consent present, **minimized** to what's needed, not logged in plaintext, and not sent to a third party/region without basis (cross-links #14, #16, #25).
- **Retention & deletion:** is there a retention limit and an erasure path for new personal data (right-to-be-forgotten), or does it accumulate indefinitely?
- **Data residency / cross-border:** does the change move PII to a new region, vendor, or third-party model (incl. LLM APIs) — is that transfer permitted and documented? (cross-links #25 PII-to-model.)
- **Consent & purpose:** for new tracking/telemetry/analytics, is consent gating in place and is use limited to the stated purpose? No silent expansion of data use.
- **Accessibility-as-legal:** for regulated/consumer surfaces, does the change keep WCAG 2.x AA conformance (cross-links #23) given its legal weight?
- **Export / sanctions / crypto constraints:** does new cryptography, or distribution to restricted regions, hit export-control or compliance obligations? Flag for review (don't assume).
- **SBOM currency:** if dependencies changed, is the SBOM / license inventory regenerated so provenance stays accurate?

---

## #29 Decision lifecycle

Scope: decisions reviewed *as they are made* — adoption / build-vs-buy / technology selection; lock-in & exit cost; the decision record (ADR) and whether its assumptions still hold; revisit-triggers; planned retirement / deprecation / sunset. The **decision-time** review shape (see [`../decision-time-review-shape.md`](../decision-time-review-shape.md)): the artifact under review is an ADR / RFC / adoption PR / deprecation plan, not a diff of implementation code.

### Key references

- **Michael Nygard — "Documenting Architecture Decisions" (2011)** — the ADR format (context · decision · status · consequences); status proposed/accepted/superseded.
  → mine: a non-obvious or hard-to-reverse choice needs a recorded *why*, not just the *what*, so the next engineer inherits the reasoning; an accepted-but-unrecorded decision is unowned debt.
- **ThoughtWorks Technology Radar — Adopt / Trial / Assess / Hold rings** — https://www.thoughtworks.com/radar/faq (`verify` ring definitions).
  → mine: a technology's position is a *lifecycle* state, not a one-time yes/no; **Hold** = "don't start anything new with this." Selection should name where the chosen tech sits and where it's heading (rising vs. EOL).
- **Jeff Bezos — one-way vs. two-way door decisions (2015 Amazon shareholder letter)** `(verify)`.
  → mine: match scrutiny to reversibility — two-way doors (cheap to undo) decide fast and light; one-way doors (expensive to reverse) demand a recorded decision and an exit plan.
- **RFC 8594 — The Sunset HTTP Header Field (2019)** — https://www.rfc-editor.org/rfc/rfc8594 ; **RFC 8631** link relations (`deprecation`/`sunset`).
  → mine: deprecation is a *planned, dated* activity — signal end-of-life with a date and a migration path, not a silent removal discovered later as dead code.
- **Build-vs-buy / Total Cost of Ownership frameworks** `(verify)`.
  → mine: the bulk of a dependency's cost is *post-adoption* (integration, maintenance, eventual exit), so "we need it" is not a justification; "we weighed stdlib / a few lines / lib A / build, and chose X because…" is.
- **Vendor lock-in & reversible-exit literature** `(verify)`.
  → mine: exit cost can rival annual spend; the mitigations to check for are a **portability boundary/adapter** and **data exportability** — is the dependency silently load-bearing-and-irreplaceable?
- **Azure Well-Architected Framework — architecture decision records & maintenance** `(verify)`.
  → mine: periodically scan *accepted* ADRs for outdated or contradicted decisions; a stale decision log is worse than none. Decisions should name the assumptions and the conditions that reopen them.
- **Keep a Changelog — `Deprecated` / `Removed` sections** — https://keepachangelog.com/ .
  → mine: deprecation and removal are first-class, announced events with a window, not surprises.

### Tooling rules worth lifting

- **`adr-tools` / Log4brains / MADR templates** — scaffold and index ADRs; make "is there a decision record for this non-obvious choice?" mechanically checkable. `(verify)`.
- **`endoflife.date` (API) / `deps.dev` / OSV `(verify)`** — machine-readable lifecycle & maturity signals for an adopted dependency/runtime (is it approaching EOL?).
- **Dependency-weight inspectors — `npm why` / `cargo tree` / `pipdeptree` / `dependency-review-action`** — surface the transitive weight a new dependency drags in (part of adoption cost; cross #18).
- **API-deprecation encodings — `Deprecation`/`Sunset` response headers (RFC 8594/8631), OpenAPI `deprecated: true`, GraphQL `@deprecated(reason:)`** — put planned retirement into the contract (cross #13).
- **License / portability scanners (FOSSA, Snyk)** — flag proprietary / copyleft surface that raises exit cost and lock-in (cross #27).
- **Renovate/Dependabot with EOL feeds** — flag an adopted technology entering end-of-life so the retire decision is triggered, not missed.

### Reviewable heuristics (skill-checklist seeds)

- **Adoption justification recorded:** for a new dependency / framework / platform, is there a rationale weighed against the cheaper options (stdlib, a few lines, an existing in-house capability, a smaller library)? "We need X" is not a justification; an evaluated A/B/build comparison is.
- **Right-sizing (build-vs-buy):** does the chosen option's weight match the need? A 40-dependency framework for one screen, or a hand-rolled implementation where a maintained library exists, both warrant a second look (cross #11 restraint, #18 deps).
- **Lock-in & exit cost assessed:** is the cost of *leaving* considered — is data exportable, is the integration behind a portable boundary/adapter, or is this a one-way door into proprietary surface that's expensive to reverse?
- **Reversibility matched to scrutiny:** is this a two-way door (cheap to undo → decide fast) or a one-way door (expensive to undo → demand a recorded decision and an exit plan)? Flag heavy process on trivial reversible calls, and casual adoption of irreversible ones.
- **Decision record present & complete:** for a non-obvious choice, is there an ADR capturing context, options considered, decision, and consequences — the *why*, not just the *what*?
- **Assumptions stated and still valid:** does the decision name the assumptions it rests on (load, team size, vendor support, scale)? On revisit, do they still hold — or has a premise expired, making the decision stale debt?
- **Revisit-triggers named:** does the record state the conditions that should reopen it ("revisit if write volume > 10k/s"; "if the vendor drops Kafka")? A decision with no trigger rots silently.
- **Retirement planned on a schedule:** when something is deprecated, is removal *planned and clocked* — a `Deprecation`/`Sunset` header or `deprecated` marker, a sunset date, a consumer-migration path, and a tracked removal ticket — rather than left to surface later as dead code (cross #1, #13)?
- **Vendor adopt/exit symmetry:** does adopting a managed service / SaaS / model API record how we'd migrate off (second source, abstraction seam), so it isn't silently irreplaceable?
- **Escalate the governance slice:** build-vs-buy *TCO*, procurement, and contract terms are business calls — surface them with evidence and **escalate to humans**; detect and flag, don't adjudicate (cross #27, the G8 boundary).

---

## #39 Decision-record currency

Scope: a `shape: repo` scheduled sweep over decision records **already in the repository** (a `docs/adr/` or `docs/decisions/` directory, RFCs, design-doc archives) — the periodic-audit companion to #29's authoring-time review. #29 asks "is this decision, as it is being made, sound and recorded?"; #39 asks "of the decisions already recorded, which ones has time invalidated?" Same underlying concern (Nygard ADRs, revisit-triggers, the Azure Well-Architected periodic-scan practice already cited under #29) reviewed at a different cadence and against different evidence — a point-in-time record vs. the repo's current state.

### Key references

- **Michael Nygard — "Documenting Architecture Decisions" (2011)** (see #29) — the `status` field (proposed/**accepted**/**superseded**/deprecated) is the machine-checkable hook a sweep needs: an ADR still marked `accepted` while a later, contradicting ADR exists with no `Supersedes`/`Superseded-by` link is a currency defect, not just a documentation nicety.
  → mine: a sweep's first, cheapest check is internal consistency of the status field graph across all records, before any judgment about real-world drift.
- **Azure Well-Architected Framework — architecture decision records & maintenance** *(already cited under #29; verified 2026-07-06)* — documents the ADR log as an append-only record with a `Proposed`/`Accepted`/`Superseded` status field and a supersede-and-link pattern; it does **not** itself prescribe a periodic re-scan cadence.
  → mine (extrapolation, not a direct WAF claim): treating "revisit the ADR log" as a *scheduled* activity — the same posture as the suite's other repo-shaped audits — is this lens's own inference from the status-field/supersede-link model, consistent with WAF's structure but going beyond what it explicitly recommends.
- **ThoughtWorks Technology Radar — Adopt / Trial / Assess / Hold** (see #29) — a technology's ring position changes over time (rising, or moving toward **Hold**).
  → mine: an ADR that adopted a technology now sitting on `Hold` or nearing end-of-life is a currency signal a sweep can check against an external feed, independent of any human noticing.
- **RFC 8594 — Sunset HTTP Header Field** (see #29) — deprecation is a *dated* activity.
  → mine: applied to the record itself: a revisit-trigger with no date or measurable condition ("revisit periodically" vs. "revisit if write volume > 10k/s") can't be swept for currency at all — the sweep's first finding on many repos will be "no checkable trigger was ever recorded."
- **`endoflife.date` (API) / Renovate's `endoflife-date` datasource** (see #33) — machine-readable lifecycle signals for an adopted runtime/dependency.
  → mine: cross-referencing an ADR's named technology against an EOL feed turns "has this decision aged out" from a manual re-read into a checkable signal.

### Tooling rules worth lifting

- **`adr-tools` / Log4brains / MADR templates** (see #29) — the same indexing tools that scaffold ADRs also enumerate the full set a sweep needs to walk; several ship a `status` field a script can grep. `(verify)`
- **`endoflife.date` API / Renovate `endoflife-date` datasource** — feed an ADR's named technology through to surface EOL/near-EOL adoption decisions with no recorded revisit.
- **Dependency-manifest diffing (`npm ls`, `pipdeptree`, `cargo tree`, `go list -m all`)** — cross-reference an ADR's "we adopted X" claim against whether X is still a live dependency; its quiet disappearance with the ADR still `accepted` is an undocumented reversal.
- **Git blame / last-modified on the ADR directory** — a purely mechanical staleness proxy (an ADR untouched for years next to heavy churn in the area it governs) worth surfacing as a prompt to re-read, not a verdict on its own.

### Reviewable heuristics (skill-checklist seeds)

- **Status-graph consistency:** does any decision record's status contradict another's — two `accepted` records making incompatible choices with no `supersedes`/`superseded-by` link between them — or is a record marked `accepted` for a choice the codebase has visibly reversed (the named technology is no longer a dependency, no longer referenced in config/infra)?
- **Revisit-trigger condition plausibly met:** where a record names a concrete, checkable revisit condition (a scale threshold, a team-size figure, a vendor-support date), does anything visible in the repo (config, infra manifests, dependency graph, `CODEOWNERS` size) suggest that condition may now hold — flagged as "revisit due," not resolved unilaterally?
- **No checkable revisit-trigger recorded:** does the record state only a vague "revisit periodically" with no date or measurable condition — the base case the sweep can't check further, worth flagging once per record rather than silently skipping?
- **Adopted technology now EOL or on Hold:** does a record's chosen dependency/framework/platform appear on an end-of-life feed, or would the adoption read as `Hold` on a technology-radar-style scale today, with no revisit noted since?
- **Orphaned or contradicted record:** is a decision record referenced by nothing else in the repo (no code, config, or doc still implements what it decided) and left `accepted` rather than marked `superseded`/`deprecated` — a stale entry cluttering the log worse than an absent one?
- **Stalled proposed record:** is a record left in `proposed` status for a long time with no resolution — neither accepted nor rejected — while downstream work proceeds as though it were settled? A decision that never closes is its own currency defect, distinct from an accepted one going stale.
- **Duplicate or conflicting record identifiers:** do two records share the same ID, or does the archive's own index/table-of-contents omit a file present on disk? A drifted index means the sweep itself may be walking an incomplete set — surface it as a scan-reliability finding, not a decision-content one.
- **Silent supersession (naming-only, no cross-reference):** does a newer record's title/content clearly replace an older one's subject, but neither carries a `supersedes`/`superseded-by` field linking them — a convention followed in spirit but not in the machine-checkable field the rest of this sweep depends on?
- **Trigger condition not checkable from repo signals at all:** does a record's revisit-trigger name a real, specific condition, but one that lives outside anything a repo scan can see (e.g. "revisit when the vendor announces EOL," "revisit after next security audit")? Distinguish this from "no trigger recorded" — the record did its job; the sweep's evidence sources simply can't evaluate this one, so flag it as unverifiable-from-repo rather than silently treating it the same as a missing trigger.
- **Escalate the judgment call, don't resolve it:** a plausibly-met revisit-trigger or an EOL adoption is evidence a human should re-open the decision, not a verdict that the original choice was wrong — report the signal and route to the decision's owner (cross #29, the G8 boundary), never assert the ADR should be reversed.

---

## #33 Install, upgrade & configuration experience

Scope: the experience of a *consumer* adopting, configuring, and upgrading this software — distinct from #29 (our own decision to adopt a dependency) and from end-user product UX. First-run install/setup friction & undocumented prerequisites; configuration ergonomics (safe defaults, schema validation, fail-fast actionable errors, backward-compatible keys); version-upgrade & migration smoothness — especially whether a consumer *or a code agent* can complete and verify the upgrade from the docs alone; deprecation windows and downgrade/rollback paths. The *adopter*-facing half of #22 (docs), #13 (contract), and #26 (config), pulled together as one reviewable experience. Natural shape `diff`, design-capable (a proposed config schema or upgrade flow reviews the same way before code exists); a whole-repo "is this project pleasant to adopt" audit arm is a noted follow-up.

### Key references

> Web-verified 2026-06-16. The full per-topic synthesis (ISO models, break-detection tooling, codemod ecosystems, deprecation policies, distribution lifecycle, prior-art reconciliation, and a net-new-angle inventory) lives in `adopter-experience-cluster.md`; this section carries the curated head that the lens is built from.

- **Twelve-Factor App — III. Config / X. Dev-prod parity** — https://12factor.net/config (open-sourced Nov 2024)
  → mine: config strictly separated from code and injected via the environment; a new *required*, environment-specific setting with no safe default is adoption friction; an `if env == "prod"` branch widens the parity gap and escapes CI.
- **Semantic Versioning 2.0.0** — https://semver.org
  → mine: the machine-readable promise that lets a consumer — and Renovate/Dependabot, and an agent — tell a safe patch/minor from a breaking major. A break under a non-major bump silently breaks every *automated* upgrade. Caveat: a `0.y` *minor* bump is itself a break that `^0.y` ranges may still auto-pull.
- **Keep a Changelog + Conventional Commits 1.0.0** — https://keepachangelog.com , https://www.conventionalcommits.org/en/v1.0.0/
  → mine: the categorized changelog + the `feat!:`/`BREAKING CHANGE:` footer are the migration metadata auto-release and an agent read; a diff removing public surface with no `!`/footer ships as a non-major bump — a versioning bug. A *rename* needs an upgrade instruction, not just a line (cross #22).
- **Rich Hickey — "Spec-ulation" (2016)** — https://github.com/matthiasn/talk-transcripts/blob/master/Hickey_Rich/Spec_ulation.md
  → mine: the accretion rubric — *relax a requirement* / *strengthen a promise* / *add a name* = safe; *require more* / *promise less* / *remove or rename* = break. A language-agnostic break test that covers data formats and behaviors, not just signatures.
- **Hyrum's Law** — https://www.hyrumslaw.com
  → mine: with enough users, *all observable behaviors* get depended on — so CLI flags, exit codes, env vars, output/serialization format, log lines, file layout, and grep-able error strings are part of the contract a compiler does not guard (the highest-yield break blind spot).
- **ISO/IEC 25010:2023 — product quality model** — https://www.iso.org/obp/ui/en/#!iso:std:78176:en
  → mine: the 2023 revision renamed Portability→**Flexibility** (installability, replaceability, adaptability, scalability as *peers*) and put **co-existence + interoperability** under **Compatibility** — naming installability/replaceability/co-installability as distinct adopter properties (the reconciliation that reopened this surface; see `adopter-experience-cluster.md` §10).
- **Codemod & migration tooling** — jscodeshift, **OpenRewrite** (`rewriteDryRun`), Rust `cargo fix --edition` (migrates, then prints what it can't fix), Angular `ng update` schematics, `npx @next/codemod upgrade`, React codemods — https://docs.openrewrite.org/concepts-and-explanations/recipes
  → mine: ship the upgrade as *runnable, dry-run-able* tooling, not prose; an automated migration turns a version bump into a step a consumer or agent runs and diffs. Cautionary: `2to3` shows automation can't rescue a big-bang break across an incompatible runtime — expand/contract + dated-version-with-dry-run exist to avoid that cliff.
- **Stripe — `upgrade-stripe` Agent Skill + `.well-known/skills/index.json`** — https://docs.stripe.com/building-with-ai `(verify exact index contents)`
  → mine: the agent-runnable-upgrade exemplar — a vendor ships a *machine-discoverable* skill that drives the migration and a cross-component sync checklist; the upgrade is something an agent can find, run, and verify, not just read.
- **RFC 9745 (Deprecation header, 2025) / RFC 8594 (Sunset) / RFC 8631 (links) + runtime deprecation warnings** — https://www.rfc-editor.org/rfc/rfc9745.html
  → mine: deprecation is a dated, signposted activity that names the replacement *at the point of use* (`@deprecated`, `#[deprecated(note)]`, `Deprecation`/`Sunset` headers), passing through a warning tier *before* an error/removal tier, giving a migration window instead of a surprise broken build (cross #29).
- **Adopter DX / "time to first success"** — DevEx, ACM Queue 21(2), 2023 https://dl.acm.org/doi/10.1145/3595878 ; TTFHW https://www.moesif.com/blog/technical/api-product-management/What-is-TTFHW/
  → mine: the highest-leverage adoption metric is steps-to-first-working-result; a diff adding a step/gate/undocumented prerequisite to the clone→first-success path is a DX regression. (Adopter DX is diff-visible and in scope; contributor-DevEx-as-a-metric stays out — see `adopter-experience-cluster.md` §10.)
- **Config-as-schema / fail-fast validation** — pydantic-settings https://docs.pydantic.dev/latest/concepts/pydantic_settings/ ; envalid/znv/convict/zod (JS), viper/envconfig (Go), CUE, Dhall, HCL `validation {}`
  → mine: validate config at startup against a declared schema (`extra='forbid'` rejects typo'd keys) and fail with a message naming the offending key *and the fix* — not a deep stack trace, not a silent wrong default surfacing three steps later (cross #26).
- **Reproducible & idempotent install** — Reproducible Builds (`SOURCE_DATE_EPOCH`) https://reproducible-builds.org/specs/source-date-epoch/ ; Ansible/Molecule idempotency (run-twice ⇒ `changed=0`); npm install-script default-off (2026) `(verify rollout)`
  → mine: a consumer's install/setup should be reproducible (lockfiles + pinned toolchains → identical bytes) and idempotent (safe to re-run, no clobber); an installer's lifecycle scripts are a code-execution/supply-chain surface (cross #18, #19).
- **AGENTS.md (Agentic AI Foundation / Linux Foundation, Dec 2025)** — https://agents.md , https://github.blog/ai-and-ml/github-copilot/how-to-write-a-great-agents-md-lessons-from-over-2500-repositories/
  → mine: the "README front-door for agents" — exact build/test/lint/run commands with flags, nearest-file-wins in a monorepo; a project an agent can adopt/upgrade is one whose setup is captured as runnable commands, not tribal knowledge (cross #22, #24).

### Tooling rules worth lifting

- **Fresh-install / quickstart CI job** — start from a clean checkout / empty container and run *only* the documented install + quickstart (`npx`, `pipx run`, `docker run`), so an undocumented prerequisite or rotted quickstart fails CI not the adopter; executable-README harnesses (`cargo test --doc` via `include_str!`, Python `doctest`, **phmdoctest**, **markdown-doctest**, **mdsh**, **cram**).
- **Config-schema validators** — **pydantic-settings** (`extra='forbid'`), **confuse** (Python), **envalid** / **znv** / **convict** / **zod** (JS/TS), **viper** + **kelseyhightower/envconfig** (Go), **`cue vet`** / **Dhall**, **HCL `validation { condition, error_message }`** — validate at startup, surface unknown/missing keys with actionable messages. `(verify)`
- **API/ABI break detectors (CI gate)** — **`cargo-semver-checks`** / **`cargo-public-api`** (Rust), **`@microsoft/api-extractor`** + **`@arethetypeswrong/cli`** (TS), **`griffe check`** (Python), **`apidiff`/`gorelease`/`go-apidiff`** (Go), **`japicmp`/`revapi`** (Java), **.NET `EnablePackageValidation`**, **`elm diff`** (compiler-enforced semver) — catch a consumer-facing break and assert the version bump matches it.
- **Migration / codemod runners** — **jscodeshift**, **ts-morph**, **OpenRewrite** (`rewriteDryRun`), **Rector** (PHP), **`cargo fix --edition`**, **`go fix`** / **`gofmt -r`**, **`pyupgrade`** / **`ruff check --fix`** (classifies safe vs unsafe fixes), **`ng update`**, **`@next/codemod`**, **`kubectl convert`** — distribute the upgrade as a command the consumer/agent runs and diffs.
- **Packaging-shape & distribution validators** — **publint**, **`@arethetypeswrong/cli`**, **package-json-validator**, **Knip** (dead files/deps/exports before publish), **`vsce`** (VS Code manifest), **`mcpb`** (MCP bundle manifest: capabilities/permissions/config); registry deprecation via **`npm deprecate`** (reversible) vs `unpublish`/`yank`. `(verify)`
- **Provenance / supply-chain on publish & install** — **`npm publish --provenance`** + Trusted Publishing (OIDC, GA 2025) with **`npm audit signatures`** / **slsa-verifier** verify; **`npm ci --ignore-scripts`** + **`can-i-ignore-scripts`**; **`pip --require-hashes`** + `pip-compile --generate-hashes`; **`cargo build --locked`**; **`go mod verify`** (cross #18). `(verify)`
- **Reproducible-install / idempotency gates** — **hadolint** pin rules **DL3008**/**DL3013**/**DL3016**/**DL3018**/**DL3028** (+ footprint **DL3009**/**DL3015**/**DL3059**); **ShellCheck** **SC2039**/**SC2086** + `shell=sh`; **Molecule `idempotence`** / **`ansible-lint`** (run-twice ⇒ no change); pinned toolchains (`rust-toolchain.toml`, `mise.lock`, `.nvmrc`); **`.gitattributes` `eol=lf`**; **`docker buildx --platform`**. `(verify exact DL numbers)`
- **Deprecation surfacing & EOL** — runtime warnings (`util.deprecate`, Python `DeprecationWarning`, `@deprecated`, `#[deprecated]`, `[Obsolete]`), `Deprecation`/`Sunset` HTTP headers, OpenAPI `deprecated: true`; linters **`staticcheck SA1019`** (Go), **`@typescript-eslint/no-deprecated`**, **`javac -Xlint:deprecation`/`jdeprscan`**; **endoflife.date** API + Renovate `endoflife-date` datasource (don't pin to an EOL release). `(verify IDs)`
- **Release + upgrade-notes automation** — **release-please** / **changesets** / **git-cliff** with a `BREAKING`/`Migration` section keyed off Conventional Commits; **Renovate `automerge`** scoped by update-type (auto-merge clean patch/minor, hold majors) — the workflow a well-versioned project *enables* for its consumers (cross #22, #24).

### Reviewable heuristics (skill-checklist seeds)

- **Install from scratch still works:** following only the documented steps from a clean checkout / empty environment, does setup succeed — no undocumented prerequisite, no manual step the change silently introduced? A new setup step with no installer or doc update is an adoption regression (cross #22 README front-door).
- ★ **Upgrade is mechanical and hand-off-able:** can a consumer move from the previous version to this one by following a single documented path — ideally a codemod / `migrate` command (dry-run-able, idempotent), otherwise a copy-pasteable checklist — without reverse-engineering the diff? A rename/move/removal of a consumer-facing knob needs an automated migration or an explicit "to upgrade: …" note, not just a changelog line — *and* a verification step (tests green / build passes / re-run diff empty) an agent can run to confirm a clean result. This is the gap between a version bump an agent can complete-and-verify and one a human must babysit.
- **Breaking changes are signaled and versioned (the whole contract):** is every consumer-facing break — not just typed API, but CLI flags, exit codes, env vars, config keys *and their semantics*, default values, output/serialization format, log format, file/dir layout (the Hyrum's-law surface) — reflected in a SemVer-major bump and called out as `BREAKING` with before→after, so SemVer-aware tooling and agents can gate on it (cross #13, #24)? A break under a patch/minor bump auto-merges into consumers.
- **Config is validated, fail-fast, and actionable:** is new configuration validated at startup against a schema (unknown keys rejected, not silently ignored), failing with a message that names the offending key *and the fix* — not a deep stack trace, not a silent wrong default that surfaces much later (cross #26)?
- **Existing config keeps working or is migrated:** does a current adopter's existing configuration still load after this change — new keys optional with safe defaults, no silent semantic change to an existing key — or is there an automatic migration and a clear rename/alias path?
- **Safe defaults; zero-config common case:** does the change work out of the box for the common case with little or no configuration, keeping new complexity behind optional knobs and making each new default the secure one, rather than requiring the adopter to set several values before first success (cross #11 restraint — a new *required* knob is the friction to question)?
- **Time-to-first-success stays low:** does the quickstart still get a new adopter to a working result in a few steps, and does this change avoid adding a required step, gate, or credential to that path? Prefer a quickstart that runs in CI so it cannot rot (cross #22 runnable example).
- **Deprecate, don't yank:** is a removed or renamed consumer surface kept working for a deprecation window — with a runtime warning that names the replacement at the point of use and a stated removal version/date — rather than removed in place (cross #29 retirement-on-a-schedule)?
- **Install / setup is idempotent and reproducible:** is the installer / `init` safe to re-run — guard every append/create so a second run is a no-op, no clobbering the consumer's own edits — and does it install from a committed lockfile with a pinned toolchain so two adopters get identical bytes? An `init` that overwrites customizations on re-run, or a `>>`/`tee -a` with no "already present?" guard, is a trap.
- ★ **Version vs. changelog/bump are consistent:** does the proposed version bump and the changelog (and the Conventional-Commit `!`/footer) actually match the break surface in the diff? A correctly-implemented but mis-versioned change still mis-drives downstream automation (cross #24).
- ★ **No co-existence / co-installability collision:** does the change hardcode a port, host path, temp-file name, or global resource that collides with another instance/app on the same host, or add a dependency with an unsatisfiable peer/transitive constraint (resolved only via `--legacy-peer-deps`/`--force`)? (catches "breaks a system that already has X installed".)
- **Config precedence is documented and unsurprising:** when a setting can come from defaults/file/env/flags, is the precedence documented and does the higher layer actually win? (catches "env var silently ignored because the file set it".)
- **Upgrade has a downgrade / rollback path:** if the upgrade goes wrong, can a consumer return to the prior version — is the config/data/wire format forward-and-backward compatible across one version (expand/contract; Schema-Registry-style compatibility), or is it a one-way door with no downgrade (cross #20, #29)?
- **Setup and migration failures are diagnosable, not half-applied:** when install or migration fails, does it say what failed and how to recover, and avoid leaving a half-migrated, wedged state (cross #2 silent failures)?
- **Install path is portable and doesn't execute surprises:** do setup scripts avoid single-OS/arch/shell assumptions (GNU-only `sed -i`/`readlink -f`, hardcoded `#!/bin/bash` or `/usr/local`, CRLF, an assumed locale/timezone), and does the install avoid (or justify) lifecycle scripts that run untrusted code (cross #18 supply-chain)?
- **Distribution metadata & teardown are clean:** for a published package/plugin/extension, are `engines`/`requires-python`/compat fields truthful, the manifest valid with minimal/declared permissions, the README registry-renderable, retirement done via deprecate (not silent unpublish), and is enable/disable/**uninstall** reversible with no orphaned files/state? (the distributable-artifact lifecycle; this repo's own `plugin.json`/`atlas-init` are reviewable here.)
- **Agent-followable onboarding:** if the repo carries an `AGENTS.md`/`CLAUDE.md`, does this change keep its build/test/lint/run commands exact and accurate (nearest-file-wins in a monorepo) so an agent can set up/upgrade from it without tribal knowledge (cross #22 docs drift)?
- ★ **The consumer path was actually exercised:** for a tool, plugin, template, or library, was the install/upgrade run against a real sample consumer (a fresh-adopter dry run), not only unit-tested in-repo? The smoothest adoptions come from dogfooding the exact path a new adopter — or their agent — will take.

---

## Open threads   (gaps / mis-placements / sub-topics worth deeper research)

- **Citation status (was a gap):** the standards spines and high-traffic tool IDs are now **web-verified (2026-06-09)** — WCAG 2.2 SCs (2.4.11, 2.5.8, 1.4.3), axe-core / jsx-a11y rule ids, Conventional Commits + commitlint, the SmartBear/Cisco review-size numbers, Diátaxis, ADR, Keep a Changelog, SPDX/AGPL, REUSE, EAA (2025-06-28), GDPR. Residual `(verify)`: some SonarQube squids and formatjs/i18next/html-validate plugin rule names — confirm at skill-build time.
- **#21 ↔ #15/#6 overlap.** Cyclomatic/cognitive complexity and god-modules appear here (as change-amplification proxies), in #6 (local readability), and #12 (architecture). The *maintainability* lens is specifically VCS-aware (churn × complexity, change-coupling, bus factor) — worth carving out as the distinguishing behavior so it doesn't collapse into generic complexity linting.
- **#22 ↔ #7 boundary.** "Comment rot" lives in #7 (comments) but doc-drift detection (docstring-vs-signature, example rot) is here. Suggest: #7 = in-code why-not-what; #22 = external/structured docs + ADR/changelog/runbook. Tools like `darglint`/`eslint-plugin-jsdoc` straddle both.
- **i18n money/units genuinely double-booked (#23 ↔ #4).** The *formatting* facet (Intl/CLDR, locale-aware output) is here; the *arithmetic correctness* facet (precision, overflow, currency math) is #4. The taxonomy already cross-links this; a single skill may need to own both ends to avoid a seam.
- **AI-generated-code provenance (#27) ↔ #25.** Provenance/attribution/licensing of AI output sits in #27; prompt-injection and output-validation sit in #25. A reviewer checking an AI-authored PR needs both lenses at once — candidate for a combined "AI-contribution review" behavior.
- **Privacy/telemetry is triple-booked** (#27 regulatory, #16 observability/logging-no-PII, #14 PII handling). The taxonomy's own residual-candidates note flags this. For the skill suite, recommend one PII-data-flow check that all three reference rather than three partial ones.
- **Agent-native parity (#24)** is a project-specific principle with thin external prior art (mainly the in-repo `agent-native-reviewer`). Worth deeper sourcing or treating as a house rule rather than an industry-standard heuristic. **Update (2026-06-12): partially sourced** — AGENTS.md (OpenAI 2025-08, stewarded by the Linux Foundation's Agentic AI Foundation since 2025-12) gives the *agent-facing docs* half industry-standard grounding (now filed in #22 + #24). The parity principle itself ("any user action is agent-reachable") remains a house stance, but the direction of the ecosystem supports it.
- **"Definition of done" and SLO/error-budget framing** straddle process (#24) and observability (#16); the taxonomy notes this. Decide whether DoD is a checklist owned by #24 that *includes* observability gates, or a cross-cutting meta-check.
- **Legal calls exceed an agent's authority.** Several #27 heuristics (copyleft linkage, export control, data-residency legality) should *flag for human/legal review* rather than assert a verdict — the skill design should encode that escalation, not pretend to adjudicate.
