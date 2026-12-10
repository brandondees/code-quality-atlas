# SPDX-License-Identifier: MIT
"""Wait for the running webhook service to go idle before a deploy (#1142).

``fly.service.toml`` runs this as the deploy's ``release_command``: Fly
starts it on a temporary Machine with the new image, before any Machine
is replaced, and the release goes on only once it exits 0. It polls the
running release's ``/status`` until nothing is running or posting, so the
deploy lands between reviews instead of throwing one away.

It never fails the deploy. Every outcome exits 0, and a line on stderr
names which one it was:

- ``idle``: the service reported nothing in flight.
- ``timed out``: the service stayed busy for the whole wait. The deploy
  goes on, and the old release's stop drains what it can
  (``service.SHUTDOWN_DRAIN_S``) before it cancels the rest.
- ``no status``: the old release has no ``/status`` (a 404, from a
  release that predates it), or the service could not be read after
  ``_READ_ATTEMPTS`` tries in a row. A service that is down has no
  review to lose; one that cannot be read is not held up on.

Only bad arguments exit 2.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence

DEFAULT_TIMEOUT_S = 1800.0
DEFAULT_INTERVAL_S = 15.0
_READ_TIMEOUT_S = 10.0
_READ_ATTEMPTS = 3


class _NoStatus(Exception):
    """The service answered, and has no ``/status`` route."""


def fetch_status(url: str) -> dict[str, object]:
    """One GET of ``url``; the decoded JSON object."""
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=_READ_TIMEOUT_S) as response:
            raw = response.read(4096)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise _NoStatus from exc
        raise
    body = json.loads(raw.decode("utf-8"))
    if not isinstance(body, dict):
        raise TypeError("the status body is not a JSON object")
    return body


def wait_for_idle(
    url: str,
    timeout_s: float,
    interval_s: float,
    *,
    fetch: Callable[[str], dict[str, object]] = fetch_status,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
) -> str:
    """Poll ``url`` until the service is idle or ``timeout_s`` passes.

    Returns the outcome: ``idle``, ``timed out`` or ``no status``."""
    deadline = clock() + timeout_s
    failures = 0
    reported = ""
    while True:
        try:
            body = fetch(url)
        except _NoStatus:
            log(f"atlas-reviewer: wait-idle: no status at {url}; deploying now")
            return "no status"
        except Exception as exc:  # noqa: BLE001 -- any read failure counts the same
            failures += 1
            if failures >= _READ_ATTEMPTS:
                log(
                    f"atlas-reviewer: wait-idle: no status at {url} after"
                    f" {failures} tries ({type(exc).__name__}); deploying now"
                )
                return "no status"
        else:
            failures = 0
            if body.get("idle") is True:
                log("atlas-reviewer: wait-idle: idle; deploying now")
                return "idle"
            summary = (
                f"running {body.get('running', '?')},"
                f" posting {body.get('posting', '?')},"
                f" queued {body.get('queued', '?')}"
            )
            if summary != reported:
                log(f"atlas-reviewer: wait-idle: busy ({summary}); waiting")
                reported = summary
        remaining = deadline - clock()
        if remaining <= 0:
            log(
                f"atlas-reviewer: wait-idle: still busy after {timeout_s:.0f}s;"
                " deploying now, and the stop drains what it can"
            )
            return "timed out"
        sleep(min(interval_s, remaining))


def _positive(text: str) -> float:
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="atlas-reviewer wait-idle",
        description="Wait for the webhook service to go idle before a deploy.",
    )
    parser.add_argument("--url", required=True, help="the service's /status URL")
    parser.add_argument("--timeout", type=_positive, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--interval", type=_positive, default=DEFAULT_INTERVAL_S)
    args = parser.parse_args(argv)
    if not args.url.startswith("https://"):
        parser.error("--url must be an https URL")
    wait_for_idle(args.url, args.timeout, args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
