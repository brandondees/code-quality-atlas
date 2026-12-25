# SPDX-License-Identifier: MIT
"""Live, read-only GitHub REST adapter.

Only `GET` is ever sent. The token comes from a `TokenSource` (live: a
short-lived App installation token scoped to contents/checks/actions/
pull_requests read, plus issues read only with `--include-issues`).

Every list endpoint is followed through its `Link: rel="next"` pages up to
a hard page cap; a list cut off by the cap comes back `truncated`, and the
caller reports what it did not read. A `next` link pointing anywhere but
this API is refused, so the token is never sent to another host.

The client sends each read once. A review wraps its transport in
`retry.RetryingTransport`, which repeats a read lost in passing; the webhook
process, which answers GitHub within seconds, does not.
"""

from __future__ import annotations

import json
from urllib.parse import quote, urlsplit

from atlas_reviewer.http import (
    REDIRECT_STATUSES,
    HttpResponse,
    Transport,
    known_answer,
    safe_url,
)
from atlas_reviewer.pagination import DEFAULT_MAX_PAGES, next_link
from atlas_reviewer.ports import (
    BoundaryError,
    Json,
    Listing,
    NotFoundError,
    RateLimitedError,
    TokenSource,
    body_excerpt,
)
from atlas_reviewer.retry import rate_limit_wait, rate_limited

API_URL = "https://api.github.com"
_JSON = "application/vnd.github+json"
_RAW = "application/vnd.github.raw"
_DIFF = "application/vnd.github.diff"
_PER_PAGE = 100
_MAX_REDIRECTS = 3


class GitHubClient:
    def __init__(
        self,
        transport: Transport,
        tokens: TokenSource,
        api_url: str = API_URL,
        timeout_s: float = 30.0,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        if max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        self._transport = transport
        self._tokens = tokens
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._max_pages = max_pages

    def _headers(self, accept: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._tokens.token()}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "code-quality-atlas-reviewer",
        }

    def _fetch(
        self, url: str, accept: str = _JSON, max_bytes: int | None = None
    ) -> HttpResponse:
        """Redirects within this API keep the request headers (a transferred
        repository); once the chain leaves the API, the token is dropped for
        the rest of it, so a pre-signed download never sees it."""
        headers = self._headers(accept)
        answered = url
        resp = self._request(url, headers, max_bytes)
        for _ in range(_MAX_REDIRECTS):
            if resp.status not in REDIRECT_STATUSES:
                break
            location = resp.header("Location")
            if not location or urlsplit(location).scheme != "https":
                raise BoundaryError("GitHub redirect without an https Location")
            if not location.startswith(f"{self._api_url}/"):
                headers = {"User-Agent": "code-quality-atlas-reviewer"}
            answered = location
            resp = self._request(location, headers, max_bytes)
        _check(resp, url, answered, accept)
        return resp

    def _request(
        self, url: str, headers: dict[str, str], max_bytes: int | None
    ) -> HttpResponse:
        """One GET. A refusal whose body was cut is still read by its
        status, so a 404 stays "not found" and not a lost connection."""
        try:
            return self._transport.request(
                "GET", url, headers, None, self._timeout_s, max_bytes
            )
        except BoundaryError as exc:
            return known_answer(exc)

    def _get(
        self, path: str, accept: str = _JSON, max_bytes: int | None = None
    ) -> bytes:
        return self._fetch(f"{self._api_url}{path}", accept, max_bytes).body

    def _json(self, path: str) -> Json:
        return _object(self._get(path), path)

    def _list(self, path: str, key: str | None) -> Listing:
        """`key` names the array inside each page's object; None means the
        page is the array itself (as for a pull request's commits)."""
        url: str | None = f"{self._api_url}{path}"
        items: list[Json] = []
        pages = 0
        while url is not None and pages < self._max_pages:
            resp = self._fetch(url)
            entries = (
                _array(resp.body, path)
                if key is None
                else _object(resp.body, path).get(key)
            )
            if not isinstance(entries, list):
                raise BoundaryError(
                    f"GitHub list {path.split('?', 1)[0]} has no {key!r} array"
                )
            items.extend(entries)
            pages += 1
            url = self._same_api(next_link(resp.header("Link")))
        return Listing(tuple(items), truncated=url is not None, pages_read=pages)

    def _same_api(self, url: str | None) -> str | None:
        if url is None or url.startswith(f"{self._api_url}/"):
            return url
        raise BoundaryError(f"refusing a pagination link off the API: {safe_url(url)}")

    def get_pull(self, repo: str, number: int) -> Json:
        return self._json(f"/repos/{repo}/pulls/{number}")

    def get_pull_diff(self, repo: str, number: int) -> str:
        return self._get(f"/repos/{repo}/pulls/{number}", accept=_DIFF).decode(
            "utf-8", errors="replace"
        )

    def list_check_runs(self, repo: str, sha: str) -> Listing:
        return self._list(
            f"/repos/{repo}/commits/{sha}/check-runs?per_page={_PER_PAGE}",
            "check_runs",
        )

    def list_pull_commits(self, repo: str, number: int) -> Listing:
        """GitHub lists at most 250 commits of a pull request."""
        return self._list(
            f"/repos/{repo}/pulls/{number}/commits?per_page={_PER_PAGE}", None
        )

    def list_workflow_runs(self, repo: str, branch: str) -> Listing:
        return self._list(
            f"/repos/{repo}/actions/runs?per_page={_PER_PAGE}"
            f"&branch={quote(branch, safe='')}",
            "workflow_runs",
        )

    def list_workflow_runs_at(self, repo: str, sha: str) -> Listing:
        return self._list(
            f"/repos/{repo}/actions/runs?per_page={_PER_PAGE}"
            f"&head_sha={quote(sha, safe='')}",
            "workflow_runs",
        )

    def list_run_jobs(self, repo: str, run_id: int) -> Listing:
        return self._list(
            f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page={_PER_PAGE}", "jobs"
        )

    def list_run_artifacts(self, repo: str, run_id: int) -> Listing:
        return self._list(
            f"/repos/{repo}/actions/runs/{run_id}/artifacts?per_page={_PER_PAGE}",
            "artifacts",
        )

    def get_job_logs(self, repo: str, job_id: int, max_bytes: int) -> bytes:
        return self._get(
            f"/repos/{repo}/actions/jobs/{job_id}/logs", max_bytes=max_bytes
        )

    def download_artifact(self, repo: str, artifact_id: int, max_bytes: int) -> bytes:
        return self._get(
            f"/repos/{repo}/actions/artifacts/{artifact_id}/zip", max_bytes=max_bytes
        )

    def get_tarball(self, repo: str, sha: str, max_bytes: int) -> bytes:
        """The head or merge-base tree's tarball, read with `max_bytes` as
        the response's own read bound: the caller's configured archive
        cap (`source_limits`), so a tarball the review would accept is
        never refused at the transport's smaller default before the
        named cap check runs."""
        return self._get(
            f"/repos/{repo}/tarball/{sha}",
            max_bytes=max_bytes,
        )

    def get_repository(self, repo: str) -> Json:
        return self._json(f"/repos/{repo}")

    def get_collaborator_permission(self, repo: str, user: str) -> Json:
        """The user's effective permission on the repository
        (`GET /repos/{repo}/collaborators/{user}/permission`): the reply
        carries the base `permission` and, when the user holds a custom
        role, its `role_name`. The login is percent-encoded."""
        return self._json(
            f"/repos/{repo}/collaborators/{quote(user, safe='')}/permission"
        )

    def get_file(self, repo: str, ref: str, path: str, max_bytes: int) -> bytes:
        """One file's raw contents at a ref. ``ref`` may be a branch
        name, so it is percent-encoded. A missing file is a
        ``NotFoundError``; a file over ``max_bytes`` raises
        ``ResponseTooLargeError`` rather than returning a cut parse."""
        return self._get(
            f"/repos/{repo}/contents/{quote(path, safe='')}?ref={quote(ref, safe='')}",
            accept=_RAW,
            max_bytes=max_bytes,
        )

    def get_issue(self, repo: str, number: int) -> Json:
        return self._json(f"/repos/{repo}/issues/{number}")

    def get_compare(self, repo: str, base: str, head: str) -> Json:
        """`GET /repos/{repo}/compare/{base}...{head}`; `base` may be a
        branch name, so both ends are percent-encoded."""
        ends = f"{quote(base, safe='')}...{quote(head, safe='')}"
        return self._json(f"/repos/{repo}/compare/{ends}")

    def list_issue_comments(self, repo: str, number: int) -> Listing:
        """A pull request's conversation comments; its issue number is its
        PR number."""
        return self._list(
            f"/repos/{repo}/issues/{number}/comments?per_page={_PER_PAGE}", None
        )

    def list_review_comments(self, repo: str, number: int) -> Listing:
        return self._list(
            f"/repos/{repo}/pulls/{number}/comments?per_page={_PER_PAGE}", None
        )

    def list_reviews(self, repo: str, number: int) -> Listing:
        return self._list(
            f"/repos/{repo}/pulls/{number}/reviews?per_page={_PER_PAGE}", None
        )


def _object(body: bytes, path: str) -> Json:
    path = path.split("?", 1)[0]
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BoundaryError(f"GitHub returned non-JSON for {path}") from exc
    if not isinstance(data, dict):
        raise BoundaryError(f"GitHub returned a non-object for {path}")
    return data


def _array(body: bytes, path: str) -> list[Json]:
    path = path.split("?", 1)[0]
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BoundaryError(f"GitHub returned non-JSON for {path}") from exc
    if not isinstance(data, list):
        raise BoundaryError(f"GitHub returned a non-array for {path}")
    return data


def _check(resp: HttpResponse, url: str, answered: str, accept: str) -> None:
    """Refuse an answer that is not a 2xx, in words that tell a wait from a
    missing permission from a pull request GitHub will not serve (issue
    #1392). GitHub's own text rides as the bounded excerpt, not in the
    message."""
    if 200 <= resp.status < 300:
        return
    where = safe_url(url)
    error: BoundaryError
    if resp.status == 404:
        error = NotFoundError(f"GitHub 404 for {where}{_answered_by(url, answered)}")
    elif rate_limited(resp):
        wait = rate_limit_wait(resp)
        error = RateLimitedError(
            f"GitHub HTTP {resp.status} for {where}: rate limited, "
            f"try again in {wait:.0f}s",
            retry_after=wait,
        )
    else:
        error = BoundaryError(
            f"GitHub HTTP {resp.status} for {where}{_why(resp.status, accept)}"
        )
    error.http_status = resp.status
    error.body_excerpt = body_excerpt(resp.body)
    raise error


def _why(status: int, accept: str) -> str:
    if status == 401:
        return ": the token was refused; it has expired or was revoked"
    if status == 403:
        return ": refused, not a rate limit; is an App permission missing?"
    if status == 406 and accept == _DIFF:
        return (
            ": the pull request's diff is over what GitHub serves "
            "(300 files, or its line or size limit)"
        )
    return ""


def _answered_by(url: str, answered: str) -> str:
    """The 404's own host when a redirect moved the request off the API:
    the log and archive endpoints redirect to signed blob storage, and it
    is the blob host -- not the API the URL names -- that answered 404
    (issue #926). The host only: the redirect target's signed query never
    travels in an error message."""
    host = urlsplit(answered).netloc.rpartition("@")[2]
    if host == urlsplit(url).netloc.rpartition("@")[2]:
        return ""
    return f" (404 answered by {host} after a redirect)"
