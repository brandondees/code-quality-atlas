---
type: "Decision"
cluster: "decisions-and-tracking"
universe: live
status: verified
entity: "docs/open-questions.md and docs/decisions/"
---

# Decision

A tracked design question and its resolution state, in
`docs/open-questions.md` — and, for decisions from 2026-12-04, in one file
per decision under `docs/decisions/`.

## Why this shape

D3 (map first) and D6 (docs are the source of truth) together mean a design
call needs one durable, citable home — not scattered across PR
descriptions or session memory. `docs/open-questions.md` is that home,
distinguishing a *settled* call from a still-*open* one so a session can
tell which is which without re-deriving it. The per-decision files under
`docs/decisions/` extend that home without splitting it: every decision
that lands from 2026-12-04 on is still one `DN` entry in the same bullet
shape and the same append-only rule, just in its own file — added because
the single shared list made parallel PRs collide on both the next number
and the append point at the list's end.

## Shape

Both marker forms below are `Decision` instances, as defined by
`_meta/schema.md`'s Naming rule:

- **`DN` — a bullet under `## Decisions made`**
  (`docs/open-questions.md::## Decisions made` onward, e.g.
  `- **D1 — Project framing.** ... *(2026-06-08)*`). Already resolved when
  written; carries a date and often a build-completion note added later
  (`✅ built ...`). This list stays as written for the entries it holds
  (`D1` through the 2026-12 cutover); their updates still append in place.
- **`DN` fragment — one file per decision under `docs/decisions/`**
  (`docs/decisions/d<PR>.md`, from 2026-12-04): the file opens with a
  `# DN — title` line and carries the entry in the same bullet shape as
  the `DN` bullets in `docs/open-questions.md`; its number is the pull
  request that lands it, unique by construction (a branch reopened under a
  new PR keeps the number of the PR that first proposed it -- see the
  Decisions preamble). A `DN` and `QN` about the
  same question cross-reference each other by number exactly as before.
- **`QN` — a `### QN — Title` header under `## Open questions`**
  (`docs/open-questions.md::## Open questions` onward). May be marked
  `→ RESOLVED` or `→ PARTIALLY RESOLVED` (with a pointer to the `DN` that
  closed it, e.g. Q16 → D14) or left genuinely open — the live roster is
  `docs/open-questions.md`'s own "Genuinely still open (undecided)" list
  (`docs/open-questions.md::Genuinely still open (undecided)`), not this
  card.
- A `DN` and a `QN` about the same question cross-reference each other by
  number; they are not duplicates — `QN` is the question and its resolution
  narrative, `DN` is the settled-decision ledger entry.

## Connected to

- **owns:** —
- **owned-by:** —
- **joins:** `Category` (a decision can promote a `Gap` into one, e.g. D14);
  `PlanDoc` (a decision's "build deferred" note often points at one);
  `EvalScenario` (Q21's per-lens entries record a hardened suite's
  rationale)
- **looks-like-but-is-not:** `Gap` — a `Decision` is a question the project
  has taken (or is tracking toward) a stance on; a `Gap` is a structural
  taxonomy hole that hasn't been framed as a decision yet

## If you change this

- **Hits:** any doc, plan, or session-log entry that cites this `DN`/`QN`
  by number as settled context
- **Does not hit:** unrelated decisions/questions in the same file — each
  is independently addressable by its own number

## Surfaces

| Surface | Role |
|---|---|
| Root `CLAUDE.md`/`AGENTS.md` orientation | points new sessions here first |
| `docs/session-log.md` | narrates *how* a decision got made, dated |
| `docs/map-gaps.md` | a `Gap` entry often resolves by becoming a `Decision` |
| `docs/decisions/` | one file per decision from 2026-12-04, named by its landing PR (the first proposing PR's when a closed branch is reopened) |

## See

- Source: `docs/open-questions.md`; `docs/decisions/`
- Verified 2026-12-04 — added the `docs/decisions/` fragment form (one
  file per decision, its number the landing PR's, or the first
  proposing PR's when a closed branch is reopened -- see the Decisions
  preamble); the legacy list is
  unchanged and keeps the append-only rule
- Verified 2026-09-14 (#503) — migrated the three `docs/open-questions.md`
  line citations above to `::` heading/phrase anchors, immune to the same
  class of drift the prior re-pin below was already fixing a second time
- Verified 2026-09-14 @ `1e1079b` — re-pinned the `QN` section citations,
  drifted since `docs/open-questions.md` grew above them
- Verified 2026-08-15 @ `ff7c642`
