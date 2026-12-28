# SPDX-License-Identifier: MIT
"""The existing-comments dedupe and the stale-thread report, against the
recorded response shapes the two reads serve."""

import pytest

from atlas_reviewer import threads
from atlas_reviewer.inline import InlinePosition, Side
from atlas_reviewer.lens_contract import Severity
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.service_post import inline_body
from atlas_reviewer.service_run import ParsedFinding
from atlas_reviewer.threads import (
    Coverage,
    ExistingComment,
    finding_marker,
    parse_comments,
    parse_threads,
    stale_threads,
    threads_page,
)

BOT = "code-quality-atlas[bot]"
CLAIM = "the sum rounds before it accumulates"


def as_is(text: str) -> str:
    return text


def posted(finding: str = CLAIM, **fields: str) -> str:
    """The body the poster writes for a finding, from the poster itself."""
    return inline_body(
        ParsedFinding("L1-F0", Severity.MINOR, "calc.py:2", finding, **fields), as_is
    )


def covering(position, prior, bot_login, claim):
    return threads.covering(position, prior, bot_login, claim, as_is)


def comment(**overrides: object) -> dict[str, object]:
    """One review comment as the REST list serves it: the bot's own, on
    calc.py's RIGHT line 2."""
    shape: dict[str, object] = {
        "id": 11,
        "user": {"login": BOT, "type": "Bot"},
        "path": "calc.py",
        "side": "RIGHT",
        "line": 2,
        "start_line": None,
        "in_reply_to_id": None,
        "body": posted(fix="sum first, round last"),
    }
    shape.update(overrides)
    return shape


POSITION = InlinePosition("calc.py", Side.RIGHT, 1, 3)


def test_a_comment_parses_to_its_range_and_author():
    parsed = parse_comments([comment()])
    assert parsed == (
        ExistingComment(11, BOT, True, "calc.py", "RIGHT", 2, 2, None, parsed[0].body),
    )
    assert "the sum rounds before it accumulates" in parsed[0].body


def test_a_multiline_comment_parses_its_span():
    parsed = parse_comments([comment(line=4, start_line=2)])
    assert parsed[0].start == 2 and parsed[0].end == 4


def test_a_reply_carries_its_parent():
    parsed = parse_comments([comment(id=12, in_reply_to_id=11)])
    assert parsed[0].reply_to == 11


def test_a_file_level_comment_has_no_range_to_overlap():
    assert parse_comments([comment(line=None)]) == ()


def test_an_unreadable_entry_is_left_out():
    assert parse_comments([None, "text", {}, comment(id=None)]) == ()


def test_a_comment_with_no_readable_author_is_left_out():
    assert parse_comments([comment(user=None), comment(user={})]) == ()


def test_an_unknown_side_is_left_out():
    assert parse_comments([comment(side="left")]) == ()


def test_the_bots_own_overlapping_comment_covers_the_position():
    prior = parse_comments([comment(line=2, start_line=2)])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates")
        is prior[0]
    )


def test_touching_ranges_overlap_and_adjacent_ones_do_not():
    prior = parse_comments([comment(line=4, start_line=4)])
    assert (
        covering(
            InlinePosition("calc.py", Side.RIGHT, 3, 4),
            prior,
            BOT,
            "the sum rounds before it accumulates",
        )
        is not None
    )
    assert (
        covering(
            InlinePosition("calc.py", Side.RIGHT, 5, 9),
            prior,
            BOT,
            "the sum rounds before it accumulates",
        )
        is None
    )


def test_a_comment_on_the_other_side_never_covers():
    prior = parse_comments([comment(side="LEFT")])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def test_a_comment_on_another_file_never_covers():
    prior = parse_comments([comment(path="other.py")])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def test_a_human_comment_never_covers():
    prior = parse_comments([comment(user={"login": "brandondees", "type": "User"})])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def test_another_bots_comment_never_covers():
    prior = parse_comments([comment(user={"login": "coderabbit[bot]", "type": "Bot"})])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def test_a_bot_reply_continues_to_cover_the_thread():
    prior = parse_comments(
        [
            comment(id=11, user={"login": "brandondees", "type": "User"}),
            comment(id=12, in_reply_to_id=11),
        ]
    )
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates")
        is prior[1]
    )


def page(**overrides: object) -> dict[str, object]:
    """One GraphQL page's node, as the schema's PullRequestReviewThread
    serves it: the bot's own, outdated, one comment, no replies."""
    node: dict[str, object] = {
        "id": "PRRT_1",
        "isOutdated": True,
        "isResolved": False,
        "path": "calc.py",
        "line": 2,
        "startLine": None,
        "comments": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [{"author": {"login": BOT, "__typename": "Bot"}}],
        },
    }
    node.update(overrides)
    return {"nodes": [node]}


def test_a_thread_parses_its_flags_and_comments():
    parsed = parse_threads(page())
    assert parsed[0].id == "PRRT_1"
    assert parsed[0].outdated is True
    assert parsed[0].resolved is False
    assert parsed[0].path == "calc.py"
    assert parsed[0].start is None and parsed[0].end == 2
    assert parsed[0].comments[0].bot is True


def test_a_multiline_thread_parses_its_span():
    parsed = parse_threads(page(line=6, startLine=4))
    assert parsed[0].start == 4 and parsed[0].end == 6


def test_an_unreadable_thread_node_is_left_out():
    assert parse_threads({"nodes": [None, {}, {"id": "PRRT_2"}]}) == ()


def test_a_thread_with_no_comments_array_is_left_out():
    node = page()
    del node["nodes"][0]["comments"]  # type: ignore[index]
    assert parse_threads(node) == ()


def test_an_outdated_own_thread_with_no_human_reply_is_reported():
    report = stale_threads(parse_threads(page()), BOT, ())
    assert len(report) == 1
    assert "`calc.py:2`" in report[0]
    assert "PRRT_1" in report[0]


def test_a_resolved_thread_is_not_reported():
    assert stale_threads(parse_threads(page(isResolved=True)), BOT, ()) == ()


def test_a_current_thread_is_not_reported():
    assert stale_threads(parse_threads(page(isOutdated=False)), BOT, ()) == ()


def test_another_bots_thread_is_not_reported():
    threads = parse_threads(
        page(
            comments={
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {"author": {"login": "coderabbit[bot]", "__typename": "Bot"}}
                ],
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_a_human_reply_keeps_the_thread_off_the_report():
    threads = parse_threads(
        page(
            comments={
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {"author": {"login": BOT, "__typename": "Bot"}},
                    {"author": {"login": "brandondees", "__typename": "User"}},
                ],
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_an_unattributed_reply_keeps_the_thread_off_the_report():
    threads = parse_threads(
        page(
            comments={
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {"author": {"login": BOT, "__typename": "Bot"}},
                    {"author": None},
                ],
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_a_finding_still_covering_the_thread_keeps_it_off_the_report():
    covered = (Coverage("calc.py", 2, 2),)
    assert stale_threads(parse_threads(page()), BOT, covered) == ()
    other = (Coverage("calc.py", 9, 9),)
    assert stale_threads(parse_threads(page()), BOT, other) != ()


def test_a_thread_on_another_file_is_not_covered_by_this_findings():
    threads = parse_threads(page(path="other.py"))
    covered = (Coverage("calc.py", 1, 9),)
    assert stale_threads(threads, BOT, covered) != ()


def test_a_graphql_response_parses_to_its_page_and_cursor():
    threads, cursor = threads_page(
        {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": page()["nodes"],
                        }
                    }
                }
            }
        }
    )
    assert len(threads) == 1 and cursor is None


def test_a_paged_response_names_its_cursor():
    _threads, cursor = threads_page(
        {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "pageInfo": {"hasNextPage": True, "endCursor": "CURSOR"},
                            "nodes": [],
                        }
                    }
                }
            }
        }
    )
    assert cursor == "CURSOR"


def test_a_response_with_errors_is_a_boundary_not_an_empty_list():
    try:
        threads_page({"errors": [{"message": "FORBIDDEN"}], "data": None})
    except BoundaryError:
        pass
    else:  # pragma: no cover
        raise AssertionError("an error response parsed as a page")


def test_a_response_without_a_page_is_a_boundary():
    try:
        threads_page({"data": {"repository": {"pullRequest": {}}}})
    except BoundaryError:
        pass
    else:  # pragma: no cover
        raise AssertionError("a pageless response parsed as a page")


# ------------------------------------- the CodeRabbit round's conditions


def test_a_person_wearing_the_bots_login_never_covers():
    """The identity gate is both halves: the login must match AND GitHub
    must type the author a Bot -- a person whose login string is the
    bot's is still a person, and never suppresses."""
    prior = parse_comments([comment(user={"login": BOT, "type": "User"})])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def test_a_thread_with_an_incomplete_comment_page_is_not_reported():
    """`comments(first: 100)` returns the first hundred; a human reply
    past that is exactly the silence the report must not claim, so a
    thread whose page says more is behind it stays off the report."""
    threads = parse_threads(
        page(
            comments={
                "pageInfo": {"hasNextPage": True},
                "nodes": [{"author": {"login": BOT, "__typename": "Bot"}}],
            }
        )
    )
    assert threads[0].comments_incomplete is True
    assert stale_threads(threads, BOT, ()) == ()


def test_a_thread_page_that_does_not_say_it_is_complete_is_not_reported():
    """A comment page that carries no completeness flag cannot prove
    there is no reply behind it; the fail-safe direction is silence."""
    threads = parse_threads(
        page(comments={"nodes": [{"author": {"login": BOT, "__typename": "Bot"}}]})
    )
    assert threads[0].comments_incomplete is True
    assert stale_threads(threads, BOT, ()) == ()


def test_a_thread_without_a_line_stays_quiet_when_its_file_is_still_discussed():
    """GitHub does not name a line for a thread the change has moved off
    the diff; the report cannot place it, so a finding anywhere on its
    file keeps it quiet -- the report does not call what it cannot place
    uncovered."""
    threads = parse_threads(page(line=None))
    assert threads[0].end is None
    covered = (Coverage("calc.py", 40, 60),)
    assert stale_threads(threads, BOT, covered) == ()
    elsewhere = (Coverage("other.py", 1, 2),)
    report = stale_threads(threads, BOT, elsewhere)
    assert len(report) == 1
    assert "`calc.py`" in report[0] and "calc.py:" not in report[0]


def test_a_whole_file_finding_covers_its_file():
    """A whole-file finding names no span; its coverage is the file, and
    a thread on that file stays quiet under it."""
    threads = parse_threads(page())
    covered = (Coverage("calc.py", None, None),)
    assert stale_threads(threads, BOT, covered) == ()


# ------------------------------------- the routine review's conditions


def test_a_bare_slug_bot_root_is_the_bots_own():
    """The GraphQL `Bot` author's login spelling is not settled by the
    schema's own docstring, so the identity comparison normalizes both
    sides: a root the REST shape would spell `code-quality-atlas[bot]`
    and one it would spell `code-quality-atlas` are the same App, and
    either one's thread is the report's to name."""
    threads = parse_threads(
        page(
            comments={
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {
                        "author": {
                            "login": "code-quality-atlas",
                            "__typename": "Bot",
                        }
                    }
                ],
            }
        )
    )
    report = stale_threads(threads, BOT, ())
    assert len(report) == 1 and "PRRT_1" in report[0]


def test_a_null_repository_is_a_boundary_not_a_crash():
    """A GraphQL response whose `repository` is null says nothing; the
    parse raises the boundary the docstring promises, never an
    AttributeError."""
    try:
        threads_page({"data": {"repository": None}})
    except BoundaryError:
        pass
    else:  # pragma: no cover
        raise AssertionError("a null repository parsed as a page")


def test_a_different_finding_on_the_same_lines_is_not_a_repeat():
    """The repeat is the finding's own claim on the same lines: a
    different finding -- a regression -- on the span the earlier comment
    holds posts, it does not read as already raised."""
    prior = parse_comments([comment()])
    elsewhere = InlinePosition("calc.py", Side.RIGHT, 1, 3)
    assert covering(elsewhere, prior, BOT, "a regression, newly minted") is None
    assert (
        covering(elsewhere, prior, BOT, "the sum rounds before it accumulates")
        is not None
    )


def test_a_comment_with_no_readable_claim_never_suppresses():
    """A prior comment the claim check cannot read -- an older shape's
    body, or no body at all -- never suppresses: re-posting a repeat is
    the safe direction; silencing a new defect is not."""
    prior = parse_comments([comment(body=""), comment(body="no spans in here")])
    assert (
        covering(POSITION, prior, BOT, "the sum rounds before it accumulates") is None
    )


def unkeyed(body: str) -> str:
    """A body as the poster wrote it before it ended comments with a key."""
    text, _, key = body.rpartition("\n\n")
    assert key.startswith("<!-- atlas-finding: ")
    return text


HARD_CLAIMS = (
    CLAIM,
    "`compute` returns None when `a` is empty",
    "a_b < c * d and [x](y) stay as written",
    "one ` unmatched backtick",
    "word",
    "a lone surrogate \ud800 in the reply",
    "x" * 700,
)


@pytest.mark.parametrize("claim", HARD_CLAIMS)
@pytest.mark.parametrize("fields", [{}, {"fix": "do it"}, {"also_cited_at": "b.py:3"}])
def test_a_posted_comment_covers_its_own_finding(claim, fields):
    """The reader knows the writer's own body, with the key and without it."""
    body = posted(claim, **fields)
    for shown in (body, body.replace("\n", "\r\n"), unkeyed(body)):
        prior = parse_comments([comment(body=shown)])
        assert covering(POSITION, prior, BOT, claim) is prior[0]
        assert covering(POSITION, prior, BOT, "again " + claim) is None
        assert covering(POSITION, prior, BOT, "None") is None
        assert covering(POSITION, prior, BOT, "compute") is None


def test_a_longer_finding_never_reads_as_the_one_it_starts_with():
    for body in (posted(CLAIM + " twice"), unkeyed(posted(CLAIM + " twice"))):
        assert (
            covering(POSITION, parse_comments([comment(body=body)]), BOT, CLAIM) is None
        )


def test_the_key_decides_when_a_comment_has_one():
    """A key that names another finding outranks matching text, and a key
    anywhere but on the last line is only text."""
    other = posted("another finding").rpartition("\n")[2]
    wrong = parse_comments([comment(body=f"{unkeyed(posted())}\n\n{other}")])
    assert covering(POSITION, wrong, BOT, CLAIM) is None
    quoted = parse_comments([comment(body=f"{posted()}\n\nmore text")])
    assert covering(POSITION, quoted, BOT, "another finding") is None


def test_a_comment_from_before_rendered_markdown_still_covers():
    """The JSON-span body posted before D1207."""
    body = f'**L1-F0** (minor): `"{CLAIM}"` Fix: `"sum first, round last"`'
    prior = parse_comments([comment(body=body)])
    assert covering(POSITION, prior, BOT, CLAIM) is prior[0]


def test_the_key_holds_no_text_the_scrub_removes():
    def scrub(text: str) -> str:
        return text.replace("hunter2", "[redacted]")

    shown = ParsedFinding("L1-F0", None, "calc.py:2", "logs hunter2")
    body = inline_body(shown, scrub)
    assert body.endswith(finding_marker("logs [redacted]", as_is))
    prior = parse_comments([comment(body=body)])
    assert threads.covering(POSITION, prior, BOT, "logs hunter2", scrub) is prior[0]


def test_the_bot_login_spelling_is_normalized_on_both_sides():
    """The identity comparison inside `covering` normalizes both sides,
    and only a test where the two spellings differ can tell that apart
    from plain equality: a prior comment whose login is the bare slug
    covers when the configured login carries the `[bot]` suffix, and the
    reverse pair covers too."""
    bare = parse_comments(
        [comment(user={"login": "code-quality-atlas", "type": "Bot"})]
    )
    assert (
        covering(POSITION, bare, BOT, "the sum rounds before it accumulates")
        is not None
    )
    suffixed = parse_comments([comment()])
    assert (
        covering(
            POSITION,
            suffixed,
            "code-quality-atlas",
            "the sum rounds before it accumulates",
        )
        is not None
    )


def test_an_empty_claim_never_suppresses():
    """A finding whose claim is empty -- the parse read nothing off its
    line, or the line carried none -- never suppresses, even against a
    prior comment whose body also reads as no claim: two unreadable
    claims are not the same claim, and the empty claim's failure
    direction is the safe one, a re-post."""
    prior = parse_comments([comment(body="no spans in here")])
    assert covering(POSITION, prior, BOT, "") is None
    assert covering(POSITION, prior, BOT, "   ") is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (None, "GitHub GraphQL returned non-JSON"),
        ({"errors": ["x"]}, "GitHub GraphQL returned errors"),
        ({}, "GitHub GraphQL response has no data object"),
        ({"data": {}}, "GitHub GraphQL response has no repository"),
        ({"data": {"repository": {}}}, "GitHub GraphQL response has no pull request"),
        (
            {"data": {"repository": {"pullRequest": {}}}},
            "GitHub GraphQL response has no reviewThreads page",
        ),
    ],
)
def test_each_unreadable_level_of_a_page_is_named(data, message):
    with pytest.raises(BoundaryError) as refused:
        threads_page(data)
    assert str(refused.value) == message
