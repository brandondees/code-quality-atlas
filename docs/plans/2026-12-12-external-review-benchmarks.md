# Plan: run atlas on external code-review benchmarks

**Status: proposed 2026-12-12. Step 1 (§3) is this plan's own PR. Steps
2-5 are not started; step 3 and step 5 need Brandon's OK before any
spend or publication.**

Brandon asked on 2026-12-12 to "keep making progress towards being able
to run the various agentic code review benchmarks correctly to
understand how we compare with the others". Issue #886 built the
AACR-Bench path (adapter, span-graded score, the vendor's judge, the
verify-only mode, the one-PR probe; D1081, D1117). This plan picks up
where that stalled and adds a second benchmark.

## 1. Where the AACR-Bench work stands

- Built and merged: `bench-fetch`, `snapshot-build
  --cut-before-first-remark`, `eval-bench`, `bench-probe` (README,
  "Score against an external benchmark").
- A 16-PR v1 pilot ran on 2026-12-09. Its run files and notes stayed on
  the box that ran it and are not in this repo; what it found is
  recorded as issues #1145-#1149 and #1152.
- Still open: #1152 (positives-only references, span tolerance, pooled
  metrics, left-side goldens), #1145 (judge and verify tokens in the
  report), #1147 (two of the vendor's four judge settings not sent).
- Found while picking this up: the run file recorded each finding's
  quoted evidence but not its prose, and the vendor judge was sent the
  quote as the "generated comment". A judge that matches comments
  against comments can match source lines only by accident, so the
  pilot's vendor-metric figures understate the review. Step 1 fixes it.

## 2. Which benchmarks, and why

Checked 2026-12-12 against each benchmark's own repository or paper.

| Benchmark | Ground truth | Can we run it ourselves? | Use |
|---|---|---|---|
| AACR-Bench (Alibaba) | Expert-labeled correct and incorrect comments on real PRs | Yes, built (#886) | Precision of the verify step (v1's incorrect comments); recall (v2) |
| ReviewBench (GitHub, MIT) | 219 PRs, 187 repos, human-reviewed golden findings; a 25-PR test set | Yes: a local judging CLI scores any findings files in its input format (`docs/OFFLINE_EVAL.md`) | The main comparison: many reviewers are scored on the same set and metric |
| Martian Code Review Bench | A 50-PR offline gold set with expert-labeled issues, plus an online set built from developer actions | The offline set and its prompts are published | A third, small set; also the dataset dsifry/harnesseval uses (#528) |

ReviewBench comes first: it is the one where atlas's number lands on
the same scale as many other reviewers, and its offline path needs no
registration. Its limits, from its own docs: offline results are for
development only (only runs the benchmark executes itself are
published); the judge model changes scores, so a comparison has to use
the leaderboard's judge model; and the answers are public (the golden
set, and the upstream PRs' own review comments), so a fixture must be
cut before the first review remark and the reviewer must have no
network path to the upstream PR -- both of which atlas already does for
AACR-Bench.

## 3. Steps

1. **Findings carry their prose; export to ReviewBench (this PR).** The
   run file records `message` (the finding, then its fix); the AACR
   vendor judge reads it, falling back to the quote for older run
   files; `bench-export-reviewbench` writes run files in ReviewBench's
   judging input. Offline, no spend.
2. **Finish the AACR scoring issues** #1152, #1145, #1147. Offline.
3. **A small paid ReviewBench pilot** (needs Brandon's budget OK): a
   handful of test-set PRs, standard tier, snapshot-built with the leak
   cut, reviewed with `eval-run`, exported, and judged with the
   leaderboard's judge model. Records dollars and wall time per PR
   beside the scores. Not run on fixtures another thread is reviewing
   at the same time (Sprite names collide).
4. **A Martian offline-set adapter**, the same shape as `aacr.py`
   (`bench_key` rows, span-graded score). Offline.
5. **A leaderboard entry** (Brandon's call: it publishes results and
   needs a portal sign-in). ReviewBench runs a reviewer as a container
   image with a checkout, the diff, model egress only and no GitHub
   API; atlas reviews through the controller, Sprite runners and the
   GitHub API, so an entry needs an in-container mode. Not designed
   here.

## 4. Not in scope

Gating merges on any benchmark score (D1081 keeps external results
informational), and re-implementing any benchmark's judge.
