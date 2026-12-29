# Research — Cluster I: Correctness & Robustness

> Part of code-quality-atlas phase-1 research (see ../taxonomy.md). Generated 2026-06-09 via web research. Citations web-verified on 2026-06-09 except where marked `(verify)`. This file is the **exemplar/template** the other cluster files mirror.

## Template notes

Each taxonomy category gets three sections:

- **Key references** — `author/org — title` + URL only when verified; each with a `→ mine:` note (the specific idea/heuristic we'd take).
- **Tooling rules worth lifting** — real rule identifiers from real tools, grouped by tool, each with its one-line meaning. These are pre-validated, real-world heuristics.
- **Reviewable heuristics (skill-checklist seeds)** — crisp, checkable criteria an LLM reviewer can apply to a diff. These become skill checklists. Where mature linters already cover a check, the skill's job is to *triage tool output*; the unique value is the semantic checks tools can't do (does this match intent?).

`(verify)` = asserted from knowledge, not confirmed against a live source this pass.

---

## #1 Functional correctness & logic

### Key references

- **Moseley & Marks — "Out of the Tar Pit" (2006)** — https://curtclifton.net/papers/MoseleyMarks06a.pdf → mine: *state* and *control* are the prime sources of accidental complexity; minimizing mutable state is what makes correctness tractable. (Cross-links #4, #11.)
- **Steve McConnell — *Code Complete* (2nd ed.), "Defensive Programming"** → mine: assertions, barricades, and explicit boundary handling; validate at the barricade, assert internally.
- **Glenford Myers — *The Art of Software Testing* (boundary-value analysis)** `(verify)` → mine: bugs cluster at boundaries; review the 0/1/n−1/n/empty/max transitions explicitly.
- **John Regehr — "A Guide to Undefined Behavior in C and C++"** `(verify URL)` → mine: when behavior is undefined/unspecified the compiler may do anything; relevant to determinism and portability (#26).
- **Tony Hoare — "Null References: The Billion Dollar Mistake"** `(verify URL)` → mine: null is a pervasive correctness hazard; prefer designs where absence is encoded in the type (cross-links #10).

### Tooling rules worth lifting

- **ESLint (all in `recommended`):** `no-unreachable` (code after return/throw/break), `no-unreachable-loop` (body runs ≤1×), `no-fallthrough` (switch fallthrough), `no-constant-condition` & `no-constant-binary-expression` (always-true/false → dead branch or bug), `no-dupe-keys` / `no-dupe-args` (silently dropped), `no-self-assign` / `no-self-compare`, `no-unmodified-loop-condition` (likely infinite loop), `array-callback-return` (map/filter/reduce callback missing return), `default-case-last`, `no-cond-assign` (`=` where `==` meant).
- **typescript-eslint (type-checked):** `no-unnecessary-condition` (type is always truthy/falsy → dead branch), `switch-exhaustiveness-check` (non-exhaustive union switch), `no-base-to-string` (stringifies `[object Object]`).
- **RuboCop Lint:** `Lint/UnreachableCode`, `Lint/UnreachableLoop`, `Lint/DuplicateMethods`, `Lint/IdentityComparison` (`equal?` when `==` meant), `Lint/UselessAssignment`.
- **Dead-code detectors:** Vulture (Python), ts-prune / Knip (TS), `golang.org/x/tools/cmd/deadcode`, staticcheck `U1000` (unused), RuboCop `Lint/UselessAssignment`.

### Reviewable heuristics (skill-checklist seeds)

- Does every branch and early return preserve the function's stated invariant/postcondition?
- Are boundary values (0, 1, n−1, n, empty, max, negative) explicitly handled — and tested?
- Any off-by-one in ranges, slices, loop bounds, inclusive/exclusive ends?
- Is every externally-sourced value null/undefined-checked at the boundary, or typed non-null?
- Does every `switch`/`match` cover all cases or carry a safe, explicit default?
- Any always-true/false condition (dead branch) or unreachable code after a terminator?
- Right comparison operator everywhere (value vs identity; never exact-`==` on floats — see #4)?
- Is behavior deterministic — no reliance on map iteration order, unseeded randomness, or wall-clock (cross #3, #25)?
- For each loop: does it always make progress and terminate?
- Does the change keep the function total over its input type, or is partiality documented?
- Does the implementation actually match the spec/PR description's stated intent (the check no linter can do)?
- ★ **Consumer contract across the diff:** when a change introduces, renames, or changes the signature, return shape, or null/error behavior of a function, helper, or exported value, does every consumer touched by the diff — and elsewhere in the repo, where visible — pass what it now expects and use what it now actually returns? High-yield shapes: a wrapper handed to code that reads the payload (a `safeParse`-style `{success, data, error}` result stored as the value itself, a raw `Response` read as its already-parsed body), two same-typed parameters swapped or an id passed under the wrong name, and a return that became nullable, async, or differently shaped without every call site adjusting.
- ★ **Guards resolve to their definitions:** before reporting a missing or absent check at a call site, trace the flag, predicate, or early return that actually dominates it back to where it's defined — including a definition introduced or changed elsewhere in this same diff — rather than flagging a guard as missing because its definition isn't adjacent to the use site.
- ★ **A file/module move is a consumer-contract change, not a no-op:** in most languages the file path *is* the module's import/namespace path, so renaming or relocating a file changes the interface every importer depends on, the same as a signature change above. When the diff carries a move (rename-detected, not an add+delete pair — resolve with `git diff -M`/`previous_filename` rather than losing the signal), check that every importer, re-export, path alias, dynamic or string-literal import (`require("old/path")`), and test mock keyed on the old path (`jest.mock("old/path", …)`) was updated — not just the files the diff happened to touch. A stale reference to the old path fails loudly at load (`Cannot find module`/404) unless the old path still resolves to something — a left-behind re-export shim, a duplicate file, or a path alias — in which case a string-keyed mock silently stops applying and the test starts exercising the real, unmocked implementation instead.
- **A fallback or merge carries every field of the record:** when code builds a result by merging two attempts, or falls back to an earlier result because a later step was refused, failed, or failed validation, list the record's fields and check each is carried, recomputed, or deliberately dropped — not only the primary payload. The usual miss is a secondary field: the merge keeps the accepted items but loses the rejected or dropped list that was blocking approval, or the fallback restores the earlier answer but keeps the later attempt's counters, or keeps the earlier counters after the later attempt really did run work. A field that silently reverts is a wrong result, not a cosmetic one, when anything downstream gates on it.
- **Record an outcome after the decision it reports, not before:** a status, label, chosen model, or "handed off" mark written before the step that can still refuse, filter, or change it reports something that did not happen — a label set before a reservation that is then refused, a model name logged before routing swaps the model, a candidate marked handed off before a filter drops it (so a later round skips it). Check that each recorded outcome is written from the value actually used, after the last point that can change it.
- **A second run into the same output location:** for code that writes into a directory, prefix, or store keyed by name, ask what a second run with *different* inputs does to what the first run left. Files the second run no longer produces stay behind and are read later as current: a rebuild that records an input as absent but leaves the old copy on disk for a reader to serve, an export of fewer items into the same folder that leaves the dropped item's file for the next consumer that reads the whole folder. Clear the target, refuse a non-empty one, or have readers trust a manifest the run writes — and check the reader actually follows that choice.
- **A design that adds a multi-phase pipeline (design mode):** for a plan or design doc that adds phases run in order — setup then run, build then deploy, migrate then serve — walk the phases in order and ask, for each: what it consumes and produces; what happens to an input the change deletes or renames; what happens when two sources write the same path; whether it depends on something a *later* phase starts (a migration that needs the database the next phase boots); and what observable signal its failure produces. A phase whose failure has no defined outcome, or whose inputs conflict with another source with no stated rule, is a finding against the plan, not a question for implementation time.
- **A swapped guard is set on every path that set the old one:** when a change replaces the condition that stops a repeat or blocks a transition — a `nudged` flag replaced by a check on `finalizing`, a boolean replaced by a state enum, one sentinel by another — list every place that made the *old* condition true and check each one also makes the *new* condition true. A path that set only a sibling flag (a reserve-hit or stall flag, not the one the new guard reads) now lets the repeat through: a second nudge, a second charge, a second post. The new guard's own tests usually cover only the path the change was written for.
- **Classifying a change by its files: any vs. all, and both sides of a rename:** for code that buckets a diff by path or by changed lines (risk scoring, routing, "docs-only", caller maps), try the mixed set — one risky file plus one harmless one — and check the risky file still counts (an "all files are X" test that a README added to a dependency bump turns false, after which a weaker rule decides). Check a rename by *both* paths, not only the destination (a policy file renamed into `docs/` is not a docs change); a file changed only by removals (absent from "added lines" but still changed); and lines just outside the span the code measures (a decorator above a function, a signature line).
- **A limit that stops early says what it skipped:** every cap, slice, or early `break` in a scan, search, or listing — a symbol cap, a file-count bound, a page limit — must surface that it cut, and what, to whoever reads the result. A result cut silently reads as complete: a caller map that stopped after N files, or dropped the removed symbols past the cap, says "no other callers" when it never looked. Check each bound has a matching "not searched" or "truncated at N" signal, including caps on secondary lists, not only the main one.
- **Normalization that can leave nothing:** when code compares, dedupes, or classifies by a normalized form — words longer than two letters, lowercased tokens, stripped punctuation, a hash of significant fields — ask what an input made only of the dropped parts normalizes to. An empty set or empty string then compares equal to everything or to nothing, and the branch that handles it is usually the wrong one: a statement of short words judged a restatement of any other, a blank title matching every record. Check the empty normalized value has its own explicit outcome.
- **The writer accepts what the reader rejects:** when one function writes a value (an exporter, a serializer, a config writer) and another reads it back, check both apply the same validation. A writer that tests truthiness (`if note:`) while the reader rejects whitespace-only text, or a writer that allows a field the loader's schema forbids, produces a file the system cannot read back — found only on the next load. Find the reader's validator and check the writer enforces it before writing.
- **A span is excluded or matched as a whole, not by its first line:** when code skips, dedupes, or credits by location and a location can be a range (`a.py:10-20`), check every comparison uses the whole range. Excluding only the start line lets a line inside the parent's own span count as a new, separate hit — inflating a grade, a count, or a sibling list.
- **A prefix or anchor pattern must not consume content:** a regex that marks where content starts — `^\+[^+]` to skip the `+++` diff header — consumes the first content character, so a pattern meant to match at the start of that content (`eval\(`) misses a call that starts directly after the `+`. Use a lookahead for the exclusion (`^\+(?!\+)`), or strip the marker before matching, and try the shortest input that starts straight after the marker. A lookahead placed after a greedy run backtracks too (`^\s*(?!#)` still matches an indented comment line): put it at the anchor (`^(?!\s*#)`).
- **Recursion on nested untrusted input:** parsing nested data from outside (`json.loads`, a recursive walker over a tree, an XML or YAML load) raises `RecursionError` on deep enough nesting in Python, which `except ValueError` / `json.JSONDecodeError` does not catch. Where the caller expects a parse failure to fall into a fallback or retry path, check the except clause covers the depth error too, or the nesting depth is bounded first. A byte limit alone may not be enough: the depth that raises it depends on the Python version, and on CPython 3.13 valid JSON nested 10,000 deep, about 20 KB, already does.
- ★ **A hand-written parser is checked against the spec of what it parses:** when a change adds or edits code that parses a format someone else defined — Markdown (CommonMark/GFM), pip requirement lines, TOML/INI/YAML config, CSV, a language's declarations, git or CLI output, HTTP headers, version specifiers — or that classifies free text by pattern (severity labels, "no findings" phrasing), the edge cases worth checking are that format's own rules, not ones imagined from the code. If a maintained library already parses the format, name it as the remedy for whatever the rules below show the parser getting wrong (a hand parser that gets its caller's inputs right is not a defect for being hand-written). Either way, since the author may keep the hand parser, name the spec, list the rules the parser must honour as rule / sample input / expected result (for Markdown: indented code blocks, fences of three or more backticks or tildes closed only by a fence at least as long and no more than three spaces indented, an unclosed fence ending with its container, code spans that cannot cross a block, list-item indentation; for requirement lines: continuations, comments, environment markers, `==1.2.*`), run each sample against the head, and report each rule the parser gets wrong. For a free-text classifier, write ten phrasings a real reply could use — negations, counts of zero, a label word used as an adjective, a clause after the label — and run them all. One edge case found and fixed is not the parser checked: the other rules are usually still open, and each fix round adds new ones.
- **Confirm a boundary suspicion with a five-line probe when you can run code:** for the checks above and other parsing or classification doubts, a short `python -c` (or the language's REPL) on the exact input settles the question faster than reading: the regex against `+eval(x)`, the normalizer on `'a b c'`, `json.loads('[' * 100000)`. Report the probe and its output with the finding. When no code can run, say the finding is from reading and name the input to try.

---

## #2 Error handling & resilience

### Key references

- **Michael Nygard — *Release It!* (2nd ed.), Stability Patterns & Antipatterns** — https://pragprog.com/titles/mnee2/release-it-second-edition/ → mine: the canonical catalog — Timeout, Circuit Breaker, Bulkhead, Steady State; integration points are where systems crack, so every remote call needs a timeout + a failure plan.
- **Joe Duffy — "The Error Model" (2016)** `(verify URL)` → mine: separate *bugs* (programmer errors → fail-fast/abandon) from *recoverable conditions* (→ typed, handled errors); design which is which rather than catching everything.
- **The Go Blog — "Error handling and Go"** `(verify URL)` → mine: errors are values; wrap with context; handle at the layer that can act.
- **Alexis King — "Parse, Don't Validate"** `(verify URL)` (cross #10) → mine: validate once at the boundary and encode success in the type so downstream code can't re-fail.
- **ISO/IEC 25010:2023 — *Safety* (new top-level product-quality characteristic)** — https://iso25000.com/index.php/en/iso-25000-standards/iso-25010 → mine: the 2023 revision adds **safety** — freedom from unacceptable risk of *harm* to people, property, or environment — as a characteristic distinct from **security** (freedom from *attacker* misuse). The diff-visible slice is **fail-safe / fail-closed defaults**: when an operation fails, control should resolve toward a *safe* state, not a harmful one. Deep hazard analysis (ISO 26262, IEC 61508, DO-178C) is specialist work that escalates to a human owner; the reviewable question is the *direction* a failure resolves.

### Tooling rules worth lifting

- **typescript-eslint:** `no-floating-promises` (unhandled async error/rejection), `no-misused-promises`, `await-thenable`, `require-await`, `no-throw-literal` `(verify name)` (throw `Error`, not strings).
- **ESLint:** `no-empty` (empty catch block), `prefer-promise-reject-errors`, `no-ex-assign`.
- **RuboCop Lint/Style:** `Lint/SuppressedException` (empty `rescue`), `Lint/RescueException` (rescuing `Exception` is too broad), `Lint/ShadowedException`, `Style/RescueStandardError`.
- **Python — Pylint/Ruff/Bandit:** Pylint `W0702` (bare `except:`), `W0703`/`broad-exception-caught`; Ruff `E722` (bare except); Bandit `B110` (`try/except/pass`), `B112` (`try/except/continue`).
- **Go:** `errcheck` (unchecked returned errors), `wrapcheck` `(verify)` (wrap errors crossing boundaries), `nilerr` `(verify)` (returning nil where err is non-nil).
- **Sonar / CWE:** CWE-390 "Detection of Error Condition Without Action"; CWE-391 "Unchecked Error Condition".

### Reviewable heuristics (skill-checklist seeds)

- Is any error swallowed — empty catch/`rescue`, `except: pass`, ignored Go `err`, discarded Result?
- Does each handler narrow to the *expected* exception type, not a blanket catch-all?
- On failure does it **fail loud** (surface + log with context) or **degrade intentionally** — never silently?
- ★ **Fail toward safe, not toward harm (ISO/IEC 25010:2023 *safety*):** when an operation fails or a guard cannot be evaluated, does control land in a *safe* state or a *harmful* one? Fail **closed** on an auth / permission / quota / limit check that errors or times out (deny, do not default-allow); a destructive, financial, or physical action defaults to the **no-op / abort**, not the action; a failed validation **rejects** rather than passing the value through unchecked; a missing or disabled safety control **blocks** rather than bypasses. This is *harm-prevention* — distinct from fail-*loud* (visibility, above) and from #14 security (attacker-prevention). Surface the harmful default; the acceptable-risk threshold and any formal hazard analysis (ISO 26262 / IEC 61508 / DO-178C) escalate to a human owner (detect-and-route), out of scope here.
- Do error messages carry actionable context (what failed, key inputs, remediation) without leaking secrets/PII (cross #14/#16)?
- Does every remote/IO call have a timeout? Retries with capped backoff + jitter, not unbounded?
- Is there a fallback / circuit breaker for a dependency that fails repeatedly?
- On partial failure, is state left consistent / rolled back (transaction boundaries — cross #20)?
- Is the error handled at the layer that can actually do something, vs. caught-and-rethrown noise?
- ★ **Root cause vs. band-aid (esp. bug fixes):** does the fix resolve the underlying cause, or paper over a symptom — catch-and-ignore the error, special-case the one bad input, retry a flaky call, bump a timeout, drop a null guard at the crash site? A symptom-level patch that leaves the cause live is a finding even when it makes the reported case pass; ask what *produced* the bad state (5-whys) and whether this change addresses that level, not just the visible failure.
- Is input validated once at the trust boundary (parse-don't-validate)?
- Are all async rejections handled (no floating promises)?
- Are *bugs* (assertion-worthy) treated differently from *recoverable errors*?
- **Bulk non-ASCII text substitutions can silently corrupt content:** a find-replace, codemod, or bulk-rename whose pattern or replacement contains non-ASCII text (em-dashes, curly quotes, accented or non-Latin characters) can exit 0 while either matching nothing — an encoding mismatch between the pattern and the file — or double-encoding the replacement into mojibake. Neither failure is caught by a formatter or linter, since the result stays syntactically valid text or markup; this is a silent-corruption pattern, not a silent-no-op one, so a clean formatting/lint run does not clear it. When a diff shows this kind of bulk substitution, verify against the written file's actual bytes rather than trusting the tool's exit code — scan for common UTF-8 double-encoding byte sequences, or compare the resulting distinct values against what they're expected to be — not just their count, since a corrupting substitution can preserve how many distinct values there are while changing what they say — rather than only grepping for the old value's absence. When that byte-level check genuinely cannot be run from what's available (e.g. reviewing a diff without repo access), say so explicitly under **Coverage & limitations** rather than letting a clean formatter/lint pass stand in for it.

---

## #3 Concurrency, async & distributed correctness

### Key references

- **Brian Goetz et al. — *Java Concurrency in Practice*** → mine: happens-before, atomicity vs. visibility, safe publication — the vocabulary for reasoning about shared mutable state.
- **Martin Kleppmann — *Designing Data-Intensive Applications*** → mine: replication/consistency models, the perils of distributed time, and "exactly-once" reframed as idempotency.
- **Leslie Lamport — "Time, Clocks, and the Ordering of Events in a Distributed System" (CACM, 1978)** → mine: the *happens-before* partial order; you cannot rely on wall-clock ordering across nodes.
- **Idempotent Consumer pattern (multiple sources, 2024–2026)** — e.g. https://www.milanjovanovic.tech/blog/the-idempotent-consumer-pattern-in-dotnet-and-why-you-need-it → mine: at-least-once delivery + idempotent processing ≈ effective exactly-once; dedupe on a stable business key, stored with the operation, with a TTL.
- **Julik Tarkhanov — frontend race reviews (prior art)** `(verify URL)` → mine: DOM-lifecycle / event-timing races in JS/Stimulus controllers (node gone after `await`).

### Tooling rules worth lifting

- **ESLint / typescript-eslint:** `require-atomic-updates` (read-modify-write across `await`/`yield` → race), `no-await-in-loop` (often accidental sequential where `Promise.all` was meant — correctness + perf), `no-floating-promises`, `no-misused-promises`.
- **Go:** `go test -race` — dynamic data-race detector; **no false positives, but only catches races your tests actually exercise; misses deadlocks, livelocks, and logical races** (https://go.dev/doc/articles/race_detector). `go vet` analyzers: `copylocks` (lock copied by value), `atomic` (misuse of `sync/atomic`), `lostcancel` (context cancel func not called → leak; cross #4).
- **JVM:** SpotBugs multithreaded-correctness detectors (e.g. `IS2_INCONSISTENT_SYNC`); Error Prone `@GuardedBy`.
- **Ruby:** `rubocop-thread_safety` — `ThreadSafety/ClassAndModuleAttributes`, `ThreadSafety/MutableClassInstanceVariable`.
- **C/C++/Go:** ThreadSanitizer (TSan) for data races; **Helgrind** (Valgrind) for lock-order/deadlock.

### Reviewable heuristics (skill-checklist seeds)

- Is shared mutable state touched by multiple threads/tasks without synchronization?
- Any check-then-act / read-modify-write that spans an `await`/`yield` and isn't atomic?
- Could two concurrent requests interleave to break an invariant (lost update, double-spend)?
- Are locks acquired in a consistent global order, with minimal scope (deadlock avoidance)?
- Are all promises awaited/handled, and is concurrency *intentional* (`Promise.all`) vs. accidental sequential?
- For message consumers: is processing **idempotent** and keyed on a stable id (at-least-once-safe)?
- Does the code assume wall-clock ordering across nodes/processes (clock skew)?
- Does it assume **exactly-once delivery** (it doesn't exist — needs dedupe)?
- Are cancellation/timeouts propagated and is cleanup guaranteed on cancel?
- Frontend: after an `await`, does the handler assume the DOM node / component still exists?
- Is there a test that actually exercises the concurrent path (so `-race`/TSan can fire)?

---

## #4 Resource & state management

### Key references

- **David Goldberg — "What Every Computer Scientist Should Know About Floating-Point Arithmetic" (ACM Computing Surveys, 1991)** — https://docs.oracle.com/cd/E19957-01/806-3568/ncg_goldberg.html → mine: representability/rounding; never compare floats for exact equality; use decimal for money.
- **Noah Sussman — "Falsehoods Programmers Believe About Time"** — https://infiniteundo.com/post/25326999628/falsehoods-programmers-believe-about-time → mine: 34 time assumptions that break (DST, leap, "24h in a day"); a ready-made review checklist for date/time code.
- **Martin Fowler — "Money" pattern (P of EAA)** `(verify URL)` → mine: represent money as integer minor units or a `Money(amount, currency)` type; never float; carry currency.
- **Michael Nygard — *Release It!*, "Steady State"** — https://pragprog.com/titles/mnee2/release-it-second-edition/ → mine: anything that accumulates (logs, temp files, connections, cache) needs cleanup at the same rate it's produced.
- **RAII / ownership (C++, Rust)** → mine: tie resource lifetime to scope; prefer `with`/`using`/`defer`/`ensure` over manual close.

### Tooling rules worth lifting

- **Go:** `bodyclose` (HTTP response body), `sqlclosecheck` (`database/sql`), `rowserrcheck` (`rows.Err()`), `go vet lostcancel` (context), `ineffassign` (state written, never read).
- **Python:** Pylint `R1732` (`consider-using-with` — use a context manager), Ruff `SIM115` (open without context manager), Bandit `B110`.
- **RuboCop:** `Lint/FloatComparison` (exact `==`/`!=` on floats), `Lint/UselessAssignment` (state never read).
- **ESLint:** `no-unused-vars` (dead state); time/money have thin core-rule coverage → heuristic-led.
- **C/C++:** Valgrind/Memcheck, AddressSanitizer + LeakSanitizer (handle/memory leaks).

### Reviewable heuristics (skill-checklist seeds)

- Is every acquired resource (file, socket, connection, lock, cursor) released on **all** paths including errors (`with`/`using`/`defer`/`ensure`)?
- Does anything that grows (logs, cache, queue, temp files, sessions) have a bound / eviction / TTL (steady state)?
- Money/currency stored as integer minor units or a decimal `Money` type — never binary float — and currency carried?
- Float comparisons use a tolerance, not `==`?
- ★ Are numeric overflow/underflow and counter wraparound considered for the actual value ranges?
- Time stored/compared in UTC; timezone/DST handled only at edges; no "always 24h/365d" assumptions?
- Are elapsed durations measured with a **monotonic** clock, not wall-clock (which can jump backward)?
- ★ **Calendar/clock time-bombs (correct at merge, detonates on a future date):** does date/time logic survive the triggers that pass review only because today is an ordinary day — leap year (Feb 29) and leap second, DST spring-forward/fall-back gaps and overlaps, month/year rollover, and the 32-bit `time_t` **epoch-2038** ceiling? Flag hardcoded years/dates, `day + 1`-style arithmetic that ignores real calendars, and "always 365 days / 24 hours" assumptions — latent defects that a clock eventually arms.
- Is mutable shared state minimized and is ownership (who may mutate) clear?
- Are caches invalidated correctly on the underlying change (cross #15)?
- Are connection pools bounded and reused, with no per-request unbounded resource creation?

---

## #48 First read of the whole change (diff-time)

> **Promoted v0.17; lens built this phase.** Field-driven: on the 2026-12-13 ReviewBench dev A/B, adding one checklist-free "read every changed line" lens ahead of the category lenses lifted golden matches from 21 to 33 of 60 across 8 PRs (candidates 59 to 90), at about the same review cost. The Claude Code routine reaches the same place by construction: one context reads the whole change with every lens in view, so a defect that sits between two checklists still gets noticed. The service's per-lens fan-out has no such pass, and the Major findings the routine reports that the lenses miss are mostly of this kind (a value set under one name and read under another, a type that misses a returned case, a sibling that already guards where this one does not).
>
> **G1 single-owner & boundary.** `#48` owns one question: **reading each changed hunk at the head revision with its surrounding function, does anything in it disagree with its own name, comment, description, the rest of the change, or its sibling code?** It owns the *plain read*, not any category's depth. It does **not** own:
>
> - **`#1 tracing-correctness-and-invariants`**: invariants, boundaries and exhaustiveness traced per branch. `#48` notices that something looks off; when the question needs the trace, the finding is `#1`'s.
> - **`#2`/`#4`/`#3`**: swallowed errors, resource and state handling, races. Those lenses own the checklists; `#48` reports a concrete slip it saw and leaves the category judgement to them.
> - **`#46 checking-doc-claims-against-code`**: sentences in prose. `#48` checks the docs, examples and config lines in the change only against the code they name.
> - **`#47`/`#17`**: whether tests earn their place or are well written. `#48` asks only whether a new code path has a test at all and whether a test's name matches what it asserts.
> - **Style a formatter or linter owns.**
>
> **Recall first.** A concrete defect in a changed line is a finding at any severity, including a misleading name or a stale comment. A suspicion with no read or grep behind it is not.

### Key references

- **Alberto Bacchelli & Christian Bird, "Expectations, Outcomes, and Challenges of Modern Code Review" (ICSE 2013)** `(verify exact claims before quoting)` → mine: reviewers report that *understanding the change* is the main difficulty, and that finding defects is only one of the outcomes of review; a pass that reads the whole change for understanding is a different activity from a per-category checklist.
- **Caitlin Sadowski et al., "Modern Code Review: A Case Study at Google" (ICSE-SEIP 2018)** `(verify exact claims before quoting)` → mine: review at scale is lightweight and reads the whole change in context; this is the activity the lens reproduces.
- **Michael Fagan, "Design and Code Inspections to Reduce Errors in Program Development" (IBM Systems Journal, 1976)** `(verify)` → mine: inspection as a line-by-line read of the artifact against its stated intent, not a hunt for one defect class.
- **This repository's own A/B (2026-12-13, ReviewBench dev PRs)** → mine: the evidence that a checklist-free first read adds matches the category lenses do not. One repetition on eight PRs; treat as promising, not proof.

### Tooling rules worth lifting

*(**Deterministic tools do not cover this category.** What a plain reader notices is by definition what no configured rule checks. The grounding pre-pass has nothing to feed it beyond the repo's type checker and linter output, which the other lenses already use. The lens confirms each suspicion with a read or a grep, not a tool.)*

### Reviewable heuristics (skill-checklist seeds)

- ★ **Does the hunk do what its name, docstring, comment, commit message, or PR description says?** Read the description's claims and check each against the code at the head revision.
- ★ **Does the hunk agree with the rest of the change?** Two copies of the same logic that have drifted apart; a value set in one place and read under another name; a type annotation that misses a case the code returns (None, an error, an empty list); a renamed thing still used under its old name; an opening tag or bracket with a mismatched close.
- ★ **Does the hunk agree with the rest of its file?** A sibling function in the same file that already guards, limits, escapes, closes, or logs where this one does not. Name the sibling.
- ★ **Is every new branch reachable and every error path handled?** A flag that is always true, a result always reported as success, a status that is never set.
- **Do the change's tests test what their names say, and does a new code path have a test at all?** Test necessity and quality in depth are `#47`/`#17`'s.
- **Do the docs, examples, config, and changelog lines in the change match the code they describe?** Names, arguments, defaults, file names.
- **Typos and copy-paste slips** in identifiers, strings, paths, keys, and user-facing text that change behavior or mislead a reader.
- ★ **Confirm before reporting.** Find the caller, the sibling, or the definition that proves the mismatch with a read or a grep; a suspicion without one is not a finding.
- **Report each concrete defect separately with its own location**, small ones included. Do not restate a finding another lens owns in more depth unless the first read can add the concrete line.

---

## Open threads

- **Leak ↔ error-handling intertwine:** resource leaks (#4) overwhelmingly occur on error paths (#2). A combined "fail-and-clean-up" review behavior may be worth more than two separate ones — note for phase-2 granularity.
- **Distributed correctness spans clusters:** #3's distributed facet overlaps #20 (transactions/data safety) and #16 (timeouts, failure observability). Single-owner question (see map-gaps G1).
- **Tool-covered vs. judgment-only:** #1 logic and #2/#4 leak checks are heavily covered by the *recommended* linter sets — here the skill should **triage tool output**, not re-implement it. The unique LLM value in this cluster is *intent-matching* (#1) and the semantic "is this the right failure behavior?" (#2) that no linter judges (map-gaps G5).
- **Money/units double-booked** with #23 (already cross-linked): value-correctness lives here (#4), formatting lives in #23.
- **Determinism** (#1) cross-links #25 (LLM nondeterminism) and #17 (flaky tests) — a shared "is this reproducible?" heuristic could serve all three.
- **Thin tooling for time/float/money semantics** beyond `Lint/FloatComparison` and the falsehoods checklist → this sub-area is heuristic-led, a good early skill target.
