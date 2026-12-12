# Plan: scale the reviewer out with demand

**Status: proposed 2026-12-11. Slices 0-2 (§5) are built and merged
as #1221 (D1221), #1222 (D1222), #1223 (D1223), and deployed on
2026-12-11 (release v50). Q1 is
answered: Brandon chose shape B, a worker pool with an external queue
(2026-12-11). §7 is that design. Q2 is answered: the Managed Postgres
Developer plan (2026-12-11). §7.5 slice 1 is merged as #1225 (D1225),
switched off. Slices 2 and 3 were merged into one on 2026-12-11 (§7.2).
The Developer cluster exists and is attached (2026-12-11), with both
switches still off. Slice 3 is done: the worker loop is D1230 and the
per-job inputs listener (the "token endpoint") is D1232, both switched
off. Slice 4 is built: the pool scaler (`service_pool.py`),
`fly.workers.toml` and the runbook `atlas_reviewer/deploy-workers.md`,
inert until the worker app exists. Slice 5 (production) needs
Brandon's OK.**

Brandon asked on 2026-12-11 for "a way to do horizontal scaling based on
demand", after three incidents on the webhook service in one day.

## 1. What went wrong

The service (`fly.service.toml`) is one `shared-cpu-1x` Fly Machine. One
Python process does everything: it answers GitHub's webhooks, reads
GitHub to admit them, keeps the queue on the `/data` volume, and starts
one review child (`python -m atlas_reviewer agentic-review`) per running
review, up to `ATLAS_REVIEW_CONCURRENCY`. The lenses themselves run in
Sprites, but each child's orchestration, memory included, is on this
Machine.

1. **Memory.** PR #1093's review child was OOM-killed at 830 MB on the
   1 GB Machine (D1220). The Machine was scaled to 2048 MB by hand.
2. **A restart dropped a `/atlas review` comment.** While the Machine is
   down GitHub's delivery fails, and GitHub does not redeliver a failed
   delivery on its own (`deploy-service.md`, "Cost").
3. **CPU starvation dropped another one.** Two concurrent gentle-ember
   reviews held the one shared vCPU. The comment handler's head read ran
   past the handler's 8-second read budget (`_READ_BUDGET_S`), so the
   comment was ignored with `head-read` and nothing was queued.

The common cause: review work and webhook intake share one process, one
CPU and one memory limit, and the only way to accept a request is to
finish its GitHub reads inside GitHub's 10-second window.

## 2. What we are solving for

- **No request is lost.** A delivery GitHub sent is reviewed or refused
  with a recorded reason, across restarts and under load.
- **Intake is isolated from review work.** No number of running reviews
  slows the webhook handler.
- **Capacity follows demand.** More concurrent reviews use more
  machines; no reviews use no review machines.
- **Spend stays bounded.** The existing caps (per-review ceiling, the
  repo's daily budget, `ATLAS_REVIEW_CONCURRENCY`) still bound it, and
  idle cost does not grow.

## 3. What has to stay single

The `/data` volume holds the queue (`service_queue.Board`), the post
ledger, the round logs, the daily spend, the installation store and the
Sprite ledger. A Fly volume attaches to one Machine. Running two copies
of today's process would give two queues, two dedupe sets and two
budgets. So the **coordinator** (intake, queue, posting, budgets) stays
one small Machine, and only the **review runs** scale out. That keeps
every single-writer invariant the queue already proves, and it moves the
part that needs CPU and memory off the coordinator.

## 4. The runner: three shapes (Q1, decided: B)

The worker's runner is already a seam: `service_run.make_runner` returns
`run(event, cancel) -> ReviewRun`, and the worker threads do not care
how the review runs. A new runner can replace the local child process.

**A. One ephemeral Fly Machine per review (recommended at first, not
chosen).** When a worker
claims a job, the coordinator creates a Machine through the Machines API
in a separate app, sized to the review, with `auto_destroy` and no
restart policy. The Machine runs the same image's review command and
exits; the coordinator holds the job until it does.

- *Demand-shaped by construction:* N claimed reviews are N Machines, 0
  reviews are 0 Machines. `ATLAS_REVIEW_CONCURRENCY` stays the cap.
- *Cost:* Fly's pricing (https://fly.io/pricing.md, read 2026-12-11)
  lists `shared-cpu-2x` with 512 MB at $0.0061 per hour and extra RAM at
  $6.00 per GB per month (about $0.0082 per GB-hour). A 2 GB
  `shared-cpu-2x` review Machine is about $0.019 per hour, so a 40-minute
  review is about $0.013 of compute. Nothing is billed between reviews
  except the stopped-Machine rootfs charge, which `auto_destroy` avoids.
- *Sizing:* the coordinator already measures the diff (D1163). A large
  diff can get a larger Machine, which is what #1093 needed.
- *What crosses the boundary:* the child reads `event.json`, the round
  log and its environment, and writes `draft.md`, `events.jsonl`,
  `stderr.txt`, the round log and the Sprite ledger. The worker Machine
  fetches its inputs from, and returns its outputs to, the coordinator
  over Fly's private network (`.internal`, not the public listener),
  authenticated by a random per-job token. The tenant model key and the
  installation token travel that way too, never in the Machine's config,
  which anyone with the org token can read.
- *Cancel and deadline:* the coordinator sends the Machine SIGTERM
  (the same stop the local child gets, which deletes its Sprite), then
  stops it after the cleanup wait.
- *Restart:* a coordinator restart no longer kills running reviews.
  On boot it lists Machines tagged with a job key and reattaches or
  stops each one, so none is orphaned.
- *New risk:* Machine create latency (seconds, against reviews of
  minutes) and Machines API availability. Today a child that fails to
  start settles its job as failed, and only a later delivery queues the
  head again. A failed create should leave the job queued for a retry
  instead, which the runner and the queue do not do yet.

**B. A fixed worker pool with an external queue (chosen, 2026-12-11).**
Move the queue into a
managed store (Postgres or Redis) and run N worker Machines that Fly
autostarts and autostops with queue depth. This is the textbook shape,
but every piece of `/data` state the queue's dedupe, supersede and spend
logic depends on would have to move, and it adds a monthly managed
dependency. It earns its cost only past one coordinator's limits, which
are far above two repositories.

**C. One bigger Machine.** Move the single Machine to a larger size.
Simplest, and a valid stopgap, but not horizontal: memory and CPU are
still shared, so the incidents in §1 move further out rather than away.

## 5. Slices

0. **Stopgap, no new infrastructure (built with this plan, D1221).**
   The review child runs at the parent's niceness plus 10, so the handler's threads win the
   vCPU over review children, which fixes incident 3 while reviews still
   run on the coordinator. `fly.service.toml` says 2048 MB, so the next
   deploy keeps the memory fix instead of reverting to 1024 MB.
1. **A durable intake inbox (built, D1222).** The handler verifies the signature,
   writes the delivery to an fsynced inbox on `/data`, and answers 202 at
   once. An intake thread admits inbox entries with the existing logic,
   with a read budget that is no longer tied to GitHub's 10-second window
   and with retries on a read that times out. A slow GitHub read no
   longer drops a request.
2. **Redeliver what a restart missed (built, D1223).** On boot, the coordinator lists
   the App's recent webhook deliveries (`GET /app/hook/deliveries`, App
   JWT) and asks GitHub to redeliver any that failed while it was down
   and never succeeded later (`POST /app/hook/deliveries/{id}/attempts`).
   This closes incident 2.
3. **The worker pool (shape B).** Sliced in §7.5. Creating the store and
   the worker Machines needs Brandon's OK, since it changes what is
   billed.
4. **Shrink the coordinator.** Once no review child runs on it, the
   coordinator can go back to `shared-cpu-1x` with 1 GB, and
   `wait-idle` no longer has to hold deploys, because a coordinator
   restart does not stop a review.

## 6. Open questions

- **Q1 — the runner shape** (§4). Answered 2026-12-11: B.
- **Q2 — the store's plan** (§7.1). Answered 2026-12-11: Managed
  Postgres Developer ($4 per month). Basic ($38) stays the fallback if a
  paused store's wake proves too slow.
- **Q3 — the worker size and pool size** (§7.3). Proposed:
  `shared-cpu-2x` with 2 GB, a pool of 4. The memory a large diff needs
  is not measured yet; #1093 (830 MB at the kill) is the one data point.

## 7. Shape B: the design

### 7.1 The store

Fly Managed Postgres (https://fly.io/pricing.md, read 2026-12-11). The
Developer plan is $4 per month: two shared-1x 256 MB members with
failover, 1 GB of storage growing to 5 GB included, a daily backup with
no point-in-time restore, at most 20 client connections, and it pauses
after 15 minutes without a client and wakes on the next connection in
about 8 seconds, at most 15 (Fly changelog, 2026-11-23). Basic is $38
per month: always on, with connection pooling and point-in-time restore.

In practice the store does not pause while the service runs: the
coordinator keeps one connection open (the queue's), and any open client
connection keeps a Developer cluster awake. The price is flat, so that
costs nothing extra. A wake happens only when the coordinator reconnects
after a dropped connection or a restart, and since D1222 the webhook
handler answers from the local inbox, so a wake delays admission by
seconds and never holds a GitHub delivery open.

Connections: the coordinator holds one per store it opens (the queue,
and the run dispatch with slice 3, so at most two; §7.2), and
each worker holds one while it runs. With a pool of 4 that is at most
six of the plan's 20, whatever `ATLAS_REVIEW_CONCURRENCY` is: the
coordinator's threads share each store's one connection.

Postgres over Redis: the queue's rules are relational (a unique key per
repository, PR and head; a pending head per PR; a supersede that must be
atomic with the claim), and `SELECT ... FOR UPDATE SKIP LOCKED` gives a
safe multi-worker claim without another dependency. The client library
is `pg8000` (D1225; psycopg's LGPL-3.0 fails the license gate).

### 7.2 What moves into the store

Everything two Machines must agree on:

- **The queue** (`service_queue.Board`): jobs, the dedupe set, the
  current head per PR, the pending follow-up, reruns. The claim becomes
  a row lock with a lease: a worker holds a job while it renews
  `lease_until`; a job whose lease lapses goes back to `queued`, which is
  what `_RELOAD` does today for a crashed process.
- **The Sprite ledger**, so a runner a worker could not verify gone
  still has a record a sweep reads after that worker's Machine is gone.
  Today the service carries each run's ledger into
  `<state>/runners.ledger` when it drops the run directory
  (`carry_runner_ledger`). *Superseded by D1230:* the worker streams
  the run's ledger file to the coordinator with the other run files, so
  the existing carry reaches the existing ledger and there is no
  separate Postgres ledger.

Revised 2026-12-11, after slice 1: three things this list first named
stay on the coordinator, because only the coordinator touches them once
posting stays there (§7.4).

- **The post ledger** is read and written only by the post step.
- **The daily spend** is checked at admission and recorded at settle
  (`DailySpend.record_once`, after the review child ends), both on the
  coordinator; the worker returns the run's committed spend with its
  result, and the coordinator records it as it does today.
- **The round log** (D74) is read by the review child through
  `--round-log`. The coordinator puts the pull request's prior rounds on
  the job when a worker claims it, and the worker returns the new round
  with its result; the coordinator appends it. A worker never holds
  another pull request's log.

So slice 2 has no consumer before workers exist, and it is folded into
slice 3, which builds the round-log hand-off and the spend hand-back
with the worker loop that needs them (and, as D1230 built it, the
Sprite ledger hand-back in place of a Postgres ledger).

The installation store (S10's encrypted records) and the inbox stay on
the coordinator's volume: only the coordinator reads them.

### 7.3 The workers

A second Fly app, `atlas-reviewer-workers`, from the same image, with N
pre-created Machines (proposed 4) that are stopped when idle. A stopped
Machine bills only its root filesystem ($0.15 per GB per month). A
running `shared-cpu-2x` with 2 GB is about $0.019 per hour, so a
40-minute review is about $0.013 of compute.

A worker loop: claim one job, run the existing review child
(`service_run`) against it, write the result back, repeat; after 60
seconds with nothing to claim, exit, and the Machine stops. That holds
only if the worker Machines are created with restart policy `no` (or
`on-failure`): a Machine whose policy restarts it after any exit would
never stay stopped, and would bill while idle. `fly.workers.toml` and
the Machine creation in slice 4 set it explicitly.

Secrets stay split as D48 split them. Workers hold the model key and
the Sprites token. The GitHub App private key stays on the coordinator:
a worker asks the coordinator for the job's read-only installation token
(and a tenant model key, on a tenant-path run) over Fly's private
network, authenticated by a per-job secret stored with the job. That
secret is valid only for its job while the job's lease is live: it stops
working when the lease lapses or the job finishes, and the endpoint
mints a token for that job's repository alone, never an
installation-wide or pool-wide credential, since the worker has just
run a review of untrusted pull request content.

### 7.4 Scaling with demand

The coordinator scales the pool itself, with no extra app: whenever the
queue has more claimable jobs than running workers, it starts stopped
worker Machines through the Machines API, up to the pool size and
`ATLAS_REVIEW_CONCURRENCY`. Workers stop themselves when idle (§7.3), so
scale-in needs no call. `fly-autoscaler` (github.com/superfly/fly-autoscaler)
does the same from a Prometheus metric, but would need the queue depth
exported and a third app; the coordinator already knows the depth.

Posting stays on the coordinator: a worker writes the finished report to
the job row, and the coordinator's post loop sends it, as the worker
thread's post step does today.

### 7.5 Slices

1. **Store and schema, behind a switch.** A Postgres driver, a schema migration
   runner, and the `Board` saving through a store, with a Postgres store
   chosen by `ATLAS_QUEUE_BACKEND=postgres` (default `file`). The `Board`
   tests run against both backends, the Postgres one against a real
   server in CI. Nothing is created in production. Built as D1225: the
   queue is one versioned row for now, and the per-job lease of §7.2
   comes with slice 3. The driver is `pg8000`, not psycopg: psycopg is
   LGPL-3.0, which the CI license gate refuses.
2. *(Folded into slice 3, see §7.2.)*
3. **The worker loop and the token endpoint**, runnable locally against
   a local Postgres: per-job claims with leases, the round-log hand-off,
   the spend hand-back and the Sprite ledger hand-back. The worker loop is
   D1230: one leased `atlas_runs` row per review, with the run's files
   (draft, events, stderr, Sprite ledger, round log) streamed back into
   the coordinator's run directory. That carries the spend (the draft's
   cost line and the progress records) and the Sprite ledger through the
   coordinator's existing readers, so no separate Postgres ledger is
   needed. The token endpoint is D1232: the coordinator serves each
   run's token, tenant credentials, limits and funding choice on a
   private listener, keyed by the run's submit token, so the earlier
   refusals are lifted.
4. **The pool scaler and `fly.workers.toml`**, with the runbook. Built as D1238.
5. **Production**, on Brandon's OK: create the Developer cluster and the
   worker app, set the switch, and watch one review end to end.
6. **Shrink the coordinator** (§5, slice 4).
