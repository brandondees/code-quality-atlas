# SPDX-License-Identifier: MIT
"""The GitHub boundary's remaining refusal shapes: every non-200 the
reads can answer, every shape the parses refuse, and the encoder's own
failure — each fail-closed, none echoing a body."""

from pathlib import Path
from typing import Any

import pytest

from atlas_reviewer.http import HttpResponse
from atlas_settings.github import GitHubRefused, GitHubUser

from .harness import (
    ADMIN_ID,
    ADMIN_LOGIN,
    ALLOWLISTED_REPO,
)
from .harness import github_client as _client


def test_an_account_that_is_not_an_object_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.account = "not-an-object"
    with pytest.raises(GitHubRefused, match="account"):
        client.admin_status(GitHubUser(ADMIN_ID, ADMIN_LOGIN))


def test_a_membership_read_that_is_not_200_or_404_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.account = {"id": 5, "login": "acme-corp", "type": "Organization"}
    fake.membership_status = 500
    with pytest.raises(GitHubRefused, match="did not answer"):
        client.admin_status(GitHubUser(ADMIN_ID, ADMIN_LOGIN))


def test_a_membership_404_that_is_not_a_json_object_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 404 membership reply goes through the same body parse as every
    other reply, so one whose body is not a JSON object is the named
    refusal, not the "not a member" verdict. A reader that answers 404
    before parsing the body returns False here instead of raising."""
    client, fake = _client(tmp_path)
    fake.account = {"id": 5, "login": "acme-corp", "type": "Organization"}
    real_request = fake.request

    def html_404_for_membership(
        method: str, url: str, *args: Any, **kwargs: Any
    ) -> HttpResponse:
        if "/memberships/" in url:
            return HttpResponse(404, {}, b"<html>Not Found</html>")
        return real_request(method, url, *args, **kwargs)

    monkeypatch.setattr(fake, "request", html_404_for_membership)
    with pytest.raises(GitHubRefused, match="did not answer"):
        client.admin_status(GitHubUser(ADMIN_ID, ADMIN_LOGIN))


def test_the_reader_sends_the_method_it_is_given(tmp_path: Path) -> None:
    """`_api_status` is called directly: the method it is given is the
    method on the wire. A reader that hardcodes GET records GET here."""
    client, fake = _client(tmp_path)
    client._api_status("HEAD", "/user", token="a-token")
    assert fake.requests[-1].method == "HEAD"


def test_a_repositories_payload_without_a_list_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.repos_payload = {"repositories": "no"}
    with pytest.raises(GitHubRefused, match="repositories"):
        client.installation_repositories()


def test_a_malformed_repository_entry_is_skipped_not_fatal(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.repos_payload = {
        "repositories": ["just-a-string", {"full_name": ALLOWLISTED_REPO}]
    }
    assert client.installation_repositories() == (ALLOWLISTED_REPO,)


def test_a_failed_jwt_encoding_refuses_without_the_key(tmp_path: Path) -> None:
    client, _fake = _client(tmp_path)

    def broken_encode(claims: object, key: str) -> str:
        raise ValueError("bad key")

    client.encode = broken_encode  # type: ignore[method-assign]
    assert "PRIVATE KEY" in client.app_private_key
    with pytest.raises(GitHubRefused, match="identity"):
        client.installation_account()
    # The key is in no message.
    try:
        client.installation_account()
    except GitHubRefused as exc:
        assert "PRIVATE KEY" not in str(exc)


def test_a_non_200_identity_read_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.user_status = 500
    with pytest.raises(GitHubRefused, match="did not answer"):
        client.get_user("a-token")


def test_a_non_json_identity_read_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.user_raw = b"<html>not json</html>"
    with pytest.raises(GitHubRefused, match="did not answer"):
        client.get_user("a-token")


def test_a_non_object_identity_read_refuses(tmp_path: Path) -> None:
    client, fake = _client(tmp_path)
    fake.user_raw = b"[1, 2, 3]"
    with pytest.raises(GitHubRefused, match="did not answer"):
        client.get_user("a-token")
