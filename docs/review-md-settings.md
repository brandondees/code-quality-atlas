# REVIEW.md settings for the reviewer service

Every `review_*:` line that a repository's root `REVIEW.md` can carry. A line
stands on its own, at the very start of the line, as `key: value`; text after
a `#` is a comment, and fixed words such as `on` are read without regard to
case. A list is comma-separated. A key may appear once. Keep a line out of
code fences: the admission settings are not read there.

The reviewer service (and its `agentic-review` command) reads these lines. The
`/atlas-review-pr` command reads the prose of the file instead, and none of
the lines below.

**When a change takes effect** depends on where the line is read from:

- **merge base**: the tree the pull request branched from. A change applies to
  pull requests branched, or rebased, after it is merged. A pull request
  cannot change these lines for its own review.
- **default branch**: the file as it stands there when the service needs it. A
  change applies as soon as it is merged, to open pull requests too.

A line that the service cannot use is ignored, its default stands, and a note
says so: in the review for most keys, and in the service's log for the
admission keys (the first six default-branch keys below). A file over 64 KiB
is not read, which the review also says.

**Path patterns** are matched against the whole path from the repo root,
without regard to case. Write a directory as `src/payments/**`, with no leading
`/`; `src/payments` and `src/payments/` match no file. `*` and `?` are the
only wildcards, and `*` also crosses `/`. A line holds at most 32 patterns.

| Key | Values | Default | Read from | Purpose | Decision |
| --- | --- | --- | --- | --- | --- |
| `review_ceiling_usd` | dollar amount, such as `25` or `7.50` | the installation's ceiling, else the operator's ($10) | merge base | Most dollars one review may spend, up to the operator's maximum | D68 |
| `review_wall_seconds` | whole number, 1 to 999999 | derived from the diff and the lens count | merge base | How long one review may run | D1165 |
| `review_grounding_budget_seconds` | whole number, 1 to 3600 | `600` | merge base | Time for the repo's own CI commands before the lenses start | #1012 |
| `review_model_tier` | `fast`, `standard`, `strong` | `standard` | merge base | The model tier the reviews run on | D1172 |
| `review_strong_paths` | path patterns | none | merge base | A change that touches one runs on the strong tier | D1172 |
| `review_fast_paths` | path patterns | none | merge base | A change wholly inside them runs on the fast tier | D1175 |
| `review_mode` | `quick`, `deep` | `quick` | merge base | How deep the reviews go | D1303 |
| `review_deep_paths` | path patterns | none | merge base | A change that touches one runs in the deep mode | D1303 |
| `review_sibling_search` | `on`, `off` | on in the deep mode only | merge base | Search the tree for the same defect at other sites | D1308 |
| `review_dependency_advisories` | `on`, `off` | `on` | merge base | Send the package names and versions a change pins to the public OSV database | D1321 |
| `review_suggestions` | `on`, `off` | `off` | merge base | Offer one-click fixes on findings | D1328 |
| `review_issue_requirements` | `optional`, `required`, `off` | `optional` | merge base | Whether a missed requirement of the closed issue sets the verdict | D1329 |
| `review_risk_paths` | path patterns | none | merge base | A change that touches one is at least elevated risk, so its merge verdict is never `clean` | D1301 |
| `review_ci_bypass` | `allow`, `never` | `never` | merge base | Recommend the expedited process for a trivial change; nothing is skipped | D1301 |
| `review_merge_verdict` | `on`, `off` | `off` | merge base | Publish the `atlas/verdict` commit status | D1326 |
| `review_merge_verdict_max_lines` | whole number, 1 to 10000 | `100` | merge base | Most changed lines a `clean` merge verdict allows | D1326 |
| `review_lens_include` | lens names | none | merge base | Lenses to run besides the picked ones | D69 |
| `review_lens_exclude` | lens names | none | merge base | Lenses to leave out; a floor lens stays | D69 |
| `review_path_include` | path patterns | none | merge base | Files to read first; no file is left out | D85 |
| `review_path_exclude` | path patterns | none | merge base | Files to read last; no file is left out | D85 |
| `review_generated_files` | `deprioritize`, `normal` | `normal` | merge base | Whether generated files are read last | D85 |
| `review_base_include` | branch names, with one trailing `*` allowed | every branch | default branch | Review only pull requests into these branches | #756 |
| `review_base_exclude` | branch names, with one trailing `*` allowed | none | default branch | Do not review pull requests into these; wins over the include | #756 |
| `review_skip_events` | `opened`, `synchronize`, `ready_for_review`, `edited` | none | default branch | Events that start no automatic review | #761 |
| `review_requesters` | `owner`, `permission:<write, maintain or admin>`, `user:<login>`, `team:<org>/<slug>` | the repository's owner, or the operator's login | default branch | Who may ask for a review | D1055 |
| `review_request_actions` | `review_requested`, `assigned` | both | default branch | Which GitHub controls count as asking | D1055 |
| `review_request_teams` | `<org>/<slug>` entries | none | default branch | Teams whose requested review counts as asking | D1055 |
| `review_severity_floor` | `blocker`, `major`, `minor`, `nit` | `nit` (every finding) | default branch | Post findings at or above this severity | D84 |
| `review_post_verbosity` | `full`, `brief` | `full` | default branch | How much the posted review holds | D84 |
| `review_test_commands` | commands of up to 8 plain tokens | none | default branch | Commands proposed for the test tool; each needs the operator's approval | D88 |
| `review_setup_commands` | up to 4 commands of up to 8 plain tokens | none | default branch | Installs that run before the review, with the network on | D95 |
| `review_setup_files` | up to 4 file paths | none | default branch | The files the setup commands read | D95 |
| `review_setup_outputs` | up to 4 paths, `~/` for the runner's home | none | default branch | What the setup builds that the test tools need | D1265 |
| `review_verify_commands` | commands, as for the setup | none | default branch | Commands that prove the environment works; run by `env_validate`, not by a review | D1208 |
