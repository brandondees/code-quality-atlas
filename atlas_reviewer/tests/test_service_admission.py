# SPDX-License-Identifier: MIT
"""The repo-narrowed admission config: parsing the base-ref ``REVIEW.md``
lines, the narrowing of an already-admitted delivery, and the retarget
(``edited`` with ``changes.base``) re-admission."""

import json
import re
from decimal import Decimal
from pathlib import Path

from atlas_reviewer.repo_config import (
    parse_setup_commands,
    parse_verify_commands,
    read_repo_config,
)
from atlas_reviewer.service_admit import (
    BASE_BRANCH_REASON,
    NO_NARROWING,
    SKIP_EVENT_REASON,
    SKIPPABLE_EVENTS,
    Admitted,
    Ignored,
    RequesterPolicy,
    admit,
    narrow,
    parse_repo_admission,
    requester_policy,
)

from .helpers import source_tarball


def _payload(
    action="opened",
    *,
    labels=(),
    base_ref="main",
):
    pull = {
        "number": 7,
        "head": {"sha": "a" * 40},
        "base": {"ref": base_ref, "repo": {"full_name": "o/r"}},
        "labels": [{"name": label} for label in labels],
    }
    return {"action": action, "pull_request": pull}


def _lines(**keys):
    text = ""
    for key, value in keys.items():
        text += f"review_{key}: {value}\n"
    return text


def test_no_text_and_no_lines_read_as_no_narrowing():
    for text in (None, "", "\n", "# only a comment\n", "prose, not config\n"):
        assert parse_repo_admission(text) == NO_NARROWING
        assert parse_repo_admission(text).notes == ()


ROOT = Path(__file__).resolve().parents[2]


def test_a_key_set_only_inside_a_code_fence_is_not_applied_and_is_named():
    """An owner who removed the `# ` where the example stands has not turned
    the setting on, and the notes say so (#1436)."""
    template = (ROOT / "templates" / "REVIEW.md").read_text(encoding="utf-8")
    assert parse_repo_admission(template) == NO_NARROWING
    in_place = template.replace("# review_skip_events:", "review_skip_events:")
    admission = parse_repo_admission(in_place + "```\nreview_requesters: user:x\n```\n")
    assert admission.skip_events == frozenset()
    assert admission.requesters == ()
    skipped, requesters = admission.notes
    assert "review_skip_events: line only inside a code fence" in skipped
    assert "review_requesters: line only inside a code fence" in requesters


def test_a_fenced_example_beside_the_live_line_is_not_named():
    fenced = "```\nreview_skip_events: edited\n```\n"
    for text in (
        f"{fenced}review_skip_events: opened\n",
        f"review_skip_events: opened\n{fenced}{fenced}",
    ):
        admission = parse_repo_admission(text)
        assert admission.skip_events == frozenset({"opened"})
        assert admission.notes == ()
    assert len(parse_repo_admission(fenced + fenced).notes) == 1


def test_a_sentence_that_starts_with_triple_backticks_opens_no_fence():
    """Issue #1528: CommonMark allows no backtick in a backtick fence's info
    string, and every setting after such a sentence was ignored."""
    admission = parse_repo_admission(
        "```review_skip_events``` is a key\nreview_requesters: user:ada\n"
    )
    assert admission.requesters == ("user:ada",)
    assert admission.notes == ()
    # A tilde fence's info string may hold backticks.
    tildes = parse_repo_admission("~~~ `x`\nreview_requesters: user:ada\n~~~\n")
    assert tildes.requesters == ()


def test_the_longest_team_name_is_usable_on_both_lines():
    """Issue #1528: GitHub allows an org of 39 characters and a slug of 255."""
    team = "o" * 39 + "/" + "s" * 255
    admission = parse_repo_admission(
        f"review_request_teams: {team}, acme/core\nreview_requesters: team:{team}\n"
    )
    assert admission.request_teams == (("o" * 39, "s" * 255), ("acme", "core"))
    assert admission.requesters == (f"team:{team}",)
    assert admission.notes == ()
    # The other entries keep the short limit, and a longer team none at all.
    for line in (f"review_base_include: {'b' * 65}", f"review_request_teams: {team}s"):
        assert len(parse_repo_admission(line + "\n").notes) == 1


def test_following_the_templates_instruction_turns_each_example_on():
    """Every commented example, copied below its block without the `# `,
    is read by the parser that owns it, with nothing to note."""
    template = (ROOT / "templates" / "REVIEW.md").read_text(encoding="utf-8")
    text = re.sub(
        r"^```text\n((?:# review_[^\n]*\n)+)```\n",
        lambda block: block[0] + re.sub("^# ", "", block[1], flags=re.MULTILINE),
        template,
        flags=re.MULTILINE,
    )
    examples = re.findall(r"^# (review_\w+):.*to turn this on", template, re.MULTILINE)
    assert len(examples) == 7
    assert all(re.search(f"^{key}:", text, re.MULTILINE) for key in examples)

    admission = parse_repo_admission(text)
    assert admission.skip_events == SKIPPABLE_EVENTS
    assert admission.notes == ()
    config = read_repo_config(source_tarball({"REVIEW.md": text.encode()}, top="r"))
    assert config.ceiling.value == Decimal(25)
    assert config.model_tier.strong_paths == ("src/payments/**", "migrations/**")
    assert config.unsupported_notes == ()
    setup, verify = parse_setup_commands(text), parse_verify_commands(text)
    assert len(setup.commands) == len(verify.commands) == 1
    assert setup.files == ("requirements.txt",)
    assert setup.outputs == ("node_modules",)
    assert (config.ceiling.note, config.model_tier.note) == ("", "")
    assert setup.notes == verify.notes == ()


def test_every_key_parses_its_comma_separated_entries():
    admission = parse_repo_admission(
        _lines(
            base_include="main, release*",
            base_exclude="draft/*",
            skip_events="opened, synchronize",
        )
    )
    assert admission.base_include == ("main", "release*")
    assert admission.base_exclude == ("draft/*",)
    assert admission.skip_events == frozenset({"opened", "synchronize"})
    assert admission.notes == ()


def test_a_comment_after_the_value_is_not_part_of_it():
    admission = parse_repo_admission("review_base_include: main # trunk only\n")
    assert admission.base_include == ("main",)
    assert admission.notes == ()


def test_a_bare_key_is_unusable_and_named():
    admission = parse_repo_admission("review_base_include:\n")
    assert admission.base_include == ()
    assert len(admission.notes) == 1
    assert "review_base_include" in admission.notes[0]
    assert "ignored" in admission.notes[0]


def test_an_entry_outside_its_key_grammar_is_unusable_and_named():
    # A skip event that is not one of the three accepted actions.
    unusable_event = parse_repo_admission("review_skip_events: closed\n")
    assert unusable_event.skip_events == frozenset()
    assert unusable_event.notes
    # A base-branch entry with a glob the grammar does not carry.
    assert parse_repo_admission("review_base_include: feat*x\n").base_include == ()
    # An empty entry, an over-long branch name, and a control character.
    assert parse_repo_admission("review_base_exclude: a,,b\n").base_exclude == ()
    over = "x" * 65
    assert parse_repo_admission(f"review_base_include: {over}\n").base_include == ()
    assert parse_repo_admission("review_base_exclude: bad\x01name\n").base_exclude == ()


def test_a_key_that_appears_twice_is_unusable_and_named():
    admission = parse_repo_admission(
        "review_base_include: one\ndocumentation only\nreview_base_include: two\n"
    )
    assert admission.base_include == ()
    assert len(admission.notes) == 1
    assert "review_base_include" in admission.notes[0]


def test_more_entries_than_the_cap_is_unusable():
    entries = ", ".join(f"branch-{i}" for i in range(33))
    admission = parse_repo_admission(f"review_base_include: {entries}\n")
    assert admission.base_include == ()
    assert "review_base_include" in admission.notes[0]
    at_cap = ", ".join(f"branch-{i}" for i in range(32))
    assert parse_repo_admission(f"review_base_include: {at_cap}\n") != NO_NARROWING


def test_every_unusable_key_is_named_once_and_a_repeat_adds_no_note():
    text = (
        "review_base_include: bad\x01\n"
        "review_base_exclude: bad\x01\n"
        "review_skip_events: closed\n"
        "review_base_include: also-bad!\n"
        "review_skip_events: opened extra\n"
    )
    notes = parse_repo_admission(text).notes
    assert len(notes) == 3
    assert all("ignored" in note for note in notes)


def test_one_bad_line_leaves_the_other_keys_parsed():
    admission = parse_repo_admission(
        "review_skip_events: opened\nreview_base_exclude: not a branch!\n"
    )
    assert admission.skip_events == frozenset({"opened"})
    assert admission.base_exclude == ()
    assert len(admission.notes) == 1


def test_a_label_rule_cannot_narrow():
    """The label filters are deliberately absent: the PR author can set
    labels, so a skip rule on them would let an author opt their own PR
    out of review. A label line is not an admission key -- it narrows
    nothing, and naming unknown keys is the shared config parser's
    surface, not this slice's."""
    admission = parse_repo_admission(
        "review_required_labels: priority\nreview_skip_labels: wip\n"
    )
    assert admission == NO_NARROWING
    assert narrow(_payload(labels=("wip",)), admission) is None


def test_a_skip_event_removes_only_that_event():
    admission = parse_repo_admission("review_skip_events: synchronize\n")
    assert narrow(_payload("synchronize"), admission).reason == SKIP_EVENT_REASON
    assert narrow(_payload("opened"), admission) is None
    assert narrow(_payload("ready_for_review"), admission) is None


def test_the_fixed_words_are_read_without_regard_to_case():
    """#1447: the review-side words already were."""
    admission = parse_repo_admission(
        "review_skip_events: Opened, Synchronize\n"
        "review_request_actions: Review_Requested\n"
    )
    assert admission.skip_events == {"opened", "synchronize"}
    assert admission.request_actions == {"review_requested"}
    assert admission.notes == ()
    admission = parse_repo_admission(
        "review_requesters: Owner, User:Alice, Permission:Write, Team:Acme/Core\n"
    )
    assert admission.notes == ()
    assert requester_policy(admission, "") == RequesterPolicy(
        owner=True,
        users=frozenset({"alice"}),
        permissions=("write",),
        teams=(("acme", "core"),),
    )


def test_a_requester_that_is_not_ascii_is_refused():
    """The Kelvin sign lowercases to a plain `k`, so `user:\u212aate` let in
    the login `kate`."""
    admission = parse_repo_admission("review_requesters: owner, user:\u212aate\n")
    assert admission.requesters == () and admission.notes


def test_base_include_limits_review_to_the_named_branches():
    admission = parse_repo_admission("review_base_include: main, release*\n")
    assert narrow(_payload(base_ref="main"), admission) is None
    assert narrow(_payload(base_ref="release-1"), admission) is None
    skipped = narrow(_payload(base_ref="feature/x"), admission)
    assert skipped is not None and skipped.reason == BASE_BRANCH_REASON


def test_a_base_ref_the_shape_does_not_carry_matches_no_include():
    admission = parse_repo_admission("review_base_include: main\n")
    payload = _payload()
    del payload["pull_request"]["base"]["ref"]
    assert narrow(payload, admission).reason == BASE_BRANCH_REASON


def test_base_exclude_wins_over_include():
    admission = parse_repo_admission(_lines(base_include="main", base_exclude="main"))
    assert narrow(_payload(base_ref="main"), admission).reason == BASE_BRANCH_REASON
    excluded_alone = parse_repo_admission(_lines(base_exclude="hotfix*"))
    skipped = narrow(_payload(base_ref="hotfix-2"), excluded_alone)
    assert skipped is not None and skipped.reason == BASE_BRANCH_REASON
    assert narrow(_payload(base_ref="main"), excluded_alone) is None


def test_the_checks_run_in_a_fixed_order_and_the_first_hit_wins():
    admission = parse_repo_admission(_lines(base_include="main", skip_events="opened"))
    first = narrow(_payload("opened", base_ref="feature/x"), admission)
    assert first is not None and first.reason == SKIP_EVENT_REASON
    second = narrow(_payload("synchronize", base_ref="feature/x"), admission)
    assert second is not None and second.reason == BASE_BRANCH_REASON


def test_narrowing_json_payload_round_trips_through_a_real_delivery_shape():
    """The narrowing reads the payload shapes GitHub actually sends; a
    delivery body decoded as JSON narrows without a KeyError."""
    body = json.dumps(
        {
            "action": "opened",
            "pull_request": {
                "number": 7,
                "draft": False,
                "head": {"sha": "a" * 40},
                "base": {"ref": "main", "repo": {"full_name": "o/r"}},
            },
            "repository": {"full_name": "o/r"},
        }
    )
    admission = parse_repo_admission("review_base_exclude: main\n")
    assert narrow(json.loads(body), admission).reason == BASE_BRANCH_REASON


def test_a_leading_byte_order_mark_is_not_prose():
    """A UTF-8 BOM before the first key line must not silence it: the
    line still parses, or a still-unusable one is still named, the
    distinguishability the unusable-line pattern promises."""
    bom = "﻿"
    parsed = parse_repo_admission(f"{bom}review_base_include: main\n")
    assert parsed.base_include == ("main",)
    assert parsed.notes == ()
    unusable = parse_repo_admission(f"{bom}review_base_include:\n")
    assert unusable.base_include == ()
    assert len(unusable.notes) == 1
    assert "review_base_include" in unusable.notes[0]


def test_the_default_branch_comes_from_the_repository_object():
    """The config's source branch is the repository's default branch,
    from the payload's repository object; a shape without one is empty
    and the reader recovers it with a lookup."""
    from atlas_reviewer.service_admit import default_branch

    payload = _payload()
    payload["repository"] = {"full_name": "o/r", "default_branch": "trunk"}
    assert default_branch(payload) == "trunk"
    del payload["repository"]["default_branch"]
    assert default_branch(payload) == ""
    assert default_branch({}) == ""


def _delivery(
    action="opened",
    *,
    changes=None,
    base_ref="main",
    draft=False,
    sha="a" * 40,
):
    pull = {
        "number": 7,
        "draft": draft,
        "state": "open",
        "updated_at": "2026-11-19T12:00:00Z",
        "head": {"sha": sha},
        "base": {"ref": base_ref, "repo": {"full_name": "o/r"}},
    }
    delivery = {
        "action": action,
        "pull_request": pull,
        "repository": {"full_name": "o/r", "default_branch": "trunk"},
    }
    if changes is not None:
        delivery["changes"] = changes
    return delivery


def test_a_base_change_edit_is_admitted():
    retarget = _delivery("edited", changes={"base": {"ref": {"from": "old"}}})
    decision = admit(retarget, frozenset({"o/r"}), blocked_logins=frozenset())
    assert isinstance(decision, Admitted)


def test_a_title_or_body_edit_is_ignored():
    """The retarget widening is narrow: only a delivery whose ``changes``
    carries a non-empty ``base`` object re-enters admission; a title or
    body edit changes nothing the admission decision reads, so it stays
    outside. GitHub's own payload always carries ``ref.from`` under
    ``changes.base``, so a non-dict or empty ``changes.base`` is not a
    retarget either and fails closed."""
    for changes in (
        {"title": {"from": "old"}},
        {"body": {"from": "old"}},
        {"title": {"from": "a"}, "body": {"from": "b"}},
        {},
        {"base": "main"},
        {"base": 7},
        {"base": {}},
    ):
        assert admit(
            _delivery("edited", changes=changes),
            frozenset({"o/r"}),
            blocked_logins=frozenset(),
        ) == (Ignored("action"))
    assert admit(
        _delivery("edited"), frozenset({"o/r"}), blocked_logins=frozenset()
    ) == Ignored("action")


def test_a_base_change_edit_still_runs_the_rest_of_the_envelope():
    draft = _delivery("edited", changes={"base": {"ref": {"from": "old"}}}, draft=True)
    assert admit(draft, frozenset({"o/r"}), blocked_logins=frozenset()) == Ignored(
        "draft"
    )
    forked = _delivery("edited", changes={"base": {"ref": {"from": "old"}}})
    forked["pull_request"]["base"]["repo"]["full_name"] = "other/r"
    assert admit(forked, frozenset({"o/r"}), blocked_logins=frozenset()) == Ignored(
        "repository"
    )


def test_a_retarget_is_evaluated_against_the_new_base():
    """The narrowing's match target stays the delivery's base branch,
    which on a retarget payload is the branch the PR now targets -- the
    new base, not the ``changes.base.from`` one it left."""
    retarget = _delivery("edited", changes={"base": {"ref": {"from": "main"}}})
    retarget["pull_request"]["base"]["ref"] = "release-1"
    admission = parse_repo_admission("review_base_include: release*\n")
    assert narrow(retarget, admission) is None
    leaving = _delivery("edited", changes={"base": {"ref": {"from": "release-1"}}})
    leaving["pull_request"]["base"]["ref"] = "main"
    assert narrow(leaving, admission).reason == BASE_BRANCH_REASON


def test_a_retarget_into_an_excluded_base_is_skipped_with_the_usual_reason():
    retarget = _delivery("edited", changes={"base": {"ref": {"from": "main"}}})
    retarget["pull_request"]["base"]["ref"] = "hotfix-2"
    admission = parse_repo_admission("review_base_exclude: hotfix*\n")
    assert narrow(retarget, admission).reason == BASE_BRANCH_REASON


def test_a_retarget_is_a_skippable_event_and_the_opt_out_holds():
    """``edited`` is a legal ``review_skip_events`` value, so the
    documented invariant holds again: a repo that skips every skippable
    event is never reviewed. Skipping ``edited`` suppresses the
    retarget-triggered review only; a retarget under a skip set that
    does not name it stays admitted through the narrowing."""
    admission = parse_repo_admission("review_skip_events: edited\n")
    assert admission.skip_events == frozenset({"edited"})
    assert admission.notes == ()
    retarget = _delivery("edited", changes={"base": {"ref": {"from": "main"}}})
    assert narrow(retarget, admission).reason == SKIP_EVENT_REASON
    other = parse_repo_admission("review_skip_events: synchronize\n")
    assert narrow(retarget, other) is None


def test_a_retarget_of_a_closed_pr_is_ignored():
    """GitHub retargets only an open PR, so a closed-PR retarget is not
    a documented delivery; the state guard is defense-in-depth, so an
    anomalous one costs no review and posts no comment."""
    closed = _delivery("edited", changes={"base": {"ref": {"from": "old"}}})
    closed["pull_request"]["state"] = "closed"
    assert admit(closed, frozenset({"o/r"}), blocked_logins=frozenset()) == Ignored(
        "state"
    )


def test_this_repos_own_review_md_parses_to_skippable_events_only():
    """D105's own-repo setting, pinned where the parser is tested — and
    pinned at the parse's sanity, not at the policy's current value
    (round-1 review of #956, M1): the line is this repo's own decision
    and the documented restore path narrows it, so an exact-set pin
    would turn every legitimate narrowing into CI red. What must hold
    is what the parser guarantees: every entry the line carries is a
    skippable event, and no line was present but unusable. A garbled
    line — an unknown event name, an unusable value — fails here; a
    narrowed one does not."""
    root = Path(__file__).resolve().parents[2]
    admission = parse_repo_admission((root / "REVIEW.md").read_text(encoding="utf-8"))
    assert admission.skip_events <= SKIPPABLE_EVENTS
    assert admission.notes == ()
