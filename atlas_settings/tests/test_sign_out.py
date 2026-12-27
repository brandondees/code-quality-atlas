# SPDX-License-Identifier: MIT
"""Signing out, who is signed in, and the way to another account (issue
#1374)."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from atlas_reviewer.installation_store import InstallationStoreError
from atlas_settings.app import WRITE_SESSION_LIMIT, Response
from atlas_settings.phrases import ADMIN_REFUSED, CSRF_REFUSED, GATE_REFUSED

from .harness import (
    ADMIN_ID,
    ADMIN_LOGIN,
    OTHER_REPO,
    World,
    build_world,
    form_on,
    forms_on,
    sign_in,
)

_OTHER_ACCOUNT = 'href="/login?account=other"'


def _signed_out_by(world: World, page: Response) -> None:
    answer = world.submit("sign-out", on=page)
    assert (answer.status, answer.location) == (303, "/")
    assert "Max-Age=0" in (answer.set_cookie or "")
    assert world.app.sessions.get(world.cookie) is None


def _open(world: World) -> Response:
    return world.app.get("/settings", "", world.cookie, "1.2.3.4")


def test_an_administrator_signs_out(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    _signed_out_by(world, _open(world))
    assert _open(world).location == "/login"


@pytest.mark.parametrize("lost", ["role", "gate", "github"])
def test_a_user_the_page_refuses_signs_out(tmp_path: Path, lost: str) -> None:
    world = build_world(tmp_path)
    sign_in(world, org=True)
    if lost == "role":
        world.github.membership = {"role": "member", "state": "active"}
    elif lost == "gate":
        world.github.repos = [OTHER_REPO]
    else:
        world.github.api_error = TimeoutError("timed out")
    refused = _open(world)
    assert refused.status == (502 if lost == "github" else 403)
    assert (_OTHER_ACCOUNT in refused.body.decode()) == (lost != "github")
    asked = len(world.github.requests)
    _signed_out_by(world, refused)
    assert len(world.github.requests) == asked


def test_a_sign_out_is_not_held_by_the_write_limit(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    page = _open(world)
    for _ in range(WRITE_SESSION_LIMIT):
        world.app.post("/settings/cap", {}, world.cookie, "1.2.3.4")
    limited = world.submit("cap", on=page, cap_usd="5")
    assert limited.status == 429
    _signed_out_by(world, limited)


@pytest.mark.parametrize("token", [None, "", "forged"])
def test_a_sign_out_without_the_token_changes_nothing(
    tmp_path: Path, token: str | None
) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    form = {} if token is None else {"csrf": token}
    answer = world.app.post("/settings/sign-out", form, world.cookie, "1.2.3.4")
    assert (answer.status, answer.set_cookie) == (403, None)
    assert CSRF_REFUSED in answer.body.decode()
    assert _open(world).status == 200


def test_a_get_does_not_sign_out(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    gone = world.app.get("/settings/sign-out", "", world.cookie, "1.2.3.4")
    assert gone.status == 404
    assert _open(world).status == 200


def test_a_new_sign_in_ends_the_browsers_older_session(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    older = sign_in(world)
    started = world.app.get("/login", "", older, "1.2.3.4")
    assert started.status == 302
    assert world.app.sessions.get(older) is None
    ended = world.app.get(
        "/callback",
        f"code=c&state={world.state_from(started)}",
        world.cookie_from(started),
        "1.2.3.4",
    )
    assert world.app.sessions.get(world.cookie_from(ended)) is not None


def test_every_page_of_a_session_names_its_user_escaped(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world, login="<b>octo</b>")
    csrf = world.csrf()

    def broken(*args: object) -> None:
        raise InstallationStoreError("the store is broken")

    def post(action: str, **form: str) -> Response:
        form.setdefault("csrf", csrf)
        return world.app.post(f"/settings/{action}", form, world.cookie, "1.2.3.4")

    pages = [
        _open(world),
        post("cap", cap_usd="x"),
        post("cap", csrf="forged"),
        post("no-such-action"),
        world.app.get("/no-such-page", "", world.cookie, "1.2.3.4"),
        world.app.get("/callback", "code=c&state=s", world.cookie, "1.2.3.4"),
    ]
    world.app.store.load = broken  # type: ignore[assignment]
    pages += [_open(world), post("cap", cap_usd="x")]
    assert [page.status for page in pages] == [200, 400, 403, 404, 404, 403, 503, 503]
    for page in pages:
        body = page.body.decode()
        assert "Signed in as <strong>&lt;b&gt;octo&lt;/b&gt;</strong>" in body
        assert form_on(body, "sign-out").fields == {"csrf": csrf}


def test_a_page_whose_delete_ended_the_session_offers_no_sign_out(
    tmp_path: Path,
) -> None:
    world = build_world(tmp_path)
    sign_in(world)

    def full(*args: object) -> None:
        raise OSError("disk full")

    world.app.audit.record = full  # type: ignore[method-assign]
    gap = world.submit("delete", confirm="DELETE")
    assert gap.status == 500
    assert forms_on(gap.body.decode()) == []


@pytest.mark.parametrize("phrase", [ADMIN_REFUSED, GATE_REFUSED])
def test_a_refused_sign_in_names_the_account_and_offers_another(
    tmp_path: Path, phrase: str
) -> None:
    world = build_world(tmp_path)
    if phrase == ADMIN_REFUSED:
        world.github.account = {"id": ADMIN_ID + 1, "login": "owner", "type": "User"}
    else:
        world.github.repos = [OTHER_REPO]
    started = world.app.get("/login", "", "", "1.2.3.4")
    refused = world.app.get(
        "/callback",
        f"code=c&state={world.state_from(started)}",
        world.cookie_from(started),
        "1.2.3.4",
    )
    body = refused.body.decode()
    assert refused.status == 403
    assert phrase in body
    assert f"<strong>{ADMIN_LOGIN}</strong>" in body
    assert _OTHER_ACCOUNT in body
    # Nobody is signed in, so there is nothing to sign out of.
    assert forms_on(body) == []


def test_another_account_is_a_choice_github_offers(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    assert _OTHER_ACCOUNT in world.app.get("/", "", "", "1.2.3.4").body.decode()
    for query, prompt in (("account=other", ["select_account"]), ("", None)):
        started = world.app.get("/login", query, "", "1.2.3.4")
        asked = parse_qs(urlsplit(started.location or "").query)
        assert asked.get("prompt") == prompt
        assert asked["code_challenge_method"] == ["S256"]
