# SPDX-License-Identifier: MIT
"""Secret redaction for untrusted text, and secret detection for
repository content. Pure: no I/O.

Redaction applies to text that can carry runtime secrets the repository
does not hold: CI logs, artifacts, runner output, PR and issue text, and
anything quoted into the published draft. The PR diff is not redacted
(D33): what it holds is already committed, so `detect_secrets` reports
possible secrets in it by pattern and line, and never removes text.

`RedactedText`'s constructor rejects callers other than `redact()` and
`tail()`, so a field typed `RedactedText` (every untrusted input a prompt
accepts) is not filled by accident. That guards against mistakes, not
deliberate bypass: `dataclasses.replace`, `copy` and the module's private
token all get past it. The patterns are best-effort, not a guarantee: a
secret in a format listed nowhere below still passes through, which is why
the controller also scrubs the exact values of its own credentials, in the
encodings a log may carry them in (base64, hex, percent and JSON escaping).
"""

from __future__ import annotations

import base64
import json
import re
from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from urllib.parse import quote

_MINT = object()
_MIN_KNOWN_SECRET_LEN = 8
TRUNCATION_MARKER = "\n[... truncated by atlas_reviewer ...]\n"
TRUNCATION_MARKER_CHARS = len(TRUNCATION_MARKER)
"""The characters a truncated build appends after its cap (`_truncate`),
which every byte bound built on a capped block must count. The shared
home for the sizing arithmetic (D73's round-1 review): `cli` and
`ci_block` both derive their budgets from these two figures, so the
derived formula lives here once."""

MIN_FIT_CHARS = 4 + TRUNCATION_MARKER_CHARS
"""The smallest input room a provably-fitting block can fill: one
worst-case UTF-8 character (four bytes) plus the truncation marker. A
room below this cannot hold any block, and the omit-whole gate fires."""

_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_KEY_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
_KEY_BASE64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_KEY_HEADER = re.compile(r"\b(?:Proc-Type|DEK-Info|Comment):")
_KEY_LINE_MIN = 16
_KEY_RUN = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_TEMPLATE = re.compile(r"[{}$<>\s]|%s|\.\.\.|\[REDACTED")
# An unquoted value that cannot be an identifier: a digit or punctuation
# such as the hyphens of a passphrase, so `token = token_source` is code.
_LOOSE_VALUE = re.compile(
    r"(?=[^\s\"']*[0-9+/=~!@#%^&*-])(?=[^\s\"']*[A-Za-z])[A-Za-z0-9_+/=~!@#%^&*-]{8,}"
)
_QUOTING = re.compile(r"^[\"'`(]+|(?:\\n|[\"'`,;)\\])+$")
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("model-key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("aws-key-id", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    # Vendor credentials with a fixed, documented prefix and a body long or
    # constrained enough that ordinary code and prose do not match. Each
    # one is a pattern a review would otherwise leave to a lens noticing
    # the value by eye. Test-mode keys (Stripe `sk_test_`) are left out:
    # they reach no live account.
    ("stripe-key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])")),
    ("gitlab-token", re.compile(r"\bgl(?:pat|dt|rt|ptt)-[A-Za-z0-9_-]{20,}")),
    ("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("pypi-token", re.compile(r"\bpypi-AgE[A-Za-z0-9_-]{50,}")),
    ("huggingface-token", re.compile(r"\bhf_[A-Za-z]{34,}\b")),
    (
        "sendgrid-key",
        re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])"),
    ),
    ("shopify-token", re.compile(r"\bshp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}\b")),
    ("digitalocean-token", re.compile(r"\bdo[opr]_v1_[a-f0-9]{64}\b")),
    ("databricks-token", re.compile(r"\bdapi[a-f0-9]{32}(?:-\d)?\b")),
    ("fly-token", re.compile(r"\b(?:fm1[ar]|fm2|fo1)_[A-Za-z0-9+/=_-]{40,}")),
    (
        "azure-storage-key",
        re.compile(r"AccountKey=[A-Za-z0-9+/]{86}=="),
    ),
    ("age-secret-key", re.compile(r"\bAGE-SECRET-KEY-1[0-9A-Z]{58}\b")),
    (
        "chat-webhook",
        re.compile(
            r"https://(?:hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/"
            r"[A-Za-z0-9]{20,}|discord(?:app)?\.com/api/webhooks/\d+/"
            r"[A-Za-z0-9_-]{60,})"
        ),
    ),
    # The controller's Sprites credential, in the shape the operator
    # confirmed the deployed token has: four slash-separated segments,
    # `<org slug>/<numeric org id>/<token id>/<secret>`, every segment
    # `[A-Za-z0-9_-]` and only the second all digits, and the secret
    # carrying at least one digit, which an ordinary four-segment path
    # such as `repos/<id>/issues/comments` does not. The CLI docs'
    # example `my-org/token-id/secret` shows the same shape without the
    # numeric id. The match may not start after a `/`, `.`, `-` or `_` --
    # where a URL path's segments begin -- so a link whose path happens
    # to fit the shape is not flagged (review round 2 of PR #687,
    # Minor 1); a bare relative path at the start of a line still is,
    # which no boundary can distinguish from a token. Issue #663;
    # re-grounded in review round 1 of PR #687, which found the first
    # draft's literal `org/` anchor matched no real token and flagged
    # the `w3.org` XML-schema namespace instead.
    (
        "sprites-token",
        re.compile(
            r"(?<![A-Za-z0-9_./-])[A-Za-z0-9_-]{1,40}/\d{1,12}/"
            r"[A-Za-z0-9_-]{1,40}/(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{8,}"
        ),
    ),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*")),
)

# A JWT is found by taking each run of token characters and dots once and
# testing its dot-separated segments (`_jwt_spans`), so one glued to a name
# by `_` is found without a scan from every `eyJ`. GitHub's App installation
# tokens are `ghs_<app id>_<jwt>` since 2026
# (https://github.blog/changelog/2026-04-24-notice-about-upcoming-new-format-for-github-app-installation-tokens/).
_TOKEN_RUN = re.compile(r"[A-Za-z0-9_.-]{20,}")
_JWT_HEAD = re.compile(
    r"(?P<github>(?<![A-Za-z0-9_])ghs_\d{1,20}_)?(?(github)|(?<![A-Za-z0-9]))"
    r"eyJ(?=[A-Za-z0-9_-]{8})"
)
_JWT_SEGMENT_MIN = 8

# Shapes where only part of the match is the secret: the `value` group. The
# rest (a URL's scheme, user and host, a flag's name) is kept.
_URL_PASSWORD = re.compile(
    r"(?i)(?<![a-z0-9+.-])[a-z][a-z0-9+.-]{1,30}://"
    r"(?P<user>[^\s:/@?#\"'<>`]{0,128}):(?P<value>[^\s/?#\"'<>`]{1,256})@"
)
_BASIC_AUTH = re.compile(
    r"(?i)(?P<header>\bauthorization(?:\\{0,7}[\"'])?\s{0,8}[:=]\s{0,8}"
    r"(?:\\{0,7}[\"'])?)?"
    r"\bbasic\s{1,8}(?P<value>[A-Za-z0-9+/_-]{8,4096}={0,2})"
)
# What follows a flag without being the secret: Docker BuildKit's mount spec
# (`--secret id=npmrc,src=/root/.npmrc`), or a path to the file that holds it
# (`--private-key ~/.ssh/id_ed25519`). Base64 may begin with `/`, so an
# absolute path counts only when its first directory reads as a word.
_FLAG_REFERENCE = (
    r"(?!(?:id|type|src|source|env)=|"
    r"(?-i:~/|\.{1,2}/|/[A-Z]?[a-z][a-z._-]{1,30}/))"
)
_SECRET_FLAG = re.compile(
    r"(?i)(?<![\w-])--(?:[a-z0-9]{1,40}-){0,6}"
    r"(?:password|passwd|pwd|secret|token|api-?key|access-?key|private-?key)"
    r"(?:-key|-value)?[ \t]{1,8}"
    r"(?:(?P<quote>[\"'])(?=[^\"'\n]{8})|(?=[^\s\"']{0,256}[0-9+/=~!@#%^&*-])"
    r"(?=[^\s\"']{0,256}[a-z]))"
    rf"{_FLAG_REFERENCE}"
    r"(?P<value>(?(quote)[^\"'\n]{8,1024}|[^\s\"'`<$\[-][^\s\"'`]{7,1024}))"
)
# In documentation and local setups the password is a stand-in.
_STAND_IN_PASSWORDS = frozenset(
    ("password", "passwd", "secret", "changeme", "mypassword", "yourpassword")
)

# The name may carry `_`/`-`/`.`-joined prefixes and suffixes
# (`DB_PASSWORD`, `client_secret`, `AWS_SECRET_ACCESS_KEY`, `tokens`), a
# camelCase one on either side (`clientSecret`, `secretKey`, `JWTSecret`),
# or up to 16 capitals before an all-capitals keyword (`PGPASSWORD`,
# `ELASTICSEARCHPASSWORD`), and may be a quoted JSON/YAML key, escaped when
# the JSON is inside a string.
# `\b` alone cannot anchor it: `_` is a word character, so `OPENAI_API_KEY`
# has no boundary before `API`. The camelCase joints are matched
# case-sensitively, so `mytoken` and `secretary` stay ordinary words. The
# bounded repeats keep matching linear on adversarial logs (`a_a_a_...`).
_KEYWORD = (
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|credentials?)"
)
_CAMEL_PREFIX = (
    r"(?-i:[A-Za-z0-9]{0,40}[a-z0-9](?=[A-Z])|[A-Z]{1,40}(?=[A-Z][a-z])|"
    r"[A-Z]{1,16}(?=PASSWORD|PASSWD|PWD|SECRET|TOKEN|API_?KEY))"
)
# A camelCase name ending in one of these describes a secret, it does not
# hold one: `tokenCount`, `secretName`, `passwordField`.
_DESCRIBING_END = (
    r"(?:Count|Limit|Length|Size|Usage|Budget|Index|Name|Type|Kind|Field|Label|"
    r"Placeholder|Message|Error|Status|Url|URL|Uri|URI|Endpoint|Path|File|Ref|"
    r"Expiry|Expiration|Expires|ExpiresAt|ExpiresIn|Ttl|TTL|Policy|Pattern|Regex)"
)
_CAMEL_SUFFIX = (
    r"(?-i:(?![A-Za-z0-9]{0,40}" + _DESCRIBING_END + r"(?![A-Za-z0-9]))"
    r"[A-Z][A-Za-z0-9]{0,40})"
)
_ASSIGNMENT = re.compile(
    r"(?i)(?<![A-Za-z0-9])"
    r"(?P<name>(?:[A-Za-z0-9]{1,40}+[_.-]){0,6}"
    rf"(?P<before>(?=[A-Za-z0-9]{{2}}){_CAMEL_PREFIX})?{_KEYWORD}(?:(?P<tokens>(?<=token)s)|s)?"
    rf"(?P<after>{_CAMEL_SUFFIX})?"
    r"(?:[_.-][A-Za-z0-9]{1,40}){0,6}(?:\\{0,7}[\"'])?)"
    r"(?P<sep>\s*(?::\s*[A-Za-z_][\w.\[\]|, ]{0,200}?(?==))?(?::=|[:=])"
    # `class AccessToken:` opens a block: past a line end, a camelCase name
    # takes only a quoted value.
    r"(?(before)(?:[ \t]*|\s*(?=[\"']))|(?(after)(?:[ \t]*|\s*(?=[\"']))|\s*)))"
    r"(?:(?P<double>\")(?:[^\"\\\n]|\\.){8,}\"|(?P<single>')(?:[^'\\\n]|\\.){8,}'|"
    # A quote escaped one or more times: the value ends at the same run of
    # backslashes and quote, not inside a longer run (an escaped quote).
    r"(?P<escaped>(?P<run>\\{1,7})(?P<mark>[\"']))"
    r"(?:(?!(?<!\\)(?P=run)(?P=mark))(?:\\.|[^\"\\\n])){8,4096}(?P=escaped)|"
    r"(?P<opener>\\{1,7}[\"'](?=[^\s\"'\\]{8})|[\"']?)[^\s\"']{8,})"
)
# `known_secrets: tuple[str, ...]` is a type annotation, not a value; a
# value shaped like a subscripted type is left alone after a bare `:`.
_ANNOTATION = re.compile(r"[A-Za-z_][\w.]*\[[\w.\[\],|]*\]*,?")


@dataclass(frozen=True)
class RedactedText:
    text: str
    redaction_count: int
    truncated_from: int | None = None
    _mint: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._mint is not _MINT:
            raise TypeError("RedactedText can only be created by redact()")


def redact(
    raw: str,
    known_secrets: Sequence[str] = (),
    max_chars: int | None = None,
    flagged: Sequence[str] = (),
) -> RedactedText:
    """`flagged` are values `detect_secrets` found in repository content,
    scrubbed under their own label so published output never echoes them."""
    text, count = _scrub_known(raw, known_secrets)
    text, hits = _scrub_known(text, flagged, "possible-committed-secret")
    count += hits
    text, hits = _private_keys(text)
    count += hits
    text, hits = _jwts(text)
    count += hits
    for label, pattern in _PATTERNS:
        text, hits = pattern.subn(f"[REDACTED:{label}]", text)
        count += hits
    text, hits = _partial_shapes(text)
    count += hits
    text, hits = _assignments(text)
    count += hits
    cut = max_chars is not None and len(text) > max_chars
    return RedactedText(
        _truncate(text, max_chars), count, len(text) if cut else None, _MINT
    )


def tail(redacted: RedactedText, max_chars: int) -> RedactedText:
    """The last `max_chars` of already-redacted text, from the first whole
    line, or the end of a single line longer than the budget. Cutting after
    redaction keeps a block that straddles the cut (a private key)
    recognisable while it is scrubbed."""
    text = redacted.text
    if len(text) <= max_chars:
        return redacted
    start = len(text) - max(max_chars, 0)
    cut = text[start:]
    if start > 0 and text[start - 1] != "\n":
        newline = cut.find("\n")
        # Drop the partial line only when a whole line remains after it.
        # The last line of a log is usually the failure, so when that line
        # (with its trailing newline) is itself longer than the budget, keep
        # its truncated end rather than discarding it.
        if newline != -1 and newline < len(cut) - 1:
            cut = cut[newline + 1 :]
    return RedactedText(cut, redacted.redaction_count, len(text), _MINT)


@dataclass(frozen=True)
class Redactor:
    """`redact` bound to the controller's own credential values and to the
    values detected in the diff (`flagged`). `sources` are read on every
    call, so a token minted mid-review is scrubbed too."""

    known_secrets: tuple[str, ...] = ()
    sources: tuple[Callable[[], Sequence[str]], ...] = ()
    flagged: tuple[str, ...] = ()

    def __call__(self, raw: str, max_chars: int | None = None) -> RedactedText:
        dynamic = tuple(s for source in self.sources for s in source())
        return redact(raw, (*self.known_secrets, *dynamic), max_chars, self.flagged)


@dataclass(frozen=True)
class SecretHit:
    """A possible secret: the pattern that matched and its 1-based line in
    the scanned text. Never the value."""

    label: str
    line: int


ASSIGNMENT = "assignment"
"""The one label that names no vendor: a quoted or code-like value given to
a secret-looking name."""


@dataclass(frozen=True)
class SecretScan:
    """`values` exist only to scrub published output (`Redactor.flagged`);
    they are never rendered, and are left out of `repr`."""

    hits: tuple[SecretHit, ...]
    values: tuple[str, ...] = field(default=(), repr=False)


def detect_secrets(text: str) -> SecretScan:
    """Possible secrets in `text`, which is left unchanged. Each hit becomes
    a high-severity finding, so assignments are held to a stricter bar than
    redaction: a quoted literal that is not a template or prose, or an
    unquoted value that mixes letters and digits with no code punctuation
    (so `token = get_token()` is not a hit). A quoted value with whitespace
    is prose here (`secret = "please enter your secret"`) and is not
    reported, while `redact` still removes it: redaction covers runtime
    logs, where a passphrase with spaces must not survive and
    over-redaction is safe, and detection raises a finding, so it does
    not. A private-key marker with no key material after it is reported
    under its own label."""
    starts = [0, *(m.end() for m in re.finditer("\n", text))]
    found: dict[SecretHit, None] = {}
    values: list[str] = []

    def hit(label: str, pos: int, matched: Sequence[str]) -> None:
        found.setdefault(SecretHit(label, bisect_right(starts, pos)), None)
        values.extend(matched)

    for start, end, _ in _key_spans(text):
        material = _KEY_RUN.findall(text, start, end)
        # A diff's `+`/`-` line marker reads as base64, so keep the run
        # without it too: a model quoting the key will not include it.
        bare = [r.lstrip("+-") for r in material]
        hit(
            "private-key" if material else "private-key-marker",
            start,
            [*material, *(b for b in bare if len(b) >= _KEY_LINE_MIN)],
        )
    for start, end, label in _jwt_spans(text):
        hit(label, start, (text[start:end],))
    for label, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            hit(label, m.start(), (m.group(0),))
    for m in _URL_PASSWORD.finditer(text):
        if _is_committed_url_password(m):
            hit("url-password", m.start(), (m["value"],))
    for m in _BASIC_AUTH.finditer(text):
        if _is_basic_credential(m["value"]):
            hit("basic-auth", m.start(), (m["value"],))
    for m in _SECRET_FLAG.finditer(text):
        value = m["value"]
        if not _TEMPLATE.search(value) and (
            m["quote"] or _LOOSE_VALUE.fullmatch(value)
        ):
            hit("secret-flag", m.start(), (value,))
    for m in _ASSIGNMENT.finditer(text):
        value = _committed_value(m)
        if value is not None:
            hit(ASSIGNMENT, m.start(), (value,))
    hits = sorted(found, key=lambda h: (h.line, h.label))
    return SecretScan(tuple(hits), tuple(dict.fromkeys(values)))


def _scrub_known(
    raw: str, known_secrets: Sequence[str], label: str = "controller-credential"
) -> tuple[str, int]:
    """Every known value and the encodings a log may carry it in (issue
    #663; widened after review round 1 of PR #687), under the same label.
    Forms are replaced longest first, so a value that contains another is
    not cut short by the shorter one. The exact value stays the primary
    defense; the encodings are defense in depth and best-effort, and the
    limits `_encodings` names are not covered."""
    forms = [
        form
        for secret in known_secrets
        # A key pasted with a line break is used without it (`usable_key`).
        for value in (secret, secret.strip())
        if len(value) >= _MIN_KNOWN_SECRET_LEN
        for form in _encodings(value)
    ]
    text, count = raw, 0
    for form in sorted(dict.fromkeys(forms), key=len, reverse=True):
        count += text.count(form)
        text = text.replace(form, f"[REDACTED:{label}]")
    return text, count


def _encodings(secret: str) -> tuple[str, ...]:
    """The value, its standard and URL-safe base64 (padded and unpadded),
    its lower- and upper-case hex, its percent-encoded form, and its JSON
    string body with `/` escaped as `\\/` -- the forms a log, a URL or a
    JSON line carries a value in. An encoded form is never shorter than
    the value, so this adds no way for a shorter string to match. Bytes
    re-encode with `surrogateescape`, so a value read from the environment
    with undecodable bytes scrubs instead of crashing redaction. Not
    covered: base64 of a blob that carries the value at a shifted 3-byte
    alignment (`Bearer <secret>` encoded whole), a value split across
    lines, hex in mixed case, and lower-case percent escapes (`%2f`
    against the upper-case `%2F` this builds); D60 states these limits."""
    raw = secret.encode("utf-8", errors="surrogateescape")
    standard = base64.b64encode(raw).decode("ascii")
    urlsafe = base64.urlsafe_b64encode(raw).decode("ascii")
    forms = [
        secret,
        standard,
        standard.rstrip("="),
        urlsafe,
        urlsafe.rstrip("="),
        raw.hex(),
        raw.hex().upper(),
    ]
    try:
        forms.append(quote(secret, safe=""))
    except UnicodeEncodeError:
        pass  # a value with undecodable bytes has no percent-encoded form
    forms.append(json.dumps(secret)[1:-1].replace("/", "\\/"))
    return tuple(forms)


def _jwts(text: str) -> tuple[str, int]:
    kept: list[str] = []
    count = pos = 0
    for start, end, label in _jwt_spans(text):
        kept.append(f"{text[pos:start]}[REDACTED:{label}]")
        count += 1
        pos = end
    kept.append(text[pos:])
    return "".join(kept), count


def _jwt_spans(text: str) -> Iterator[tuple[int, int, str]]:
    """(start, end, label) of each JWT: a segment that begins `eyJ` (at its
    start or after `_`/`-`), then two more long enough to be a payload and a
    signature. A GitHub installation token is one whole, prefix included."""
    for run in _TOKEN_RUN.finditer(text):
        segments = run.group(0).split(".")
        offset, i = run.start(), 0
        while i < len(segments):
            width = 1
            if all(len(s) >= _JWT_SEGMENT_MIN for s in segments[i + 1 : i + 3]) and (
                len(segments) - i >= 3
            ):
                head = _JWT_HEAD.search(segments[i])
                if head is not None:
                    width = 3
                    end = offset + len(".".join(segments[i : i + 3]))
                    label = "github-token" if head["github"] else "jwt"
                    yield offset + head.start(), end, label
            offset += sum(len(s) + 1 for s in segments[i : i + width])
            i += width


def _partial_shapes(text: str) -> tuple[str, int]:
    """Redact the `value` part of a URL's userinfo, a Basic credential and a
    `--password VALUE` flag. A value an earlier pass already replaced keeps
    its label and is not counted again."""
    count = 0

    def replacer(label: str) -> Callable[[re.Match[str]], str]:
        def replace(m: re.Match[str]) -> str:
            nonlocal count
            value = m["value"]
            if value.startswith("[REDACTED:") or (
                label == "basic-auth"
                and not (m["header"] or _is_basic_credential(value))
            ):
                return m.group(0)
            count += 1
            whole, start = m.group(0), m.start()
            return (
                f"{whole[: m.start('value') - start]}[REDACTED:{label}]"
                f"{whole[m.end('value') - start :]}"
            )

        return replace

    text = _URL_PASSWORD.sub(replacer("url-password"), text)
    text = _BASIC_AUTH.sub(replacer("basic-auth"), text)
    text = _SECRET_FLAG.sub(replacer("secret-flag"), text)
    return text, count


def _is_basic_credential(value: str) -> bool:
    """Whether `value` is base64 of printable `user:password` text, which
    tells a credential from prose (`basic functionality`)."""
    bare = value.rstrip("=").replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(bare + "=" * (-len(bare) % 4), validate=True)
        text = decoded.decode("utf-8")
    except ValueError:
        return False
    return ":" in text and text.isprintable()


def _is_committed_url_password(m: re.Match[str]) -> bool:
    """A URL password worth a finding: not a template, not shorter than an
    assignment's value may be, and not a stand-in (`user:password@`,
    `postgres:postgres@`)."""
    value = m["value"]
    return (
        len(value) >= _MIN_KNOWN_SECRET_LEN
        and _TEMPLATE.search(value) is None
        and value.lower() not in _STAND_IN_PASSWORDS
        and value != m["user"]
    )


def _assignments(text: str) -> tuple[str, int]:
    """Assignment redactions and how many values changed. A match whose
    value is already a `[REDACTED:...]` placeholder (an earlier pattern
    pass) or a type annotation is left as it is and not counted."""
    count = 0

    def replace(m: re.Match[str]) -> str:
        nonlocal count
        replaced = _assignment(m)
        if replaced != m.group(0):
            count += 1
        return replaced

    return _ASSIGNMENT.sub(replace, text), count


def _assignment(m: re.Match[str]) -> str:
    """A quoted value is replaced through the matching closing quote, so
    spaces, the other quote and backslash-escaped quotes stay inside it; an
    unquoted one up to the first space or quote."""
    name, sep, quote, open_quote, value = _assignment_parts(m)
    if value is None or value.startswith("[REDACTED:"):
        return m.group(0)
    if (
        not quote
        and _counts_tokens(m)
        and not _LOOSE_VALUE.fullmatch(value.rstrip(",;)]}"))
    ):
        return m.group(0)
    if quote:
        return f"{name}{sep}{quote}[REDACTED:assignment]{quote}"
    return f"{name}{sep}{open_quote}[REDACTED:assignment]"


def _counts_tokens(m: re.Match[str]) -> bool:
    """Whether a camelCase name says `tokens`, as a model call's counters do
    (`maxTokens`, `inputTokens`, `tokensUsed`). Its unquoted value is then
    code unless it looks like a credential."""
    return m["tokens"] is not None and bool(m["before"] or m["after"])


def _assignment_parts(m: re.Match[str]) -> tuple[str, str, str, str, str | None]:
    """Name, separator, closing quote (if quoted), opening quote of an
    unquoted value, and the value itself: None for a type annotation."""
    name, sep, double, single = m.group("name", "sep", "double", "single")
    open_quote = m["opener"] or ""
    quote = double or single or m["escaped"] or ""
    rest = m.group(0)[len(name) + len(sep) :]
    if quote:
        return name, sep, quote, "", rest[len(quote) : -len(quote)]
    if "=" not in sep and _ANNOTATION.fullmatch(rest):
        return name, sep, "", open_quote, None
    return name, sep, "", open_quote, rest[len(open_quote) :]


def _committed_value(m: re.Match[str]) -> str | None:
    name, _, quote, _, value = _assignment_parts(m)
    if value is None:
        return None
    if quote:
        names_itself = _names_a_secret(name, value)
        return None if names_itself or _TEMPLATE.search(value) else value
    return value if _LOOSE_VALUE.fullmatch(value) else None


_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
_IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]+")
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
_ENV_KEYWORD = re.compile(r"(?:^|_)(?:PASSWORD|SECRET|TOKENS?|KEY)(?:_|$)")


def _names_a_secret(name: str, value: str) -> bool:
    """Whether a quoted value is an identifier, not a secret: an environment
    variable's name (`TOKEN_ENV = "APP_API_TOKEN"`), or two or more words
    that all come from its own name (`CREDENTIALS_REFUSED =
    "credentials-refused"`, `accessToken: "access_token"`)."""
    if _ENV_NAME.fullmatch(value) and _ENV_KEYWORD.search(value):
        return True
    if _IDENTIFIER.fullmatch(value) is None:
        return False
    words = [w.lower() for w in _WORD.findall(value)]
    named = {w.lower() for w in _WORD.findall(name)}
    return len(words) > 1 and named.issuperset(words)


def _private_keys(text: str) -> tuple[str, int]:
    """Each BEGIN through the next END. A BEGIN with no END after it (a log
    cut before the key's END line, or code that only mentions the marker)
    is removed with the key material that follows it, not through the end
    of the text, which would hide everything logged after it. Linear: once
    no END follows a BEGIN, none follows any later BEGIN either, so the END
    search is not repeated."""
    kept: list[str] = []
    count = pos = 0
    for start, end, terminated in _key_spans(text):
        kept.append(text[pos:start])
        count += 1
        kept.append(
            "[REDACTED:private-key]"
            if terminated
            else "[REDACTED:private-key-unterminated]"
        )
        pos = end
    kept.append(text[pos:])
    return "".join(kept), count


def _key_spans(text: str) -> Iterator[tuple[int, int, bool]]:
    """(start, end, terminated) of each private-key block, as
    `_private_keys` removes them."""
    pos = 0
    ends_left = True
    while (begin := _KEY_BEGIN.search(text, pos)) is not None:
        end = _KEY_END.search(text, begin.end()) if ends_left else None
        if end is None:
            ends_left = False
            pos = _key_material_end(text, begin.end())
            yield begin.start(), pos, False
        else:
            pos = end.end()
            yield begin.start(), pos, True


def _key_material_end(text: str, pos: int) -> int:
    """Where an unterminated key's material ends: the rest of the BEGIN
    line, then every following line that is a PEM header or ends in a
    base64 run (whatever precedes it: a diff marker, a log timestamp,
    indentation, quoting), across blank lines between them. A short base64
    line counts only straight after a full one (a key's last line) or as
    the text's final line (a log cut mid-key), and only when padded or
    alone on its line (so `<timestamp> next step` is kept)."""
    line_end = text.find("\n", pos)
    if line_end == -1:
        return len(text)
    swallowed, last_was_full = line_end, False
    while line_end < len(text):
        nxt = text.find("\n", line_end + 1)
        end = len(text) if nxt == -1 else nxt
        line = text[line_end + 1 : end]
        tokens = line.split()
        if not tokens:
            last_was_full = False
        else:
            token = _QUOTING.sub("", tokens[-1])
            is_base64 = bool(token) and _KEY_BASE64.fullmatch(token) is not None
            if _KEY_HEADER.search(line) or (is_base64 and len(token) >= _KEY_LINE_MIN):
                swallowed, last_was_full = end, True
            elif (
                is_base64
                and (last_was_full or nxt == -1)
                and _alone_or_padded(token, tokens)
            ):
                swallowed, last_was_full = end, False
            else:
                break
        line_end = end
    return swallowed


def _alone_or_padded(token: str, tokens: list[str]) -> bool:
    return token.endswith("=") or sum(t not in ("+", "-") for t in tokens) == 1


def _truncate(text: str, max_chars: int | None) -> str:
    if max_chars is None or len(text) <= max_chars:
        return text
    return text[:max_chars] + TRUNCATION_MARKER
