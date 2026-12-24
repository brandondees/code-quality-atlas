# Full repo reviews in the service

**Status:** accepted as a starting design (Brandon, 2026-12-23: "defaults are fine but definitely not final, so design for future changes"). Step 1 built (D1360): planning only, no model call. Step 2 built (D1569, this branch's PR): a shard written as a fixture the existing review path runs, and a repo-level exclude key. Later steps are not built.

The service reviews pull requests. A full repo review reads code that is already there, with no diff to bound it.

## Design

- The unit of work is a **shard**: a directory-sized group of files that fits one lens context. Shards are ranked by path risk, so a budget cut drops the least valuable work first. A shard in the highest risk band is never dropped by a small tier's coverage fraction (only by the budget).
- Three tiers: `smoke` (top slice), `standard` (about 40% of tokens), `deep` (everything). Coverage fractions and lens counts are settings. Every tier assumes 15 lenses per shard, the count measured on the first live shard; the run does not cap lenses per tier yet, so the tiers differ in coverage only.
- Budget gate, in this order: per-run ceiling, the audit share of the repo's daily cap (PR reviews always go first), a monthly backstop for audits alone. The plan steps the tier down when its estimate exceeds the budget, then trims shards from the bottom. The trim stops at the first shard that does not fit and drops it and everything below, so a cut never keeps lower-ranked work over a higher-ranked shard. It refuses to start when the top shard does not fit, no budget is left, or the minimum interval since the last audit has not passed. A refused plan lists every shard as not reviewed.
- A plan always states how many shards were not reviewed and why, and lists the first 20 (`--all-skipped` lists all). A file larger than one shard is skipped as `too-large`, not planned (splitting one file across lenses is not built). Partial coverage is a labelled result, never a clean pass.
- Triggers, outputs and deploy behaviour (not yet built): `/atlas audit` comment and an operator command first, then an opt-in schedule; one tracking issue per repo updated in place; audits yield to PR reviews and are preemptible at shard boundaries so a deploy is not held up.

## Every default is a setting

| Setting (`ATLAS_AUDIT_*`) | Default | Meaning |
|---|---|---|
| `TIER` | smoke | tier a run starts from |
| `RUN_CEILING_USD` | 6 | most one run may spend |
| `DAILY_CAP_USD` | 15 | the repo's daily cap the share is taken from |
| `DAILY_SHARE` | 0.5 | share of the daily cap audits may use |
| `MONTHLY_USD` | 40 | audits-only monthly backstop |
| `USD_PER_MTOK` | 0.37 | measured cost per million shard tokens per lens, standard model (one shard: $0.217 for 39,365 tokens at 15 lenses) |
| `STRONG_MULTIPLIER` | 20 | strong model's cost relative to standard |
| `ALLOW_STRONG` | false | whether a deep audit may use the strong model (held until the allowance resets Jan 1) |
| `SHARD_TOKENS` | 40000 | largest shard |
| `MIN_INTERVAL_HOURS` | 24 | least time between audits of a repo |

Also settings: `COVERAGE_<TIER>`, `LENSES_<TIER>` and `EXCLUDE` (comma-separated path regexes added to the built-in exclusions, e.g. mirror folders).

`DAILY_CAP_USD` is an audit-only number until the planner is wired to the service: the real per-repo cap (`ATLAS_REPO_DAILY_BUDGET_USD` or the installation's own) is passed in as `repo_cap_usd` (`--repo-cap` on the command) and the lower of the two is used. Before audits run for real, the service must pass that effective cap and the day's spend, or the "PR reviews first" rule does not hold.

Repo-level: `REVIEW.md` `audit_paths_exclude:` (path regexes separated by commas outside `{}`/`[]`, so a pattern cannot hold a bare comma; `#` starts a comment only after whitespace; added to the exclusions) is read by `audit-plan` and `audit-fixture` from the checkout they are pointed at. A service audit must read the merge base's copy instead; that is not wired.

Not yet settings, planned: the other `REVIEW.md` keys (`audit_tier`, `audit_ceiling_usd`), the output target, and the list of scheduled repos.

## Step 2: a shard runs through the existing review path

`audit-fixture --root DIR --out FIXTURE [--shard NAME]` writes one planned shard as a synthetic pull request: `pull.diff` adds every file of the shard, the head tree is the whole checkout and the base tree is the checkout without the shard's files. The output is an ordinary fixture (`github_fixture.FixtureGitHub`), so `eval-run --fixture FIXTURE` runs the product's own picker, lens loop, coverage accounting and limits over it, and `--allow-live-inference` together with `--provider openrouter` (or `tenant`; the default provider is offline) is what spends. The command makes no model call and prints the assumed cost of that shard and the `eval-run` command. Files that are not UTF-8 text, symlinks and paths that resolve outside the checkout are left out of the diff and listed as not reviewed. Paths matching an exclude pattern are left out of the plan and the diff but stay in both copied trees, because tests read the mirror folders (measured: with file modes kept, 94 of those tests pass in the fixture tree and 19 fail in a tree without `.claude/skills/` and `collapsed/`). The fixture also carries the checkout's real git history (`history.bundle`, `history-base.txt`): the base is the checkout's HEAD with its whole ancestry, so `git_blame` and `git_show` answer, and the head is one synthetic "Audit <shard>" commit on top with the same tree, so `git_log` over `base..head` shows that one commit and not the repo's history as the change's own. The first live shard ran without it and its `reviewing-pr-and-process-hygiene` lens was partial for want of `git_log`. When the whole bundle is over the runner's cap it is trimmed to the last N commits by date, with a synthetic "History before ... left out" root for each parent outside the range, and the `history:` line and the PR body say so (D1577). A shallow clone, uncommitted changes to tracked files, a single-commit repo, a git failure, a repo with too few commits to trim, or a tree too big even for the smallest kept range writes none, each with its own reason; `audit-fixture` prints `history: included` or `history: none (<reason>)` before anything is spent, and a run without it reports the no-history gap as before. Both trees keep executable bits, which `shutil.copyfile` had dropped (42 failures on their own).

Checked offline: a fixture for a 12-file shard runs through `eval-run` in 12 seconds with the offline model, which reads no files, so it reports `coverage_complete=false, unreviewed_files=12` as it should. No live run has been made.

## Known gaps

- The estimate now uses the rate and lens count measured on one shard (`atlas_settings`, 2026-12-24). One sample: the picker's lens count and the cache-read share vary by shard, so recalibrate once more shards have run.
- Both trees are copied in full (57 MB per tree, two trees; the mirror folders are about 5 MB of each, most is recorded eval fixtures). The offline `eval-run` of this repo did not finish in 9 minutes because its local sandbox runs the repo's own setup and verify commands (`pytest --co` over the whole suite, several times), not because of tree size; a live run does the same work in the Sprite, so it takes time like a normal review of this repo.
- A shard's run is capped through the fixture's base `REVIEW.md`: `review_ceiling_usd` is the lower of the plan's run budget and the operator's per-review ceiling (`--review-ceiling-usd` on `audit-fixture` or `ATLAS_REVIEW_CEILING_USD` at fixture time, else $10), rounded down to cents and fixed in the fixture (a lower value given to `eval-run` later does not apply), because the product lets a repo line win over the operator's ceiling. Each shard gets that whole amount: shards run one at a time and nothing records spend yet, so the run budget, the daily share and the monthly gate are not enforced across shards. A shard that holds the root `REVIEW.md` leaves the base `REVIEW.md` with the ceiling line only.
- The lens picker's own model call is counted in the review's spend (the picker's committed spend seeds the review's `Spend`, so picker plus lenses stay under the ceiling), but the picker call itself is bounded only by the smaller of the operator's reservation, $3 and 3 calls, not by the fixture ceiling; this matters only for a ceiling under $3. Checked in the code, not measured.
- One synthetic pull request per shard, run one at a time by the operator: there is no loop over shards, no resume, no combined report and no recorded spend yet.
- The review that runs is the PR review, with its PR-shaped wording (it calls the shard a pull request). It is advisory and lists coverage, but audit-specific framing is not written.

## Known gaps in step 1

- The minimum interval is enforced only when the caller passes the hours since the last audit (`--hours-since-last`); nothing records runs yet.
- The risk ranking is path-only. Churn and complexity (the hotspots lens's method) are not used yet.
- Mirrors and generated copies in this repo (`.claude/skills/`, `collapsed/`) are excluded only through `ATLAS_AUDIT_EXCLUDE` or the checkout's `audit_paths_exclude:` line; this repo's own REVIEW.md does not set it yet.
- The cost estimate is still a flat rate times tokens times lenses, now set from one measured shard rather than assumed; the planner should read the rate from recorded spend once runs are recorded.

## First 15-shard smoke pass (2026-12-24)

Measured on main `b1e48c0`, Haiku 5.5, Anthropic BYOK, three shards at a time, each with a $0.60 fixture ceiling. Total cost $2.378 against the estimate of $2.267, with the key's credit usage unchanged. 5 of 15 shards came back complete; 10 did not. Forty lens partials stopped on the review's dollar reservation (actual spend per shard was $0.05 to $0.41, under the $0.60 ceiling, so reserved amounts hit it, not spend), so a per-shard ceiling must be set well above the shard's expected cost for 15 lenses (the single shard at a $2.00 ceiling had 14 of 15 lenses clean). Eight lens partials were `run_tests` or `run_probe` unavailable, and the grounding pre-pass exited 127 (command not found) in every shard of the pass and in the first calibration shard: the fixture did not carry the files REVIEW.md's `review_setup_files:` names (this repo's `requirements.txt`), so the service's setup phase was dropped (\"does not exist on the default branch\") and the runner stayed deny-all with no interpreter. `audit-fixture` now copies the declared setup files to the fixture root (the default branch's files) and prints `setup: included (...)` or says which file was not copied. 118 findings (94 minor, 21 nit, 3 major); two of the three Majors came from the base and head trees differing in REVIEW.md (the audit ceiling line), addressed by telling the lenses in the synthetic PR body (not yet confirmed by a run: the body reaches lenses as untrusted conversation text, which they are not bound to follow) that the base REVIEW.md's ceiling line is audit plumbing (writing the same file to both trees was tried and rejected: it fails this repo's own REVIEW.md tests inside the head tree). Figures here are kept outside the repo in the project's shared folder (`repo-audit/smoke-pass-2026-12-24.md`); the per-shard numbers used are stated in this section. Full report: `/mnt/project-files/repo-audit/smoke-pass-2026-12-24.md`.

### Per-shard ceiling (measured 2026-12-24, offline from the saved pass)

The 40 "cause budget, limit reservation_usd" lens stops came from the ceiling I passed (`--review-ceiling-usd 0.60`), not from spend. The lens loop refuses a call when what the review has settled plus every call in flight (each held at its worst case) plus the new call's worst case would pass the ceiling. One call's worst case on these shards was $0.26 to $0.32 (input bound times the input rate plus the output cap), and the pool runs up to 16 lenses at once, so the gate needs room for about one worst case per lens. The stop messages show it: settled spend was only $0.05 to $0.18 when the lens stopped, with "room for one more call's worst case ($0.26 to $0.32) only". Actual spend per shard stayed at $0.05 to $0.41. A $2.00 ceiling gave 14 of 15 lenses clean on the first shard. Sizing rule: ceiling at least 15 lenses x one worst case (about $0.30 at ~40k shard tokens, growing with shard size) plus about $0.50 settled, so $5 per shard. Leaving `--review-ceiling-usd` off already gives $6 (the audit run budget, or the operator's ceiling if lower). The ceiling is a bound, not spend: each shard's spend stayed far under it. Nothing yet stops a pass as a whole (there is no shard loop, see Known gaps), so the pass total was watched by hand.
