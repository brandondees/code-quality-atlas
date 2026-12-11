# Plan: scale the reviewer out with demand

**Status: proposed 2026-12-11. Slice 0 (§5) is built in the PR that adds
this plan (D1221), slice 1 in #1222 (D1222), slice 2 in #1223 (D1223). The runner shape (§4, Q1)
waits on Brandon's choice; slices 1 and 2 do not depend on it.**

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

## 4. The runner: three shapes (Q1, Brandon's choice)

The worker's runner is already a seam: `service_run.make_runner` returns
`run(event, cancel) -> ReviewRun`, and the worker threads do not care
how the review runs. A new runner can replace the local child process.

**A. One ephemeral Fly Machine per review (recommended).** When a worker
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

**B. A fixed worker pool with an external queue.** Move the queue into a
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
3. **The off-box runner (Q1).** Under shape A: a `MachineRunner` behind
   an operator switch (`ATLAS_REVIEW_RUNNER=machine`, default `local`),
   the private job endpoint, the worker app's `fly.worker.toml`, and the
   boot-time reconcile. Deploying it needs Brandon's OK, since it changes
   what is billed.
4. **Shrink the coordinator.** Once no review child runs on it, the
   coordinator can go back to `shared-cpu-1x` with 1 GB, and
   `wait-idle` no longer has to hold deploys, because a coordinator
   restart does not stop a review.

## 6. Open questions

- **Q1 — the runner shape** (§4). Recommended: A.
- **Q2 — the review Machine's size.** Proposed: `shared-cpu-2x` with
  2 GB by default, and a larger size above a diff-size threshold. The
  threshold is not measured yet; #1093 is the one data point.
