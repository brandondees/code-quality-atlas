# Deploy the review workers on Fly.io

The webhook service ([`deploy-service.md`](deploy-service.md)) can hand
each review to a worker Machine instead of running it as its own child
(D1230). The workers are a third app, `atlas-reviewer-workers`, from the
same image. Each worker claims runs from Postgres, gets the run's token
and credentials from the service over Fly's private network (D1232),
and exits after a minute with nothing to claim. The service starts
stopped workers when runs wait (`service_pool.py`). Design:
[`docs/plans/2026-12-11-demand-scaled-review-workers.md`](../docs/plans/2026-12-11-demand-scaled-review-workers.md)
§7.3 and §7.4.

Nothing in this repository creates the app, its Machines or its
secrets. The commands below are what an operator runs. Creating the app
and its Machines adds cost: it needs the owner's OK.

## What is committed

| File | Role |
| --- | --- |
| [`fly.workers.toml`](../fly.workers.toml) | App `atlas-reviewer-workers`, process `worker`, restart policy `never`, `shared-cpu-2x` with 2048 MB, no services and no volume |
| [`docker-entrypoint.sh`](docker-entrypoint.sh) | `worker` runs `python -m atlas_reviewer.service_dispatch` |
| [`service_pool.py`](service_pool.py) | On the service: starts stopped worker Machines while runs wait for one |

## Cost

From the plan (§7.3, Fly's pricing page read 2026-12-11): a stopped
Machine bills only its root filesystem, $0.15 per GB per month. A
running `shared-cpu-2x` with 2 GB is about $0.019 per hour, so a
40-minute review is about $0.013 of compute. The restart policy
`never` is what keeps an idle worker stopped: a policy that restarts
after a clean exit keeps it running, and billing.

## One-time setup

1. Create the app and its Machines (the pool size is the Machine
   count; 4 is the plan's proposal):

   ```sh
   fly apps create atlas-reviewer-workers --org personal
   fly deploy -c fly.workers.toml --app atlas-reviewer-workers --ha=false --depot=false
   fly scale count worker=4 -c fly.workers.toml --app atlas-reviewer-workers
   ```

   A new worker starts, finds nothing to claim, and stops itself after a
   minute. Check `fly machine list -a atlas-reviewer-workers` shows them
   all `stopped` a few minutes later; one still `started` with no review
   in hand means the restart policy did not apply.

2. Give the workers what every run needs and the service does not hand
   out: the queue, the Sprites tokens, and how the review child is
   started. Copy the values from the service's own secrets; never print
   them.

   ```sh
   fly mpg attach <cluster id> -a atlas-reviewer-workers   # sets DATABASE_URL
   fly secrets set -a atlas-reviewer-workers --stage \
     ATLAS_SPRITES_TOKEN=... ATLAS_SPRITES2_TOKEN=... \
     ATLAS_SERVICE_PROVIDER=... ATLAS_ALLOW_LIVE_INFERENCE=1
   ```

   Where the service sets them, also set these to the same values:
   `ATLAS_SERVICE_MODE`, `ATLAS_SERVICE_DEADLINE_S`, and
   `ATLAS_OTEL_HEADERS` (it holds the trace collector's credential, so the
   service doesn't send it). With `ATLAS_SERVICE_DEADLINE_S`, also set
   `ATLAS_REVIEW_WALL_S` and `ATLAS_REVIEW_WALL_MAX_S` where the service has
   them: a worker checks its deadline against its own walls when it starts,
   and stops with an error when the deadline is not at least 90 seconds longer.

   `ATLAS_TOOLCHAIN_ARCHIVE` is a path on the Machine, so the service
   doesn't send it: set it on the workers if they hold the file.

   Set nothing else. Each run's inputs carry the review settings that are
   set on the service: the ceilings, walls, models, provider pin, privacy
   and trace settings, and the lookup and CI switches
   (`service_run.CHILD_SETTINGS`). They win over a value set on the
   workers. A setting that is on the workers alone still applies there, so
   remove any left from before. A trace endpoint with a query string or a
   user name in it isn't sent, since either can hold a key: set that one on
   the workers too.

   A worker holds no App key and no model key (D1232): the service sends
   each run's read token, and its model key with its funding choice or,
   with no named source, the service's own key.

3. Let the service start workers: a token scoped to the worker app, and
   the app's name.

   ```sh
   fly tokens create deploy -a atlas-reviewer-workers   # copy the token
   fly secrets set -a atlas-reviewer-service --stage \
     ATLAS_WORKER_APP=atlas-reviewer-workers ATLAS_WORKER_FLY_TOKEN=...
   ```

   `ATLAS_MACHINES_API` overrides the API base
   (`https://api.machines.dev` by default). It must be https, or plain
   http only to a `.internal` host such as Fly's private
   `http://_api.internal:4280`: the token goes on every call.

## Turning it on

Set `ATLAS_REVIEW_DISPATCH=postgres` on the service (with
`DATABASE_URL` already set) and deploy the service. Its boot log names
the inputs port and whether the scaler is on, and says so when
`ATLAS_REVIEW_CONCURRENCY` is higher than the number of worker Machines:
the reviews past that number wait for a free one. Then post `/atlas review`
on a pull request and watch one review end to end: the service log
shows `started 1 worker Machine(s)`, `fly logs -a atlas-reviewer-workers`
shows the claim, and the review posts as before.

To turn it off, unset `ATLAS_REVIEW_DISPATCH` and deploy the service:
reviews run as the service's own children again. Runs the old process
left open are abandoned at the next boot (D1230).

## Releasing a new image

Workers run the image their Machines were last updated to. The
automatic deploy (D1261, [`deploy-service.md`](deploy-service.md),
"Automatic deploys") releases them before the service on every image
change, once no review is running. By hand, deploy them with the
service, so both speak the same run and input formats:

```sh
fly deploy -c fly.workers.toml --app atlas-reviewer-workers --ha=false --depot=false
```

The automatic deploy replaces an image deployed by hand if it is not
main's own. To go back to an older one, follow
[Rolling back a bad release](deploy-service.md#rolling-back-a-bad-release).

A worker mid-review when its Machine is replaced gets the stop signal,
cancels its review and fails it with a named reason; the service then
re-runs nothing on its own, as for any failed review. Deploy between
reviews.
