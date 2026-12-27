# SPDX-License-Identifier: MIT
"""The page's real forms, read from its HTML and sent as a browser would
send them: every write the app takes has its one form, and every form is
accepted as it stands (#1403)."""

import re
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer.installation_store import TenantCredentials
from atlas_settings.phrases import (
    CEILING_REFUSED,
    ENDPOINT_REFUSED_PREFIX,
    WALL_REFUSED,
)

from .harness import (
    FAKE_KEY,
    GOOD_ENDPOINT,
    GOOD_MODEL,
    GOOD_VALUES,
    UNKNOWN_MODEL,
    World,
    build_world,
    form_on,
    forms_on,
    sign_in,
)


def test_every_action_has_exactly_one_form_and_every_form_an_action(
    tmp_path: Path,
) -> None:
    """Read before the consent and after a key is stored, the two states
    that between them show every form."""
    world = build_world(tmp_path)
    sign_in(world)
    before = forms_on(world.page_text())
    world.submit("consent", acknowledge="1")
    world.save_credentials()
    after = forms_on(world.page_text())
    for forms in (before, after):
        names = [form.action for form in forms]
        assert len(names) == len(set(names))
        for form in forms:
            assert form.method == "post", form.action
            assert form.fields["csrf"] == world.csrf(), form.action
    assert {form.action for form in (*before, *after)} == {
        *(f"/settings/{action}" for action in world.app.actions()),
        # Not a write, and on every page of a signed-in session.
        "/settings/sign-out",
    }


def test_every_form_is_accepted_as_the_page_renders_it(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    assert GOOD_VALUES.keys() == world.app.actions().keys()
    # In the table's order: the consent opens the credentials form, the
    # stored key the revoke form, and the delete ends the session.
    for action, values in GOOD_VALUES.items():
        response = world.submit(action, **values)
        # A delete ends the session, so it answers with its own page.
        accepted = 200 if action == "delete" else 303
        assert response.status == accepted, (action, response.body.decode())


def test_the_form_helper_refuses_what_a_browser_could_not_send(
    tmp_path: Path,
) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    with pytest.raises(AssertionError, match="has no field cap"):
        world.submit("cap", cap="5")
    with pytest.raises(AssertionError, match="does not offer 'turbo'"):
        world.submit("mode-cap", mode_cap="turbo")
    with pytest.raises(AssertionError, match="0 forms"):
        world.submit("credentials")


def _signed_in(tmp_path: Path) -> World:
    world = build_world(tmp_path)
    sign_in(world)
    return world


def _with_credentials(tmp_path: Path) -> World:
    world = _signed_in(tmp_path)
    world.submit("consent", acknowledge="1")
    assert world.save_credentials().status == 303
    return world


def test_a_refused_limit_keeps_the_other_field_the_admin_typed(
    tmp_path: Path,
) -> None:
    """Issue #1400: the page came back with the stored values, so the admin
    corrected the time limit and the old ceiling stayed."""
    world = _signed_in(tmp_path)
    world.submit("limits", ceiling_usd="10", wall_s="900")
    refused = world.submit("limits", ceiling_usd="15", wall_s="90m")
    assert refused.status == 400
    assert form_on(refused.body.decode(), "limits").fields["wall_s"] == "90m"
    assert world.submit("limits", on=refused, wall_s="5400").status == 303
    record = world.app.store.load("42")
    assert record is not None
    assert (record.review_ceiling_usd, record.review_wall_s) == (Decimal(15), 5400)


def test_a_refused_cap_is_shown_as_typed(tmp_path: Path) -> None:
    refused = _signed_in(tmp_path).submit("cap", cap_usd="5.255")
    assert refused.status == 400
    assert form_on(refused.body.decode(), "cap").fields["cap_usd"] == "5.255"


def test_a_key_is_rotated_by_typing_the_key_alone(tmp_path: Path) -> None:
    world = _with_credentials(tmp_path)
    fields = form_on(world.page_text(), "credentials").fields
    assert fields["key"] == ""
    assert (fields["base_url"], fields["model"]) == (GOOD_ENDPOINT, GOOD_MODEL)
    assert world.submit("credentials", key="sk-rotated-9876543210").status == 303
    record = world.app.store.load("42")
    assert record is not None
    assert record.credentials() == TenantCredentials(
        GOOD_ENDPOINT, "sk-rotated-9876543210", GOOD_MODEL
    )


def test_a_field_the_admin_cleared_stays_cleared(tmp_path: Path) -> None:
    refused = _with_credentials(tmp_path).submit("credentials", key="sk-x", model="")
    assert refused.status == 400
    assert form_on(refused.body.decode(), "credentials").fields["model"] == ""


@pytest.mark.parametrize(
    ("endpoint", "shown"),
    [
        ("https://h.example/v1?api_key=SECRETQ", "https://h.example/v1"),
        ("https://h.example/v1#SECRETQ", "https://h.example/v1"),
        ("https://u:SECRETQ@h.example/v1?", "https://h.example/v1"),
        ("https://h.example/v1?", "https://h.example/v1"),
        ("user:SECRETQ@h.example/v1", ""),
        ("https://user:SEC/RETQ@h.example/v1", ""),
        ("https://user:SEC?RETQ@h.example", ""),
        ("https://h.example/a b", "https://h.example/a b"),
        ("https://h.example/a\u00e9", "https://h.example/a\u00e9"),
        ("https://h.example/" + "a" * 2048, "https://h.example/" + "a" * 2048),
    ],
)
def test_an_endpoint_the_store_refuses_is_the_admins_to_correct(
    tmp_path: Path, endpoint: str, shown: str
) -> None:
    """Issue #1400: these were answered as a store fault, or stored and
    then failed every request; the query's credential was shown again."""
    world = _signed_in(tmp_path)
    world.submit("consent", acknowledge="1")
    refused = world.save_credentials(endpoint=endpoint)
    page = refused.body.decode()
    assert refused.status == 400
    assert ENDPOINT_REFUSED_PREFIX in page
    assert "SECRETQ" not in page
    assert form_on(page, "credentials").fields["base_url"] == shown
    record = world.app.store.load("42")
    assert record is not None and not record.has_credentials


_GOOD = GOOD_VALUES["credentials"]
_CONFIRMED = {
    "consent": "Consent recorded",
    "credentials": "Key, endpoint and model saved",
    "cap": "Daily cap set to $5",
    "limits": "Review limits saved",
    "tier-floor": "Model tier floor saved",
    "mode-cap": "Review mode cap saved",
    "revoke": "Key revoked, and the endpoint and the model removed",
}


# Without it a screen reader user is told nothing: the text is there as the
# page loads, which a live region does not announce.
_FOCUSED = ' tabindex="-1" autofocus'


def test_every_change_is_confirmed_once(tmp_path: Path) -> None:
    """Issue #1401: a rotated key looked the same as before, but for a
    time, and a delete ended on the ordinary sign-in page."""
    world = _signed_in(tmp_path)
    assert {*_CONFIRMED, "delete"} == world.app.actions().keys()
    for action, values in GOOD_VALUES.items():
        answer = world.submit(action, **values)
        if action == "delete":
            page = answer.body.decode()
            assert "was deleted, and you were signed out" in page
            assert f'<p class="notice" role="status"{_FOCUSED}>' in page
            continue
        said = f'<p class="notice" role="status"{_FOCUSED}>{_CONFIRMED[action]}</p>'
        page = world.page_text()
        assert said in page, action
        assert page.count(" autofocus") == 1, action
        assert "<title>Installation settings</title>" in page
        assert FAKE_KEY not in page
        assert 'class="notice"' not in world.page_text(), action
    assert world.app.sessions.get(world.cookie) is None


def test_a_cleared_cap_is_confirmed_as_cleared(tmp_path: Path) -> None:
    world = _signed_in(tmp_path)
    world.submit("cap", cap_usd="")
    assert "Daily cap cleared" in world.page_text()


def test_a_confirmation_waits_for_a_page_that_can_show_it(tmp_path: Path) -> None:
    world = _signed_in(tmp_path)
    world.submit("cap", cap_usd="5")
    world.github.repos_error = TimeoutError("timed out")
    assert "Daily cap set" not in world.page_text()
    assert "Daily cap set" in world.page_text()


def test_a_head_request_does_not_use_up_the_confirmation(tmp_path: Path) -> None:
    world = _signed_in(tmp_path)
    world.submit("cap", cap_usd="5")
    assert world.app.head("/settings", "", world.cookie, "1.2.3.4").status == 200
    assert "Daily cap set" in world.page_text()


def test_two_refused_limits_say_once_that_nothing_was_changed(tmp_path: Path) -> None:
    refused = _signed_in(tmp_path).submit("limits", ceiling_usd="x", wall_s="90m")
    page = refused.body.decode()
    assert page.count("Nothing was changed") == 1
    assert (f"{CEILING_REFUSED}; {WALL_REFUSED}. Nothing was changed</p>") in page


def _tag_of(page: str, name: str) -> str:
    """The start tag of the page's one field with this name."""
    (tag,) = re.findall(rf'<(?:input|select)[^>]* name="{name}"[^>]*>', page)
    return str(tag)


@pytest.mark.parametrize(
    ("action", "form", "fields"),
    [
        ("consent", {}, ["acknowledge"]),
        ("cap", {"cap_usd": "5.255"}, ["cap_usd"]),
        ("limits", {"ceiling_usd": "x", "wall_s": "900"}, ["ceiling_usd"]),
        ("limits", {"ceiling_usd": "5", "wall_s": "90m"}, ["wall_s"]),
        ("limits", {"ceiling_usd": "x", "wall_s": "90m"}, ["ceiling_usd", "wall_s"]),
        ("tier-floor", {"tier_floor": "x"}, ["tier_floor"]),
        ("mode-cap", {"mode_cap": "x"}, ["mode_cap"]),
        ("credentials", {}, ["base_url", "key", "model"]),
        ("credentials", {"base_url": GOOD_ENDPOINT, "key": FAKE_KEY}, ["model"]),
        ("credentials", {**_GOOD, "base_url": "http://h.example"}, ["base_url"]),
        ("credentials", {**_GOOD, "model": UNKNOWN_MODEL}, ["model"]),
        ("credentials", {**_GOOD, "key": "sk-with a space"}, ["key"]),
        ("credentials", {**_GOOD, "key": "too many requests"[:12]}, ["key"]),
        ("delete", {"confirm": "delete"}, ["confirm"]),
    ],
)
def test_a_refusal_is_beside_the_field_it_is_about(
    tmp_path: Path, action: str, form: dict[str, str], fields: list[str]
) -> None:
    world = _signed_in(tmp_path)
    csrf = world.csrf()
    if action == "credentials":
        world.submit("consent", acknowledge="1")
        world.page_text()
    refused = world.app.post(
        f"/settings/{action}", {"csrf": csrf, **form}, world.cookie, "1.2.3.4"
    )
    page = refused.body.decode()
    assert refused.status == 400
    assert "<title>Error: Installation settings</title>" in page
    assert re.findall(r'<p class="field-error" id="(.+?)-error">[^<]+</p>', page) == (
        fields
    )
    assert page.count('aria-invalid="true"') == len(fields)
    assert page.count(" autofocus") == 1
    assert " autofocus" in _tag_of(page, fields[0])
    for name in fields:
        assert 'aria-invalid="true"' in _tag_of(page, name)
        assert f'aria-describedby="{name}-error"' in _tag_of(page, name)
    assert form.get("key", FAKE_KEY) not in page
