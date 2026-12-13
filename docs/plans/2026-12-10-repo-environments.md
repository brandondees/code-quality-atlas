# Plan: a repo's review environment — defined, validated, maintained

**Status: proposed 2026-12-10; Brandon answered Q1 and Q3 the same day
("do both 1 and 3, CI first") — validation runs in the owner's CI and in
the service, CI first, and the non-fatal failure policy (§5) lands first,
as D1203. Q2 answered the same day: explicit commands plus verify
first (D1208, which adds `review_verify_commands:` and the owner-side
validator). Q4 answered 2026-12-13: generalize the archive now, for
any language (D1265; §9 has the design). Q5 answered the same day:
service dependencies are in scope (§9.4). §9 corrected the same day
(D1266): every execution call works in a fresh copy of the PR tree, so
outputs are linked into each copy, and slice 1 is Node end to end. Of
the rest, §5's
first slice and the CI half of validation (§4) are built.**
Brandon asked for this plan on 2026-12-10, after four consecutive
diagnostic PRs (#1195, #1198, #1199, #1201) chased why this repo's own
`REVIEW.md` setup line failed inside the review sandbox. The open
choices are in §7; D95's fail-closed rule is what §5 amends, for a
failed setup command only (D1203 records it); the rest of D95 stands.

## 1. What we are solving for

A repo owner should be able to set the review app up for their repo so
that it uses **all the CI evidence and the codebase's own dev tooling**
(tests, linters, type checkers, build) to find and verify problems. That
needs three things the service does not give an owner today:

1. **A way to define the repo's environment** that is not specific to
   one language. Python's tooling is the brittle case we hit, not the
   only one.
2. **Proof that the environment works** before a review relies on it.
3. **A way to keep it working** as the project's dependencies and
   tooling move, without finding out from a failed review.

Making a broken setup non-fatal is part of this (§5), but it is the
safety net, not the goal: an owner should be able to get to a working
environment and stay there.

## 2. What exists today

Each item is read from the code or the docs, at `main` on 2026-12-10.

- **The spec is a command list.** `REVIEW.md`'s `review_setup_commands:`
  and `review_setup_files:` lines (grammar in `repo_config.py`) declare
  commands and the default-branch files they need. `{python}` is bound
  to the interpreter the runner resolved itself, and may also appear as
  an argument. `{uv}` is bound to the image's uv by absolute path
  (the first executable of `/usr/local/bin/uv` and `/.sprite/bin/uv`,
  D1235) and is allowed only as the program token
  (`interpreter.py`, `runner.py:setup_command_script`, `REVIEW.md`).
- **It runs fresh, per lens, every review.** `_setup_phase` resolves an
  interpreter, uploads the declared files, runs each command with egress
  allowed, then the policy flips to deny-all. Any failure raises a
  `BoundaryError` and the run ends with every lens `not_run`. The
  rule is D95's, as the `_setup_phase` docstring states it: "a setup the
  repo declared and did not get is not a review to continue".
- **A baked-archive path exists.** `toolchain.py` hashes the spec into an
  identity, bakes a venv once on a trusted host (`bake-toolchain`), and
  ships the archive into each runner; with no matching archive the run
  falls back to the setup phase. Its own docstring records why it is an
  archive and not an image: the Sprites API had no image-bearing create
  or create-from-checkpoint at OpenAPI 0.1.12 *(verify against the
  current API before relying on it)*. The archive is Python-shaped: it
  needs the bake's interpreter path to match the runner's (`{uv}` as a
  bake command is refused, `toolchain.bake_toolchain`).
- **Nothing runs or checks a spec's commands before a review uses
  them.** The grammar is checked up front (`repo_config.py` names an
  unusable `review_setup_commands:` line before the run), but whether
  the commands actually work in the sandbox is first learned when a
  review fails. #1093's reviews since #1199 are the instance: the same
  failure each time, with no way for the owner to see it coming or check
  a fix without posting a review.
- **CI evidence is already read separately.** D73 (Part A of
  [`2026-11-13-agentic-execution-and-ci-evidence.md`](2026-11-13-agentic-execution-and-ci-evidence.md))
  first gave the lenses the head SHA's check runs and workflow state,
  and D96 widened that to whole-branch CI evidence with job logs, where
  only head-SHA evidence counts as current. That is the *results* half. This plan is the *reproduce locally* half.

What the #1093 failure showed, and what it did not. The note, in the
form D1199 gave it and D1201 extended with the answered-candidates
list, named the interpreter and the one candidate the resolve step
answered for (`/usr/bin/python3:3.14.4`, no pip), on the review run
after the D1201 deploy. It did not show why pyenv was
missing from the answer, and a fresh Sprites 2 sprite probed by hand on
2026-12-10 listed the pyenv interpreter first, so the cause is still
unknown. This plan does not need it: a validated environment makes the
cause visible to the owner at validation time, and a CI-derived source
(§3.1) runs the owner's own steps instead of relying on the sandbox's
python. Whether the archive carrier can serve repos that are not
venv-shaped was Q4; §9 has the answer and its design.

The cause, found 2026-12-12 (D1235): the Sprites 2 image was rebuilt on
2026-12-11 (Ubuntu 26.04) and installs its languages with mise. A fresh
runner has no `/.sprite/languages` tree and no `/.sprite/bin/uv`; its
Python with pip is `/usr/local/share/mise/installs/python/3.14.8/bin/python3`
and its uv is `/usr/local/bin/uv`. The resolve step only knew the pyenv
and system shapes, so it could only answer for `/usr/bin/python3`, which
has no pip. The probe that reproduced it is `probe-runner --sequence
setup-timing` run on the service machine, the same path a review takes.

## 3. The environment, as a thing with a definition

An **environment** is:

- a **source**: how to build it (§3.1);
- **verify commands**: commands that must pass inside the built
  environment for it to count as working (`pytest --collect-only -q`,
  `ruff --version`, `tsc --noEmit`). Verification is what turns "the
  install exited 0" into "the tools the lenses will call exist";
- an **evidence set**: the commands the reviewer may run as tool
  evidence (test, lint, type-check, build), named so a lens can cite a
  result by name instead of improvising a command line.

It is identified by a hash over its source and declared files (the
toolchain archive's identity, generalized), and it has a **state**:
`unvalidated`, `validated @ <default-branch sha>`, or `failing`.

### 3.1 Sources, easiest for the owner first

| Source | The owner writes | Why it is easy to maintain |
|---|---|---|
| **CI-derived** | Names a workflow job (`review_env_from: ci:lint-and-test`). The service reads that job's `steps` from the default branch. | The owner already has a working definition that their own CI keeps honest. Nothing new to maintain. |
| **Devcontainer / Dockerfile** | Points at `devcontainer.json` or a Dockerfile target. | Same property, for repos that use one. |
| **Explicit commands** | Today's `review_setup_commands` plus the new `verify` list. | The fallback, and the migration path: existing specs keep working, and gain verification. |

CI-derived is the one that moves the Python brittleness out of the
service. `uv sync --locked`, `pip install -r`, `npm ci`, `bundle
install` are whatever the owner's CI runs. The service stops guessing
which interpreter is present and runs the owner's own steps.

Two limits to settle before this is promised. GitHub Actions steps use
`uses:` actions (setup-python, setup-node) that have no meaning inside a
sandbox: the plan has to say which are translated, which are skipped
with a recorded note, and that a job with an untranslatable step is
`unsupported` and not silently partial. And `run:` steps may read
`${{ secrets.* }}` or matrix variables; the first version should refuse
those and say so, not guess. *(Both are design questions for the first
slice, not claims about what the parser can do today.)*

## 4. Validation

Validation = build the environment from its source with egress allowed,
run every verify command, record the result against the spec identity.
It runs on the triggers listed in §6 and on demand. A review uses an environment only if its
identity matches a `validated` record; otherwise it takes the §5 path.

Where it runs is the open choice (§7, Q1):

- **In the owner's CI**, as a job the owner adds from a template. It runs
  the same source in the repo's own runner, reports pass or fail as a
  check on the default branch, and the owner debugs it where they already
  look. It cannot prove the Sprites sandbox behaves the same way.
- **In the service**, on a setup sprite that never sees PR code (the
  toolchain module's trusted-host model). It proves the real sandbox
  works, but a failure is only visible through the service's own surfaces.
- **Both:** CI for fast feedback while the owner is editing the spec,
  the service for the record a review actually trusts.

Validation output is the diagnostic the last four PRs were trying to
get out of a failed review: the interpreter, each command's exit and
tail, and each verify command's result, in one place the owner can open.

## 5. Failure policy

Amends D95's fail-closed rule, if accepted. A review whose environment
is `unvalidated` or `failing` **runs**, without tool evidence, and says
so at the top of the review in the same place the "REVIEW INCOMPLETE"
banner goes today, with the validation failure note attached. The
banner is not decorative: a review without evidence must never read as
one with it, which is the property D95 was protecting. What changes is
that the lenses' read-only work is no longer discarded because an
optional enrichment failed.

D95's reasoning still holds for one case, worth keeping explicit: a
spec that is `validated` at review time and then fails *during* the
review is an anomaly, not an owner error, and stays a loud failure.

## 6. Maintenance

- **Visibility.** The settings page shows each repo's environment state,
  the spec identity, the sha it was validated at, and the last failure
  note. The status is also posted as a check on the default branch.
- **Drift.** The one trigger list, used by §4: a default-branch push
  that changes the spec, a declared file, or (for CI-derived) the named
  workflow job's steps, or a lockfile those steps read. A lockfile can
  change without touching the spec, so the environment's identity must
  cover the lockfiles the setup reads (as `review_setup_files` does
  today), and for a CI-derived source it must also cover the job's
  steps. §3.1 has to say which files a job reads before that slice is
  built.
- **Failing loudly, once.** A newly `failing` environment opens or
  updates one issue on the repo, not one per review.
- **Onboarding.** `atlas-init` proposes a CI-derived environment when it
  finds a workflow job that runs tests or lint, and prints the validation
  result before it writes anything.

## 7. Open questions for Brandon

1. **Where does validation run:** the owner's CI, the service, or both
   (§4)? *Recommend both, CI first.*
2. **First source to build:** CI-derived or explicit-commands-plus-verify
   (§3.1)? *Recommend explicit-plus-verify first.* It is the smallest
   slice, it migrates this repo's own `REVIEW.md` and gives the owner a
   working check on day one, and CI-derived then lands on a verification
   path that already exists.
3. **Does §5 land first, ahead of everything else?** It unblocks #1093
   without any of the new machinery, and is independent of the rest.
4. **Does the archive carry on as the environment's carrier, or is a
   different one needed for non-Python repos?** The identity and
   fallback logic generalize; the venv-shaped payload does not.
5. **Scope of "all the dev tooling":** are builds and a repo's own
   service dependencies (a database for integration tests) in scope for
   the first version, or only commands that run offline after setup?

## 8. A possible order, if the questions resolve as recommended

1. §5: non-fatal failure with the banner, and the D95 amendment.
   Independent of everything below.
2. `verify` commands and a validation record, run in the service against
   today's explicit specs, surfaced on the settings page.
3. The CI template for owner-side validation, and the default-branch
   check.
4. CI-derived sources, with the unsupported-step policy decided first.
5. Generalize the archive carrier beyond a venv (Q4 answered; §9 has
   the design and its slices).

Each is its own PR. An item is queued once the question it depends on is
answered: items 1 to 3 and 5 are, and item 4 waits on its own
unsupported-step policy.

## 9. Q4 answered: a carrier for any language

Brandon chose "generalize the archive now" on 2026-12-13, over keeping
it Python-only until a real non-Python repo asks.

### 9.1 What the code does today

- **The archive is venv-shaped end to end.** `bake_toolchain`
  scaffolds a venv named `atlas-toolchain` and binds `{python}` to its
  interpreter. The manifest's only payload fields are
  `base_interpreter` and `venv_path`. The runner extracts the payload to
  `/opt/atlas-toolchain` and checks the guest's `readlink -f` of its
  `bin/python3` against the recorded base (`runner._toolchain_phase`).
- **Only the CLI path reads an archive.** `cli._toolchain_wiring`
  reads one file named by `ATLAS_TOOLCHAIN_ARCHIVE` per process. The
  webhook service never configures one, so every service review takes
  the setup phase, once per lens.
- **Neither path carries a working-directory output into the
  checkout.** The setup phase runs from a neutral directory holding
  only the declared files, before any checkout exists. A `pip install`
  lands in the interpreter's own prefix, so Python works. An `npm ci`
  leaves `node_modules` in that neutral directory, where the
  checkout's tools never look, and the same goes for `bundle install
  --path vendor/bundle` or a `cargo build` `target/`.
- **Every execution call works in a fresh copy of the PR tree**
  (added 2026-12-13, after §9.2 first shipped). `run_tests`, `mutate`
  and `run_probe` each build a disposable copy of the head tree under
  the bridge root (`bridge.run_test_script`, `stage_copy_steps`) and
  remove it afterwards. The runner's `/work` checkout is the probe
  runner's, not the review's. So there is no one checkout a setup
  could run in.
- **Non-Python toolchains are not on the PATH.** Every exec runs under
  `env -i PATH=/usr/bin:/bin HOME=/tmp` (`runner.MINIMAL_ENV`), and an
  approved command runs through the no-root shim with that PATH. Only
  Python has a resolver (`interpreter.py`). A probe on 2026-12-13 found
  Node under nvm at `/.sprite/languages/node/nvm/versions/node/v24.22.1/bin`
  on an image with the `/.sprite/languages` layout; the image D1235
  describes installs languages with mise instead.
- **A repo can already name its own test commands.**
  `review_test_commands:` (S7, D88) proposes commands that `run_tests`
  runs once an installation admin approves them on the settings page.
  That is the evidence channel a Node repo would use; it needs the
  toolchain on the PATH and the outputs in the copy.

So "generalize the carrier" is two problems: say which outputs a
setup produces, and place them where the checkout's tools find them.
The second applies to the setup phase as much as the archive, and the
setup phase is what production runs today.

### 9.2 The design

1. **Declared outputs.** A new `review_setup_outputs:` key lists the
   paths a setup leaves that the tools need. Each path is either
   relative to the checkout (`node_modules`, `vendor/bundle`) or to
   the runner's home (`~/.cargo`, `~/.m2`). Paths follow the
   `review_setup_files:` grammar (no absolute paths, no `..`), with
   `~/` as the only extra spelling. The outputs join the spec
   identity. With no such line, today's behavior holds exactly: a
   Python setup's installs land in the interpreter's prefix.
2. **Outputs are linked into every copy** (revised 2026-12-13; the
   first version ran setup in the checkout's path, which the per-call
   copies in §9.1 rule out). Setup still runs in its neutral
   directory. Before the deny-all flip, the runner moves each
   checkout-relative output to a fixed outputs root, so a fork of a
   prepared base finds it at the same path. The root is owned by the
   runner's root user, and the move strips group and other write bits
   from everything under it, so no file there is writable by the
   non-root user the tests run as, whatever mode the setup left. Each execution copy then gets its own hard-linked tree of
   each output at the output's path (`cp -al`, or a full copy when the
   root and the copy are on different filesystems), not one symlink
   into the root. A hard link shares its file's inode, so a mode
   change on the copy's link changes the root's file: the placement
   runs after the copy's own `chmod -R a+rwX` in
   `stage_copy_steps`, never before it, and nothing changes modes or
   owners in the copy after it. Slice 1's tests pin that order and
   check that the root's files are not writable by others. Two things
   follow. A relative symlink inside an
   output, such as npm's workspace link
   `node_modules/@s/foo -> ../../packages/foo`, resolves inside the
   copy, against the PR's own package. And what a run writes stays in
   its own copy: it cannot change the shared files in place and it
   cannot add to the root, so a baseline run's writes never reach the
   mutant's copy. Home-relative outputs need no step: setup and the
   tools share `HOME=/tmp`. If the PR tracks a file at or under an
   output's path, placing the output would hide the PR's file, so that
   call refuses and names the path, the way a call is refused today
   when the environment didn't build.
3. **Format 2 manifest.** The manifest lists its payload roots, each
   a kind (`toolchain`, `checkout` or `home`) and a relative path.
   A `python` block (`base_interpreter`, `venv_path`) appears only
   when a venv root does, and the interpreter check runs only then.
   Format 1 archives still parse, read as one `toolchain` root with a
   `python` block. The parse holds every root to the same
   no-traversal, single-top-level rules it holds today.
4. **The bake runs on a setup Sprite.** A setup Sprite uses the
   review image at the review paths, so its outputs match by
   construction. The CLI's trusted-host bake stays as it is, for
   Python archives only, where the interpreter check already covers
   the host mismatch.
5. **Size.** The 48 MiB cap fits a venv. A `node_modules` or a Rust
   `target/` often won't fit. The cap becomes a named limit the
   format 2 manifest is checked against, and any raise is a
   decision of its own, recorded with the measured sizes that
   justify it.
6. **Toolchains on the PATH.** The runner resolves each supported
   language's bin directory the way it resolves Python: from fixed
   image layouts, newest version, trusted by path. Node comes first,
   with the nvm layout probed above and the mise layout D1235
   describes. A resolved bin directory goes ahead of `/usr/bin:/bin`
   for setup commands, verify commands and approved test commands.
   A layout the resolver doesn't know leaves the PATH as it is today.

### 9.3 Slices, in order

1. **Node end to end** (Brandon, 2026-12-13, chosen over shipping
   outputs alone). Add the `review_setup_outputs:` parse and identity,
   and widen the setup argument grammar to relative paths with `/`
   (no leading `/`, no `..`). Resolve Node's bin directory and put it
   on the PATH (§9.2 item 6). Move the outputs to the outputs root and
   link them into each execution copy (§9.2 item 2). Mirror it in
   `env_validate`. It's done when a real Node repo's approved
   `npm test` runs through `run_tests` with no archive involved.
2. **Format 2 archives.** Add the manifest roots, the parse, the
   multi-root extract (format 1 still read), and the bake on a setup
   Sprite from the CLI.
3. **The service's own archive.** Add a per-repo store keyed by
   identity, baked when the default branch's identity has no archive.
   Until it exists, reviews take slice 1's setup phase, and §4's
   verify gate decides whether an archive is used. The storage choice
   and the deploy both need Brandon's OK.

### 9.4 Q5 answered: service dependencies are in

Brandon chose "include service dependencies" on 2026-12-13, over
offline-after-setup only and over package installs only. A repo's
integration tests that need a database or a cache count as dev
tooling in the first version.

1. **Declared services.** A `review_services:` key lists commands that
   start long-running processes (`postgres -D ...`, `redis-server
   --port 6379`), in the setup command grammar. Their binaries come
   from the setup or the archive like any other tool. The services
   join the spec identity.
2. **Started after the flip, inside the runner.** Services start once
   per runner, after the deny-all flip and the egress proof, and
   before the first lens tool runs. They bind loopback only. Deny-all
   and the in-guest lockdown both leave loopback working, so a test
   reaches `localhost:5432` and nothing else changes. A service runs
   as the same unprivileged user the lens tools do, so it gets no
   more reach than they already have: the policy is set through the
   Sprites API, and the lockdown's sudo grant only deletes routes
   (D1217).
3. **Ready means a verify command passed.** Each service declares no
   health protocol of its own. Readiness is the spec's verify
   commands, run after the services start (`pg_isready`, a test that
   connects). §4's validation and the D1208 validator run the same
   order: setup, start the services, then verify.
4. **Bounded, and stopped with the runner.** Services count against
   the runner's memory limit (`runner.MEMORY_LIMIT_MB`, 1024 today).
   Verify catches only an overrun that happens while verify runs. A
   later one, a lens tool pushing a running service over the limit,
   is caught by the runner: after each tool run it checks that every
   declared service process is still alive. A dead service marks the
   environment `failing` for the rest of the review, later tool calls
   report the environment as unavailable, and the review's notes name
   the service. That check covers service deaths only. If the kernel
   kills the lens tool and the service survives, the overrun shows up
   as that tool's own failed run, like a tool killed for any other
   reason. Which process the kernel picks under the shared limit is
   not established yet: slice 4 measures it on a Sprite before it
   relies on either path. Any raise of the limit is its own decision. The runner is destroyed after the review, which
   stops every service. No state outlives a runner.
5. **Data seeding is the repo's own business.** Setup runs before
   the services start, so a migration or seed that connects to one
   can't be a setup command. Verify commands run in their declared
   order after the services start, so a seed goes first in the
   verify list, ahead of the checks that rely on it. The service
   provides no fixture mechanism.

This adds a fourth slice after §9.3's three: services on the setup
phase path (`review_services:`, start after the flip, verify after
start, the validator's order). It depends on slice 1's outputs root,
because a service's data directory usually lives under a declared
output.
