# Research — Cluster V: The system around the code (Verification & Supply)

> Part of code-quality-atlas phase-1 research (see ../taxonomy.md). Generated 2026-06-09 via web research from the main loop. Citations verified except where marked `(verify)`. Mirrors the section structure of [cluster-1-correctness.md](cluster-1-correctness.md).

---

## #17 Test quality & coverage

### Key references

- **Mike Cohn — *Succeeding with Agile* (the Test Pyramid)** → mine: more fast unit tests, fewer slow e2e; the cost/speed/stability gradient by test level.
- **Kent C. Dodds — "The Testing Trophy" (2018)**, building on **Guillermo Rauch — "Write tests. Not too many. Mostly integration."** → mine: integration tests give the best ROI — they test units collaborating without e2e fragility. The modern counter to a unit-heavy pyramid; use it to resist *both* over-mocked unit tests and over-heavy e2e.
- **Michael Feathers — *Working Effectively with Legacy Code*** → mine: "legacy code is code without tests"; seams, characterization tests, and **testability as a design property** (if it's hard to test, the design is the problem).
- **Claessen & Hughes — "QuickCheck: Lightweight Tools for Random Testing of Haskell Programs" (ICFP 2000)** → mine: **property-based testing** — assert invariants over generated inputs; the trio of *generators + properties + shrinking*. Ported as Hypothesis/fast-check/jqwik.
- **Mutation testing (PIT, Stryker, mutmut, cargo-mutants)** → mine: a **coverage-quality** signal — does the suite actually *catch injected bugs*? High line coverage + low mutation score = weak assertions. Cheapest and highest-signal on **pure, deterministic, fast-to-test** units (no I/O), where a run is minutes and surviving mutants are an exact list of unasserted behavior — there, prefer running the tool over only intuiting it.
- **"Test behavior, not implementation" (Dodds; Kent Beck)** → mine: tests coupled to internals break on refactor; assert observable behavior so tests survive refactoring (cross #21).
- **Martin Fowler — "Eradicating Non-Determinism in Tests"** `(verify URL)` → mine: flaky tests destroy trust; quarantine, then fix the root cause (time, order, concurrency, shared state).
- **Kent Beck — "Test Desiderata" (2019)** — https://kentbeck.github.io/TestDesiderata/ → mine: twelve properties a good test balances — isolated, composable, deterministic, fast, writable, readable, **behavioral**, **structure-insensitive**, automated, **specific**, predictive, inspiring. The *behavioral + structure-insensitive* pair is the canonical name for the behavior-vs-implementation axis (cross over-mocking); the under-surfaced ones are *specific* (a failure localizes its cause), *writable* (cheap to write), and *predictive* (green ⇒ prod works). Beck frames the twelve as sliders to trade off, not maxima — don't demand all twelve of every test.
- **Dave Farley — "Properties of Good Tests" (*Modern Software Engineering*, Manning, 2021)** — https://www.davefarley.net/ (homepage; the seven-property list is enumerated in the book, not on a single web page) → mine: a good test is **Understandable** (asserts behaviour, not implementation), **Maintainable**, **Repeatable** (deterministic), **Atomic** (one reason to fail), **Necessary** (no redundant/tautological tests), **Granular**, and **Fast** — *seven* properties, not the "eight" some third-party summaries cite (the 8th, "test-first", is not in Farley's own list). *Atomic* and *Necessary* are the crisp net-new additions over Beck.
- **Hunt, Thomas & Langr — *Pragmatic Unit Testing*** → mine: the actionable mnemonic family. **Right-BICEP** = what to test (Right results, Boundary conditions, Inverse relationships, Cross-check against an independent oracle, Error conditions, Performance). **CORRECT** = boundary-condition enumeration (Conformance, Ordering, Range, Reference, Existence, Cardinality, Time) — the sharpest checklist for *which* edges. **FIRST** (Fast, Isolated, Repeatable, Self-validating, Timely — coined by Ottinger & Schuchert, popularized in *Clean Code* ch. 9) and **A-TRIP** overlap our isolation/determinism checks.
- **Gerard Meszaros — *xUnit Test Patterns* (2007)** + **van Deursen, Moonen, van den Bergh & Kok — "Refactoring Test Code" (XP2001)** + **tsDetect (Peruma et al., FSE 2020)** — http://xunitpatterns.com/Test%20Smells.html → mine: the named **test-smell** catalog that turns "this test smells" into specific, often mechanically-detectable findings — **Assertion Roulette** (many unexplained asserts; a failure doesn't localize), **Mystery Guest** (depends on a hidden external file/DB/fixture — not self-contained), **Eager Test** (one test exercises many behaviors), **Conditional Test Logic** (branches/loops in the test hide what runs), **Sensitive Equality** (asserts on a whole toString/serialized form — brittle), **Sleepy Test** (real-time `sleep` — flaky), **Resource Optimism** (assumes an external resource is present). tsDetect's 19 rules show most are lintable (cross tool-rules).
- **Martin Fowler — "Mocks Aren't Stubs"** — https://martinfowler.com/articles/mocksArentStubs.html → mine: the five **test-double** kinds (dummy, fake, stub, spy, mock) and *classicist vs mockist* / *sociable vs solitary* testing. Reach for the least-powerful double — a stub or fake — and reserve a behavior-verifying **mock** for genuine outgoing commands; mocking queries or value objects is the over-mocking that couples tests to implementation (cross #11).

### Tooling rules worth lifting

- **Coverage:** coverage.py (Python), Istanbul/nyc & V8 (JS), JaCoCo (Java), SimpleCov (Ruby), `go test -cover`, **cargo-llvm-cov / cargo-tarpaulin** (Rust). Lift: track **branch** coverage and the coverage **delta on the diff**, not a global %.
- **Mutation:** PIT/pitest (Java), **Stryker** (JS/TS, C#, Scala — https://stryker-mutator.io/), mutmut & cosmic-ray (Python), Mutant (Ruby), **cargo-mutants** (Rust — https://mutants.rs/), gremlins (Go — https://gremlins.dev/). For a pure crate/module with fast deterministic tests, a mutation run is cheap, and the surviving-mutant list makes a good CI gate.
- **Property-based:** Hypothesis (Python), fast-check (JS/TS), jqwik (Java), **proptest / quickcheck** (Rust), PropEr/QuickCheck.
- **Flaky control:** `pytest-randomly` (random order), `pytest-rerunfailures`, Jest `--detectOpenHandles`, Gradle/Maven retry, flaky trackers (BuildPulse, Datadog Test Optimization).
- **Test linters:** `eslint-plugin-jest` (`no-disabled-tests`, `no-focused-tests`, `expect-expect`, `no-conditional-expect`), `rubocop-rspec`, `flake8-pytest-style`.

### Reviewable heuristics (skill-checklist seeds)

- Do new/changed tests assert **observable behavior** (inputs→outputs, side effects), not internal calls/private state (refactor-resistant)?
- Is coverage **meaningful** on the new code — branches and edge cases, not just lines executed? Don't chase a % with assertion-free or **tautological** tests (asserting the mock, restating the framework, or a **Sensitive Equality** check on a whole serialized blob that breaks on unrelated change), and don't keep tests that pin no real requirement (Farley *necessary*).
- Bug fix → is there a **regression test** that fails before the fix and passes after?
- Are tests **isolated and deterministic** — no shared mutable state, order dependence, or real clock/network/unseeded random (flaky risk)?
- Is the test at the **right level** (pyramid/trophy) — logic in fast unit/integration, e2e reserved for critical journeys?
- **Over-mocking smell**: do mocks assert on implementation calls so a refactor breaks tests without behavior changing? Reach for the least-powerful **test double** — prefer a real collaborator, fake, or stub, and reserve a behavior-verifying mock for true outgoing commands (don't mock queries or value objects) (cross #11).
- Are **edge/boundary** cases covered (empty, null, max, error paths) — where the bugs live? Walk the **CORRECT** dimensions (Conformance, Ordering, Range, Reference, Existence, Cardinality, Time) to surface the missing edge (cross #1).
- Would the suite **catch a real bug**, not just execute lines? Apply mutation intuition — for a pure, deterministic, fast-to-test unit, prefer actually running a mutation tool (cheap, high-signal) over eyeballing it; otherwise high coverage masks weak assertions.
- Any disabled/focused/skipped tests (`.only`, `xit`, `@Disabled`) sneaking in?
- For nondeterministic/concurrent code, is the invariant property-tested and the concurrent path exercised (cross #3)?
- Is each test readable — clear arrange/act/assert, one behavior per test, name reads as a spec?
- ★ Does each test have a **single reason to fail** — assertions that localize the cause when it breaks? Flag **Assertion Roulette** (a pile of asserts with no messages, so a failure doesn't say which expectation broke) and tests that bundle several unrelated behaviors (Beck *specific*; Farley *atomic*).
- Is the test **self-contained**, or a **Mystery Guest** — does it lean on a hidden external resource (file, DB, network) or a fixture defined far from the test, obscuring what's exercised and risking nondeterminism (cross isolation)?
- Is the test **readable and descriptive** rather than over-DRY'd — does **Conditional Test Logic** (branches/loops in the test) or deep helper/fixture indirection hide what actually runs? In tests, readability beats deduplication (Beck *writable*).
- Beyond the happy path, does the suite use **inverse/round-trip** checks (encode→decode), a **cross-check** against an independent oracle, and **forced error conditions** (Right-BICEP) — not a single positive assertion?
- **Eval scenarios and worked examples are tests, held to the same bar:** when a change adds or edits evaluation scenarios, golden examples, or expected-behavior lists (an `eval.json`, an `examples.md` of input/expected-finding pairs, a prompt test set), check each expected behavior is one the *buggy* variant fails — work the scenario's input through the wrong code and see whether an answer that misses the bug still satisfies it (an "overlap-only" assertion that the buggy pagination also passes). Check the example and eval files agree with the scope text they test: an example that says "Not applicable" for a case the scope includes, or an expectation that requires wording the instructions forbid, makes a correct answer fail. Rows called duplicates must constrain the same behaviour, not just hit the same branch.

---

## #47 Test necessity & dead code (diff-time)

> **Promoted v0.16; lens built this phase.** Field-driven: the 2026-12-16 review of agentic-SDLC workshop reviews (the Omnigent/Polly proposal) found that other reviewers routinely flag two things the atlas pass left alone: **tests that cannot fail or repeat another test** and **code the change leaves with no caller**. Both are caught only by a search, not by reading the diff in isolation, and both are cheap to ship because each looks like diligence (a test! a helper!). Brandon approved the lens on 2026-12-16 on the condition that it pass the full eval process.
>
> **G1 single-owner & boundary.** `#47` owns one question: **does everything this change adds or leaves behind earn its place — each new or changed test able to fail for a reason that matters and not already covered, each new or orphaned piece of code reachable from somewhere?** It owns the *evidence* (the reference search, the mutation argument) and reports once. It does **not** own:
>
> - **`#17 reviewing-test-quality`** — whether the tests that *do* exist are good: behaviour coupling, over-mocking, isolation, determinism, the right level, the missing regression test. A test that is badly written is `#17`'s; a test that proves nothing, or nothing new, is `#47`'s. When both apply, report under `#47` only if the test cannot fail; report under `#17` if it can fail but for the wrong reason.
> - **`#11 checking-restraint`** — whether an abstraction, option, or hook is speculative. `#47` supplies the fact that nothing calls it; `#11` owns the judgement about why it was built.
> - **`#7 reviewing-naming-and-readability`** — comments and commented-out code. `#47` takes code that is *live text* but never runs or is never called.
> - **`#21` / `finding-maintainability-hotspots`** — repo-wide scans for accumulated debt. `#47` is the diff-time question; it does not sweep untouched files, except to follow a symbol the diff touched.
> - **`#46`** — prose that describes removed behaviour. A doc left describing the dead code `#47` found is `#46`'s.
>
> **Proof, not suspicion.** "Unused" and "redundant" are claims with a falsifying instance, so a finding carries its search: what was searched for (the name, its string forms, decorators and registries, config and docs), where, and what was found. Entry points, public API of a published library, framework-registered handlers, reflection, serialization, and plugin hooks are *reachable by construction*; code of that kind is reported only when the repo's own wiring shows it unregistered.
>
> **Recall first.** A real unreferenced function or a test that cannot fail is a finding even at Minor severity. Taste ("this test feels redundant") with no search or mutation argument is not.

### Key references

- **Dave Farley — "Properties of Good Tests"** (see #17) → mine: **Necessary** — a test that pins no requirement is cost with no signal; the property `#17` states in one line is this lens's whole subject.
- **Gerard Meszaros — *xUnit Test Patterns* (2007)** and the test-smell literature → mine: the **Tautological / Self-Fulfilling test** and **Eager/Redundant assertion** smells (asserting what the test itself just set up; asserting the mock's canned return), and **Dead test code** (tests for deleted behaviour that still compile because the code does).
- **Martin Fowler — "Dead Code" / "Speculative Generality" (*Refactoring*, 2nd ed., 2018) and "TestCoverage" (martinfowler.com)** → mine: dead code is deleted, not commented out or kept "just in case"; and coverage is a tool for finding untested code, **not** a target — a line covered by a test that cannot fail is not tested.
- **Mutation-testing literature (DeMillo, Lipton, Sayward 1978; Papadakis et al., "Mutation Testing Advances", 2019)** → mine: the operational definition of "the test can fail": a plausible small change to the code under test makes it fail. The reviewer's version is a *named* mutation the test would survive, not a score.
- **Google testing practice ("Test Sizes", "Don't Overuse Mocks", *Software Engineering at Google* ch. 11–14)** → mine: tests that exercise the mock rather than the system are maintenance cost; delete over repair when the behaviour under test is gone.
- **Dead-code analyses (Romano et al., "Dead Code and Its Effects", empirical studies of unused code in open-source systems)** `(verify — exact papers before quoting figures)` → mine: unused code is common, survives for long periods, and attracts defects when someone later "fixes" it; removal is the safest time to do it, in the change that orphans it.

### Tooling rules worth lifting

*(**Deterministic coverage is strong for dead code and weak for test necessity.** Unreferenced-symbol tools find a lot of the former; only a mutation run or a reviewer's argument establishes the latter. Report which kind of evidence backed each finding.)*

- **Unused symbols, per language** — Python: `vulture`, `ruff` `F401`/`F841`/`ARG`; JS/TS: `knip`, `ts-prune`, `eslint` `no-unused-vars`, `tsc --noUnusedLocals`; Go: `staticcheck` `U1000`, `deadcode`; Rust: the compiler's `dead_code` lint; Java/Kotlin: IDE inspections, `detekt`. Run only what the repo has adopted (see the tool-grounding pre-pass); their output is a lead, confirmed by the reference search.
- **Mutation testing, scoped to the diff** — `mutmut`/`cosmic-ray` (Python), Stryker (JS/TS, C#), PIT (Java), `cargo-mutants` (Rust), `gremlins` (Go). A survived mutant on a changed line is the strongest evidence a changed test does not constrain it. Where the repo wires a `mutate` tool (Python), use it; otherwise argue the mutation in words.
- **Coverage delta with test attribution** — `coverage.py` dynamic contexts (`[run] dynamic_context = test_function`, or pytest-cov's `--cov-context=test`) show which tests are the only coverage for a line; a test whose covered lines are all covered by another is a duplicate candidate.
- **Test linters** — `eslint-plugin-jest` `expect-expect`, `no-conditional-expect`; `flake8-pytest-style`; `rubocop-rspec` — find assertion-free and conditionally-asserting tests.
- **What is deliberately not here.** No tool decides that a test whose assertion is true by construction is "unnecessary" when it reads like a spec; and no tool knows a symbol is called from another repository.

### Reviewable heuristics (skill-checklist seeds)

- ★ **Orphaned by this diff.** For every symbol the diff stops calling (a removed call site, a replaced code path, a deleted branch), search the checkout for remaining references — by name, by string and config forms, in tests and docs. Zero remaining references is a finding: the definition, its tests, its config key, its flag, its docs go with it. This is the commonest real dead code and the diff points straight at it.
- ★ **Added but never referenced.** For each new function, class, method, parameter, option, config key, flag, constant, or export the diff adds, search for a caller outside its own definition and its own tests. A symbol referenced only by its own tests is dead code kept alive by tests. Exempt by construction: entry points, framework-registered handlers, published public API, reflection or serialization targets; say so when you exempt one rather than skipping silently.
- ★ **Unreachable branch.** A condition the types, an earlier guard, or a validator makes constant; code after an unconditional `return`/`raise`/`continue`; a `default`/`else` for a state the code upstream cannot produce; a `catch` for an exception the body cannot throw. Cite the guard that makes it unreachable. A defensive branch at a trust boundary (input from outside the process) is not dead.
- ★ **The test that cannot fail.** No assertion; an assertion on a canned mock value the code under test never reads or returns (`svc.save(x); assert repo.save.return_value == 5`); an assertion inside a branch or loop the test's data never enters; `assert True`/truthy-on-an-object; an expected value computed by the same expression as the code under test. Name one plausible mutation of the code under test (flip the comparison, drop the branch, return a constant) that the test would still pass.
- ★ **The duplicate test.** A new test or parametrized row that drives the same branch with equivalent inputs as an existing one and asserts the same outcome; a copy-pasted test with a changed name. Name the existing test. Rows that cover a different boundary are not duplicates.
- **A test of someone else's behaviour.** Tests that assert the framework, the language, the standard library, or a third-party client does what its documentation says; tests of trivial getters, constants, or generated code. Keep a test that pins how *this repo* configures the thing.
- **Tests that keep dead code alive.** When the diff removes a code path, the tests of it must go in the same change (or fail to compile). A test left asserting removed behaviour is a finding; a deleted test while the behaviour it pinned stays is `#17`'s missing-coverage finding, not this lens's — route it.
- **Coverage is not the reason.** A test added "to raise coverage" whose only effect is executing lines without constraining their results is the tautological case above; a coverage number in the PR description is not evidence the test is necessary.
- **A flag, option, or config key with one value.** A feature flag no code path reads, an option with a single caller passing a single value, an env var nothing reads — dead configuration is dead code with a surface area. Search config, deployment manifests, and docs before reporting; external consumers may set it.
- **Severity follows what the dead thing can do.** Dead code that is security-relevant (an authorization or validation path that is never reached, a flag that gates protection), or a "regression test" for a bug fix that cannot fail, is Major. A dead helper or a duplicate test is Minor. Never a Blocker on its own.
- **Say what the search covered, and what it could not.** "Searched for `fetch_retry`, `FETCH_RETRY`, and `fetch-retry` across the checkout including tests, config and docs: only its definition and `test_fetch_retry.py`" is a finding. "Seems unused" is not. A symbol that may have consumers in another repository or a plugin is reported as "no caller in this checkout", with that caveat, not as proven dead.

---

## #18 Dependencies & supply chain

### Key references

- **SLSA — Supply-chain Levels for Software Artifacts (OpenSSF)** — https://slsa.dev/ → mine: a build-integrity ladder (v1.0 Build L1–L3: provenance → signed/hosted → isolated/non-forgeable). Can you *prove* the artifact came from this source via this build?
- **OpenSSF Scorecard** — https://securityscorecards.dev/ `(verify URL)` → mine: 18+ automated checks of a dependency's security hygiene (branch protection, code review, maintained, pinned deps, fuzzing) — a vetting rubric for "should we depend on this?"
- **SBOM — SPDX & CycloneDX (OWASP)** — https://cyclonedx.org/ → mine: the component inventory (packages, versions, licenses, relationships); the basis for both vuln scanning and license review (cross #27).
- **OSV.dev / OSV-Scanner (Google), pip-audit, npm audit, govulncheck, OWASP Dependency-Check, Trivy, Grype, Snyk** → mine: known-CVE detection across declared *and transitive* deps.
- **Russ Cox — "Our Software Dependency Problem" (2019)** — https://research.swtch.com/deps `(verify URL)` → mine: a discipline for *evaluating* a dependency before adding it (cost, maintenance, transitive weight, security surface).
- **left-pad / event-stream / xz-utils (CVE-2024-3094)** → mine: the canonical cautionary tales — trivial dep removal breakage, account-takeover injection, a backdoor planted by a "maintainer."

### Tooling rules worth lifting

- **Dependabot** (GitHub, ~14 ecosystems) / **Renovate** (Mend, 30+ managers, groups PRs) — automated update PRs.
- **OSV-Scanner, pip-audit, npm audit, cargo-audit, govulncheck, bundler-audit, Trivy, Grype, Snyk** — CVE scanning.
- **Socket.dev** — *behavioral* supply-chain analysis (new install scripts, network/filesystem access) to catch malicious packages, not just known CVEs.
- **Lockfiles** (`package-lock.json`, `poetry.lock`, `Gemfile.lock`, `go.sum`) + `npm ci`/equivalent — reproducible, hash-pinned installs.
- **depcheck / knip / deptry** — unused & missing dependency detection.
- **license scanners** (license-checker, FOSSA, Trivy) — feed #27.

### Reviewable heuristics (skill-checklist seeds)

- Is the new dependency **necessary**, or could stdlib/a few lines do it (avoid trivial deps and transitive bloat)?
- Is it **healthy**: recently maintained, broadly used, reasonable Scorecard, not single-maintainer abandonware?
- Any **known CVEs** in it or its transitive tree (run the scanner)? Is the version **pinned via lockfile** and honored in CI (`npm ci`)?
- Does it pull in a large transitive subtree or **duplicate** an existing dependency's capability?
- License **compatible** with the project (cross #27)?
- Does the install run scripts or request network/filesystem access it shouldn't (malicious-package surface)?
- Are updates **automated** (Dependabot/Renovate) with the lockfile committed and enforced?
- Version bump → are breaking changes reviewed (changelog), especially across a major version?
- **Vendor lock-in**: does this couple us to a proprietary API where a standard/portable option exists?

---

## #19 Build, CI/CD & tooling

### Key references

- **Jez Humble & David Farley — *Continuous Delivery*** → mine: the deployment pipeline; **build once, promote the same artifact**; keep the build green; automate everything.
- **Forsgren, Humble, Kim — *Accelerate* / DORA** → mine: the **four key metrics** (deployment frequency, lead time for changes, change-failure rate, time-to-restore) — the outcomes CI/CD quality should move; speed and stability are *not* a trade-off.
- **Trunk-Based Development** — https://trunkbaseddevelopment.com/ → mine: short-lived branches, integrate continuously, hide incomplete work behind feature flags (cross #26).
- **Bazel / hermetic & reproducible builds** → mine: declared inputs only, sandboxed actions, content-addressed caching → identical inputs produce identical outputs; kills "works on my machine."
- **Martin Fowler — "Continuous Integration"** → mine: a slow or flaky CI is itself a quality defect; keep it fast and green, quarantine flakies.

### Tooling rules worth lifting

- **pre-commit** (multi-language hooks), **husky + lint-staged** (JS), **lefthook** — run lint/format/type-check before commit.
- **CI** (GitHub Actions/GitLab CI/Buildkite) — required status checks + branch protection as the merge gate.
- **Build** — Bazel/Buck (hermetic), Nix (reproducible envs), Docker multi-stage.
- **Gate the diff** with the project's linters + formatter (Prettier/Black/gofmt) + type-checker (tsc/mypy) — cross #8.
- **Deploy safety** — canary / blue-green / progressive delivery (Argo Rollouts, Flagger) + automated rollback.
- **hadolint** (Dockerfile) — `DL3006` always tag the image version explicitly, `DL3007` don't use `:latest`, `DL3008` pin versions in `apt-get install` (`DL3013` pip / `DL3016` npm / `DL3018` apk), `DL3002` last `USER` should not be root, `DL3004` no `sudo`, `DL3009` delete apt lists after installing. *(IDs verified against hadolint/hadolint README.)*
- **Checkov** (IaC scanner: Terraform/OpenTofu, CloudFormation, Kubernetes, Helm, Kustomize, Dockerfile, ARM/Bicep, Serverless, OpenAPI) — policy IDs like `CKV_AWS_20` (S3 ACL allows public READ) / `CKV_AWS_57` (public WRITE), with a published policy index mapping to CIS et al.; suppressions are inline and *reasoned* (`#checkov:skip=ID:why`).
- **tflint** — pluggable Terraform linter: provider-specific mistakes (invalid instance types), deprecated syntax, unused declarations; SARIF/JSON output for CI.
- **kube-linter** — `run-as-non-root`, `no-read-only-root-fs`, `privileged-container`, `privilege-escalation-container`, `unset-cpu-requirements` / `unset-memory-requirements`, `latest-tag`, `default-service-account`, `host-network`, `docker-sock`. *(check names verified against stackrox/kube-linter generated docs.)*
- **actionlint** — GitHub Actions workflow linter: expression type-checks, runner-label validation, plus a shellcheck integration over `run:` scripts.
- **zizmor** — GitHub Actions *security* audits (~two dozen rules): template injection (`${{ }}` of attacker-influenced context interpolated into `run:`), actions pinned to mutable tags instead of commit SHAs, excessive workflow token permissions, use of actions with known advisories.

### Reviewable heuristics (skill-checklist seeds)

- Does CI run the full gate on the diff — lint, format-check, type-check, tests, dep/security scan — and is passing **required** to merge?
- Beyond that required floor, are the **deterministic quality signals** this stack benefits from actually present — **coverage reporting** (with a branch/diff threshold, not a vanity global %), a **performance benchmark** on the hot paths, and **complexity/maintainability scoring**? Their absence is a **preference-tunable advisory** (`route: implementer`), not a floor-tier block: surface "no coverage gate / no perf benchmark / no complexity budget" as a gap worth wiring up, and let a repo that deliberately skips it suppress the note (cross #17, #21).
- Is the build **reproducible/hermetic** enough to not depend on machine-local state (pinned toolchain, lockfiles, no network in build)?
- Is CI **fast and reliable**? A new slow/flaky job is a defect — parallelized, cached, deterministic?
- Is any **quality gate disabled or soft-failed** (`continue-on-error`, `|| true`, `allow_failure`, a skipped/excluded check) — a deliberate, tracked decision or silent debt? A gate that's off because its tool broke on the current toolchain (language/runtime version, build) is a **gap to close**: fix it or swap in a maintained equivalent — often a younger, less well-known one — not a permanent `continue-on-error` (cross #21).
- Are **secrets** injected at runtime (not baked into the image/repo/CI logs) and least-privilege scoped (cross #14)?
- Risky change → is there a safe rollout (canary/flag) and a **tested rollback** path (cross #16, #20)?
- Is incomplete work integrated **behind a flag** (trunk-based), not a long-lived branch?
- Does the pipeline **build once and promote** the same artifact, not rebuild per environment?
- Are pre-commit/pre-push hooks present so obvious issues never reach CI?
- **IaC is code:** does infrastructure/config-as-code in the diff (Terraform, K8s manifests, Helm, Dockerfiles, CI workflows) pass the same gate as app code — linted (checkov/tflint/kube-linter/hadolint), reviewed, and `plan`ned in CI before apply?
- **Workflow injection:** does any `${{ }}` expression interpolate attacker-influenceable context (issue/PR titles and bodies, branch names, commit messages) directly into a `run:` script? Pass it through an env var instead — the template is expanded *before* the shell parses (template injection).
- **Action/workflow supply chain:** are third-party actions pinned to full commit SHAs (not mutable tags), and are workflow token `permissions:` explicitly declared and least-privilege (cross #18, #14)?
- **Container hygiene in the diff:** image versions pinned (no `:latest`), a non-root final `USER`, CPU/memory requests+limits set, read-only root filesystem where workable, no `privileged: true` or host namespace/docker-socket mounts without a documented reason.
- **Cloud misconfig in the diff:** does a new/changed IaC resource open public access (`0.0.0.0/0` ingress, public bucket ACL), disable encryption, or grant wildcard IAM? Deliberate-and-documented or a finding (security verdict owned by #14).

---

## #20 Data & persistence safety

### Key references

- **Martin Fowler — "Parallel Change" (expand/contract)** → mine: never do a breaking schema change in one step — **expand** (add new alongside old) → **migrate** (dual-write + batched backfill) → **contract** (drop old once drained). Each phase independently deployable and reversible.
- **Online schema-change tools — gh-ost (GitHub, binlog-based, *triggerless*), pt-online-schema-change (Percona, trigger + shadow table), pgroll (Postgres)** → mine: large-table `ALTER`s take blocking metadata locks; these copy rows in batches and keep the copy in sync for near-zero downtime.
- **ankane/strong_migrations** — https://github.com/ankane/strong_migrations → mine: the best single **catalog of unsafe migration operations and their safe rewrites** (the rename-column 6-step: add column → write both → backfill → move reads → stop writing old → drop). Lift these directly as checklist items.
- **Martin Kleppmann — *Designing Data-Intensive Applications*** → mine: ACID, isolation levels, and constraints as the last line of defense for integrity.
- **Batched-backfill discipline** → mine: backfill in small batches (1k–10k rows) with a sleep to avoid lock/IO saturation; make it **idempotent and resumable**.

### Tooling rules worth lifting

- **strong_migrations** (Rails), **online-migrations** gem, **Django migration checks**, **squawk** (Postgres migration linter) — flag unsafe DDL pre-merge.
- **gh-ost, pt-osc, pgroll, Vitess online DDL** — zero-downtime schema change execution.
- **DB constraints** (NOT NULL, FK, UNIQUE, CHECK) + **transactional DDL** (Postgres) — DB-enforced invariants.
- **`CREATE INDEX CONCURRENTLY`**, add-nullable-then-backfill, `NOT VALID` + `VALIDATE CONSTRAINT` — the safe Postgres idioms.
- **Schema-drift detection** (cross prior-art `schema-drift-detector`); migration dry-run/plan.

### Reviewable heuristics (skill-checklist seeds)

- Is the schema change **backward-compatible** with the currently-running app version (rolling deploy)? If breaking, is it split expand→migrate→contract?
- Does adding a NOT NULL column / index / FK **lock the table** (esp. large tables)? Use safe variants (`CREATE INDEX CONCURRENTLY`; add nullable then backfill; `NOT VALID` then validate).
- Is a data **backfill batched, throttled, idempotent, and resumable** — not one giant `UPDATE`?
- During the transition, does the app **dual-write/dual-read** so neither old nor new code breaks?
- Are migrations **reversible** — or is the irreversibility deliberate and documented?
- Are **integrity constraints** (FK, UNIQUE, CHECK, NOT NULL) used so the DB enforces invariants, not just app code (cross #10)?
- Are **transaction boundaries** correct — multi-step writes atomic, no partial commit on failure (cross #2)?
- Is **destructive DDL** (DROP column/table) gated until the new path is verified live and old code drained?
- Is there a **tested backup/restore** path before a risky data change?
- Is "it applies on deploy" **shown, or only asserted**? A claim that a migration "auto-applies", "runs in the deploy step", or leaves "no drift" is deploy-time behavior the diff alone does not demonstrate. Trace the mechanism in the repo — is the new migration actually registered with, and reached by, whatever the deploy runs (the migration runner's discovery path, the release step's command, an ordering or naming convention it depends on)? If that wiring is not visible from the repo, or the claim rests on the PR's own account of a run, hold it as **provisional** and name what would settle it — a migration dry-run/plan or a schema-drift check against the target environment, run by CI or the deployer — rather than approving on the assertion. A schema step that silently never runs fails every write that depends on it once the code ships.

---

## #26 Configuration & environment

### Key references

- **The Twelve-Factor App — Config (factor III)** — https://12factor.net/config → mine: strict separation of config from code; store config in **env vars**; never commit config/secrets. Also factor X (dev/prod parity), XI (logs to stdout — cross #16).
- **Pete Hodgson — "Feature Toggles (aka Feature Flags)" (martinfowler.com)** — https://martinfowler.com/articles/feature-toggles.html → mine: toggle **categories** (release, ops, experiment, permission), decoupling deploy from release, and the crucial point that **flags have a lifecycle** — release flags are temporary and must be removed to avoid debt (cross #21).
- **HashiCorp Vault / secrets management** → mine: secrets out of config files; prefer dynamic, leased, rotated secrets.
- **Config validation at startup / "fail fast"** → mine: validate all config at boot (clear error on missing/invalid), don't discover misconfig at 3am on first use.

### Tooling rules worth lifting

- **Config schema/validation:** envalid, zod env parsing, **Pydantic Settings**, viper, Spring `@ConfigurationProperties` validation, dotenv-linter.
- **Secret scanning:** Gitleaks, TruffleHog, detect-secrets (cross #14).
- **Feature-flag platforms:** LaunchDarkly, **Unleash**, Flagsmith, **OpenFeature** (vendor-neutral standard) — incl. stale-flag detection / flag-cleanup.
- **Portability/env:** ShellCheck (portable shell), `.editorconfig`; pinned container base images for parity.

### Reviewable heuristics (skill-checklist seeds)

- Is config **separated from code** and injected via env — no secrets or env-specific values hardcoded/committed?
- Is config **parsed into a typed, validated object** — at startup for static config (fail fast, clear message), and for **reloadable** config or feature flags re-parsed and re-validated into a *new* typed object swapped in atomically on each update — rather than read key-by-key and re-validated (or trusted unchecked) at each use site? Parsing config into a typed settings object is #10's parse-don't-validate / illegal-states-unrepresentable move applied to configuration: downstream receives a value already known-good, and a missing or malformed key fails loudly (at boot for static config; before the new values are published for reloadable config) rather than at 3am on first use (cross #10).
- Are **safe, secure defaults** used (deny-by-default, TLS on, debug off in prod — cross #14)?
- **Dev/prod parity**: does the change keep environments close (same backing services, same config shape), avoiding env-specific code branches?
- New **feature flag**: does it have an owner and a **removal plan**? Are stale/dead flags being cleaned up (debt — cross #21)?
- ★ **Portability**: any hardcoded paths, OS/arch assumptions, locale/encoding/timezone assumptions, or non-portable shell?
- Are **secrets** sourced from a manager/env (never repo or logs) and rotatable?
- Is configuration **documented** (each var's purpose, required vs optional, default)?

---

## #30 Enforcement apparatus & meta-artifacts

Scope: the machinery wrapped around the code, reviewed as its own surface (the G10 framing gap — a missing category yields a *silent* hole, not a thin heuristic). Three meta-artifacts: **suppression hygiene** (the act of opting out of enforcement — `# noqa` / `eslint-disable` / `# type: ignore` accretion, lint-baseline growth); **monitoring-config as artifact** (alert rules, dashboards, SLO definitions as reviewed code, not the instrumentation #16 emits); **codegen ↔ source drift** (checked-in generated output stale vs. its generator/spec). Repo-shaped (map-gaps G7): accretion and drift are *standing* conditions across the tree, better scanned on a schedule than in a single diff.

### Key references

- **ESLint — disable-directive hygiene** — `--report-unused-disable-directives`; `eslint-comments` plugin (`no-unlimited-disable`, `no-unused-disable`, `require-description`).
  → mine: a file-wide `/* eslint-disable */` with no rule list disables *everything*; require rule-scoped (`eslint-disable-next-line rule-name`), described, and unused-directive-swept suppressions.
- **Ruff / flake8 / pygrep-hooks — `noqa` discipline** — Ruff `RUF100` (unused noqa); pre-commit `python-check-blanket-noqa` (PGH004) and `python-check-blanket-type-ignore` (PGH003).
  → mine: a bare `# noqa` suppresses *all* lints on the line; require `# noqa: E501` (code-specific) with a reason. Bare `# type: ignore` likewise hides newly-introduced type errors.
- **mypy / pyright — unused-ignore detection** — mypy `warn_unused_ignores = true`; pyright `reportUnnecessaryTypeIgnoreComment`.
  → mine: a stale `# type: ignore` masks the *next* real type error at that spot; sweep unused ignores. Require error-code form `# type: ignore[arg-type]`.
- **Lint baselines & the ratchet pattern** — detekt `baseline.xml`, Android `lint-baseline.xml`, ESLint bulk-suppressions, `betterer` ("quality ratchet").
  → mine: a baseline *freezes* existing violations so new code is clean; it is healthy only while it **shrinks**. A growing baseline is silent debt accrual — track the entry count as a *trend*, and gate "new suppression needs a reason / issue link / expiry."
- **Google SRE — "Alerting on SLOs" (SRE Workbook ch. 5) + Rob Ewaschuk, "My Philosophy on Alerting"** — https://sre.google/workbook/alerting-on-slos/ .
  → mine: alert on **symptoms** (user-visible SLO/error-budget burn), not causes (raw CPU); every page must be **actionable** and link a runbook; unactionable/noisy alerts train responders to ignore the pager.
- **Prometheus rule & dashboard linting** — Cloudflare `pint`, `promtool check rules`, Grafana/Datadog monitors-as-code (Terraform, grafonnet).
  → mine: lint alert rules for missing `for:`, missing severity/labels, broken queries, and absent runbook annotations; define monitoring **as code** so it is versioned, reviewable, and restorable rather than click-ops that drift.
- **Codegen freshness gate** — the `go generate ./... && git diff --exit-code` pattern; protobuf/`buf`, OpenAPI, sqlc, Prisma codegen.
  → mine: a checked-in generated artifact must be regenerated and `git diff --exit-code`-verified in CI; without that gate it silently diverges from its source/spec. Mark generated files as generated (`linguist-generated`) so humans don't hand-patch what the next regen clobbers.

### Tooling rules worth lifting

- **ESLint** — `--report-unused-disable-directives` (CI flag); `eslint-comments/no-unlimited-disable`, `/no-unused-disable`, `/require-description`, `/no-aggregating-enable`.
- **Ruff `RUF100`**, **flake8-noqa**, **pygrep-hooks** `python-check-blanket-noqa` (PGH004) + `python-check-blanket-type-ignore` (PGH003) — ban blanket suppressions in pre-commit.
- **mypy** `warn_unused_ignores`, **pyright** `reportUnnecessaryTypeIgnoreComment` — sweep dead ignores; **TypeScript** `@ts-expect-error` (errors if unused) over `@ts-ignore`.
- **Baseline trackers** — detekt `baseline`, Android `lint-baseline.xml`, ESLint bulk-suppressions, `betterer` — and a CI check that the baseline count is **non-increasing**.
- **`pint` / `promtool check rules`** — alert-rule linters (missing `for:`/labels/runbook, broken PromQL); **grafana/dashboard linters**; **`terraform validate`/`plan`** for monitors-as-code drift.
- **Codegen drift gate** — `make generate && git diff --exit-code` (or `go generate`, `buf generate`, `sqlc diff`) as a required CI job; `linguist-generated`/`.gitattributes` to mark and exclude generated files from review noise.

### Reviewable heuristics (skill-checklist seeds)

- **Blanket suppressions:** any file-wide or unscoped `/* eslint-disable */`, bare `# noqa`, bare `# type: ignore`, or `@ts-ignore` that disables *all* checks rather than a named rule? Flag to scope to the specific rule and justify — a blanket disable hides unrelated future violations at that location.
- **Unjustified suppressions:** does each suppression carry a reason (and ideally an issue link or expiry)? `# noqa: E501  # long external URL` is reviewable; a bare suppression with no rationale is undocumented debt.
- **Unused / stale suppressions:** are there suppressions for problems that no longer exist (ESLint unused-disable, Ruff `RUF100`, mypy `warn_unused_ignores`)? They mask the *next* real violation at that spot — remove them.
- **Baseline accretion:** is the lint/type baseline (detekt, lint-baseline.xml, bulk-suppressions) *growing* over time rather than shrinking? A ratchet must only tighten; a growing baseline is silent debt — track the count as a trend, not a point-in-time pass.
- **Alert actionability:** does every alert rule describe a user-visible **symptom** and link a runbook, or are there cause-based / noisy / unactionable alerts that train responders to ignore the pager? Alert on SLO burn, not raw resource gauges.
- **Monitoring drift & as-code parity:** are dashboards/monitors referencing metrics that were renamed or removed (dead panels giving false confidence)? Is monitoring defined **as code** (versioned, reviewable, restorable) rather than click-ops that silently drift?
- **Codegen freshness:** for checked-in generated/compiled artifacts (protobuf, OpenAPI clients, sqlc, ORM models, bundled assets), does CI regenerate and `git diff --exit-code` to prove they match their source — or can they silently drift from the generator/spec?
- **Generated-file provenance:** are generated files marked as generated (header / `linguist-generated`) and kept out of hand-editing, so the next regeneration doesn't clobber a manual patch?
- **Suppression density hotspots:** which files concentrate suppressions? A file full of disables is either genuinely hard (flag for refactor) or a place where enforcement is theater — name it.
- **Alert-rule sanity:** do rules have a `for:` duration, severity/labels, and thresholds tied to an SLO rather than arbitrary numbers? Run a rule linter (`pint` / `promtool`) over them as part of the audit.

---

## #31 Infrastructure-as-code

Scope: IaC manifests — Terraform / OpenTofu, Kubernetes / Helm, CloudFormation, Pulumi — reviewed **as code that provisions production**, where a one-line diff can open a security hole or destroy data far beyond what the same-size application diff could. Four facets: **change blast-radius** (what does `plan` say this actually creates/replaces/destroys); **over-broad access** (public exposure, wildcard IAM — cross #14 least-privilege, which owns the security *verdict*); **drift** between declared config and live infra; **module/provider hygiene** (pinned versions, no secrets in state/vars, sane defaults). Distinct from **#19** (the build/CI *pipeline* and generic workflow mechanics, which owns Dockerfile/workflow linting) and **#26** (application *config keys*). Mature scanners exist (Checkov, Trivy, kube-linter) — the lens **orchestrates and judges blast-radius and intent**, it does not re-implement the rule engines. Repo-shaped (map-gaps G7): exposure and drift are *standing* conditions across all manifests, better scanned on a schedule (and in any IaC PR) than discovered one diff at a time.

### Key references

- **Checkov (Palo Alto Networks / Prisma Cloud, formerly Bridgecrew)** — https://github.com/bridgecrewio/checkov . The most widely-adopted open-source IaC scanner; 1,000+ built-in policies across Terraform/CloudFormation/K8s/Helm/ARM, **graph-based cross-resource checks** (e.g. a security group wired to a public subnet), and custom policies in Python or YAML. Standalone CLI is free.
  → mine: the default first scanner for Terraform/CloudFormation/K8s; its graph checks catch relationships a single-resource linter misses. Soft-failed or `--skip-check`'d en masse, it is theater (cross #30 suppression hygiene).
- **Trivy (Aqua Security) — IaC/misconfiguration scanning; tfsec is folded in** — https://github.com/aquasecurity/trivy . Aqua merged **tfsec into Trivy** (announced 2023, completed 2024); tfsec still runs but gets **no new checks**, and its `AVD-AWS-xxxx` IDs map unchanged into Trivy. For new work, use Trivy `config`/`misconfig`, not tfsec.
  → mine: if a repo still calls `tfsec`, that is a **stale-tool finding** — migrate to Trivy so post-2024 Terraform features are covered. One scanner (Trivy) covers IaC misconfig **and** image/dependency CVEs (cross #18).
- **kube-linter (StackRox / Red Hat) + hadolint** — https://github.com/stackrox/kube-linter . kube-linter checks Kubernetes YAML and Helm charts against best practices (no `latest` tag, resource requests/limits set, non-root, read-only root FS, no privileged); hadolint (DL3xxx) covers Dockerfiles (the Dockerfile mechanics themselves are #19's, but image-security defaults are shared).
  → mine: a K8s workload with **no resource limits** (noisy-neighbour / OOM-kill risk, cross #28), running **privileged / as root**, or pulling **`:latest`** is the recurring set — these are the kube-linter defaults worth asserting by hand.
- **Policy-as-code: OPA / Conftest (Rego) and HashiCorp Sentinel** — https://www.openpolicyagent.org/ , https://www.conftest.dev/ .
  → mine: org-specific guardrails (no public S3, mandatory tags, approved regions/instance types) belong in **versioned policy** evaluated in CI on the `plan`, not in a reviewer's memory — recommend codifying a repeated manual objection as a policy.
- **Drift detection: `terraform plan` (canonical), driftctl (maintenance mode), Snyk IaC** — https://developer.hashicorp.com/terraform/cli/commands/plan .
  → mine: a non-empty `terraform plan` against a supposedly-applied config **is** drift — someone changed live infra by hand (ClickOps), and the next apply will revert or fight it. `driftctl` is now maintenance-mode (Snyk moved drift detection into its platform); the always-available signal is `plan` in CI.
- **Cautionary — verify the tool still lives.** **Terrascan (Tenable) was archived 2025-11-20, read-only** — no new checks, no new provider/CVE coverage. A pipeline still gating on Terrascan has a **silently-decaying** gate.
  → mine: a concrete instance of this suite's standing rule — a canonical-but-dead scanner is a gap to close (migrate to Checkov/Trivy), not a gate to trust because it still exits zero (cross #19, #30).

### Tooling rules worth lifting

- **Checkov** — `checkov -d .`; built-in policy IDs `CKV_AWS_*` / `CKV_K8S_*` / `CKV2_*` (the `CKV2_` graph checks are the cross-resource ones); custom policies in Python/YAML; `--compact --quiet` for CI.
- **Trivy** — `trivy config <dir>` (IaC misconfig, includes the former tfsec rules `AVD-*`); `trivy k8s`; pairs with `trivy image` / `trivy fs` for CVEs so one tool spans IaC + supply chain.
- **kube-linter** — `kube-linter lint .` over K8s manifests/Helm; default checks: `latest-tag`, `no-read-only-root-fs`, `run-as-non-root`, `unset-cpu-requirements` / `unset-memory-requirements`, `privileged-container`, `dangling-service`.
- **hadolint** — `DL3008` (pin apt versions), `DL3007` (no `:latest` base), `DL3002` (no root `USER`), `DL3025` (JSON CMD) — image hygiene (Dockerfile *mechanics* owned by #19).
- **Conftest / OPA** — `conftest test plan.json` to enforce Rego policy on a `terraform show -json` plan; **Sentinel** for Terraform Cloud/Enterprise org policy.
- **`terraform plan` / `terraform validate` / `tflint`** — `validate` for syntax, `tflint` for provider-specific correctness + deprecations, `plan` (reviewed in the PR) as the blast-radius and drift signal; run `plan` in CI before any `apply`.

### Reviewable heuristics (skill-checklist seeds)

- **Blast radius of the change:** what does `terraform plan` (or the CloudFormation change set) say this actually does — **create, in-place update, or replace/destroy**? A `-/+` replace of a stateful resource (database, volume, bucket) is potential **data loss / downtime**; a destroy of anything stateful needs explicit confirmation and a backup (cross #20, #28).
- **Public exposure:** does the change open something to the world — `0.0.0.0/0` ingress, a public S3 bucket / blob container, a database with a public IP, a K8s `Service` of type `LoadBalancer` with no restriction? Default to private; flag any new public surface for explicit justification (security verdict owned by #14).
- **Over-broad IAM / least privilege:** wildcard `Action: "*"` or `Resource: "*"`, `AdministratorAccess`, or a role far broader than the workload needs? Scope to the specific actions/resources required (cross #14).
- **Secrets in plaintext or state:** are credentials hardcoded in `.tf` / vars / manifests, or written to **Terraform state** (which is plaintext)? Source from a secrets manager / sealed-secrets; ensure state is encrypted and access-controlled.
- **Unpinned modules & providers:** are Terraform `required_providers` / module sources and provider versions **pinned** (not floating to `latest`), and is the **state backend remote and locked** (not local `terraform.tfstate`)? Floating versions make the next apply non-reproducible (cross #18, #19).
- **Drift between declared and live:** does a `terraform plan` on supposedly-applied config come back **non-empty** (someone changed infra by hand)? ClickOps drift means the IaC is no longer the source of truth — reconcile or import it.
- **Container/workload defaults (K8s):** do Pods/Deployments set **resource requests and limits** (no limits → noisy-neighbour / OOM, cross #28), run **non-root** with a **read-only root filesystem**, avoid **`privileged` / hostNetwork / hostPath / docker-socket** mounts, and pin image digests (no `:latest`)?
- **Encryption & data protection:** is encryption-at-rest enabled on new storage (bucket / volume / DB) and TLS required in transit, rather than relying on a permissive default?
- **Tool currency & gate health:** is the IaC scanner in CI **maintained and actually running** (Checkov/Trivy current — not archived Terrascan or unmaintained tfsec), required to pass (not `continue-on-error`), and are its suppressions rule-scoped with a reason (cross #30)?
- **Illegal inputs unrepresentable at the module/resource boundary:** does a reusable module or custom resource constrain **its own inputs** so a caller can't instantiate an invalid configuration — a Terraform `variable` **`validation` block** rejecting an out-of-range or contradictory value at `plan` (the `type` constraint and `optional()` shape an input's *type and presence*, but only a `validation` block rejects a bad *value*), a Kubernetes CRD **`openAPIV3Schema`** / `x-kubernetes-validations` (CEL) rejecting an illegal field combination at admission before the operator ever acts on it? This is #10's make-illegal-states-unrepresentable / hard-to-misuse move applied to the IaC module's own input contract (cross #10, #13) — distinct from the org-guardrail **policy-as-code** below, which evaluates the *plan* rather than constraining the module's *inputs*.
- **Policy-as-code for repeated objections:** is an org guardrail that keeps coming up in review (mandatory tags, no public exposure, approved regions) **codified as OPA/Conftest/Sentinel policy** evaluated on the plan, rather than re-litigated by hand each PR?

---

## #40 Data-engineering & data-contract quality

> **Promoted v0.10 (map-gaps G17); lens built this phase.** The map was OLTP-app-centric: #20 owns the *operational* store's migration and persistence safety, #13 owns the *service* API contract we publish, #17 owns the quality of *code* tests — but nothing owned the **analytics/data plane**: whether a SQL/dbt/Spark **transformation is correct**, whether the change ships **data tests** proportionate to what it asserts, and whether an **event or analytics schema change breaks a downstream consumer**. That last one is the category's signature failure: an upstream field is renamed, retyped, or dropped, every service still compiles, CI is green, and the pipelines downstream rot silently for days. **G1 single-owner & boundary:** #40 owns transformation correctness, data-test adequacy, and producer↔consumer **data** contracts (events, analytics schemas, published tables). It **defers** the operational DDL mechanics of a store migration — locks, expand/contract, batched backfill — to **#20**; the request/response contract of a service API to **#13**; conformance to an external wire *format* standard (Avro/JSON-Schema/RFC formats, Unicode, dates) to **#37**; the PII/retention adjudication to **#27**; unit-test craft on pipeline *code* to **#17**; query cost/runtime to **#15**; and the fail-loud-vs-silent verdict on an empty or stale output to **#2**, naming the defect rather than re-deriving their checklists. **Detect-and-escalate (G8):** warehouse-level governance — org data ownership and stewardship, cost/quota policy, cross-team retention mandates — is surfaced with evidence and escalated to a data owner, never adjudicated here; the lens reviews **data-as-code in the repo**. **Shape:** `diff`, design-capable — its object is a changed model/pipeline/schema, and equally an event-schema proposal or pipeline design doc when one is present.

### Key references

- **dbt — data tests, model contracts, versions, and unit tests** — https://docs.getdbt.com/docs/build/data-tests → mine: the four generic tests as the minimum vocabulary (`unique`, `not_null`, `accepted_values`, `relationships`), singular tests as SQL returning failing rows, `severity: warn|error` as the gate/alert distinction, source **freshness** (`loaded_at_field` + `warn_after`/`error_after`), enforced **model contracts** (declared column names/types, checked at build), model **`access`** and **`versions`** as the deprecation mechanism for a published model, and **unit tests** (fixture-in/fixture-out on the model's SQL logic — the transformation-correctness tool that data tests are not).
- **Open Data Contract Standard (ODCS, Bitol / LF AI & Data)** — https://bitol-io.github.io/open-data-contract-standard/ — and the **Data Contract Specification** + `datacontract-cli` — https://datacontract.com/ → mine: a data contract is a *versioned, machine-checkable* artifact naming the schema, semantics, quality expectations, and the SLA between a producer and its consumers — not a wiki page. Contract-as-code is what makes "you broke my pipeline" a CI failure instead of an incident.
- **Andrew Jones — *Driving Data Quality with Data Contracts* (Packt, 2023)** → mine: the failure economics — data quality is cheapest to enforce at the **producer**, where the schema is authored, and most expensive downstream where consumers patch around drift. Push the check left to the emitting service, not the dashboard.
- **Confluent Schema Registry — compatibility types & schema evolution** — https://docs.confluent.io/platform/current/schema-registry/fundamentals/schema-evolution.html → mine: the compatibility lattice — `BACKWARD` (new schema reads old data: delete a field, add an *optional* field with a default), `FORWARD` (old schema reads new data: add a field, delete an *optional* field), `FULL`, their `_TRANSITIVE` variants, and `NONE`. The reviewable question is not "did the schema change" but "**which compatibility mode is configured, and does this change satisfy it across the whole history**."
- **Martin Kleppmann — *Designing Data-Intensive Applications*, ch. 4 (schema evolution)** → mine: writer's-schema vs. reader's-schema resolution. The **default value is what carries compatibility in both directions**: adding a field *with* a default is the canonical two-way-compatible change, and removing a field that *has* a default is likewise two-way-compatible. It is the fields *without* a default that break a direction — adding one breaks backward, removing one breaks forward — and a numeric promotion (`long`→`double`) is backward-only. Also: rolling deploys mean old and new producers/consumers coexist, so both directions matter at once.
- **Maxime Beauchemin — "Functional Data Engineering"** — https://maximebeauchemin.medium.com/functional-data-engineering-a-modern-paradigm-for-batch-data-processing-2327ec32c42a → mine: tasks should be **pure, deterministic, and idempotent** over **immutable, partitioned** data — a re-run of a partition overwrites rather than appends. This is the spine of incremental-model and backfill review: "what happens when this runs twice?"
- **Ralph Kimball — dimensional-modeling techniques (the four-step design process)** — https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/ → mine: **declare the grain** before anything else — one row means exactly one *what*. Most silent aggregate corruption is an undeclared or violated grain. Also SCD types 1/2/3 as the vocabulary for "does this change history or overwrite it?"
- **DAMA (DMBOK / DAMA UK) — the core data-quality dimensions** → mine: completeness, uniqueness, timeliness, validity, accuracy, consistency — the checklist for "are the tests on this model actually covering the ways it can be wrong," rather than a `not_null` on the primary key and nothing else.
- **Barr Moses / Monte Carlo — the five pillars of data observability** — https://www.montecarlodata.com/blog-what-is-data-observability/ → mine: **freshness, volume, distribution, schema, lineage** as the monitoring axes a pipeline change should leave covered; a model with no freshness or volume expectation fails silently by producing yesterday's data or zero rows (cross #2, #16).
- **SQL three-valued logic and the classic transformation traps** → mine: `NOT IN (subquery)` yields **no rows** if the subquery produces a single `NULL`; `COUNT(col)` skips `NULL`s where `COUNT(*)` does not; a predicate on the right-hand table in `WHERE` silently degrades a `LEFT JOIN` to an inner join; `UNION` dedupes (and hides) where `UNION ALL` does not. These are the data plane's off-by-one errors (cross #1, #4).
- **#20 / #13 / #37 boundary — see those sections.** #40 reviews the transformation and the data contract; the store's DDL mechanics stay #20, the service API stays #13, the wire-format standard stays #37.

### Tooling rules worth lifting

*(Mature, standardizing tooling exists across this whole category — per G5 the lens's job is to orchestrate and judge tool output, not to re-derive it by hand. `(verify)` names against your stack.)*

- **`dbt build` vs. `dbt test`** — not interchangeable, and the difference is the gate. **`dbt build`** runs models *and* their tests interleaved in DAG order, so an `error`-severity test failure skips the downstream resources that would have consumed the bad data; **`dbt test`** only runs tests against relations that already exist and builds nothing, so on its own it detects bad data after publication rather than preventing it. A pipeline whose CI runs `run` then `test` has no such gate. Note `severity: warn` does not skip dependents either — it reports and continues. **`dbt-checkpoint`** (pre-commit) mechanizes the boring half: `check-model-has-tests`, `check-model-has-description`, `check-script-has-no-table-name` (forces `ref()`/`source()` over hardcoded table names, keeping lineage real). `(verify)`
- **SQLFluff** — SQL linter/formatter with a dbt templater; catches ambiguous/unqualified column references, inconsistent aliasing, and structural smells before review. **SQLMesh** adds column-level lineage and a plan/diff of what a change does to downstream models. `(verify)`
- **Data-diff on the PR** — `data-diff` (Datafold) and **Recce** compare the PR branch's model output against production **row- and value-level**, turning "does this change the numbers?" from a judgment call into evidence. The single highest-value tool to demand on a transformation change.
- **Data-quality frameworks** — **Great Expectations** (`expect_column_values_to_not_be_null`, `..._to_be_unique`, `..._to_be_between`, `expect_table_row_count_to_be_between`), **Soda Core / SodaCL** (`missing_count`, `duplicate_count`, `freshness`, `schema` change checks), **elementary** (dbt-native anomaly/freshness monitors), **Deequ/PyDeequ** (Spark constraint verification), **pandera** / **patito** (dataframe schema validation in Python).
- **Contract & schema-compatibility gates in CI** — Confluent Schema Registry compatibility checks (or `buf breaking` for Protobuf, `graphql-inspector` for GraphQL-fronted data), and `datacontract-cli` to lint a contract and test a dataset against it. A schema change that never passes through a compatibility gate is unreviewed by construction.
- **Table-format schema evolution** — Apache Iceberg tracks columns by ID intrinsically, so a **rename** is metadata-only and a **retype** is an explicit, validated promotion. Delta Lake gets the same property **only once column mapping is enabled** (`delta.columnMapping.mode` — `id` at table creation, `name` for an existing table — which requires the supported reader/writer protocol versions and can restrict downstream features like streaming/CDC); on a Delta table without it, and on a raw file format (CSV / positional Parquet), a rename is a drop-plus-add and breaks readers. Check which substrate the table sits on *and* whether mapping is on before deciding whether a rename is safe. `(verify)`

### Reviewable heuristics (skill-checklist seeds)

- ★ **Declare and defend the grain.** What does one row of this model mean? A join to a one-to-many table **before** an aggregate silently multiplies rows and inflates every `SUM`/`COUNT` downstream — the data plane's most expensive quiet defect. Require a uniqueness test on the grain key (`unique`, or a compound `dbt_utils.unique_combination_of_columns`) on any new or re-grained model, and check every added join for fan-out.
- ★ **A schema change crossing a consumer boundary must clear a compatibility gate — in the direction that matters.** Renaming, dropping, retyping, or narrowing an event field or a published column can break readers that still compile, but *which* readers depends on direction: `BACKWARD` protects a new reader against old data, `FORWARD` protects an old reader against new data, and a rolling deploy means both coexist. Many changes satisfy one direction and not the other — under Avro schema resolution, **deleting a field that carries no default** and **promoting a numeric type** (`int`→`long`/`float`/`double`, `long`→`float`/`double`, `float`→`double`) are *backward*-compatible and *forward*-incompatible, so a `BACKWARD`-only subject accepts a change that breaks every consumer not yet upgraded. The default is what decides it: deleting a field that *does* have one stays compatible in both directions, because the old reader falls back on it. So do not reason from "the schema changed"; reason from: which mode is configured on this subject, is it enforced in CI, does the change satisfy it across the whole schema history (`_TRANSITIVE`), and — where it breaks a direction that matters — is there a version bump, a deprecation window, a stated deploy ordering, and a *named* consumer list? `NONE` is not a passing grade, and "nothing failed in CI" is not evidence when no consumer lives in this repo. A change can also be schema-legal and semantically wrong (a promotion that silently changes a money field's representation) — that is a separate finding, not a compatibility one.
- **Data tests proportional to what the model asserts.** A new or changed model should carry tests covering the dimensions it can actually be wrong on — `not_null` and `unique` on the grain, `accepted_values` on an enum/status, `relationships` for referential integrity, a freshness or volume expectation on a source. A model with zero tests is the data analog of untested code; a hundred generated per-column expectations is noise (cross #17, #11).
- **Transformation logic needs a *unit* test, not just a data test.** Data tests assert properties of the output *after* a run against real data; they cannot tell you a `CASE` branch or a window function is wrong on an input that hasn't occurred yet. Non-trivial logic — multi-branch `CASE`, window functions, deduplication, late-arriving handling — should have a fixture-in/fixture-out unit test (dbt unit tests, or the framework's equivalent).
- **NULL and empty-set semantics in SQL.** `NOT IN (subquery)` returns nothing when the subquery can yield `NULL` — use `NOT EXISTS` or an anti-join; `COUNT(col)` silently skips `NULL`s; a filter on the right-hand table in `WHERE` turns a `LEFT JOIN` into an inner join; `UNION` hides duplicates that `UNION ALL` would expose; a `JOIN` on a nullable key drops rows. Read every new predicate for three-valued logic (cross #1).
- **Idempotency of an incremental run.** Re-running the same partition or window must overwrite, not append or double-count: is `unique_key` (or the framework's merge key) set, is the incremental predicate deterministic (not `now()`-relative in a way that shifts each run), does a `--full-refresh` produce the same result as the incremental path, and is there a lookback window covering **late-arriving** rows? Ask "what happens when this runs twice" of every incremental model (cross #3).
- **Backfill and history rewrites.** A change to a transformation changes the *meaning* of already-published rows. Is a backfill needed to make history consistent, is it batched/resumable/idempotent, and is the partition immutable-and-overwritten rather than mutated in place? A change that silently applies only to new data leaves a discontinuity nobody documents. Delegate the store's DDL/lock mechanics to **#20**.
- **Type fidelity and silent coercion.** Money as `float`; a timestamp truncated in the warehouse's session timezone rather than a declared one; epoch seconds vs. milliseconds; a string→date implicit cast that yields `NULL` on the malformed rows instead of failing; a numeric widened or narrowed across a contract boundary. Precision lost in a transformation is unrecoverable downstream (cross #4, #37).
- **Duplicates and event-time vs. processing-time.** At-least-once delivery (Kafka, CDC, webhooks) means duplicate events are normal, not exceptional: is the consumer keyed/deduplicated, and does the aggregation window use **event time** where the semantics require it rather than whenever the batch happened to run? Late and out-of-order arrival is the default case, not the edge case.
- **Fail loud, not empty.** When a source is missing, stale, or returns zero rows, does the pipeline **fail** — or does it publish an empty/stale table that every dashboard downstream reads as "business went to zero"? Require a freshness and a volume expectation on the sources a model depends on; name the silent-success path and delegate the fail-loud verdict to **#2** (cross #16).
- **Lineage and downstream blast radius.** Is the model reached through `ref()`/`source()` (or the framework's equivalent) rather than a hardcoded table name, so lineage is real? Does the change name who reads this — declared consumers, exposures, registered subscribers — or is the blast radius simply unknown? An unknown blast radius on a published table is itself the finding (cross #21).
- **PII entering the analytics plane.** A new column, event field, or seed carrying personal data into a warehouse widens the exposure surface far beyond the service that collected it, and warehouse copies outlive their source. Flag the field and its path; **delegate minimization/retention/consent adjudication to #27**, and keep real PII out of fixtures and seed files (cross #17).
- **Escalate warehouse governance, don't adjudicate it (G8).** Org-level data ownership and stewardship, cross-team retention mandates, and cost/quota policy are surfaced with evidence and escalated to a data owner. This lens reviews **data-as-code in the repo** — the models, tests, contracts, and schemas in the diff.

---

## #41 Data-contract drift & pipeline health

> **Promoted v0.11 (map-gaps G17, the repo/cron arm); lens built this phase.** The scheduled companion to #40, and the same split as #29↔#39: **#40 reviews a data-plane *change* at diff time; #41 audits the data plane's *standing condition* — the drift that accumulates when no diff touches it at all.** A contract that was correct when it was written stops being correct because the data moved underneath it; a model that shipped with tests acquires twelve untested descendants; a freshness threshold set generously "for now" silently stops being able to fire. None of that appears in any diff, so no diff-shaped lens can ever see it. **G1 single-owner & boundary:** #41 owns the *analytics/data plane as it currently stands* — declared-contract-vs-observed-data divergence, test and expectation coverage across the model graph, deprecation windows that expired with live readers, ungated registry subjects, and lineage the graph cannot see. It does **not** re-review a change (that is #40, at diff time), does not own the *operational* store's declared-vs-live schema drift (**#20**), documentation drift (**#22**), suppression/monitoring-config/codegen drift (**#30**), or churn-and-complexity hotspots (**#21**). PII inventory findings are delegated to **#27**; the fail-loud verdict on a lapsed freshness expectation stays **#2**. **Detect-and-escalate (G8):** contract ownership, retention mandates, and whether a drifted contract should be re-negotiated or the producer corrected are data-owner calls, surfaced with evidence and escalated.
>
> **Evidence discipline — the defining constraint of this lens.** A repo audit reads **the repo**, not the warehouse. It can see declared contracts, model and test definitions, freshness configuration, the model graph, and whatever run artifacts, registry exports, or test results are checked in or reachable. It generally *cannot* observe the rows actually flowing. So every finding must state which of those it rests on, and a drift that can only be confirmed against live data is reported as **"declared X; could not verify against the live plane here"** — never as confirmed drift. Claiming observed drift from repo evidence alone is this lens's characteristic false positive, and its coverage statement (G19) should name the plane it could not reach.

### Key references

- **dbt — `exposures`, `sources`, model `versions`/`deprecation_date`, and the artifact files (`manifest.json`, `run_results.json`, `sources.json`)** — https://docs.getdbt.com/docs/build/exposures → mine: the repo already holds a machine-readable dependency graph. `exposures` declare the downstream consumers a `ref()` graph cannot see (dashboards, ML jobs, notebooks); `manifest.json` gives every model, test, and edge; `run_results.json` and `sources.json` give the last run's test outcomes and source-freshness results. Where those artifacts are present, an audit stops guessing and starts counting.
- **Open Data Contract Standard / Data Contract Specification + `datacontract-cli`** — https://datacontract.com/ → mine: the contract is a versioned artifact with a schema, quality expectations, an **owner**, and an SLA — so it is auditable as an artifact in its own right: does every published dataset have one, does it name a live owner, and has anything actually tested the dataset against it (`datacontract test`) rather than merely storing it?
- **Confluent Schema Registry — subject compatibility configuration** — https://docs.confluent.io/platform/current/schema-registry/fundamentals/schema-evolution.html → mine: compatibility is per-subject *configuration*, so it drifts independently of any schema change — a subject set to `NONE` (or left at a default nobody chose) gates nothing, and the repo's `.avsc`/`.proto` can silently diverge from the version actually registered. Both are standing conditions, invisible in a diff.
- **Andrew Jones — *Driving Data Quality with Data Contracts* (Packt, 2023)** → mine: a contract without an owner and an enforcement point is documentation. The audit question is not "is there a contract" but "is anything failing when it is violated, and does a named human hear about it."
- **Barr Moses / Monte Carlo — data observability's five pillars** — https://www.montecarlodata.com/blog-what-is-data-observability/ → mine: **freshness, volume, distribution, schema, lineage** as the coverage matrix to audit *against*. Score the model graph by which pillars have no expectation at all, rather than reviewing monitors one at a time.
- **Michael Feathers — *Working Effectively with Legacy Code*** → mine: "legacy code is code without tests," applied to the data plane — an untested model is one nobody can safely change. Rank by **downstream fan-out**: an untested model with thirty dependents is a different finding from an untested leaf.
- **#30 enforcement-apparatus parity — see that section.** A permanently-failing `severity: warn` test and a `continue-on-error` compatibility check are the data plane's version of an unjustified suppression and a soft-failed gate; #30 owns the general pattern, #41 the data-plane instance, and neither should re-derive the other.
- **#39 decision-record currency — the structural precedent.** Same shape one cluster over: an authoring-time lens (#29/#40) paired with a scheduled currency audit (#39/#41) that asks only whether *time* has invalidated something already declared.

### Tooling rules worth lifting

*(This audit is mostly **counting over an existing graph**, so it should orchestrate the tools that already emit that graph rather than re-deriving it by reading SQL. `(verify)` names against your stack.)*

- **dbt artifacts as the audit substrate** — parse `target/manifest.json` for the model/test/exposure graph, `run_results.json` for which tests actually ran and their outcomes, and `sources.json` for source-freshness results. `dbt-project-evaluator` packages many of these audits directly (models with no tests or description, direct source references bypassing staging, root/leaf models with no exposure, unused sources, rejoining of upstream concerns). `(verify)`
- **Coverage and graph scoring** — `dbt-coverage` reports per-model test and documentation coverage as a number that can be trended; `elementary` and `re_data` persist test results and freshness over time so "this monitor has been warning for three months" becomes queryable instead of anecdotal. `(verify)`
- **Contract and registry state** — `datacontract-cli` (`lint`, `test`) checks a dataset against its declared contract; the Schema Registry admin API exposes each subject's configured compatibility level and its registered versions, which is what makes "the repo's `.avsc` was never registered" a checkable claim. `(verify)`
- **Lineage completeness** — `sqlglot` / SQLMesh column-level lineage, or `dbt-checkpoint`'s `check-script-has-no-table-name`, to find hardcoded table references that the `ref()` graph cannot see. Every one of them is a hole in every blast-radius answer the graph gives.
- **Scheduling** — this is a cron-shaped audit; run it on the same cadence as the other repo audits and trend the counts, since the signal here is a **direction** (coverage falling, warn-only tests accumulating) more than any single snapshot.

### Reviewable heuristics (skill-checklist seeds)

- ★ **Declared contract vs. the plane it describes.** For each declared contract, published schema, or `accepted_values`/type declaration, is anything actually testing the dataset against it — and does the most recent available evidence (test results, contract-test run, registry state) show it still holding? Report a violation only from evidence you can point at; where the repo declares a constraint but holds no artifact showing it was ever checked, the finding is **"declared but unverified — no enforcement point in this repo,"** which is a real defect and a different one from "the data has drifted." Never assert observed drift you cannot observe.
- ★ **Test and expectation coverage across the model graph, ranked by fan-out.** Walk the graph rather than the file list: which models have no tests at all, no uniqueness test pinning their declared grain, or only `not_null` on a key? Rank by **downstream dependents plus declared exposures** — an untested model with thirty descendants is a systemic risk; an untested leaf is a nit. Report the ranked head and the trend, not every row.
- **Freshness and volume expectations: absent, lapsed, or decorative.** Which sources carry no `freshness` block at all; which thresholds are so wide they could not fire before a human noticed anyway; which have been in `warn` continuously long enough that nobody reads them. A monitor that cannot fail is not coverage (cross #2 for the fail-loud verdict, #30 for the general alert-fatigue pattern).
- **Expired deprecation windows with live readers.** A model or schema version marked deprecated, superseded, or past its `deprecation_date` that still has `ref()`s, registered subscribers, or exposures pointing at it. The window closed and nobody drained it — the removal is now permanently blocked or silently about to break someone.
- **Ungated subjects and soft-failed contract checks.** Registry subjects on `NONE` (or on a default nobody chose), compatibility checks present in CI but `continue-on-error` or not required, `datacontract test` wired but never run. The general pattern is #30's; the data-plane instance is this lens's, and it is the standing condition that lets every future breaking change through.
- **Repo-vs-registry divergence.** A `.avsc`/`.proto`/contract file in the repo with no corresponding registered version, or a registered version with no counterpart in the repo. Either way the source of truth is ambiguous, and reviewers have been reviewing the wrong artifact.
- **Orphaned and dead models.** Models nothing `ref()`s, with no exposure and no external consumer declared — dead transformations still consuming compute and misleading readers. Distinguish genuinely dead from **consumed-but-undeclared**: a model a BI tool reads without an exposure looks identical from inside the repo, so the finding is "no declared consumer" and the fix may be an exposure, not a deletion.
- **Lineage the graph cannot see.** Hardcoded table names instead of `ref()`/`source()`, cross-project references outside the graph, and models built by scripts outside the framework. Count and locate them, and state the consequence plainly: every blast-radius and impact answer this repo can give is under-reported by exactly these edges.
- **Permanently-failing or permanently-warning data tests.** A `severity: warn` test that has failed continuously is a suppression with extra steps; a test disabled "temporarily" with no dated reason is the data plane's `# noqa`. Report the accumulation and its trend (cross #30).
- **Unowned contracts and stale ownership.** A published dataset or contract with no named owner, or one naming a team, rota, or CODEOWNERS entry that no longer resolves. This is the escalation trigger, not a verdict: **detect and escalate to a data owner (G8)** — who should own it, and whether a drifted contract gets re-negotiated or the producer corrected, are not this lens's calls.
- **PII inventory drift.** Columns and event fields carrying personal data that are not covered by whatever data-classification, retention, or contract declaration the repo keeps. Flag the field and the gap between the inventory and the schemas; **delegate the minimization/retention/lawful-basis adjudication to #27** (cross #17 for real PII in seeds and fixtures).
- **Report the direction, and state what you could not reach.** Findings here are standing conditions, so a snapshot is weaker than a trend: prefer "test coverage on the marts layer fell from 71% to 58% across the last four scans" to a bare percentage, and always close with the coverage statement this audit owes — which artifacts were available, which were absent, and that the live plane was not observed from here (G19).

---

## Open threads

- **#17 over-mocking ↔ #11 dependency-elimination**: both push toward real collaborators/fakes over mocks. A shared "minimize mocking" stance is needed so the test-quality skill and the simplicity skill agree.
- **CVE scanning has three claimants** — #18 (deps), #14 (A06), #25 (LLM03). Single owner needed (map-gaps G1); SBOM (#18) also feeds license review in #27.
- **#19 fitness functions ↔ #12 architecture**: ArchUnit/import-linter rules are *authored* as architecture concerns (#12) but *run* as CI gates (#19). Decide where the skill responsibility sits.
- **#20 is the densest single-source category**: `strong_migrations`' unsafe-op catalog is the highest-value checklist seed in this whole cluster. Migration safety also overlaps #3 (online-change concurrency) and #2 (transaction/rollback) — a combined "safe data change" behavior is attractive.
- **Diff-shaped vs repo/cron-shaped (map-gaps G7)**: most of this cluster is diff-reviewable, but **dependency freshness (#18), stale-flag cleanup (#26), and schema drift (#20)** are *standing* conditions better checked on a schedule than in a single PR. Implies some Cluster-V skills are maintenance/cron-shaped, not review-shaped (cross open-question Q8).
- **Feature-flag lifecycle** is triple-booked (#12/#16/#26); canonical home proposed as #26 (map-gaps G1).
- **IaC/workflow surface added (2026-06-12):** hadolint/Checkov/tflint/kube-linter/actionlint/zizmor rules + five heuristics now live in #19. The seam mirrors G1: cloud *misconfiguration* findings are security findings (#14 owns the verdict, A05), and environment-pinning overlaps #26 portability — proposed split: **#19 owns the pipeline/workflow/manifest mechanics; #14 owns the security adjudication.** If IaC-heavy repos prove to need more, this is a candidate for its own review behavior (noted in taxonomy residual candidates).
