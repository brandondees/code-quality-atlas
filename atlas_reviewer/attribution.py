"""Who is calling OpenRouter: the app, the deployment, and the repository.

OpenRouter files a request under an app only when it carries the
``HTTP-Referer`` header; without it the usage shows as "unknown"
(https://openrouter.ai/docs/app-attribution, fetched 2026-12-13).
``X-OpenRouter-Title`` names the app, and ``X-OpenRouter-App-Visibility:
hidden`` keeps the app out of the public rankings when the first request
creates it; the account's own analytics still show it.

The chat request body also takes ``user`` (a string the Activity and Logs
pages filter by), ``session_id`` (at most 256 characters; the Logs page's
Sessions tab groups by it) and ``metadata`` (at most 16 string pairs, keys
up to 64 characters, values up to 512)
(https://openrouter.ai/docs/api-reference/chat-completion, fetched
2026-12-13). ``user`` carries the deployment and the repository, because
it is the field the dashboard can filter by; ``metadata`` carries the
same facts one per key.

The deployment is ``ATLAS_DEPLOY_ENV`` when set, else Fly's
``FLY_APP_NAME`` (``atlas-reviewer-service``, ``atlas-reviewer-workers``),
else ``local``. Benchmark and eval scripts set ``ATLAS_DEPLOY_ENV``
(``bench``, ``eval``) to tell their runs apart."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

APP_URL = "https://github.com/brandondees/code-quality-atlas"
APP_TITLE = "code-quality-atlas"
ENV_DEPLOY_ENV = "ATLAS_DEPLOY_ENV"
FLY_APP_NAME = "FLY_APP_NAME"
LOCAL = "local"

SESSION_MAX_CHARS = 256
METADATA_VALUE_MAX_CHARS = 512
_LABEL_MAX_CHARS = 64
_UNSAFE = re.compile(r"[^A-Za-z0-9._/#:@-]")


def _label(raw: str, cap: int = _LABEL_MAX_CHARS) -> str:
    """``raw`` with every character a repo name, label or SHA does not
    use replaced by ``-``, cut to ``cap`` characters, so an odd setting
    cannot put free text into what OpenRouter records."""
    return _UNSAFE.sub("-", raw.strip())[:cap]


def deploy_env(env: Mapping[str, str]) -> str:
    for name in (ENV_DEPLOY_ENV, FLY_APP_NAME):
        value = _label(env.get(name, ""))
        if value:
            return value
    return LOCAL


@dataclass(frozen=True)
class Attribution:
    """The facts every OpenRouter request carries. ``repo`` and ``pr``
    are empty until the caller knows which pull request it reviews."""

    deploy: str = LOCAL
    command: str = ""
    repo: str = ""
    pr: int = 0
    head_sha: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str], command: str = "") -> Attribution:
        return cls(deploy=deploy_env(env), command=_label(command))

    def for_pull_request(self, repo: str, pr: int, head_sha: str = "") -> Attribution:
        return Attribution(
            deploy=self.deploy,
            command=self.command,
            repo=_label(repo, 140),
            pr=max(0, pr),
            head_sha=_label(head_sha, 40),
        )

    def headers(self) -> dict[str, str]:
        return {
            "HTTP-Referer": APP_URL,
            "X-OpenRouter-Title": APP_TITLE,
            # Only read when a request creates the app; ignored after.
            "X-OpenRouter-App-Visibility": "hidden",
        }

    def body_fields(self) -> dict[str, object]:
        """``user``, ``session_id`` and ``metadata`` for a chat request.
        A review's calls share one session, so the Sessions tab shows a
        review as one group."""
        user = f"{self.deploy}:{self.repo}" if self.repo else self.deploy
        metadata = {"app": APP_TITLE, "deploy": self.deploy}
        if self.command:
            metadata["command"] = self.command
        if self.repo:
            metadata["repo"] = self.repo
        if self.pr:
            metadata["pr"] = str(self.pr)
        if self.head_sha:
            metadata["head_sha"] = self.head_sha
        fields: dict[str, object] = {
            "user": user,
            "metadata": {
                key: value[:METADATA_VALUE_MAX_CHARS] for key, value in metadata.items()
            },
        }
        if self.repo and self.pr:
            session = f"{self.deploy}:{self.repo}#{self.pr}"
            if self.head_sha:
                session += f"@{self.head_sha[:12]}"
            fields["session_id"] = session[:SESSION_MAX_CHARS]
        return fields
