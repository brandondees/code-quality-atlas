---
description: >-
  Set up (or refresh) code-quality-atlas routing in this repo: write the review
  routing block into the repo's CLAUDE.md and AGENTS.md so agents prefer the atlas
  suite for code review / quality review / PR review over the generic built-in
  code-review skill and over framework reviews (e.g. BMAD), combining them
  non-exclusively. Also lists the repo's own guideline files in REVIEW.md so the
  reviewer follows them, and gitignores the plugin's per-session lens-coverage state.
  Idempotent — run it after installing the plugin, and again to pick up routing
  updates. Use when asked to "set up", "init", "configure", or "wire up"
  code-quality-atlas in a repo.
argument-hint: "(no arguments)"
allowed-tools: Read, Edit, Write, Bash, Glob
---

You are setting up **code-quality-atlas routing** in the current repository so
that future agent sessions prefer this suite for code review without the user
naming a skill first. This makes "update CLAUDE.md / AGENTS.md with review
direction" a one-command default step of installing the plugin.

The mechanism: the suite's entrypoints can lose a keyword-match race against the
shorter-named built-in `code-review` skill. An explicit routing block in the
repo's memory files (which agents read at session start) is the deterministic
override.

## 1. Locate the target files

Work at the **repository root** (`git rev-parse --show-toplevel`). The two target
files are `CLAUDE.md` and `AGENTS.md` there — write **both**, since different
agents read different files. Create either if it does not exist.

## 2. The block to install

**The template is the source of truth.** If the plugin clone is reachable, read
the block verbatim from `templates/agents-routing-snippet.md` (the text between
its `BEGIN`/`END` markers) and install *that* — it is always current. A bare
relative path only resolves when the current working directory happens to be
the plugin clone itself; when this command runs as an installed Claude Code
plugin inside a consumer repo (the ordinary case `/code-quality-atlas:atlas-init`
is built for), read it from `${CLAUDE_PLUGIN_ROOT}/templates/agents-routing-snippet.md`
instead — `${CLAUDE_PLUGIN_ROOT}` is the plugin's own installed location, not
the consumer repo's working directory. Use the embedded copy below only as a
**fallback** when neither path is reachable (e.g. an offline or web session
with no plugin clone and no `${CLAUDE_PLUGIN_ROOT}` on disk); it is enforced
byte-identical to the template by `tests/test_routing_snippet_sync.py`, which
fails CI on any drift between the two:

```markdown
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
```

## 3. Install idempotently

For **each** of `CLAUDE.md` and `AGENTS.md`:

- **File missing** → create it with a top-level `# <repo name>` heading, a blank
  line, then the block.
- **Block already present** (the `<!-- BEGIN code-quality-atlas routing -->`
  marker exists) → replace everything between the `BEGIN` and `END` markers
  (inclusive) with the current block. Leave the rest of the file untouched.
- **File exists, no block** → append the block at the end (preceded by a blank
  line). Do not reorder or rewrite the user's existing content.

Never duplicate the block. Match on the marker, not on the heading text.

## 4. Ignore per-session lens-coverage state

The plugin install path registers `track-lens-reads.sh` via `hooks/hooks.json`,
which writes one per-session state file to
`.claude/.atlas-lens-coverage/<session_id>.txt` in the **consumer** repo on
every session that loads a lens — regardless of whether `lens-coverage-gate`
is turned on. Nothing in the plugin path previously told the consumer repo to
ignore this, so each review session left a new untracked file in the working
tree (issue #551).

For the target repo's `.gitignore`:

- If the file doesn't already contain the exact line
  `.claude/.atlas-lens-coverage/`, append it — preceded by a blank line if the
  file is non-empty — using the same comment
  `tooling/vendor-skills.sh`'s `vendor_lens_coverage_hook` writes for the
  vendoring path, so both paths converge on identical wording instead of two
  near-duplicate entries:

  ```gitignore
  # Per-session lens-coverage state (code-quality-atlas hooks/lens-coverage/) -- ephemeral, never committed
  .claude/.atlas-lens-coverage/
  ```

- If that exact line is already present anywhere in the file, leave it
  untouched — don't add a second entry.
- Create `.gitignore` if it does not exist.

## 5. Point REVIEW.md at the repo's own guidelines

The reviewer judges a change against the atlas lenses **and** against the
rules this repo has already written down. It finds those rules through one
place: the `## Repository guidelines` section of the repo-root `REVIEW.md`,
read from the base side like the rest of that file, never the PR head.
`checking-doc-claims-against-code` opens the files listed there and applies
their prose rules to changed documentation. The other lenses do not open
the files (the reviewer service gives each lens `REVIEW.md`'s text; the
`/atlas-review-pr` command does not). So fill that list now.

1. **Find the repo's guideline files.** Look at the repo root, `docs/`, and
   `.github/` for files that state rules a contributor or reviewer must follow:
   `CONTRIBUTING.md`, style or writing guides, `SECURITY.md`, architecture or
   coding standards, ADR or decision-process docs, and sections of `README.md`,
   `CLAUDE.md`, or `AGENTS.md` that carry rules rather than orientation. Read
   `CLAUDE.md` and `AGENTS.md` (outside the routing block) for links to further
   rule files and follow them one level. List a file only when it states rules;
   a file that only describes the project is not a guideline.
2. **Write the list.** Each entry is one bullet: the path in backticks, an em
   dash, and one line on what it governs, naming the section when only part of
   the file is rules (for example ``- `docs/style.md` — "Claims": every
   behavioural sentence cites the code``). Put the bullets between the
   `<!-- BEGIN repository guidelines -->` and `<!-- END repository guidelines -->`
   markers.
3. **Install idempotently**, the same way as step 3:
   - **No `REVIEW.md`** → copy `templates/REVIEW.md` whole to the repo root
     (from `${CLAUDE_PLUGIN_ROOT}/templates/REVIEW.md`, or the clone's
     `templates/REVIEW.md`), then fill its list. Copy the whole template, not
     only this section: `/atlas-review-pr` falls back to the template only
     when the repo has no `REVIEW.md` at all, so a file holding just this
     section would drop the template's floor-per-round, round cap and
     unresolved-findings policy for the repo. The template's machine settings
     ship commented out, so a full copy reviews exactly as no file did.
   - **`REVIEW.md` exists with the markers** → this is a refresh. Keep every
     bullet already there unless its file no longer exists, keep the user's
     order and wording, and ask the user before adding a newly found file (it
     may be one they removed on purpose).
   - **`REVIEW.md` exists without the section** → append the section, heading
     and markers included, at the end.
4. **Show the user the list** and say it can be edited by hand: the reviewer
   follows whatever the list names, nothing more.

If no guideline files are found, still install the section with the
template's "none listed yet" line, so the place to add them exists.

## 6. (Optional) Uninstalling

If the user asks to remove code-quality-atlas routing from this repo (rather
than install or refresh it) — issue #389, this command previously had no
removal step of its own, only idempotent install/refresh: for each of
`CLAUDE.md` and `AGENTS.md` that carries the block, delete everything between
the `<!-- BEGIN code-quality-atlas routing -->` / `<!-- END code-quality-atlas
routing -->` markers, inclusive, leaving the rest of the file untouched — the
mirror image of step 3's "Block already present" replacement. If deleting the
block leaves a file with nothing else in it, ask the user whether to delete
the file too rather than doing so unprompted. This only removes the routing
block this command wrote; it does not touch the `.gitignore` entry from step 4
(harmless to leave even without the plugin installed), the `REVIEW.md`
guidelines section from step 5 (the repo's own list, useful without the plugin), a vendored
`.claude/skills/` copy (`tooling/vendor-skills.sh <target-repo-dir>
--uninstall`), an installed plugin (`/plugin uninstall`), or any of the other
channels — see `docs/install.md`'s "Uninstalling" section for the full
per-channel list.

## 7. (Optional) PR-automation policy

If this repo runs the hands-off PR reviewer (`/atlas-review-pr` on a schedule or
trigger), mention that the `REVIEW.md` step 5 installed or refreshed is also
where the convergence policy is tuned (see
`docs/runbooks/pr-review-automation.md`). Change its settings only if the user
asks — the defaults suit interactive review.

## 8. (Optional) Team preferences overlay

If the user wants to start recording the team's own ratified opinions — house
conventions a lens would otherwise nag against, threshold tweaks, scoped
exemptions for frozen/legacy/generated paths, or dialing up improvement-nit
suggestions — there are two ways in, both optional, and neither auto-triggered
by this command:

- **Template** — copying `${CLAUDE_PLUGIN_ROOT}/templates/preferences-template.md` to
  `.code-quality-atlas/preferences.md` in the repo root bootstraps a blank,
  hand-authored skeleton (see `docs/team-preferences-overlay.md`).
- **Inference** — running `/code-quality-atlas:atlas-propose-preferences`
  interviews the repo (linter configs, recurring patterns, `CLAUDE.md`/ADRs)
  and drafts candidate entries to `.code-quality-atlas/preferences.proposed.md`
  for the user to ratify item by item.

Mention both only if the user asks; only fill in `.code-quality-atlas/preferences.md`
entries the user actually confirms — an unratified guess in this file is worse
than an empty one (see the template's own guardrail comment, and the inference
command's per-item ratification rule). It has no effect on floor-tier findings
(security, correctness, migration/data safety, concurrency) beyond
`acknowledge`, which keeps them visible and non-blocking, never silent.

## 9. Report

Summarize what changed: for each file, whether it was created, had its block
inserted, or had an existing block refreshed (and note "no change" if the block
was already current). Also report whether `.gitignore` was created, appended
to, or already had the lens-coverage entry, and whether `REVIEW.md` was created
or had its guidelines list added or refreshed, with the files it now lists. Show the user the inserted/updated
block once so they can see what landed.
