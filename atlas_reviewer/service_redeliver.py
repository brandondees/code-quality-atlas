# SPDX-License-Identifier: MIT
"""Ask GitHub to redeliver the webhooks the service missed.

While the service's Machine is down, GitHub's delivery fails: Fly's
proxy answers 5xx, or the connection fails. GitHub does not redeliver
a failed delivery on its own, so on 2026-12-10 a `/atlas review` comment
posted during a restart was never reviewed (plan
``docs/plans/2026-12-11-demand-scaled-review-workers.md``, slice 2).

A delivery can also fail while the service is up: a 503 with the inbox
full, a 500 when it cannot be written, a proxy error.

At boot, after the listener is up, and every ``EVERY_S`` from then on
(#1524), ``Redeliverer.run`` lists the App's webhook deliveries from the last ``LOOKBACK_S`` (``GET
/app/hook/deliveries``, App JWT), and for each delivery GUID with no
successful attempt whose newest attempt failed in a way a restart
explains -- no response (``status_code`` 0), 408, 429 or any 5xx -- asks
GitHub for one more attempt (``POST
/app/hook/deliveries/{id}/attempts``). A 4xx the service chose (a bad
signature, a body too large) is not retried: the same body would get the
same answer.

Each GUID is redelivered at most ``MAX_ATTEMPTS`` times across passes and
boots, counted in ``<state>/redelivered.json`` before each request, so a
delivery the service keeps failing cannot loop, nor can a pass that dies
midway forget what it asked for. A pass asks for at most ``MAX_PER_PASS``
redeliveries, oldest first; the next one takes up what is left. Admission is idempotent per head, so a redelivery of something
the service did admit (its 2xx lost on the way back) is a duplicate.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from atlas_reviewer.github_auth import API_URL, JWT_BACKDATE_S, JWT_LIFETIME_S, rs256
from atlas_reviewer.http import Transport, safe_url
from atlas_reviewer.ledger import make_private_dirs
from atlas_reviewer.ports import BoundaryError

LOOKBACK_S = 6 * 3600.0
MAX_ATTEMPTS = 2
MAX_PER_PASS = 50
EVERY_S = 3600.0
MAX_PAGES = 20
STATE_FILE = "redelivered.json"
_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')
_TRANSIENT = frozenset({0, 408, 429})
_AUTH_REFUSED = frozenset({401, 403})


@dataclass(frozen=True)
class Delivery:
    id: int
    guid: str
    delivered_at: float
    status_code: int
    event: str


@dataclass(frozen=True)
class Report:
    listed: int
    asked: tuple[Delivery, ...]
    refused: tuple[tuple[Delivery, int], ...]
    capped: int
    # True when the listing stopped at MAX_PAGES before reaching the
    # window's start: older failures in the window were not seen.
    truncated: bool = False


def transient(status_code: int) -> bool:
    """A failure a restart or overload explains: no response, a timeout,
    busy, or any 5xx."""
    return status_code in _TRANSIENT or 500 <= status_code <= 599


def to_redeliver(
    deliveries: Sequence[Delivery],
    since: float,
    attempts: Mapping[str, int],
    *,
    max_attempts: int = MAX_ATTEMPTS,
) -> list[Delivery]:
    """The newest attempt of each GUID that never succeeded, whose newest
    attempt failed transiently after ``since``, and that has had fewer
    than ``max_attempts`` redeliveries from here. Oldest first, so the
    queue sees them in the order GitHub sent them."""
    newest: dict[str, Delivery] = {}
    succeeded: set[str] = set()
    for item in deliveries:
        if 200 <= item.status_code <= 399:
            succeeded.add(item.guid)
        current = newest.get(item.guid)
        if current is None or (item.delivered_at, item.id) > (
            current.delivered_at,
            current.id,
        ):
            newest[item.guid] = item
    picked = [
        item
        for guid, item in newest.items()
        if guid not in succeeded
        and item.delivered_at >= since
        and transient(item.status_code)
        and attempts.get(guid, 0) < max_attempts
    ]
    return sorted(picked, key=lambda d: (d.delivered_at, d.id))


def app_jwt(app_id: str, private_key: str, now: float) -> str:
    stamp = int(now)
    claims = {
        "iat": stamp - JWT_BACKDATE_S,
        "exp": stamp + JWT_LIFETIME_S,
        "iss": app_id,
    }
    try:
        return rs256(claims, private_key)
    except Exception as exc:  # noqa: BLE001 -- key errors must not echo the key
        raise BoundaryError(
            f"could not sign the GitHub App JWT ({type(exc).__name__})"
        ) from None


class Redeliverer:
    def __init__(
        self,
        transport: Transport,
        jwt: Callable[[], str],
        state_dir: Path,
        *,
        clock: Callable[[], float] = time.time,
        api_url: str = API_URL,
        lookback_s: float = LOOKBACK_S,
        max_per_pass: int = MAX_PER_PASS,
        timeout_s: float = 15.0,
    ) -> None:
        self._transport = transport
        self._jwt = jwt
        self._state = state_dir / STATE_FILE
        self._clock = clock
        self._api = api_url.rstrip("/")
        self._lookback_s = lookback_s
        self._max = max_per_pass
        self._timeout_s = timeout_s

    def run(self) -> Report:
        now = self._clock()
        since = now - self._lookback_s
        deliveries, truncated = self._list(since)
        records = self._load(since)
        picked = to_redeliver(
            deliveries, since, {guid: count for guid, (count, _at) in records.items()}
        )
        capped = max(len(picked) - self._max, 0)
        asked: list[Delivery] = []
        refused: list[tuple[Delivery, int]] = []
        for item in picked[: self._max]:
            # Counted before the request, and whether or not GitHub accepts
            # it: a pass that dies midway, and a refusal on every pass, both
            # stop after MAX_ATTEMPTS. A count that cannot be saved asks for
            # nothing. An authentication refusal (401, 403) says nothing
            # about the delivery, so it gets its chance back.
            before = records.get(item.guid)
            records[item.guid] = ((before[0] if before else 0) + 1, now)
            self._save(records)
            status = self._redeliver(item.id)
            if status in _AUTH_REFUSED:
                if before is None:
                    del records[item.guid]
                else:
                    records[item.guid] = before
                self._save(records)
            if status == 202:
                asked.append(item)
            else:
                refused.append((item, status))
        return Report(len(deliveries), tuple(asked), tuple(refused), capped, truncated)

    def _headers(self) -> dict[str, str]:
        # A fresh JWT per request: a slow pass of many requests must not
        # outlive one token's 9-minute lifetime.
        return {
            "Authorization": f"Bearer {self._jwt()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "code-quality-atlas-reviewer",
        }

    def _list(self, since: float) -> tuple[list[Delivery], bool]:
        """The deliveries back to ``since``, and whether MAX_PAGES cut the
        listing short of it."""
        url: str | None = f"{self._api}/app/hook/deliveries?per_page=100"
        out: list[Delivery] = []
        for _page in range(MAX_PAGES):
            if url is None:
                return out, False
            resp = self._transport.request(
                "GET", url, self._headers(), None, self._timeout_s
            )
            if resp.status != 200:
                raise BoundaryError(
                    f"listing webhook deliveries: HTTP {resp.status}"
                    f" for {safe_url(url)}"
                )
            page = _parse_page(resp.body)
            out.extend(page)
            # Newest first: once a page reaches past the window, stop.
            if not page or min(d.delivered_at for d in page) < since:
                return out, False
            url = _next_link(resp.header("Link"), self._api)
        return out, url is not None

    def _redeliver(self, delivery_id: int) -> int:
        url = f"{self._api}/app/hook/deliveries/{delivery_id}/attempts"
        try:
            resp = self._transport.request(
                "POST", url, self._headers(), b"", self._timeout_s
            )
        except BoundaryError:
            return 0
        return resp.status

    def _load(self, since: float) -> dict[str, tuple[int, float]]:
        """Each GUID's redelivery count and when it was last asked for,
        for GUIDs asked for inside the window or the one before it: the
        attempt asked for is itself a delivery, a little newer than its
        record, and must not outlive its count. An unreadable file is an
        empty record: at worst one GUID gets MAX_ATTEMPTS more."""
        try:
            raw = json.loads(self._state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        guids = raw.get("guids") if isinstance(raw, dict) else None
        if not isinstance(guids, dict):
            return {}
        kept: dict[str, tuple[int, float]] = {}
        for guid, record in guids.items():
            if not isinstance(record, dict):
                continue
            count, at = record.get("count"), record.get("at")
            if (
                isinstance(count, int)
                and not isinstance(count, bool)
                and isinstance(at, (int, float))
                and not isinstance(at, bool)
                and at >= since - self._lookback_s
            ):
                kept[guid] = (count, float(at))
        return kept

    def _save(self, records: Mapping[str, tuple[int, float]]) -> None:
        make_private_dirs(self._state.parent)
        tmp = self._state.with_name(self._state.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "guids": {
                        guid: {"count": count, "at": at}
                        for guid, (count, at) in records.items()
                    }
                },
                handle,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self._state)


def start_after(
    redeliverer: Redeliverer | None,
    log: Callable[[str], None],
    *,
    delay_s: float = 5.0,
    every_s: float = EVERY_S,
    stop: threading.Event | None = None,
) -> threading.Thread | None:
    """Run a pass on a daemon thread after ``delay_s``, so the listener is
    up before GitHub's redeliveries arrive, and another every ``every_s``
    until ``stop`` is set (without a ``stop``, only the first). A failure is
    logged, never raised: the service does not depend on a pass. The first
    pass is always logged, a later one only when it has something to say."""
    if redeliverer is None:
        log(
            "atlas-reviewer: the redelivery pass is off (no App credentials,"
            " or ATLAS_SERVICE_REDELIVER=off): a delivery missed while the"
            " service was down or busy stays missed"
        )
        return None

    def one_pass(first: bool) -> None:
        try:
            report = redeliverer.run()
        except (BoundaryError, OSError, ValueError) as exc:
            log(f"atlas-reviewer: redelivery pass failed: {exc}")
            return
        if not (first or report.asked or report.refused or report.truncated):
            return
        log(
            f"atlas-reviewer: redelivery pass: {report.listed} delivery(ies)"
            f" listed, {len(report.asked)} redelivered"
            + "".join(
                f"; {item.event} {item.guid} (was {item.status_code})"
                for item in report.asked
            )
            + "".join(
                f"; {item.guid} refused HTTP {status}"
                for item, status in report.refused
            )
            + (f"; {report.capped} left for the next pass" if report.capped else "")
            + (
                f"; listing stopped at {MAX_PAGES} pages, older failures unseen"
                if report.truncated
                else ""
            )
        )

    ended = stop if stop is not None else threading.Event()

    def run() -> None:
        if ended.wait(delay_s):
            return
        one_pass(first=True)
        while stop is not None and not ended.wait(every_s):
            one_pass(first=False)

    thread = threading.Thread(target=run, name="atlas-redeliver", daemon=True)
    thread.start()
    return thread


def _parse_page(raw: bytes) -> list[Delivery]:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise BoundaryError("webhook deliveries returned non-JSON") from None
    if not isinstance(data, list):
        raise BoundaryError("webhook deliveries returned a non-list")
    out: list[Delivery] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            delivered = datetime.fromisoformat(str(item["delivered_at"]))
            if delivered.tzinfo is None:
                delivered = delivered.replace(tzinfo=UTC)
            ident, guid, code = item["id"], item["guid"], item["status_code"]
        except (KeyError, ValueError):
            continue
        if (
            isinstance(ident, bool)
            or not isinstance(ident, int)
            or not isinstance(guid, str)
            or isinstance(code, bool)
            or not isinstance(code, int)
        ):
            continue
        out.append(
            Delivery(
                ident, guid, delivered.timestamp(), code, str(item.get("event", ""))
            )
        )
    return out


def _next_link(header: str | None, api: str) -> str | None:
    if not header:
        return None
    match = _NEXT.search(header)
    if match is None:
        return None
    url = match.group(1)
    # Follow only a link back to the same API host.
    return url if url.startswith(api + "/") else None
