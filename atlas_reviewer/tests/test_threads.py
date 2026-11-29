# SPDX-License-Identifier: MIT
"""The existing-comments dedupe and the stale-thread report, against the
recorded response shapes the two reads serve."""

from atlas_reviewer.inline import InlinePosition, Side
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.threads import (
    ExistingComment,
    covering,
    parse_comments,
    parse_threads,
    stale_threads,
    threads_page,
)

BOT = "code-quality-atlas[bot]"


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
        "body": "an earlier finding",
    }
    shape.update(overrides)
    return shape


POSITION = InlinePosition("calc.py", Side.RIGHT, 1, 3)


def test_a_comment_parses_to_its_range_and_author():
    parsed = parse_comments([comment()])
    assert parsed == (ExistingComment(11, BOT, True, "calc.py", "RIGHT", 2, 2, None),)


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
    assert covering(POSITION, prior, BOT) is prior[0]


def test_touching_ranges_overlap_and_adjacent_ones_do_not():
    prior = parse_comments([comment(line=4, start_line=4)])
    assert covering(InlinePosition("calc.py", Side.RIGHT, 3, 4), prior, BOT) is not None
    assert covering(InlinePosition("calc.py", Side.RIGHT, 5, 9), prior, BOT) is None


def test_a_comment_on_the_other_side_never_covers():
    prior = parse_comments([comment(side="LEFT")])
    assert covering(POSITION, prior, BOT) is None


def test_a_comment_on_another_file_never_covers():
    prior = parse_comments([comment(path="other.py")])
    assert covering(POSITION, prior, BOT) is None


def test_a_human_comment_never_covers():
    prior = parse_comments([comment(user={"login": "brandondees", "type": "User"})])
    assert covering(POSITION, prior, BOT) is None


def test_another_bots_comment_never_covers():
    prior = parse_comments([comment(user={"login": "coderabbit[bot]", "type": "Bot"})])
    assert covering(POSITION, prior, BOT) is None


def test_a_bot_reply_continues_to_cover_the_thread():
    prior = parse_comments(
        [
            comment(id=11, user={"login": "brandondees", "type": "User"}),
            comment(id=12, in_reply_to_id=11),
        ]
    )
    assert covering(POSITION, prior, BOT) is prior[1]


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
                "nodes": [{"author": {"login": "coderabbit[bot]", "__typename": "Bot"}}]
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_a_human_reply_keeps_the_thread_off_the_report():
    threads = parse_threads(
        page(
            comments={
                "nodes": [
                    {"author": {"login": BOT, "__typename": "Bot"}},
                    {"author": {"login": "brandondees", "__typename": "User"}},
                ]
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_an_unattributed_reply_keeps_the_thread_off_the_report():
    threads = parse_threads(
        page(
            comments={
                "nodes": [
                    {"author": {"login": BOT, "__typename": "Bot"}},
                    {"author": None},
                ]
            }
        )
    )
    assert stale_threads(threads, BOT, ()) == ()


def test_a_finding_still_covering_the_thread_keeps_it_off_the_report():
    covered = InlinePosition("calc.py", Side.RIGHT, 2, 2)
    assert stale_threads(parse_threads(page()), BOT, (covered,)) == ()
    other = InlinePosition("calc.py", Side.LEFT, 9, 9)
    assert stale_threads(parse_threads(page()), BOT, (other,)) != ()


def test_a_thread_on_another_file_is_not_covered_by_this_findings():
    threads = parse_threads(page(path="other.py"))
    placed = (InlinePosition("calc.py", Side.RIGHT, 1, 9),)
    assert stale_threads(threads, BOT, placed) != ()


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
