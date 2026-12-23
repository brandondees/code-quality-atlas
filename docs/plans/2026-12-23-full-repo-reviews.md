# Full repo reviews in the service

**Status:** accepted as a starting design (Brandon, 2026-12-23: "defaults are fine but definitely not final, so design for future changes"). Step 1 built (D1360): planning only, no model call. Later steps are not built.

The service reviews pull requests. A full repo review reads code that is already there, with no diff to bound it.

## Design

- The unit of work is a **shard**: a directory-sized group of files that fits one lens context. Shards are ranked by path risk, so a budget cut drops the least valuable work first. A shard at the highest risk band is never dropped by a small tier.
- Three tiers: `smoke` (top slice, 2 lenses), `standard` (about 40% of tokens, 6 lenses), `deep` (everything, 10 lenses). Coverage fractions and lens counts are settings.
- Budget gate, in this order: per-run ceiling, the audit share of the repo's daily cap (PR reviews always go first), a monthly backstop for audits alone. The plan steps the tier down when its estimate exceeds the budget, then trims shards from the bottom. It refuses to start only when even the top shard does not fit, or the minimum interval since the last audit has not passed.
- A plan always states what was not reviewed. Partial coverage is a labelled result, never a clean pass.
- Triggers, outputs and deploy behaviour (not yet built): `/atlas audit` comment and an operator command first, then an opt-in schedule; one tracking issue per repo updated in place; audits yield to PR reviews and are preemptible at shard boundaries so a deploy is not held up.

## Every default is a setting

| Setting (`ATLAS_AUDIT_*`) | Default | Meaning |
|---|---|---|
| `TIER` | smoke | tier a run starts from |
| `RUN_CEILING_USD` | 6 | most one run may spend |
| `DAILY_CAP_USD` | 15 | the repo's daily cap the share is taken from |
| `DAILY_SHARE` | 0.5 | share of the daily cap audits may use |
| `MONTHLY_USD` | 40 | audits-only monthly backstop |
| `USD_PER_MTOK` | 1 | effective cost per million input tokens, standard model |
| `STRONG_MULTIPLIER` | 20 | strong model's cost relative to standard |
| `ALLOW_STRONG` | false | whether a deep audit may use the strong model (held until the allowance resets Jan 1) |
| `SHARD_TOKENS` | 40000 | largest shard |
| `MIN_INTERVAL_HOURS` | 24 | least time between audits of a repo |

Not yet settings, planned: a repo's `REVIEW.md` keys (`audit_tier`, `audit_paths_exclude`, `audit_ceiling_usd`), the output target, and the list of scheduled repos.

## Known gaps in step 1

- The risk ranking is path-only. Churn and complexity (the hotspots lens's method) are not used yet.
- Mirrors and generated copies in this repo (`.claude/skills/`, `collapsed/`) rank as ordinary code until a repo exclude setting exists.
- The cost estimate is a flat rate times tokens times lenses, not measured. It must be calibrated against a real smoke run before anything is scheduled.
- Nothing runs the lenses over shards yet; that needs the lens loop to accept a file set in place of a diff.
