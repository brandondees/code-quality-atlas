# SPDX-License-Identifier: MIT
"""The oversized-diff fixture (Q26, the parity gate's requirement 2): a
generated pull request whose diff is sized against a model window the
test names, and a scripted reader that pages through it the way the lens
instructions ask, behind a window of that size.

Nothing here names a model. A window is a token count and a
bytes-per-token density; the pull request is generated to a multiple of
that window, so the same fixture measures a 50,000-token window and a
1,000,000-token one. The bridge runs for real through `LocalSprites`,
and the input bound is the production `InputTokenMeter` over the
production message serialization, so what stops a read here is what
would stop it live, minus the tokenizer.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal

from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.budget import InputTokenMeter
from atlas_reviewer.lens_loop import (
    AssistantCalls,
    FinalReply,
    ModelTurn,
    ToolCalls,
    ToolRequest,
    ToolResults,
    TurnRequest,
)
from atlas_reviewer.limit_stop import LimitRefused, hit
from atlas_reviewer.tool_model import _messages

from .helpers import HEAD, OLD, source_tarball

TOP = "example-org-example-app-abc1234"
# The densest prompt the 2026-11-13 live trials recorded
# (`InputTokenMeter.bound`'s docstring): the most tokens a byte of
# conversation has been seen to cost, so the tightest honest window.
BYTES_PER_TOKEN = 2.47
COST = Decimal("0.01")

_NEXT_PAGE = re.compile(r"next page at offset (\d+)")
_LINE = "    total_{n:06d} = ledger.settle(account_{n:06d}, amount_{n:06d})\n"


@dataclass(frozen=True)
class OversizedPr:
    """A pull request that adds `files` new files of equal size. `diff` is
    the unified diff a host would serve for it; the bridge computes its
    own from the two trees."""

    trees: SourceTrees
    head_tarball: bytes
    diff: str
    changed: frozenset[str]

    @property
    def diff_bytes(self) -> int:
        return len(self.diff.encode())


def oversized_pr(diff_bytes: int, files: int = 8) -> OversizedPr:
    """A pull request whose diff is at least `diff_bytes` bytes, spread
    evenly over `files` added files. Every line is distinct, so no page
    of the diff repeats another."""
    line_bytes = len(_LINE.format(n=0)) + 1  # the diff's leading "+"
    lines_each = math.ceil(diff_bytes / files / line_bytes)
    head: dict[str, bytes] = {"README.md": b"example app\n"}
    sections: list[str] = []
    for index in range(files):
        path = f"ledger/part_{index:03d}.py"
        start = index * lines_each
        body = "".join(_LINE.format(n=start + n) for n in range(lines_each))
        head[path] = body.encode()
        added = "".join(f"+{line}\n" for line in body.splitlines())
        sections.append(
            f"diff --git a/{path} b/{path}\n"
            "new file mode 100644\n"
            "index 0000000..1111111\n"
            "--- /dev/null\n"
            f"+++ b/{path}\n"
            f"@@ -0,0 +1,{lines_each} @@\n"
            f"{added}"
        )
    base = {"README.md": head["README.md"]}
    head_tarball = source_tarball(head, TOP)
    return OversizedPr(
        SourceTrees(source_tarball(base, TOP), head_tarball, OLD, HEAD),
        head_tarball,
        "".join(sections),
        frozenset(path for path in head if path != "README.md"),
    )


@dataclass
class WindowedReader:
    """A scripted lens behind a context window. It reads every changed
    file's diff a page at a time, `pages_per_turn` calls to a turn,
    following each truncated page's next offset, then gives a final reply
    with no findings; any controller nudge is answered by finalizing.

    The window is enforced where the live adapter enforces it: pricing a
    request raises `LimitRefused` for `max_input_tokens` when the
    production meter's bound for that request passes the input cap, and a
    served turn reports the request's bytes at `bytes_per_token` as its
    `prompt_tokens`. `peak_bound` is the largest bound any priced request
    reached, refused ones included. It names its input room and a bound
    for a request the way the live adapter does, so the loop's page mask
    (D1085) runs against it; `requests` keeps each served request."""

    paths: tuple[str, ...]
    lens: str
    digest: str
    context_tokens: int
    output_tokens: int = 16_000
    bytes_per_token: float = BYTES_PER_TOKEN
    pages_per_turn: int = 4
    name: str = "windowed-reader"
    peak_bound: int = 0
    turns: int = 0
    requests: list[TurnRequest] = field(default_factory=list)
    _meter: InputTokenMeter = field(default_factory=InputTokenMeter)
    _next: dict[str, int | None] = field(default_factory=dict)
    _noted: int = 0

    @property
    def input_cap(self) -> int:
        return self.context_tokens - self.output_tokens

    def prefix_room_tokens(self) -> int:
        return self.input_cap

    def _bytes(self, request: TurnRequest, upto: int | None = None) -> int:
        cut = request if upto is None else _cut(request, upto)
        return len(json.dumps(_messages(cut, False)))

    def _bound(self, request: TurnRequest) -> tuple[int, str]:
        return self._meter.bound(
            self._bytes(request),
            self._bytes(request, self._meter.sent_messages),
            len(request.messages),
        )

    def input_tokens_bound(self, request: TurnRequest) -> int:
        return self._bound(request)[0]

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        if len(request.messages) < self._meter.sent_messages:
            self._meter.reset()
        bound, note = self._bound(request)
        self.peak_bound = max(self.peak_bound, bound)
        if bound > self.input_cap:
            raise LimitRefused(
                hit("max_input_tokens", self.input_cap, f"{bound} ({note})")
            )
        return COST

    def output_tokens_within(self, request: TurnRequest, budget_usd: Decimal) -> int:
        return 0

    def turn(self, request: TurnRequest) -> ModelTurn:
        self.turns += 1
        self.requests.append(request)
        self._meter.observe(
            math.ceil(self._bytes(request) / self.bytes_per_token),
            len(request.messages),
        )
        if len(request.messages) == 1:
            self._next = dict.fromkeys(self.paths, 0)
            self._noted = 0
        nudged = self._note(request)
        pending = [(p, o) for p, o in self._next.items() if o is not None]
        if nudged or not pending:
            return FinalReply(
                json.dumps(
                    {"lens": self.lens, "body_sha256": self.digest, "findings": []}
                ),
                COST,
            )
        calls = tuple(
            ToolRequest("diff_file", {"path": path, "offset": offset})
            for path, offset in pending[: self.pages_per_turn]
        )
        return ToolCalls(calls, COST)

    def _note(self, request: TurnRequest) -> bool:
        """Fold the tool results not yet seen into the page chains; True
        when the conversation ends on a controller turn (a nudge)."""
        messages = request.messages
        calls: tuple[ToolRequest, ...] = ()
        for message in messages[self._noted :]:
            if isinstance(message, AssistantCalls):
                calls = message.calls
            elif isinstance(message, ToolResults):
                for call, result in zip(calls, message.results, strict=True):
                    # The controller's own line: the result's first, or
                    # its second when the result is fenced.
                    if result.startswith(
                        "[controller] This diff_file call was not run"
                    ):
                        # Deferred (D1091): nothing was read, so the
                        # chain stays where it was and is asked again.
                        continue
                    head = "\n".join(result.split("\n", 2)[:2])
                    page = _NEXT_PAGE.search(head) if ": ok" in head else None
                    self._next[call.args["path"]] = (
                        int(page.group(1)) if page is not None else None
                    )
        self._noted = len(messages)
        return len(messages) > 1 and not isinstance(messages[-1], ToolResults)


def _cut(request: TurnRequest, upto: int) -> TurnRequest:
    """`request` with only its first `upto` messages, stopping before an
    assistant turn whose results would be cut off."""
    kept = list(request.messages[:upto])
    while kept and isinstance(kept[-1], AssistantCalls):
        kept.pop()
    return TurnRequest(request.system, tuple(kept), request.tools, request.prefix)
