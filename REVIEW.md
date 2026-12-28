# REVIEW.md — convergence policy for the atlas PR reviewer

Copy this file to the **root of the repo you want reviewed**. The
`/atlas-review-pr` command reads it to decide how aggressive each review round
should be, and when to stop. Without it, the command falls back to these same
defaults. The repo's own copy always wins, so tune the numbers per project.

**Which copy governs a review: the one on the PR's base ref.** The reviewer
reads this file (and `.code-quality-atlas/preferences.md`) from the base branch,
never from the PR head — a PR that edits this policy is reviewed under the
policy already merged, and the edit takes effect for the next PR. Otherwise a
PR could raise its own floor, lower its own cap, or suppress its own findings
before anyone had reviewed the change that did so.

The point of this policy is convergence: the reviewer and the build (auto-fix)
session react to each other, and a `synchronize`-triggered reviewer re-runs on
every push. The brakes that keep that mutual reaction from ping-ponging forever
are: a severity floor that rises once and then **plateaus at Major** (so later
rounds are low-noise but still catch real problems), a rule that **only
genuinely-new findings earn a comment** (quiet pushes stay quiet), a restack
whose layer diff is unchanged posts one line and does not count toward the cap,
and a hard round cap as a backstop.

## Reviewer ACK (start-of-review notice)

On the **first round** for a PR, before running any lenses, post one short issue
comment carrying **both** the invisible marker `<!-- atlas-review-ack -->` **and**
the literal visible phrase "👀 atlas reviewer engaged — running lenses, hold for
findings" — the visible phrase is the primary, required detection signal (not
just illustrative wording), since `pull_request_read` has been observed
stripping HTML comments from returned bodies entirely (#354/#355), and ACK
detection must be able to find an existing ACK from the visible text alone.
This is an acknowledgment, not a finding: it
lets the author (or their auto-fix session) know immediately that a reviewer is
attached and worth waiting for, since the lens run itself takes a while. Post it
**once per PR** (round 1 only); later rounds don't repeat it — the author already
knows the reviewer is live. Keep it to one line; never attach findings to the ACK.

## Severity floor per round

Everything below applies to the default **review** depth mode — the one
`/atlas-review-pr` runs unless the request asks for a different depth. See
[Depth modes](#depth-modes) for **triage** and **comprehensive**, which use a
fixed floor instead of the round-based escalation described here.

Each round, drop every finding below the floor. The floor rises once after the
first pass, then holds at **Major** — high enough to stay quiet on polish, low
enough that any real problem (including one introduced by a fix) still gets
surfaced no matter how many rounds in.

| Round | Post findings of severity… | Rationale |
|---|---|---|
| 1 | Nit and above (everything) | First pass — say it all once. |
| 2+ | Major and above (Minor and above on lines a fix push added — below) | Nits and minors were the reviewer's one chance; from here on interrupt only for substance — but **keep** interrupting for it, since a Major-only stream is already low-noise. |

**Lines a fix push added are reviewed like round 1, at Minor.** In round 2+,
a finding anchored on a line that was added or changed since the head the
previous round reviewed posts at **Minor and above**, not Major: that code has
had no first pass, and defects introduced by a fix are the ones a Major-only
round lets through. Nits on those lines stay in the advisory list. Lines the
previous round already reviewed keep the Major floor. Each push that adds code
gets a round of its own; when several pushes landed since the last round, the
new-lines rule covers every commit since the last reviewed head, not only the
newest one.

## Depth modes

The reviewer picks a depth mode from the request (see
`code-quality-atlas:choosing-review-lenses`'s Depth modes table for the exact
trigger phrases) and applies that mode's floor **instead of** the round-based
table above:

| Mode | Floor | Escalates by round? |
|---|---|---|
| **triage** | Major, every round | No — pinned at Major from round 1 |
| **review** (default) | round-based (table above) | Yes — Nit at round 1, Major at round 2+ (Minor on fix-push lines) |
| **comprehensive** | Nit, every round | No — pinned at Nit so long-tail findings never get trimmed |

Triage and comprehensive still use the rest of this policy unchanged —
only-new-findings, the round cap, and approve-on-clean all still apply; just
the floor itself is fixed instead of escalating.

Earlier versions of this policy climbed to **Blocker-only** at round 3+. That
suppressed real Major regressions (e.g. a bug introduced by a late fix) just
because the PR had taken a few rounds. The floor now **plateaus at Major**: once
the noise is gone, there's little cost to surfacing each further Major and real
downside to hiding it. Convergence comes instead from the *only-new-findings*
rule below, not from raising the floor out of reach.

Dropping a finding *below the floor* means it is not posted as an **inline review
comment** — those are the actionable items that drive the fix loop. It does **not**
mean the finding disappears: below-floor findings are still reported as a short
**non-blocking advisory list** in the review summary (see
[Non-blocking findings](#non-blocking-findings-advisory)) — the way Copilot and
CodeRabbit surface non-blocking notes — so the author can dig deeper and tidy up
without re-opening the convergence loop.

## Only new findings earn a comment (quiet on no news)

A push earns inline comments only for findings **new this round** — at or above
the floor and not already raised in a still-standing thread from an earlier round.
Re-posting a finding an open thread already records is noise; the original thread
is the record.

When a round surfaces **no new at/above-floor findings**, do not post a fresh
review summary on every push:

- **First time the PR comes clean** (nothing new at/above the floor): post one
  concise terminal note — an `APPROVE` (see
  [Approve-on-clean](#approve-on-clean-the-terminal-state)) carrying the round
  state (a visible `## Round N — ...` heading is the primary signal, dual-encoded
  with the redundant `<!-- atlas-review round:N -->` marker plus this round's
  layer-diff fingerprint (`<!-- atlas-review round:N layer-diff:<sha256> -->`) — see
  `commands/atlas-review-pr.md` step 5 for the full heading-first/marker-fallback
  derivation rule, #354/#355) and, if any exist, the advisory list.
- **Subsequent quiet pushes** (still nothing new at/above the floor): stay
  silent. Resolve **your own** threads — ones whose first comment you posted,
  never a human reviewer's, another bot's, or the PR author's (issue #362) —
  that the new push addressed, but post **no** new summary — there is no news.
  Don't re-emit `APPROVE`, and don't re-dump the advisory list verbatim each
  push. Record the head you checked by editing your last round review's body
  (`commands/atlas-review-pr.md` step 5), so no other session reviews it again.
- **A restack-only head change** (the layer diff is unchanged;
  `commands/atlas-review-pr.md` step 2) is not this silence. Post that step's
  one-line restack summary, carry the previous verdict and its non-blocking
  list forward verbatim, run no lenses, and do not count the round toward
  the cap below.
- **A push that does bring new at/above-floor findings** re-opens the loop: post
  those inline as usual. Speak again after a quiet spell only when there's
  genuinely something new.

Keep every comment proportional to what changed since your last round. In a round
with no new findings, a single concise line — or silence — beats restating the
standing list.

## Non-blocking findings (advisory)

Findings below the current round's floor are reported as an advisory list in the
**review summary body only** — never as inline threads, and never `resolve`d or
re-raised thread-to-thread. They are informational: the build / auto-fix session
**may** optionally address them but is not required to; they do **not** block, do
**not** count as actionable for convergence, and do **not** on their own earn a new
round. Keep each to one line — *severity · location · one-clause description*. To stay
concise, include the list **only in a summary you're already posting** — the first
approve, the cap notice, a restack-only summary, or a round you're posting because of new at/above-floor
findings — and within those, refresh it when it has changed rather than re-dumping
an unchanged list. **Refresh vs. carry is decided by whether the lenses ran this
round:** when they ran (the first approve, or a new-findings round), recompute the
below-floor set and post the refreshed list; when they did **not** run (the cap
notice — see [Round cap](#round-cap) — or a restack-only summary), you cannot
recompute it, so carry the last lens-running round's advisory list forward
**verbatim**. A changed advisory list is
**never on its own** a reason to post on an otherwise-quiet push.
This keeps the actionable surface (inline, at/above floor — "what must change")
cleanly separate from the advisory surface (summary, below floor — "what could be
tidied").

## Round cap

- **Hard cap: 10 rounds** that ran lenses. A restack-only summary does not
  count. Beyond the cap, post no new inline comments and run no new
  round — but the cap note is **not silent**: post a one-line "cap reached" notice
  that also re-surfaces the **outstanding non-blocking findings** (carry forward the
  advisory list from the last round's summary), so the human taking over sees
  exactly what is left below the floor. A PR still churning after ten review rounds
  needs a human, not another machine round.
- The cap is a backstop, not the usual exit — most PRs settle earlier via
  approve-on-clean, and the quiet-on-no-news rule means the extra headroom costs
  nothing on rounds where there's nothing new to say. Ten gives a Major-only stream
  room to keep surfacing genuine regressions across a long-lived PR; lower it if
  your PRs are short, raise it if they run long.

## Approve-on-clean (the terminal state)

- When a round produces **no new findings at or above its floor**, submit a single
  `APPROVE` review saying so — and if any below-floor findings exist, include them
  as the non-blocking advisory list so they stay visible for optional polish. The
  build session then sees no actionable (inline) comments and quiesces — that is how
  the loop ends, not by running out of rounds.
- Approving does **not** end the watch. A later push that introduces a new
  at/above-floor finding re-opens the loop (post it inline); a later push with
  nothing new stays quiet per
  [Only new findings earn a comment](#only-new-findings-earn-a-comment-quiet-on-no-news).
  Don't re-emit `APPROVE` on every subsequent quiet push.

## GitHub review state vs. severity

The severity floor (above) decides what gets **posted**; it is not what decides
GitHub's blocking `REQUEST_CHANGES` review state. Those are different levers:

- **Only a new Blocker** uses `REQUEST_CHANGES` — the GitHub state that hard-blocks
  merge until a human explicitly dismisses it. Reserve that friction for what
  actually needs it.
- **A new Major, Minor, or Nit finding still posts as an inline comment** exactly
  per the floor rules above — nothing here changes what gets raised — but the
  review's top-level state is `COMMENT`, not `REQUEST_CHANGES`. Merge discretion
  on anything short of a Blocker stays with the human or the PR's author, not a
  GitHub merge gate someone then has to go find and dismiss by hand.
- **No new findings at or above the floor** → `APPROVE`, unchanged (see above).

This is a deliberate choice, not an oversight: an earlier version of this policy
let any at-or-above-floor finding — any Major, once the floor rose past round
one — trigger `REQUEST_CHANGES`. In practice that GitHub state doesn't self-clear —
if the reviewer's own watch lapses (see the `pr-review-automation.md` runbook's
self-nudge/poller discussion) after the finding is fixed, the block just sits
there until someone opens the GitHub UI and dismisses it with a reason, even
though the PR itself is fine. Scoping the hard block to genuine Blockers keeps
the signal meaningful (a `REQUEST_CHANGES` from this reviewer now *always* means
"do not merge, correctness/security/data-loss risk") without holding an
otherwise-mergeable PR hostage over a Major that's someone's call to fix now or
later. A repo that wants Majors to hold the review can opt in with
`unresolved_findings: block` (see
[Unresolved findings at merge](#unresolved-findings-at-merge)); that is the one
override of this rule.

## Unresolved findings at merge

A finding at or above the threshold below that is **still open** when the
reviewer stands down, or when the PR merges, must not disappear with the PR
(issue #526). "Still open" means the reviewer's own thread for it is unresolved
and no later push addressed it (see *Reply, don't re-litigate* in
`commands/atlas-review-pr.md`). A finding counts as closed when it is fixed,
when a human resolves its thread, or when a reply on its thread links a tracked
issue for it.

Set the behavior with the two lines below. Like the rest of this file, the copy
on the PR's **base ref** governs, so a PR cannot loosen its own setting.

```text
unresolved_findings: note        # note | require-followup | file-followup | block
unresolved_threshold: Major      # Blocker | Major | Minor
```

| Setting | What the reviewer does with a still-open finding at/above the threshold |
|---|---|
| `note` *(default, advisory)* | Every summary it posts carries a **Still open** list naming each one (location, severity, lens, link to its thread). If it sees the PR merge with any still open, it posts one final comment naming them. Never blocks, never files anything. |
| `require-followup` | As `note`, and the summary asks for a tracked issue per open finding, linked from a reply on its thread. Until each is fixed or linked, the approve-on-clean summary reads `## Round N — approve pending follow-up` instead of a plain clean approval. The review state stays `APPROVE`/`COMMENT`; nothing blocks. |
| `file-followup` | As `note`, and when it stands down (approve-on-clean, the round-cap notice, or an observed merge) with findings still open, it files **one** follow-up issue listing them all, links it from the summary and from each finding's thread, and marks the issue body `<!-- atlas-followup pr:<number> -->`. Before filing, it searches for that marker and updates the existing issue instead of opening a second one. It only counts issues opened by its own account, so a planted marker can't redirect it. After filing, and again on every later round and stand-down, it searches again: if a concurrent session also filed one, it keeps the oldest, closes the rest as duplicates, and moves their links to the survivor. Two sessions racing can briefly leave two issues, but the next run collapses them to exactly one. |
| `block` | An open finding at/above the threshold holds the review at `REQUEST_CHANGES` (or its own-PR `COMMENT` substitute) until it is closed, instead of the Blocker-only rule in *GitHub review state vs. severity*. This only prevents a merge where branch protection requires an approving review; without that, it is a strong signal, not a gate. On a PR authored by the same account the reviewer runs as, GitHub does not allow `REQUEST_CHANGES` at all, so the review posts as `COMMENT` and `block` gates nothing beyond what `note` does. For a real gate there, run the reviewer under a separate account. |

Any value other than these four is treated as `note`, and the next summary says
so under coverage. An `unresolved_threshold` lower than the current round's
floor still only tracks findings that were actually posted, so a finding the
floor dropped to the advisory list is never "still open".

Filing issues (`file-followup`) needs write access to the repo's issues; if the
reviewing session doesn't have it, the reviewer says so and falls back to
`note` for that round rather than skipping silently.

## Per-review ceiling

Every setting line that the reviewer service reads from this file is listed,
with its values, its default and when a change takes effect, in
<https://github.com/brandondees/code-quality-atlas/blob/main/docs/review-md-settings.md>.
The sections below explain the ones most repos need.

Beside the prose policy, this file carries one machine setting the reviewer
service parses: a `review_ceiling_usd:` line sets the repo's per-review
dollar ceiling for the agentic review, overriding the deployment's `$10`
default in either direction, up to the operator's max per review
(`ATLAS_REPO_CEILING_MAX_USD`). Like everything else here, the line is read
from the **merge base** — the tree a pull request branched from, not the
base-ref tip and never the PR head — so a PR cannot raise its own ceiling,
and a change to the line takes effect for pull requests branched after it.

A setting that stands commented out inside a code fence in this file is an
example, and is off. To turn it on, copy its line below the block, without the
`#` and the space at its start, and set your own value. Leave no setting inside
a fence: the admission settings (see *When the reviewer service runs*) are
ignored there, so that an example cannot change who may ask for a review.

A repo copying this file should set its own value on a `review_ceiling_usd:`
line, or carry none and take the deployment's default; the value in
code-quality-atlas's own copy of this file is that repo's own setting, not
a recommended default for copies.

The review's wall time has the same kind of line: `review_wall_seconds:`
followed by a whole number of seconds sets how long one review may run,
in place of the wall the service derives from the lens count and the
diff's size. It is read from the same merge base. The service holds the
value between one lens's wall and an upper bound, and the review's draft
says so when it moved the value. The upper bound is the higher of the
operator's longest wall (`ATLAS_REVIEW_WALL_MAX_S`) and the wall the
review would have had without the line.

The grounding pass, which runs the repo's declared CI commands before the
lenses, has a time budget of 10 minutes by default. A line starting
`review_grounding_budget_seconds:` followed by a whole number of seconds
from 1 to 3600 sets it for this repo; a command the remaining budget
cannot fit at its full per-command allowance is named in the review, not
run. It is read from the same merge base, so a pull request cannot raise
its own budget.

The model a review runs on is chosen by tier, and a repo names a tier,
never a model. The operator sets up to three: fast, standard and strong.
A line starting `review_model_tier:` followed by one of those three
names sets the tier this repo's reviews run on. A line starting
`review_strong_paths:` followed by comma-separated path patterns names
the sensitive paths: a change that touches a matching path runs on the
strong tier whatever the first line says. A line starting
`review_fast_paths:` followed by comma-separated path patterns names
the low-risk paths: a change whose every changed file matches one runs
on the fast tier whatever the first line says, unless it also touches a
sensitive path. A renamed or copied file is judged by both its old and
its new path. All three are read from the same merge base, so a pull
request cannot change these lines for its own review. An installation's
tier floor, set on the settings page, still holds over a low-risk change.
When the operator has set no model for the tier asked for, the review
runs on the standard model and its draft says so.

A path pattern in a `review_*` line of this file is matched against the
whole path from the repo root. Write a directory as `src/payments/**`: `src/payments`,
`src/payments/` and `/src/payments/**` match no file. Only `*` and `?` are
wildcards, so `app/[slug]/**` names that folder as it is written, and
`*.[ch]` is not a pattern for two endings. The review's draft names, by its
position in the line, an entry that can match no file. The audit's
`audit_paths_exclude:` line is different: it takes Python regular
expressions, such as `^src/generated/`.

A line starting `review_mode:` followed by `quick` or `deep` sets how
deep this repo's reviews go. `deep` runs the review on the strong tier at
least, and a line starting `review_deep_paths:` followed by
comma-separated path patterns makes a change that touches a matching path
run `deep` whatever the first line says. A mode is only a request: the
operator's maximum and the installation's own cap clip it, nothing lowers
it, and the review's notes name the mode that ran and any cap that held
it back. Both lines are read from the same merge base.

A line starting `review_sibling_search:` followed by `on` or `off` sets
whether this repo's reviews search the tree for the same defect shape at
other sites and report each hit as a finding of its own (D1308). It is off
when absent, and a review that runs in the `deep` mode turns it on unless
the line says `off`. Read from the same merge base.

A line starting `review_suggestions:` followed by `on` or `off` sets
whether lenses may attach a one-click fix to a finding (D1328). A fix is
posted as a GitHub suggestion block only when it replaces exactly the
lines the finding is posted on, is at most 10 lines, differs from them, and
(for Python) still parses; otherwise the finding's written fix stands
alone. It is off when absent. Read from the same merge base.

A line starting `review_merge_verdict:` followed by `on` or `off` sets
whether this repo's reviews publish a merge verdict as the `atlas/verdict`
commit status (D1326). It is off when absent. `clean` (status `success`)
needs: every check run at the reviewed head passed, the head is not behind
the base, the author and every commit author are person accounts, no
workflow, build, lock, data or review-policy file is touched and the risk
level is not elevated, and the change is within the size cap. A line
starting `review_merge_verdict_max_lines:` followed by a whole number from
1 to 10000 sets that cap; it is 100 when absent. Anything that cannot be
read counts as failed, and the model can only turn `clean` into
`needs_review` (status `pending`) or `changes_requested` (status `failure`),
never clear a failed check. Two limits matter if you require this status in
branch protection. It is computed once, when the review runs: if CI is
still running then, or the head is behind the base, it stays `pending`
until a new push or an `/atlas review` rerun, and a `success` does not
change if CI is re-run and fails, or the base moves, afterwards, so
require CI and up-to-date branches in branch protection too. And it reads
check runs only: a CI system that reports through commit statuses is not
seen. Both lines are read from the same merge base.

A line starting `review_dependency_advisories:` followed by `on` or `off`
sets whether this repo's reviews look up known advisories for the package
versions a change pins (D1321). The lookup sends those package names and
versions, and nothing else from the repo, to the public OSV database
(api.osv.dev), so a repo with private package names can set it `off`. It
is on when absent. Read from the same merge base.

A line starting `review_issue_requirements:` followed by `optional`,
`required` or `off` sets how this repo's reviews treat a change that misses
a requirement of the issue its pull request closes. When the pull request
body closes an issue with a closing keyword, the reviews check each of the
issue's requirements, as its comments last left them, against the code.
`optional`, the default when absent, reports what is missing without letting
it set the verdict: a closed issue may be only partly in scope, out of date,
or finished by later pull requests. `required` lets those findings set the
verdict like any other. `off` does not run the check. Read from the same
merge base.

```text
# review_strong_paths: src/payments/**, migrations/**   # example — to turn this on, copy this line below the block, without the leading `# `, and name your sensitive paths; or delete to leave the tier to the first line
```

review_ceiling_usd: 25   # this repo's own setting; not a default for copies
review_merge_verdict: on   # this repo's own setting; not a default for copies
review_suggestions: on   # this repo's own setting; not a default for copies
audit_paths_exclude: ^\.claude/skills/(?!icm-architect/), ^collapsed/   # this repo's own setting: mirrors of skills/, reviewed at their sources

## When the reviewer service runs (the service's admission settings)

The webhook service also reads this file when it decides whether a
delivery is reviewed at all, from the **default branch** — not the merge
base: admission decides whether anything runs, so it is read from the
branch that changes only through reviewed merges, the same source the
setup spec below uses. A `review_skip_events:` line names the deliveries
to skip — a comma-separated list of `opened`, `synchronize`,
`ready_for_review` and `edited` (the retarget). It is a
**coverage-reducing opt-out**, and the repo owner is the one opting out:
a skipped event's deliveries produce no review, so the coverage that
event alone would have provided is lost and can land unreviewed, and
skipping all four means the repository is never reviewed automatically.
Every skip is recorded with its reason in the service's telemetry, so
the decision's effect stays visible rather than silent.

code-quality-atlas's own copy sets all four, deliberately (D105): the
service has not yet earned the automatic reviews, so they are off and the
repository is reviewed **on request** — the repository owner's
`/atlas review` comment queues the usual review of the pull request's
current head, and that comment trigger does not go through this
narrowing, because it is the request itself rather than an event to
skip. Remove the line, or narrow it to the events the service should
cover again, when the service is reliable enough to review
automatically. The line is pinned by this repo's own tests, not frozen:
the template-sync test keeps the root copy and the template in step, so
removing the line fails CI until the template's example goes with it —
narrowing it needs no template change, because the sync test compares
the line's presence, not its value — and the service's
admission-parser test refuses an entry that is not a skippable event or
a line it cannot parse.

review_skip_events: opened, synchronize, ready_for_review, edited   # this repo's own setting; not a default for copies

## Setup phase (the execution tools' interpreter)

The execution tools (`run_tests`, `mutate`) need a pytest-capable
interpreter, and a fresh runner image ships none. This file may declare a
**setup spec** — a `review_setup_commands:` line, a comma-separated list
of commands, each one program token plus optional fixed argument tokens,
where the program token may be the `{python}` placeholder (the resolved
interpreter, also valid as an argument) or `{uv}` (the image's uv, program
position only), for example `{uv} pip install --python {python} -r
requirements.txt` — that the
runner executes **before** the review phase, with egress still allowed so
installs reach their indexes. The network is then turned off: deny-all is
set and read back exactly, and a behavioral egress check proves it held,
before anything of the review runs. The line is read from the repo's
**default branch** (never the merge base, never the PR head — a PR that
could carry its own setup commands would name installs into its own
review's runner while the network is open), and it is the same
fail-open-with-a-named-note read the other keys use. Without a line the
runner stays deny-all from the start, exactly as before.

The line holds at most 4 commands of at most 8 tokens each. Besides the two
placeholders above, a token holds only letters, digits and `_ . + / -`, is
not a bare `.` or `..`, and is not an absolute path, so `pytest==8.1`,
`.[dev]`, `--flag=value` and `npm run build:ci` are refused. Put version
pins in a file, name it in `review_setup_files:`, and install it with `-r`.
`-e .` could not work anyway: setup runs in a directory that holds only the
declared files. When a command or token breaks these limits, the review's
note says which one and why. A second `review_setup_commands:` line makes
both unusable, and the note then gives the number of lines.

A `review_setup_files:` line names the **default-branch files the setup
commands read** — a comma-separated list of repo-root-relative paths,
each fetched from the same default branch (never the PR head) and
uploaded into the runner's setup directory under its own name before
the first command runs, so a relative `-r requirements.txt` resolves; a
named file the default branch does not hold, or one over the read
bound, leaves no setup phase with the note that says so.

A `review_verify_commands:` line names the commands that **prove the
environment works** once it is built (`{python} -m pytest --collect-only
-q`, `{python} -m ruff --version`): the setup commands' grammar and
placeholders, the same default-branch read, the same fail-open rule. No
review runs them yet. The owner-side validator does: `python -m
atlas_reviewer.env_validate` builds the environment the way a runner does
(each setup command from a directory holding only the declared files),
then runs every verify command from the repo root, and exits non-zero
when any of them fails, so a broken spec shows up in your own CI before a
review meets it. It reads the checkout it is given, not the default
branch, so a pull request that changes the spec can be checked before it
merges, and it stops on an unusable line instead of ignoring it.
`templates/review-env-validate.yml` is a workflow that runs it.

A `review_setup_outputs:` line names what the setup builds that the
review's tools need — up to four paths, relative to the checkout
(`node_modules`) or to the runner's home (`~/.cache/ms-playwright`).
Setup still runs from the directory holding only the declared files, so
`npm ci` builds `node_modules` there; before the network is turned off,
each checkout-relative output moves to a fixed place, and every copy of
the pull request's tree that `run_tests` and the grounding pass build
gets its own hard-linked copy of it, so npm's workspace links resolve to
the pull request's own packages. A home output stays where it was built. The image's
Node is put first on PATH for the setup commands and for an approved
test command such as `npm test`. An output the setup did not build
leaves the test tools withheld with a note naming it, and a pull request
whose own tree has a file at or under an output path gets a refusal
naming the path instead of a test run. The validator moves the outputs
into the checkout for the verify commands and back again afterwards.

review_setup_commands: {python} -m pip install --no-user -r requirements.txt   # this repo's own setting; not a default for copies
review_setup_files: requirements.txt   # this repo's own setting; not a default for copies
review_verify_commands: {python} -m pytest --collect-only -q tests, {python} -m ruff --version, {python} -m mypy --version   # this repo's own setting; not a default for copies

## Repository guidelines

The reviewer applies this repo's own written rules alongside the atlas
lenses, and this list is where it finds them. Name every repo-level file that
states rules a change should follow (a contributing guide, writing or style
rules, coding or architecture standards, a security policy, the rule-bearing
parts of `CLAUDE.md` or `AGENTS.md`), one bullet each: the path, then what it
governs, naming the section when only part of the file is rules.
`checking-doc-claims-against-code` opens the listed files and applies their
prose rules to changed documentation, citing the rule it applies. The other
lenses do not open the files: in the reviewer service each lens is given this
file's text, list included, while the `/atlas-review-pr` command reads this
file itself and does not hand it to each lens. A rule nobody lists here is not applied by name.
`/code-quality-atlas:atlas-init` fills this list when it sets up a repo and
refreshes it when re-run; edit it by hand at any time. The list itself comes
from the base side, never the PR head (the `/atlas-review-pr` command reads
this file at the PR's base ref, the reviewer service reads its text from the
default branch), so a PR cannot add or remove an entry for its own review.

<!-- BEGIN repository guidelines -->
- `docs/research/README.md` — "Standing authoring rules": behavioural claims need the same grounding as identifiers (and "is this true unconditionally?"), a summary must agree with what it summarizes, and a convention deviation is swept across siblings. Applies to every authored artifact here, not only research files.
- `CLAUDE.md` — "Commits and history", "Docs-only rebases", and the rule that a lens fix goes into its sources (`skills/manifest.yaml`, `docs/research/`), never a generated or mirrored copy.
- `docs/open-questions.md` — the Decisions preamble: one decision file per PR under `docs/decisions/`, named by the PR that lands it, and updates appended rather than rewritten.
- `docs/session-log.md` — its header's scope rule (D115): research findings and real turning points only, no entry for a routine code PR.
<!-- END repository guidelines -->

## Scope discipline

- Review only the files in the PR's diff, never the whole repo (that's what the
  `auditing-*` skills and scheduled audits are for). The one exception is the
  **shape sweep** in `synthesizing-review-findings`'s Reviewer discipline: once a
  finding confirms a defect with a reusable construct, search the whole tree for
  that one construct and list the hits as the finding's `siblings`. That is a
  targeted search, not a repo audit.
- Severity vocabulary is the atlas synthesizer's own (`synthesizing-review-findings`),
  ranked **Blocker > Major > Minor > Nit**: **Blocker** (block: correctness,
  security, data loss — the only tier that hard-blocks merge, see *GitHub review
  state vs. severity* above), **Major** (should fix before merge, but a `COMMENT`
  not a block), **Minor** / **Nit** (polish). Once no new finding at or above the
  floor remains, approve.
