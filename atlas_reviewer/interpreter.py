# SPDX-License-Identifier: MIT
"""The trusted Python interpreter a runner's tools use, and the probe-only
diagnostics about how the Sprite image provides Python. Pure: scripts in,
parsed values out; `runner` runs them.

The Sprite image's `python3` on its default PATH is a pyenv shim
(`/.sprite/bin/python3`), and pyenv picks the version from a
`.python-version` file in the working directory or any parent -- that is,
from the PR being reviewed. So a tool never runs a shim or a bare
`python3`. Before the source is unpacked, the controller asks the runner
for the real interpreters under `PYENV_VERSIONS` (pyenv documents running
`$(pyenv root)/versions/<v>/bin/...` directly to bypass shims), then
`/usr/bin/python3`, each run from an empty directory under the runner's
minimal environment, and picks one by absolute path. Every tool then runs
it with `-I` (isolated mode: no `PYTHON*` variables, no user site, and the
working directory is not put on `sys.path`, so PR files cannot shadow a
module the tool imports).

The probe-only diagnostics are the exception, on purpose: "bare python3
in the checkout" runs the shim from inside the unpacked PR, so there the
PR's `.python-version` does pick the interpreter. Current pyenv only
resolves that name under `$(pyenv root)/versions`, but pyenv 1.2.24 to
2.3.2 accepted a relative path in it (CVE-2022-35861, fixed in 2.3.3),
which lets the file name a binary in the checkout to run. Which pyenv
the image ships is not checked here. A review never sets `diagnose`, and
a probe runs in the same disposable, deny-all runner with no
credentials as everything else.

Sources: https://env-docs-bkmto.sprites.app/languages/python (shims in
`/.sprite/bin`, pyenv root `/.sprite/languages/python/pyenv`) and pyenv's
README (version selection by `.python-version`; shims bypassed by the
versions directory).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass

SHIM_PATH = "/.sprite/bin/python3"
PYENV_ROOT = "/.sprite/languages/python/pyenv"
PYENV_VERSIONS = f"{PYENV_ROOT}/versions"
SYSTEM_PYTHON = "/usr/bin/python3"
# The Sprites 2 image rebuilt on 2026-12-11 (Ubuntu 26.04) installs its
# languages with mise instead of pyenv: no `/.sprite/languages` tree, and
# the one Python with pip is `<MISE_PYTHON_VERSIONS>/3.14.8/bin/python3`
# (probed 2026-12-12 from a fresh runner; `/usr/bin/python3` there has no
# pip, `ensurepip` or `venv`). Only the full `X.Y.Z` directories are
# candidates: mise's `3`, `3.14` and `latest` entries are symlinks to them.
MISE_PYTHON_VERSIONS = "/usr/local/share/mise/installs/python"
MISE_PYTHON_GLOB = f"{MISE_PYTHON_VERSIONS}/[0-9]*.[0-9]*.[0-9]*/bin/python3"
NEUTRAL_DIR = "/tmp/atlas-neutral"
PYTHON_PLACEHOLDER = "{python}"
# The image's own uv, named by absolute path so a setup command never
# resolves it through PATH. The Sprites 2 beta image carried it at
# `/.sprite/bin/uv` (probed 2026-12-10); the image rebuilt on 2026-12-11
# carries it at `/usr/local/bin/uv` only (probed 2026-12-12). A setup
# command takes the first of these that is executable, in this order.
UV_PLACEHOLDER = "{uv}"
UV_PATHS = ("/usr/local/bin/uv", "/.sprite/bin/uv")
PYTHON_TAG = "atlas-python"
DIAG_TAG = "atlas-diag"
_VERSION = r"(\d+)\.(\d+)\.(\d+)"
_CANDIDATE_RE = re.compile(
    re.escape(PYTHON_TAG) + r":(/[A-Za-z0-9._/+-]{1,200}):" + _VERSION + r"\s*$",
    re.MULTILINE,
)
_PYENV_PATH_RE = re.compile(
    re.escape(PYENV_VERSIONS) + r"/[A-Za-z0-9][A-Za-z0-9._+-]{0,63}/bin/python3"
)
_MISE_PATH_RE = re.compile(
    re.escape(MISE_PYTHON_VERSIONS) + r"/\d{1,4}\.\d{1,4}\.\d{1,4}/bin/python3"
)
_DIAG_RE = re.compile(re.escape(DIAG_TAG) + r":([a-z_]+):(.*)$", re.MULTILINE)
_VERSION_NAME_RE = re.compile(r"^[A-Za-z0-9._+-]{1,64}$", re.MULTILINE)
_PRINTABLE_RE = re.compile(r"[^\x20-\x7e]")
_DIAG_CHARS = 200
CANDIDATE_BOUND_S = 5


@dataclass(frozen=True)
class TrustedPython:
    path: str
    version: str

    @property
    def quoted(self) -> str:
        return shlex.quote(self.path)


def resolve_script(
    neutral_dir: str = NEUTRAL_DIR, candidates: str | None = None
) -> str:
    """Runs each candidate's own version query from an empty directory,
    each bounded on its own so one hung interpreter cannot stop the rest
    being found. Nothing from the PR exists yet when this runs. The
    candidate glob is the image's trusted shapes by default; a caller
    that names its own interpreters (the eval run's staged interpreter,
    D98) passes its own glob, and `choose_python` accepts those paths by
    the same controller-named rule the bridge's pytest probe extends to
    its own callers' literal candidates."""
    query = "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    words = (
        candidates
        if candidates is not None
        else f"{PYENV_VERSIONS}/*/bin/python3 {MISE_PYTHON_GLOB} {SYSTEM_PYTHON}"
    )
    return (
        f"mkdir -p {shlex.quote(neutral_dir)} && "
        f"cd {shlex.quote(neutral_dir)} && "
        f"for p in {words}; do "
        f'if [ -x "$p" ] && '
        f"v=$({bounded(f'"$p" -I -c "{query}"', CANDIDATE_BOUND_S)} 2>/dev/null); "
        f'then echo "{PYTHON_TAG}:$p:$v"; fi; done'
    )


Candidate = tuple[str, tuple[int, int, int]]
"""An interpreter's path and version, as a probe reported it."""


def choose_python(text: str, named: Sequence[str] = ()) -> TrustedPython | None:
    """The newest pyenv- or mise-installed interpreter, else the system
    one. Only paths of exactly those shapes are accepted from the guest's
    answer, plus the literal candidates the caller itself named (the eval
    run's staged interpreter, D98) -- a controller-named path is the same
    trust the bridge's pytest probe extends to its own callers' literal
    candidates."""
    return prefer_installed(trusted_candidates(_CANDIDATE_RE, text, named))


def trusted_candidates(
    pattern: re.Pattern[str], text: str, named: Sequence[str]
) -> list[Candidate]:
    """The interpreters a guest's answer reports, keeping only trusted
    shapes and the literal candidates the caller itself named. `pattern`
    captures a path and the three version numbers."""
    named_set = frozenset(named)
    return [
        (path, (int(a), int(b), int(c)))
        for path, a, b, c in pattern.findall(text)
        if trusted_path(path) or path in named_set
    ]


def prefer_installed(found: Sequence[Candidate]) -> TrustedPython | None:
    """The newest interpreter other than the system one (pyenv, mise or
    caller-named), else the system one."""
    installed = [c for c in found if c[0] != SYSTEM_PYTHON]
    if installed:
        return newest(installed)
    return as_python(found[0]) if found else None


def newest(found: Sequence[Candidate]) -> TrustedPython | None:
    """The highest version reported, the first of equals; None for none."""
    if not found:
        return None
    return as_python(max(found, key=lambda c: c[1]))


def as_python(candidate: Candidate) -> TrustedPython:
    path, version = candidate
    return TrustedPython(path, ".".join(map(str, version)))


def reported_candidates(text: str) -> str:
    """The interpreters the resolve exec answered for, one `path:version` each
    and joined by commas, or a plain statement that none answered -- the
    part of its output a setup failure note needs to say why the chosen
    interpreter was the one it was."""
    found = [f"{path}:{a}.{b}.{c}" for path, a, b, c in _CANDIDATE_RE.findall(text)]
    return ", ".join(found) if found else "no candidate answered"


def candidates_glob(candidates: Sequence[str] | None) -> str | None:
    """The shell word-list the resolve loop iterates: the caller's named
    interpreters, each quoted (they are controller-named paths, and the
    quoting keeps a path with spaces from splitting into two words), or
    None to probe the image's trusted shapes."""
    if candidates is None:
        return None
    return " ".join(shlex.quote(c) for c in candidates)


def trusted_path(path: str) -> bool:
    """Whether `path` is an interpreter location this controller trusts:
    the system one, a pyenv versions directory, or a mise `X.Y.Z` install
    directory. Shared with the bridge's pytest probe (D80), which accepts
    the same shapes plus the literal candidates its own caller named."""
    return (
        path == SYSTEM_PYTHON
        or bool(_PYENV_PATH_RE.fullmatch(path))
        or bool(_MISE_PATH_RE.fullmatch(path))
    )


def with_python(command: str, python: TrustedPython) -> str:
    return command.replace(PYTHON_PLACEHOLDER, python.quoted)


# --- probe-only diagnostics -------------------------------------------------


@dataclass(frozen=True)
class DiagnosticSpec:
    """One probe-only check. `expectation` is shown next to its result so a
    reader knows what each outcome would mean."""

    name: str
    expectation: str
    script: str
    sprite_env: bool = False
    bound_s: int | None = None


def shim_script(shim: str = SHIM_PATH) -> str:
    """Reads the shim as text; never runs it."""
    return (
        f"s={shlex.quote(shim)}; "
        'if [ -e "$s" ]; then '
        f'echo "{DIAG_TAG}:target:$(readlink -f "$s")"; '
        f'echo "{DIAG_TAG}:bytes:$(wc -c < "$s")"; '
        f'echo "{DIAG_TAG}:shebang:$(head -n 1 "$s")"; '
        f'echo "{DIAG_TAG}:exec_line:$(grep -m 1 \'exec \' "$s")"; '
        f'else echo "{DIAG_TAG}:absent:$s"; fi'
    )


def versions_script() -> str:
    return f"ls -1 {PYENV_VERSIONS} 2>/dev/null || true"


def bounded(command: str, seconds: int) -> str:
    return f"/usr/bin/timeout -k 2 {seconds} {command}"


def diagnostics_before_unpack() -> tuple[DiagnosticSpec, ...]:
    return (
        DiagnosticSpec(
            "shim",
            "a pyenv shim: a shell script, its target itself, exec'ing pyenv",
            shim_script(),
        ),
        DiagnosticSpec(
            "pyenv versions",
            "the installed versions, to compare with any .python-version the PR has",
            versions_script(),
        ),
    )


def diagnostics_after_unpack(
    python: TrustedPython | None, workdir: str, bound_s: int
) -> tuple[DiagnosticSpec, ...]:
    trusted = (
        ()
        if python is None
        else (
            DiagnosticSpec(
                "trusted python after unpack",
                "the same version as before unpack, from inside the checkout",
                f"cd {workdir} && {python.quoted} -I --version",
            ),
        )
    )
    pinned_off = (
        ()
        if python is None
        else (
            DiagnosticSpec(
                "shim with PYENV_VERSION",
                "answers quickly when the checkout's .python-version is why bare python3 hangs",
                f"cd {workdir} && PYENV_VERSION={shlex.quote(_pyenv_name(python))} "
                + bounded(f"{SHIM_PATH} --version", bound_s),
                sprite_env=True,
                bound_s=bound_s,
            ),
        )
    )
    # Runs whatever the PR's .python-version selects; see the module
    # docstring for why that is confined to probes.
    bare = DiagnosticSpec(
        "bare python3 in the checkout",
        f"expected-may-hang: exit 124 after {bound_s}s, while the PYENV_VERSION run "
        "answers, points at the checkout's .python-version",
        f"cd {workdir} && " + bounded("python3 --version", bound_s),
        sprite_env=True,
        bound_s=bound_s,
    )
    return (*trusted, *pinned_off, bare)


def _pyenv_name(python: TrustedPython) -> str:
    """`versions/<name>/bin/python3` -> `<name>`; the system interpreter
    has no pyenv name, so its version is used."""
    parts = python.path.split("/")
    return parts[-3] if python.path != SYSTEM_PYTHON else python.version


def summarize(text: str) -> str:
    """Untrusted guest output, reduced to one printable line for telemetry."""
    tagged = [f"{k}={_printable(v)}" for k, v in _DIAG_RE.findall(text)]
    if tagged:
        return "; ".join(tagged)
    names = _VERSION_NAME_RE.findall(text)
    return ",".join(names) if names else _printable(text) or "(no output)"


def _printable(text: str) -> str:
    return _PRINTABLE_RE.sub(" ", text).strip()[:_DIAG_CHARS]
