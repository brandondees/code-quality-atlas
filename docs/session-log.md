# Session Log

Chronological record of how the research evolved. Newest at the bottom.

**Scope (D115, 2026-12-03):** this log keeps only research findings and real
turning points in the project — a discovery narrative, a reversal, a
measured outcome the PR body and the decision record don't already tell.
Routine code PRs and their fix rounds get **no** entry: the PR body, its
commits and the `D<n>` entry in [`open-questions.md`](open-questions.md)
already record them. The old per-PR practice is what made this file a
conflict magnet — every PR appending to the end of this one file made all
open PRs conflict after each merge — and its entries largely duplicated the
PR bodies; the currency gate that enforced per-PR entries (#548/#550) went
with the practice.

**Rotation policy (#467, 2026-09-08; half-month rule added 2026-09-25, #520):**
once this live file's entries exceed roughly 1,500 lines, move the oldest
completed calendar month(s) verbatim into a new
`docs/session-log-<start>-to-<end>.md` archive, named by the range it covers,
and leave only this pointer behind: no summarizing, no trimming. The same
pattern extracted [`eval-hardening-campaign-log.md`](eval-hardening-campaign-log.md)
from `open-questions.md` (#426). **If one month alone pushes the file past the
threshold before it ends**, don't wait for month-end. Move that month's
completed first half (days 1–15) instead, named
`session-log-<YYYY-MM>-01-to-15.md`; the second half follows once the month
closes. Archives so far:
[`session-log-2026-06-to-08.md`](session-log-2026-06-to-08.md) (June–August,
the first rotation),
[`session-log-2026-09-01-to-15.md`](session-log-2026-09-01-to-15.md) (the
first half-month rotation), and
[`session-log-2026-09-16-to-11-30.md`](session-log-2026-09-16-to-11-30.md)
(September 16 through November 30, the rotation D115's scope change carried
out). This file carries 2026-12-01 onward.

---

## 2026-12-01 — the status layer's tokens reach the scrubber; the status docs match the code

The atlas review of the status wiring PR (#918) and the review rounds on
the docs PR (#919) left findings open when those merged; this entry
records the PR that closes them. The security finding: the status
publisher mints a review-tier token source of its own —
`status_publisher_from_env` builds a second `AppInstallationTokens` for
the posting permission, not the poster's cached token — but the
publisher's `secrets()`, the source `main()` registers with the service
log's scrubber, reported only the checks tier's minted tokens, so a
token the review-tier mint produced could reach the log unredacted.
`secrets()` now reports everything the publisher's own token sources
hold, both tiers, and the review-tier source's type now says it can
report: `SecretTokenSource` in `ports.py`, a `TokenSource` that also
declares `secrets()`, so the publisher reads it without probing. The
false docstring and `main()`'s comment named the poster as already
carrying those tokens; both now say the publisher owns both mints. A
regression test drives the review-tier mint through the publisher's own
comment path and asserts the minted token shows up in `secrets()`.

The test-quality finding gave the worker's status hooks the branch
coverage they lacked: a post that keeps failing transiently is retried
until the attempts run out, and the status then names post-failed; a job
waiting to post whose draft never landed posts no review, and the status
then says internal error. Both tests drive the worker's retry path and
assert on the recorded status updates.

The documentation findings were corrected in place, per the house
pattern, in this log's 2026-11-30 entry and in the deploy runbook, each
sentence now true against `service_status.py`: the check-run tier
degrades on a non-rate-limited 401/403/404 at the mint or the check-run
write, or on a minted token without the write — a rate-limited 403, a
server-side mint error, an unreadable mint response and a transport
failure are that update's error, and the next update retries the tier;
the check run concludes `failure` for a deadline, a comment that never
landed, or an internal error; and the reason-class list names
`funding-unavailable`, which it had left out, with `budget`,
`key-refused` and `post-failed` marked as the classes the worker assigns
directly rather than through `reason_class`'s patterns. The module
docstrings that carried the same conclusions claim were corrected with
the code.

## 2026-12-01 — a create that lost its verdict deletes its name and retries short (#934)

The Dec 1 protocol probe on main `1c5c0eda` stopped the parity Stage 1 run
with four findings; this entry records the first slice's fix. A create
whose 30s window ran out had its request fully sent and processed — the
Sprites `cqa-rev-*` were made — while the runner, holding the outcome
`unknown`, deleted nothing: the old rule kept every unknown-outcome name
for `sweep --force-live` because the name might be another review of the
same commit's. The probe's evidence carried the other reading (a create
racing a sibling's gets 409 at once, not a 30s stall), so D103 reverses
the rule for the verdict-loss case the probe caught: a create whose
success answer the server sent before the response stalled deletes the
name, verifies it absent, and retries on a short schedule (0.5s doubling,
three waits) before it gives up; the `cleaned` outcome's final destroy
verifies the name only, deleting nothing. Every other verdict loss keeps
the old shape — outcome `unknown`, the ledger entry standing for the
sweep — and a 4xx refusal still deletes nothing, so the losing-create
race is untouched. (The two dated entries below record how this rule
narrowed from its first cut, which deleted on every verdict loss.) The probe's other three
findings (the deny-all and read-back retries, the exec transport's
`[Errno 9]`, the 3 MiB and 8 MiB probe uploads) are the slices stacked
above this one.

## 2026-12-01 — the deny-all flip, its read-back and the memory limit retry their lost verdicts (#934)

The probe's set deny-all hang (`response incomplete after 0 byte(s)`
within the 30s window, at every concurrency tried) and the read-back 503
each cost a lens outright: nothing on those calls was retried. They are
the same verdict-loss class D103 gave the create, so `_control_retries`
now wraps all three of `_provision`'s remaining control-plane calls --
the flip, the read-back, and the memory limit, which is the same class
even though the probe never saw it fail. A 429 joins the retry (a rate
refusal, not a verdict), honoring Retry-After; a 4xx refusal stays
final; a wrong-content read-back is a verdict and is attempted exactly
once; and the fail-closed rule is unchanged and now pinned by tests --
exhaustion re-raises, the run fails, no exec runs, the runner is
destroyed. The create loop keeps its own inline shape because its retry
must delete the name between attempts, which a generic helper would have
to grow a hook for.

## 2026-12-01 — the #934 create cleanup narrowed to the success-stall (fix round 1)

The live atlas review of the create slice read the same hazard five
lenses deep: the first cut deleted the shared runner name after every
create that lost its answer, and a sibling review of the same commit --
deterministic name, real path once review concurrency passes one -- could
lose its live Sprite to that delete. The rule now: the delete-and-retry
path runs only when the stalled create response carried the server's own
success status line, which the streaming transport now records on
`StreamTimeoutError.response_status`; a 2xx on this run's own connection
is this run's Sprite made (a held name is refused with a 4xx, which
completes rather than stalls), so the delete is provably this run's own.
A bare 5xx, a first-byte stall, a dead connection and a stalled 4xx keep
the old unknown-outcome shape -- ledger entry standing, sweep the
backstop -- and a create 404 is a definitive refusal again, failing at
once with nothing deleted. D103 carries the assumption (Sprites refuses
an existing name with 4xx) and its revisit trigger, and D41 now points at
the exception.

## 2026-12-01 — the final destroy after a `cleaned` create verifies only (fix round 2)

The routine review's Minor on the create slice held even after the
success-stall narrowing: the final destroy still sent a delete after
`cleaned`, and the retry loop that follows the cleanup had re-opened a
window for a *sibling's* create to land on the freed name before the run
ended — that delete could not tell a sibling's landing from anything of
this run's. The final destroy after `cleaned` now runs the existence
check alone: absent is `DESTROYED_VERIFIED` with the ledger cleared,
present is `DESTROY_UNVERIFIED` with the entry standing, and nothing is
deleted. Nothing is lost — the cleaned create had already completed
server-side when the cleanup deleted it, so this run's own Sprite cannot
land later; the check the old delete was performing is the cleanup's own.

## 2026-12-01 — the exec POST's `[Errno 9] Bad file descriptor`, found and fixed (#934)

The probe's third client-side failure is a use-after-close in the
streaming transport, not a server behavior: the exec request always
sends `Connection: close`, an HTTP/1.1 server answers in kind with a
`Content-Length` body, and CPython closes the connection in the same
`read1` that returns the body's final byte — `getresponse()` had already
closed it up front for a will-close response, deferred only while the
response's file object lived. `_drain` then went around its loop once
more and set a socket timeout on the closed fd: `[Errno 9]`, surfaced as
`BoundaryError: POST .../exec failed: [Errno 9] Bad file descriptor`,
past every cutoff's check. The drain now ends when the response reports
itself closed, returning the bytes it holds — for a fully read
Content-Length body, the whole body — so the live shape (three probes
losing one exec POST each at about 29s) is gone at the source rather
than absorbed by a retry. The regression test stands a local HTTP/1.1
`Connection: close` + Content-Length server in front of the real
transport and failed with the live error before the fix.

## 2026-12-01 — the probe uploads at the sizes the short-chunk class lives at (#934)

The probe's upload round-trip carried 75 KB and 200 KB — a few chunks
each at `UPLOAD_CHUNK_BYTES` — so it could never reproduce #929's short
chunk 22 (1,372,696 of 1,408,000 bytes, a chunked upload dying 36 KB
short of its end): that class only appeared at the 3–8 MB tree and
history-bundle sizes, and only in a live or paid review. The protocol
probe now uploads 3 MiB and 8 MiB through the same `_upload` path with
its per-chunk confirmations and bounded retries, so the class fails on
the fake or in the probe, not in a paid run. The probe-runner's
`--deadline-seconds` default moves to 600s, because the payloads the
probe now carries — one chunked exec after another at the runner's chunk
size — cannot fit the 120s default the flag predated, and a probe that
dies at its own deadline reads as a defect. The README's probe section
and flag list carry the same shapes.

## 2026-12-01 — the #934 stack's fix round 2

Four small closures from the routine reviews. The transport's drain now
applies its byte cap on every path, including the read that completes a
`Connection: close` response — the `isclosed` end had handed back the
final accumulation before the cap was consulted, and an oversized
close-length echo came back whole instead of raising; a regression test
sends exactly that shape. After a `cleaned` create the final destroy
verifies only — the retry loop had re-opened a window for a sibling's
create to land on the freed name, and the delete could not tell it from
anything of this run's, while the cleaned create itself had already
completed server-side before its cleanup deleted it. The policy-call
retry retries verdict losses only (`_is_verdict_loss`): a streamed
response that stopped arriving, a socket timeout, or the plain boundary
error a 5xx, a dead connection or an unreadable body arrives as — an
oversized response or another delivered answer raises at once, pinned by
tests, beside the pin that a 403 refusal is attempted exactly once. And
the chunk-count arithmetic the reviews caught in the probe's prose is
gone: the comments, help text and README name `UPLOAD_CHUNK_BYTES` and
the 64,000-byte exec instead of per-payload chunk tallies, and the
deadline test asserts the parser's own default rather than a constant.

## 2026-12-02 — the per-repo toolchain archive: the baked stand-in for the per-repo image (#819)

The Sprites API still has no custom base-image parameter and no
create-from-checkpoint (OpenAPI 0.1.12, re-checked Dec 1), so Brandon's
per-repo image direction (Dec 1) ships as the archive stand-in his Dec 2
2:41 AM CT approval described. `atlas_reviewer/toolchain.py` holds the
model: the setup spec's **identity** — a sha256 over the
`review_setup_commands:` commands and the `review_setup_files:` files'
exact bytes — the gzip tar packer and manifest, the boundary parse that
refuses anything unreadable, over cap, outside its single top-level
directory, or carrying a stale or malformed manifest, and the typed
decision (baked / fallback / none). `bake-toolchain` is the trusted
host's offline entrypoint: it scaffolds a venv named `atlas-toolchain`,
writes the declared files beside it, runs the spec's commands with
`{python}` bound to the venv's own interpreter so the installs land
inside the payload, and packs the tree under the identity-hashed name.
The runner's provisioning gains the archive path: a matching archive is
uploaded over the chunked exec-stdin path and extracted into the toolchain
root **before** the deny-all flip — the review runner never needs egress
at all — then the flip, its read-back, the memory cap and the behavioral
egress proof run exactly as the setup path's do, and the extracted venv's
interpreter joins the staging probe's pytest candidates as a literal
controller-named path, so `run_tests`, `mutate` and the sweep find the
toolchain's pytest. The fallbacks split by what they have to fall back
to: no archive configured runs the per-lens setup-then-deny path exactly
as before, silently; an archive whose identity does not match this
review's default-branch spec, or one that is unreadable or over its cap,
runs it with the reason named and no archive content echoed; an archive
configured against a repo that declares no spec runs no setup phase at
all, named. The extract's verdict also carries the guest's own
`readlink -f` answer for the payload's interpreter, held against the
manifest's recorded base interpreter — the identity hash covers the
spec, not the host the bake ran on, and this check covers the host: a
mismatch falls back to the declared setup phase while egress is still
available, named, and fails closed with no declared setup. An extract
that fails or finishes without its verdicts fails the run closed and
destroys the runner. The checkpoint sharing design stays retired; it
returns as a new decision when the API can clone a Sprite, not as a
revert. All slices are offline (fakes, the local runner, a real venv
bake on the test host); the live checks — a fresh review of this repo
whose `run_tests`/`mutate` return real results from the archive with
egress denied throughout — are the parent's, run after merge.

## 2026-12-02 — the reviewer service reviews on request: the `/atlas review` comment trigger (#954)

The live service (`atlas_reviewer.service`, Fly app `atlas-reviewer-service`) had exactly one admission surface: `pull_request` deliveries of the four accepted shapes. This slice adds the one review-on-request trigger (D105): a `created` comment on an open, non-draft pull request in an allowlisted repository, posted by the repository's owner (`author_association` `OWNER`, or the one login `ATLAS_REVIEW_COMMAND_LOGIN` names — set, it replaces the owner association rather than widening the trigger), whose body trims to exactly `/atlas review`, queues the usual review of the pull request's **current head**. Everything else on `issue_comment` stays ignored with a fixed reason, and labels play no part — the PR author controls them, the same author-controlled input the S4 narrowing refuses to key on.

The shape of the work followed the module's own seam: `service_admit.py` gained the pure `admit_comment` (the checks in a fixed order, first hit wins, every reason a fixed label), and `service.py` gained only the dispatch (`_comment_delivery`, `_comment_command`) and the head reader behind the trigger — the comment payload names the issue but never the head, so the handler resolves the current head with one bounded read on the same read-only App client the other parent reads use, under the handler's shared read budget, with the daily spend bounds checked **before** the read so an over-budget repo costs nothing. The admitted comment then enters `_admit_to_queue` unchanged, so the queue's dedupe and the head-change policy decide exactly as a `pull_request` delivery's would. The repo's own `REVIEW.md` narrowing deliberately does not apply to the trigger: it narrows event-driven admission by the delivery's pull-request fields, which a comment payload does not carry, and a review the owner explicitly asked for is the request itself. A deployment without App credentials gets the trigger named off at boot, and a read that fails, runs past the budget or names no head ignores the comment with the gap on the telemetry.

The complexity budget surfaced one mechanical extraction: `handle_delivery` had grown past its cap, so the `installation.deleted` delivery's parse moved into `_uninstall_delivery` beside the comment path's `_comment_delivery` — behavior unchanged, both pinned by the tests that already covered them. Offline only: the trigger's tests run a fake head reader against the real `Board`, and the full reviewer suite stayed green with the coverage gate.

## 2026-12-02 — the comment trigger's read is the authority for state and draft (#954, fix round 1)

The round-1 reviewer's Major, agreeing with Brandon's routine findings: the trigger's admission trusted the webhook payload's state and draft flag, but the comment and the `get_pull` head read are two moments — a pull request that closed or turned draft in between, or a payload whose draft flag was absent (the payload's own documented fail-open), queued a paid review of a pull request that was no longer reviewable. The head reader now returns the reply's head, state and draft flag together (`CommentHead`, its loose-typed fields keeping an omitted flag visible instead of defaulted), and the handler holds the enqueue against the read's answer, failing closed on both: a state that is not exactly `open` and a draft flag that is not exactly `false` are refusals. Tests pin closed-after-comment, drafted-after-comment, and a state or draft flag the reply omits. The spend-refusal record now carries its `start_s` like every other record, and the docs carry the association boundary they had missed: `OWNER` is GitHub's computation for a user-owned repository's owner, an org-owned repository's owner role reads `MEMBER`, so an org-owned deployment names its triggering account with `ATLAS_REVIEW_COMMAND_LOGIN`. D105 carries the update.

## 2026-12-02 — the reader's raw passthrough is pinned against the defaults (#954, fix round 2)

The round-2 reviewer's Minor, on an approved round: the fail-closed checks lived in the handler, but the reader layer's passthrough was unguarded — no test drove `_comment_head_reader`'s `read` against a `get_pull` reply that omits `state` or `draft`, so a regression that defaulted the absent fields into `open`/`not-draft` (reintroducing the round-1 fail-open through the back door) would have left every test green. The pin now fakes the client, asserts the absent fields arrive absent at the reader's return value, and shows the handler refusing on each; the mutant — `pull.get("state", "open")` / `pull.get("draft", False)` in the reader — fails the test.

## 2026-12-02 — the review child receives the OpenInference export settings (#955)

The service parent's child-env allowlist is a closed list, so the operator's `ATLAS_OTEL_ENDPOINT` / `ATLAS_OTEL_HEADERS` / `ATLAS_OTEL_EXPORT_BODIES` stopped at the parent: an agentic review child never received them, and the spans the README's OpenTelemetry section describes were the CLI controller's, not the service's. This slice passes the three through `_CHILD_ALLOWED`, named from `tracing`'s own constants so the parent's allowlist and the child's reader cannot drift apart — unset, nothing changes, and no OpenInference name rides a child env.

The headers value carries the collector's credential, so it is handled like the other child-held secrets: `_child_secrets` registers it with the parent's scrubber before the child starts, covering the child's stderr tail (which lands in the run's error string and the `review failed` telemetry record). The endpoint is deliberately not scrubbed — it is a setting, and a redactor that scrubbed it would shred every run's log. The README's "read only on the controller" claim is corrected, and the deploy-service runbook names the three settings with the headers value's place in the secret file. Offline only: the passthrough and the scrubbing are pinned by tests against `child_env` and `_child_secrets` directly.

## 2026-12-02 — the scrubber holds the export headers' values, not just the whole line (#955, fix round 1)

The round-1 reviewer's Major: registering the raw `ATLAS_OTEL_HEADERS` line only catches a leak that quotes the whole string — with `x-api-key=sk-1234567890,other=y`, neither the bare token nor the pair's value was held, so the child's stderr could carry the credential in any other shape. `_child_secrets` now extends its held set with `tracing.header_values(env)`, the extractor the child's own exporter already runs: each pair's value long enough to scrub, plus the scheme-stripped token a `Bearer`, `Basic` or `token` value carries, deduplicated. The whole-line registration stays, so a verbatim quote is still caught. The tests pin a bare token among multiple pairs (with the too-short `other=y` value correctly not held), a `Basic` scheme's token, and the endpoint's not-scrubbed negative; the README's and the runbook's "never carries it" wording is corrected to name the shapes the scrubber actually holds, since a log that quoted one pair verbatim was exactly the miss.

## 2026-12-02 — this repo's own REVIEW.md keeps the automatic reviews off (#956)

The third slice of D105's stack closes the loop the allowlist left: automatic reviews were off only operationally (`ATLAS_REVIEW_REPOS` carried this repository alone, and removing it would have turned every `pull_request` delivery back into a queued review). This repository's own default-branch `REVIEW.md` now carries `review_skip_events: opened, synchronize, ready_for_review, edited` — the S4 admission key the code already parses, so the design chose the file's line over a new service setting — and every skipped delivery is recorded with the `repo-skip-event` reason rather than silently dropped. The comment trigger does not go through the narrowing, so the repository stays reviewable on request while the automatic reviews are off; removing the line restores them.

The mechanical work was the template contract: `templates/REVIEW.md` carries the same section with the line commented out inside its own fenced example (inert for the parser and the unsupported scan, the same shape the ceiling and setup lines use), and `tests/test_review_template_sync.py` extends from three allowed differences to four, pinning the new line's presence exactly once in each copy. A dogfood pin in the admission-parser tests reads this repo's own root `REVIEW.md` and asserts every skippable event is skipped with no unusable-line note, so a copy that drops or garbles the line fails a test rather than a review. Offline only; `drift` clean.

## 2026-12-02 — the own-repo skip pin guards the parse, not the policy (#956, fix round 1)

The round-1 reviewer's Minor: the dogfood pin on this repo's own `review_skip_events:` line asserted the exact full set, which contradicts the restore path the same slice documented — the line is the owner's policy, and "narrow it to the events the service should cover again" is a legitimate move that the pin would have turned into CI red. The design (S4, D105) treats the skip set as a decision the owner may change, so the pin now holds the parse's guarantee instead of the policy's value: every entry the line carries is a skippable event and no line was present but unusable — a garbled line still fails, a narrowed one does not. The restore path in both `REVIEW.md` copies now documents the tripwire that remains: the template-sync test compares the line's presence between the copies, so removing the line outright fails CI until the template's example goes with it, while narrowing needs no template change.

## 2026-12-02 — Sprites failures carry their own evidence (D106, the incident's diagnosability slice)

The 2026-12-02 incident (every lens losing its first exec on a freshly
created Sprite, each an HTTP 500 after about 5 seconds) could not be
reconstructed afterwards: the error message named the method and URL but
dropped the response's request-id header, the run's events carried no
status or attempt field, and `service.jsonl` rotated at one megabyte —
smaller than one review's events — while the Fly logs held only about a
minute. The Sprites adapter now attaches the evidence to every error it
raises (endpoint with the query string stripped, HTTP status when a
response arrived, request id from the `fly-request-id`/`x-request-id`/
`request-id` headers, also appended to the message; a transport failure
gets the endpoint alone, no status invented), `Telemetry.span` merges it
into the failure event it already records with the step's duration, and
every endpoint-carrying failure is mirrored to stderr as one scrubbed
line. The retry schedules' own records carry the evidence beside their
attempt counts, and the service log's cap moves to 64 MiB a file, one
current plus one rotated. The exec retry itself and the service-side
relay of the child's failures are the following slices.

## 2026-12-02 — the review child's Sprites failures are relayed into the service log (D106 update)

The evidence slice put the endpoint, status, request id and latency on
every failed Sprites call in the child's own events file; this slice
closes the gap between that file and where the operator looks. When a
run finishes — whatever its exit — the parent reads the child's events
scoped to the run's own span (the sink's `seq` restarts per run, so an
earlier attempt's failures are not relayed twice), and the worker
records each Sprites failure into the service telemetry: `service.jsonl`
and stderr now carry every failed call from every review, bounded at the
newest events of one run. The child's step rides as `sprites_step`,
because an event's `step` is the service's own and the event's fields
overwrite its head in the JSON line.

## 2026-12-02 — idempotent execs retry a lost request on the control schedule (D106 update)

The incident's first exec failures — "resolve python", "setup file
requirements.txt" — killed their lenses because `exec` never retried a
5xx while every control-plane call did. The idempotent execs (the
availability probe, the interpreter resolution, the egress check, the
stdin round-trip, the framing check, the tool version checks) now retry
the plain boundary error a 5xx, a reset connection or an SSL read cut
short arrives as, and a 429 with its Retry-After, on the same
`_control_waits` schedule, bounded, deadline-checked before and after
every wait, with each attempt's labeled failure and each retry's attempt
number in the run's events. Deliberately outside the schedule: a stream
that stopped arriving or a socket timeout (the command may still be
running server-side, and D28's first-frame fail-fast is a label the
probes produce), any 4xx refusal, an oversized response. Tool runs,
setup commands, the unpack and upload chunks are attempted once — the
chunked upload's own retry, re-synced to what the Sprite already
received, is the next slice.

## 2026-12-02 — upload chunks retry a lost exec, re-synced to what the Sprite already received (D106 update)

The incident's other half: an exec POST 502 on a tree upload killed the
lens because a chunk whose exec raised was explicitly not retried. The
chunk exec now retries the plain boundary error a 5xx, a reset or an SSL
read cut short arrives as, on the control schedule, deadline-checked —
and every retry re-syncs first: the file is rewritten back down to the
last confirmed cumulative total from the file's own bytes, then the
whole chunk is re-appended and re-counted. That resync is what makes the
retry safe against every shape the failed attempt can leave — nothing
sent, a partial append, or a whole append whose response was lost (the
gateway-timeout shape) — because appends only add at the end, so the
file's own first confirmed bytes are always the received state. A 4xx
refusal, a stall or a socket timeout is still attempted once; the
short-write retry keeps its own shape, now labeled beside the transport
retry's reason.

## 2026-12-02 — long execs run launched-and-polled under the gateway window (D106 update)

The ~123-second 502s were the gateway cutting an exec POST whose command
ran past its window — a tool run on one PR, a setup-phase exec on
another — and no retry can recover a command whose every attempt dies at
the same mark. An exec budgeted above 90 seconds and carrying no stdin
now runs detached: one short exec launches it into the Sprite's
background with its output and exit status in files, short polls read
the exit marker and then the output, and every request sits well inside
the window. The launcher is guarded by a started-marker it writes before
it spawns, so a re-sent launch — the launch exec is idempotent, and a
500 after the server ran it is indistinguishable from one before —
cannot start a second copy; a poll proving the launch never landed
re-sends it, bounded. The exec lock is taken per request, so the
keepalive keeps refreshing during the wait; the polls are quiet in the
telemetry, the completing state is one record, and a command that never
writes its marker fails closed with that label when its budget runs out.
The setup commands, tool runs, unpack and the bridge's long calls all
ride this path; stdin-carrying execs never do.

## 2026-12-03 — the evidence slice's fix round

The protocol review's advisory on the evidence slice: the request-id
header's value reached error text, events and stderr whole, so a hostile
or misbehaving proxy's oversized header landed verbatim in user-facing
text. `_request_id` now caps the value at the adapter before anything
sees it, pinned by a test that sends a oversized header and asserts the
capped value on the error and its absence from the message. The D106
entry also records the not-found wording change this slice made
(`Sprites 404 for …` to `Sprites HTTP 404 for …; request id …`) —
nothing in the tree matched on the old string, and the entry now says so.

## 2026-12-03 — the lens prompt loses the read-the-diff clean exit and gains the synthesizer's two rules (#971, parity slice 3, cut back to parity only)

The third slice of the reviewer-parity plan, cut back by Brandon's scope call to parity with the Claude Code procedure only. Issue #971's record of the #661 live run (the operator's report, not a log in this repo) says the service ran all five key lenses and found none of the four key Minors the CC protocol review found: the hygiene lens made one `grep` and answered `[]`, the tracing lens one `run_tests` and one `bash` call and answered `[]`, and no lens called `mutate`. The prompt had made that the cheap path: its per-layout no-findings rules granted the clean exit reading alone — the paged layout's "that counts only if every changed file's diff was read in full, every page", the prefix layout's "that counts when the fenced diff block held every changed file's diff" — where the CC procedure has no stop rule at all: its agent works until it judges the review done.

The change is prompt wording only; the reply JSON, the loop's acceptance logic and the verdict are untouched. Both no-findings rules lose the license and keep the bare allowance — 'With no findings, reply with "findings": []' — with no sentence saying what makes an empty reply count: the loop's coverage machinery (the paged page bookkeeping, the D58 unread nudge, D65's prefix-path attestation) decides that mechanically, as it always has. And `_EXECUTION` ports two rules the CC procedure reviews under but that lived only in the merge-side synthesizer skill, close to their source wording in `skills/synthesizing-review-findings/SKILL.md` (vendored at `.claude/skills/synthesizing-review-findings/SKILL.md`): the provisional-claim rule (a falsifiable claim the lens did not itself run, reproduce or measure — deploy-time behavior, a numeric bound holding at real scale, a tool result such as "type-checks clean, 0 errors" — is not stated as fact, in a finding or by an empty reply), and the shape-sweep rule (a confirmed defect with a nameable, reusable shape is swept for over the whole tree with a targeted grep before the finding is reported; the other hits go under the finding's `siblings`, each held to the quote-the-line gate, the pattern and scope stated so a partial sweep reads as partial, and an unsearchable shape is never presented as swept clean). The source's verdict logic stays merge-side; the "mark it unverified" reporting half stays out, since it would need a new reply field.

An earlier draft of this slice went further — a per-construct verification rule, a mutate-each-changed-condition sentence, and, after two review rounds on the PR, a pinned gap-finding class — and Brandon cut it back to parity only; those left with their tests. The pin `test_the_prefix_instructions_and_the_paged_ones_agree_where_they_share` asserts the two ported rules' sentences and the bare no-findings allowance in both layouts, the absence of both license sentences and of the cut rules' text, and that outside the reading paragraphs the two flattened texts are identical; the byte-identity and scripted-clean pins pass unchanged. Offline only: no live model call was made, and no offline test can show the prompt changes model behavior — that is the owner's post-merge live check on the #961 fixture against the frozen key (issue #971's acceptance; baseline 5 of 7 key items at $1.04). Recorded as D107, renumbered after #962's merged Sprites-failure entry took D106.

## 2026-12-03 — the coverage summary a clean test run printed reaches the tool-evidence block (parity slice 1's evidence piece)

The grounding block's clean-run line used to read `(clean)` and stop, so the
coverage summary the repo's own test command printed — the table its coverage
config puts at the output's end — reached the test-family lenses only when the
run failed. The block now carries the table beside the clean line when the
command printed one: found in the already-captured tail from the coverage.py
header (`Name` … `Stmts` … `Cover`) through the `TOTAL` row. Nothing else
moves — no second run, no new tool, and the draft's coverage lines are
untouched; output with no such table reads `(clean)` exactly as before, since
the block carries what the command printed and never a summary inferred from
absence. A `TOTAL` row with no header above it prints no summary either; a
coverage tool whose summary is shaped differently (a `jest`-style table whose
totals row is not `TOTAL`) prints none — that would be a second summary shape
to recognize, and it is named in the PR body as a suggestion rather than
guessed at. Recorded as D110.

## 2026-12-03 — the coverage summary's fix round (the header window, the table's bound, the per-table pairing)

The review round on the coverage-summary slice found three defects in the first
cut. The header search reached only a fixed few rows above the last `TOTAL`
row, so a table of the size the gate's own `--cov` summary prints — one row per
module — produced no summary at all and the line fell back to `(clean)`: the
recognition worked only on toy tables. The search now runs back to the header
with no window. The extracted table was also unbounded: a table longer than the
block's cap would have pushed the trailing gap lines — the not-run notes, the
unparseable-workflow names — past the block's own truncation, cut silently, so
the table is now bounded to the same bound a failing run's output tail gets and
keeps its header and total with the cut named between them. And nothing stopped
the header scan at a table boundary: two coverage tables in one captured tail
(a rerun, a spliced capture) could have been paired into one table spanning
both, so the scan now stops at the previous `TOTAL` row and the header pairs
with the last table's own total only.

Each defect has its pin, and each recognition mutant was run and died on it:
the many-row table and the bounded-table-with-named-gaps tests failed on the
first cut; the no-`Cover`-column header, the last-table-not-a-splice, and the
stray-`TOTAL`-with-no-header-of-its-own pins hold the regex and the pairing
against their mutants. The D110 entry carries the update.

## 2026-12-03 — the guard's user resolves absolute paths from the copies (#875, parity slice 1's privilege piece)

Issue #875's mechanism, reproduced under `sudo` on main before the fix: the
bridge's no-root guard drops a root caller to `nobody`, and a path is resolved
through every ancestor's search permission whatever the working directory is —
so when the caller itself runs as root, pytest's own 0700 `tmp_path` sits above
the bridge root and the dropped subprocess's absolute-path lookups fail with a
`PermissionError` that names the leaf. The issue's two named tests failed in
exactly its shapes (the parser-resource preflight gap read as the named
broken-environment verdict; a surviving mutant came back empty), and both pass
after the fix. The fix is the issue's first suggested shape: the resolve exec —
the first one, before any PR content is in the runner — adds an additive
`chmod o+x` over the bridge root and every directory above it short of `/`
(`ancestor_search_steps`), chosen over the issue's pin-pytest's-config-discovery
alternative because it fixes every absolute-path lookup the dropped subprocess
makes, not only pytest's config walk, and needs no knowledge of which config
file the reviewed repo uses.

The same session established where the sandbox's test-family runs execute, for
the live run's red mode-0 baseline (the parity brief's piece 2): every one of
them — the collection probe, the grounding pre-pass's declared commands (through
the bash tool's script), `run_tests`, `mutate`, and the sweep's baseline and
mutant runs — is wrapped in the no-root guard (`as_nobody`), which drops a root
exec user to uid 65534. Verified on this machine with `setpriv`: the #661
anchor's mode-0 test passes for uid 65534 and for an ordinary user and fails
only for root, and the grounding pass over a tree carrying that test shape is
green when the controller is root (pinned by
`test_the_grounding_baseline_is_green_with_a_mode_0_test_in_the_tree`). So a red
mode-0 baseline in the live run means the drop was not in effect on that path;
which guest-side fact defeated it — the exec user's identity, a `setuid` that
did not take, an ancestor or interpreter uid 65534 cannot reach — is not
checkable offline, and the owner's post-merge live run is where to look.
Recorded as D109.

**Correction (2026-12-03, the PR's fix round).** The paragraph above overclaims
in its last sentence: a red mode-0 baseline does not mean the drop was not in
effect. With the drop in effect, a red baseline is also what an ancestor or an
interpreter uid 65534 cannot reach produces — the search-permission gap that
issue #875 names is one of those ancestors — so both causes stay open, and the
live run's red baseline alone does not tell which held. It is the live check's
to distinguish them: the uid the run's own output names where a test prints it,
the widened ancestor chain, and the interpreter's reachability by uid 65534.

## 2026-12-03 — the relay slice's fix round

The relay read each events file's newest window and anchored on the last
restarting-`seq` line — and the review's round-1 found the two shapes
that breaks: a failure-heavy run can push its own span start out of the
window (its evidence lost silently, exactly when it matters) or leave an
earlier run's anchor inside it (an earlier attempt's failures relayed a
second time). The anchor is now the byte offset each events file stood
at when the child launched — recorded by the parent before the child
starts, and the relay reads from there, streaming, so the span cannot be
missed at any run length and nothing before the offset is re-relayed.
The private `seq`-start helper the window needed is gone with it. The
round's two unpinned guards — the endpoint-filled filter that keeps
model- and GitHub-side errors out of the relay, and the newest-events
cap — are pinned now, and the README says a relayed failure is per-call
evidence recorded even when a later retry succeeded.

## 2026-12-03 — the relay slice's second fix round

Two review nits and one pin. The pin is the wiring the unit tests could
not see: every relay test called `sprites_failures` with its offsets
handed in, so a runner that anchored at zero — the exact double-relay
the launch-offset redesign exists to prevent — passed the whole suite.
A runner-level test now seeds an earlier attempt's Sprites failure into
the events files, has the stub child append this run's own failure after
launch, and asserts only this run's is relayed; it fails against the
anchoring mutant. The events paths the runner computes for the anchor
are computed once instead of twice, and this slice's D106 update is
labelled apart from the evidence slice's same-day fix round so the two
are told apart.

## 2026-12-03 — the exec-retry slice's fix round

The round's one unpinned claim: the body said a 429's Retry-After is
honored, and the only 429 test asked for zero seconds — whose honored
wait and the ignore-mutant's scheduled wait are indistinguishable inside
the test's bound, so the mutant that drops the honoring survived the
suite. A test now asks for a long Retry-After and asserts the honored,
capped value is what the retry sleeps. The two retry classifiers share
their plain-boundary clause (one predicate, both schedules), and the
exec-retry loop's comment records the margin its lock-held waits spend
against the keepalive's refresh and hold-expiry numbers.

## 2026-12-03 — the upload-chunk slice's fix round: the settle gate

The round-1 review confirmed the slice's Major: a gateway 5xx is the
gateway giving up on an origin that may still be executing the append,
nothing in the Sprites API documents that a 5xx means the command has
stopped, and the resync-then-re-append could race a writer that is still
running — a race the per-chunk count cannot always catch, because an
interleaving that preserves the total looks like a correct file. The
retry is gated now on what the Sprite already received, read back after
a settle: the file's size is read twice around a wait, and the chunk is
re-sent only when the reads agree on exactly the confirmed total
(nothing landed; a plain re-append) or exactly the whole chunk's total
(the append finished and the file is already correct — nothing is sent
again, and the received-whole verdict is recorded). Growth between the
reads, or any other size, fails the upload closed with the writer named.
The dead post-loop raise the review found is gone — the transport give-up
raises at its own gate now — and the schedule-vs-retry-count invariant is
asserted where the wait is indexed.

## 2026-12-03 — the upload-chunk slice's second fix round

The settle's size read is once, not twice: the paragraphs the slice
shipped said the size is read around a wait and the reads must agree,
and the code reads once after the settle — the docs now say so, by
correction. The read-back also maps an absent file to zero by its own
guard (`if [ -e … ]; then wc -c …; else echo 0`), because the
fresh-Sprite chunk-0 POST can be lost before `cat >` ever ran — the
incident's own starting shape — and with bytes already confirmed, a zero
still fails the upload closed. The review's growth test was refocused
and then removed: the shape it modeled self-repairs (the retry's count
check catches the wrong total and the resync rewrites the file from its
own confirmed prefix), coverage the count-check and resync tests already
carry, so the test would have duplicated them.

## 2026-12-03 — #966's fix round: the detached run's state is parsed against a hostile guest

The routine's three Minors on the detached-command markers, confirmed on
this head: the completing poll's text is the poll's own rc line followed
by `cat` of the command's output — the untrusted guest's text — so a
forged `__ATLAS_DETACHED_RC__=0` at its end flipped a failing tool run
to exit 0, and a forged not-started tag reclassified a finished run as
never-started until relaunch exhaustion discarded its result. The poll's
own rc line is the FIRST marker in its text (the poll echoes it before
it reads the output file), so the parse takes the first and ignores the
rest, and the wait and not-started states are compared only when no rc
was reported — a forged tag can no longer reclassify anything, and a
poll answering neither shape is recorded once and waited out under the
budget. The launcher writes the exit status from the background shell's
EXIT trap, so a payload whose top level executes a bare `exit` — which
would previously have left the shell before any rc write and waited out
the budget on a finished command — still names its status. The pin the
fakes could not carry now exists: the real launcher script, executed
twice by a real shell, runs the payload once (the started-marker guard,
now also carried by `LocalSprites`) and names a bare exit's status.

## 2026-12-03 — the reviewer asks for reasoning the way the routine does, and replays it across tool turns (#970)

Parity slice 2. On #661 the service, with all five key lenses running,
found none of the four key Minors the Claude Code protocol review found,
and the offline procedure diff traced part of that to how the model is
asked to think. Two defects shipped until now: the request sent
`reasoning` as a `max_tokens` hint derived from the output cap — for a
model that takes an effort natively, OpenRouter derives the level from
that budget, and the effective level was never verified against the
medium the routine's session runs at — and the replayed assistant
tool-call turn was `content` plus `tool_calls` only, so with `exclude:
true` stripping the reasoning from every response, each turn re-reasoned
from scratch (on the live #661 run the first turn of a lens thought the
most and later turns thought far less, and two lenses answered clean
after two turns).

The agentic requests now carry the configured reasoning effort
(`--reasoning-effort` / `ATLAS_REASONING_EFFORT`, `low`, `medium` or
`high`, default `medium`, parsed once into a closed Literal and refused
by name with the flag and the variable named) and no token hint; an
explicit `--reasoning-max-tokens` keeps the token-hint form and wins,
the unified `reasoning` parameter accepting either but not both
(OpenRouter's reasoning-tokens guide, fetched 2026-12-03). The usage-log
line and the completion span name what the request actually sent — the
effort or the hint, never both, and neither when the request carries no
`reasoning` parameter at all (an endpoint that does not list it). The
reservation depends on neither.

The replay: each tool-call response's `reasoning_details` are kept on
the turn's `ToolCalls` and on the `AssistantCalls` the loop appends, and
go back unmodified and in order on that turn's assistant message in the
next request — the guide's "Preserving Reasoning" instruction, the
behavior Claude Code's own tool loop has. The service's requests no
longer send `exclude: true` (it removes the reasoning from the response;
the tokens are billed either way), and the blocks are treated as opaque:
they stay in memory only, reaching no file the run writes, no draft, no
trace and no log — a sentinel placed in `reasoning_details` is pinned
absent from all of them while the replayed request carries it. A
response without usable `reasoning_details` — a scripted model, or a
route that returned none, or one whose array carries non-object
entries — produces exactly the assistant message the service always
sent. What the offline tests cannot settle is whether
every route that accepts `effort` also returns `reasoning_details` when
`exclude` is not sent; the owner's live re-run of the #961 fixture
against the frozen key, after merge and outside this repo, is the check
(baseline main `6eb345ef`: 5 of 7 key items at $1.04; pass at least 5
found, none of the five lost). The one-shot `review` path keeps its
token hint and `exclude: true` — no tool loop runs there to replay
anything. D108 carries the decision.

## 2026-12-03 — the ci-evidence block names the citations the PR body makes that the evidence does not back (#972, parity slice 4)

The fourth slice of the reviewer-parity plan. On #661 the service ran every key lens and found none of the key Minors the CC protocol review found; one of them (661-m1) is a stale line in the PR body — the round-5 body's Tests line still cited the pre-rebase head's run ("`gate` on `61273b4f` (run 43429340358)"), a citation outside the PR's lineage after the rebase, and nothing in the review told a lens. The `ci-evidence` block reported the head's own `gate` passing and printed "None." under the stale-evidence heading; it took neither the body nor the commit subjects, and the hygiene lens, which owns the claims-vs-evidence check, answered `[]` without naming the stale line. The CC routine reads live GitHub, so it can look up any cited run or commit on demand and a stale citation shows; the service has only the lineage snapshot, so the controller now computes the mismatch itself.

The change is one appended section and no new verdict. A pure module (`ci_citations.py`) takes the redacted body, the lineage commits' subjects, the head, the base (`PullInfo.base_sha`, parsed at the payload boundary and kept only as a full 40-hex id), and what the gather already collected — the lineage, the run ids the check-run and workflow-run items hold, and the gather's own completeness. Run ids are the digits after the run words — bare ("run 43429340358"), after a colon ("run: 43429340358"), behind a hash ("run #43429340358"), inside a code span ("run `43429340358`"), as "run id 43429340358", and in the plural ("runs 43429340358") — with the gap between the words and the digits kept on their own line — and the id in `/actions/runs/<id>` URLs. A run id is a long figure (an Actions run id carries at least eight digits today), so a shorter number after the run words is a count, not a citation — "runs 4 shards" and "run 3 times" are prose — and the digits end at a non-alphanumeric character, so a SHA's digits are never half a run id; the citations follow the text's own order within each shape -- the run-word citations, then the `/actions/runs/<id>` URLs, then the SHAs -- body before commit subjects, so a SHA written before a run id is listed after it. SHAs are 7-to-40-hex tokens in either case, prefix-matched against the full SHAs the snapshot knows — head first, then the base, then the lineage in history order — with an all-digit token never read as a SHA (a run id is decimal, and so is every ordinary number a body carries, so a decimal date, byte count or job id would otherwise land as a false lineage line). `ci_block` appends "Cited in the PR body or commit subjects, not in this evidence" to the block: each line names the id, where it is cited, and what the evidence knows — not a commit of this PR's lineage, a lineage commit that is not the reviewed head (the commit-cited-as-where-a-run-ran shape), or no run with that id in the evidence; a lineage commit cited as a commit, the head, the base and a held run id are never listed, and with nothing to list the section says "None.". An incomplete gather reads as "the evidence is incomplete", not as absence — the issue words that for run ids and the slice applies it to the lineage-absence lines too, declared as a widening. The section is data inside the same fenced, redacted, budgeted block — never a finding; the lens decides. The intro sentence ports the grounding rule's own wording ("a reported run is a claim, not evidence"), narrowed to the CI half.

Under Brandon's parity rule the issue's item 4 (a hygiene-checklist item beside "Claims vs. evidence" in the cluster-6 research, with the regenerate and vendor refresh and its example and eval cases) stays out: the CC hygiene lens has no such checklist item today, it would change a shared lens for every consumer, and CC catches the citation by looking it up live, which the section reproduces. The slice touches no lens source, no generated file and no mirror, and drift passes unchanged. Offline only, on the committed fixtures: the acceptance test builds the block from `atlas_reviewer/fixtures/pr661` and finds `61273b4f` and run 43429340358 named and the head and base citations unlisted; the unit cases pin the empty, skip, held-run, incomplete and cut-named behaviors, each naming the mutant that kills it. The live effect is the owner's post-merge measurement (the #961 re-run against the frozen key and the #661 re-run watched for 661-m1). Recorded as D113, renumbered after the queue's open PRs took D108-D112.

The stack's round-1 review found the extraction reading a backticked run id ("run `43429340358`") as a commit and listing ordinary decimal numbers -- a date, a byte count, a job id inside a runs URL -- as non-lineage commits, and an advisory on the SHA pattern's case handling. The fix reads the backticked form as a run, never reads an all-digit token as a SHA, and matches SHAs case-insensitively (normalized for the matching, reported as written); each reproduction was pinned as a failing test before the fix.

## 2026-12-03 — the mutant sweep runs one exec per chunk (#958, unblocked by the Sprites stack)

With the Sprites stack merged, the sweep's exec runs launched-and-polled: no
request carries the sweep anymore, so the transport stall the live runs
recorded — the exec's stream ending without its exit marker while the
controller waited out its whole budget — cannot recur, and a fake whose exec
goes silent after the baseline bytes confirms the new shape. What remained of
the issue was the loss shape, reproduced on main before this change: the
one-exec sweep's exception propagated out of `bridge.sweep`, so one group's
silent exec lost every verdict in the plan and the plan's whole wall with it.

The fix is the issue's chunking alternative: the sweep now runs the group's
baseline as one exec and each mutant as its own, each bounded at its own floor
(the scoped run's `timeout`, the copy's staging slack, the edit's clock, the
exec's framing), so a dead or hanging exec costs its mutant one named
inconclusive verdict — never the group's other mutants, never the rest of the
plan. A failed chunk is retried once (the issue's retry): the chunk scripts are
stateless, so the retry re-stages its own fresh copy and re-applies the
mutation deterministically; a second failure names the mutant, and the other
mutants' chunks still run. The inactivity-timeout shape was not taken: these
scripts are quiet by design (a run's tag prints only when the run ends), so an
output-growth window short enough to bound a hang would have to exceed one
run's own wall to avoid killing healthy sweeps — a bound the chunk budget
delivers without teaching the new poll machinery to watch the command's output
file. A failed baseline chunk is retried once too, and after a second failure
the group is inconclusive named, with the wall left for the groups that can
still produce evidence. The per-chunk floors sum a little above the old
per-group formula — each exec carries its own framing slack — still bounded by
the pass's wall budget. The chunked scripts and parsers are pinned in
`test_bridge_runs.py`, each #958 pin failing on the reverted shape; recorded as
D114.

## 2026-12-03 — the sweep chunks' fix round (the attempts cannot collide; the endings are named apart)

The review round on the chunked sweep found the retry able to start while the
attempt it retries still runs in the guest — the budget's expiry raises to the
controller, it does not stop the detached command — with both attempts staging
one shared scratch root and index, where a half-written copy could read as the
retry's verdict. Each attempt now builds its copy under its own
attempt-suffixed scratch root and index (`stage_copy_steps`' `slot`), each
attempt's verdict is read only from that attempt's own exec answer, and the
residue is named in D114: the hung attempt keeps consuming the guest until its
own `timeout -k` bounds end it — no guest-side kill, and no inactivity timeout,
is added here.

The chunk endings are also named apart, on the grounding pass's own failure-note
convention: an exec that raised twice carries the last error's text, a reply
that named no tag says so, and a retry the remaining wall could not fit says
that — with a pin for the wall re-check (a first attempt that fails with too
little wall left starts no second exec) and the failed-baseline gate's
bridge-level pin restored (a failing baseline runs no mutant's chunk at all).
Each new guard's mutant was run and died on its pin: the shared-path shape, the
disabled wall re-check, the removed baseline gate, and the dropped error text
each fail their own test. Recorded as D114's update.

## 2026-12-03 — the grounding pre-pass scopes each command to what is under review, and says which it ran over (#973, parity slice 5, the scoping half)

The grounding pre-pass ran the repo's declared lint, type and test commands exactly as the workflows write them — over the whole tree — and said so nowhere: a hit anywhere in the repo reached the lenses whether or not the diff touched it, and on #661's live run two lenses spent turns on a failing test the diff had nothing to do with. This slice ports the grounding skill's step 2: each command whose own CLI takes the file list in the whole-tree form (`ruff check .`, `ruff format --check .` — the table's only entries; a bare `ruff format .` reformats rather than checks and stays untabled) is rewritten to the pull request's changed files of the types the tool covers, a tool with no changed file of those types is named as not run for lack of one, and every other command — mypy's repo-config scope, pytest's workflow-named directories — runs exactly as written. The rewrite keys on the segment it rewrites, not the command's classified tool, so a chain's later scoping segment scopes by its own tool's types.

Each command's line in the evidence block and the coverage lines now says "(ran over the changed files)" or "(ran over the tree)", and a tree run's failing output has its `path:line:`-shaped lines on changed paths marked `[changed]`, so a hit on the change reads differently from the tree's pre-existing noise. The pass still runs once per review through the shared memo; the wall budget, per-command bounds and the bridge's run path are untouched. Offline only: the rewrite, the block rendering and the coverage lines are pure functions, every new guard names a mutant that kills it, and each mutant was run and killed. The routing half of the slice (which lens receives which family's hits, and the lens prompt's one sentence on tool hits) rides above this PR in the stack.

## 2026-12-03 — the grounding pre-pass routes each family's hits to the lens that owns it, and the lens prompt treats a tool hit as input (#973, parity slice 5, the routing half)

The grounding block's own text said a hit is evidence for the lens that owns its family, but nothing mapped a family to a lens: one block went to every lens's first turn whole, and on #661's live run a failing test unrelated to the diff reached all five lenses, two of which spent turns on it. This half ports the grounding skill's step 3 and the review command's grounding step: `FAMILY_LENSES` copies the skill's table reduced to the families the pass runs (lint grounds checking-idioms-and-consistency and reviewing-naming-and-readability; types ground tracing-correctness-and-invariants and hunting-silent-failures; tests and coverage ground reviewing-test-quality), the owning lens receives its family's output tail — the service's rendering of the skill's per-lens evidence bundle — and every other family shows the command and exit only, with one sentence saying the owners received the output. A lens the table does not name (the hygiene lens, or any lens an `eval-run --lenses` list forces) is a non-owner. The pass still runs once per review through the shared memo; routing changes what each lens's block renders, never what runs, and each lens's block stays within the evidence cap with the cut named.

`_EXECUTION` gains one sentence in the same paragraph slice 3 edited, worded from the skill's step-4 table and its check-every-hit-against-the-diff discipline bullet: a tool hit in the block is input, never a finding on its own authority; report it only when you independently agree the flagged code is wrong, and cite the tool and rule id as evidence; and check every hit against the diff before reporting it. The issue's stricter clause — do not report a hit on a path the diff does not touch — is not ported: the skill's wording supports checking each hit against the diff, not a categorical prohibition, so the clause went to the PR's suggestions list instead of the diff. Offline only, with the routing mutants run and killed; the prompt's effect on model behavior is the owner's post-merge live check on the #961 fixture.

## 2026-12-03 — the scoping rewrite stops handing the tool deleted paths, and keeps the repo's exclusions authoritative (D111, fix round 1)

The round-1 review's two Majors, both in the rewrite. The diff's changed paths include deletions — a deletion's `diff --git` names its old side — so a PR deleting any `.py` file turned the scoped `ruff check` red with an E902 I/O error for the missing file: a hit that is the deletion itself, labelled as the change's lint. The rewrite now takes an `exists` predicate (the bridge's `head_files`, the head tree the commands run in) and drops a path it rejects; a diff of only deletions leaves the tool nothing to check, named as such. And ruff lints a file passed on the command line even when the repo's own `exclude` names it, unless `--force-exclude` is set, so touching a vendored or generated path the repo deliberately excludes would have surfaced exactly the noise the repo silenced — the rewritten command now carries `--force-exclude`, not doubled when the workflow already has it. Each fix's mutant run and killed.

## 2026-12-03 — the scoped run relativizes to the step's working directory, bounds its file list, and marks cwd-relative hits (D111, fix round 2)

The launch brief's round on the scoping head, four correctness fixes to the scoped run. A `working-directory:` step's `cd` prefix made the rewrite hand the tool repo-root-relative paths from a directory that does not hold them — `cd pkg && ruff check pkg/a.py` asks ruff for `pkg/pkg/a.py`, an E902 for a file that does not exist there; the rewrite now relativizes the changed files to the directory the scoping segment runs under and drops the ones outside it, a step whose directory holds none named as the not-run result. The scoped file list is bounded by length: the rewritten command rides in one `/bin/sh -c` argv string and one exec request's query parameter, and an over-long list would fail the exec the boundary does not catch and cost every lens its grounding, so a list that does not fit falls back to the tree run with the fallback named in the evidence block and the coverage lines like the command cap. The untokenizable-segment fail-open's pin moved into this layer (it had landed in the stacked PR's commit). And the `[changed]` marking now matches cwd-relative paths too, read from the command's own `cd` text, so a tree run under a `working-directory:` step marks its hits. Each new guard's mutant run and killed.

## 2026-12-03 — a never-executed fallback keeps its own not-run note, and the `cd` walk stops at the segment it serves (D111, fix round 3)

The reviewer's round on the round-2 head. A bound-fallback command the pass never executed — the wall budget spent before it, a lost runner — carried the fallback's note instead of its own, so the gap named "the changed-file list did not fit the command bound" for a command that never ran anywhere; the run's own reason stands when the command did not run, and the fallback's names only a command that actually fell back to the tree. And the `cd` walk counted the last target instead of the directory accumulated up to the segment it serves — `cd pkg && cd sub && ruff check .` runs ruff from `pkg/sub`, not `sub`, and the last-target reading dropped every changed file the walk's directories hold — and counted `cd`s that come after the check segment, which change the directory for what follows the check, not for the check's own output paths; both the scoping rewrite and the `[changed]` marking now accumulate `cd` targets only up to the segment they serve. Each fix's mutant run and killed.

## 2026-12-03 — an unresolvable working directory runs the command as written, and the scoped file list rides behind an end-of-options separator (D111, fix round 4)

The reviewer's round on the restacked head. A `cd` the pass cannot resolve to a repo-relative prefix — an unexpanded shell variable, a parent walk (`..`), an absolute path — came back as the false not-run "no changed .py, .pyi file to check": a statement handed to every lens about changed files that exist, and a scoped run dropped that the workflow's own command would have run over the tree. The unresolvable shapes now leave the directory unknown and the command runs exactly as its workflow wrote it — the pre-slice behavior; an uninterpolated `${{ }}` target never reaches the scoping at all, named unreproducible upstream. And the rewritten command's file list now rides behind `--`: a pull-request-controlled path named like an option (`--config=x.py`) was parsed by ruff as the option it names — a CLI error instead of a lint run — verified against the real ruff the repo pins. Each fix's mutant run and killed.

## 2026-12-03 — the separator is placed once, ahead of the files, and a home-relative working directory joins the unresolvable shapes (D111, fix round 5)

The reviewer's round-4 advisories on the rebased head. A workflow whose own whole-tree form already carries the end-of-options separator (`ruff check -- .`) grew a second one behind the flag — `ruff check -- --force-exclude a.py` — which makes ruff read the flag itself as a path: an E902 reported as the change's lint, with the repo's exclusions unenforced; the pre-file tokens' separators are stripped and exactly one is re-placed ahead of the file list, flag first. And the unresolvable predicate gains home-relative targets (`cd ~/w`), the same false-not-run shape as an absolute path. The separator test's dead exclude setup is dropped and its docstring narrowed to the separator. Each fix's mutant run and killed.

## 2026-12-03 — the routed block's clean run ends at its exit line, and the owners sentence names a delivery that happened (D112, fix round 1)

The round-1 review's Major: the per-lens rendering refactor dropped the old renderer's clean-run early return, so a family's clean run appended its passing output — pytest's pass summary — or a "(no output captured)" note to the exit line, spending the block's evidence budget on output that says nothing and contradicting the README's "each clean run's exit". The early return is restored. The review's Minor: the owners sentence was keyed on the families the lens owns, not on the families whose tails exist to hand anyone, so over an all-clean run it claimed a delivery that did not happen; it now appears exactly when some family the lens does not own failed with output. The skill's pass-along-to-the-nearest-lens clause stays unported (the issue gives non-owners exit lines only) and is the PR's suggestion. Each fix's mutant run and killed.

## 2026-12-03 — an orphan family's tail is passed along to the lens nearest it, and the owners sentence's delivery is checked against the review's selection (D112, fix round 2)

The launch brief's round on the routing head. The owners sentence said a family's output tail "went to the lenses that own them" without knowing who was selected: a failing family whose owning lenses the review did not select had its tail reach no lens, with no gap named. The review's selection now rides the shared grounding memo (`SharedGrounding.lenses`, set by the coordinator from the review's planned lens names), and the skill table's trailing note is ported rather than the tail dropped: a failing family no selected lens owns is passed along, in full, to the selected lens nearest it — the nearest family in the pass's own family order a selected lens owns, ties to the earlier family — or to every selected lens when none of them owns any family, with the pass-along named in the block and the note's own never-a-finding-on-its-own-authority clause attached. The owners sentence appears only when the family it names was actually delivered to a selected owner; a render that does not know the selection (a direct single-lens call) assumes the table's own lenses, as before. The entry's "security families" is corrected to the singular. Mutants dropping the nearest-lens assignment and the degenerate pass-along each run and killed.

## 2026-12-03 — the degenerate pass-along's sentence says what actually happened to the tail (D112, fix round 3)

The reviewer's round on the wording fix: the `degenerate` guard survived the opposite-direction mutant because the nearest-lens test never asserted its wording positively — a forced-True mutant would have an ordinary nearest-lens orphan block falsely say no selected lens owns any family. The nearest-lens test now asserts "passed along to the lens nearest it" in the positive, a mixed selection's non-owner block asserts it carries no orphan sentence at all, and the guard's two mutants — forced to "nearest" and forced to "every lens" — are each run and killed by the wording they contradict.
