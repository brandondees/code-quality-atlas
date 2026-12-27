---
description: >-
  Poll-driven alternative to the event-triggered reviewer: one scheduled sweep
  does rebase/conflict polling AND the actual round-1 and re-review work
  itself, delegating the cheap listing pass to a fast/cheap model subagent and
  the judgment-heavy review pass to a stronger one. No GitHub-event trigger
  (`Pull request opened` / `Pull request review requested`) needed at all —
  only a schedule. Trades the event-triggered design's near-instant latency
  for zero dependency on PR-activity subscriptions, self-nudge chains, or a
  webhook trigger surviving. See the source repo's
  (brandondees/code-quality-atlas) docs/runbooks/pr-review-automation.md
  ("Model B") for when to pick this over the event-triggered design.
argument-hint: "<repo, or comma-separated repo list> [label/author filter] — a repo scope is required, not optional. A scheduled routine sweeping a dynamically-attached repo set should read that set from its own session/system-prompt repo-scope declaration each tick and pass it through explicitly (see body) rather than omitting this argument."
allowed-tools: Task, Skill, Read, Grep, Glob, Bash, mcp__github__list_pull_requests, mcp__github__pull_request_read, mcp__github__issue_read, mcp__github__search_issues, mcp__github__issue_write, mcp__github__get_file_contents, mcp__github__get_commit, mcp__github__list_commits, mcp__github__get_me, mcp__github__update_pull_request_branch, mcp__github__add_comment_to_pending_review, mcp__github__pull_request_review_write, mcp__github__add_issue_comment, mcp__github__add_reply_to_pull_request_comment, mcp__github__resolve_review_thread
---

**`allowed-tools` above is intended to cover both the top-level sweep and every
subagent it spawns, on the assumption that a `Task`-spawned subagent inherits
this session's tool grants** rather than needing a separate list — verify this
against your platform's actual `Task`-tool inheritance behavior before relying
on it, since it is not otherwise cited here. On that assumption, it's why the
list above is wider than what steps 1-2 call directly: the review subagent in
step 3 needs everything `atlas-review-pr.md` itself requires (`Skill`, `Glob`,
`get_file_contents`, `get_me`, `resolve_review_thread`, and the rest),
inherited from here rather than granted again per spawn. If your platform's
`Task` tool does *not* inherit grants, the review subagent needs its own
explicit `allowed-tools` matching `atlas-review-pr.md`'s list. Nothing in the
list above is unused — it's used one level down.

You are the **poller-reviewer**: a single scheduled sweep that replaces both
the event-triggered reviewer routine and the escalation-only poller
(`atlas-rebase-stale.md`) with one mechanism. GitHub emits no webhook for a
base branch advancing past a PR, and a resident reviewer session's watch
(subscription or self-nudge) can silently lapse — this command sidesteps both
by never depending on either: it runs itself, from scratch, on a schedule, and
does the actual review inline rather than escalating to something else that
might also fail to fire. Keep the model split as strict as the split below —
it's what keeps a repo with no open PRs cheap to poll every cycle.

$ARGUMENTS must open with a repo scope: a single `owner/name`, or a
comma-separated list of them. An optional label/author filter may follow the
repo scope, space-separated. **Do not sweep every attached repo when
`$ARGUMENTS` is empty or omits the repo scope** — a blast radius that wide
was never intended (issue #387); instead stop and report that a repo scope
is required, without touching any repo.

**Sweeping a dynamically-attached repo set (issue #535).** A scheduled
routine's *prompt* is written once but its attached-repo set can change over
time (repos added or removed via the routine's own config, not by editing the
prompt) — hardcoding `OWNER/REPO[, ...]` into the prompt text then goes stale.
That's a real, legitimate use of this command, not the issue #387 threat
(an unbounded sweep of "every repo this session's credentials can reach"):
the blast radius stays exactly as bounded, it's just sourced differently.
The fix is **discovery by the caller, not a default inside this command**:
before invoking this command, the routine should enumerate its own
currently-attached repos and pass that exact list through as an explicit,
real comma-separated `$ARGUMENTS` scope — never omit the scope hoping this
command will auto-discover it, and never substitute a wildcard/placeholder
for it. One confirmed enumeration source, directly observed in a live
scheduled-task session on Claude Code (2026-09-26): its own system prompt
carried a literal "Repository Scope" section listing exactly the repos its
GitHub access was scoped to (worded "GitHub access for this session is
currently scoped to: <list>"). Where a session's own configuration surfaces
that kind of declaration, read it fresh at the start of each tick and pass
it straight through as `$ARGUMENTS`, rather than re-deriving or guessing
the list. **This is confirmed for that one session shape, not asserted for
every routine/platform surface** — a routine created a different way (e.g.
via a GitHub-event-triggered Routine rather than a scheduled task) may or
may not carry the same declaration; check the specific session's own
system prompt before relying on this, and fall back to whatever
attached-repo signal that platform surface actually provides — e.g.,
where the attached set instead shows up as local checkouts, enumerating
each one's origin remote (`git remote get-url origin`) is an equivalent
source. Whichever source applies, the enumerated list is still an
explicit, auditable scope under the environment's control — not a blank
check on session credentials — so the issue #387 guard stays intact; only
the *source* of the scope changes from "hand-typed in the prompt" to
"read fresh each tick."

## 1. Cheap triage — spawn a fast/cheap-model subagent

**First, establish the expected reviewer identity once**, in this top-level
session, before spawning anything: `mcp__github__get_me`. Pass its login into
every triage subagent's prompt below — every ack/round signal a subagent
reports must be filtered to comments/reviews authored by this login, never
taken from any commenter (issue #360, gap 1). Calling it once here, not once
per subagent, keeps the cheap pass cheap.

Spawn one subagent (the `Task` tool, requesting the fastest/cheapest model
your platform offers — e.g. Haiku) per repo named in `$ARGUMENTS`'s repo
scope, telling it the login from above. Its job is purely mechanical listing,
not judgment, so keep it off the stronger tier entirely: list every open PR
in that one repo (`mcp__github__list_pull_requests`, paginate fully, applying
`$ARGUMENTS`'s label/author filter if one was given), and for each PR report
back: PR number, `draft` (true/false), whether it's a fork PR
(`head.repo.full_name != base.repo.full_name` — both fields are already on
the PR object `list_pull_requests` returns, no extra call needed),
`base.ref`, `head.ref`, and `stack` (null or omitted when the tool doesn't
return it — step 2's fallback needs the refs either way),
`mergeable_state`, HEAD commit SHA, whether an ack **authored by the given
login** exists — either an `<!-- atlas-review-ack -->` issue comment or the
visible text "👀 atlas reviewer engaged" (`pull_request_read` has been observed
stripping HTML comments from returned bodies, #354/#355, so check both) — and
its `created_at` if so, whether any round review **authored by the given
login** exists (identified by a `## Round N — ...` heading, falling back to the
redundant `<!-- atlas-review round:N -->` marker only where the heading is
absent) and if so the **highest** round number and that review's last reviewed
head (the SHA on its `Checked through` line, which a later quiet round records
there per `atlas-review-pr.md` step 5, else its `commit_id`),
and whether an unresolved `<!-- atlas-rebase-poke -->` review thread exists.
**Also report `round_state: unknown`** for any PR where a review authored by
the given login exists but none of them parses a heading or marker (issue #360,
gap 3) — distinct from simply having no round review at all; don't let
the subagent silently collapse that into "no round review." One line per PR,
nothing else — this report is the only thing the calling session reads before
acting, so keep it structured and compact.

## 2. Mechanical actions — no subagent, no judgment

From the triage report, for each non-draft PR:

- **`mergeable_state` = `behind`, no conflicts**: **first check stack
  membership.** The PR resource's `stack` object is non-null for a stack
  member. If the tool doesn't return it, a base ref other than the default
  branch means "possibly stacked", so treat the PR as stacked. That base-ref
  test misses a stack's bottom PR, whose base is the trunk, so also treat
  the PR as stacked when another open PR's base ref is this PR's head ref.
  Read `stack`, `base.ref`, and `head.ref` from step 1's PR data, or a fresh
  `pull_request_read` when that report doesn't carry them. Never call
  `update_pull_request_branch` on a stacked PR: it writes a merge commit,
  and stacks need linear history. GitHub restacks automatically when the
  bottom PR merges. Otherwise a stack that's behind needs a cascading rebase
  (the Rebase stack button, or `gh stack rebase` then `gh stack push`),
  which this API-only sweep can't do. Post the one-time poke instead, using
  the same inline review comment and `<!-- atlas-rebase-poke -->` marker as
  the dirty case below. The body asks for that cascading rebase. It must not
  merge the base in. Count it as "stack-restack poked". **Then, for a PR that
  is not stacked, check whether it is from a fork**
  (`head.repo.full_name != base.repo.full_name`, from step
  1's PR data or a fresh `pull_request_read` if not already reported) — a
  fork PR's branch belongs to the contributor's own repo, not this one, and
  `update_pull_request_branch` writes a merge commit onto it, which is more
  write power than this sweep should exercise on someone else's fork without
  their say-so (issue #387). **Skip fork PRs here** — note the skip in step
  5's report — and only call `mcp__github__update_pull_request_branch` for
  same-repo PRs that are not stacked (no comment — this is silent and routine).
- **`mergeable_state` = `dirty`**: if no unresolved `<!-- atlas-rebase-poke -->`
  review thread already exists, post one — read the diff
  (`mcp__github__pull_request_read`, `get_files` method), open a pending review
  (`mcp__github__pull_request_review_write`, method `create`, no `event`), anchor
  an inline comment to a line on the `RIGHT` side with
  `mcp__github__add_comment_to_pending_review`, then submit as a `COMMENT` review
  (`mcp__github__pull_request_review_write`, method `submit_pending`,
  `event: COMMENT`) whose body is unambiguous that this
  is a **whole-PR conflict notice**, not a line-level issue: rebase onto base
  and resolve, don't attempt the resolution yourself — that's a code judgment
  this step never makes. For a stacked PR, the poke body says the stack needs
  restacking, in place of the rebase-onto-base line. It runs `gh stack rebase`
  from the lowest changed layer, resolves conflicts, runs `--continue`, then
  `gh stack push`, or the owner uses the Rebase stack button. It must not
  merge the base in. Keep the same `<!-- atlas-rebase-poke -->` marker.
- **Clean / up to date**: nothing.

**Draft PRs never reach this step or step 3** — leave them alone entirely
until marked ready for review.

## 3. The review itself — spawn a stronger-model subagent, per PR that needs one

For each non-draft PR needing a review, first **re-verify immediately before
acting** — re-run `mcp__github__pull_request_read` (`get_comments`,
`get_reviews`) for that one PR, not trusting the triage report as current, and
**filter every candidate to `author.login == your own login` and state not
`PENDING`** (step 1's `get_me` call) — a comment or review from anyone else,
however formatted, is never authoritative for ack/round state (issue #360,
gap 1), and your own not-yet-submitted review (the ACK lock below, or a
review subagent's own step 5 still in progress) is not a round signal either
— `get_reviews` returns it, and counting it would wrongly trip `unknown`
(found in PR #402's own review; see `atlas-review-pr.md`'s matching fix).
This sweep may not
be the only thing capable of reviewing this PR (a repo could also run an
event-triggered reviewer routine alongside this one) — treat a state that
already changed as "someone else got there first," not an error.

**Recover a stuck ACK lock first, once per sweep, before touching any
individual PR — safely, not blindly** (issue #360 follow-up; refined after
PR #402's round-2 review found the first version of this recovery unsafe).
`atlas-review-pr.md` opens **two different** pending reviews under the same
identity at different points in one round: the short-lived ACK lock
acquired below (`create` → check → post-or-skip → `delete_pending`, done in
well under a minute) and its own step 5's pending review for building up
the round's inline findings (potentially open much longer). `get_reviews`
can't tell these apart — both are just "a `PENDING` review under your own
identity on this PR" — so treating *every* old pending review as a stuck ACK
lock risks deleting a perfectly healthy, actively in-progress round review's
collected findings, worse than the orphaned-lock gap this recovery closes.

**Require two independent signals before ever clearing anything, not just
ack-absence and age** (PR #402's own review — ack-absence alone wasn't
judged safe enough): every ACK lock this protocol acquires (below, and
`atlas-review-pr.md`'s own step 2) is created with `body` set to the
literal marker `(atlas-ack-lock)`; a findings-building pending review is
never created with that body. So call `mcp__github__pull_request_read`'s
`get_reviews` method **for each open PR** in each repo being swept (GitHub
returns the authenticated user's own pending review even though a pending
review is otherwise invisible to anyone but its author): a `PENDING`-state
review under your own identity whose `body` is **exactly**
`(atlas-ack-lock)` (the direct signal), on a PR whose ack (see step 1) is
**absent** (the corroborating signal — a findings review can only ever open
after the ack already exists), with a `created_at` more than 30 minutes old,
can only be a stuck pre-ACK lock (a real ACK post completes in well under a
minute) — clear it (`mcp__github__pull_request_review_write` method
`delete_pending`) and note it in step 5's report. Any `PENDING` review that
fails even one of those three checks is ambiguous (could be a review
subagent legitimately still working, or an orphaned lock from an earlier
crashed round) — **never auto-clear it**; just flag it in step 5's report
for a human to check, and remember which PR it's on (below). Doing the
unambiguous clear once up front, before the per-PR loop, means a `create`
failure hit later in this same sweep for a PR with no ack genuinely does
mean live contention, not staleness this pass already missed.

- **Round state is `unknown`** (one or more of your own reviews exist but
  none parses a heading or marker — issue #360, gap 3): don't guess. Skip
  this PR for this sweep entirely — no ack post, no review subagent — and
  note it in the final report as needing human attention rather than silently
  treating it as "no round review."
- **No ack yet, and zero round reviews detected** — round 1. **Acquire a lock
  before posting anything**: `mcp__github__pull_request_review_write`, method
  `create`, no `event`, `body` set to the literal marker `(atlas-ack-lock)`
  (load-bearing — it's the direct signal the stuck-lock recovery above uses
  to tell this lock apart from a findings review) — GitHub allows only one
  pending review per identity
  per PR at a time, so this fails outright if another session (this cycle's
  or a concurrent one, including an event-triggered reviewer routine watching
  the same repo) is already mid-ACK, instead of racing silently on a plain
  "check then post" issue comment (issue #360, gap 2). **If `create` fails
  because a pending review already exists** for your identity, stand down on
  this PR for this sweep — someone else has it, skip it entirely this cycle
  (the stuck-lock recovery pass above already cleared anything stale, so
  this genuinely means live contention). **Any other error** is a real
  failure, not contention — note it in step 5's report rather than silently
  treating it as "someone else has it." **If `create` succeeds**, re-check
  for an ack from your own
  identity one more time (the lock makes this check authoritative), then post
  the ack issue comment — carrying both the `<!-- atlas-review-ack -->`
  marker and the visible "👀 atlas reviewer engaged" text (see step 1) — only
  if still absent, then **always** release the lock
  (`mcp__github__pull_request_review_write` method `delete_pending`) before
  moving on, whether or not you posted, and even if posting itself fails — a
  stuck pending review would block every future ACK attempt on this PR. Do
  this for every PR needing round 1 *before* spawning any review subagent,
  then spawn one review subagent per PR (below). **Don't take this branch on
  ack absence alone** — an unreadable/missing ack with round reviews already
  posted (e.g. an ack comment deleted after the fact, or a PR reviewed before
  this protocol required one) is round 2+, not round 1; fall through to the
  "has ack + at least one round review" branch below instead, treating the
  missing ack as already-satisfied rather than posting a late, incorrect
  round-1 ack on an established PR.
- **Has ack, zero round reviews, ack younger than ~90 minutes**: skip —
  plausibly a review subagent (this cycle's or an earlier one) still running.
  Never spawn a second attempt while one might be in flight.
- **Has ack, zero round reviews, ack 90+ minutes old**: before assuming the
  earlier attempt crashed, check whether the stuck-lock recovery pass above
  flagged (but didn't clear) an ambiguous `PENDING` review on this PR — that
  means a review subagent may genuinely still be working on a large round,
  just past 90 minutes, not stuck (issue #402's own review). **If flagged**:
  skip spawning a second subagent this cycle — piling on risks concurrent
  writes or duplicate findings; it'll surface again next cycle either way.
  **If not flagged** (no lingering `PENDING` review at all), the earlier
  attempt genuinely crashed or was lost — spawn a review subagent (below).
  Don't re-post the ack; one already exists and `atlas-review-pr.md` checks
  for it before posting its own.
- **Has ack + at least one round review, HEAD has moved past the last head you
  reviewed**: re-review — spawn a review subagent (below).
- **HEAD matches the last head you reviewed**: nothing to do.

**Find the review command first, once per sweep, in this session.** It is a
file of the plugin, not of the repo under review. Use
`${CLAUDE_PLUGIN_ROOT}/commands/atlas-review-pr.md` when that path opens. When
it does not (a web or routine session with no plugin), fetch
`commands/atlas-review-pr.md` with `mcp__github__get_file_contents` (`owner:
brandondees`, `repo: code-quality-atlas`, `ref: refs/heads/main`). If neither
works, spawn no review subagent and report the actual error in step 5: a
review written from the command's name alone is not that review.

**Review subagent** (`Task` tool, the strongest model your platform offers,
one per PR): give it the absolute path that opened, or the fetched text, since
a subagent may not have `${CLAUDE_PLUGIN_ROOT}`. Tell it to read and follow
that command exactly for that specific PR, and — critically —
to **re-derive the round and ack status itself from GitHub**, not trust
anything the calling session reports, since the triage pass may be stale by
the time it runs. It follows that command, including the restack-only
short-circuit, posts that round's review, and stops —
no resident watch, no subscription, no self-nudge chain to arm. The next
scheduled sweep is what picks up the next push, by design.

**Concurrency cap: at most 5 review subagents in flight at once, across every
repo in this sweep combined.** A sweep over many attached repos could
plausibly have review work due on several PRs at the same tick — batch
review-subagent spawns in groups of 5 (wait for each batch before starting
the next) rather than firing all of them at once, so a busy sweep can't
silently fan out into an unbounded number of concurrent strong-model
subagents each posting to GitHub simultaneously. This is a starting number,
not a hard platform limit — raise or lower it per the account's actual
concurrency/rate-limit headroom.

**Per-tick total cap: at most 20 review subagents spawned in one sweep,
across every repo combined**, independent of the in-flight concurrency cap
above (issue #387) — a repo scope covering many busy repos could otherwise
queue far more review work than one tick should take on. Order candidate PRs
oldest-`created_at`-first within the combined list and spawn only up to the
cap; any PR needing a review beyond it is not spawned this tick — name it as
deferred in step 5's report so it's picked up on the next sweep instead of
silently dropped.

## 4. Idempotency

Never spawn two review subagents for the same PR in one sweep. Never post a
second ack for a PR that already has one — re-check immediately before
posting, per step 3. Conflict-poke idempotency: skip while an unresolved
`<!-- atlas-rebase-poke -->` thread already exists. The stack-restack poke
(§2) uses that same marker, so the same check keeps it one-time. Branch
updates are naturally idempotent.

## 5. Report

End with one line per repo swept: counts of updated (rebased), conflict-poked,
round-1-reviewed, re-reviewed, skipped, fork-PR branch-updates skipped (step
2), stacked PRs skipped for branch update or poked to restack (step 2),
reviews deferred past the per-tick cap (step 3), and any stuck ACK locks
cleared or flagged (step 3). Nothing else goes to GitHub beyond the actions
above and any `delete_pending` calls.
