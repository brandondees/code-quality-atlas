# SPDX-License-Identifier: MIT
"""The live GitHub adapter, driven through a recording transport.
No test here touches the network."""

import pytest

from atlas_reviewer.fakes import StaticToken
from atlas_reviewer.github_api import GitHubClient
from atlas_reviewer.pagination import next_link
from atlas_reviewer.ports import (
    BoundaryError,
    NotFoundError,
    RateLimitedError,
    ResponseTooLargeError,
)
from atlas_reviewer.retry import RetryingTransport

from .helpers import HEAD, UNREADABLE_BODIES, Recorder, cut_answer, fake_token, ok

TOKEN = fake_token("ghs_")
API = "https://api.github.com"


def github(transport, **kw):
    return GitHubClient(transport, StaticToken(TOKEN), **kw)


def page(key, items, next_url=None):
    headers = {"Link": f'<{next_url}>; rel="next", <{API}/x?page=9>; rel="last"'}
    return ok({key: items}, headers=headers if next_url else None)


def test_github_client_only_ever_sends_get():
    t = Recorder(
        ok({"x": 1}),
        ok(body=b"diff"),
        page("check_runs", []),
        page("workflow_runs", []),
        page("jobs", []),
        page("artifacts", []),
        ok(body=b"log"),
        ok(body=b"zip"),
        ok(body=b"tar"),
        ok({"x": 1}),
    )
    gh = github(t)
    gh.get_pull("o/r", 1)
    gh.get_pull_diff("o/r", 1)
    gh.list_check_runs("o/r", HEAD)
    gh.list_workflow_runs("o/r", "feat/a b")
    gh.list_run_jobs("o/r", 5)
    gh.list_run_artifacts("o/r", 5)
    assert gh.get_job_logs("o/r", 7, max_bytes=100) == b"log"
    assert gh.download_artifact("o/r", 9, max_bytes=200) == b"zip"
    gh.get_tarball("o/r", HEAD, 128 * 1024 * 1024)
    gh.get_issue("o/r", 7)
    assert {r[0] for r in t.requests} == {"GET"}
    assert all(r[3] is None for r in t.requests)
    assert t.requests[0][2]["Authorization"] == f"Bearer {TOKEN}"
    assert t.requests[1][2]["Accept"] == "application/vnd.github.diff"
    assert "branch=feat%2Fa%20b" in t.requests[3][1]
    assert "event=" not in t.requests[3][1]
    assert t.requests[4][1] == f"{API}/repos/o/r/actions/runs/5/jobs?per_page=100"
    assert (t.requests[6][1], t.requests[6][5]) == (
        f"{API}/repos/o/r/actions/jobs/7/logs",
        100,
    )
    assert (t.requests[7][1], t.requests[7][5]) == (
        f"{API}/repos/o/r/actions/artifacts/9/zip",
        200,
    )
    # The tarball read carries its caller's configured archive cap as the
    # response's own read bound, not the transport's smaller default.
    assert (t.requests[8][1], t.requests[8][5]) == (
        f"{API}/repos/o/r/tarball/{HEAD}",
        128 * 1024 * 1024,
    )


def test_the_tarball_read_bound_enforces_the_configured_cap():
    """A tarball over the configured archive cap fails at the fetch with
    the named cap -- a ResponseTooLargeError from a transport that holds
    the read bound -- before any later check sees the bytes."""

    class Capped:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            assert max_bytes == 4096
            raise ResponseTooLargeError(
                f"response from {url} exceeded {max_bytes} bytes"
            )

    gh = github(Capped())
    with pytest.raises(ResponseTooLargeError, match="exceeded 4096 bytes"):
        gh.get_tarball("o/r", HEAD, 4096)


@pytest.mark.parametrize(
    "method,key",
    [
        ("list_check_runs", "check_runs"),
        ("list_workflow_runs", "workflow_runs"),
        ("list_workflow_runs_at", "workflow_runs"),
        ("list_run_jobs", "jobs"),
        ("list_run_artifacts", "artifacts"),
    ],
)
def test_every_list_follows_link_headers_to_the_last_page(method, key):
    t = Recorder(
        page(key, [{"id": 1}], f"{API}/next?page=2"),
        page(key, [{"id": 2}], f"{API}/next?page=3"),
        page(key, [{"id": 3}]),
    )
    listing = getattr(github(t), method)("o/r", "5")
    assert [i["id"] for i in listing.items] == [1, 2, 3]
    assert (listing.truncated, listing.pages_read) == (False, 3)
    assert [r[1] for r in t.requests[1:]] == [
        f"{API}/next?page=2",
        f"{API}/next?page=3",
    ]
    assert all(r[2]["Authorization"] == f"Bearer {TOKEN}" for r in t.requests)


def test_workflow_runs_at_a_sha_are_filtered_by_head_sha_server_side():
    t = Recorder(page("workflow_runs", []))
    github(t).list_workflow_runs_at("o/r", HEAD)
    assert t.requests[0][1] == (
        f"{API}/repos/o/r/actions/runs?per_page=100&head_sha={HEAD}"
    )


def test_pull_commits_are_a_paginated_array():
    link = {"Link": f'<{API}/next?page=2>; rel="next"'}
    t = Recorder(ok([{"sha": "a"}], headers=link), ok([{"sha": "b"}]))
    listing = github(t).list_pull_commits("o/r", 42)
    assert [c["sha"] for c in listing.items] == ["a", "b"]
    assert t.requests[0][1] == f"{API}/repos/o/r/pulls/42/commits?per_page=100"


@pytest.mark.parametrize(
    "method,path",
    [
        ("list_issue_comments", "issues/42/comments"),
        ("list_review_comments", "pulls/42/comments"),
        ("list_reviews", "pulls/42/reviews"),
    ],
)
def test_conversation_lists_are_paginated_arrays(method, path):
    link = {"Link": f'<{API}/next?page=2>; rel="next"'}
    t = Recorder(ok([{"id": 1}], headers=link), ok([{"id": 2}]))
    listing = getattr(github(t), method)("o/r", 42)
    assert [c["id"] for c in listing.items] == [1, 2]
    assert t.requests[0][1] == f"{API}/repos/o/r/{path}?per_page=100"
    assert {r[0] for r in t.requests} == {"GET"}


def test_compare_percent_encodes_a_branch_name_end():
    t = Recorder(ok({"merge_base_commit": {"sha": HEAD}}))
    data = github(t).get_compare("o/r", "release/1.x", HEAD)
    assert data["merge_base_commit"]["sha"] == HEAD
    assert t.requests[0][1] == f"{API}/repos/o/r/compare/release%2F1.x...{HEAD}"
    assert t.requests[0][0] == "GET"


def test_pull_commits_that_are_not_an_array_are_refused():
    with pytest.raises(BoundaryError, match="non-array"):
        github(Recorder(ok({"sha": "a"}))).list_pull_commits("o/r", 42)


def test_page_cap_stops_and_reports_truncation():
    t = Recorder(
        *[page("jobs", [{"id": i}], f"{API}/next?page={i + 2}") for i in range(3)]
    )
    listing = github(t, max_pages=2).list_run_jobs("o/r", 5)
    assert [i["id"] for i in listing.items] == [0, 1]
    assert (listing.truncated, listing.pages_read) == (True, 2)
    assert len(t.requests) == 2


def test_pagination_link_off_the_api_is_refused_before_sending_the_token():
    t = Recorder(page("jobs", [], "https://evil.example/steal?page=2"))
    with pytest.raises(BoundaryError, match="off the API: https://evil.example/steal"):
        github(t).list_run_jobs("o/r", 5)
    assert len(t.requests) == 1


def test_max_pages_must_be_positive():
    with pytest.raises(ValueError):
        github(Recorder(), max_pages=0)


@pytest.mark.parametrize(
    "header,expected",
    [
        (None, None),
        ("", None),
        (f'<{API}/a?page=2>; rel="next"', f"{API}/a?page=2"),
        (
            f'<{API}/a?page=1>; rel="prev", <{API}/a?page=3>; rel="next"',
            f"{API}/a?page=3",
        ),
        (f'<{API}/a?page=5>; rel="last"', None),
        (f"<{API}/a?page=2>; REL=next", f"{API}/a?page=2"),
        (f'<{API}/a?page=2>; rel="next last"', f"{API}/a?page=2"),
        ("garbage", None),
        (f'<{API}/a?page=2>; title="a, b"; rel="next"', f"{API}/a?page=2"),
        (
            (
                f'<{API}/a?page=1>; title="x, <{API}/evil>; rel=next", '
                f'<{API}/a?page=3>; rel="next"'
            ),
            f"{API}/a?page=3",
        ),
        (f'<{API}/a?page=2>; title="say \\"hi\\", ok"; rel=next', f"{API}/a?page=2"),
        (f'<{API}/a?page=2>; rel="NEXT"', f"{API}/a?page=2"),
        (f'<{API}/a?page=2>; rel="prev"; rel="next"', None),
        (f'<{API}/a?q=a,b&page=2>; rel="next"', f"{API}/a?q=a,b&page=2"),
        (f'junk, <{API}/a?page=2>; rel="next"', f"{API}/a?page=2"),
    ],
)
def test_next_link_parsing(header, expected):
    assert next_link(header) == expected


def test_list_without_its_array_is_a_boundary_error():
    route = "/repos/o/r/actions/runs/5/jobs"
    with pytest.raises(BoundaryError, match=f"list {route} has no 'jobs' array"):
        github(Recorder(ok({"jobs": "nope"}))).list_run_jobs("o/r", 5)


def test_redirects_are_followed_without_credentials():
    t = Recorder(
        ok(
            status=302,
            body=b"",
            headers={"Location": "https://blob.example/logs.txt?sig=1"},
        ),
        ok(body=b"logbytes"),
    )
    assert github(t).get_job_logs("o/r", 5, max_bytes=50) == b"logbytes"
    follow = t.requests[1]
    assert follow[1] == "https://blob.example/logs.txt?sig=1"
    assert "Authorization" not in follow[2]
    assert follow[5] == 50


def redirect(location, status=301):
    return ok(status=status, body=b"", headers={"Location": location})


def test_a_redirect_within_the_api_keeps_its_headers():
    moved = f"{API}/repositories/99/pulls/1"
    t = Recorder(redirect(moved), ok(body=b"diff"))
    assert github(t).get_pull_diff("o/r", 1) == "diff"
    follow = t.requests[1]
    assert follow[1] == moved
    assert follow[2]["Authorization"] == f"Bearer {TOKEN}"
    assert follow[2]["Accept"] == "application/vnd.github.diff"


def test_credentials_stay_dropped_once_a_redirect_chain_leaves_the_api():
    t = Recorder(
        redirect(f"{API}/repositories/99/actions/jobs/5/logs"),
        redirect("https://blob.example/logs.txt?sig=1", status=302),
        redirect(f"{API}/back-again", status=302),
        ok(body=b"logbytes"),
    )
    assert github(t).get_job_logs("o/r", 5, max_bytes=50) == b"logbytes"
    assert "Authorization" in t.requests[1][2]
    assert all("Authorization" not in r[2] for r in t.requests[2:])


def test_a_redirect_chain_is_bounded():
    t = Recorder(*[redirect(f"{API}/loop")] * 5)
    with pytest.raises(BoundaryError, match="HTTP 301"):
        github(t).get_pull("o/r", 1)
    assert len(t.requests) == 4


def test_a_404_after_a_redirect_names_the_host_that_answered():
    """The log endpoint redirects to signed blob storage, and a skipped
    job's missing blob is what answers 404 there (issue #926): the error
    names the blob host beside the API URL it was fetched through, and
    the signed query never travels in the message."""
    t = Recorder(
        ok(
            status=302,
            body=b"",
            headers={"Location": "https://blob.example/logs.txt?sig=1"},
        ),
        ok(status=404),
    )
    with pytest.raises(NotFoundError) as info:
        github(t).get_job_logs("o/r", 5, max_bytes=50)
    message = str(info.value)
    assert "https://api.github.com/repos/o/r/actions/jobs/5/logs" in message
    assert "blob.example" in message
    assert "sig=1" not in message
    # The redirect left the API, so the follow carried no token -- the 404
    # came from an unauthenticated request, not a refused one.
    assert "Authorization" not in t.requests[1][2]


def test_a_404_without_a_redirect_keeps_the_apis_own_message():
    t = Recorder(ok(status=404))
    with pytest.raises(
        NotFoundError,
        match=r"GitHub 404 for https://api\.github\.com/repos/o/r/pulls/42$",
    ):
        github(t).get_pull("o/r", 42)


@pytest.mark.parametrize(
    "response,error",
    [
        (ok(status=404), NotFoundError),
        (ok(status=403), BoundaryError),
        (ok(body=b"<html>"), BoundaryError),
        (ok(body=b'{"a": "\xff"}'), BoundaryError),
        (ok(body=b"[1]"), BoundaryError),
        (
            ok(status=302, body=b"", headers={"Location": "http://insecure.example/x"}),
            BoundaryError,
        ),
    ],
)
def test_github_errors_are_boundary_errors(response, error):
    with pytest.raises(error):
        github(Recorder(response)).get_pull("o/r", 1)


def retrying(transport, waits):
    return github(RetryingTransport(transport, sleep=waits.append))


def test_a_read_lost_in_passing_is_sent_again_when_the_transport_retries():
    """Issue #1392: every read was sent once, so one 502 ended a review with
    a good answer a second away."""
    waits: list[float] = []
    t = Recorder(ok(status=502), ok({"number": 1}))
    assert retrying(t, waits).get_pull("o/r", 1) == {"number": 1}
    assert len(waits) == 1
    limited = ok(status=429, headers={"Retry-After": "30"})
    t = Recorder(limited, ok({"number": 1}))
    assert retrying(t, waits).get_pull("o/r", 1) == {"number": 1}
    assert waits[1] >= 30


def test_a_retry_never_sends_the_token_past_a_redirect_off_the_api():
    blob = "https://blob.example/logs.txt?sig=1"
    t = Recorder(
        ok(status=502),
        redirect(blob, status=302),
        ok(status=503),
        ok(body=b"logbytes"),
    )
    assert retrying(t, []).get_job_logs("o/r", 5, max_bytes=50) == b"logbytes"
    sent = [(r[1] == blob, "Authorization" in r[2]) for r in t.requests]
    assert sent == [(False, True), (False, True), (True, False), (True, False)]


def test_a_refusal_says_whether_to_wait_to_fix_a_permission_or_that_it_is_too_big():
    """Issue #1392: a rate limit, a missing permission and an oversized diff
    all read `GitHub HTTP <status>`, with GitHub's own words dropped."""
    waits: list[float] = []

    def refused(response, read="get_pull"):
        t = Recorder(response)
        with pytest.raises(BoundaryError) as info:
            getattr(retrying(t, waits), read)("o/r", 1)
        assert info.value.http_status == response.status
        assert len(t.requests) == 1
        return info.value

    spent = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "99999999999"}
    limited = refused(ok(status=403, headers=spent))
    assert isinstance(limited, RateLimitedError)
    assert limited.retry_after is not None and limited.retry_after > 60
    assert "rate limited, try again in" in str(limited)

    denied = refused(
        ok({"message": "Resource not accessible by integration"}, status=403)
    )
    assert not isinstance(denied, RateLimitedError)
    assert "is an App permission missing?" in str(denied)
    assert "Resource not accessible by integration" in denied.body_excerpt
    assert "Resource not accessible" not in str(denied)

    big = refused(ok(status=406), "get_pull_diff")
    assert "over what GitHub serves" in str(big)
    assert waits == []


@pytest.mark.parametrize(
    ("status", "headers", "error"),
    [(404, {}, NotFoundError), (429, {"Retry-After": "600"}, RateLimitedError)],
)
def test_a_refusal_whose_body_was_cut_is_still_read_by_its_status(
    status, headers, error
):
    class Cut:
        calls = 0

        def request(self, *_args, **_kw):
            self.calls += 1
            raise cut_answer(status, headers)

    t = Cut()
    with pytest.raises(error) as info:
        retrying(t, []).get_pull("o/r", 1)
    assert (info.value.http_status, t.calls) == (status, 1)


def test_github_error_messages_do_not_carry_query_strings():
    with pytest.raises(BoundaryError) as info:
        github(Recorder(ok(status=500))).list_check_runs("o/r", HEAD)
    assert "per_page" not in str(info.value)


def test_get_file_requests_the_raw_contents_bounded():
    t = Recorder(ok(body=b"config text"))
    gh = github(t)
    body = gh.get_file("o/r", "release/1.0", "REVIEW.md", 64 * 1024)
    assert body == b"config text"
    method, url, headers, _sent, _timeout, max_bytes = t.requests[0]
    assert method == "GET"
    # A ref with a path separator is percent-encoded, and the file path
    # with it, so neither can escape the contents path.
    assert url == f"{API}/repos/o/r/contents/REVIEW.md?ref=release%2F1.0"
    assert headers["Accept"] == "application/vnd.github.raw"
    assert max_bytes == 64 * 1024


def test_get_file_refuses_to_return_a_cut_parse():
    from atlas_reviewer.ports import ResponseTooLargeError

    class OverCap:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            raise ResponseTooLargeError(
                f"response from {url} exceeded {max_bytes} bytes"
            )

    gh = github(OverCap())
    with pytest.raises(ResponseTooLargeError):
        gh.get_file("o/r", "main", "REVIEW.md", 64 * 1024)


def test_get_file_404_is_a_not_found_error():
    t = Recorder(ok(status=404))
    gh = github(t)
    with pytest.raises(NotFoundError):
        gh.get_file("o/r", "main", "REVIEW.md", 64 * 1024)


def test_get_repository_reads_the_repo_object():
    t = Recorder(ok({"default_branch": "trunk"}))
    gh = github(t)
    assert gh.get_repository("o/r") == {"default_branch": "trunk"}
    assert t.requests[0][1] == f"{API}/repos/o/r"


@pytest.mark.parametrize(
    ("body", "method", "message"),
    [
        (b"<", "get_pull", "non-JSON for /repos/o/r/pulls/1"),
        (b"\xff", "get_pull", "non-JSON for /repos/o/r/pulls/1"),
        (b"[]", "get_pull", "a non-object for /repos/o/r/pulls/1"),
        (b"<", "list_reviews", "non-JSON for /repos/o/r/pulls/1/reviews"),
        (b"{}", "list_reviews", "a non-array for /repos/o/r/pulls/1/reviews"),
    ],
)
def test_an_unreadable_body_names_the_route_without_its_query(body, method, message):
    with pytest.raises(BoundaryError) as refused:
        getattr(github(Recorder(ok(body=body))), method)("o/r", 1)
    assert str(refused.value) == f"GitHub returned {message}"


@pytest.mark.parametrize("method", ["get_pull", "list_reviews"])
@pytest.mark.parametrize("body", UNREADABLE_BODIES, ids=["deep", "long-integer"])
def test_a_body_the_parser_refuses_is_a_boundary_error(body, method):
    """Issue #1612: neither one is a `JSONDecodeError`."""
    with pytest.raises(BoundaryError, match="GitHub returned non-JSON for "):
        getattr(github(Recorder(ok(body=body))), method)("o/r", 1)
