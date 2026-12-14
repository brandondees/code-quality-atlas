# SPDX-License-Identifier: MIT
"""Where a non-Python review environment's pieces live in the runner
(D1266, plan §9.2 items 2 and 6): the language toolchains' bin
directories the setup and approved test commands find on PATH, and the
fixed root the setup phase's declared outputs move to before the
deny-all flip, to be linked into every execution copy.

Everything here is a controller-built shell fragment over constant,
controller-named paths and the repo's own grammar-validated output
paths (`repo_config._setup_outputs`): no PR content reaches it.

**Toolchains.** The image's language installs are not on the runner's
minimal PATH (`/usr/bin:/bin`): on the Sprites image probed 2026-12-13
Node lives under nvm (`/.sprite/languages/node/nvm/versions/node/v*/bin`,
with `/.sprite/bin/node` a bash shim that sources nvm), and D1235's
production image keeps its languages under mise
(`/usr/local/share/mise/installs/<lang>/<version>/bin`). The preamble
takes the layouts in order -- the image's own nvm first, then mise --
and within the first layout that has one, the newest version directory
that holds an executable `node`; it binds `atlas_tc_path` to it with a trailing
colon -- or to nothing, so a runner without Node keeps exactly the PATH
it had.

**Outputs.** A declared checkout-relative output (`node_modules`) is
built in the neutral setup directory, where the PR is not, then moved
under `OUTPUTS_ROOT`; each execution copy gets its own hard-linked tree
of it at the same relative path (`link_outputs_step`). The root is fixed, not per run, so a fork of a prepared
base finds the base's outputs where the base left them. A home output
(`~/...`) needs neither step: every exec runs with `HOME=/tmp`.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence

# A home-relative output; `repo_config` parses the line with this prefix.
HOME_OUTPUT_PREFIX = "~/"

# Tried in this order; within a layout the newest version wins, and a
# directory counts only when it holds an executable `node`.
NODE_BIN_GLOBS = (
    "/.sprite/languages/node/nvm/versions/node/v*/bin",
    "/usr/local/share/mise/installs/node/*/bin",
)
OUTPUTS_ROOT = "/tmp/atlas-outputs"
# The staging exit that names a collision between a declared output and
# the PR's own tree: the PR has a file at or under an output path, or a
# symlink on the way to one. Distinct from every exit the copy's own
# steps produce, so the controller can refuse by name.
OUTPUT_COLLISION_EXIT = 86


def toolchain_path_preamble(globs_in: Sequence[str] = NODE_BIN_GLOBS) -> str:
    """Binds `atlas_tc_path` to a Node bin directory with a trailing
    colon, or to the empty string: the globs are tried in order, and the
    first that matches a directory holding an executable `node` wins,
    newest version first within it (`sort -V`, so v24 beats v9). An
    image carrying both layouts uses its first, whatever versions the
    second has. Prefix a PATH with `"$atlas_tc_path"` to put the
    toolchain first. The globs are controller constants (tests pass
    their own), quoted for the outer loop and expanded by the inner
    `ls`."""
    globs = " ".join(shlex.quote(g) for g in globs_in)
    return (
        "atlas_tc_path=; "
        f"for g in {globs}; do "
        '[ -n "$atlas_tc_path" ] && break; '
        "for d in $(ls -d $g 2>/dev/null | sort -rV); do "
        'if [ -x "$d/node" ]; then atlas_tc_path="$d:"; break; fi; done; done; '
    )


def relative_outputs(outputs: Sequence[str]) -> tuple[str, ...]:
    """The declared outputs that live in the checkout, not under home."""
    return tuple(o for o in outputs if not o.startswith(HOME_OUTPUT_PREFIX))


def relocate_outputs_script(
    neutral_dir: str, outputs: Sequence[str], root_dir: str = OUTPUTS_ROOT
) -> str:
    """Moves each checkout-relative output from the neutral setup
    directory under `OUTPUTS_ROOT`, readable by the execution tools'
    non-root user. An output the setup did not produce exits 3 naming
    it; a move that fails exits 4. Run as root, after the setup commands
    and before the deny-all flip."""
    rel = relative_outputs(outputs)
    root = shlex.quote(root_dir)
    neutral = shlex.quote(neutral_dir)
    names = " ".join(shlex.quote(o) for o in rel)
    return (
        f"for o in {names}; do "
        f'if [ ! -e {neutral}/"$o" ]; then '
        'echo "the declared setup output $o was not produced" >&2; exit 3; fi; '
        "done; "
        f"mkdir -p {root} || exit 4; "
        f"for o in {names}; do "
        f'mkdir -p "$(dirname {root}/"$o")" && rm -rf {root}/"$o" && '
        f'mv {neutral}/"$o" {root}/"$o" || exit 4; done; '
        # Readable by the non-root test user, writable only by the owner:
        # every copy's hard links share these inodes.
        f"chmod -R a+rX,go-w {root}"
    )


def _ancestors(path: str) -> tuple[str, ...]:
    parts = path.split("/")
    return tuple("/".join(parts[:i]) for i in range(1, len(parts)))


def link_outputs_step(
    scratch: str, outputs: Sequence[str], root_dir: str = OUTPUTS_ROOT
) -> str:
    """One shell line, placed right after a copy's staging steps, that
    places each checkout-relative output into the copy as a hard-linked
    tree (`cp -al`; a full `cp -a` when the root and the copy sit on
    different filesystems) and carries the staging's own status: a
    failed staging stays failed, and a PR tree that already has a path
    at or under an output -- or a symlink on the way to one, which would
    aim the placement outside the copy -- exits `OUTPUT_COLLISION_EXIT`
    before anything is placed. Empty when no output is declared, so the
    copy is exactly the one it always was.

    A tree of its own per copy, not one symlink to the shared root: a
    relative symlink inside the output -- npm's workspace links,
    `node_modules/@s/foo -> ../../packages/foo` -- then resolves inside
    the copy, against the PR's own `packages/foo`, as it would in a real
    checkout. The directories are the copy's own, so nothing a run adds
    or removes there reaches the root or a later copy; the files share
    the root's inodes, owned by the root user and not writable by the
    non-root test user, so a run cannot change them in place either. A
    baseline run's writes therefore never reach a later copy."""
    rel = relative_outputs(outputs)
    if not rel:
        return ""
    s = shlex.quote(scratch)
    checks = []
    for out in rel:
        for prefix in _ancestors(out):
            checks.append(f"[ -L {s}/{shlex.quote(prefix)} ]")
        target = f"{s}/{shlex.quote(out)}"
        checks.append(f"[ -e {target} ] || [ -L {target} ]")
    places = []
    for o in rel:
        src = f"{shlex.quote(root_dir)}/{shlex.quote(o)}"
        dst = f"{s}/{shlex.quote(o)}"
        places.append(
            f'mkdir -p "$(dirname {dst})" && '
            f"{{ cp -al {src} {dst} 2>/dev/null || "
            f"{{ rm -rf {dst} && cp -a {src} {dst}; }}; }}"
        )
    links = " && ".join(places)
    return (
        'atlas_s=$?; if [ "$atlas_s" != 0 ]; then (exit "$atlas_s"); '
        f"elif {' || '.join(checks)}; then (exit {OUTPUT_COLLISION_EXIT}); "
        f"else {links}; fi"
    )


def collision_note(outputs: Sequence[str]) -> str:
    """What a lens is told when the copy refused for a collision."""
    named = ", ".join(relative_outputs(outputs))
    return (
        "the pull request's tree has a file at or under a path the repo's "
        f"setup declares as an output ({named}), or a symlink on the way "
        "to one, so the built environment cannot be linked into the copy "
        "and this call did not run"
    )
