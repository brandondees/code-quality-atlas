# SPDX-License-Identifier: MIT
"""The reviewed repo's **merge-base** `REVIEW.md` config parse (D81's S1):
the schema-validated read of the settings lines the reviewer consumes from
the file the reviewed repo carries its policy in.

The file name is one constant (`REVIEW_MD`), not a design commitment -- a
`.atlas.yml`-style file remains the alternative if the key set outgrows
one-line-per-key. D81 Q1 keeps `REVIEW.md` and extends it rather than
adding a second file, so the constant is the only thing a rename would
touch.

The schema is a **closed set, not a pass-through** (the plan's §4): the
parse yields a dollar amount, lens names, and controller notes, and
nothing else -- no config key can widen network, secret, or Sprite
access, because no key reaches any of that. Keys the build does not
carry parse as **unsupported with named notes**: a line in the `review_`
key namespace -- the namespace every setting line in this file lives in
-- that neither this module's schema nor the admission read
(`service_admit.py`, the default branch, #756/#761) carries is ignored
fail-open and named, the generalization of D68's unusable-line note.
The unsupported scan skips lines inside a fenced code block -- a
documented example of a future key is not a configuration attempt --
while the known keys' own parsers read every line regardless of fences
(main's behavior, deliberately unchanged), so a fenced known key is
still live config. Every note names the key,
the condition, and the default that stands, and **never echoes the raw
rejected value**: the value is unvalidated author-controlled input
(merge-base `REVIEW.md` is author-controllable in same-repo and stacked
PRs), only schema-validated numbers may be named (D68's ceiling note),
and the key name a note carries is validated to a markup-free shape at
parse -- the same trust boundary D69's lens-shaped validation draws --
so no note can carry markup into the controller text.

Config values are untrusted data everywhere they reach a model. The read
stays bounded: the file is read under `MAX_CHECKED_BYTES` (64 KiB), and
a file over the bound is not parsed cut, because a truncation inside a
value could read as a value it is not. Both D68 lines keep their
existing **merge-base** read -- the tree the PR branched from, not the
base-ref tip and never the PR head -- so a PR cannot move its own
values; admission-class keys read the default branch instead, which is
S4's surface (`service_admit.py`), not this module's.

Today's keys:

- `review_ceiling_usd:` (D68) -- the repo's per-review dollar ceiling;
  it wins over the operator's `ATLAS_REVIEW_CEILING_USD` outright, in
  either direction (D81 Q2 keeps D68's semantics), and the ceiling
  actually used is resolved by `review_wide.resolve_ceiling` and named
  in the draft and the post through D68's ceiling note.
- `review_wall_seconds:` (D1165) -- the wall time of one review, a whole
  number of seconds from 1 to 999999, in place of the derived wall; the
  service holds it between its own bounds. Read from the merge-base tree.
- `review_grounding_budget_seconds:` (issue #1012) -- the wall budget of
  the grounding pre-pass that runs the repo's declared CI commands, a
  whole number of seconds from 1 to `GROUNDING_BUDGET_MAX_S`; absent or
  unusable, the bridge's default (600 s) stands. Read from the
  merge-base tree like the wall line, so a PR cannot raise its own
  budget.
- `review_lens_include:` / `review_lens_exclude:` (D69) -- the lens
  preference that overrides the picker's guideline, applied by
  `picker`, whose protection set is the manifest's whole `tier: floor`
  (D69's 5:13 PM CT update), not the critical tier alone.
- `review_severity_floor:` / `review_post_verbosity:` (config slice S3,
  D84) -- the service's own post settings, parsed by this module's
  schema but **not read from the merge-base**: the floor decides which
  findings reach the post, and the verbosity decides which sections it
  carries, so a PR that could move either would suppress or quiet its
  own review. The service reads them from the repo's **default branch**
  at post time (the same default-branch window the admission-class keys
  are read from) through `parse_post_config`, whose read this module
  shares; the merge-base reads below neither honor nor name these two.

- `review_model_tier:` / `review_strong_paths:` (D1172) /
  `review_fast_paths:` (D1175) -- the model
  tier the repo's reviews run on, one of the three names `model_tier`
  defines, the path patterns whose changes run on the strong tier, and
  the low-risk patterns a change must match in full to run on the fast
  tier.
  A tier name, never a model id. Read from the merge-base tree.

- `review_mode:` / `review_deep_paths:` (D1303) -- the review mode the
  repo's reviews start from (`quick` or `deep`, see `review_mode`) and
  the path patterns whose changes run in the deep mode. A mode names how
  much model a review gets, never a model id, and is always clipped to
  the operator's and the installation's caps. Read from the merge-base
  tree.

- `review_sibling_search:` (D1308) -- `on` or `off`: whether the repo's
  reviews search the tree for the same defect shape at other sites and
  report each hit as a finding of its own. Off when absent (the deep
  review mode turns it on by itself). Read from the merge-base tree.

- `review_suggestions:` (D1328) -- `on` or `off`: whether lenses may
  attach a one-click fix to a finding, posted as a GitHub suggestion
  block when it passes a check against the head file's lines. Off when
  absent. Read from the merge-base tree.

- `review_dependency_advisories:` (D1321) -- `on` or `off`: whether the
  repo's reviews send the package names and versions a change pins to
  the public OSV advisory database. On when absent; the operator's
  `ATLAS_DEPENDENCY_ADVISORIES=0` turns it off for every repo. Read from
  the merge-base tree.

- `review_merge_verdict:` / `review_merge_verdict_max_lines:` (D1326) --
  `on` or `off` (off when absent): whether the repo's reviews publish a
  rule-based merge verdict (`atlas/verdict` commit status). `clean` needs
  green CI at the head, a head with the base's latest commits, person
  accounts as authors, no workflow, build, lock or data file touched, no
  elevated risk, and at most the capped number of changed lines (default
  100, up to 10000); the model can only take a clean result away. Read from
  the merge-base tree.

- `review_issue_requirements:` -- `optional`, `required` or `off`: how
  the reviews treat findings that the change misses a requirement of the
  issue its pull request closes. `optional` (the default, also when
  absent) reports them without letting them set the verdict, since a
  closed issue may be only partly in scope, out of date, or finished by
  later pull requests; `required` lets them set it like any other
  finding; `off` does not run the check. Read from the merge-base tree.

- `review_risk_paths:` / `review_ci_bypass:` (D1301) -- path patterns
  that make a change at least elevated risk, and the repo owner's opt-in
  (`allow`) or refusal (`never`) of the expedited-process recommendation
  for trivial changes. Off when absent; the operator's org setting
  (`ATLAS_ORG_CI_BYPASS=never`) overrides `allow`. Read from the
  merge-base tree.

- `review_path_include:` / `review_path_exclude:` /
  `review_generated_files:` (config slice S5, D81 Q6) -- the path
  re-ranking the diff's files are ordered by. **Ordering and depth only,
  never exclusion**: no pattern drops a file from review; every file
  stays accounted for (sent, cut, or named unseen exactly as before),
  and whether anything may be excluded from review at all is Q25's
  undecided question, untouched. The values parse into
  `diffs.PathRanks`, applied by `diffs.rank_files` and recorded in the
  draft through `diffs.rerank_note`; the patterns themselves never
  reach a model -- only their effect on the order does.

- `review_test_commands:` (config slice S7, D88) -- the repo's
  **proposed additions** to the #734 execution-tool allow-list: declared
  test commands a `run_tests` call may name. A proposal is a **request,
  never a grant** (the #734 decision, D80; the channel decided in D88's
  update): the command runs only when the run's allow-list carries it
  **pre-approved** -- installation admins pre-approve a repo's extra
  commands on the S10 settings page (part B), the run reads that set once
  at run start, and there is no live approval during a review, so until
  part B the channel approves nothing and every proposal is denied and
  named as an unapproved gap -- the approval lives in run-scoped state
  that dies with the run, and the
  argv the command runs is built by the bridge from the proposal's own
  tokens -- the model names the proposal, never a shell string. Parsed
  by `parse_run_proposals` from the **default branch** (the D84 read
  source: a same-repo or stacked PR must not carry its own execution
  proposals into its own review), like the S3 post keys and the
  admission keys -- never from the merge-base, whose copy of the key the
  merge-base read ignores silently (it is a known key, so no false
  unsupported note draws). An unusable value fails open to deny -- no
  proposal -- with a named note that counts and never echoes the
  rejected text; the grammar is a closed set (tokens, no shell
  metacharacters, workspace-relative program paths only), so no key can
  widen network, secret, or Sprite access and the runner stays deny-all
  and credential-free.

- `review_setup_commands:` (issue #819, D95) -- the repo's **setup
  spec**: the dev-dependency installs a runner runs in its setup phase,
  with egress still allowed, before the deny-all flip and before any PR
  content is uploaded. Same token grammar as the S7 proposals, one
  addition: the program token may be the `{python}` placeholder,
  substituted with the interpreter the controller resolved by absolute
  path, or `{uv}` (the image's uv by absolute path); `{python}` may
  also be an argument (`{uv} pip install --python {python} ...`).
  Parsed by `parse_setup_commands` from the **default branch**
  (the same read source the S7 proposals take -- a PR that could carry
  its own setup commands would name installs into its own review's
  runner while the network is open), never from the merge-base, whose
  copy of the key the merge-base read ignores silently (it is a known
  key, so no false unsupported note draws). An unusable value fails
  open to no setup phase, with a named note that counts and never
  echoes the rejected text.

- `review_setup_files:` (issue #819, D95's setup-spec update) -- the
  default-branch files the setup commands read, one comma-separated
  line, fetched from the same default branch and uploaded into the
  runner's setup directory under their own names before the first
  command runs, so a relative `-r requirements.txt` resolves. Same
  read source and same fail-open rule as the commands line: a file the
  default branch does not hold, or one over the read bound, leaves no
  setup phase with the note that says so -- never a PR-named file, and
  nothing of the PR ever reaches the setup phase.

- `review_setup_outputs:` (D1265, D1266, D1267) -- the paths a setup
  leaves that the review's tools need: relative to the checkout
  (`node_modules`, `vendor/bundle`), or to the runner's home with `~/`
  (`~/.cargo`). The setup still runs in its neutral directory; before
  the deny-all flip each checkout-relative output moves under
  `/tmp/atlas-outputs`, and every copy `run_tests` and the grounding
  pass build gets its own hard-linked tree of it (`env_paths`). A home
  output stays where it was built. A setup argument token may
  also carry a relative path with `/` (`--path vendor/bundle`), never
  absolute and never traversing. Same read source and same fail-open
  rule as the commands line.

- `review_verify_commands:` (D1208) -- the commands that must exit 0
  inside the built environment for it to count as working (`{python} -m
  pytest --collect-only -q`). The setup commands' grammar and bounds, the
  same default-branch read source, and the same fail-open rule: an
  unusable line leaves no verify commands, with a named note. Parsed by
  `parse_verify_commands`; run today only by the owner-side validator
  (`env_validate.py`, `python -m atlas_reviewer.env_validate`), never by
  a review.

The admission-class keys (`review_base_include:` /
`review_base_exclude:` / `review_skip_events:`, #756 and #761) are
`service_admit.py`'s -- read from the repo's default branch, a different
window on the same file -- and the scan knows them by name so it never
calls them unsupported. The S3 post keys are in that same class from the
schema's side: the scan knows them by name too, so a repo whose
`REVIEW.md` sets its floor or its verbosity draws no false unsupported
note in the merge-base read either.

The reads are pure functions of the merge-base tarball. `read_repo_config`
parses the whole file once; the per-line reads are the consumers'
windows over it.
"""

from __future__ import annotations

import fnmatch
import io
import re
import tarfile
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property

from atlas_reviewer.approval import CommandProposal
from atlas_reviewer.bridge_args import MAX_COMMAND_CHARS, path_problem
from atlas_reviewer.diffs import PathRanks
from atlas_reviewer.env_paths import HOME_OUTPUT_PREFIX
from atlas_reviewer.lens_contract import Severity
from atlas_reviewer.model_tier import TIERS
from atlas_reviewer.picker import LENS_NAME, LensPreferences
from atlas_reviewer.quotes import refused_archive
from atlas_reviewer.review_mode import MODES
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits

# The file the reviewed repo sets its configuration in (D81 Q1). One
# constant, deliberately: extending this file is the decided shape, and
# a `.atlas.yml`-style rename stays the alternative the key set can grow
# into, not a second file to add beside it.
REVIEW_MD = "REVIEW.md"

# The `REVIEW.md` line the reviewed repo sets its ceiling with. The value
# runs to a `#` comment or the end of the line, as the file's other
# settings do; the separator after the colon is optional (`review_ceiling_usd:15`
# parses, round-2 review of #717, m-7), and a bare `review_ceiling_usd:`
# with no value matches too -- a line present with nothing usable in it.
CEILING_LINE = re.compile(r"^review_ceiling_usd:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
# The `REVIEW.md` line the reviewed repo sets its review's wall time
# with (D1165): whole seconds, the ceiling line's value grammar.
WALL_LINE = re.compile(r"^review_wall_seconds:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
# A dollar amount below a million, `.50` and `5.` included. A bare `Decimal`
# also read `1E+999999`, whose clamp note was a million characters long (#1449).
_CEILING_VALUE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{0,6})?|\.[0-9]{1,6}")
_WALL_VALUE = re.compile(r"[0-9]{1,6}")
# The `REVIEW.md` line the reviewed repo sets the grounding pre-pass's
# wall budget with (issue #1012): whole seconds, the wall line's grammar,
# held to GROUNDING_BUDGET_MAX_S -- the review wall's own default, so one
# repo line cannot ask for a pass longer than a default review.
GROUNDING_BUDGET_LINE = re.compile(
    r"^review_grounding_budget_seconds:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
GROUNDING_BUDGET_MAX_S = 3600
# The `REVIEW.md` lines the reviewed repo names its review's model tier
# with (D1172): one of the three tier names, and a comma-separated list
# of path patterns whose changes run on the strong tier.
MODEL_TIER_LINE = re.compile(r"^review_model_tier:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
STRONG_PATHS_LINE = re.compile(
    r"^review_strong_paths:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
FAST_PATHS_LINE = re.compile(r"^review_fast_paths:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
# The review-mode lines (D1303): the mode the repo's reviews start from,
# and the path patterns whose changes run in the deep mode.
MODE_LINE = re.compile(r"^review_mode:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
DEEP_PATHS_LINE = re.compile(r"^review_deep_paths:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
# The sibling-search line (D1308): on or off.
SIBLING_LINE = re.compile(r"^review_sibling_search:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
SUGGESTIONS_LINE = re.compile(r"^review_suggestions:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
ADVISORIES_LINE = re.compile(
    r"^review_dependency_advisories:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
# The linked-issue requirements line: optional, required or off.
ISSUE_REQUIREMENTS_LINE = re.compile(
    r"^review_issue_requirements:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
ISSUE_REQUIREMENTS = ("optional", "required", "off")
# The risk-policy lines (D1301): extra sensitive path patterns, and the
# repo owner's opt-in to the expedited-process recommendation.
RISK_PATHS_LINE = re.compile(r"^review_risk_paths:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
CI_BYPASS_LINE = re.compile(r"^review_ci_bypass:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
MERGE_VERDICT_LINE = re.compile(
    r"^review_merge_verdict:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
MERGE_MAX_LINES_LINE = re.compile(
    r"^review_merge_verdict_max_lines:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
# The `REVIEW.md` lines the reviewed repo overrides the picker's guideline
# with (D69): each value is a comma-separated list of lens names, same
# value grammar as the ceiling line's.
LENS_INCLUDE_LINE = re.compile(
    r"^review_lens_include:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
LENS_EXCLUDE_LINE = re.compile(
    r"^review_lens_exclude:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
# The `REVIEW.md` lines that re-rank the diff's paths (config slice S5,
# D81 Q6): each value is a comma-separated list of path patterns, same
# value grammar as the lens lines', and the generated-file line's value is
# one of two words. Ordering only, never exclusion -- no pattern drops a
# file from review, and whether anything may be excluded from review at
# all is Q25's undecided question, untouched here.
PATH_INCLUDE_LINE = re.compile(
    r"^review_path_include:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
PATH_EXCLUDE_LINE = re.compile(
    r"^review_path_exclude:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
GENERATED_FILES_LINE = re.compile(
    r"^review_generated_files:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)


def setting_lines(text: str) -> list[str]:
    """The file's lines, without the byte-order mark some Windows editors
    put first: the mark would hide a setting on the first line (#1447)."""
    return text.removeprefix("\ufeff").splitlines()


# What a seen-but-unusable ceiling line says (round-1 review of #717,
# m-5): the fail-open fallback is not silent.
_UNUSABLE_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} carries a "
    "review_ceiling_usd: line that is not a positive dollar amount; it is "
    "ignored and the next ceiling setting that applies stands"
)
# What a seen-but-unusable wall line says (D1165): fail-open, named.
_UNUSABLE_WALL_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} carries a "
    "review_wall_seconds: line that is not a whole number of seconds from 1 "
    "to 999999; it is ignored and the derived review wall stands"
)
# What a seen-but-unusable grounding budget line says (issue #1012):
# fail-open, named, and the default it falls back to.
_UNUSABLE_GROUNDING_BUDGET_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} carries a "
    "review_grounding_budget_seconds: line that is not a whole number of "
    f"seconds from 1 to {GROUNDING_BUDGET_MAX_S}, or has more than one; it "
    "is ignored and the default grounding budget stands"
)
# What a seen-but-unusable lens preference line says (D69): the
# guideline stands, and the note says the lines were seen and ignored.
_UNUSABLE_LENSES_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} carries a "
    "review_lens_include: or review_lens_exclude: line that is not a "
    "comma-separated list of lens names; it is ignored and the picker's "
    "guideline stands"
)
# What a seen-but-unusable path-ranking line says (S5): the note names the
# key, the condition, and the default that stands -- the risk order -- and
# never echoes the rejected value. Built per offending key because the
# three keys' conditions differ; every part is controller-authored
# constant text.
_PATH_PATTERN_CONDITION = "a comma-separated list of path patterns"
_GENERATED_VALUE_CONDITION = "deprioritize or normal"
# Bound the file the ceiling line is read from, as `quotes` bounds the
# files it checks.
MAX_CHECKED_BYTES = 64 * 1024


# The service's two post-window lines (config slice S3, D84): the value
# grammar is the file's -- one line per key, running to a `#` comment or
# the end of the line, the separator after the colon optional.
SEVERITY_FLOOR_LINE = re.compile(
    r"^review_severity_floor:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
POST_VERBOSITY_LINE = re.compile(
    r"^review_post_verbosity:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
# The default-branch line that proposes additions to the #734
# execution-tool allow-list (config slice S7, D88): the value is a
# comma-separated list of declared test commands, each one program token
# plus optional fixed argument tokens separated by single spaces. A
# proposal is a request the operator pre-approves (D88's update:
# installation admins pre-approve on the S10 settings page, part B; no
# live approval during a review), never a grant, and the
# argv it may become is built by the bridge from these tokens alone.
TEST_COMMANDS_LINE = re.compile(
    r"^review_test_commands:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
# The verbosity dial's closed set (D84): the current post body is the
# ceiling of verbosity, so the dial is lowering-only by construction --
# `brief` is the one value below it, and every other value fails open to
# the default rather than inventing a second dial position.
POST_VERBOSITIES = ("full", "brief")
POST_VERBOSITY_FULL = "full"
POST_VERBOSITY_BRIEF = "brief"
# The severity names the floor line accepts: the atlas severity
# vocabulary itself (`lens_contract.Severity`). The protocol's prose
# capitalizes the names ("Major"), so the line is read without regard to
# case, as every fixed-word setting is (#1447).
_SEVERITY_NAMES = tuple(severity.value for severity in Severity)
# What a seen-but-unusable floor line says: the fail-open fallback is
# not silent, and the note never echoes the rejected value -- the
# accepted names are the schema's own, not the author's text.
_FLOOR_UNUSABLE_NOTE = (
    f"the reviewed repo's default-branch {REVIEW_MD} carries a "
    "review_severity_floor: line that is not one of the severity names "
    f"({', '.join(_SEVERITY_NAMES)}); it is ignored and the default "
    "(post every finding) stands"
)
_VERBOSITY_UNUSABLE_NOTE = (
    f"the reviewed repo's default-branch {REVIEW_MD} carries a "
    "review_post_verbosity: line that is not brief or full; it is "
    "ignored and the default (the full post) stands"
)


@dataclass(frozen=True)
class PostConfigRead:
    """The service's two post-window settings, parsed from the
    `REVIEW.md` on the repo's **default branch** (config slice S3, D84).

    `floor` is the severity floor a repo raised, None when the default
    stands -- post everything. `verbosity` is the post's dial, `full` by
    default and `brief` when the repo lowered it; there is no value
    above `full`, so the dial cannot raise the post past the body the
    service already sends. `notes` is controller text, non-empty only
    when a line was seen and ignored, so "line present but unusable" can
    be told apart from "no line"; each note names the key, the condition
    and the default that stands, and never the rejected value."""

    floor: Severity | None
    verbosity: str
    notes: tuple[str, ...]


DEFAULT_POST_CONFIG = PostConfigRead(None, POST_VERBOSITY_FULL, ())


# The #734 allow-list proposals' grammar (config slice S7, D88). A
# command is one program token plus optional fixed argument tokens,
# separated by single spaces; the tokens are a closed charset with no
# shell metacharacter, quote, expansion or separator in them, and the
# program's path shape is the bridge's own workspace-relative path rule
# (`path_problem`). The charset is what keeps metacharacters out -- it
# is **not** a containment guarantee: a proposal may name a shell
# interpreter or an interpreter at a workspace-relative path, and what
# bounds a named program is the operator's approval of the exact argv
# plus the deny-all, credential-free runner (D88's three controls), not
# this grammar. The bounds keep one line's parse bounded; a line over
# any of them is unusable, fail-open to deny.
_COMMAND_PROGRAM_TOKEN = re.compile(r"[A-Za-z0-9_.+/-]{1,512}")
_COMMAND_ARG_TOKEN = re.compile(r"[A-Za-z0-9_.+-]{1,120}")
# The traversal-shaped argument tokens (round-1 review of #775, F5): an
# argument token cannot carry a `/` (the charset above), so a `..` path
# segment inside one can only be the token itself -- the bare `.` and
# `..` are refused, which kills the `pytest --rootdir ..` shape by
# grammar rather than leaving it to the operator's approval to bound.
_TRAVERSAL_ARGS = frozenset({".", ".."})
_MAX_COMMAND_TOKENS = 8
_MAX_RUN_PROPOSALS = 8


def _test_commands(raw: str | None) -> tuple[CommandProposal, ...] | None:
    """The comma-separated declared commands of one line's value, or None
    when the value is unusable: empty, a token outside its grammar, a
    traversal-shaped argument token (`.` or `..`; the charset keeps `/`
    out of an argument, so a `..` segment inside one can only be the
    token itself), more tokens or commands than the bounds, a program
    whose path the bridge's own path rule refuses, or the same command
    twice. Whitespace runs inside a command are token separators at
    work, not part of a token; the canonical name is the tokens joined
    by single spaces, which is the exact string a `run_tests` call
    names."""
    if raw is None or not raw.strip():
        return None
    proposals: list[CommandProposal] = []
    for piece in raw.split(","):
        tokens = piece.split()
        if not tokens or len(tokens) > _MAX_COMMAND_TOKENS:
            return None
        program, *args = tokens
        if (
            not _COMMAND_PROGRAM_TOKEN.fullmatch(program)
            or path_problem(program) is not None
        ):
            return None
        if not all(
            _COMMAND_ARG_TOKEN.fullmatch(token) and token not in _TRAVERSAL_ARGS
            for token in args
        ):
            return None
        name = " ".join(tokens)
        if len(name) > MAX_COMMAND_CHARS or any(p.name == name for p in proposals):
            return None
        proposals.append(CommandProposal(name, (program, *args)))
    if len(proposals) > _MAX_RUN_PROPOSALS:
        return None
    return tuple(proposals)


def _unusable_commands_note(lines: int) -> str:
    """The note for the offending `review_test_commands:` lines: the key,
    the condition, the count, and the default that stands -- no command
    is proposed -- and never any rejected value."""
    if lines == 1:
        return (
            f"the reviewed repo's default-branch {REVIEW_MD} carries a "
            "review_test_commands: line it cannot use as the run's "
            "proposed test commands (a comma-separated list of declared "
            "test commands, one line per key); it is ignored and no "
            "command is proposed -- the execution tools run the built-in "
            "pytest entry only"
        )
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries "
        f"{lines} review_test_commands: lines it cannot use as the run's "
        "proposed test commands (a comma-separated list of declared test "
        "commands, one line per key); they are ignored and no command is "
        "proposed -- the execution tools run the built-in pytest entry "
        "only"
    )


@dataclass(frozen=True)
class RunProposalsRead:
    """What the reviewed repo's **default-branch** `REVIEW.md` proposed
    for the #734 execution-tool allow-list (config slice S7, D88):
    `proposals` are the parsed, validated additions -- each becomes only
    an approval request on the run's channel, never a grant, and the
    decided channel is pre-approval (D88's update: installation admins
    pre-approve on the S10 settings page, part B; no live approval during
    a review); `notes` is controller
    text, non-empty only when a line was seen and ignored, so "line
    present but unusable" can be told apart from "no line". The note
    counts the ignored lines and never echoes the rejected text."""

    proposals: tuple[CommandProposal, ...]
    notes: tuple[str, ...]


DEFAULT_RUN_PROPOSALS = RunProposalsRead((), ())


def parse_run_proposals(text: str | None) -> RunProposalsRead:
    """The `review_test_commands:` line, parsed from one `REVIEW.md`
    **text** -- the default-branch file the service fetches, never the
    merge-base tarball and never the PR head (the D84 read source: a PR
    that could carry its own proposals would name commands into its own
    review's execution surface). No file, or no line for the key, reads
    as no proposal, silently, exactly as no request at all. A line that
    is present but unusable -- an empty or out-of-grammar value, or the
    key more than once -- fails open to deny: the whole line is dropped,
    nothing is proposed, and the note names the key, the condition, the
    count and the default, never the rejected text. Fence-blind by
    design: the known keys' parser is line-based, so a fenced known key
    is still live config, exactly as the ceiling's and the lens lines'
    own parsers read."""
    if text is None:
        return DEFAULT_RUN_PROPOSALS
    proposals: tuple[CommandProposal, ...] | None = None
    unusable = False
    matched = 0
    for line in setting_lines(text):
        match = TEST_COMMANDS_LINE.match(line)
        if match is None:
            continue
        matched += 1
        parsed = _test_commands(match.group(1))
        if parsed is None or proposals is not None:
            # An unusable value, or a second line for the one-line-per-key
            # key: the whole read fails open to deny.
            unusable = True
            continue
        proposals = parsed
    if unusable:
        # The note counts every line the key carried, and never echoes a
        # rejected value.
        return RunProposalsRead((), (_unusable_commands_note(matched),))
    if proposals is None:
        return DEFAULT_RUN_PROPOSALS
    return RunProposalsRead(proposals, ())


# The default-branch line that declares the repo's setup commands (issue
# #819, D95): the value is a comma-separated list of commands, each one
# program token plus optional fixed argument tokens separated by single
# spaces -- the same token grammar the S7 proposals use, with one
# addition: the program token may be the `{python}` placeholder, which
# the controller substitutes with the interpreter it resolved by
# absolute path before the phase ran. The commands run in the runner's
# setup phase, with egress still allowed so installs reach their
# indexes -- which is exactly why they are read from the **default
# branch**, never the merge-base and never the PR head: a PR that could
# carry its own setup commands would name installs into its own review's
# runner while the network is open.
SETUP_COMMANDS_LINE = re.compile(
    r"^review_setup_commands:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
SETUP_FILES_LINE = re.compile(r"^review_setup_files:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
_SETUP_PLACEHOLDER = "{python}"
_SETUP_UV_PLACEHOLDER = "{uv}"
_MAX_SETUP_COMMANDS = 4
_MAX_SETUP_FILES = 4
# A declared file's name: repo-root-relative, plain path characters, no
# traversal, no backslash, no absolute path -- it is fetched from the
# default branch and uploaded into the runner's setup directory under
# its own name.
_SETUP_FILE_NAME = re.compile(r"[A-Za-z0-9._/-]{1,200}")
# A setup command's argument token (D1265): the S7 argument charset plus
# `/`, so a relative path argument (`bundle install --path vendor/bundle`)
# is expressible. A `/` brings path shapes the S7 grammar never had to
# refuse, so a token with one must also be relative and traversal-free:
# no leading `/`, and no empty, `.` or `..` segment (`_setup_arg_ok`).
# The S7 proposal grammar itself is unchanged -- the setup commands come
# only from the default branch, run before any PR content exists, and
# are the owner's own words.
_SETUP_ARG_TOKEN = re.compile(r"[A-Za-z0-9_.+/-]{1,120}")
_SETUP_ARG_CHARS = re.compile(r"[A-Za-z0-9_.+/-]+")
# `review_setup_outputs:` (D1265, corrected by D1266): the paths a setup
# leaves that the review's tools need, relative to the checkout
# (`node_modules`, `vendor/bundle`) or to the runner's home (`~/.cargo`).
# A checkout-relative output is moved out of the setup directory before
# the deny-all flip and linked into every execution copy
# (`env_paths`). The default branch's text, like every setup key.
SETUP_OUTPUTS_LINE = re.compile(
    r"^review_setup_outputs:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)
_MAX_SETUP_OUTPUTS = 4


def _setup_files(raw: str | None) -> tuple[str, ...] | None:
    """The comma-separated declared file names of one `review_setup_files:`
    line's value, or None when the value is unusable: empty, a name with
    no plain path characters, an absolute or traversal-shaped path (`..`,
    a leading `/`, a backslash), or the same file twice. The names are
    relative to the repo root on the default branch -- the same read
    source the commands line takes -- and each file is fetched by the
    controller and uploaded into the runner's setup directory under its
    own name before the first setup command runs."""
    if raw is None or not raw.strip():
        return None
    files: list[str] = []
    for piece in raw.split(","):
        name = piece.strip()
        if (
            not name
            or name.startswith("/")
            or "\\" in name
            or not _SETUP_FILE_NAME.fullmatch(name)
            or any(part == ".." for part in name.split("/"))
            or name in files
        ):
            return None
        files.append(name)
    if len(files) > _MAX_SETUP_FILES:
        return None
    return tuple(files)


class _CommandError(ValueError):
    """Why a setup or verify line's commands cannot be used (#1446): fixed
    text and positions, never the token, which is the repo's own text."""

    def __init__(self, reason: str, command: int = 0, token: int = 0) -> None:
        where = f"command {command}" if command else "the line"
        if token:
            where += f", token {token}"
        super().__init__(f"{where}: {reason}")


def _setup_commands(raw: str | None) -> tuple[tuple[str, ...], ...]:
    """The comma-separated declared commands of one line's value, or a
    `_CommandError` with the first thing that makes the value unusable, by
    the S7 proposal grammar's own rules --
    empty, a token outside its grammar, a traversal-shaped argument
    token, more tokens or commands than the bounds, a program whose path
    the bridge's own path rule refuses, or the same command twice -- with
    the one addition the setup grammar carries: the program token may be
    the `{python}` placeholder, substituted with the resolved
    interpreter's absolute path at run time, or the `{uv}` placeholder,
    the image's own uv by absolute path; `{python}` may also stand as an
    argument. `{uv}` anywhere but the program position is not a token
    the grammar accepts, so it is unusable, like any other
    out-of-grammar token."""
    if raw is None or not raw.strip():
        raise _CommandError("it names no command")
    commands: list[tuple[str, ...]] = []
    for number, piece in enumerate(raw.split(","), start=1):
        tokens = piece.split()
        if number > _MAX_SETUP_COMMANDS:
            raise _CommandError(f"more than {_MAX_SETUP_COMMANDS} commands")
        if not tokens:
            raise _CommandError("no program", number)
        if len(tokens) > _MAX_COMMAND_TOKENS:
            raise _CommandError(f"more than {_MAX_COMMAND_TOKENS} tokens", number)
        for at, token in enumerate(tokens, start=1):
            reason = _setup_token_problem(token, program=at == 1)
            if reason:
                raise _CommandError(reason, number, at)
        if tuple(tokens) in commands:
            raise _CommandError("the same command twice", number)
        commands.append(tuple(tokens))
    return tuple(commands)


def _setup_token_problem(token: str, *, program: bool) -> str:
    """Why one token of a setup command is refused, or an empty string."""
    # `{python}` may also stand as an argument (`{uv} pip install
    # --python {python} ...`): the controller's own resolved path,
    # never a repo-named one.
    if token == _SETUP_PLACEHOLDER or (program and token == _SETUP_UV_PLACEHOLDER):
        return ""
    if token == _SETUP_UV_PLACEHOLDER:
        return "{uv} can only be the program"
    if not _SETUP_ARG_CHARS.fullmatch(token):
        return "a character outside A-Z a-z 0-9 _ . + / -"
    if token in _TRAVERSAL_ARGS:
        return "a bare . or .."
    if token.startswith("/"):
        return "an absolute path"
    if program:
        if not _COMMAND_PROGRAM_TOKEN.fullmatch(token) or path_problem(token):
            return "not a plain relative program path"
        return ""
    return "" if _setup_arg_ok(token) else "too long, or not a plain relative path"


def _setup_arg_ok(token: str) -> bool:
    """Whether one setup argument token is in the setup grammar (D1265):
    the charset, and when it carries a `/`, a relative path whose every
    segment is a plain name -- no leading `/` (an absolute path), no
    empty segment (`a//b`, a trailing `/`), and no `.` or `..` segment
    (traversal). A token with no `/` keeps the S7 rule: the bare `.` and
    `..` are refused."""
    if not _SETUP_ARG_TOKEN.fullmatch(token) or token in _TRAVERSAL_ARGS:
        return False
    if "/" not in token:
        return True
    return all(part not in ("", ".", "..") for part in token.split("/"))


def _relative_path_ok(path: str) -> bool:
    """Whether `path` is a plain relative path: the declared-file
    charset, no backslash, and every segment a plain name (no leading
    `/`, no empty, `.` or `..` segment)."""
    return bool(_SETUP_FILE_NAME.fullmatch(path)) and all(
        part not in ("", ".", "..") for part in path.split("/")
    )


def _setup_outputs(raw: str | None) -> tuple[str, ...] | None:
    """The comma-separated declared outputs of one `review_setup_outputs:`
    line's value, or None when the value is unusable: empty, a path that
    is absolute or traversal-shaped or outside the declared-file
    charset, more outputs than the bound, the same output twice, or one
    output inside another (the source unpack keeps each output whole, so
    a nested pair would be kept twice). A path is relative to the
    checkout, or to the runner's home when it starts with `~/`."""
    if raw is None or not raw.strip():
        return None
    outputs: list[str] = []
    for piece in raw.split(","):
        name = piece.strip()
        rest = name.removeprefix(HOME_OUTPUT_PREFIX)
        if not rest or not _relative_path_ok(rest) or name in outputs:
            return None
        outputs.append(name)
    if len(outputs) > _MAX_SETUP_OUTPUTS:
        return None
    for a in outputs:
        for b in outputs:
            if a != b and b.startswith(a + "/"):
                return None
    return tuple(outputs)


def _unusable_setup_outputs_note(lines: int) -> str:
    """The note for the offending `review_setup_outputs:` lines: the key,
    the condition, the count, and the default that stands -- no setup
    phase -- and never any rejected value."""
    subject = (
        "a review_setup_outputs: line it cannot use"
        if lines == 1
        else f"{lines} review_setup_outputs: lines it cannot use"
    )
    verb = "it is" if lines == 1 else "they are"
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries {subject} "
        "as the setup's declared outputs (a comma-separated list of at most "
        f"{_MAX_SETUP_OUTPUTS} relative paths, `~/` for the runner's home, "
        "none inside another, one line per key, with a "
        f"review_setup_commands: line to produce them); {verb} ignored and "
        "the runner runs no setup phase -- the execution tools stay as "
        "unavailable as they were without one"
    )


def _first_problem(problem: str) -> str:
    """The end of an unusable commands line's note: where the first problem
    is and what it is (#1446). Empty when the problem is a second line."""
    return f". The first problem is in {problem}" if problem else ""


def _unusable_setup_note(lines: int, problem: str = "") -> str:
    """The note for the offending `review_setup_commands:` lines: the key,
    the condition, the count, the default that stands -- no setup phase --
    and the first problem, and never any rejected value."""
    if lines == 1:
        return (
            f"the reviewed repo's default-branch {REVIEW_MD} carries a "
            "review_setup_commands: line it cannot use as the run's setup "
            "commands (a comma-separated list of declared setup commands, "
            "one line per key, the program token may be the {python} "
            "or {uv} placeholder); it is ignored and the runner runs no setup "
            "phase -- the execution tools stay as unavailable as they "
            f"were without one{_first_problem(problem)}"
        )
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries "
        f"{lines} review_setup_commands: lines it cannot use as the run's "
        "setup commands (a comma-separated list of declared setup "
        "commands, one line per key, the program token may be the "
        "{python} or {uv} placeholder); they are ignored and the runner runs no "
        "setup phase -- the execution tools stay as unavailable as they "
        f"were without one{_first_problem(problem)}"
    )


def _unusable_setup_files_note(lines: int) -> str:
    """The note for the offending `review_setup_files:` lines: the key,
    the condition, the count, and the default that stands -- no setup
    phase -- and never any rejected value."""
    if lines == 1:
        return (
            f"the reviewed repo's default-branch {REVIEW_MD} carries a "
            "review_setup_files: line it cannot use as the run's setup "
            "files (a comma-separated list of default-branch file names "
            "the setup commands read, one line per key); it is ignored "
            "and the runner runs no setup phase -- the execution tools "
            "stay as unavailable as they were without one"
        )
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries "
        f"{lines} review_setup_files: lines it cannot use as the run's "
        "setup files (a comma-separated list of default-branch file "
        "names the setup commands read, one line per key); they are "
        "ignored and the runner runs no setup phase -- the execution "
        "tools stay as unavailable as they were without one"
    )


@dataclass(frozen=True)
class SetupRead:
    """What the reviewed repo's **default-branch** `REVIEW.md` declared
    for the runner's setup phase (issue #819, D95): `commands` are the
    parsed, validated argv tuples, each run with egress still allowed
    before the deny-all flip and before any PR content is uploaded; the
    `{python}` placeholder is substituted with the interpreter the
    controller resolved by absolute path. `files` are the default-branch
    files the commands read (a `review_setup_files:` line): each is
    fetched from the same branch and uploaded into the runner's setup
    directory under its own name before the first command runs, so a
    relative `-r requirements.txt` resolves without naming PR content.
    `notes` is controller text, non-empty only when a line was seen and
    ignored, so "line present but unusable" can be told apart from "no
    line"; the note names the key, the condition and the default that
    stands, and never echoes the rejected text."""

    commands: tuple[tuple[str, ...], ...]
    files: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    # The declared outputs (a `review_setup_outputs:` line, D1265): paths
    # the setup leaves that the tools need, kept through the source
    # unpack. Relative to the checkout, or to the runner's home with `~/`.
    outputs: tuple[str, ...] = ()


DEFAULT_SETUP = SetupRead((), (), ())


def parse_setup_commands(text: str | None) -> SetupRead:
    """The `review_setup_commands:`, `review_setup_files:` and
    `review_setup_outputs:` lines,
    parsed from one `REVIEW.md` **text** -- the default-branch file the
    service fetches, never the merge-base tarball and never the PR head
    (the same read source the S7 proposals take: a PR that could carry
    its own setup commands would name installs into its own review's
    runner while egress is allowed). No file, or no line for either key,
    reads as no setup phase, silently, exactly as no request at all. A
    line that is present but unusable -- an empty or out-of-grammar
    value, the key more than once, a declared files or outputs line with
    no commands line to go with it -- fails open to no setup: the whole spec is
    dropped and the note names the key, the condition and the default,
    never the rejected text. Fence-blind by design, exactly as the other
    known keys' parsers are."""
    if text is None:
        return DEFAULT_SETUP
    commands: tuple[tuple[str, ...], ...] | None = None
    files: tuple[str, ...] | None = None
    outputs: tuple[str, ...] | None = None
    commands_unusable = False
    commands_problem = ""
    files_unusable = False
    outputs_unusable = False
    commands_lines = 0
    files_lines = 0
    outputs_lines = 0
    for line in setting_lines(text):
        match = SETUP_COMMANDS_LINE.match(line)
        if match is not None:
            commands_lines += 1
            try:
                parsed_commands = _setup_commands(match.group(1))
            except _CommandError as exc:
                commands_problem = commands_problem or str(exc)
                commands_unusable = True
                continue
            if commands is not None:
                commands_unusable = True
            else:
                commands = parsed_commands
            continue
        match = SETUP_FILES_LINE.match(line)
        if match is not None:
            files_lines += 1
            parsed_files = _setup_files(match.group(1))
            if parsed_files is None or files is not None:
                files_unusable = True
            else:
                files = parsed_files
            continue
        match = SETUP_OUTPUTS_LINE.match(line)
        if match is not None:
            outputs_lines += 1
            parsed_outputs = _setup_outputs(match.group(1))
            if parsed_outputs is None or outputs is not None:
                outputs_unusable = True
            else:
                outputs = parsed_outputs
    notes: list[str] = []
    if commands_unusable:
        notes.append(_unusable_setup_note(commands_lines, commands_problem))
    if files_unusable or (files is not None and commands is None):
        notes.append(_unusable_setup_files_note(files_lines))
    if outputs_unusable or (outputs is not None and commands is None):
        notes.append(_unusable_setup_outputs_note(outputs_lines))
    if notes:
        return SetupRead((), (), tuple(notes))
    if commands is None and files is None:
        return DEFAULT_SETUP
    return SetupRead(commands or (), files or (), (), outputs or ())


# `review_verify_commands:` (D1208) -- the commands that must pass inside
# the built environment for it to count as working: `pytest
# --collect-only -q`, `ruff --version`. The setup commands' own grammar,
# placeholders included, and the same default-branch read source. Read
# today by the owner-side validator (`env_validate.py`) only; no review
# runs them yet.
VERIFY_COMMANDS_LINE = re.compile(
    r"^review_verify_commands:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$"
)


def _unusable_verify_note(lines: int, problem: str = "") -> str:
    """The note for the offending `review_verify_commands:` lines: the
    key, the condition, the count, the default that stands -- no verify
    commands -- and the first problem, and never any rejected value."""
    if lines == 1:
        return (
            f"the reviewed repo's default-branch {REVIEW_MD} carries a "
            "review_verify_commands: line it cannot use as the environment's "
            "verify commands (a comma-separated list of commands in the "
            "setup commands' grammar, one line per key); it is ignored and "
            f"the environment has no verify commands{_first_problem(problem)}"
        )
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries "
        f"{lines} review_verify_commands: lines it cannot use as the "
        "environment's verify commands (a comma-separated list of commands "
        "in the setup commands' grammar, one line per key); they are "
        "ignored and the environment has no verify commands"
        f"{_first_problem(problem)}"
    )


@dataclass(frozen=True)
class VerifyRead:
    """What the reviewed repo's default-branch `REVIEW.md` declared as its
    environment's **verify commands** (D1208): the argv tuples that must
    exit 0 inside the built environment for it to count as working, in
    the setup commands' grammar (`{python}` and `{uv}` placeholders
    included). `notes` is controller text, non-empty only when a line was
    seen and ignored; it names the key and the condition, never the
    rejected text."""

    commands: tuple[tuple[str, ...], ...]
    notes: tuple[str, ...] = ()


DEFAULT_VERIFY = VerifyRead((), ())


def parse_verify_commands(text: str | None) -> VerifyRead:
    """The `review_verify_commands:` line, parsed from one `REVIEW.md`
    text by the setup commands' own grammar and bounds. No file or no
    line reads as no verify commands, silently. A line that is present
    but unusable -- an empty or out-of-grammar value, or the key more
    than once -- drops every verify command, with the note that says so.
    A verify line needs no setup line: a repo whose tools the image
    already ships can still name the commands that prove them. Fence-blind,
    exactly as the other known keys' parsers are."""
    if text is None:
        return DEFAULT_VERIFY
    commands: tuple[tuple[str, ...], ...] | None = None
    unusable = False
    problem = ""
    lines = 0
    for line in setting_lines(text):
        match = VERIFY_COMMANDS_LINE.match(line)
        if match is None:
            continue
        lines += 1
        try:
            parsed = _setup_commands(match.group(1))
        except _CommandError as exc:
            problem = problem or str(exc)
            unusable = True
            continue
        if commands is not None:
            unusable = True
        else:
            commands = parsed
    if unusable:
        return VerifyRead((), (_unusable_verify_note(lines, problem),))
    if commands is None:
        return DEFAULT_VERIFY
    return VerifyRead(commands)


def parse_post_config(text: str | None) -> PostConfigRead:
    """The service's two post-window lines, parsed from one `REVIEW.md`
    **text** -- the default-branch file the service fetches, never the
    merge-base tarball and never the PR head (D84: a PR that could move
    its own floor would suppress its own findings from the only surface
    a human reads). No file, or no line for a key, reads as that key's
    default, silently, exactly as no override at all; a line that is
    present but unusable -- a value outside the key's closed set, or a
    key that appears twice -- fails open to that key's default and is
    named, the keys independent the way the admission read's are."""
    if text is None:
        return DEFAULT_POST_CONFIG

    def value(raw: str | None) -> str:
        return raw.strip().lower() if raw else ""

    floor: Severity | None = None
    verbosity: str = POST_VERBOSITY_FULL
    floor_seen = verbosity_seen = False
    floor_bad = verbosity_bad = False
    for line in setting_lines(text):
        match = SEVERITY_FLOOR_LINE.match(line)
        if match is not None:
            if floor_seen:
                floor_bad = True
                floor = None
            else:
                floor_seen = True
                name = value(match.group(1))
                if name in _SEVERITY_NAMES:
                    floor = Severity(name)
                else:
                    floor_bad = True
            continue
        match = POST_VERBOSITY_LINE.match(line)
        if match is not None:
            if verbosity_seen:
                verbosity_bad = True
                verbosity = POST_VERBOSITY_FULL
            else:
                verbosity_seen = True
                name = value(match.group(1))
                if name in POST_VERBOSITIES:
                    verbosity = name
                else:
                    verbosity_bad = True
    notes: list[str] = []
    if floor_bad:
        notes.append(_FLOOR_UNUSABLE_NOTE)
    if verbosity_bad:
        notes.append(_VERBOSITY_UNUSABLE_NOTE)
    return PostConfigRead(floor, verbosity, tuple(notes))


@dataclass(frozen=True)
class CeilingRead:
    """What the reviewed repo's merge-base `REVIEW.md` said about the
    ceiling: `value` is the override, None when there is none; `note` is
    controller text, non-empty only when a ceiling line was seen and
    ignored, so "line present but unusable" can be told apart from "no
    line" (round-1 review of #717, m-5)."""

    value: Decimal | None
    note: str


@dataclass(frozen=True)
class WallRead:
    """What the reviewed repo's merge-base `REVIEW.md` said about the
    review's wall time (D1165): `value` is the repo's wall in seconds,
    None when there is none; `note` is controller text, non-empty only
    when a wall line was seen and ignored."""

    value: float | None
    note: str


@dataclass(frozen=True)
class GroundingBudgetRead:
    """What the reviewed repo's merge-base `REVIEW.md` said about the
    grounding pre-pass's wall budget (issue #1012): `value` is the repo's
    budget in seconds, None when there is none; `note` is controller
    text, non-empty only when a budget line was seen and ignored."""

    value: float | None
    note: str


@dataclass(frozen=True)
class LensPreferencesRead:
    """What the reviewed repo's merge-base `REVIEW.md` said about lens
    selection (D69): `preferences` is the override of the picker's
    guideline, None when there is none; `note` is controller text,
    non-empty only when preference lines were seen and ignored, so "lines
    present but unusable" can be told apart from "no lines"."""

    preferences: LensPreferences | None
    note: str


class _OverBound:
    """The REVIEW.md marker a shared read returns when the file exists but
    is over the read bound: not parsed cut, because a truncation inside a
    value could read as a value it is not."""


_REVIEW_MD_OVER_BOUND = _OverBound()


def _review_md_text(
    base_tarball: bytes, unpack: UnpackLimits = DEFAULT_UNPACK
) -> str | _OverBound | None:
    """The text of the reviewed repo's **merge-base** `REVIEW.md`, or None
    when there is no readable one (no tarball, an archive the fail-closed
    check refuses, a read error, no such file), or `_OverBound` when the
    file exists but is over the read bound. Shared by every setting this
    file carries, so the walk exists once. The archive check runs at the
    run's configured limits (`unpack`), the same object the upload and
    the staging were held to, so a big repository's config read is not
    refused at a private default the run's cap had already raised."""
    if not base_tarball or refused_archive(base_tarball, unpack) is not None:
        return None
    try:
        with tarfile.open(fileobj=io.BytesIO(base_tarball), mode="r:gz") as archive:
            for member in archive:
                path = member.name.partition("/")[2]
                if path != REVIEW_MD or not member.isfile():
                    continue
                raw = archive.extractfile(member)
                if raw is None:
                    continue
                data = raw.read(MAX_CHECKED_BYTES + 1)
                if len(data) > MAX_CHECKED_BYTES:
                    return _REVIEW_MD_OVER_BOUND
                return data.decode("utf-8", errors="replace")
    except (tarfile.TarError, OSError, EOFError):
        return None
    return None


def _ceiling_value(text: str) -> CeilingRead:
    """The `review_ceiling_usd:` line's value. One line, one value; no
    line reads as absent (empty note); a line that is present but not a
    positive dollar amount -- or more than one -- reads as unusable, with
    the note that says so. Fence-blind by design: this is main's parser,
    unchanged, so a fenced known key is still live config."""
    found: Decimal | None = None
    seen_line = False
    for line in setting_lines(text):
        match = CEILING_LINE.match(line)
        if match is None:
            continue
        if found is not None:
            return CeilingRead(None, _UNUSABLE_NOTE)
        seen_line = True
        raw = (match.group(1) or "").strip()
        if not _CEILING_VALUE.fullmatch(raw):
            return CeilingRead(None, _UNUSABLE_NOTE)
        found = Decimal(raw)
    if found is None or found <= 0:
        if seen_line:
            return CeilingRead(None, _UNUSABLE_NOTE)
        return CeilingRead(None, "")
    return CeilingRead(found, "")


def _wall_value(text: str) -> WallRead:
    """The `review_wall_seconds:` line's value (D1165). One line, one
    value; no line reads as absent (empty note); a line that is present
    but not a whole number of seconds in range -- or more than one line
    -- reads as unusable, with the note that says so. Fence-blind, as
    the ceiling line is."""
    found: float | None = None
    for line in setting_lines(text):
        match = WALL_LINE.match(line)
        if match is None:
            continue
        raw = (match.group(1) or "").strip()
        if found is not None or not _WALL_VALUE.fullmatch(raw) or int(raw) < 1:
            return WallRead(None, _UNUSABLE_WALL_NOTE)
        found = float(int(raw))
    return WallRead(found, "")


def _grounding_budget_value(text: str) -> GroundingBudgetRead:
    """The `review_grounding_budget_seconds:` line's value (issue #1012).
    One line, one value; no line reads as absent (empty note); a line
    that is present but not a whole number of seconds from 1 to
    `GROUNDING_BUDGET_MAX_S` -- or more than one line -- reads as
    unusable, with the note that says so. Fence-blind, as the wall line
    is."""
    found: float | None = None
    for line in setting_lines(text):
        match = GROUNDING_BUDGET_LINE.match(line)
        if match is None:
            continue
        raw = (match.group(1) or "").strip()
        if (
            found is not None
            or not _WALL_VALUE.fullmatch(raw)
            or not 1 <= int(raw) <= GROUNDING_BUDGET_MAX_S
        ):
            return GroundingBudgetRead(None, _UNUSABLE_GROUNDING_BUDGET_NOTE)
        found = float(int(raw))
    return GroundingBudgetRead(found, "")


_UNUSABLE_TIER_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_model_tier: "
    "line that is not one of fast, standard or strong, or has more than "
    "one; it was ignored and the next tier setting that applies stands"
)
_UNUSABLE_STRONG_PATHS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_strong_paths: "
    "line that is not a comma-separated list of path patterns, or has more "
    "than one; it was ignored, so no path raises the model tier"
)
_UNUSABLE_FAST_PATHS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_fast_paths: "
    "line that is not a comma-separated list of path patterns, or has more "
    "than one; it was ignored, so no path lowers the model tier"
)


_UNUSABLE_MODE_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_mode: line "
    "that is not a review mode name, or has more than one; it was ignored "
    "and the next mode setting that applies stands"
)
_UNUSABLE_SIBLING_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_sibling_search: "
    "line that is not on or off, or has more than one; it was ignored and "
    "the review mode decides"
)
_UNUSABLE_SUGGESTIONS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_suggestions: "
    "line that is not on or off, or has more than one; it was ignored and "
    "no one-click fixes are offered"
)
_UNUSABLE_ADVISORIES_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a "
    "review_dependency_advisories: line that is not on or off, or has more "
    "than one; it was ignored and the lookup stays on"
)
_UNUSABLE_ISSUE_REQUIREMENTS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a "
    "review_issue_requirements: line that is not optional, required or off, "
    "or has more than one; it was ignored and the findings stay optional"
)
_UNUSABLE_DEEP_PATHS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_deep_paths: "
    "line that is not a comma-separated list of path patterns, or has more "
    "than one; it was ignored, so no path deepens the review"
)


@dataclass(frozen=True, kw_only=True)
class ModelTierRead:
    """The repo's model-tier lines (D1172, D1175): the tier its reviews
    run on, None when it set none, the path patterns whose changes run
    on the strong tier, and the low-risk patterns a change must match in
    full to run on the fast tier. `note` names a line that was present
    and unusable, without echoing its value."""

    tier: str | None = None
    strong_paths: tuple[str, ...] = ()
    note: str = ""
    fast_paths: tuple[str, ...] = ()
    # D1303: the review mode the repo's reviews start from, and the path
    # patterns whose changes run in the deep mode. Read with the tier
    # lines because both choose how much model a review gets.
    mode: str | None = None
    deep_paths: tuple[str, ...] = ()
    # D1308: the repo's `review_sibling_search:` setting, None when unset.
    sibling_search: bool | None = None
    # D1321: the repo's `review_dependency_advisories:` setting, None when
    # unset (on).
    dependency_advisories: bool | None = None
    # D1328: the repo's `review_suggestions:` setting, None when unset (off).
    suggestions: bool | None = None
    # The repo's `review_issue_requirements:` setting, None when unset
    # (optional).
    issue_requirements: str | None = None


class _PathList:
    """One path-list key's read: at most one usable line. An entry outside
    the pattern grammar makes the line unusable, unless the key can only
    raise the review's depth (`keep_good`): then the other entries still
    apply, since dropping them would review a sensitive path like any other
    (#1448)."""

    def __init__(self, key: str, *, keep_good: bool = False) -> None:
        self.key = key
        self.keep_good = keep_good
        self.bad = False
        self._read: _Patterns | None = None

    def read(self, raw: str | None) -> None:
        parsed = _path_patterns(raw)
        if self._read is not None or parsed is None or not parsed.usable:
            self.bad = True
        self._read = parsed or _Patterns()

    @property
    def paths(self) -> tuple[str, ...]:
        refused = self._read is not None and self._read.refused
        if self._read is None or self.bad or (refused and not self.keep_good):
            return ()
        return self._read.usable

    def note(self, unusable: str, tree: _BaseTree) -> str:
        """The key's notes: `unusable` when no entry applies, and the
        entries, by position, that are outside the grammar or can match no
        file. Empty when every entry of the line can apply."""
        if self._read is None:
            return ""
        notes = [_entry_notes(self.key, self._read, tree)]
        if self.bad or (self._read.refused and not self.keep_good):
            notes.insert(0, unusable)
        return "; ".join(note for note in notes if note)


class _Choice:
    """One key's read whose value is a word from a fixed set: at most one
    usable line. A second line, or a word outside the set, makes the key
    unusable, and its value then reads as None (unset)."""

    def __init__(self, allowed: Collection[str]) -> None:
        self.allowed = allowed
        self.raw: str | None = None
        self.bad = False

    def read(self, raw: str | None) -> None:
        word = (raw or "").strip().lower()
        if self.raw is not None or self.bad or word not in self.allowed:
            self.bad = True
        else:
            self.raw = word

    @property
    def value(self) -> str | None:
        return None if self.bad else self.raw

    @property
    def on(self) -> bool | None:
        """An `on`/`off` key's value as a bool, None when unset or unusable."""
        return None if self.value is None else self.value == "on"


_ON_OFF = ("on", "off")


def _model_tier(text: str, tree: _BaseTree) -> ModelTierRead:
    """The `review_model_tier:`, `review_strong_paths:` and
    `review_fast_paths:` lines' values (D1172, D1175). One line per key.
    Each key is read on its own: an unusable tier line does not drop a
    usable strong list, because that list only ever raises the tier."""
    tier = _Choice(TIERS)
    mode = _Choice(MODES)
    sibling = _Choice(_ON_OFF)
    advisories = _Choice(_ON_OFF)
    suggestions = _Choice(_ON_OFF)
    issues = _Choice(ISSUE_REQUIREMENTS)
    strong = _PathList("review_strong_paths", keep_good=True)
    fast = _PathList("review_fast_paths")
    deep = _PathList("review_deep_paths", keep_good=True)
    readers: tuple[tuple[re.Pattern[str], _Choice | _PathList], ...] = (
        (SUGGESTIONS_LINE, suggestions),
        (ISSUE_REQUIREMENTS_LINE, issues),
        (ADVISORIES_LINE, advisories),
        (SIBLING_LINE, sibling),
        (MODE_LINE, mode),
        (DEEP_PATHS_LINE, deep),
        (MODEL_TIER_LINE, tier),
        (STRONG_PATHS_LINE, strong),
        (FAST_PATHS_LINE, fast),
    )
    for line in setting_lines(text):
        for pattern, reader in readers:
            match = pattern.match(line)
            if match is not None:
                reader.read(match.group(1))
                break
    notes = [
        strong.note(_UNUSABLE_STRONG_PATHS_NOTE, tree),
        fast.note(_UNUSABLE_FAST_PATHS_NOTE, tree),
        deep.note(_UNUSABLE_DEEP_PATHS_NOTE, tree),
    ]
    notes += [
        note
        for bad, note in (
            (tier.bad, _UNUSABLE_TIER_NOTE),
            (mode.bad, _UNUSABLE_MODE_NOTE),
            (sibling.bad, _UNUSABLE_SIBLING_NOTE),
            (advisories.bad, _UNUSABLE_ADVISORIES_NOTE),
            (suggestions.bad, _UNUSABLE_SUGGESTIONS_NOTE),
            (issues.bad, _UNUSABLE_ISSUE_REQUIREMENTS_NOTE),
        )
        if bad
    ]
    return ModelTierRead(
        tier=tier.value,
        strong_paths=strong.paths,
        fast_paths=fast.paths,
        mode=mode.value,
        deep_paths=deep.paths,
        sibling_search=sibling.on,
        dependency_advisories=advisories.on,
        suggestions=suggestions.on,
        issue_requirements=issues.value,
        note="; ".join(note for note in notes if note),
    )


_UNUSABLE_RISK_PATHS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_risk_paths: "
    "line that is not a comma-separated list of path patterns, or has more "
    "than one; it was ignored, so no extra path raises the risk level"
)
_UNUSABLE_CI_BYPASS_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_ci_bypass: "
    "line that is not allow or never, or has more than one; it was ignored, "
    "so no expedited-process recommendation is made"
)


_UNUSABLE_MERGE_VERDICT_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a review_merge_verdict: "
    "line that is not on or off, or has more than one; it was ignored, so no "
    "merge verdict is published"
)
_UNUSABLE_MERGE_MAX_LINES_NOTE = (
    f"the reviewed repo's merge-base {REVIEW_MD} has a "
    "review_merge_verdict_max_lines: line that is not a whole number from 1 "
    "to 10000, or has more than one; it was ignored and the default cap of "
    "100 changed lines stands"
)
_MERGE_MAX_LINES_CEILING = 10_000


@dataclass(frozen=True, kw_only=True)
class RiskRead:
    """The repo's risk-policy lines (D1301): path patterns that make a
    change at least elevated risk, and the owner's CI-bypass setting
    (`allow` or `never`; None when unset, which is off). `note` names a
    line that was present and unusable, without echoing its value."""

    paths: tuple[str, ...] = ()
    ci_bypass: str | None = None
    note: str = ""
    # D1326: the repo's `review_merge_verdict:` opt-in (None when unset,
    # which is off) and its changed-line cap for a clean verdict.
    merge_verdict: bool | None = None
    merge_max_lines: int | None = None
    merge_note: str = ""
    """The notes for an unusable `review_merge_verdict*` line, kept apart
    from `note` so a typo there never disables the risk policy's own
    rules (the CI-bypass opt-in) or marks the sensitivity check unread."""


def _risk(text: str, tree: _BaseTree | None = None) -> RiskRead:
    """The `review_risk_paths:` and `review_ci_bypass:` lines (D1301).
    One line per key; an unusable line is ignored with a note. A risk line
    with one bad entry keeps the others, and its note still marks the
    owner's rules as not all read (`cli._with_merge_verdict`)."""
    paths = _PathList("review_risk_paths", keep_good=True)
    bypass: str | None = None
    bypass_bad = False
    verdict: bool | None = None
    verdict_bad = False
    cap: int | None = None
    cap_bad = False
    for line in setting_lines(text):
        match = MERGE_VERDICT_LINE.match(line)
        if match is not None:
            raw = (match.group(1) or "").strip().lower()
            if verdict is not None or verdict_bad or raw not in ("on", "off"):
                verdict_bad = True
                verdict = None
            else:
                verdict = raw == "on"
            continue
        match = MERGE_MAX_LINES_LINE.match(line)
        if match is not None:
            raw = (match.group(1) or "").strip()
            if (
                cap is not None
                or cap_bad
                or not raw.isascii()
                or not raw.isdigit()
                or not 1 <= int(raw) <= _MERGE_MAX_LINES_CEILING
            ):
                cap_bad = True
                cap = None
            else:
                cap = int(raw)
            continue
        match = RISK_PATHS_LINE.match(line)
        if match is not None:
            paths.read(match.group(1))
            continue
        match = CI_BYPASS_LINE.match(line)
        if match is not None:
            raw = (match.group(1) or "").strip().lower()
            if bypass is not None or bypass_bad or raw not in ("allow", "never"):
                bypass_bad = True
                bypass = None
            else:
                bypass = raw
    notes = [
        paths.note(_UNUSABLE_RISK_PATHS_NOTE, tree or _BaseTree(b"")),
        _UNUSABLE_CI_BYPASS_NOTE if bypass_bad else "",
    ]
    merge_notes = [
        note
        for bad, note in (
            (verdict_bad, _UNUSABLE_MERGE_VERDICT_NOTE),
            (cap_bad, _UNUSABLE_MERGE_MAX_LINES_NOTE),
        )
        if bad
    ]
    return RiskRead(
        paths=paths.paths,
        ci_bypass=bypass,
        note="; ".join(note for note in notes if note),
        merge_note="; ".join(merge_notes),
        merge_verdict=verdict,
        merge_max_lines=cap,
    )


def _lens_preferences(text: str) -> LensPreferencesRead:
    """The `review_lens_include:` and `review_lens_exclude:` lines' values
    (D69). One line per key; no line for a key reads as absent. Any line
    that is present but carries no comma-separated list of lens-shaped
    names, or a key that appears twice, makes the whole read unusable: the
    guideline stands, fail-open, with the note that says so. Fence-blind
    by design: this is main's parser, unchanged."""
    values: dict[str, list[str]] = {}
    for pattern, key in (
        (LENS_INCLUDE_LINE, "include"),
        (LENS_EXCLUDE_LINE, "exclude"),
    ):
        for line in setting_lines(text):
            match = pattern.match(line)
            if match is None:
                continue
            if key in values:
                return LensPreferencesRead(None, _UNUSABLE_LENSES_NOTE)
            raw = match.group(1)
            names = _lens_names(raw)
            if names is None:
                return LensPreferencesRead(None, _UNUSABLE_LENSES_NOTE)
            values[key] = names
    if not values:
        return LensPreferencesRead(None, "")
    return LensPreferencesRead(
        LensPreferences(
            include=tuple(values.get("include", ())),
            exclude=tuple(values.get("exclude", ())),
        ),
        "",
    )


def _lens_names(raw: str | None) -> list[str] | None:
    """A comma-separated list of lens-shaped names, deduplicated in file
    order, or None when the value is empty or any name is not lens-shaped.
    Whitespace around a name is the list's separator at work, not part of
    one."""
    if raw is None or not raw.strip():
        return None
    names: list[str] = []
    for piece in raw.split(","):
        name = piece.strip()
        if not LENS_NAME.fullmatch(name) or len(name) > 80:
            return None
        if name not in names:
            names.append(name)
    return names


# The shape of one path pattern (S5): glob-lite, the characters a repo
# path plausibly holds plus fnmatch's `*` and `?`. The framework paths
# `app/[slug]/page.tsx`, `app/(auth)/**` and `packages/@acme/**` are
# such paths, so `@ + ( ) [ ]` stand for themselves (#1448). Bracket
# classes stay outside the grammar: fnmatch would honor them, so a `[`
# is escaped, and an entry that can only mean a class (`[a-z]`) is
# refused with a note. Any other bracket (`*.[ch]`, `[id]`) can be a
# class or a name, so the merge-base tree decides: one that names nothing
# there draws a note, and still applies to a folder a change adds. `*`
# and `?` cover the shapes repos actually
# write (`src/**`, `*.min.js`, `dist/**` -- a pattern with no wildcard
# must match the whole path exactly, so a bare directory prefix matches
# nothing, and a note says so). A pattern never reaches a model or a
# note: only its effect on the order does, so this bound is the whole
# trust boundary the pattern carries.
_PATH_PATTERN = re.compile(r"[A-Za-z0-9/_.\- *?@+()\[\]]{1,200}")
_BRACKET_CLASS = re.compile(r"\[(?:[A-Za-z0-9]-[A-Za-z0-9])+\]")
# How many distinct patterns one line may carry; a longer list is
# unusable, fail-open, rather than silently truncated.
_MAX_PATH_PATTERNS = 32


@dataclass(frozen=True)
class _Patterns:
    """One path-list line's entries. `usable` is ready for fnmatch,
    deduplicated in file order. The positions count from 1 in the line:
    `refused` are outside the grammar, `anchored` start or end with a slash
    or start with `./`, which no repo path does, `plain` are the ones with
    no wildcard, lowercased, for the directory check, and `bracketed` are
    the path segments that hold a bracket, for the name check."""

    usable: tuple[str, ...] = ()
    refused: tuple[int, ...] = ()
    anchored: tuple[int, ...] = ()
    plain: tuple[tuple[int, str], ...] = ()
    bracketed: tuple[tuple[int, str], ...] = ()


def _path_patterns(raw: str | None) -> _Patterns | None:
    """A comma-separated list of path patterns, or None when the value is
    empty or there are more than `_MAX_PATH_PATTERNS`. Whitespace around a
    pattern is the list's separator at work, not part of one."""
    if raw is None or not raw.strip():
        return None
    usable: dict[str, None] = {}
    refused: list[int] = []
    anchored: list[int] = []
    plain: list[tuple[int, str]] = []
    bracketed: list[tuple[int, str]] = []
    for position, piece in enumerate(raw.split(","), start=1):
        pattern = piece.strip()
        if not _PATH_PATTERN.fullmatch(pattern) or _BRACKET_CLASS.search(pattern):
            refused.append(position)
            continue
        if pattern.startswith(("/", "./")) or pattern.endswith("/"):
            anchored.append(position)
        elif not {"*", "?"} & set(pattern):
            plain.append((position, pattern.lower()))
        escaped = pattern.replace("[", "[[]")
        bracketed += [
            (position, part)
            for part in escaped.lower().split("/")
            if {"[", "]"} & set(part)
        ]
        usable[escaped] = None
    if len(usable) > _MAX_PATH_PATTERNS:
        return None
    return _Patterns(
        tuple(usable),
        tuple(refused),
        tuple(anchored),
        tuple(plain),
        tuple(bracketed),
    )


class _BaseTree:
    """The merge-base tree's paths, read from the tarball only when a
    pattern asks about them. The archive check has passed by the time there
    is a pattern to ask about."""

    def __init__(self, tarball: bytes) -> None:
        self._tarball = tarball

    @cached_property
    def _paths(self) -> tuple[frozenset[str], frozenset[str]]:
        """Every path of the tree, lowercased, and those of directories."""
        found: set[str] = set()
        directories: set[str] = set()
        try:
            with tarfile.open(
                fileobj=io.BytesIO(self._tarball), mode="r:gz"
            ) as archive:
                for member in archive:
                    path = member.name.partition("/")[2].rstrip("/").lower()
                    found.add(path)
                    if not member.isdir():
                        path = path.rpartition("/")[0]
                    while path and path not in directories:
                        directories.add(path)
                        path = path.rpartition("/")[0]
        except (tarfile.TarError, OSError, EOFError):
            return frozenset(), frozenset()
        return frozenset(found), frozenset(directories)

    @property
    def directories(self) -> frozenset[str]:
        return self._paths[1]

    def names(self, part: str) -> bool:
        """Whether a path of the tree has a name that `part` matches, `part`
        being one segment of a pattern, lowercased and escaped."""
        match = re.compile(fnmatch.translate(f"*/{part}/*")).match
        return any(match(f"/{path}/") for path in self._paths[0])


def _entry_notes(key: str, read: _Patterns, tree: _BaseTree) -> str:
    """The note that names, by position, the entries of one path-list line
    that do nothing (#1448): never the entry's own text."""
    dead = sorted(
        {
            *read.anchored,
            *(at for at, path in read.plain if path in tree.directories),
        }
    )
    # Each distinct segment once: a line can repeat one thousands of times,
    # and every look goes through the whole tree.
    absent = {part for _, part in read.bracketed}
    absent -= {part for part in absent if tree.names(part)}
    unnamed = sorted({at for at, part in read.bracketed if part in absent})
    notes = []
    for positions, says in (
        (
            read.refused,
            (
                "not a path pattern (letters, digits, spaces and / _ . - @ + "
                "( ) [ ], with * and ? as the wildcards, and no bracket class)"
            ),
        ),
        (
            dead,
            (
                "a pattern that can match no file: a directory is written "
                "dir/**, with no leading / or ./ and no trailing /"
            ),
        ),
        (
            unnamed,
            (
                "a pattern whose [ ] names no file or directory of the merge "
                "base: brackets stand for themselves, and a class such as "
                "[ch] is not supported"
            ),
        ),
    ):
        if positions:
            one = len(positions) == 1
            listed = ", ".join(map(str, positions))
            notes.append(
                f"the reviewed repo's merge-base {REVIEW_MD}: "
                f"{'entry' if one else 'entries'} {listed} of its {key}: line "
                f"{'is' if one else 'are each'} {says}"
            )
    return "; ".join(notes)


def _path_ranks(text: str, tree: _BaseTree) -> PathRanksRead:
    """The `review_path_include:`, `review_path_exclude:` and
    `review_generated_files:` lines' values (S5, D81 Q6). One line per
    key; no line for a key reads as absent. Any line that is present but
    unusable -- a value outside its key's grammar, or a key that appears
    twice -- makes the whole read unusable: the risk order stands,
    fail-open, with the note that names each offending key, its condition
    and the default, never the rejected value. Fence-blind by design:
    this is the known keys' line-based parser, so a fenced known key is
    still live config, exactly as the ceiling's and the lens lines' own
    parsers read."""
    patterns: dict[str, tuple[str, ...]] = {}
    entry_notes: list[str] = []
    generated: bool | None = None
    bad: list[tuple[str, str]] = []
    for regex, key in (
        (PATH_INCLUDE_LINE, "review_path_include"),
        (PATH_EXCLUDE_LINE, "review_path_exclude"),
    ):
        for line in setting_lines(text):
            match = regex.match(line)
            if match is None:
                continue
            if key in patterns:
                bad.append((key, _PATH_PATTERN_CONDITION))
                continue
            parsed = _path_patterns(match.group(1))
            if parsed is not None:
                entry_notes.append(_entry_notes(key, parsed, tree))
            if parsed is None or parsed.refused:
                bad.append((key, _PATH_PATTERN_CONDITION))
                continue
            patterns[key] = parsed.usable
    for line in setting_lines(text):
        match = GENERATED_FILES_LINE.match(line)
        if match is None:
            continue
        if generated is not None:
            bad.append(("review_generated_files", _GENERATED_VALUE_CONDITION))
            continue
        raw = match.group(1)
        value = raw.strip().lower() if raw is not None else ""
        if value == "deprioritize":
            generated = True
        elif value == "normal":
            generated = False
        else:
            bad.append(("review_generated_files", _GENERATED_VALUE_CONDITION))
    entries = "; ".join(note for note in entry_notes if note)
    if bad:
        note = _unusable_ranks_note(bad)
        return PathRanksRead(None, f"{note}; {entries}" if entries else note)
    if not patterns and generated is None:
        return PathRanksRead(None, "")
    return PathRanksRead(
        PathRanks(
            include=tuple(patterns.get("review_path_include", ())),
            exclude=tuple(patterns.get("review_path_exclude", ())),
            generated=bool(generated),
        ),
        entries,
    )


def _unusable_ranks_note(bad: list[tuple[str, str]]) -> str:
    """The note for the offending path-ranking keys: each key named with
    its own condition, the default that stands, and no rejected value."""
    parts = [
        f"a {key}: line that is not {condition}"
        for key, condition in dict.fromkeys(bad)
    ]
    if len(parts) == 1:
        named = parts[0]
        return (
            f"the reviewed repo's merge-base {REVIEW_MD} carries {named}; "
            "it is ignored and the risk order stands"
        )
    named = ", ".join(parts[:-1]) + " and " + parts[-1]
    return (
        f"the reviewed repo's merge-base {REVIEW_MD} carries {named}; "
        "they are ignored and the risk order stands"
    )


# A config attempt the schema does not carry: a line in the `review_`
# key namespace, the namespace every setting line in this file lives in.
# The key a note names is bounded and markup-free by the same regex, so
# naming it carries no author-controlled text past validation. Lines
# outside the namespace -- a policy file's ordinary prose, an uppercase
# variant -- are not config attempts in this grammar and stay unremarked,
# exactly as they read today.
_UNSUPPORTED_KEY_LINE = re.compile(r"^review_([a-z0-9_]{1,80}):")
# The keys the build carries, in two sets by the branch that they are read
# from. The first set is read from the repo's default branch: the service's
# two post-window keys (S3, `parse_post_config`), the admission keys
# `service_admit.py` reads (#756, #761), the S7 execution-tool allow-list
# proposals (D88) and the setup and verify keys. The same file serves both
# windows, so a key a default-branch read carries is supported by the build,
# and naming it "unsupported" here would be the false note the named-note
# pattern exists to prevent. They are checked against `service_admit`
# `_ADMISSION_KEYS` by a test, so a key added there without this set fails
# rather than drawing a false note. All of them match the unsupported scan's
# shape, so the scan excludes them by name.
_DEFAULT_BRANCH_KEYS = frozenset(
    {
        "review_severity_floor",
        "review_post_verbosity",
        "review_base_include",
        "review_base_exclude",
        "review_skip_events",
        "review_requesters",
        "review_request_actions",
        "review_request_teams",
        "review_test_commands",
        "review_setup_commands",
        "review_setup_files",
        "review_setup_outputs",
        "review_verify_commands",
    }
)
# The keys `read_repo_config` reads from the merge base, each with what
# applies when its line could not be read. The over-bound notes are built
# from this table, so a key added here is always named in one (#1447).
_MERGE_BASE_KEYS = {
    "review_ceiling_usd": "the next ceiling setting that applies stands",
    "review_wall_seconds": "the derived review wall stands",
    "review_grounding_budget_seconds": "the default grounding budget stands",
    "review_model_tier": "the next tier setting that applies stands",
    "review_strong_paths": "no path raises the model tier",
    "review_fast_paths": "no path lowers the model tier",
    "review_mode": "the next mode setting that applies stands",
    "review_deep_paths": "no path deepens the review",
    "review_sibling_search": "the review mode decides",
    "review_dependency_advisories": (
        "the advisory lookup is off for this review and no package name leaves it"
    ),
    "review_suggestions": "no one-click fixes are offered",
    "review_issue_requirements": "linked-issue findings stay optional",
    "review_risk_paths": "no extra path raises the risk level",
    "review_ci_bypass": "no expedited-process recommendation is made",
    "review_merge_verdict": "no merge verdict is published",
    "review_merge_verdict_max_lines": "its default cap stands",
    "review_lens_include": "the picker's guideline stands",
    "review_lens_exclude": "the picker's guideline stands",
    "review_path_include": "the risk order stands",
    "review_path_exclude": "the risk order stands",
    "review_generated_files": "the risk order stands",
}
_KNOWN_KEYS = _DEFAULT_BRANCH_KEYS | _MERGE_BASE_KEYS.keys()
# How many distinct unsupported keys one note names; the remainder is
# counted, never listed, so the note is bounded controller text no
# matter how many unknown keys a file packs.
_UNSUPPORTED_KEYS_NAMED = 8

# A fenced code block's edge, the simple CommonMark subset the
# unsupported scan walks: up to three leading spaces, then at least
# three backticks or tildes. A backtick later on a backtick line makes it a
# sentence that starts with a code span, not a fence. A closing fence is the same character at at
# least the open fence's length, carries no info string, and sits inside
# the same indent bound; a 4-space-indented marker is an indented code
# block, not a fence. `service_admit.parse_repo_admission` skips fenced
# lines by this rule too: a fenced ``review_requesters:`` example read as
# live config would widen who may ask for a paid review.
FENCE_MARKER = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})")


def closes_fence(line: str, fence: str) -> bool:
    """Whether ``line`` closes the fence that ``fence`` (its marker run)
    opened."""
    marker = FENCE_MARKER.match(line)
    return (
        marker is not None
        and marker.group(1)[0] == fence[0]
        and len(marker.group(1)) >= len(fence)
        and not line[marker.end() :].strip()
    )


# A line that means to set a key but is not in the form the parsers read: a
# leading space, a list bullet, a hyphen in the key, or a space before the
# colon. The key letters are the exact form's own, so naming one carries no
# author text, and an uppercase key stays prose, as above. An example in an
# indented code block is named too: it looks the same as a setting indented by
# mistake, and an opt-out that is ignored in silence costs more than a note.
_NEAR_KEY_LINE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(review[-_][a-z0-9_-]{1,80})[ \t]*:"
)


def _near_miss_note(keys: Collection[str]) -> str:
    """The note for the known keys a line named in a form that is not read
    (#1447). The value is never applied, so `review_x: off` written as a
    bullet has not switched anything off, and the note says so."""
    listed = ", ".join(f"{key}:" for key in keys)
    return (
        f"the reviewed repo's merge-base {REVIEW_MD} has a line that looks like "
        f"{listed} but is not in the form this file needs (the key at the very "
        "start of the line, with underscores and no bullet, leading space or "
        "space before the colon); it is ignored and does not set anything"
    )


def _unsupported_notes(text: str) -> tuple[str, ...]:
    """The notes for the lines no parser reads: the known keys written in a
    form that is not read (`_near_miss_note`), and the keys the schema does
    not carry: one note,
    naming each distinct unknown `review_` key (at most
    `_UNSUPPORTED_KEYS_NAMED` of them, the remainder counted), the
    condition, and the default that stands -- never any rejected value.
    The key names are validated markup-free by the scan's regex, so the
    note carries no author-controlled text past validation.

    Lines inside a fenced code block are skipped: a repo's policy file
    may document a future key in an example, and an example is not a
    configuration attempt. The fence walk is CommonMark's fence-edge
    subset -- up to three leading spaces then at least three backticks
    or tildes opens; the same character at at least the open fence's
    length, with no info string, closes -- so a ``` example and a `~~~`
    example are both skipped, and a 4-space-indented marker is an
    indented code block, not a fence. An unbalanced fence flips the
    state for the rest of the file -- a missed or an extra note, either
    way fail-open and bounded, never a wrong value: the known keys' own
    parsers are line-based and unchanged, so a fenced known key is still
    live config."""
    seen: list[str] = []
    near: list[str] = []
    fence: str | None = None  # the open fence's marker run, e.g. "```"
    for line in setting_lines(text):
        marker = FENCE_MARKER.match(line)
        if fence is not None:
            if closes_fence(line, fence):
                fence = None
            continue
        if marker is not None:
            fence = marker.group(1)
            continue
        match = _UNSUPPORTED_KEY_LINE.match(line)
        if match is None:
            miss = _NEAR_KEY_LINE.match(line)
            key = miss.group(1).replace("-", "_") if miss is not None else ""
            if key in _KNOWN_KEYS and key not in near:
                near.append(key)
            continue
        key = f"review_{match.group(1)}"
        if key in _KNOWN_KEYS or key in seen:
            continue
        seen.append(key)
    notes = (_near_miss_note(near),) if near else ()
    if not seen:
        return notes
    named = seen[:_UNSUPPORTED_KEYS_NAMED]
    listed = ", ".join(f"{key}:" for key in named)
    extra = len(seen) - len(named)
    if extra:
        listed += f", and {extra} more unsupported key(s)"
    if len(named) == 1:
        note = (
            f"the reviewed repo's merge-base {REVIEW_MD} carries a {listed} "
            "line, which this build does not support; it is ignored and "
            "the default stands"
        )
    else:
        note = (
            f"the reviewed repo's merge-base {REVIEW_MD} carries unsupported "
            f"setting lines {listed}, which this build does not support; "
            "they are ignored and the defaults stand"
        )
    return (*notes, note)


@dataclass(frozen=True)
class PathRanksRead:
    """What the reviewed repo's merge-base `REVIEW.md` said about path
    ranking (config slice S5, D81 Q6): `ranks` is the ordering-only
    override, None when there is none; `note` is controller text,
    non-empty only when a ranking line was seen and ignored, or an entry of
    a usable one can match no file, so "lines present but unusable" can be
    told apart from "no lines". The value the note never carries is the
    rejected one: the risk order stands."""

    ranks: PathRanks | None
    note: str


@dataclass(frozen=True)
class RepoConfig:
    """The whole parse of the reviewed repo's **merge-base** `REVIEW.md`:
    `ceiling`, `lenses` and `ranks` are the D68/D69/S5 reads, and
    `unsupported_notes` name the keys the schema does not carry, empty
    when there are none -- a plain policy file reads exactly as it did
    before this module."""

    ceiling: CeilingRead
    lenses: LensPreferencesRead
    ranks: PathRanksRead = PathRanksRead(None, "")
    unsupported_notes: tuple[str, ...] = ()
    wall: WallRead = WallRead(None, "")
    model_tier: ModelTierRead = ModelTierRead()
    grounding_budget: GroundingBudgetRead = GroundingBudgetRead(None, "")
    risk: RiskRead = RiskRead()


def _unread_note(keys: Collection[str]) -> str:
    """The note for merge-base keys whose lines were not read because the
    file is over the read bound: each key with what applies instead."""
    effects: dict[str, list[str]] = {}
    for key in keys:
        effects.setdefault(_MERGE_BASE_KEYS[key], []).append(f"{key}:")
    listed = "; ".join(
        f"{' and '.join(named)} ({effect})" for effect, named in effects.items()
    )
    return (
        f"the reviewed repo's merge-base {REVIEW_MD} is over the "
        f"{MAX_CHECKED_BYTES}-byte read bound, so these lines, if any, were not "
        f"read: {listed}"
    )


def read_repo_config(
    base_tarball: bytes, unpack: UnpackLimits = DEFAULT_UNPACK
) -> RepoConfig:
    """The reviewed repo's merge-base `REVIEW.md`, parsed once against the
    closed schema: the D68/D69 lines, the S5 path-ranking lines, and the
    unsupported keys' named notes. `unpack` is the run's configured
    source-archive limits (`source_limits`), the same object every other
    archive check of the run reads. A tarball that fails the fail-closed
    archive check or no file at all reads as an empty config, silently; a
    file over the read bound is not parsed cut and names the bound on
    every read."""
    text = _review_md_text(base_tarball, unpack)
    if isinstance(text, _OverBound):
        ceiling = ("review_ceiling_usd",)
        lenses = ("review_lens_include", "review_lens_exclude")
        ranks = ("review_path_include", "review_path_exclude", "review_generated_files")
        wall = ("review_wall_seconds",)
        grounding = ("review_grounding_budget_seconds",)
        risk = ("review_risk_paths", "review_ci_bypass")
        merge = ("review_merge_verdict", "review_merge_verdict_max_lines")
        elsewhere = {*ceiling, *lenses, *ranks, *wall, *grounding, *risk, *merge}
        return RepoConfig(
            CeilingRead(None, _unread_note(ceiling)),
            LensPreferencesRead(None, _unread_note(lenses)),
            PathRanksRead(None, _unread_note(ranks)),
            wall=WallRead(None, _unread_note(wall)),
            model_tier=ModelTierRead(
                # Every key no other read names, so a new one is named here.
                note=_unread_note([k for k in _MERGE_BASE_KEYS if k not in elsewhere]),
                # D1321: a repo's `off` may be in the unread file, so the
                # lookup fails closed rather than sending names it may have
                # refused.
                dependency_advisories=False,
            ),
            grounding_budget=GroundingBudgetRead(None, _unread_note(grounding)),
            risk=RiskRead(note=_unread_note(risk), merge_note=_unread_note(merge)),
        )
    if text is None:
        return RepoConfig(
            CeilingRead(None, ""),
            LensPreferencesRead(None, ""),
            PathRanksRead(None, ""),
        )
    tree = _BaseTree(base_tarball)
    return RepoConfig(
        _ceiling_value(text),
        _lens_preferences(text),
        _path_ranks(text, tree),
        _unsupported_notes(text),
        _wall_value(text),
        _model_tier(text, tree),
        _grounding_budget_value(text),
        _risk(text, tree),
    )


def review_md_ceiling(
    base_tarball: bytes, unpack: UnpackLimits = DEFAULT_UNPACK
) -> CeilingRead:
    """The reviewed repo's `review_ceiling_usd:` line in its **merge-base**
    `REVIEW.md` (D68) -- the base tarball the review already fetches, the
    tree the PR branched from, not the base-ref tip; a ceiling the repo
    changes on the base tip takes effect for pull requests branched after
    it, and a PR cannot raise or lower its own ceiling either way. A
    tarball that fails the fail-closed archive check, a missing file, or
    no ceiling line read as `CeilingRead(None, "")` -- the default stands,
    silently, exactly as no override at all. A line that is present but
    not a positive dollar amount, more than one, or a file over the read
    bound read as `CeilingRead(None, note)`: the default still stands,
    fail-open, and the note says the line was seen and ignored."""
    return read_repo_config(base_tarball, unpack).ceiling


def review_md_lens_preferences(
    base_tarball: bytes, unpack: UnpackLimits = DEFAULT_UNPACK
) -> LensPreferencesRead:
    """The reviewed repo's `review_lens_include:` and
    `review_lens_exclude:` lines in its **merge-base** `REVIEW.md` (D69) --
    the same tree the ceiling is read from, so a PR cannot move its own
    override either. No lines read as `LensPreferencesRead(None, "")`: the
    guideline stands, exactly as no override at all. Lines that are
    present but not comma-separated lists of lens-shaped names, a key
    repeated, or a file over the read bound read as
    `LensPreferencesRead(None, note)`: the guideline still stands,
    fail-open, and the note says the lines were seen and ignored. A name
    that is lens-shaped but matches no bundle lens is kept: an include
    shows up as its own NOT RUN line and an exclude as the recorded
    override, never silently guessed or dropped."""
    return read_repo_config(base_tarball, unpack).lenses


def review_md_path_ranks(
    base_tarball: bytes, unpack: UnpackLimits = DEFAULT_UNPACK
) -> PathRanksRead:
    """The reviewed repo's path-ranking lines in its **merge-base**
    `REVIEW.md` (config slice S5, D81 Q6) -- the same tree the ceiling and
    the lens preference are read from, so a PR cannot move its own
    ranking either. No line reads as `PathRanksRead(None, "")`: the risk
    order stands, exactly as no setting at all. A line that is present
    but outside its key's grammar, a key repeated, or a file over the
    read bound reads as `PathRanksRead(None, note)`: the risk order still
    stands, fail-open, and the note names the key, the condition and the
    default -- never the rejected value. Ordering only, never exclusion:
    whatever the parsed `PathRanks` carries, `diffs.rank_files` only
    re-orders, and no file ever leaves the review (Q25 untouched)."""
    return read_repo_config(base_tarball, unpack).ranks
