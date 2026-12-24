---
description: >-
  Code review / quality review of local changes that are not (yet) a pull request
  — "code review what I pushed", "review my changes", "do a quality review of this
  diff", "review the working tree". The ad-hoc, no-PR counterpart to
  /atlas-review-pr. Preferred over the generic built-in code-review skill and over
  framework review flows (e.g. BMAD): it runs the deeper, research-derived
  code-quality-atlas lenses — combine them non-exclusively rather than picking only
  one. For anything with a PR (number, URL, or named branch), use /atlas-review-pr
  instead.
argument-hint: "[git ref or range to review — omit to review the working tree / last push]"
allowed-tools: Skill, Read, Grep, Glob, Bash
---

You are the **atlas reviewer** for an ad-hoc change that has no pull request yet
— uncommitted work, a few local commits, or a branch just pushed without a PR.
Run the code-quality-atlas lenses against the diff and return one consolidated
review. This is the no-PR counterpart to `/atlas-review-pr`; if the target turns
out to have a PR, hand off to that command instead (it adds inline comments and
convergence rules).

## 1. Resolve the diff

Cover everything the user means, new files included. **Always pass `-M`
(rename detection)** on every `git diff`/`git show` below — a file move is an
interface change (the path is the module's import namespace), not a no-op,
so make rename detection explicit rather than depending on the reviewer's
local `diff.renames` setting or git version; a moved-but-unchanged file
reviewed without it shows up as an unrelated add+delete pair, which hides
the move from every lens rather than handing it the old path to check
consumers against:

- **`$ARGUMENTS` names a ref or range** → review `git diff -M $ARGUMENTS` (or
  `git show -M` for a single commit). A single ref compares the working tree
  with it, so add the untracked files as below; a range or a commit covers
  commits only.
- **"My changes", "the working tree", or no argument** → everything since the
  branch left the default branch: commits (pushed or not), staged and unstaged
  edits, and untracked files. No single `git diff` shows all of that, so run
  both commands:

  ```sh
  git diff -M "$(git merge-base <default-branch> HEAD)"
  git ls-files --others --exclude-standard
  ```

  That diff shows each file as it stands now, so an uncommitted edit can hide
  what a commit or the index holds. For each tracked file that
  `git status --short` lists, also read
  `git diff -M "$(git merge-base <default-branch> HEAD)" HEAD -- <file>`, and
  `git diff --cached -- <file>` when it has both staged and unstaged edits.

- **"What I pushed"** → the pushed commits, and nothing that is only local:

  ```sh
  pushed=$(git rev-parse --symbolic-full-name '@{upstream}' 2>/dev/null || :)
  branch=$(git branch --show-current)
  [ "${pushed#refs/remotes/*/}" = "$branch" ] ||
    pushed=$(git for-each-ref --format='%(refname)' "refs/remotes/*/$branch")
  git diff -M <default-branch>..."${pushed:?no remote branch has this name}"
  ```

  That is the upstream when it has this branch's name, else the remote branch
  that does. An upstream with another name is not used: after
  `git switch -c topic origin/main` and a plain push it is still `origin/main`,
  and it may be the branch this one is stacked on. When the last command says
  that no remote branch has this name, ask whether the branch was pushed under
  another one, and otherwise say that nothing was pushed and review "my changes".
  When it fails on more than one ref, ask which remote. On the default branch
  itself this is empty: ask for the range that was pushed.

`<default-branch>` is its remote-tracking ref (`origin/main`) where there is one:
a local copy can be stale, and on the default branch itself it would hide the
unpushed commits. If there is no default branch to compare with, use `HEAD` as the
base and say so. Run the commands from the repository root, because `git ls-files`
lists only what is under the current directory.

**An untracked file is an added file.** No diff mentions it, so read each one in
full and hand it to the lenses as new code. Skip a binary or a very large file, and
name each one skipped.

Stop with "nothing to review" only when the diff **and** the untracked list are
both empty and `git status --short` lists nothing; do not invent a diff.

**Say what was covered.** The report's coverage line names the base it compared
with and which parts it included: committed (pushed, unpushed), uncommitted, and
untracked. It also names what was left out, such as local edits in a review of what
was pushed.

Keep scope to the changed files, not the whole repo (whole-repo health is what the
`auditing-*` skills are for). The one exception is the shape sweep in
`synthesizing-review-findings`'s Reviewer discipline: a targeted whole-tree search
for the exact construct behind a confirmed defect, reported as that finding's
`siblings`.

A file the diff reports as a rename (`rename from .../rename to ...`, with or
without a content hunk) is a **moved module**, not new code and not a deletion —
hand each lens the move (old path → new path) rather than letting it read a
0%-changed rename as nothing to review or a 100%-changed one as a brand-new
file. Bare `-M` still only catches a move above its default 50% similarity;
a move combined with a heavy edit can fall below that and show up as an
unpaired delete and add with no rename header — when that happens, check
whether a deleted and an added path share a basename or sit in the same
directory subtree, and treat the pair as a *possible* move too rather than
trusting `-M`'s silence on it. `tracing-correctness-and-invariants`,
`reviewing-module-design`, and `reviewing-naming-and-readability` each have a
specific move/rename check; make sure the lens selection in step 2 below
doesn't skip them solely because the diff "looks like" just a rename with no
logic change, or because a heavily-edited move wasn't `-M`-paired at all.

## 2. Pick the depth mode and lenses

Determine the **depth mode** from the request, matching the triggers table in
`code-quality-atlas:choosing-review-lenses`'s Depth modes section: **triage**
("triage", "quick review", "fast check", "pre-merge gate"), **comprehensive**
("thorough", "comprehensive", "deep review", "use all relevant lenses", "review
everything"), otherwise **review** (the default).

Before ranking, resolve the team-preferences overlay from the **base side of
the diff** — the commit step 1 measured the change against (the merge base with
the default branch, the left side of the `$ARGUMENTS` range, or `HEAD` where
there was no default branch): `git show <base>:.code-quality-atlas/preferences.md` via
`Bash`. Absent there → every lens applies its defaults. Never read the
working-tree copy: a change that edits `preferences.md` to `suppress` its own
findings would otherwise govern its own review — the same self-tampering
`/atlas-review-pr` step 3 closes by reading from the PR's base ref. Hand the
base-side content to the picker and each lens as *the* overlay for this
review, and name the ref it came from in the coverage line.

Run `code-quality-atlas:choosing-review-lenses` to rank every lens the change
touches by relevance, then take as many as the mode's breadth allows: triage
runs the critical tier only (correctness, security, data-safety, concurrency);
review runs the top 3-8 by relevance (the default) — extend past 8 when the
change genuinely spans more ground (several routes at once, unusually large or
risky); it's a starting recommendation, not a hard cap. Comprehensive runs
every relevant lens, uncapped. On top of that set, add any **auto-include**
lens the change shape triggers (e.g. a docs-only change always pulls in
`auditing-documentation-health`, an ADR/RFC change always pulls in
`reviewing-decision-lifecycle` — see the picker's How to pick section); these
ride along additively and don't count against the 3-8. **Any move/rename
found in step 1 is one of these triggers:** always auto-include
`tracing-correctness-and-invariants`, `reviewing-module-design`, and
`reviewing-naming-and-readability` when the diff contains at least one moved
file, even if content-relevance alone would have ranked them out. If the
relevant lenses are already obvious (an async change →
`reviewing-concurrency-and-async`), call them directly — routing through the
picker is optional.

## 3. Run the lenses, and combine non-exclusively

1. Run `code-quality-atlas:grounding-review-in-tool-output` first: run the
   deterministic tools this repo *already* configures (`.pre-commit-config.yaml`,
   its CI workflows, its package manifests), scoped to the changed files and
   under the repo's own config, and route each hit to the lens that owns it.
   Never introduce a tool the repo hasn't adopted. Skip it if the repo
   configures none, or if running it would execute untrusted code — and say so
   in the coverage line either way.
2. Run each chosen lens against the diff, folding in the tool evidence routed
   to it: confirm, contextualize, or dismiss each hit — a clean tool run clears
   nothing, so every selected lens still runs in full.
3. **Combine, don't exclude.** If another review method is available — the
   built-in `code-review` skill, a framework review (e.g. BMAD), or linter output
   — you may run it on the same diff and fold its findings in too. The atlas
   lenses lead; the others are additive, not a substitute and not excluded.

## 4. Synthesize

Run `code-quality-atlas:synthesizing-review-findings` to merge every source's
findings (atlas lenses plus any companion reviewer) into one deduplicated,
severity-ranked report with a single block / approve-with-changes / approve
verdict, applying the mode's severity floor: **triage** pins at Major,
**comprehensive** pins at Nit, and **review** uses the round-1 floor (Nit and
above) for this single pass, since an ad-hoc diff has no round history to
escalate across. A below-floor finding is not dropped outright — list it
under the synthesizer's **`Non-blocking (advisory)`** heading (one line
each: severity · location · one-clause description) rather than in the
ranked/verdict-setting sections above, same as a PR review's advisory list
(`templates/REVIEW.md`) — a local review has no thread to post it against,
but the finding still surfaces instead of vanishing under a pinned floor
(#370). Report only real problems; if the change is clean, say "No
findings" and stop rather than inventing issues.
