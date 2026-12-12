# SPDX-License-Identifier: MIT
# tests/test_ci_pass_marker_guard.py
"""Pin the pass-marker's safety properties mechanically, not just in comments.

The restack-skip in ci.yml (the `changes` job's marker block) rests on
properties that live in `if:` expressions and `with:` inputs, where a
well-meaning later edit -- adding a `restore-keys:`, widening the lookup to
another trigger, letting the lookup's and the save's key templates drift,
or reordering the save ahead of the gate's fail-check step -- would turn a
miss into a green for the wrong tree and leave every comment on the page
stale. Round-1 review on the pass-marker PR asked for exactly this: a guard
over the parsed workflow asserting the properties, in the repo's
established `test_ci_*` shape. The failure mode is the one the comments
themselves call the direction the mechanism must never be able to lean.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"

LOOKUP_KEY = (
    "ci-pass-pr-${{ steps.tree.outputs.tree }}-${{ steps.filter-shape.outputs.shape }}"
)
SAVE_KEY = "ci-pass-pr-${{ needs.changes.outputs.tree }}-${{ needs.changes.outputs.filter_shape }}"
PR_ONLY_IF = "github.event_name == 'pull_request'"
SAVE_IF = f"{PR_ONLY_IF} && needs.changes.outputs.already_passed != 'true'"
SKIP_ARM = "needs.changes.outputs.already_passed != 'true'"

# Every job allowed to skip on the marker. A new expensive job must be added
# here deliberately (with a well-formed skip arm), which is what keeps a new
# job from silently opting out of the skip -- or, worse, from inheriting a
# malformed one.
SKIP_JOBS = frozenset(
    {
        "lint",
        "tests",
        "reviewer-tests",
        "reviewer-queue-postgres",
        "liveness",
        "sweep-plan-pins",
    }
)


def _load_ci() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))


def _steps_by_id(job: dict) -> dict:
    return {step["id"]: step for step in job.get("steps", []) if "id" in step}


def _steps_by_name(job: dict) -> dict:
    return {step["name"]: step for step in job.get("steps", []) if "name" in step}


def _normalize(expression: str) -> str:
    return re.sub(r"\s+", " ", expression or "").strip()


def test_marker_lookup_steps_exist():
    """Sanity check the other tests here rest on: if the steps are renamed or
    removed, every assertion below would fail on missing keys anyway, but an
    explicit check names the real regression instead of a KeyError."""
    ci = _load_ci()
    changes_steps = _steps_by_id(ci["jobs"]["changes"])
    assert {"tree", "filter-shape", "pass-marker"} <= set(changes_steps), (
        "ci.yml's `changes` job no longer carries the pass-marker lookup "
        "steps -- the restack-skip mechanism has moved or been removed; "
        "update this guard either way."
    )


def test_lookup_is_exact_key_only():
    """No `restore-keys:` on the lookup: a prefix or fuzzy match would let a
    *different* tree or diff shape's marker green this one -- the one
    direction the marker block's own comment says the mechanism must never
    be able to lean."""
    lookup = _steps_by_id(_load_ci()["jobs"]["changes"])["pass-marker"]
    with_keys = set(lookup.get("with", {}) or {})
    assert "restore-keys" not in with_keys, (
        "the pass-marker lookup carries `restore-keys:` -- a prefix or fuzzy "
        "match would restore a *different* tree's (or diff shape's) marker "
        "and skip a run whose jobs never passed. Exact key or nothing."
    )
    assert lookup.get("with", {}).get("lookup-only") is True, (
        "the pass-marker lookup must stay lookup-only: the `changes` job has "
        "nothing to restore and must never pay for a download"
    )


def test_lookup_and_save_are_pull_request_only():
    """Schedules, workflow_dispatch and pushes never look up and never save:
    the schedules are the drift-catchers (#379) and a merge-time push on main
    must always run the full matrix (the marker block's comment names both).
    This pins the two halves' `if:`s so neither can widen silently."""
    ci = _load_ci()
    lookup = _steps_by_id(ci["jobs"]["changes"])["pass-marker"]
    assert _normalize(lookup.get("if", "")) == PR_ONLY_IF, (
        "the pass-marker lookup's `if` is no longer pull_request-only -- "
        "schedules, workflow_dispatch and pushes must never consult the "
        "marker (drift-catchers, #379)"
    )
    gate_steps = _steps_by_name(ci["jobs"]["gate"])
    for name in (
        "Materialize the pass-marker file",
        "Save the pass marker for this tree",
    ):
        assert _normalize(gate_steps[name].get("if", "")) == SAVE_IF, (
            f"the gate step {name!r} is no longer gated on "
            f"`{SAVE_IF}` -- pushes, schedules and workflow_dispatch must "
            "never save a marker, and the save must never fire on a "
            "skip-through"
        )


def test_save_is_gated_on_not_already_passed():
    """A skip-through must not rewrite the marker: only a run whose gated
    jobs actually ran and passed may write it (the marker then means exactly
    'a real run went green on this tree and shape'). The gate's two marker
    steps carry that arm -- pinned here so an edit cannot drop it."""
    gate_steps = _steps_by_name(_load_ci()["jobs"]["gate"])
    for name in (
        "Materialize the pass-marker file",
        "Save the pass marker for this tree",
    ):
        gate_if = _normalize(gate_steps[name].get("if", ""))
        assert SKIP_ARM in gate_if, (
            f"the gate step {name!r} lost its `already_passed != 'true'` "
            "guard -- a skip-through run would now rewrite the marker, "
            "letting a marker outlive the evidence behind it"
        )


def test_lookup_and_save_key_templates_match():
    """The lookup's and the save's key templates must stay in lockstep: class
    prefix, tree and filter shape. A drift between them would save markers a
    lookup can never find (harmless but silent) -- or, after a future edit,
    match across shapes, which is the dangerous direction."""
    ci = _load_ci()
    lookup = _steps_by_id(ci["jobs"]["changes"])["pass-marker"]
    gate_steps = _steps_by_name(ci["jobs"]["gate"])
    lookup_key = lookup["with"]["key"]
    save_key = gate_steps["Save the pass marker for this tree"]["with"]["key"]
    assert lookup_key == LOOKUP_KEY, (
        f"the lookup key template drifted from {LOOKUP_KEY!r} -- update this "
        "guard deliberately when the marker's meaning changes"
    )
    assert save_key == SAVE_KEY, (
        f"the save key template drifted from {SAVE_KEY!r} -- it must name "
        "the same class prefix, tree and filter shape the lookup does"
    )


def test_already_passed_output_reflects_the_lookup():
    """`already_passed` must be the lookup's own cache-hit verdict and
    nothing else: it is the one bit every skip arm below consumes."""
    outputs = _load_ci()["jobs"]["changes"].get("outputs") or {}
    assert _normalize(outputs.get("already_passed", "")) == (
        "${{ steps.pass-marker.outputs.cache-hit == 'true' }}"
    ), (
        "the `already_passed` output no longer reads the lookup's cache-hit "
        "directly -- every skip arm's soundness rests on this expression"
    )


def test_save_steps_follow_the_fail_check_step():
    """The marker's write side must sit after the gate's fail-check step: a
    failed or cancelled needed job exits the job there, so ordering is what
    makes 'only a green run saves' true. A reorder would let a red run write
    a marker."""
    ci = _load_ci()
    gate_steps = ci["jobs"]["gate"]["steps"]
    names = [step.get("name") for step in gate_steps]
    fail_check = next(
        index
        for index, name in enumerate(names)
        if name and name.startswith("Fail if any needed job")
    )
    save = names.index("Save the pass marker for this tree")
    assert save > fail_check, (
        "the marker save step no longer follows the gate's fail-check step "
        "-- a failed or cancelled run could write a marker again"
    )


def test_shape_token_covers_every_output_the_skip_jobs_read():
    """The shape token must cover every `changes` output any skip-armed job's
    `if` reads. The token is built by hand in the `filter-shape` step, so a
    ninth filter added to a marker-gated job without extending that step
    would leave two same-tree runs with different filter outcomes colliding
    on one key -- and the marker-writing run may have skipped the job the
    consuming run's filters now require. The guard derives the required set
    from the parsed workflow (the `test_ci_job_gates_cover_step_gates`
    reachability guard already ties every step-level output read to its
    job's `if`, so the job `if`s are the complete demand side) and follows
    the whole chain -- filter output, env mapping, token label -- so no
    link can go stale alone."""
    ci = _load_ci()
    shape_step = _steps_by_id(ci["jobs"]["changes"])["filter-shape"]
    env = shape_step.get("env") or {}
    run_text = shape_step.get("run", "")
    consumed = {}
    for var, value in env.items():
        match = re.search(r"steps\.filter\.outputs\.(\w+)", value or "")
        assert match, (
            f"the `filter-shape` env mapping {var!r} no longer reads a dorny "
            "filter output -- the shape token's inputs have moved; update "
            "this guard either way"
        )
        output_name = match.group(1)
        consumed[output_name] = var
        label = f'{output_name}$(bit "${var}")'
        assert label in run_text, (
            f"the shape token no longer embeds {output_name!r} via {var!r} "
            f"(expected `{label}` in the step's run script) -- a field "
            "dropped from the token lets two same-tree runs with different "
            "filter outcomes collide on one key, and one of them skips a "
            "job its own filters require"
        )
    required = set()
    for job_name in SKIP_JOBS:
        job_if = ci["jobs"][job_name].get("if", "") or ""
        required |= set(re.findall(r"needs\.changes\.outputs\.(\w+)", job_if))
    required.discard("already_passed")
    uncovered = sorted(required - set(consumed))
    assert not uncovered, (
        f"the shape token does not cover {uncovered}, which skip-armed jobs "
        "read in their `if`s -- a same-tree run whose filters select them "
        "differently could hit a marker written under outcomes that never "
        "ran those jobs; extend the `filter-shape` step and this guard's "
        "expectations together"
    )


def test_every_already_passed_job_leads_with_a_well_formed_skip_arm():
    """Every job whose `if` references `already_passed` must lead with
    `needs.changes.outputs.already_passed != 'true' &&` over ONE parenthesized
    group. `&&` binds tighter than `||`, so a missing parenthesis would leave
    the marker arm guarding only the first filter and silently running (or,
    after a future edit, wrongly skipping) the rest; and the exact job set is
    pinned so a new expensive job must be added here deliberately rather than
    silently opting out of the skip."""
    ci = _load_ci()
    skip_jobs = set()
    malformed = []
    for job_name, job in ci["jobs"].items():
        if job_name == "changes":
            continue
        job_if = _normalize(job.get("if", "") or "")
        if "already_passed" not in job_if:
            continue
        skip_jobs.add(job_name)
        prefix = f"{SKIP_ARM} && ("
        if not job_if.startswith(prefix) or not job_if.endswith(")"):
            malformed.append(f"job {job_name!r}: {job_if}")
            continue
        remainder = job_if[len(prefix) :]
        depth = 1
        for char in remainder[:-1]:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    malformed.append(
                        f"job {job_name!r}: the skip arm's parenthesized "
                        f"group closes early: {job_if}"
                    )
                    break
        else:
            if depth != 1:
                malformed.append(f"job {job_name!r}: unbalanced parentheses: {job_if}")
    assert skip_jobs == SKIP_JOBS, (
        f"the set of jobs skipping on the pass-marker moved: {sorted(skip_jobs)} "
        f"(expected {sorted(SKIP_JOBS)}) -- add a new expensive job here "
        "deliberately, with a well-formed skip arm"
    )
    assert not malformed, (
        "ci.yml has malformed `already_passed` skip arms (`&&` binds tighter "
        f"than `||`, so the shape matters): {malformed}"
    )
