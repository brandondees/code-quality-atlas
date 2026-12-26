# SPDX-License-Identifier: MIT
"""What the operator's log says when a check, an audit write or the setup
fails (issue #1375). The visitor's page stays general; a status code alone
made a setup mistake look like an outage."""

import errno
import os
from pathlib import Path
from typing import Any

import pytest

from atlas_settings.__main__ import main
from atlas_settings.config import settings_config
from atlas_settings.phrases import GITHUB_CHECK_FAILED, LOGIN_FAILED

from .harness import (
    ADMIN_LOGIN,
    BASE_ENV,
    FAKE_INSTALL_TOKEN,
    FAKE_KEY,
    FAKE_USER_TOKEN,
    ORG_ACCOUNT_LOGIN,
    World,
    build_world,
    sign_in,
)

_CODE = "code-from-github"


def _callback(world: World) -> Any:
    started = world.app.get("/login", "", "", "1.2.3.4")
    query = f"code={_CODE}&state={world.state_from(started)}"
    answer = world.app.get("/callback", query, world.cookie_from(started), "1.2.3.4")
    for line in world.logs:
        for private in (_CODE, FAKE_USER_TOKEN, FAKE_INSTALL_TOKEN, ADMIN_LOGIN):
            assert private not in line
    return answer


def test_a_permission_the_app_lacks_is_named(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    world.github.account = {"id": 5, "login": ORG_ACCOUNT_LOGIN, "type": "Organization"}
    world.github.mint_status = 422
    answer = _callback(world)
    assert answer.status == 502
    assert GITHUB_CHECK_FAILED in answer.body.decode()
    (line,) = world.logs
    assert line.startswith("GitHub check failed: administrator: ")
    assert "missing the permission" in line
    assert line.endswith("(HTTP 422)")


@pytest.mark.parametrize(
    ("answer", "logged"),
    [
        ({"error": "incorrect_client_credentials"}, ": incorrect_client_credentials"),
        ({"error": "bad_verification_code"}, ": bad_verification_code"),
        # What GitHub is not known to say is not repeated.
        ({"error": FAKE_USER_TOKEN}, "; try again"),
        ({"error": [FAKE_USER_TOKEN]}, "; try again"),
    ],
)
def test_a_code_exchange_github_refused_is_named(
    tmp_path: Path, answer: dict[str, Any], logged: str
) -> None:
    world = build_world(tmp_path)
    world.github.exchange_body = answer
    refused = _callback(world)
    assert LOGIN_FAILED in refused.body.decode()
    assert world.logs == [
        f"GitHub check failed: sign-in: GitHub sign-in did not complete{logged}"
    ]


def test_an_outage_reads_like_one(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    world.github.exchange_error = TimeoutError("timed out")
    _callback(world)
    world.github.exchange_status = 503
    _callback(world)
    assert [line.rpartition(" (")[2] for line in world.logs] == [
        "TimeoutError)",
        "HTTP 503)",
    ]


def test_every_check_of_a_signed_in_request_is_logged(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    world.github.repos_error = TimeoutError("timed out")
    assert world.app.get("/settings", "", world.cookie, "1.2.3.4").status == 502
    # The refusal's own page reads the account, after `post` read it, and
    # shows dashes without it.
    csrf = world.csrf()
    world.github.api_error, world.github.api_error_fires = TimeoutError("x"), 3
    world.app.post("/settings/cap", {"csrf": csrf, "cap_usd": "x"}, world.cookie, "")
    assert [line.split(": ")[1] for line in world.logs] == ["allowlist", "account"]


def test_an_audit_write_that_fails_names_the_error(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    world.submit("consent", acknowledge="1")

    def full(*args: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", "/data/private")

    world.app.audit.record = full  # type: ignore[method-assign]
    assert world.save_credentials().status == 500
    assert _callback(world).status == 500
    assert world.logs == [
        f"audit write failed: {action}: OSError errno {errno.ENOSPC}"
        for action in ("store-credentials", "login")
    ]
    assert FAKE_KEY not in "".join(world.logs)


@pytest.mark.parametrize("key", ["not-a-key", BASE_ENV["ATLAS_SETTINGS_SESSION_KEY"]])
def test_an_app_key_that_cannot_sign_stops_the_start(
    key: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        os, "environ", {**BASE_ENV, "ATLAS_GITHUB_APP_PRIVATE_KEY": key}
    )
    monkeypatch.setattr(
        "atlas_settings.__main__.serve", lambda *args: pytest.fail("the page started")
    )
    assert main([]) == 2
    said = capsys.readouterr().err
    assert "ATLAS_GITHUB_APP_PRIVATE_KEY" in said
    assert key not in said


def test_an_app_key_with_its_newlines_escaped_is_accepted() -> None:
    escaped = BASE_ENV["ATLAS_GITHUB_APP_PRIVATE_KEY"].replace("\n", "\\n")
    env = {**BASE_ENV, "ATLAS_GITHUB_APP_PRIVATE_KEY": escaped}
    assert settings_config(env).app_private_key == escaped
