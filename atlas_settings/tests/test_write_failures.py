# SPDX-License-Identifier: MIT
"""The two write paths whose store can fail *between* the load and the
write: a store that reads but cannot write (the disk filled, the
directory went read-only) refuses the credentials save and the other
writes with the store's reason, and the gate's own GitHub read failing
mid-write refuses with the check-failed phrase."""

from pathlib import Path

import pytest

from atlas_reviewer.installation_store import (
    CHANGE_NOT_CONFIRMED,
    ChangeNotConfirmedError,
    InstallationRecord,
    InstallationStoreError,
)
from atlas_settings.phrases import GITHUB_CHECK_FAILED, STORE_REFUSED_PREFIX

from .harness import (
    GOOD_VALUES,
    build_world,
    sign_in,
)


class StoreBrokenOnWrite:
    """A store that reads fine and fails every write — the shape a full
    disk or a read-only directory produces."""

    configured = True
    broken_reason = ""

    def __init__(self, inner: object) -> None:
        self._inner = inner

    def load(self, installation: str) -> InstallationRecord | None:
        return self._inner.load(installation)  # type: ignore[attr-defined]

    def store_credentials(
        self, installation: str, base_url: str, key: str, model: str
    ) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def revoke_credentials(self, installation: str) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def set_cap(self, installation: str, cap_usd: object) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def set_review_limits(
        self, installation: str, ceiling_usd: object, wall_s: object
    ) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def set_tier_floor(self, installation: str, floor: object) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def set_review_mode_cap(self, installation: str, cap: object) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def record_consent(
        self, installation: str, at: object = None
    ) -> InstallationRecord:
        raise InstallationStoreError("the installation record could not be written")

    def delete(self, installation: str) -> None:
        raise InstallationStoreError("the installation record could not be deleted")


def test_a_store_that_cannot_write_refuses_the_credentials_save(
    tmp_path: Path,
) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    world.submit("consent", acknowledge="1")
    csrf = world.csrf()
    world.app.store = StoreBrokenOnWrite(world.app.store)  # type: ignore[assignment]
    for action in world.app.actions():
        response = world.app.post(
            f"/settings/{action}",
            {"csrf": csrf, **GOOD_VALUES[action]},
            world.cookie,
            "1.2.3.4",
        )
        assert response.status == 503, (action, response.status)
        assert "could not be" in response.body.decode()


def test_the_gate_read_failing_mid_write_refuses_fail_closed(
    tmp_path: Path,
) -> None:
    world = build_world(tmp_path)
    sign_in(world)
    csrf = world.csrf()
    # The coverage read alone fails: the admin check passes, and the
    # gate's own fail-closed path is what answers.
    world.github.repos_error = TimeoutError("timed out")
    response = world.app.post(
        "/settings/cap", {"csrf": csrf, "cap_usd": "5"}, world.cookie, "1.2.3.4"
    )
    assert response.status == 502
    assert GITHUB_CHECK_FAILED in response.body.decode()
    assert world.app.store.load("42") is None


def test_a_change_the_disk_did_not_confirm_is_told_as_applied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #1406: the record is replaced and only its directory's sync
    fails, so nothing was refused, and the audit line is written."""
    world = build_world(tmp_path)
    sign_in(world)

    def unsynced(_path: Path) -> None:
        raise ChangeNotConfirmedError(CHANGE_NOT_CONFIRMED)

    monkeypatch.setattr("atlas_reviewer.installation_store._sync_dir", unsynced)
    response = world.submit("cap", cap_usd="5")
    page = response.body.decode()
    assert response.status == 500
    assert "the change was applied" in page
    assert STORE_REFUSED_PREFIX not in page
    assert len(world.app.audit.entries("42", "set-cap")) == 1
    # A delete that landed ends the session, confirmed or not.
    deleted = world.submit("delete", confirm="DELETE")
    assert "the change was applied" in deleted.body.decode()
    assert world.app.sessions.get(world.cookie) is None
