# Deploy the webhook service on Fly.io

One always-on Machine receives GitHub App webhooks and posts one COMMENT
review per commit. This is a second app from the one-off controller in
[`deploy-fly.md`](deploy-fly.md). That app stays without a public service
and without a standing Machine. Decision: D53 in
[`docs/open-questions.md`](../docs/open-questions.md).

Nothing in this repository creates the app, sets a secret, or turns on the
GitHub App webhook. The commands below are what an operator runs, from a
trusted machine, with a token scoped to the Fly org `personal`.

## What is committed

| File | Role |
| --- | --- |
| [`fly.service.toml`](../fly.service.toml) | App `atlas-reviewer-service`, HTTP on 8080, `auto_stop_machines = "off"`, `auto_start_machines = false`, one `shared-cpu-1x` Machine with 2048 MB (since 2026-12-11, D1220), and a 1 GB volume at `/data` for the queue and the post ledger |
| [`docker-entrypoint.sh`](docker-entrypoint.sh) | `serve` runs `python -m atlas_reviewer.service`. Any other argument stays the one-off CLI |
| [`Dockerfile`](../Dockerfile) | The same image as the one-off controller. It does not publish a port by itself |

`fly.toml` is not this app. Do not `fly deploy` it for the webhook. A plain
`fly deploy` in the repo root reads `fly.toml` and would release the
one-off app.

## Cost

Fly's pricing page (https://fly.io/docs/about/pricing, read 2026-11-12)
prices Machines in `iad` and `ewr` as its lowest regions, for 30 days of
continuous runtime. `shared-cpu-1x` with 1 GB of RAM is $6.70 per 30 days.
When this was written the Machine was `shared-cpu-1x` with 1024 MB, the
same memory as the one-off review Machine, so that row was the compute
cost while it stayed up.
**Update (2026-12-11):** the Machine runs with 2048 MB since a review
child was OOM-killed at 830 MB (D1220). Fly's pricing page
(https://fly.io/pricing.md, read 2026-12-11) lists `shared-cpu-1x` with
256 MB at $2.19 per month and extra RAM at $6.00 per GB per month, so
2048 MB is about $12.69 per month of compute. `fly.service.toml`'s `[[vm]]`
says 2048 MB so a deploy keeps that size rather than reverting it.
A stopped Machine is billed $0.15 per GB of its root filesystem per month.
This image's root filesystem size is not measured here. The queue volume
is 1 GB, which that page prices at $0.15 per GB per month, so $0.15 per
month on top of the compute.

The alternative, Fly Proxy auto-stop and auto-start, was not chosen.
GitHub closes a webhook delivery that has no 2xx within 10 seconds and
does not redeliver it on its own
(https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks
and
https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries,
read 2026-11-12). Fly's configuration reference says `auto_stop_machines =
"off"` means Fly Proxy does not stop the Machine, and that auto-stop and
auto-start should both be enabled or both disabled
(https://fly.io/docs/reference/configuration/, the `http_service` section,
read 2026-11-12). That reference does not bound a cold start under 10
seconds. The standing Machine is what can answer inside GitHub's window.

## Secrets

Names only. Values stay out of the checkout, the command line, and this
file. Put them in a file outside the repo, mode 0600:

```text
ATLAS_GITHUB_APP_ID=
ATLAS_GITHUB_APP_PRIVATE_KEY=
ATLAS_GITHUB_INSTALLATION_ID=
ATLAS_GITHUB_APP_SLUG=
ATLAS_GITHUB_WEBHOOK_SECRET=
ATLAS_SPRITES_TOKEN=
ATLAS_OPENROUTER_API_KEY=
# Sprites 2 beta (optional): setting the backend selects the beta
# organization's adapter; its token is that organization's own, never the
# Sprites 1 one above.
ATLAS_SPRITES_BACKEND=
ATLAS_SPRITES2_TOKEN=
ATLAS_ALLOW_LIVE_INFERENCE=1
ATLAS_SERVICE_PROVIDER=openrouter
ATLAS_HEAD_CHANGE_POLICY=keep
ATLAS_HEAD_CHANGE_CANCEL_FRACTION=0.5
ATLAS_REVIEW_COMMAND_LOGIN=
ATLAS_REVIEW_REQUEST_LOGINS=
ATLAS_OTEL_ENDPOINT=
ATLAS_OTEL_HEADERS=
ATLAS_OTEL_EXPORT_BODIES=
# The periodic self-test (default every 21600 s, first run 120 s after
# boot; 0 turns it off). See "The periodic self-test" below.
ATLAS_SELF_TEST_INTERVAL_S=
ATLAS_SELF_TEST_FIRST_DELAY_S=
```

`ATLAS_GITHUB_WEBHOOK_SECRET` is new. It is the App webhook secret, at
least 16 characters, and the same value is set on the GitHub App. The
private key may be one line with literal `\n` sequences. The service
refuses to listen without the webhook secret, the three `ATLAS_GITHUB_APP_*`
values and `ATLAS_GITHUB_INSTALLATION_ID`, and, for the default `openrouter`
provider, `ATLAS_ALLOW_LIVE_INFERENCE=1`.

`ATLAS_REVIEW_COMMAND_LOGIN` is a setting, not a secret: it names the
default requester. The default requester policy is the repository's
owner — the payload's `repository.owner` login on a user-owned repo,
compared without case — and this setting replaces that default with one
login, compared without case. A repository can carry its own policy in
the `review_requesters:` line of its default-branch `REVIEW.md`
(D1055, issue #1052), which replaces the default when present and
usable;
entries are `owner`, `permission:<write|maintain|admin>`, `user:<login>`
and `team:<org>/<slug>`, and a line that is unusable in any way falls
back to the default whole, never to a partial list. The `permission:`
entries are decided with a collaborator-permission lookup under the
handler's shared read budget; `team:` entries and `owner` on an
org-owned repository match no one until the App holds Organization
Members: read, which is today's behavior there, not a widening.

`ATLAS_REVIEW_REQUEST_LOGINS` is a setting, not a secret: it names the
decoy login or logins -- comma-separated GitHub logins -- that stand in
for the App on the native trigger (issue #1052). A GitHub App cannot be
requested as a reviewer or assigned to a pull request, so GitHub never
sends a `review_requested` for the App itself; a real user account
standing in for it is what people request or assign. Unset, the native
trigger is off and the comment trigger is the only way to ask. A
repository adds team identities with the `review_request_teams:` line
of its default-branch `REVIEW.md` (`<org>/<slug>` entries, matched
from the payload alone, with no membership lookup: the `requested_team`
slug against an entry's slug, and the repository's own owner against
its org), and may restrict which
of the two native actions apply with `review_request_actions:`
(`review_requested`, `assigned`; both by default). The native trigger
runs the same requester gate the comment trigger does -- the
`review_requesters:` policy decides on the delivery's `sender`, who
clicked the control -- re-reads the pull request's current state and
draft flag with the read's answer authoritative, and dedupes with the
comment trigger through the same queue, so a comment and a request on
the same head produce one review. The App's own bot login and every
configured decoy login are dropped before any policy check, on either
trigger. After a successful post on the head a native request
triggered, the service removes the pending reviewer request with the
posting token (`DELETE` on the requested reviewers, the decoy login or
the configured team slug) -- best effort: a 404 or 422 is the request
already gone, any other failure is recorded on the telemetry only, and
a refused or failed review removes nothing, so the pull request keeps
showing the request was not served. Assignments are left alone:
removing one needs an `issues: write` grant the posting token does not
hold, and an assignment is not a pending state. The identity survives
the queue's other answers too: a native re-request of a head the queue
already holds attaches the identity to the still-active job, whose own
post removes the pin; a re-request of a settled head goes to the
remover directly, which fires only when the poster has that head's
review recorded as posted. Left deliberately unplumbed, each named: a
stale re-request (a superseded head — a newer head owns the pull
request's review queue), a head held as a pending follow-up by the
keep policy (its follow-up posts without the identity), and a full
queue — the delivery is refused with 503 and nothing is stored, and
GitHub does not redeliver failed deliveries on its own, so the request
is served only when it is redelivered — by hand, or by a configured
redelivery script — after capacity returns.

The OpenInference export settings ride the same non-secret route into
the review child: when `ATLAS_OTEL_ENDPOINT` is set on the Machine (with
`ATLAS_OTEL_HEADERS`, and `ATLAS_OTEL_EXPORT_BODIES` for span bodies),
the child's environment allowlist carries the three through, so an
agentic review exports its spans to the Phoenix endpoint (D105's stack).
The endpoint and the bodies flag are settings; the headers value carries
the collector's credential — it belongs in the secret file, and the
service log scrubs the shapes it can leak as: the whole headers line,
each pair's value, and the scheme-stripped token an `Authorization`-style
value carries.

The child also receives the model settings when they are set on the
Machine. They are not secrets, and they do not belong in `service.env`.
`ATLAS_FUNDING_SOURCES` is one of those settings: a JSON array naming
the OpenRouter keys an operator review spends, in order. A source with
`"kind": "opencode-go"` is an OpenCode Go subscription instead (D1288):
it takes `name`, `key_env`, `model_filter` (one exact OpenRouter id) and
`wire_model` (Go's id for it), and no providers, ZDR flag or ceiling. List
it ahead of an OpenRouter source to spend it first. The key variables
that array names belong in the secret file. Unset, the
service keeps today's single `ATLAS_OPENROUTER_API_KEY` and today's
route. A source that refuses stays skipped until the process restarts,
and a restart probes it again, so a topped-up key is used on the next
start. `ATLAS_MODEL` selects the model. `ATLAS_PROVIDERS` is the
provider list.
`ATLAS_ALLOW_SAFETY_RETENTION` opts into provider retention.
`ATLAS_REQUIRE_ZDR` set to `false` turns off the zero-data-retention
requirement; unset keeps it on. `ATLAS_KEY_CEILING_USD` is the most the
OpenRouter key's own credit limit may be, and the review reads it.
`ATLAS_SERVICE_MODE` selects the child command: `agentic` (the default,
D70) runs `agentic-review`, whose review-wide limits derive from the
planned lens count under the per-review dollar ceiling (D68), and
`oneshot` runs the one-shot `review` command — D25's ceilings apply: 3
calls, $3, and 200,000 input tokens; an unknown value refuses to start the
service. `ATLAS_SERVICE_DEADLINE_S` sets the parent's wall clock around one
review child, 60 to 14,400 seconds. The default follows the mode:
oneshot keeps 1,200 seconds; agentic defaults to the 14,400-second
upper bound, because there the parent deadline is a backstop, not the
real limit — the child's own derived wall and D68's dollar ceiling are
what stop a review. A plan's derived wall can reach
`ATLAS_LENS_WALL_S × ⌈planned lenses ÷ pool⌉`; an explicit deadline
must cover the plans you expect (a value less than 90 seconds above the
child's *configured* wall refuses to start: the child needs that time to
write its draft), and at pool 1, plans of 13 or more lenses
exceed even 14,400 seconds — raise `ATLAS_POOL_SIZE` or lower
`ATLAS_LENS_WALL_S` for those, and a configured `ATLAS_REVIEW_WALL_S`
less than 90 seconds below that ceiling refuses to start, since no in-bounds deadline can
cover it. A review the parent kills at the deadline posts no review: the job fails,
the failure is a telemetry event, the status layer (issue #910) names the
deadline class on the pull request, and the child's own stop has already
destroyed its Sprite. Flipping either
setting on the running app is a separate, approved deploy step and is
not part of the change that introduces them; this runbook only names
them. The
agentic limit variables (`ATLAS_PER_LENS_CALLS`, `ATLAS_PER_LENS_USD`,
`ATLAS_REVIEW_CEILING_USD`, and the rest of `README.md`'s `ATLAS_*`
limit table) reach the
child when set on the Machine. The only GitHub credential the child
receives is still the read-only installation token the parent minted,
which includes issues read alongside the contents, checks, actions and
pull-request reads, so a child run with `--include-issues` holds a token
that can read issues; an optional read the token cannot serve is refused
by GitHub and recorded as a gap, never a crash. An installation that was
never granted checks, actions or issues read refuses the whole mint, so
the mint is retried once without those three, and later mints leave them
out (D1254): the review then runs without CI evidence or issue comments,
each named as a gap. Contents, pull-request and metadata reads stay
required.
The App private key, the webhook secret, and `FLY_API_TOKEN` stay in the
parent.

The App needs Pull requests set to read and write. The service's posting
token asks for `pull_requests: write` and no other write. The operator CLI
still asks for read only. After the permission change, accept it on the
installation that covers `brandondees/code-quality-atlas`.

The status layer (issue #910) runs on the same App credentials. Its
preferred mechanism is a check run at the reviewed head, which needs
`checks: write` — a permission the paragraph above does not grant, so the
first status update mints a token asking for it and, when that mint is
refused with a non-rate-limited 401, 403 or 404, when the minted token
comes back without the write, or when the check-run endpoints answer a
non-rate-limited 401, 403 or 404, the publisher degrades to its comment
path for the rest of the process and names the degradation once on the
telemetry; a rate-limited 403, a server-side mint error, an unreadable
mint response and a transport failure are that update's error, and the
next status update retries the tier. Granting `checks: write` on the App
(and accepting it on the installation, the way the pull-requests change
was accepted) keeps the check-run path up from the next service restart;
no setting changes with it. The comment path needs nothing new: it is the
same COMMENT-event review surface the posting token already serves.
When the App may not post a review at all -- the posting mint is refused
with a non-rate-limited 403, 404 or 422, the minted token comes back
without `pull_requests: write`, or the review endpoints answer a
non-rate-limited 403 -- the review is not retried (D1262). It is
published instead as a completed, neutral check run named
`atlas-reviewer review` carrying the review's own body, when the App
grants `checks: write`; else as an `atlas-reviewer/review` commit status
naming the finding count, when it grants `statuses: write`; else nowhere.
Each of those is its own mint, asked for only after the refusal. The
service log records a `review post refused` event naming the channel that
took the review (or `none`) and what each refused channel answered, and
carries the findings themselves unless the check run took them. Only a
refusal (a refused mint, a token without the write, or a non-rate-limited
403, 404 or 422) falls through to the next channel; a transient failure
of the check run stops there, so the count-only commit status never
stands in for a check run that could have carried the findings. The status
check, when the App grants `checks: write`, says the review finished but
could not be posted. A review a channel took settles done; one no channel
took settles failed. A bad App key (a 401 mint) is not degraded: every
channel's mint would fail alike.
The service never resolves review threads (the stale-thread report is
report-only, D99); resolving would take the GraphQL `resolveReviewThread`
mutation, which an installation token holding only
`pull_requests: write` is refused -- do not grant `contents: write` to
"fix" that without a decision.

The diff the inline comments anchor to is GitHub's comparison endpoint,
whose fine-grained permission is Contents read (docs.github.com,
"Permissions required for fine-grained personal access tokens", the
Contents table's compare row): the service mints the diff reads their own
installation token asking for `contents: read` -- already granted to the
App for the read token -- and the posting token's scope is unchanged.

Define `flyp` as in [`deploy-fly.md`](deploy-fly.md): the org token is
loaded into a shell variable, and each `flyp` command exports
`FLY_API_TOKEN` inside a subshell that unsets `FLY_ACCESS_TOKEN`. Do not
run `fly secrets deploy`. Stage the secrets, then `fly deploy`, which
updates the Machine. A staged secret is available on Machines started or
updated after the stage command
(https://fly.io/docs/apps/secrets/, read 2026-11-12).

```sh
set -eu
cd /path/to/code-quality-atlas
APP=atlas-reviewer-service
ORG=personal
SECRETS_DIR="$HOME/atlas-secrets"

flyp apps list --org "$ORG" --quiet | grep -qx "$APP" ||
  flyp apps create "$APP" --org "$ORG"

flyp secrets import --stage --app "$APP" < "$SECRETS_DIR/service.env"

flyp deploy -c fly.service.toml --app "$APP" --ha=false
```

`--ha=false` keeps a single Machine. The config's `auto_stop_machines` is
`off`, so that Machine keeps running after the deploy. If it is later
stopped, a webhook does not start it (`auto_start_machines` is false).
Start it with `flyp machine start <id> --app "$APP"`.

`initial_size` makes `fly deploy` create the volume `atlas_reviewer_state`
in `iad` when one does not exist yet (Fly's configuration reference,
`mounts.initial_size`, read 2026-11-12). It is mounted at `/data`, which
is `ATLAS_REVIEWER_STATE_DIR`. The image starts as root. The entrypoint
chowns that directory to uid 10001 and continues as that user, so a fresh
root-owned volume does not need a manual chown. `kill_signal` is `SIGINT`
and `kill_timeout` is `300s`, Fly's maximum (Fly's configuration
reference, `kill_timeout`, read 2026-12-10). The stop first drains
(#1142): no new review or post is claimed, deliveries are still queued on
the volume, and the review in flight gets up to 180 seconds to finish.
A review still running after that is cancelled: its child is signalled
SIGTERM and the parent waits 90 seconds, the 60 second Sprite cleanup
budget plus one 30 second Sprites call, before SIGKILL. The stop allows
10 seconds more, for the killed child to end and the review's last log
lines, so it waits 100 seconds in all. The last 20 seconds is the parent
exiting after that wait. A shorter `kill_timeout` kills the process while
the Sprite is still being destroyed.

### Deploying while a review runs (#1142)

A review takes longer than any stop can wait, so the deploy itself waits
first. `fly.service.toml`'s `release_command` runs `wait-idle` on a
temporary Machine with the new image, before the running Machine is
replaced. It polls `https://atlas-reviewer-service.fly.dev/status` every
15 seconds until nothing is running or posting, then lets the release go
on. `flyp deploy` therefore can sit for up to 30 minutes on a busy
service; its output shows `wait-idle: busy (...)` while it waits.

`wait-idle` never fails a deploy. After 30 minutes of back-to-back
reviews, or when `/status` cannot be read (a release from before #1142
has none and answers 404), it lets the release go on, and the stop drain
above is the fallback. A queued review is not "busy": it is on the
volume and runs after the restart.

`/status` is unauthenticated and carries counts and the self-test's fixed
labels only:

```text
{"draining": false, "idle": true, "inbox": 0, "inbox_bad": 0, "post_pending": 0, "posting": 0, "queued": 0, "running": 0,
 "self_test": {"at": "2026-12-10T20:00:00Z", "egress": "held", "model": "ok", "ok": true, "runner": "completed", "state": "ok"}}
```

Read it by hand before a deploy that must not wait, or that should not
start until a review is done:
`curl -s https://atlas-reviewer-service.fly.dev/status`.

### Automatic deploys (D1261)

[`deploy-reviewer.yml`](../.github/workflows/deploy-reviewer.yml) deploys
both reviewer apps after `ci` passes on a push to `main`, again hourly as a
catch-up, and by hand from the Actions tab. It runs
[`tooling/reviewer_deploy.py`](../tooling/reviewer_deploy.py), which:

- deploys only a commit on `main` with a successful push run of `ci`.
- deploys nothing when both apps already run the commit, when a newer
  commit is already live, or when nothing the image is built from changed
  (the Dockerfile's `COPY` sources, the Dockerfile, `.dockerignore` and
  the two fly configs). `force` on a manual run skips only the last
  check of these. In all three cases it still checks that what is live is healthy
  (starting a stopped service Machine once), and fails the run if not. To
  keep the service stopped, turn the automatic runs off first (below). An
  app on mixed images, or with no Machines, blocks the run, forced or
  not, since there would be no one image to roll back to.
- does not deploy a release that failed before (#1340): neither the
  commit that failed nor a later one that changes nothing the image is
  built from. The run checks what is live and ends as `blocked`. The next
  commit that changes the image is deployed as usual, and `force` on a
  manual run tries the failed one once more, for a failure that was not
  the commit's own (a builder outage, a missing secret). A rollback made
  only because Fly could not be read does not count as a failure. The
  workflow keeps the failed commit in the Actions cache (the job's
  `cache-mode: write` lets the runs that follow a merge save it too); if
  GitHub drops the entry, the release is tried once more. Once a run sees that release
  live and healthy on both apps, it clears the entry, so a later revert to
  it is deployed as usual.
- waits out a release still in progress on either app (a hand deploy),
  then waits until `/status` says `idle` and no worker Machine is
  `started`. After 40 minutes of reviews it stops as `deferred` and the
  next hourly run tries again rather than cut a review short. It looks
  for a started worker once more just before replacing the workers.
  Nothing stops the service from handing out a new review while the
  deploy itself runs (a minute or two), so a review that starts in that
  window can still be interrupted.
- deploys the workers, then the service, each with `--image-label
  main-<sha8>`.
- checks that every worker carries the new image, and that the service
  Machine is `started` on it with its checks passing and `/health`
  answering 200 three times in a row. A service Machine left stopped is
  started once first.
- on any failure, deploys both apps' previous images again, with the fly
  configs they were deployed with (read from Fly before the deploy, or
  from the commit the image came from; with neither, the run is blocked),
  and fails the run. The service
  goes back first; the workers wait up to 40 minutes for a review that
  started on a new worker, then are replaced anyway.
- tries a failed fly read (the Machines, the releases, the saved config)
  four times over 17 seconds before it counts as failed, so one lost
  answer does not roll back a healthy release or stop a rollback half
  way. A refused token fails at once. When the state stays unreadable
  after a deploy, the run still rolls back, and the rollback deploys the
  old images without reading what runs now.

Only one deploy runs at a time (the workflow's `reviewer-deploy`
concurrency group). **Start a deploy with the workflow, not `fly deploy`**,
so it takes the same turn:

```sh
gh api -X POST repos/brandondees/code-quality-atlas/actions/workflows/deploy-reviewer.yml/dispatches \
  -f ref=main                                  # main's head
# or: -f ref=main -f 'inputs[sha]=<full sha>' -f 'inputs[force]=true'
```

To take back a release that passed its checks, see
[Rolling back a bad release](#rolling-back-a-bad-release); a plain
`fly deploy` of the old image does not last.

Each run's summary names its outcome. A green run needs nobody. A red one
usually stays red every hour until somebody acts:

| Outcome | Run | What to do |
|---|---|---|
| `deployed main-<sha8>` | green | nothing |
| `skipped: already live`, `skipped: a newer commit is live`, `skipped: no image changes` | green | nothing: the live release was checked and is healthy |
| `skipped: no deploy token` | green | set the two secrets (below); nothing was checked |
| `deferred: another release is in progress`, `deferred: reviews kept running` | green | nothing: the next hourly run tries again |
| `blocked: no single image to roll back to` | red | an app runs mixed images or has no Machines: put it on one image by hand |
| `blocked: no fly config to roll back to` | red | neither Fly nor the live image's commit gave a config: deploy that app once by hand |
| `blocked: this release failed before` | red | an earlier run rolled it back, and the image has not changed since: fix it on main, or start a manual run with `force` if the commit was not at fault |
| `failed: the live release is unhealthy` | red | nothing was deployed; look at the app's Machines and logs |
| `failed: rolled back` | red | the earlier images are back and healthy; find out why the commit failed. Later runs do not try it again, unless the only failure was that Fly could not be read |
| `failed: rollback incomplete` | red | the service may be down: look at both apps now |
| `failed: could not read the live state` | red | Fly's API did not answer or refused the token; if the next run fails too, check the tokens |

One-time setup, by the repository owner, from a machine logged in to both
Fly and GitHub. The tokens go straight from `fly` into the secret and are
never printed:

```sh
REPO=brandondees/code-quality-atlas
# The environment, usable only from main: a dispatch from another branch
# runs that branch's copy of the workflow, so the rule must live here.
gh api -X PUT "repos/$REPO/environments/reviewer-production" \
  -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST "repos/$REPO/environments/reviewer-production/deployment-branch-policies" \
  -f name=main -f type=branch
fly tokens create deploy -a atlas-reviewer-service -n gha-deploy -x 8760h \
  | gh secret set FLY_DEPLOY_TOKEN_SERVICE --env reviewer-production -R "$REPO"
fly tokens create deploy -a atlas-reviewer-workers -n gha-deploy -x 8760h \
  | gh secret set FLY_DEPLOY_TOKEN_WORKERS --env reviewer-production -R "$REPO"
```

Until both secrets exist every run ends `skipped: no deploy token`. To stop
the automatic runs without a code change, set the repository variable
`REVIEWER_AUTODEPLOY` to `off` (`gh variable set REVIEWER_AUTODEPLOY --body
off -R "$REPO"`); a manual run still works. The tokens expire after a year
(`-x 8760h`): runs then fail at the first fly call, and the fix is the two
`fly tokens create` lines again.

### Rolling back a bad release

The deployer rolls back only a release that fails its own checks. One that
passes `/health` and is still bad (wrong reviews, a crash in the review
process, runaway cost) is yours to take back, and the automatic deploy
undoes a rollback it does not know about:

- An older image put back by hand is replaced by main's head at the next
  run, within the hour. An image without a `main-<sha8>` label is too.
- The workflow does not deploy an older commit than the live one: a manual
  run with `sha=<last good>` ends as `skipped: a newer commit is live`,
  with or without `force`.

**When there is time, revert the change on main.** The next deploy ships
the revert, and nothing below is needed.

**To put the old release back at once,** switch the workflow off first.
While it is disabled GitHub starts no run of it, not even by hand, which
`REVIEWER_AUTODEPLOY=off` still allows. Define `flyp` as in
[`deploy-fly.md`](deploy-fly.md), and run this from a checkout of this
repository:

```sh
REPO=brandondees/code-quality-atlas
gh workflow disable deploy-reviewer.yml -R "$REPO"

# Runs that exist already go on. Cancel those that have not started,
for run in $(gh run list -R "$REPO" -w deploy-reviewer.yml -L 100 \
  --json databaseId,status --jq '.[]
    | select(.status != "completed" and .status != "in_progress")
    | .databaseId'); do
  gh run cancel "$run" -R "$REPO"
done
# and wait until this lists none.
gh run list -R "$REPO" -w deploy-reviewer.yml -L 100 \
  --json databaseId,status --jq '.[] | select(.status != "completed")'

# The service's last 25 releases, newest first, each with its image.
flyp releases -a atlas-reviewer-service --image
```

The first row is normally what runs now, the bad release. Go back to the
newest `main-<sha8>` image below it that is a different one and stayed up.
Leave out a row whose status is not `complete`, and one that the next
release replaced with the image from before it: the deployer took that one
back.

Read [Downgrading](#downgrading) if the older release is from before a
change to the queue file. Then deploy both apps with the older image and
the fly configs from its commit, the service first, as the deployer's own
rollback does:

```sh
GOOD=<sha8>     # from the list above: the 8 characters after "main-"
git fetch origin main
git show "$GOOD:fly.service.toml" > /tmp/fly.service.toml
git show "$GOOD:fly.workers.toml" > /tmp/fly.workers.toml

# Go on once "idle" is true and no worker Machine is started.
curl -s https://atlas-reviewer-service.fly.dev/status
flyp machine list -a atlas-reviewer-workers

flyp deploy -c /tmp/fly.service.toml --app atlas-reviewer-service \
  --ha=false --depot=false --yes --wait-timeout 10m \
  --image "registry.fly.io/atlas-reviewer-service:main-$GOOD"

# The service may have started a review since. Go on once no worker is
# started.
flyp machine list -a atlas-reviewer-workers

flyp deploy -c /tmp/fly.workers.toml --app atlas-reviewer-workers \
  --ha=false --depot=false --yes --wait-timeout 10m \
  --image "registry.fly.io/atlas-reviewer-workers:main-$GOOD"

# Both apps on main-<sha8>, the service started, and a 200.
flyp machine list -a atlas-reviewer-service
flyp machine list -a atlas-reviewer-workers
curl -si https://atlas-reviewer-service.fly.dev/health
```

In an emergency, do not wait for idle: a review that is running when its
Machine is replaced may be cut short. Skip both looks at the workers, and
add `--skip-release-command` to the service's deploy, which otherwise
waits up to 30 minutes for running reviews itself. A workflow run in
progress can wait for reviews too: cancel it as well, unless its log on
GitHub already says `deploying main-`.

**Afterwards,** revert or fix the change on main and let `ci` pass there,
and only then switch the workflow on again:

```sh
gh workflow enable deploy-reviewer.yml -R "$REPO"
```

Enabling it earlier deploys the bad commit again within the hour.

### The periodic self-test

`/health` says the process is up; it does not say a review could run. The
service therefore runs `probe-runner --sequence self-test` as a child,
120 seconds after boot and then every 6 hours. It does not start while a
review is running or posting, and retries 5 minutes later; a review that
arrives while a self-test runs still proceeds. The child creates
one disposable Sprite through the review's own provisioning, flips it to
deny-all, reads the policy back, runs the behavioral egress check on it,
destroys it, and then reads each model key's status and, for an
OpenRouter source, the route's endpoint list, which bills nothing. Every
funding source is checked on its own route (its providers, ZDR setting
and key ceiling), and a source whose model filter excludes the
configured model is left out.

`/status`'s `self_test` shows the last result: `state` is `never-run`,
`ok`, `failed` or `off`; a failure carries its `failure` label (the same
vocabulary as a lens that did not run, D1213, plus `timeout`,
`no-result`, `exit-code` and `launch-failed`) and the failing `step`.
`egress` is `held`, `unverified` or `not run`; `model` is `ok`,
`skipped` (no key was checked: no funding source applies, or no
`ATLAS_OPENROUTER_API_KEY` without a source list), `refused` (any one
key or route is refused; the `model key status (<source>)` span in the
log names which) or `unreachable`. An `ok` with `model: skipped` checked
the Sprite and the lockdown only, not the model route. A service stop terminates a self-test in flight, and
the child destroys its Sprite as a review child does.
Each run is also one `self-test result` line in the service log, an
error line when it failed. While a self-test runs, `idle` is false, so a
deploy waits for its Sprite to be destroyed. Its runner ledger is
`/data/self-test/runners.ledger`.

Run the same check by hand from a trusted machine with
`python -m atlas_reviewer --state-dir /tmp/selftest probe-runner --sequence self-test`.
By hand it checks only the single `ATLAS_OPENROUTER_API_KEY`: the
per-source keys and routes reach the child through
`ATLAS_SELF_TEST_MODEL_KEYS`, which the service sets, so a by-hand run
does not reproduce what `/status` shows for a source list.

After that, restarts keep the queue and the post
ledger. The queue refuses a new job when 2,000 active jobs (`queued`, `running`, `post_pending`, `posting`) belong to other pull requests. A newer head of a pull request that already has an active job takes that slot. Replacing a job that is still `running` or `posting` can leave the count at 2,000 plus those superseded jobs, and that extra is at most the worker concurrency. The dedupe list keeps every pull request's current head, so it
can grow past 20,000 by one key per pull request. A run directory is
removed when its job ends. A key is about 80 bytes. The 1 GB volume
holds the queue file, `posted.json`, `service.jsonl`, and the per-PR
round logs (D74): one append-only `/data/rounds/<repo>-<pr>.jsonl` per
pull request, keyed by repository and PR number, not by head SHA, so the
next push's review reads the earlier rounds. A review appends one record
of at most about 8 KB per finished run. The queue's one-active-job-per-PR
rule makes each log single-writer; the teardown window of a superseded
review can still overlap the next head's first write. What a bad line
then costs depends on what it hides: a line that lands torn names no
pull request and charges nobody; a garbled or version-skewed line that
names this pull request is charged to it only when it sits at the head
under review -- at an older head it is superseded data -- and that
charge holds the review at COMMENT until the log is repaired, which is
why the reader also acts on what it can repair: a file whose bytes it
cannot decode is moved aside automatically under a
`.corrupt-<UTC timestamp>-<nanoseconds>` name beside the log, the
review that saw it reports the omission once, and the next head starts
a fresh log. A read that fails any other way -- a permission refusal,
an unreachable parent, a directory at the log's path -- renames
nothing: the operator's recovery for that, and for a garbled line at
the current head the reader cannot clear, is to repair or remove
`/data/rounds/<repo>-<pr>.jsonl` by hand; salvage the quarantined copy
first, because deleting the log loses only prior-round context. No
cleanup path removes a round log: the run
directory that is removed when a job ends does not contain it, and the
log stays on the volume until a later cleanup slice trims it. At one
record per finished review, growth is slow enough that the 1 GB volume
is not the binding constraint; if a repository's log ever grows past
useful size, trimming it loses only prior-round context, the way
deleting it does.

`fly apps destroy` deletes the app's volumes and volume snapshots
(Fly's delete-an-app page, read 2026-11-12). Copy what you need off
`/data` before destroying the app. The one-off app is a different app
and is not destroyed by this command.

Confirm the process without printing the environment:

```sh
flyp status --app "$APP"
flyp checks list --app "$APP"
flyp logs --app "$APP"
flyp ssh console --app "$APP" -C "tail -n 200 /data/service.jsonl"
```

The service writes each event to its own log (`flyp logs`) first and to
`service.jsonl` second. A write to the file that fails, on a full volume
for example, costs no review: the log then has a line that the event "is
missing from the service log file", with the cause. Each event in the file
has an `at` field, its time in UTC: `seq` and `start_s` start again in every
process, and all processes write to one file. The log line of a `review cost`
event also shows its calls and dollars, and that of a `runners left` event the
names of the runners to remove.

If `flyp checks list` shows `/health` critical while the Machine is
started, read the log. A 503 there means a worker or the intake thread died,
or the queue could not be saved, and GitHub will not redeliver the webhook. For a failed save
(`queue save failed, trying again`), fix the store: free space on `/data`, or
bring the database back. The worker tries the save every second and `/health`
answers 200 again by itself. Every review in the queue goes on.

Webhooks that arrived during the outage may be lost. A full `/data` refuses
them with a 500 (`inbox unavailable`). The hourly redelivery pass asks
GitHub for them again once it can save its counts on `/data`, so free the
space within six hours, the age at which it stops asking; a restart runs a
pass at once. In an outage where the counts can be saved but webhooks are
still refused (a proxy error, a full inbox), a webhook is asked for twice at
most, so its two chances can be gone after two hours. While the database is
down they wait in the inbox for about 32 minutes. After that they are dropped
(`intake gave up on`), and a restart doesn't bring them back, because GitHub
got a 202. Comment `/atlas review` on those pull requests.

Restart also for a dead worker or intake thread, or for a save refused because another process
changed the queue, which does not heal:

```sh
flyp machine restart <id> --app "$APP"
flyp logs --app "$APP"
```

The health check is `GET /health` and expects a 200. A `listening` log line
names the port, the concurrency, and the allowlist. It does not name
secret values.

## GitHub App webhook

In the App's webhook settings, set the payload URL to
`https://atlas-reviewer-service.fly.dev/webhook`. Fly app names are
global. If `fly apps create` says `atlas-reviewer-service` is taken, leave
`app` in `fly.service.toml` unchanged, set `APP` to the name you choose,
and pass `--app "$APP"` on every command in this runbook, which the fences
already do. The payload URL is then `https://<that-name>.fly.dev/webhook`.
Set the webhook secret to the same value as
`ATLAS_GITHUB_WEBHOOK_SECRET`. Content type JSON. Subscribe to
**Pull requests** and **Issue comments**, and nothing else. The Issue
comments subscription feeds the `/atlas review` comment trigger (D105):
without it, a comment that should queue a review never reaches the
service at all. The installation must include
`brandondees/code-quality-atlas`, and the App itself must grant read on
contents, checks, actions, pull requests and issues: the parent's
read-token mint requests all five, so an installation whose App is
missing any of them fails every mint at review start and no review
posts.

`ATLAS_REVIEW_REPOS` defaults to that repository, and `fly.service.toml`
now sets it to `brandondees/code-quality-atlas` and
`brandondees/gentle-ember`. One installation id cannot cover a repository
on another account. The installation must cover **every** repository on
the allowlist **before** the value is deployed: the read and posting
token mints each name the whole allowlist, so GitHub can refuse the
request for all of them when one is not covered, and every review fails
until the installation or the allowlist is corrected. Add a repository to
the installation first, then to `ATLAS_REVIEW_REPOS`, then deploy.

## What a delivery does

`opened`, `synchronize`, and `ready_for_review` on a non-draft PR are
queued. So is one `edited` delivery: a retarget, whose `changes` carries
`base` — the PR was moved onto another base branch, and admission is
re-run against the branch it now targets. A title or body edit is
ignored. A draft is ignored. Two more `pull_request` actions queue on
request (issue #1052): `review_requested` and `assigned`, when the
reviewer identity they name is one the deployment listens on — a decoy
login from `ATLAS_REVIEW_REQUEST_LOGINS`, or a team the repo's
`review_request_teams:` names — and the delivery's `sender` passes the
same requester policy the comment trigger checks. A bad signature is refused with HTTP 401. A
second delivery of the same head SHA does nothing. A newer head cancels
the review in progress, and that cancelled review is not posted — unless
the head-change policy decides to keep it: under the default
`ATLAS_HEAD_CHANGE_POLICY=keep`, a push that lands while a review is
still running is decided per push (a merge of the base branch, a
docs-or-tests-only change, or a push touching no file the review is
still reading keeps the review; a code push cancels a review that is
still early, under `ATLAS_HEAD_CHANGE_CANCEL_FRACTION`), and a kept head
is recorded as the pull request's pending follow-up, queued when the
running review settles. The follow-up of a settled success is a delta
review only when that review read every changed file (its draft's
`coverage_complete` flag): a review that finished with incomplete
coverage cannot stand in for the files it never read, so its follow-up
is an ordinary full review of the pull request. A delta review's
subject is still the whole pull request at the new head (D83): its
lenses run on the full pull request diff, the coordinator judges each
planned lens — one bounded call over the incremental diff — whether to
re-run it or reuse the earlier review's settled result, and the range
between the settled head and the new head supplies only the incremental
diff the payload highlights and the resolutions' evidence. When the
range cannot be established at all (an unfetchable range, a diverged
history after a rebase or force-push, or a comparison file list cut at
GitHub's cap), no lens is reused, no incremental payload is sent, and
no resolutions are accepted. The delta review
carries the earlier review's findings forward through
one bounded carry-forward call (re-anchored through the quote checker,
the new commits' fixes marked resolved), and its post cites the review
it builds on, lists the per-lens decisions, and quotes the
carry-forward's own note, so an unreadable
round record is never posted as a review with no prior findings.
Setting the policy to `cancel` restores the
blanket supersede. The decision and the review costs are telemetry
events in `/data/service.jsonl` (`head change`, `review cost`,
`follow-up queued`). A finished review also writes one
`lens summary` event per lens run (D1105): its state, attempts,
turns, tool calls, nudges, causes, the limit that stopped it and its
masking record, tagged with the pull request, the head and the trace
id. A lens that ran again as a continuation has one event per run,
told apart by `index`, and each event describes that run's last
attempt only. A lens a delta review reused has no event. The run
directory is removed when a job ends, so these lines are the per-lens
record that remains; read them with
`grep -h '"lens summary"' /data/service.jsonl.1 /data/service.jsonl 2>/dev/null`
(the first file exists once the log has rotated). The service's
stderr line for the event prints the same record as `key=value` pairs
after the job id (`attempts` once, empty values left out, and
`trace_id`), so `fly logs` shows it without a shell on the Machine.
A review that exits 0, 4, or 5 is posted as one COMMENT review. Any other exit
posts no review, names the refusal or failure on the pull request through
the status layer (the section below), and writes a telemetry event under
the Machine's state directory.

The comment says it is advisory and not a substitute for the full Claude
Code protocol review, then lists the draft's verified findings, lenses
run, lenses not run, the file-coverage note, limit stops, and cost. A lens
an earlier entry left NOT RUN but one of the lens's own runs recovered
is listed as run, with the failure carried as a recovered note
among the limit stops (#692, D76); a lens with no clean run is still not
run. A delta review's post adds the per-lens decisions (D83): which
lenses the follow-up re-ran and which it reused, each with the
coordinator's reason. A reused lens the round re-assessed under D73
(round-1 review of #760) shows that on its line, with the note.

One `issue_comment` delivery queues too, on the comment trigger (D105): a
`created` comment on an open, non-draft pull request in an allowlisted
repository, from a requester the repository's requester policy admits
(issue #1052: the `review_requesters:` line of the default-branch
`REVIEW.md`, defaulting to the repository's owner or the one login
`ATLAS_REVIEW_COMMAND_LOGIN` names), whose trimmed body is exactly
`/atlas review` (or that command followed only by the footer Claude Code
appends to its comments, issue #1241), queues the usual review of the pull request's current
head — the queue's dedupe and the head-change policy decide from there
as a `pull_request` delivery's would, with one difference (issue #1112):
a comment on a current head whose review has already finished queues
that head again. The second review is a whole review, not a delta. It
posts its own review beside the first, opens its own `atlas-reviewer`
check run, and its telemetry events carry `rerun=<comment id>`. A
comment that arrives while a review of the head is queued, running or
posting is a duplicate, and so is a redelivery of a comment the queue
already acted on. A comment whose requester
is the service's own bot login is dropped before any policy check, even
when the policy names that login. The comment payload names
the issue but not the head, so the service reads the current head with
one bounded call, and the read's own reply is the authoritative answer
for the head, the state and the draft flag — a pull request that closed
or turned draft between the comment and the read, or a payload that
omitted the draft flag, is refused by the read's fail-closed checks, not
queued. A read that fails, runs past the handler's shared read
budget, or names no head ignores the comment with the gap recorded on the
telemetry. Everything else on `issue_comment` is ignored with its fixed
reason — another action, an issue that is not a pull request, a closed or
draft pull request, a repository off the allowlist, a requester the
policy denies, and any body that trims to something else. The repo's own
`REVIEW.md` narrowing does not apply to the trigger: it narrows
event-driven admission by the delivery's pull-request fields, which a
comment payload does not carry, and a review the requester explicitly asked
for is the request itself. The daily spend bounds apply before that read.

**This repository's own setting (D105).** The default-branch `REVIEW.md`
of `brandondees/code-quality-atlas` carries
`review_skip_events: opened, synchronize, ready_for_review, edited`, so
once the `ATLAS_REVIEW_REPOS` allowlist names this repository again,
every automatic `pull_request` delivery is skipped with the
`repo-skip-event` reason — recorded, not silent — and the repository is
reviewed only on request, through the comment trigger. Remove the line,
or narrow it, when the service is reliable enough to review
automatically again.

## The status on the pull request (issue #910)

The service publishes each review's status on its own pull request, so a
refused or failed review is distinguishable there from a webhook that
never arrived:

- **Acknowledged.** When a claimed job is about to run its review child —
  before any staging — the status says the review was admitted for the
  head, named by its first twelve hex characters. With the check-run path
  up, that is a check run named `atlas-reviewer` going `in_progress` at
  the head. Without it, the status is one review (COMMENT event) per
  head, whose body ends in the marker
  `<!-- atlas-service-status: repo#pr#sha -->`; a retry or a redelivered
  webhook finds that marker and updates the review in place instead of
  posting a second one — and when the in-place update is itself refused,
  one further review carrying the `final` marker, so a refusal is
  visible even where the update is not taken and never piles past that.
- **Refused or failed.** A review that did not run, or ran and stopped,
  closes its status with one reason class, each a fixed sentence in the
  service's own text: the source archive over the upload cap, a source
  tree the archive limits refused, the day's budget spent, an unreadable
  record of the day's spend, a refused
  model key, no funding source available to the review, an
  unresolvable tenant credential, unreadable installation limits, an
  unmintable read token, no review worker to run it, a review worker that
  stopped, the wall-clock deadline, a comment that never landed, or an
  internal error. The child's log text, the pull request's content and
  the model's output are never echoed into a status body. A refusal —
  the review never ran — concludes a check run `neutral`; a review worker
  that stopped, a deadline, a comment that never landed, or an internal
  error concludes it `failure`. A refused key's own error post (D92) already names its
  cause on the pull request, so the status adds no second conversation
  entry for it: it closes the check run, and updates the head's status
  review if it has one, so that no longer says the review is running.
- **Completed.** When the COMMENT review posts, the check run concludes
  `success`, and the head's status review is updated in place to say the
  review finished — an update adds no conversation entry, so the
  conversation still shows the one status review with the review itself
  beneath it. A head superseded mid-review closes as
  `neutral` ("superseded"); its status review is updated only when the
  head already has one, so a review that never started leaves no
  conversation entry behind.

A status failure is a telemetry event (`review status not posted`) and
never blocks, retries, or fails the review itself.

## Downgrading

This section covers only the queue file. For the steps, and for what keeps
the automatic deploy from undoing them, see
[Rolling back a bad release](#rolling-back-a-bad-release).

The queue file carries a `pending` key (a kept head waiting for its
review to settle) and a per-job `delta_from` (the delta review's base),
which a release from before #702 ignores: a downgrade strands a kept
head — its record is unread by the older release, and a redelivery of
that head is answered duplicate, so it is never reviewed. Before
downgrading, stop the service and let it drain (the queue file's
`pending` key is the exact observable, and `service.jsonl`'s
`follow-up queued` events the live signal; the boot log's
`pending follow-ups N` count is taken once at boot, after the recovery
pass has already installed the heads it could, and does not track the
drain). A pending head recovered by the running
release is an ordinary queued job the older release understands.

## Tear down

Disable the GitHub App webhook before stopping the Machine. A delivery
that arrives after the sweep can queue a review, and that review can
create a Sprite the sweep already missed. In the App's webhook settings,
turn the webhook off, or unsubscribe **Pull requests**.

Stop the Machine only after that, and let it drain. The stop below sends
SIGINT. `--timeout 300` is the number of seconds Fly waits before
SIGKILL, the same number as `kill_timeout`. It does not make flyctl
wait. Without `--wait-timeout`, flyctl returns when the stop API
accepts the request, and the Machine can still be running. A sweep
then can meet a review that is still creating a Sprite.
`--wait-timeout 330s` is what blocks until the Machine's state is
`stopped`. If that wait expires, flyctl exits with an error that the
machine did not stop within the wait timeout, and the script below
does not sweep. Check `flyp machine status <id> --app "$APP"` and run
the same stop again. Sweep only after a stop that includes
`--wait-timeout` exits 0.

A plain `python -m atlas_reviewer sweep` reads `runners.ledger` in its
state directory. Each review writes its ledger under
`/data/runs/<repo>-<pr>-<sha>/state/`, and that directory is removed
when the job ends. Before removing it, the service appends any record
still in that ledger -- a runner the review could not verify gone -- to
`/data/runners.ledger`, backend annotation included, and logs a
`runners left` line in `/data/service.jsonl` naming them. Every name
there belongs to a job that has ended, so once the webhook is off and the
queue has drained, and before the stop below, destroy them on the Machine:
`fly ssh console --app "$APP" -C "python -m atlas_reviewer --state-dir /data sweep --force-live"`.
The carry and the sweep share no lock, so a record carried while the
sweep rewrites the file can be dropped from it. Check for that: if
`service.jsonl` has a `runners left` line newer than the sweep's start,
sweep each name on it with `--runner`. A run directory whose ledger could not
be carried is kept, with a `runner ledger not carried` line, and its
own `state/` holds the record. The per-PR round log (D74) lives at
`/data/rounds/<repo>-<pr>.jsonl`, outside the run directory, and stays
when the job ends.

A leftover Sprite's name starts the way the README states it:
`cqa-rev-pr<PR>-<first 12 of the head SHA>-<8 hex of a SHA-256 over repo,
PR, and SHA>`, and goes on with parts only that runner has. The start is
the `runner_prefix` field on the `runner named` line in
`/data/service.jsonl`, which the ssh tail earlier in this runbook shows
while the Machine is up. It is not a runner's name: a sweep of it finds
nothing and still says `verified absent`. The full name is on a
`runners left` line and, for a Sprite that is still running, in the
Sprites console by that prefix. Sweep each leftover with `--runner` and
its full name, from a machine that holds the token of the organization the
review ran on: `ATLAS_SPRITES_TOKEN` for the
default backend, or `ATLAS_SPRITES_BACKEND=sprites2` and
`ATLAS_SPRITES2_TOKEN` for a beta review -- a sweep talks to one
organization, and its 404 clears a ledger record only for runners that
backend could have created, so sweeping a beta leftover against the
default organization reports verified absent while the beta Sprite is
still billable. The run directory is removed when the job ends, so
this teardown does not copy an event file and does not use `--event`. The
sweep prints `verified absent` for each name. `NOT verified` means that
Sprite is still billable. Run that name again. Destroy the app only after
those lines say verified absent.

```sh
if ! flyp machine stop <id> --app "$APP" --signal SIGINT --timeout 300 --wait-timeout 330s
then
  echo "atlas-reviewer: the Machine did not reach stopped; do not sweep" >&2
  exit 1
fi

python -m atlas_reviewer sweep --runner "$RUNNER" --force-live

flyp apps destroy "$APP" --yes
```

`$RUNNER` is the full `cqa-rev-` name. The destroy deletes the app's volumes.
It does not destroy the one-off app `atlas-reviewer`.
