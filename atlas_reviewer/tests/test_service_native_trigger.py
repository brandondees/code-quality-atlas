# SPDX-License-Identifier: MIT
"""The native trigger (issue #1052, slice 3): a ``review_requested`` or
``assigned`` delivery naming a configured reviewer identity queues the
same review the comment trigger does, through the same requester gate,
the same queue and its dedupe.

The reviewer identities are the operator's ``ATLAS_REVIEW_REQUEST_LOGINS``
-- the decoy login or logins that stand in for the App, which GitHub
itself cannot be asked to review -- plus, per repo, the
``review_request_teams`` entries of the default-branch ``REVIEW.md``,
matched on the payload alone -- the ``requested_team`` slug against
the entry's slug, the repository owner against the entry's org (no
Members: read). The requester is the ``sender`` -- who clicked
Request or Assign -- and it passes the same requester policy the comment
trigger checks. Every lookup is faked: the tests carry no GitHub call."""

import dataclasses
import hashlib
import hmac
import json
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer.budget import DailySpend, no_installation_cap
from atlas_reviewer.ports import TransportTimeoutError
from atlas_reviewer.service import (
    NO_ADMISSION_DEPS,
    CommentHead,
    ServiceConfig,
    ServiceError,
    config_from_env,
    handle_delivery,
    retryable,
)
from atlas_reviewer.service_admit import (
    ASSIGNED_ACTION,
    REVIEW_REQUESTED_ACTION,
    admit,
)
from atlas_reviewer.service_queue import Board, JobState

SECRET = "webhook-secret-value"
SHA_B = "b" * 40
SHA_C = "c" * 40
REPO = "brandondees/code-quality-atlas"
ORG_REPO = "my-org/project"
DECOY = "code-quality-atlas"
APP_SLUG = "code-quality-atlas"
BOT = "code-quality-atlas[bot]"
POLICY_MD = "review_requesters: owner, permission:write, user:alice\n"
PROSE_MD = "# Review guide\n\nNo policy lines here.\n"


def _pr_body(
    *,
    action=REVIEW_REQUESTED_ACTION,
    reviewer=DECOY,
    team=None,
    assignee=None,
    sender="brandondees",
    base_ref="main",
    state="open",
    draft=False,
    sha=SHA_B,
    repo=REPO,
    owner_login="brandondees",
    owner_type="User",
    include_owner=True,
    updated_at="2026-12-02T20:00:00Z",
) -> bytes:
    pull = {
        "number": 7,
        "state": state,
        "draft": draft,
        "head": {"sha": sha},
        "base": {"ref": base_ref, "repo": {"full_name": repo}},
        "updated_at": updated_at,
    }
    payload = {
        "action": action,
        "pull_request": pull,
        "repository": {
            "full_name": repo,
            "default_branch": "main",
        },
        "sender": {"login": sender},
        "installation": {"id": 42},
    }
    if include_owner:
        payload["repository"]["owner"] = {"login": owner_login, "type": owner_type}
    if reviewer is not None:
        payload["requested_reviewer"] = {"login": reviewer}
    if team is not None:
        payload["requested_team"] = team
    if assignee is not None:
        payload["assignee"] = {"login": assignee}
    return json.dumps(payload).encode()


def _headers(body: bytes) -> dict[str, str]:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-GitHub-Event": "pull_request",
        "X-Hub-Signature-256": f"sha256={digest}",
    }


def _config(tmp_path: Path, **overrides) -> ServiceConfig:
    defaults = {
        "secret": SECRET,
        "allowlist": frozenset({REPO}),
        "state_dir": tmp_path,
        "host": "127.0.0.1",
        "port": 0,
        "app_slug": APP_SLUG,
        "request_logins": frozenset({DECOY}),
    }
    defaults.update(overrides)
    return ServiceConfig(**defaults)


def _reader(review_md: str | None = None, *, seen: list | None = None):
    def read(repo: str, branch: str) -> bytes | None:
        if seen is not None:
            seen.append((repo, branch))
        return None if review_md is None else review_md.encode()

    return read


def _permissions(answer="write", *, seen: list | None = None):
    def read(repo: str, login: str) -> str:
        if seen is not None:
            seen.append((repo, login))
        return answer

    return read


def _head_reader(state="open", draft=False, *, sha=SHA_B, seen: list | None = None):
    def read(repo: str, number: int) -> CommentHead:
        if seen is not None:
            seen.append((repo, number))
        return CommentHead(sha, state, draft)

    return read


def _deliver(
    config,
    board,
    body,
    *,
    head_reader=None,
    admission_reader=None,
    permission_reader=None,
    telemetry=None,
    spend=None,
):
    return handle_delivery(
        "POST",
        "/webhook",
        _headers(body),
        body,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            comment_head_reader=head_reader,
            admission_reader=admission_reader,
            permission_reader=permission_reader,
            telemetry=telemetry,
            spend=spend,
        ),
    )


def test_a_request_for_a_configured_login_queues_the_payloads_head(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    head_seen: list = []
    result = _deliver(
        config,
        board,
        _pr_body(sender="maintainer-1"),
        head_reader=_head_reader(sha=SHA_C, seen=head_seen),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.body == b"queued\n"
    # The queued head is the payload's own; the re-read answers for the
    # state and the draft flag, not for the head.
    assert board.states() == ((SHA_B, JobState.QUEUED),)
    assert head_seen == [(REPO, 7)]


def test_a_request_for_an_unconfigured_login_is_ignored_with_no_reads(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    admission_seen: list = []
    result = _deliver(
        config,
        board,
        _pr_body(reviewer="someone-else"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD, seen=admission_seen),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:reviewer"
    assert board.states() == ()
    assert admission_seen == []


def test_an_unset_request_logins_leaves_the_native_trigger_off(tmp_path):
    """No configured identity, no native trigger: a ``review_requested``
    naming any login is ignored with no read and no queue entry, and the
    comment trigger still works."""
    config = _config(tmp_path, request_logins=frozenset())
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _pr_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:reviewer"
    assert board.states() == ()


def test_an_assignment_of_a_configured_login_queues(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _pr_body(action=ASSIGNED_ACTION, reviewer=None, assignee=DECOY)
    result = _deliver(
        config,
        board,
        body,
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.body == b"queued\n"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_an_assignment_of_an_unconfigured_login_is_ignored(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _pr_body(action=ASSIGNED_ACTION, reviewer=None, assignee="someone-else")
    result = _deliver(
        config,
        board,
        body,
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:reviewer"
    assert board.states() == ()


def test_the_sender_passes_the_same_requester_policy(tmp_path):
    """The requester on the native trigger is the sender -- who clicked
    Request or Assign -- and it goes through the one gate the comment
    trigger goes through: the per-repo policy, the permission lookup
    when the policy names one, and the same fixed denial."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    denied = _deliver(
        config,
        board,
        _pr_body(sender="random-contributor"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("triage"),
    )
    assert denied.detail == "ignored:commenter"
    assert board.states() == ()
    admitted = _deliver(
        config,
        board,
        _pr_body(sender="maintainer-1", sha=SHA_C),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("maintain"),
    )
    assert admitted.body == b"queued\n"
    assert board.states() == ((SHA_C, JobState.QUEUED),)


def test_the_state_re_read_refuses_a_pull_request_that_closed_or_turned_draft(
    tmp_path,
):
    """The re-read's answer, not the payload's, is the authority, the
    same fail-closed checks the comment path runs (#954 round-1): a
    request on a pull request that closed or turned draft between the
    request and the read queues nothing."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    closed = _deliver(
        config,
        board,
        _pr_body(),
        head_reader=_head_reader(state="closed"),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert closed.detail == "ignored:state"
    drafted = _deliver(
        config,
        board,
        _pr_body(sha=SHA_C),
        head_reader=_head_reader(draft=True),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert drafted.detail == "ignored:draft"
    absent = _deliver(
        config,
        board,
        _pr_body(sha=SHA_C),
        head_reader=_head_reader(state=None),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert absent.detail == "ignored:state"
    assert board.states() == ()


def test_a_request_dedupes_with_the_comment_trigger_on_the_same_head(tmp_path):
    """One review per head, however it was asked for: a comment and a
    request on the same head produce one queue entry, and a second
    request on a queued head is a duplicate."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    head = _head_reader()
    comment = json.dumps(
        {
            "action": "created",
            "repository": {
                "full_name": REPO,
                "default_branch": "main",
                "owner": {"login": "brandondees", "type": "User"},
            },
            "issue": {
                "number": 7,
                "state": "open",
                "draft": False,
                "pull_request": {"html_url": "x"},
            },
            "comment": {
                "body": "/atlas review",
                "created_at": "2026-12-02T20:00:00Z",
                "user": {"login": "brandondees"},
            },
            "installation": {"id": 42},
        }
    ).encode()
    comment_headers = {
        "X-GitHub-Event": "issue_comment",
        "X-Hub-Signature-256": "sha256="
        + hmac.new(SECRET.encode(), comment, hashlib.sha256).hexdigest(),
    }
    first = handle_delivery(
        "POST",
        "/webhook",
        comment_headers,
        comment,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            comment_head_reader=head,
            admission_reader=_reader(POLICY_MD),
            permission_reader=_permissions(),
        ),
    )
    assert first.body == b"queued\n"
    second = _deliver(
        config,
        board,
        _pr_body(),
        head_reader=head,
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert second.body == b"duplicate\n"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_a_codeowners_auto_request_from_the_author_queues_when_the_author_passes(
    tmp_path,
):
    """A CODEOWNERS auto-request fires ``review_requested`` at PR open
    with the PR's author as the sender: admitted only when the author
    passes the policy, exactly like any other sender."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    admitted = _deliver(
        config,
        board,
        _pr_body(sender="maintainer-1", action=REVIEW_REQUESTED_ACTION, reviewer=DECOY),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("maintain"),
    )
    assert admitted.body == b"queued\n"
    denied = _deliver(
        config,
        board,
        _pr_body(sender="drive-by", sha=SHA_C),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("none"),
    )
    assert denied.detail == "ignored:commenter"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_the_guard_drops_a_delivery_from_the_bot_or_a_configured_login(tmp_path):
    """The self-loop guard covers the native trigger's sender too: the
    App's own bot login and every configured decoy login are dropped
    before any policy check, even when the policy names them. The
    cleanup's own ``review_request_removed`` delivery is already ignored
    by action; its sender is the bot, covered twice."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    bot = _deliver(
        config,
        board,
        _pr_body(sender=BOT),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert bot.detail == "ignored:self"
    decoy = _deliver(
        config,
        board,
        _pr_body(sender=DECOY, sha=SHA_C),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert decoy.detail == "ignored:self"
    assert board.states() == ()


def test_review_skip_events_do_not_apply_to_an_explicit_request(tmp_path):
    """An explicit request is the request itself (the same reasoning as
    D105): a repo that skips every event-driven review still gets the
    review someone asked it for. The base-branch narrowing does apply --
    the repo may still say which branches it reviews."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    skip_all = (
        "review_skip_events: opened, synchronize, ready_for_review, edited\n"
        "review_base_exclude: draft/*\n"
    )
    result = _deliver(
        config,
        board,
        _pr_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(skip_all),
        permission_reader=_permissions(),
    )
    assert result.body == b"queued\n"
    excluded = _deliver(
        config,
        board,
        _pr_body(base_ref="draft/scratch", sha=SHA_C),
        head_reader=_head_reader(),
        admission_reader=_reader(skip_all),
        permission_reader=_permissions(),
    )
    assert excluded.detail == "ignored:repo-base-branch"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_review_request_actions_narrows_which_actions_apply(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    review_only = _reader("review_request_actions: review_requested\n")
    assigned = _deliver(
        config,
        board,
        _pr_body(action=ASSIGNED_ACTION, reviewer=None, assignee=DECOY),
        head_reader=_head_reader(),
        admission_reader=review_only,
        permission_reader=_permissions(),
    )
    assert assigned.detail == "ignored:action"
    requested = _deliver(
        config,
        board,
        _pr_body(sha=SHA_C, updated_at="2026-12-02T20:01:00Z"),
        head_reader=_head_reader(),
        admission_reader=review_only,
        permission_reader=_permissions(),
    )
    assert requested.body == b"queued\n"
    # An unusable line falls back to the default: both actions apply.
    unusable = _reader("review_request_actions: closed\n")
    fallback = _deliver(
        config,
        board,
        _pr_body(
            action=ASSIGNED_ACTION,
            reviewer=None,
            assignee=DECOY,
            sha="d" * 40,
            updated_at="2026-12-02T20:02:00Z",
        ),
        head_reader=_head_reader(),
        admission_reader=unusable,
        permission_reader=_permissions(),
    )
    assert fallback.body == b"queued\n"


def test_a_configured_team_request_matches_its_own_org(tmp_path):
    """A repo's ``review_request_teams`` entry matches the payload's
    ``requested_team`` -- no Members: read, no membership lookup -- and
    the match is on the payload team's slug *and* its org: the
    repository's owner is the only org a team request can come from, so
    a same-slug team under another org matches nothing."""
    config = _config(tmp_path, allowlist=frozenset({ORG_REPO, "otherorg/project"}))
    board = Board(tmp_path / "queue.json")
    teams_md = "review_request_teams: my-org/atlas-review\n"
    team = {"slug": "atlas-review", "name": "Atlas Review"}
    result = _deliver(
        config,
        board,
        _pr_body(
            reviewer=None,
            team=team,
            sender="maintainer-1",
            repo=ORG_REPO,
            owner_login="my-org",
            owner_type="Organization",
        ),
        head_reader=_head_reader(),
        admission_reader=_reader(teams_md + POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.body == b"queued\n"
    other = _deliver(
        config,
        board,
        _pr_body(
            reviewer=None,
            team={"slug": "some-other-team"},
            sha=SHA_C,
            repo=ORG_REPO,
            owner_login="my-org",
            owner_type="Organization",
        ),
        head_reader=_head_reader(),
        admission_reader=_reader(teams_md + POLICY_MD),
        permission_reader=_permissions(),
    )
    assert other.detail == "ignored:reviewer"
    cross = _deliver(
        config,
        board,
        _pr_body(
            reviewer=None,
            team={"slug": "atlas-review"},
            sha="d" * 40,
            repo="otherorg/project",
            owner_login="otherorg",
            owner_type="Organization",
        ),
        head_reader=_head_reader(),
        admission_reader=_reader(teams_md + POLICY_MD),
        permission_reader=_permissions(),
    )
    assert cross.detail == "ignored:reviewer"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_a_spend_refusal_costs_no_read(tmp_path):
    config = _config(tmp_path)
    spend = DailySpend(tmp_path, Decimal(10), cap_for=no_installation_cap)
    spend.record(REPO, Decimal(100), 4)
    board = Board(tmp_path / "queue.json")
    admission_seen: list = []
    result = _deliver(
        config,
        board,
        _pr_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD, seen=admission_seen),
        permission_reader=_permissions(),
        spend=spend,
    )
    assert result.detail.startswith("ignored:")
    assert admission_seen == []
    assert board.states() == ()


def test_the_request_identity_survives_to_the_admitted_decision():
    """The admitted decision carries the requester and the identity a
    later cleanup will remove -- the requested reviewer for a request,
    nothing for an assignment, whose removal needs an issues: write mint
    the posting token does not make."""
    payload = json.loads(_pr_body())
    decision = admit(
        payload,
        frozenset({REPO}),
        request_logins=frozenset({DECOY}),
        blocked_logins=frozenset({BOT}),
    )
    assert decision.requester == "brandondees"
    assert decision.cleanup == DECOY
    assigned = json.loads(
        _pr_body(action=ASSIGNED_ACTION, reviewer=None, assignee=DECOY)
    )
    decision = admit(
        assigned,
        frozenset({REPO}),
        request_logins=frozenset({DECOY}),
        blocked_logins=frozenset(),
    )
    assert decision.requester == "brandondees"
    assert decision.cleanup == ""
    team_decision = admit(
        json.loads(
            _pr_body(
                reviewer=None,
                team={"slug": "atlas-review"},
                repo=ORG_REPO,
                owner_login="my-org",
                owner_type="Organization",
            )
        ),
        frozenset({ORG_REPO}),
        request_logins=frozenset(),
        request_teams=(("my-org", "atlas-review"),),
        blocked_logins=frozenset(),
    )
    assert team_decision.requester == "brandondees"
    assert team_decision.cleanup == "team:my-org/atlas-review"


def test_a_team_request_whose_policy_cannot_be_read_is_tried_again(tmp_path):
    """#1383: only the repository's file says which teams may be asked for,
    so a read that timed out left the request without its answer."""

    def timed_out(repo: str, branch: str) -> bytes | None:
        raise TransportTimeoutError("timed out")

    board = Board(tmp_path / "queue.json")
    result = _deliver(
        _config(tmp_path, allowlist=frozenset({ORG_REPO})),
        board,
        _pr_body(
            reviewer=None,
            team={"slug": "atlas-review", "name": "Atlas Review"},
            sender="maintainer-1",
            repo=ORG_REPO,
            owner_login="my-org",
            owner_type="Organization",
        ),
        head_reader=_head_reader(),
        admission_reader=timed_out,
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:admission-read"
    assert retryable(result)
    assert board.states() == ()


def test_a_team_request_from_another_org_matches_nothing():
    """A configured team belongs to one org, and the payload's own
    repository names the org a team request can come from: a same-slug
    team under another org matches nothing, so the cleanup can never
    name an org the repo's config did not. Mutant: the match on the
    slug alone, which admits ``otherorg``'s team request under
    ``my-org``'s entry and removes a reviewer the config never named."""
    payload = json.loads(
        _pr_body(
            reviewer=None,
            team={"slug": "atlas-review"},
            repo="otherorg/project",
            owner_login="otherorg",
            owner_type="Organization",
        )
    )
    decision = admit(
        payload,
        frozenset({"otherorg/project"}),
        request_logins=frozenset(),
        request_teams=(("my-org", "atlas-review"),),
        blocked_logins=frozenset(),
    )
    assert decision.reason == "reviewer"


def test_a_team_request_on_a_repo_with_no_owner_matches_nothing():
    """The org comparison needs the payload's repository owner; a shape
    that omits it cannot prove the team belongs to the repo's org, and
    the match fails closed."""
    payload = json.loads(
        _pr_body(reviewer=None, team={"slug": "atlas-review"}, include_owner=False)
    )
    decision = admit(
        payload,
        frozenset({REPO}),
        request_logins=frozenset(),
        request_teams=(("my-org", "atlas-review"),),
        blocked_logins=frozenset(),
    )
    assert decision.reason == "reviewer"


def test_an_ordinary_action_carries_no_requester_and_no_cleanup():
    payload = json.loads(_pr_body(action="opened", reviewer=None))
    decision = admit(
        payload,
        frozenset({REPO}),
        request_logins=frozenset({DECOY}),
        blocked_logins=frozenset(),
    )
    assert decision.requester == ""
    assert decision.cleanup == ""


def test_the_native_actions_stay_ignored_without_configuration():
    """With no configured logins and no configured teams, both native
    actions are ignored by identity -- the default deployment's native
    trigger is off, and its ordinary events behave exactly as before."""
    payload = json.loads(_pr_body())
    decision = admit(payload, frozenset({REPO}), blocked_logins=frozenset())
    assert decision.reason == "reviewer"


def test_a_payload_carrying_a_reviewer_and_a_team_admits_on_either():
    """A delivery can name both identities: an unconfigured requested
    reviewer does not end the identity check before the configured team
    gets its look. Mutant: the reviewer branch returning early, which
    drops a team request whose payload also names a user."""
    payload = json.loads(
        _pr_body(
            reviewer="someone-else",
            team={"slug": "atlas-review"},
            repo=ORG_REPO,
            owner_login="my-org",
            owner_type="Organization",
        )
    )
    decision = admit(
        payload,
        frozenset({ORG_REPO}),
        request_logins=frozenset({DECOY}),
        request_teams=(("my-org", "atlas-review"),),
        blocked_logins=frozenset(),
    )
    assert decision.cleanup == "team:my-org/atlas-review"


def test_a_mixed_case_setting_matches_a_mixed_case_payload_login(
    tmp_path,
):
    """GitHub logins are case-insensitive, and the configured identities
    are lowercased where every other login path lowercases them -- at
    the env parse. Mutant: the operator's casing kept, so a mixed-case
    entry never matches its own login. Mutant: the payload's casing
    kept, which breaks on the same comparison from the other side."""
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEW_REQUEST_LOGINS": "Atlas-Review-Bot",
    }
    assert config_from_env(env).request_logins == frozenset({"atlas-review-bot"})
    config = config_from_env(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_REVIEW_REPOS": REPO,
            "ATLAS_REVIEW_REQUEST_LOGINS": "Atlas-Review-Bot",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        }
    )
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _pr_body(reviewer="ATLAS-Review-Bot", sender="maintainer-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("write"),
    )
    assert result.body == b"queued\n"


def test_config_from_env_reads_and_validates_the_request_logins():
    """The configured identities are lowercased at the parse, the way
    the trigger identity is: the comparisons downstream are
    case-insensitive, so the setting's casing is not behavior."""
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEW_REQUEST_LOGINS": " code-quality-atlas , ReleaseBot ",
    }
    assert config_from_env(env).request_logins == frozenset(
        {"code-quality-atlas", "releasebot"}
    )
    with pytest.raises(ServiceError):
        config_from_env(
            {
                "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
                "ATLAS_SERVICE_PROVIDER": "offline",
                "ATLAS_REVIEW_REQUEST_LOGINS": "has space",
            }
        )
