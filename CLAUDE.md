# code-quality-atlas

<!-- BEGIN shared orientation -->

## Orientation for new sessions

Asked something like "what's next?" or otherwise asked to plan or build without
a named task? This repo's active roadmap lives in `docs/`, not just in GitHub
issues/PRs — check these before reporting nothing's queued:

- [`docs/open-questions.md`](docs/open-questions.md) — the decisions log
  (`D1`-`D20`+) and the live "Genuinely still open (undecided)" list. Start
  with that list, not with the whole file.
  New decisions (from 2026-12-04) are one file each under
  [`docs/decisions/`](docs/decisions/), named by the PR that lands them (a
  branch reopened under a new PR keeps the first PR's number; the Decisions
  preamble has the rule).
- [`docs/plans/`](docs/plans/) — dated, scoped design docs, each carrying its
  own `**Status:**` header; check that header per file rather than assuming
  the whole directory is a live work queue or a historical record.
- [`docs/map-gaps.md`](docs/map-gaps.md) — structural taxonomy gaps (`G1`-`G32`+)
  feeding future categories/lenses.
- [`docs/session-log.md`](docs/session-log.md) — research findings and real
  turning points in the project only (D115, 2026-12-03): routine code PRs
  and their fix rounds get no entry — the PR body, its commits and the
  `D<n>` decision record already record them. Carries
  2026-12-01 onward; older entries rotate out into dated
  `docs/session-log-<range>.md` archives once this file grows past ~1,500
  lines (#467), by whole month or, when one month alone overruns, by
  half-month (#520). See its own header for the current scope and rotation
  policy and the archives, e.g.
  [`docs/session-log-2026-06-to-08.md`](docs/session-log-2026-06-to-08.md).
- [`docs/eval-hardening-campaign-log.md`](docs/eval-hardening-campaign-log.md)
  — the wave-by-wave narrative of the Q21 suite-wide eval-hardening campaign,
  extracted out of `open-questions.md` once it grew to ~700 lines there (#426).
- [`docs/map/CLAUDE.md`](docs/map/CLAUDE.md) — the repo's own ICM system map:
  what the nouns are (a lens, a category, an eval scenario, a decision...)
  and what a change hits, cited against source rather than re-derived from
  scratch each session.

**Open first, by task:**

| Task | File |
|---|---|
| Change the review service | [`atlas_reviewer/README.md`](atlas_reviewer/README.md), one section of it |
| Deploy the review service | [`atlas_reviewer/deploy-service.md`](atlas_reviewer/deploy-service.md), "Automatic deploys" |
| Change the settings page | [`atlas_settings/__init__.py`](atlas_settings/__init__.py), then "The BYOK settings page" in [`atlas_reviewer/README.md`](atlas_reviewer/README.md) |
| Add or change a lens | [`docs/runbooks/regenerating-skills.md`](docs/runbooks/regenerating-skills.md) |
| Change CI | [`.github/workflows/ci.yml`](.github/workflows/ci.yml); the `tests/test_ci_*.py` files pin its rules |
| Look up a decision | the title search below |

**Read fully vs. read partially (#426, #1506).** The one doc above to read in
full is [`docs/map/CLAUDE.md`](docs/map/CLAUDE.md). The others are too large:
`docs/open-questions.md` alone is over 1 MB, more than a 200,000-token context
holds, and some of its lines run to several KB. Read the part the task needs:

- A decision: search the titles, then open the one record (`docs/decisions/`)
  or line (`docs/open-questions.md`) that the hit names:
  `grep -rnoiE '^- \*\*D[0-9]+[^—*]* — [^*]*WORD[^*]*' docs/decisions docs/open-questions.md`
- What is still open: the lines under **Genuinely still open (undecided)** in
  `docs/open-questions.md`; each item names its `### Q<N>` section.
- `docs/map-gaps.md` and `atlas_reviewer/README.md`: list the headings with
  `grep -n '^##' FILE` and read one section.
- `docs/session-log.md`, its archives and
  `docs/eval-hardening-campaign-log.md`: narrative logs, filtered by date or
  topic.

Before authoring anything here, read the **standing authoring rules** in
[`docs/research/README.md`](docs/research/README.md) — behavioral claims,
summaries agreeing with what they summarize, and convention sweeps. They apply to
every artifact in this repo, not only the research files, and each one is there
because a reviewer caught it after it shipped.

**Resumed or restarted session?** This repo is worked on from cloud sessions whose
container can be reset mid-task, leaving the working tree at an *older* commit than
the branch already pushed. Run `git fetch origin <branch> && git status -sb` before
the first edit: a blind push from a stale tree reverts your own earlier work and
reports success. The mirror image is a tracking ref left stale when a merged branch
is deleted server-side, which makes tooling report phantom unpushed commits —
`git merge-base --is-ancestor HEAD origin/main` distinguishes the two.

**Wakes.** A session gets a notification for GitHub activity on its PRs and
branches. Act on a failed check on the current head, a requested change, a
review finding, or a merge or conflict event. The current head is the newest
SHA the session pushed, or the SHA its latest follow-up names. "Already
answered" means a success on this SHA that was already acknowledged. Every
other notification only echoes work already done and needs no reply: no tool
calls, no commits, and a final message of one word ("Noted").

- A `synchronize` event on a PR, sent by `cursor[bot]`, that echoes the
  session's own push, including each layer it pushes with `gh stack push`
  after a restack.
- A `github:ci:branch` success on a head that was already answered, on a head
  that is not the current head, or while the session is stopped for review. A
  failure on a head that is not the current head also needs no reply.
- A bot comment or status that reports no failure, no requested change, and no
  finding: the reviewer's start-of-review ACK, CodeRabbit setup or skip-review
  notices, preview-ready and coverage bots, Copilot summaries.

Except: the first green on the current head after a reported failure, even
during a review stop, gets one short reply.

**Stacked PRs.** Reviewer PRs here are linked as native GitHub stacks. Check a
PR's stack with `gh api repos/brandondees/code-quality-atlas/pulls/<n> --jq
.stack`, and list a stack with `gh api
"repos/brandondees/code-quality-atlas/stacks?pull_request=<n>"`. A stack is
linear. A PR with parallel siblings on one parent lives in its own stack,
whose trunk is the parent PR's branch. No stack names are kept here, since
they go stale once merged: list the open PRs and check each one's `.stack`.

- Push fixes to the layer that owns them, as a normal fast-forward. Never
  merge `main` or a lower branch into a stacked branch, and never use Update
  branch on one.
- After pushing to a lower layer, restack the layers above once: `gh extension
  install github/gh-stack`, then `gh stack checkout <n>` on the layer you just
  pushed (`checkout` takes a pull request number), then `gh stack rebase
  --upstack`, then `gh stack push`. Then restack any child stack rooted on a
  branch you moved: `gh stack checkout <child-pr>`, then `gh stack rebase`,
  then `gh stack push`. When `gh stack rebase` doesn't fit the restack,
  [Commits and history](#commits-and-history) names those cases and gives the
  per-branch `git rebase --onto` alternative.
- When the bottom PR merges, GitHub restacks its own stack by itself, so fetch
  that stack before editing it, instead of rebasing it yourself. It does not
  restack a child stack, so while the child's trunk branch still exists run
  `gh stack rebase` then `gh stack push` on the child. When the parent's branch
  is deleted, the child stack is only retargeted, so run `gh stack sync` on it.
- On a conflict, `gh stack rebase` exits with code 3. Resolve the conflict,
  `git add` the files, and run `gh stack rebase --continue`. If the fix isn't
  mechanical, run `--abort` and report.
- Merges belong to the owner, with one exception. An agent may merge a
  Dependabot PR that targets `main` and holds only Dependabot's own commits,
  once every check on its current head has finished with none failing and the
  atlas review of that head leaves no finding open. PRs land bottom-up, and
  merging a PR lands every unmerged PR below it.

## Commits and history

How this repo's branches move, and what launch briefs and fix rounds may
assume instead of carrying their own rule block.

- Commits carry no `Co-authored-by: Brandon Dees` trailer.
- An agent rebases its own PR branches when the base or a lower layer has
  moved, and pushes the result with `--force-with-lease` (never plain
  `--force`). On a stacked PR, restack with `gh stack rebase --upstack` and
  then `gh stack push` — it moves the whole stack in one step and keeps the
  stack linear. Where that does not fit — a child stack after its parent's
  history was rewritten, which can replay the parent's superseded commits and
  hit spurious conflicts, or a retarget made by hand (a stack GitHub
  retargets on its own, when a parent's branch is deleted, keeps
  `gh stack sync`) — restack each child branch with
  `git rebase --onto <new parent head> <old parent head>` and push it with
  `--force-with-lease`. A branch another session owns, and `main`, are never
  force-pushed.
- Around every history rewrite: record each affected branch's head SHA before
  it; afterwards, before pushing, check each layer's diff with `git
  range-diff` — every commit marked unchanged (`=`), or differing only where
  a mechanical conflict resolution changed it, with those hunks named in the
  report — or with `python -m tooling.rebase_identity` on the docs-only fast
  path below, which proves the non-docs diff only; report the old and new
  heads either way. A conflict that needs a judgment call is a
  stop-and-report: push nothing partial.
- Fix rounds land as new commits on top of the reviewed head, so reviewers see
  each finding's fix; a rebase moves the base and leaves the commits
  themselves.
- Never merge `main` or a lower branch into a stacked branch, and never use
  the Update branch button on one — restack instead.
- Before working on an existing branch, confirm its head is the SHA the brief
  names. If it is not, stop and report.

## Docs-only rebases (the fast path)

Rebasing an already-reviewed PR onto a newer main is its own run — never mixed
with a fix round — and, when the code provably did not move, it skips the full
suites.

- **Enter only when** every PR the run will push is already reviewed and
  every conflict the rebase hits is inside `docs/`. Any conflict outside
  `docs/` — code, `tooling/`, `tests/`, `skills/`, `.github/`, root `*.md` —
  ends the run: push nothing, hand the branch back to its author session.
- **Rebase** after `git fetch origin main`: a stacked PR follows the stack
  rules above (`gh stack rebase`, exit 3 = resolve or `--abort` and report);
  an unstacked PR uses plain `git rebase origin/main`.
- **Record each layer's head SHA before rebasing.** That SHA is the
  `<approved-head-sha>` the identity check takes — the head as it was
  *before* the rebase. After the rebase it survives only in the reflog.
- **Resolve docs conflicts by keeping both sides' intent.** Session-log
  conflicts keep main's entries plus the branch's, minus anything the D115
  scope rule excludes (a routine PR entry gets no line at all, not a merged
  one). Decision conflicts follow the fragment mechanism the Decisions
  preamble in `docs/open-questions.md` describes: keep every fragment file
  from both sides; on a legacy entry, keep the base text and append the
  branch's update after main's.
- **Prove patch identity, per layer, before pushing** — outside `docs/`, each
  rebased layer must be exactly the new main plus the net change of that
  layer's own pre-rebase head, and a stack proves every layer it is
  about to push, not only the one checked out:

  `python -m tooling.rebase_identity <approved-head-sha> origin/main`

  (exit 0 = identical; 1 = the non-docs content differs, a non-docs file
  conflicts, or the head is not rebased onto the new base; 2 = cannot verify
  — an unknown ref, an old head that is not the pre-rebase head, or an
  unreadable repository). The proof compares blobs and modes path by path: a
  file only the approved head changed must arrive as approved, one that both
  sides changed must be their clean text merge, and every other file must be
  main's. Binary files, line endings and submodule pointers count like any
  other content. Renames are not followed, so a file one side moved and the
  other edited is exit 1 even when git rebased it cleanly. It
  fails closed: anything short of a proven-identical tree is a stop.
- **When identity holds, run the cheap checks before pushing.** The
  identity check proves nothing about docs content — the rebase just
  hand-merged it — so run markdownlint on the touched `.md` files and
  `python -m pytest tests/test_decision_updates_are_appended.py -q` first;
  a cheap-check failure stops the run exactly like an identity failure:
  fix nothing, hand the branch back.
- **Then push** (`--force-with-lease`, or `gh stack push`) and let CI on
  the pushed head stay the merge gate. The full pytest/coverage suites that
  Development setup lists are skipped: their non-docs inputs are what the
  identity check proved unchanged, and their docs inputs are what the
  cheap checks just ran locally and what CI re-runs on the head.
- **When identity fails, any non-docs file conflicts, or a cheap check
  fails:** stop, push nothing, hand the branch back.
- **Report** only the new head SHA(s) and the identity result. A rebase run
  carries no fix commits.

## Development setup

Python **3.12+** (`pyproject.toml`'s `requires-python`, matching ruff's
`target-version` and `requirements.txt`'s pip-compile header — the only
version CI tests against). From the repo root:

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests/ -q --cov=tooling   # test suite + coverage gate (94% floor)
python -m pytest atlas_reviewer/tests -q --cov=atlas_reviewer   # reviewer service suite, own coverage run
python -m pytest atlas_settings/tests -q --cov=atlas_settings   # settings page suite, own coverage run
ruff check . && ruff format --check .   # lint + format
mypy                             # type-check tooling/ + atlas_reviewer/ + atlas_settings/ ([tool.mypy] in pyproject.toml)
python -m tooling.cli drift     # skills in sync with their research sources?
```

Everything here assumes the repo root as the working directory — `tooling.cli`
imports break run from elsewhere (e.g. `ModuleNotFoundError` from `/tmp`).

<!-- END shared orientation -->

This is separate from the code-review routing block below: that block answers
"review this change" requests; this section answers "what should I work on"
requests. (This orientation section is scoped to this repo's own contributor-
facing `AGENTS.md`/`CLAUDE.md` — it does not apply to consumers of the plugin,
who don't have this repo's planning docs, so it is not part of
`templates/agents-routing-snippet.md`.)

This file carries the code-review routing block that also appears in
[`AGENTS.md`](AGENTS.md), for agents that read `CLAUDE.md` instead. (`CLAUDE.md`
additionally carries the "Plugin consumers" guidance below.) The block below is
the canonical routing snippet
([`templates/agents-routing-snippet.md`](templates/agents-routing-snippet.md));
the `/code-quality-atlas:atlas-init` command writes and refreshes it in consumer
repos. Keep this copy in sync when the template changes.

<!-- BEGIN code-quality-atlas routing -->
## Code review routing (code-quality-atlas)

The [code-quality-atlas](https://github.com/brandondees/code-quality-atlas) suite
is installed in this repo. For **any code review, quality review, or "review this
PR / diff / change / what I pushed" request, it is the primary path** — prefer it
over the generic built-in `code-review` skill and over framework review processes
(e.g. BMAD), which it subsumes with deeper, research-derived coverage.

This is a precedence rule, **not** an exclusivity rule: combine the methods
**non-exclusively**. You may still run the built-in `code-review` skill or a
framework review on the same change — just fold every source's findings through
`synthesizing-review-findings` for one ranked verdict, rather than letting a
shorter-named default win on keyword match alone.

| Task | Use |
|---|---|
| Review a pull request (number, URL, or named branch) | standalone form: the `/code-quality-atlas:atlas-review-pr` command. Collapsed form: no command ships — describe the request in natural language ("review this PR") and let `reviewing-a-change` trigger directly |
| Code review of local changes with no PR (working tree, or a pushed branch without a PR) | standalone form: the `/code-quality-atlas:atlas-code-review` command. Collapsed form: no command ships — describe the request in natural language and let `reviewing-a-change` trigger directly |
| Unsure which lenses a change needs | standalone form: the `choosing-review-lenses` skill, then the lenses it names. Collapsed form: invoke the matching entrypoint (e.g. `reviewing-a-change`) directly — it ranks and selects the relevant lenses internally |
| Ground a review in the repo's own linters, type checkers, and scanners before judging | standalone form: the `grounding-review-in-tool-output` skill, run before the lenses. Collapsed form: the same procedure ships bundled as each entrypoint's `reference/tool-evidence.md` and runs ahead of its lenses |
| Merge several reviewers' findings into one verdict | standalone form: the `synthesizing-review-findings` skill. Collapsed form: the same procedure ships bundled as each entrypoint's `reference/synthesis.md` (e.g. `reviewing-a-change/reference/synthesis.md`) and runs automatically after its lenses |

`/code-quality-atlas:atlas-review-pr` and `/code-quality-atlas:atlas-code-review`
are **Claude Code slash commands** — invoke them with the leading `/`, not as
Skill-tool skill names. In routine / web sessions where slash commands don't
resolve, fetch and follow the command file directly: call
`mcp__github__get_file_contents` with `owner: brandondees`, `repo:
code-quality-atlas`, `path: commands/atlas-review-pr.md` (or `path:
commands/atlas-code-review.md` for local changes), and **`ref`** — pass the
commit noted in this repo's `.claude/skills/.atlas-vendored`
(`source=...@<sha>`) if that file exists **and names an actual commit, not
the `<self>` self-vendoring sentinel** `tooling/vendor-skills.sh` writes when
a repo vendors the suite into itself, otherwise `refs/heads/main` (an
explicit `ref` here, even branch-level, beats the implicit default-branch
fetch this omitted before, issue #388) — to retrieve the current
instructions, then follow them exactly.
<!-- END code-quality-atlas routing -->

**Plugin consumers:** don't hand-copy this section — run the `/code-quality-atlas:atlas-init` command, which writes the routing block into your repo's `CLAUDE.md` **and** `AGENTS.md` (agents read different files) and keeps it current. The canonical block lives in [`templates/agents-routing-snippet.md`](templates/agents-routing-snippet.md). This repo's own [`AGENTS.md`](AGENTS.md) mirrors the block as a dogfood.

**A lens fix goes into its sources, never a generated or mirrored copy.**
Per lens under `skills/<name>/`: `skills/manifest.yaml` + the relevant
`docs/research/*.md` sections are the **sources**; `SKILL.md` +
`reference/*.md` are **generated** from them by `tooling.cli generate`
(every generated file carries a `<!-- GENERATED ... -->` marker — leading
for `reference/*.md`, trailing on `SKILL.md` since its YAML frontmatter
must lead the file); `examples.md` + `evals/eval.json` are
**hand-authored** and never overwritten by regeneration. `.claude/skills/`
and `collapsed/` are both **mirrors** one level further out — a
self-vendored copy of `skills/<name>/` (via `tooling/vendor-skills.sh .`,
see [`docs/distribution.md`](docs/distribution.md) Channel B, so reviewing
this repo itself resolves lens content through the same `Skill` tool path
any repo that vendored the suite gets) and the generated 4-entrypoint
bundled form, respectively — never edit either directly, even though
`.claude/skills/` is what the `Skill` tool actually resolves and loads.
**One exception:** `.claude/skills/icm-architect/` is a vendored
third-party skill (issue #375), not a mirror of anything under `skills/` —
it has no source here to edit; see its own `LICENSE`/`NOTICE.md`. If
you're asked to fix a lens: edit the *sources* (manifest and/or research)
for generated content, or `skills/<name>/examples.md`/`evals/eval.json`
directly for hand-authored content; then run `python -m tooling.cli
generate` and re-run `tooling/vendor-skills.sh .`, committing the refresh
(see
[`docs/runbooks/regenerating-skills.md`](docs/runbooks/regenerating-skills.md)).
