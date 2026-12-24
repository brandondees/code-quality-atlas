# SPDX-License-Identifier: MIT
"""Ask GitHub whether the App is still installed, for the retention sweep.

The sweep (`installation_store.InstallationStore.sweep`) catches an
uninstall whose webhook the service missed. Age alone cannot tell one from
an installation that was set up once and is reviewed every day, and
deleting a tenant's key cannot be undone, so a record past the window is
deleted only on GitHub's own word that the installation is gone:
`GET /app/installations/{id}` with the App's JWT, answered 404.

A wrong App id or key could answer 404 for every installation, so `GET
/app` must first answer with the configured App's own id. Anything short
of that -- another status, a timeout, no App credentials -- is "cannot
tell", and the record is kept.
"""

from __future__ import annotations

import http.client
import json
from collections.abc import Callable

from atlas_reviewer.github_auth import API_URL
from atlas_reviewer.http import Transport
from atlas_reviewer.ports import BoundaryError

TIMEOUT_S = 10.0


class UninstallCheck:
    """`check(installation id)`: True when GitHub says the installation is
    gone, False when it says it is there, None when it cannot be told.
    `reason` then names why, never with an installation's values."""

    def __init__(
        self,
        transport: Transport,
        jwt: Callable[[], str],
        app_id: str,
        *,
        api_url: str = API_URL,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        self._transport = transport
        self._jwt = jwt
        self._app_id = app_id
        self._api = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._app_confirmed: bool | None = None
        self.reason = ""

    def __call__(self, installation: str) -> bool | None:
        if self._app_confirmed is None:
            self._app_confirmed = self._is_the_app()
        if not self._app_confirmed:
            return None
        answer = self._get(f"/app/installations/{installation}")
        if answer is None:
            # GitHub did not answer at all: the boot waits for one
            # timeout, not for one per record.
            self._app_confirmed = False
            return None
        status, _body = answer
        if status == 404:
            return True
        if status == 200:
            return False
        self.reason = f"GitHub answered HTTP {status} for the installation"
        return None

    def _is_the_app(self) -> bool:
        answer = self._get("/app")
        if answer is None:
            return False
        status, body = answer
        if status != 200:
            self.reason = f"GitHub answered HTTP {status} for the App itself"
            return False
        try:
            found = json.loads(body)
        except ValueError:
            found = None
        if not isinstance(found, dict) or str(found.get("id")) != self._app_id:
            self.reason = "GitHub did not confirm the configured App's id"
            return False
        return True

    def _get(self, path: str) -> tuple[int, bytes] | None:
        try:
            resp = self._transport.request(
                "GET",
                self._api + path,
                {
                    "Authorization": f"Bearer {self._jwt()}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "code-quality-atlas-reviewer",
                },
                None,
                self._timeout_s,
            )
        except (BoundaryError, OSError, http.client.HTTPException) as exc:
            # A reply that is not HTTP, or is cut short, is no answer either.
            self.reason = f"GitHub could not be asked ({type(exc).__name__})"
            return None
        return resp.status, resp.body
