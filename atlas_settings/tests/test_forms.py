# SPDX-License-Identifier: MIT
"""The page's real forms, read from its HTML and sent as a browser would
send them: every write the app takes has its one form, and every form is
accepted as it stands (#1403)."""

from pathlib import Path

import pytest

from .harness import GOOD_VALUES, build_world, forms_on, sign_in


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
        f"/settings/{action}" for action in world.app.actions()
    }


def test_every_form_is_accepted_as_the_page_renders_it(tmp_path: Path) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    assert GOOD_VALUES.keys() == world.app.actions().keys()
    # In the table's order: the consent opens the credentials form, the
    # stored key the revoke form, and the delete ends the session.
    for action, values in GOOD_VALUES.items():
        response = world.submit(action, **values)
        assert response.status == 303, (action, response.body.decode())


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
