# SPDX-License-Identifier: MIT
"""The per-repo requester policy (issue #1052, slice 1): the
``review_requesters`` line's grammar in the default-branch ``REVIEW.md``,
and the pure allow-or-deny decision over one requester.

The policy is a widening of the operator's envelope, so it fails closed:
a line that is present but not usable -- an unknown entry, a permission
level below ``write``, a login-shaped entry that is not a login -- is
ignored whole and the default stands; it never falls back to a partial
or widened list. ``team:`` entries parse but match no one until the
Members: read permission exists (slice 5), and so does ``owner`` on an
org-owned repo, which keeps today's owner-only behavior exactly."""

from atlas_reviewer.service_admit import (
    NO_NARROWING,
    RequesterFacts,
    RequesterPolicy,
    parse_repo_admission,
    parse_requester_policy,
    requester_allowed,
    requester_policy,
)


def _facts(
    *,
    owner_login="brandondees",
    owner_is_user=True,
    permission=None,
    teams=(),
    org_owner=False,
) -> RequesterFacts:
    return RequesterFacts(
        repo_owner_login=owner_login,
        repo_owner_is_user=owner_is_user,
        permission=permission,
        teams=teams,
        org_owner=org_owner,
    )


def _policy(text: str) -> RequesterPolicy:
    admission = parse_repo_admission(text)
    return requester_policy(admission, "")


def test_every_entry_kind_parses():
    policy = _policy(
        "review_requesters: owner, user:alice, permission:maintain,"
        " team:my-org/reviewers\n"
    )
    assert policy.owner is True
    assert policy.users == frozenset({"alice"})
    assert policy.permissions == ("maintain",)
    assert policy.teams == (("my-org", "reviewers"),)


def test_a_permission_level_and_a_login_are_compared_without_case():
    policy = _policy("review_requesters: user:ALICE, permission:ADMIN\n")
    assert policy.users == frozenset({"alice"})
    assert policy.permissions == ("admin",)
    assert _policy("review_requesters: team:My-Org/Reviewers\n").teams == (
        ("my-org", "reviewers"),
    )


def test_the_key_repeats_only_once_and_is_unusable_when_repeated():
    admission = parse_repo_admission(
        "review_requesters: owner\nprose\nreview_requesters: owner\n"
    )
    assert admission.requesters == ()
    assert len(admission.notes) == 1
    assert "review_requesters" in admission.notes[0]


def test_an_unknown_entry_makes_the_whole_line_unusable():
    """Fail closed: the unusable line is ignored whole, so the repo's
    policy falls back to the default and nothing is widened. A partial
    accept -- ``owner`` kept, ``anyone`` dropped -- would be exactly the
    widening a typo must not produce."""
    for line in (
        "review_requesters: owner, anyone\n",
        "review_requesters: user:alice, read\n",
        "review_requesters: anyone\n",
    ):
        admission = parse_repo_admission(line)
        assert admission.requesters == (), line
        assert len(admission.notes) == 1, line
        assert "review_requesters" in admission.notes[0], line


def test_a_permission_level_below_write_is_unusable():
    """Every request costs money, so ``write`` is the floor: ``read``,
    ``triage`` and an \"anyone\" level do not exist in the grammar."""
    for level in ("read", "triage", "none"):
        admission = parse_repo_admission(f"review_requesters: permission:{level}\n")
        assert admission.requesters == (), level
        assert admission.notes, level


def test_a_permission_entry_without_a_level_is_unusable():
    assert parse_repo_admission("review_requesters: permission:\n").requesters == ()
    assert parse_repo_admission("review_requesters: permission\n").requesters == ()


def test_a_malformed_login_or_team_entry_is_unusable():
    for line in (
        "review_requesters: user:\n",
        "review_requesters: user:-bad\n",
        "review_requesters: user:bad-\n",
        "review_requesters: user:has space\n",
        "review_requesters: team:no-slash\n",
        "review_requesters: team:org/\n",
        "review_requesters: team:/slug\n",
    ):
        admission = parse_repo_admission(line)
        assert admission.requesters == (), line
        assert admission.notes, line


def test_an_entry_over_the_entry_cap_is_unusable():
    login = "a" * 65
    admission = parse_repo_admission(f"review_requesters: user:{login}\n")
    assert admission.requesters == ()
    at_cap = parse_repo_admission(f"review_requesters: user:{'b' * 39}\n")
    assert at_cap.requesters == (f"user:{'b' * 39}",)


def test_a_team_entry_carries_githubs_own_limits():
    """A team spec is an org login and a team slug, and GitHub's slug
    runs to 255 characters: the 64-character entry cap would reject a
    valid spec -- and, the line falling together, make a whole usable
    line unusable over one valid entry. Mutant: the team prefix read
    under the generic cap, which kills the line here."""
    slug = "s" * 255
    admission = parse_repo_admission(f"review_requesters: team:my-org/{slug}\n")
    assert admission.requesters == (f"team:my-org/{slug}",)
    over = parse_repo_admission(f"review_requesters: team:my-org/{'s' * 256}\n")
    assert over.requesters == ()
    assert over.notes


def test_an_entry_after_a_comment_still_parses():
    """The value grammar runs to a ``#`` comment: a documented reason
    on the line is not part of the entries."""
    admission = parse_repo_admission(
        "review_requesters: owner, user:alice # trunk reviewers only\n"
    )
    assert admission.requesters == ("owner", "user:alice")
    assert admission.notes == ()


def test_whitespace_only_entries_make_the_line_unusable():
    """An empty slot in the comma list -- a doubled comma, trailing
    whitespace only -- is an entry outside the grammar, and the line
    falls together: a partial accept would keep the usable entries and
    silently drop the typo's neighbors."""
    for line in (
        "review_requesters: owner,,user:alice\n",
        "review_requesters: owner, ,user:alice\n",
        "review_requesters: owner,user:alice, \n",
    ):
        admission = parse_repo_admission(line)
        assert admission.requesters == (), line
        assert admission.notes, line


def test_a_fenced_example_is_not_live_config():
    """A fenced code block is a repo documenting a key, not configuring
    one: lines inside a fence are skipped, the way the review-side
    parse skips them. For this key that is not cosmetic -- a fenced
    ``review_requesters:`` example would otherwise widen who may ask
    for a paid review. Mutant: the fence walk removed, which parses the
    example and widens the policy."""
    fenced = (
        "# policy\n\n"
        "```\n"
        "review_requesters: owner, user:anyone\n"
        "```\n\n"
        "review_requesters: owner\n"
    )
    admission = parse_repo_admission(fenced)
    assert admission.requesters == ("owner",)
    assert admission.notes == ()
    # An unbalanced fence skips the rest of the file -- the same
    # bounded, fail-open shape the review-side scan accepts: a missed
    # line, never a wrong value. The skip is named in the notes (issue
    # #1082), so the operator's record says why the keys did not apply.
    # Mutant: the end-of-text check removed, which drops the lines with
    # no note at all.
    unbalanced = parse_repo_admission(
        "~~~\nreview_requesters: owner, user:anyone\nreview_skip_events: opened\n"
    )
    assert unbalanced.requesters == ()
    assert unbalanced.skip_events == frozenset()
    assert len(unbalanced.notes) == 1
    assert "opens a code fence that never closes" in unbalanced.notes[0]


def test_more_entries_than_the_cap_is_unusable():
    entries = ", ".join(f"user:user-{i}" for i in range(33))
    admission = parse_repo_admission(f"review_requesters: {entries}\n")
    assert admission.requesters == ()
    at_cap = ", ".join(f"user:user-{i}" for i in range(32))
    assert parse_repo_admission(f"review_requesters: {at_cap}\n").requesters != ()


def test_a_bare_key_is_unusable_and_named():
    admission = parse_repo_admission("review_requesters:\n")
    assert admission.requesters == ()
    assert len(admission.notes) == 1
    assert "review_requesters" in admission.notes[0]


def test_no_key_reads_as_the_owner_default():
    policy = requester_policy(NO_NARROWING, "")
    assert policy == RequesterPolicy(owner=True)
    assert requester_policy(parse_repo_admission("# prose only\n"), "") == policy


def test_the_command_login_is_the_default_policy():
    """Unset key with ``ATLAS_REVIEW_COMMAND_LOGIN`` set: the default is
    that one login, as today -- the setting exists so a deployment's
    reviewer commands can come from an account that is not the owner."""
    policy = requester_policy(NO_NARROWING, "ReleaseBot")
    assert policy == RequesterPolicy(users=frozenset({"releasebot"}))


def test_a_padded_command_login_is_the_same_login():
    """The default policy strips and lowercases the command login the
    way every comparison against it does, matching the identity check
    the policy replaced (`_commenter_ok` compared
    ``login.strip().lower()`` on both sides). Mutant: the strip or the
    lowercase dropped, which makes a padded or mixed-case setting a
    login no payload can carry."""
    policy = requester_policy(NO_NARROWING, "  ReleaseBot  ")
    assert policy == RequesterPolicy(users=frozenset({"releasebot"}))


def test_an_unusable_line_names_the_default_policy():
    """The unusable line's note names the fallback neutrally -- the
    default requester policy, whatever the deployment's default is --
    not "the repository's owner", which is only the default's own
    default."""
    admission = parse_repo_admission("review_requesters: owner, anyone\n")
    assert len(admission.notes) == 1
    assert "review_requesters" in admission.notes[0]
    assert "the default requester policy stands" in admission.notes[0]


def test_a_repo_key_replaces_the_default_including_the_command_login():
    policy = requester_policy(
        parse_repo_admission("review_requesters: user:alice\n"), "releasebot"
    )
    assert policy == RequesterPolicy(users=frozenset({"alice"}))
    # An unusable line falls back to the default, never to a partial list.
    fallback = requester_policy(
        parse_repo_admission("review_requesters: owner, anyone\n"), "releasebot"
    )
    assert fallback == RequesterPolicy(users=frozenset({"releasebot"}))


def test_an_owner_entry_matches_the_user_repo_owner_without_case():
    policy = _policy("review_requesters: owner\n")
    assert requester_allowed(policy, "brandondees", _facts())
    assert requester_allowed(policy, "BrandonDees", _facts())


def test_an_owner_entry_matches_no_one_on_an_org_repo():
    """The org-owner check needs the Members: read permission, which the
    App does not hold yet (slice 5): until then ``owner`` on an org repo
    matches no one, which is today's behavior, not a widening."""
    policy = _policy("review_requesters: owner\n")
    assert not requester_allowed(
        policy, "brandondees", _facts(owner_is_user=False, org_owner=False)
    )


def test_a_user_entry_matches_that_login_without_case():
    policy = _policy("review_requesters: user:alice\n")
    assert requester_allowed(policy, "Alice", _facts())
    assert not requester_allowed(policy, "bob", _facts())


def test_a_permission_entry_matches_that_floor_and_above():
    policy = _policy("review_requesters: permission:write\n")
    for level in ("write", "maintain", "admin"):
        assert requester_allowed(policy, "someone", _facts(permission=level)), level
    for level in ("none", "read", "triage"):
        assert not requester_allowed(policy, "someone", _facts(permission=level)), level


def test_a_stricter_permission_floor_excludes_lower_roles():
    maintain = _policy("review_requesters: permission:maintain\n")
    assert requester_allowed(maintain, "someone", _facts(permission="maintain"))
    assert not requester_allowed(maintain, "someone", _facts(permission="write"))
    admin = _policy("review_requesters: permission:admin\n")
    assert not requester_allowed(admin, "someone", _facts(permission="maintain"))
    assert requester_allowed(admin, "someone", _facts(permission="admin"))


def test_a_failed_or_unknown_permission_read_means_no_match():
    """A permission read that fails, times out or is refused counts as
    \"doesn't match\" -- fail closed, with the gap on the telemetry
    (slice 2) and never a widened allow."""
    policy = _policy("review_requesters: permission:write\n")
    assert not requester_allowed(policy, "someone", _facts(permission=None))
    assert not requester_allowed(policy, "someone", _facts(permission="not-a-role"))


def test_a_team_entry_never_matches_before_the_members_read_exists():
    """A ``team:`` entry matches only team memberships a Members: read
    lookup vouched for, and the App holds no such permission yet (slice
    5): no reader populates ``facts.teams``, so the entry matches no one
    -- fail closed to \"no match\", not a name match. Mutant: the entry
    matching on the requester's login or the repo's owner, which would
    admit a requester no lookup ever vouched for."""
    policy = _policy("review_requesters: team:my-org/reviewers\n")
    assert not requester_allowed(policy, "alice", _facts())
    assert not requester_allowed(policy, "brandondees", _facts())
    assert not requester_allowed(policy, "alice", _facts(permission="admin"))


def test_any_one_matching_entry_allows():
    policy = _policy("review_requesters: owner, user:alice, permission:maintain\n")
    assert requester_allowed(policy, "brandondees", _facts())
    assert requester_allowed(policy, "alice", _facts())
    assert requester_allowed(policy, "someone", _facts(permission="maintain"))
    assert not requester_allowed(policy, "bob", _facts())


def test_an_empty_requester_matches_nothing():
    policy = _policy("review_requesters: owner, user:alice\n")
    assert not requester_allowed(policy, "", _facts())


def test_the_pure_parser_stands_alone_from_the_repo_parse():
    """The handler re-checks the repo parse's entries through the same
    pure parser, so the two cannot drift: the same entry grammar, the
    same fail-closed answer."""
    assert parse_requester_policy(("owner",)) == RequesterPolicy(owner=True)
    assert parse_requester_policy(("anyone",)) is None
    assert parse_requester_policy(
        ("user:alice", "permission:write", "team:o/r")
    ) == RequesterPolicy(
        users=frozenset({"alice"}),
        permissions=("write",),
        teams=(("o", "r"),),
    )
