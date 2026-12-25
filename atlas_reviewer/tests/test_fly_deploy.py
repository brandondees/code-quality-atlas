# SPDX-License-Identifier: MIT
"""The Fly one-off deploy config stays a non-service, non-root, hashed image.

`fly.toml` and the Dockerfile are parsed. The entrypoint is run against a
stub CLI. The runbook checks parse each fenced command, so a comment or a
``timeout`` / ``env`` prefix cannot hide the ``fly`` invocation. They
confirm a command or warning is written down, not that Fly accepts it.
Nothing here builds the image or calls Fly.
"""

import os
import re
import shlex
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import NamedTuple

import pytest

from atlas_reviewer import cli, eval_harness, harness, lens_loop, lenses, picker
from atlas_reviewer.domain import CleanupStatus
from atlas_reviewer.notes import CLEANUP_SENTENCE
from atlas_reviewer.tests.helpers import entrypoint_with_bare_id, write_stub_id

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
ENTRYPOINT_PATH = ROOT / "atlas_reviewer" / "docker-entrypoint.sh"
ENTRYPOINT = ENTRYPOINT_PATH.read_text(encoding="utf-8")
RUNBOOK = (ROOT / "atlas_reviewer" / "deploy-fly.md").read_text(encoding="utf-8")
README = (ROOT / "atlas_reviewer" / "README.md").read_text(encoding="utf-8")

SECRET_NAMES = (
    cli.ENV_APP_ID,
    cli.ENV_APP_KEY,
    cli.ENV_INSTALLATION_ID,
    cli.ENV_SPRITES_TOKEN,
    cli.ENV_OPENROUTER_KEY,
)
APP_NAME = "atlas-reviewer"
SECRET_FILE_PATTERNS = (".env", "*.env", "secrets.env", "*.pem")


def dockerfile_instructions(text: str) -> list[tuple[str, str]]:
    joined, pending = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        joined.append(pending + line)
        pending = ""
    assert not pending, "Dockerfile ends inside a continuation"
    pairs = []
    for line in joined:
        keyword, _, rest = line.partition(" ")
        pairs.append((keyword.upper(), " ".join(rest.split())))
    return pairs


INSTRUCTIONS = dockerfile_instructions(DOCKERFILE)


def args_of(keyword: str) -> list[str]:
    return [rest for kw, rest in INSTRUCTIONS if kw == keyword]


def test_fly_toml_names_the_app_and_publishes_nothing():
    config = tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8"))
    assert config == {
        "app": APP_NAME,
        "primary_region": "iad",
        "build": {"dockerfile": "Dockerfile"},
    }


def test_image_is_pinned_python_312_slim_installed_with_hashes_as_non_root():
    assert args_of("FROM") == [
        (
            "python:3.12.16-slim-bookworm"
            "@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
        )
    ]
    installs = [r for r in args_of("RUN") if r.startswith("pip install")]
    assert installs == [
        (
            "pip install --require-hashes --only-binary=:all: "
            "-r /tmp/requirements.txt && rm /tmp/requirements.txt"
        )
    ]
    assert "useradd --create-home --uid 10001 --shell /bin/false atlas" in args_of(
        "RUN"
    )
    keywords = [kw for kw, _ in INSTRUCTIONS]
    assert "USER" not in keywords
    entry = (ROOT / "atlas_reviewer" / "docker-entrypoint.sh").read_text(
        encoding="utf-8"
    )
    assert (
        "/usr/bin/setpriv --reuid=10001 --regid=10001 --init-groups "
        "--inh-caps=-all --no-new-privs --bounding-set=-all --ambient-caps=-all"
    ) in " ".join(entry.split())
    assert "HOME=/home/atlas" in " ".join(args_of("ENV"))
    assert args_of("ENTRYPOINT") == ['["/usr/local/bin/atlas-reviewer"]']
    for keyword in ("EXPOSE", "ARG", "VOLUME", "HEALTHCHECK", "ADD"):
        assert keyword not in keywords
    for name in SECRET_NAMES:
        assert name not in DOCKERFILE


def runtime_read_files() -> list[Path]:
    """The checkout files the controller needs in the image, derived from
    the modules that read them: the package's own top-level modules
    (imported at startup), the eval-reference fixtures `eval_harness`
    loads for the `eval` subcommand, the skill trees read at review time
    -- the change bundle (`harness.DEFAULT_BUNDLE`), its synthesis
    section (`lens_loop.SYNTHESIS`, read by `finding_contract()` when a
    lens run starts), the picker skill (`picker.PICKER_PATH`), and every
    collapsed entrypoint's lens bodies -- `LensLibrary.body` falls back
    to another entrypoint's bodies when the picker names a lens the
    change bundle does not ship, so a fallback entrypoint whose bodies
    are absent is a lens NOT RUN, not a crash."""
    bundle = lenses.BUNDLE_ROOT
    collapsed = bundle.parent
    entrypoints = [
        bundle,
        *sorted(p for p in collapsed.iterdir() if p.is_dir() and p != bundle),
    ]
    files = {
        harness.DEFAULT_BUNDLE,
        lens_loop.SYNTHESIS,
        picker.PICKER_PATH,
        *ROOT.glob("atlas_reviewer/*.py"),
        *eval_harness._REFERENCES.glob("pr-*.json"),
    }
    for entry in entrypoints:
        files.update((entry / "reference" / "lenses").glob("*/body.md"))
    return sorted(files)


def image_copies() -> list[tuple[str, str]]:
    """(source, destination) pairs from the Dockerfile's COPY
    instructions."""
    pairs = []
    for rest in args_of("COPY"):
        source, dest = rest.split()
        pairs.append((source, dest.rstrip("/")))
    return pairs


def image_path_of(rel: Path, copies: list[tuple[str, str]]) -> str | None:
    """Where a checkout file at repo-relative `rel` lands in the image,
    or None when no COPY covers it. A directory COPY carries its
    contents, so a file under a copied directory lands at the destination
    plus its path below that directory; a glob COPY keeps each match's
    basename under the destination, and its `*`/`?` stay within one
    segment. A later COPY that covers the same file wins, as in Docker.
    A source the translator cannot model raises, like a `.dockerignore`
    rule the guard cannot model."""
    for source, _ in copies:
        unsupported = _unsupported_syntax(source)
        if unsupported:
            raise ValueError(
                "unsupported .dockerignore syntax; extend the guard: "
                f"{source!r} uses {unsupported}"
            )
    landing = None
    for source, dest in copies:
        if "*" in source or "?" in source:
            directory, _, _ = source.rpartition("/")
            if not re.fullmatch(_path_glob_regex(source), rel.as_posix()):
                continue
            base = f"/opt/atlas/{directory}" if directory else "/opt/atlas"
            if dest != base:
                continue
            landing = f"{dest}/{rel.name}"
            continue
        source_rel = Path(source)
        if rel == source_rel:
            landing = dest
        elif source_rel in rel.parents:
            landing = f"{dest}/{rel.relative_to(source_rel)}"
    return landing


def test_image_carries_every_file_the_controller_reads():
    files = runtime_read_files()
    assert files, "the derivation found no runtime reads"
    bundle = lenses.BUNDLE_ROOT
    # The two files the v6 image missed, kept as named assertions so a
    # later refactor of the derivation cannot silently drop them.
    assert (bundle / "reference" / "synthesis.md") in files
    assert any(
        path.name == "body.md" and path.parent.parent != bundle for path in files
    ), "the derivation missed the fallback entrypoints' lens bodies"
    assert sum("eval-references" in path.parts for path in files) >= 10, (
        "the derivation missed the eval-reference fixtures"
    )
    for path in files:
        assert path.is_file(), path
    missing = []
    for path in files:
        rel = path.relative_to(ROOT)
        landed = image_path_of(rel, image_copies())
        if landed != f"/opt/atlas/{rel}":
            missing.append((rel.as_posix(), landed))
    assert missing == [], (
        "files the controller reads at review time that the image does not "
        f"carry at /opt/atlas/<repo path>: {missing}"
    )


def _path_glob_regex(pattern: str) -> str:
    """A path glob as an anchored regex over `/`-separated paths, the
    matcher `.dockerignore` rules and COPY sources use: `*` and `?` stay
    within one segment, a character class translates member for member
    with only `^` negating it (Go's filepath.Match reads a leading `!`
    as an ordinary member), and `**` crosses segments -- a `**/`
    consumes zero or more whole segments, so it matches at any depth.
    Literals are escaped. A `**` inside a segment is translated wider
    than Docker compiles it (Docker keeps it to whole segments); the
    divergence only over-reports hiding."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        elif pattern[i] == "[":
            end = _class_end(pattern, i)
            if end is None or end - i <= 2 or pattern[i + 1 : end - 1] == "^":
                out.append(re.escape("["))
                i += 1
            else:
                members = pattern[i + 1 : end - 1]
                negated = members[0] == "^"
                body = members[1:] if negated else members
                escaped = body.replace("\\", "\\\\")
                out.append("[" + ("^" if negated else "") + escaped + "]")
                i = end
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return "".join(out)


def _class_end(pattern: str, start: int) -> int | None:
    """Index just past the `]` closing the class opened at `start`, or
    None when the bracket is a literal: a leading `^` and a leading `]`
    member are skipped, as Go's filepath.Match treats them."""
    i = start + 1
    if i < len(pattern) and pattern[i] == "^":
        i += 1
    if i < len(pattern) and pattern[i] == "]":
        i += 1
    while i < len(pattern):
        if pattern[i] == "]":
            return i + 1
        i += 1
    return None


def _clean(rule: str) -> str:
    """Go's filepath.Clean for a slash-separated rule, which
    `ignorefile.ReadAll` applies to the post-`!` remainder: empty
    segments collapse, `.` drops, `..` resolves against the segments
    before it, `..` that would climb above a rooted rule drops, and a
    leading `/` stays (ReadAll strips it afterwards, which is what makes
    `/some/path` and `some/path` equivalent)."""
    absolute = rule.startswith("/")
    segments = []
    for segment in rule.split("/"):
        if segment in ("", "."):
            continue
        if segment == ".." and segments and segments[-1] != "..":
            segments.pop()
        elif segment == ".." and absolute and not segments:
            continue
        else:
            segments.append(segment)
    return "/" + "/".join(segments) if absolute else "/".join(segments)


def _readall_pattern(line: str) -> str | None:
    """One `.dockerignore` line through `ignorefile.ReadAll`'s
    normalization, transcribed from moby/patternmatcher v0.6.1
    (`ignorefile/ignorefile.go`, fetched 2026-11-17; BuildKit's
    frontend/dockerui feeds every line through it before
    `patternmatcher.New`): None for a line ReadAll skips -- one whose
    first raw character is `#`, or that is blank after trimming; else
    the normalized pattern, with `!` read from the first raw character
    first (and the remainder re-trimmed), then `filepath.Clean` on the
    remainder, then one leading `/` stripped when more than one
    character remains -- `/some/path` and `some/path` are equivalent --
    then `!` re-attached. A line that is only `!` normalizes to `!`,
    which `patternmatcher.New` refuses (the build fails loudly there);
    this walk skips an empty pattern instead."""
    if line.startswith("#"):
        return None
    pattern = line.strip()
    if pattern == "":
        return None
    invert = pattern[0] == "!"
    if invert:
        pattern = pattern[1:].strip()
    if pattern:
        pattern = _clean(pattern)
        if len(pattern) > 1 and pattern.startswith("/"):
            pattern = pattern[1:]
    return f"!{pattern}" if invert else pattern


def _unsupported_syntax(rule: str) -> str | None:
    """What the guard refuses to translate about a rule, or None. Each
    refused construct can fail open -- hide a file in Docker while the
    modeled translation still calls it visible -- so the guard raises
    instead. A backslash escape (`\\*`, `\\.`) is a plausible authoring
    mistake. A `[!` class is a positive class in Go but a negated one in
    gitignore. A `[[:` POSIX class passes raw into Go's RE2, which knows
    `[[:alpha:]]` as any letter, while Python's `re` reads the same
    characters as a members-and-literal-`]` class of a different
    language. A `[` inside a class is RE2-legal but outside what the
    translator models. A plain `[...]` or `[^...]` class is modeled."""
    index = 0
    while index < len(rule):
        if rule[index] == "\\":
            return "a backslash escape"
        if rule.startswith("[!", index):
            return "a gitignore-style [! negated class (Go reads ! as a member)"
        if rule.startswith("[[:", index):
            return "a POSIX bracket class (RE2 compiles it; Python re does not)"
        if rule[index] == "[":
            end = _class_end(rule, index)
            if end is not None and "[" in rule[index + 1 : end - 1]:
                return "a nested [ inside a character class"
            index = end if end is not None else index + 1
            continue
        index += 1
    return None


def _dockerignore_hides(rules: list[str], rel: str) -> bool:
    """Whether `.dockerignore` excludes the file at `rel`. The guard is
    at least as strict as Docker, and on the modeled syntax agrees with
    it exactly where it does not over-report. Each raw line goes through
    `_readall_pattern` -- `ignorefile.ReadAll`'s normalization, the same
    reader BuildKit feeds every line through before
    `patternmatcher.New` -- so `/collapsed` and `//collapsed` and
    `/../collapsed` are live excludes of `collapsed`, and
    `!/collapsed/skills` is a live re-include. The rules are then
    evaluated node by node down the file's path with the last matching
    rule deciding each node, and a directory the walk leaves excluded
    prunes its subtree. Where that can diverge from BuildKit it only
    over-reports hiding: BuildKit descends into an excluded directory
    when an exception's literal reaches below it, which this walk does
    not model, and a `**` inside a path segment is wider here than
    Docker compiles it. A `!` re-include reaches a file only when
    nothing excluded one of its parent directories without re-including
    it. Syntax that could fail open -- a backslash escape, a `[!`
    class, a `[[:` POSIX class, a `[` nested in a class -- raises
    instead of being mis-translated."""
    segments = rel.split("/")
    included = True
    cleaned = []
    for rule in rules:
        pattern = _readall_pattern(rule)
        if pattern is None:
            continue
        # patternmatcher.New cleans the ReadAll output -- `!` attached --
        # before reading `!`, and that second Clean can eat the
        # negation: `!../../*` cleans to the exclude rule `*`, because
        # the `..` pops the `!..` segment (verified against the real
        # matcher).
        pattern = _clean(pattern)
        unsupported = _unsupported_syntax(pattern)
        if unsupported:
            raise ValueError(
                "unsupported .dockerignore syntax; extend the guard: "
                f"{rule!r} (normalized {pattern!r}) uses {unsupported}"
            )
        negated = pattern.startswith("!")
        cleaned.append((pattern[1:] if negated else pattern, negated))
    for depth in range(1, len(segments) + 1):
        if not included:
            return True
        node = "/".join(segments[:depth])
        decision = True
        for pattern, negated in cleaned:
            if not pattern:
                continue
            if re.fullmatch(_path_glob_regex(pattern), node):
                decision = negated
        included = decision
    return not included


@pytest.mark.parametrize(
    ("rule", "rel", "hides"),
    [
        (
            "collapsed/skills",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        (
            "collapsed/**",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        # M6: the most natural glob idiom for the v6 crash file.
        (
            "collapsed/**/synthesis.md",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        (
            "collapsed/skills/**/synthesis.md",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        (
            "collapsed/**/reference/*",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        # A middle directory, not only suffixes that run to the path's end.
        (
            "**/reference",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        (
            "**/*.md",
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        # `**` also matches zero segments: `a/**/b` reaches `a/b`.
        ("a/**/b", "a/b/c.md", True),
        ("a/**/b", "a/x/y/b/c.md", True),
        ("a/**/b", "a/b.md", False),
        ("a/**/b", "a/x/b.md/c", False),
        # A literal dot is escaped, not a regex any-char.
        (".git", "xgit", False),
        (".git", ".git/config", True),
        # Without `**`, a rule is anchored at the context root.
        ("*.md", "collapsed/skills/x.md", False),
        ("docs/research/*.md", "docs/research/x.md", True),
        ("**/__pycache__", "atlas_reviewer/__pycache__/x.pyc", True),
        ("**/*.py[cod]", "atlas_reviewer/cli.pyc", True),
        ("**/*.py[cod]", "atlas_reviewer/cli.py", False),
        (
            "atlas_reviewer/fixtures/*",
            "atlas_reviewer/fixtures/eval-references/x.json",
            True,
        ),
        # Docker runs filepath.Clean over every rule first, so these are
        # the rules they look like.
        ("a//b", "a/b/c.md", True),
        ("./collapsed", "collapsed/skills/x.md", True),
        ("collapsed/./skills", "collapsed/skills/x.md", True),
        ("a/../b", "b/c.md", True),
        ("collapsed/", "collapsed/skills/x.md", True),
        # ReadAll strips one leading `/` after Clean, so `/some/path` and
        # `some/path` are equivalent: live excludes, whatever wrote the
        # slash or how many, or what climbed above the root first.
        ("/collapsed", "collapsed/skills/x.md", True),
        ("/collapsed/skills", "collapsed/skills/x.md", True),
        ("//collapsed", "collapsed/skills/x.md", True),
        ("/../collapsed", "collapsed/skills/x.md", True),
        ("/x/../../collapsed", "collapsed/skills/x.md", True),
        # A `..` climb that survives Clean stays above the context root;
        # the compiled `^\.\./...$` matches no relative path, in both
        # engines.
        ("!x/../../y", "y", False),
        ("../collapsed", "collapsed/skills/x.md", False),
    ],
)
def test_a_dockerignore_rule_hides_at_least_what_docker_would(
    rule: str, rel: str, hides: bool
):
    """The guard is at least as strict as Docker, and where it diverges
    from BuildKit -- an exception's descent into an excluded directory,
    a wider mid-segment `**` -- it only over-reports hiding."""
    assert _dockerignore_hides([rule], rel) is hides


@pytest.mark.parametrize(
    ("rule", "rel"),
    [
        # An escaped wildcard is a plausible authoring mistake; the guard
        # refuses rather than mis-translating it.
        ("foo\\*bar", "a/b.md"),
        ("collapsed/**/synthesis\\.md", "collapsed/skills/x.md"),
        # `[!` is a positive class in Go and a negated one in gitignore,
        # so `[!n]ollapsed/skills` hides the tree in Docker; the guard
        # refuses instead of picking one reading.
        ("[!n]ollapsed/skills", "collapsed/skills/x.md"),
        ("![!a]", "a/x.md"),
        # A POSIX class passes raw into Go's RE2, where `[[:alpha:]]` is
        # any letter -- `[[:alpha:]]ollapsed/**` hides the whole tree --
        # while Python re reads those characters as a different language.
        ("[[:alpha:]]ollapsed/**", "collapsed/skills/x.md"),
        ("[[:^alpha:]]/x", "1/x"),
        # RE2 allows `[` inside a class; the translator does not model it.
        ("[a[b]/x", "ab/x"),
    ],
)
def test_a_rule_the_guard_cannot_model_fails_closed(rule: str, rel: str):
    with pytest.raises(ValueError, match="unsupported .dockerignore syntax"):
        _dockerignore_hides([rule], rel)


@pytest.mark.parametrize(
    "source",
    [
        "atlas_reviewer/[!a]*.py",
        "atlas_reviewer/[[:alpha:]]*.py",
        "atlas_reviewer/\\*.py",
    ],
)
def test_a_copy_source_the_translator_cannot_model_fails_closed(source: str):
    with pytest.raises(ValueError, match="unsupported .dockerignore syntax"):
        image_path_of(
            Path("atlas_reviewer/cli.py"), [(source, "/opt/atlas/atlas_reviewer")]
        )


@pytest.mark.parametrize(
    ("rules", "rel", "hides"),
    [
        # The committed fixtures negation: last matching rule wins, so the
        # `!` rules re-include what `atlas_reviewer/fixtures/*` excluded.
        (
            [
                "atlas_reviewer/fixtures/*",
                "!atlas_reviewer/fixtures/eval-references",
                "!atlas_reviewer/fixtures/eval-references/**",
            ],
            "atlas_reviewer/fixtures/eval-references/x.json",
            False,
        ),
        # Docker (classic builder) prunes an excluded directory, so this
        # file stays out; BuildKit instead descends when the exception's
        # literal reaches below the excluded dir and would ship it. The
        # guard models the classic walk, so this is its known strictness
        # gap: over-reporting only, never under.
        (["dir", "!dir/file.md"], "dir/file.md", True),
        # BuildKit's exception descent into an excluded directory is not
        # modeled by this walk: when the guard prunes, it may report a
        # file hidden that a `!` exception reaching below the dir would
        # ship. This case is that known strictness gap -- over-reporting
        # only, never under.
        (["dir", "!dir/sub/**"], "dir/sub/x.md", True),
        (["dir/*", "!dir"], "dir/x.md", True),
        # A file-level exclude is re-includable by a later `!`.
        (["*.md", "!README.md"], "README.md", False),
        # ReadAll normalizes `!/collapsed/skills` to `!collapsed/skills`:
        # a live re-include that rescues the tree the exclude hid, and
        # BuildKit ships the file (verified against the real matcher).
        (
            ["collapsed/skills", "!/collapsed/skills"],
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            False,
        ),
        # The round-3 review's three fuzz shapes, re-read under ReadAll:
        # each `!` exception normalizes to a live pattern and the file
        # ships, as the real matcher confirms.
        (["[^a]", "!//?"], "y", False),
        (["y", "!/?"], "y/c", False),
        (["**//", "c*", "!/**/**/y/"], "y", False),
        # ReadAll makes this exception live and its literal reaches below
        # the excluded dir, so BuildKit descends and ships the file; the
        # guard's classic walk prunes at the dir -- the same known
        # strictness gap as `!dir/file.md`, over-reporting only.
        (
            [
                "collapsed/skills",
                "!/collapsed/skills/reviewing-a-change/reference/synthesis.md",
            ],
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            True,
        ),
        # The same exception without the slash, where Docker acts on it:
        # it rescues the file at the node the walk reaches.
        (
            [
                "collapsed/**/synthesis.md",
                "!collapsed/skills/reviewing-a-change/reference/synthesis.md",
            ],
            "collapsed/skills/reviewing-a-change/reference/synthesis.md",
            False,
        ),
        # ReadAll keeps the negation on `!../../*`, but patternmatcher.New
        # then cleans the `!`-attached output before reading `!`, and that
        # Clean eats it -- the `..` pops the `!..` segment -- leaving the
        # exclude-everything rule `*`. Found by the fuzz against the real
        # matcher; the pre-fix guard read `!` off the ReadAll output and
        # called the rule an inert exception.
        (["!../..//./*"], "y", True),
        (
            [
                "!../..//./*",
                "!collapsed/../collapsed/./[^a]",
                "/[a]/./skills",
                "/reference/?/synthesis.md/skills",
            ],
            "y/a/b",
            True,
        ),
        # ReadAll normalizes `![a]/../y` to the live re-include `!y`
        # (the `!` is read before Clean and never eaten there).
        (["y", "![a]/../y"], "y", False),
    ],
)
def test_dockerignore_rules_apply_in_order(rules: list[str], rel: str, hides: bool):
    """The last matching rule decides each node the walk reaches. The
    first caveat case is the guard's known strictness gap against
    BuildKit (see its comment); the rest agree with Docker."""
    assert _dockerignore_hides(rules, rel) is hides


def test_no_dockerignore_rule_hides_a_runtime_read():
    rules = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for path in runtime_read_files():
        rel = path.relative_to(ROOT).as_posix()
        assert not _dockerignore_hides(rules, rel), rel


def test_no_dockerfile_specific_ignore_file_replaces_the_guarded_one():
    """The guards here read the root `.dockerignore` only. BuildKit
    prefers `<dockerfile>.dockerignore` beside the Dockerfile when one
    exists, and both Fly configs build `Dockerfile`, so adding a
    `Dockerfile.dockerignore` would leave those guards checking a file
    the build no longer reads. A commit that adds it fails here."""
    assert not (ROOT / "Dockerfile.dockerignore").exists(), (
        "Dockerfile.dockerignore would replace .dockerignore for the image "
        "build, and the ignore-file guards in this module read only "
        ".dockerignore"
    )


def test_secret_files_stay_out_of_git_and_the_build_context():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for pattern in SECRET_FILE_PATTERNS:
        assert pattern in gitignore
        assert f"**/{pattern}" in dockerignore


def test_entrypoint_does_not_print_the_environment():
    assert ENTRYPOINT.startswith("#!/bin/sh\n")
    assert "set -eu" in ENTRYPOINT
    for name in SECRET_NAMES:
        assert name not in ENTRYPOINT
    code = "\n".join(
        line for line in ENTRYPOINT.splitlines() if not line.lstrip().startswith("#")
    )
    # `--bounding-set` is a setpriv flag, not the `set` builtin.
    assert not re.search(
        r"(?<!-)\b(?:printenv|env|export|set)\b", code.replace("set -eu", "")
    )
    assert '$@" >' not in code
    subprocess.run(["sh", "-n", str(ENTRYPOINT_PATH)], check=True)


STUB_CLI = """\
import os, pathlib, signal, sys, time
from atlas_reviewer.stops import install_interrupts

marker = pathlib.Path(os.environ["STUB_MARKER"])
if sys.argv[1] == "boot":
    marker.write_text("booting")
    time.sleep(30)
install_interrupts()
received = marker.with_name("signals")
for sig in (signal.SIGINT, signal.SIGTERM):
    def record(signum, frame, installed=signal.getsignal(sig)):
        with received.open("a") as f:
            f.write(signal.Signals(signum).name + "\\n")
        installed(signum, frame)
    signal.signal(sig, record)
marker.write_text(" ".join(sys.argv[1:]))
if sys.argv[1] == "exit":
    sys.exit(int(sys.argv[2]))
try:
    time.sleep(30)
finally:
    marker.write_text("finally started")
    time.sleep(1 if sys.argv[1] == "slow-cleanup" else 0)
    marker.write_text("finally ran")
"""


@pytest.fixture
def entrypoint(tmp_path):
    """The real entrypoint with /home/atlas moved under tmp_path, its
    ``/usr/bin/id -u`` call aimed at a stub that always reports a non-root
    uid, and a `python` on PATH that runs a stub CLI instead of the
    controller.

    The real entrypoint's root branch (uid 10001, created only inside the
    Dockerfile's image) is what these tests' own process uid is not
    standing in for -- they exercise the CLI-dispatch/signal-forwarding
    behaviour after the privilege drop, not the drop itself (that's
    `test_image_is_pinned_python_312_slim_installed_with_hashes_as_non_root`
    here and `test_the_entrypoint_chowns_the_volume_before_dropping_root`
    in `test_service_deploy.py`, both plain text assertions against the
    real file). Stubbing `id` makes that
    true regardless of whether the test process's real uid happens to be
    0 (an agent sandbox or root dev container) or not (CI's `runner` user)
    -- see #994.
    """
    home = tmp_path / "home"
    home.mkdir()
    script = tmp_path / "entrypoint.sh"
    script.write_text(
        entrypoint_with_bare_id(ENTRYPOINT).replace("/home/atlas", str(home))
    )
    stub = tmp_path / "stub_cli.py"
    stub.write_text(STUB_CLI)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "python"
    wrapper.write_text(
        f'#!/bin/sh\n[ "$1 $2" = "-m atlas_reviewer" ] || exit 99\nshift 2\n'
        f'exec "{sys.executable}" "{stub}" "$@"\n'
    )
    wrapper.chmod(0o755)
    write_stub_id(bin_dir)
    marker = tmp_path / "marker"

    def start(*args, **env):
        environ = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(ROOT),
            "STUB_MARKER": str(marker),
            **env,
        }
        return subprocess.Popen(
            ["sh", str(script), *args],
            env=environ,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    return start, home, marker


def wait_for(path, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.05)


def test_without_a_hold_the_entrypoint_execs_the_cli_and_writes_the_event(entrypoint):
    start, home, marker = entrypoint
    proc = start("exit", "4", ATLAS_EVENT_JSON='{"pr_number": 1}')
    assert proc.wait(timeout=10) == 4
    assert marker.read_text() == "exit 4"
    event = home / "event.json"
    assert event.read_text() == '{"pr_number": 1}\n'
    assert event.stat().st_mode & 0o077 == 0
    assert not (home / "out").exists()


def test_a_hold_records_the_exit_code_and_ends_on_sigint_with_that_code(entrypoint):
    start, home, _ = entrypoint
    proc = start("exit", "4", ATLAS_HOLD_SECONDS="30")
    code_file = home / "out" / "exit-code"
    wait_for(code_file)
    assert code_file.read_text() == "4\n"
    time.sleep(0.2)
    assert proc.poll() is None, "the Machine should still be held"
    began = time.monotonic()
    proc.send_signal(signal.SIGINT)
    assert proc.wait(timeout=10) == 4
    assert time.monotonic() - began < 5


def test_a_hold_of_zero_exits_right_after_the_cli(entrypoint):
    start, home, _ = entrypoint
    proc = start("exit", "0", ATLAS_HOLD_SECONDS="0")
    assert proc.wait(timeout=10) == 0
    assert (home / "out" / "exit-code").read_text() == "0\n"
    assert "review exited 0; holding 0s" in proc.stderr.read()


def wait_for_text(path, text, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not (path.exists() and path.read_text() == text):
        assert time.monotonic() < deadline, f"{path} never read {text!r}"
        time.sleep(0.02)


def test_a_stop_before_the_cli_is_ready_still_ends_it_without_a_hold(entrypoint):
    """The CLI has started but not installed its handlers, so the
    forwarded SIGTERM ends it with the default action."""
    start, home, marker = entrypoint
    proc = start("boot", ATLAS_HOLD_SECONDS="30")
    wait_for_text(marker, "booting")
    proc.send_signal(signal.SIGINT)
    assert proc.wait(timeout=10) == 128 + signal.SIGTERM
    assert (home / "out" / "exit-code").read_text() == f"{128 + signal.SIGTERM}\n"
    assert "holding" not in proc.stderr.read()


def test_sigint_during_the_review_reaches_the_cli_finally_and_skips_the_hold(
    entrypoint,
):
    """The entrypoint forwards the stop as SIGTERM, because `sh` starts
    the CLI with SIGINT ignored; the CLI unwinds and exits as for SIGINT."""
    start, home, marker = entrypoint
    proc = start("wait", ATLAS_HOLD_SECONDS="30")
    wait_for_text(marker, "wait")
    proc.send_signal(signal.SIGINT)
    status = proc.wait(timeout=10)
    assert marker.read_text() == "finally ran"
    assert marker.with_name("signals").read_text() == "SIGTERM\n"
    assert status == 128 + signal.SIGINT
    assert (home / "out" / "exit-code").read_text() == f"{status}\n"
    assert "holding" not in proc.stderr.read()


def test_a_second_stop_cannot_cut_the_cli_cleanup_short(entrypoint):
    start, home, marker = entrypoint
    proc = start("slow-cleanup", ATLAS_HOLD_SECONDS="30")
    wait_for_text(marker, "slow-cleanup")
    proc.send_signal(signal.SIGTERM)
    wait_for_text(marker, "finally started")
    proc.send_signal(signal.SIGTERM)
    status = proc.wait(timeout=10)
    assert marker.read_text() == "finally ran"
    assert marker.with_name("signals").read_text() == "SIGTERM\n"
    assert status == 128 + signal.SIGINT
    assert (home / "out" / "exit-code").read_text() == f"{status}\n"


@pytest.mark.parametrize("hold", ["ten", "-1", "1.5"])
def test_a_hold_that_is_not_whole_seconds_is_refused_before_the_cli(entrypoint, hold):
    start, _, marker = entrypoint
    proc = start("exit", "0", ATLAS_HOLD_SECONDS=hold)
    assert proc.wait(timeout=10) == 2
    assert not marker.exists()


def test_the_cli_unwinds_on_sigint_even_when_started_with_it_ignored():
    code = (
        "import os, signal, time\n"
        "from atlas_reviewer.stops import install_interrupts\n"
        "install_interrupts()\n"
        "try:\n"
        "    os.kill(os.getpid(), signal.SIGINT)\n"
        "    time.sleep(10)\n"
        "finally:\n"
        "    print('finally ran', flush=True)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.stdout == "finally ran\n"
    assert proc.returncode == -signal.SIGINT


def shell_blocks(text: str) -> list[str]:
    return re.findall(r"```sh\n(.*?)```", text, flags=re.DOTALL)


class ShellCommand(NamedTuple):
    """One command from a fenced block.

    ``prefix`` holds a leading ``timeout <seconds>``, ``env``, or
    ``NAME=value``. ``program`` is the argv those wrappers run. A full-line
    comment is not a command.
    """

    prefix: tuple[str, ...]
    program: tuple[str, ...]


_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _peel_wrappers(words: list[str]) -> ShellCommand:
    index = 0
    while index < len(words):
        word = words[index]
        if word == "timeout" and index + 1 < len(words) and words[index + 1].isdigit():
            index += 2
            continue
        if word == "env":
            index += 1
            while index < len(words):
                if words[index] == "-u" and index + 1 < len(words):
                    index += 2
                    continue
                if words[index].startswith("-") or _ASSIGNMENT.match(words[index]):
                    index += 1
                    continue
                break
            continue
        if _ASSIGNMENT.match(word):
            index += 1
            continue
        break
    return ShellCommand(tuple(words[:index]), tuple(words[index:]))


def shell_commands(block: str) -> list[ShellCommand]:
    """Commands in one fenced sh block, comments dropped, wrappers kept."""
    lines = []
    for line in block.replace("flyp() {", "").splitlines():
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(re.sub(r"\s+#.*$", "", line))
    joined = re.sub(r"\\\n\s*", " ", "\n".join(lines))
    commands = []
    for segment in re.split(r"\n|\|\||&&|\||;|\$\(|\(|\)", joined):
        words = segment.split()
        if not words or words[0].startswith("#"):
            continue
        commands.append(_peel_wrappers(words))
    return commands


def fly_invocations(text: str) -> list[ShellCommand]:
    found = []
    for block in shell_blocks(text):
        for command in shell_commands(block):
            if command.program and command.program[0] in ("fly", "flyp"):
                found.append(command)
    return found


def _is_machine_run(command: ShellCommand) -> bool:
    return command.program[:3] in {
        ("fly", "machine", "run"),
        ("flyp", "machine", "run"),
    }


def _assigns_api_token(words: tuple[str, ...]) -> bool:
    """True when any argv word carries ``FLY_API_TOKEN=``.

    ``--env=FLY_API_TOKEN=...`` contains the assignment without starting
    with it. ``-e`` and ``--env`` put ``FLY_API_TOKEN=...`` in the next word.
    """
    return any("FLY_API_TOKEN=" in word for word in words)


def fly_commands(text: str) -> list[str]:
    return [" ".join(command.program) for command in fly_invocations(text)]


def test_every_runbook_fly_command_names_its_app_or_org():
    commands = fly_commands(RUNBOOK)
    assert len(commands) > 20
    # `wireguard reset` takes the org as a positional argument, and
    # `agent restart` takes none. Both are pinned exactly, including an
    # empty wrapper prefix, by test_a_stuck_tunnel_resets_the_personal_wireguard_peer.
    # A timeout or env wrapper would still match these strings, so that
    # test is what rejects the wrapper.
    allowed_without_flag = {
        'fly "$@"',
        f"flyp apps destroy {APP_NAME} --yes",
        "flyp wireguard reset personal",
        "flyp agent restart",
    }
    for command in commands:
        if command in allowed_without_flag:
            continue
        assert "--app atlas-reviewer" in command or "--org personal" in command, command


def test_only_the_token_mint_and_the_wrapper_call_fly_without_the_org_token():
    invocations = fly_invocations(RUNBOOK)
    for command in invocations:
        assert "env" not in command.prefix, command
        assert not _assigns_api_token(command.prefix + command.program), command
    bare = [" ".join(c.program) for c in invocations if c.program[0] == "fly"]
    mint = (
        "fly tokens create org --org personal --name atlas-reviewer "
        '--expiry 168h > "$SECRETS_DIR/fly-personal.token"'
    )
    runs = [c for c in invocations if _is_machine_run(c)]
    # The held review is the one flyp machine run. Every other machine
    # run is a raw fly command: timeout cannot call the flyp function.
    # An extra `timeout 45 flyp machine run` is a machine run too.
    held = [c for c in runs if c.program[0] == "flyp"]
    one_off = [c for c in runs if c.program[0] == "fly"]
    assert bare == [mint, 'fly "$@"', *[" ".join(c.program) for c in one_off]]
    assert len(held) == 1 and held[0].prefix == ()
    assert "--rm" not in held[0].program and "--detach" not in held[0].program
    assert len(one_off) == 3
    detached = [c for c in one_off if "--detach" in c.program]
    wrapped = [c for c in one_off if c.prefix == ("timeout", "45")]
    assert len(detached) == 1 and len(wrapped) == 2
    assert set(detached + wrapped) == set(one_off)
    assert "timeout" not in detached[0].prefix
    assert "--sequence" in detached[0].program and "review" in detached[0].program
    for command in one_off:
        assert "--rm" in command.program
        assert "--app" in command.program and "atlas-reviewer" in command.program
    # The token reaches fly through the subshell export, not an argv
    # assignment and not an exported personal-token name.
    exports = [
        command.program
        for block in shell_blocks(RUNBOOK)
        for command in shell_commands(block)
        if command.program[:1] == ("export",)
    ]
    assert ("export", 'FLY_API_TOKEN="$FLY_PERSONAL_API_TOKEN"') in [
        (words[0], words[1]) for words in exports if len(words) > 1
    ]
    assert not any(
        word.startswith("FLY_PERSONAL_API_TOKEN") for words in exports for word in words
    )


def test_runbook_creates_the_app_if_missing_before_setting_secrets():
    assert (
        "flyp apps list --org personal --quiet | grep -qx atlas-reviewer ||\n"
        "  flyp apps create atlas-reviewer --org personal"
    ) in RUNBOOK
    assert RUNBOOK.index("## Create the app") < RUNBOOK.index("## Secrets")


def test_runbook_keeps_secrets_files_outside_the_checkout():
    assert 'SECRETS_DIR="$HOME/atlas-secrets"' in RUNBOOK
    assert '>> "$SECRETS_DIR/secrets.env")' in RUNBOOK
    assert (
        'flyp secrets import --stage --app atlas-reviewer < "$SECRETS_DIR/secrets.env"'
        in RUNBOOK
    )
    assert "/path/to/" not in RUNBOOK
    for name in SECRET_NAMES:
        assert name in RUNBOOK
    for forbidden in ("BEGIN PRIVATE KEY", "sk-or-", "ghp_", "github_pat_", "FlyV1"):
        assert forbidden not in RUNBOOK
        assert forbidden not in DOCKERFILE


def block_with(marker: str) -> str:
    (block,) = [b for b in shell_blocks(RUNBOOK) if marker in b]
    return block


def test_the_private_key_append_is_safe_to_run_twice(tmp_path):
    (tmp_path / "github-app.pem").write_text("FAKE-KEY-LINE-1\nFAKE-KEY-LINE-2\n")
    env = {**os.environ, "SECRETS_DIR": str(tmp_path)}
    for _ in range(2):
        subprocess.run(["sh", "-c", block_with("github-app.pem")], env=env, check=True)
    secrets = tmp_path / "secrets.env"
    assert secrets.read_text() == (
        "ATLAS_GITHUB_APP_PRIVATE_KEY=FAKE-KEY-LINE-1\\nFAKE-KEY-LINE-2\\n\n"
    )
    assert secrets.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(("age_h", "warns"), [(1, False), (150, True)])
def test_runbook_warns_before_the_fly_token_expires(tmp_path, age_h, warns):
    (tmp_path / "fly-personal.minted").write_text(
        f"{int(time.time()) - age_h * 3600}\n"
    )
    check = block_with("minted=$(cat")
    proc = subprocess.run(
        ["sh", "-c", check], env={**os.environ, "SECRETS_DIR": str(tmp_path)},
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert ("renew it" in proc.stdout) is warns
    assert 'date +%s > "$SECRETS_DIR/fly-personal.minted"' in RUNBOOK
    assert "To renew, run the mint block again" in RUNBOOK


def test_the_copy_step_survives_a_missing_file():
    copy = block_with("flyp ssh sftp get /home/atlas/out/draft.md")
    for name in ("draft.md", "events.jsonl"):
        assert f'|| echo "no {name} on the Machine"' in copy


def test_an_unverified_cleanup_in_the_draft_sends_the_operator_to_sweep_by_name():
    check = block_with("destroy was NOT verified")
    assert '"$RUN_DIR/draft.md"' in check
    assert RUNBOOK.index(check) < RUNBOOK.index("### Release and destroy the Machine")
    after = RUNBOOK.split(check, 1)[1].split("\n### ", 1)[0]
    assert "sweep --event ... --force-live" in after
    assert "(#recover-a-runner-sprite-by-name)" in after
    assert (
        "destroy was NOT verified" in CLEANUP_SENTENCE[CleanupStatus.DESTROY_UNVERIFIED]
    )


def test_a_review_writes_to_the_machine_disk_and_is_held_not_removed():
    review = block_with("-- review --event")
    assert "--rm" not in review
    for flag in (
        '--name "$NAME"',
        "--restart no",
        "--entrypoint /usr/local/bin/atlas-reviewer",
        '--env ATLAS_EVENT_JSON="$EVENT"',
        "--env ATLAS_HOLD_SECONDS=",
        "--out /home/atlas/out/draft.md",
        "--events /home/atlas/out/events.jsonl",
    ):
        assert flag in review
    assert "--port" not in review
    short = [
        b
        for b in shell_blocks(RUNBOOK)
        if "-- sweep --event" in b or b.rstrip().endswith("-- probe-runner\n)")
    ]
    assert len(short) == 2
    review_seq = block_with("-- probe-runner --sequence review")
    for block in (*short, review_seq):
        runs = [c for c in shell_commands(block) if _is_machine_run(c)]
        assert len(runs) == 1, block
        assert runs[0].program[0] == "fly"
        assert "--rm" in runs[0].program
        assert "--restart" in runs[0].program and "no" in runs[0].program
        assert "env" not in runs[0].prefix
        assert not _assigns_api_token(runs[0].prefix + runs[0].program)
        commands = shell_commands(block)
        assert ("unset", "FLY_ACCESS_TOKEN") in [c.program for c in commands]
        assert ("export", 'FLY_API_TOKEN="$FLY_PERSONAL_API_TOKEN"') in [
            c.program for c in commands
        ]
    for block in short:
        (run,) = [c for c in shell_commands(block) if _is_machine_run(c)]
        assert run.prefix == ("timeout", "45")
        assert "--detach" not in run.program
    (review_run,) = [c for c in shell_commands(review_seq) if _is_machine_run(c)]
    # Any timeout wrapper, not only `timeout 45`. A `timeout 90` in front
    # of this fly would cut off a review sequence that is still working.
    assert "timeout" not in review_run.prefix
    assert "--detach" in review_run.program
    assert review_run.program[review_run.program.index("--event") + 1] == (
        "/home/atlas/event.json"
    )
    assert review_run.program[review_run.program.index("--tools") + 1] == "review"
    recover = RUNBOOK.split("### Recover a runner Sprite by name", 1)[1]
    before_seq, after_seq = recover.split("-- probe-runner --sequence review", 1)
    # Each empty-id stop is its own sentence. Removing either one leaves
    # the other in place.
    assert "If `MACHINE_ID` is empty, stop. Read the Machine list" in before_seq
    assert (
        "If `MACHINE_ID` is empty, stop and read the Machine list, as above."
        in after_seq
    )
    assert "If `MACHINE_ID` is empty, stop. Read the Machine list" not in after_seq
    review_at = RUNBOOK.index("-- probe-runner --sequence review")
    wait_line = (
        'flyp machine wait "$MACHINE_ID" --app atlas-reviewer '
        "--state destroyed --wait-timeout 1h"
    )
    logs_line = 'flyp logs --app atlas-reviewer --machine "$MACHINE_ID" --no-tail'
    wait_at = RUNBOOK.index(wait_line, review_at)
    logs_at = RUNBOOK.index(logs_line, review_at)
    restage_at = RUNBOOK.index("grep -E", review_at)
    assert review_at < wait_at < logs_at < restage_at
    assert "Main child exited normally with code: 0" in RUNBOOK[review_at:logs_at]
    assert "Do not stage the key" in RUNBOOK[logs_at:restage_at]
    assert "flyp secrets list --app atlas-reviewer" in block_with("grep -E")


@pytest.mark.parametrize(
    ("block", "prefix", "program", "assigns"),
    [
        (
            (
                "# timeout 45 fly machine run --app atlas-reviewer\n"
                "fly machine run --app atlas-reviewer\n"
            ),
            (),
            ("fly", "machine", "run", "--app", "atlas-reviewer"),
            False,
        ),
        (
            'timeout 45 flyp machine run "$IMAGE" --app atlas-reviewer --rm\n',
            ("timeout", "45"),
            ("flyp", "machine", "run", '"$IMAGE"', "--app", "atlas-reviewer", "--rm"),
            False,
        ),
        (
            "env FLY_API_TOKEN=staged fly machine run --app atlas-reviewer\n",
            ("env", "FLY_API_TOKEN=staged"),
            ("fly", "machine", "run", "--app", "atlas-reviewer"),
            True,
        ),
        (
            "fly machine run --env=FLY_API_TOKEN=staged --app atlas-reviewer\n",
            (),
            (
                "fly",
                "machine",
                "run",
                "--env=FLY_API_TOKEN=staged",
                "--app",
                "atlas-reviewer",
            ),
            True,
        ),
        (
            "fly machine run -e FLY_API_TOKEN=staged --app atlas-reviewer\n",
            (),
            (
                "fly",
                "machine",
                "run",
                "-e",
                "FLY_API_TOKEN=staged",
                "--app",
                "atlas-reviewer",
            ),
            True,
        ),
        (
            "fly machine run --env FLY_API_TOKEN=staged --app atlas-reviewer\n",
            (),
            (
                "fly",
                "machine",
                "run",
                "--env",
                "FLY_API_TOKEN=staged",
                "--app",
                "atlas-reviewer",
            ),
            True,
        ),
        (
            "timeout 90 fly machine run --detach --app atlas-reviewer\n",
            ("timeout", "90"),
            ("fly", "machine", "run", "--detach", "--app", "atlas-reviewer"),
            False,
        ),
    ],
)
def test_the_shell_parser_keeps_wrappers_and_drops_comments(
    block: str,
    prefix: tuple[str, ...],
    program: tuple[str, ...],
    assigns: bool,
):
    commands = [
        command
        for command in shell_commands(block)
        if command.program and command.program[0] in ("fly", "flyp")
    ]
    assert commands == [ShellCommand(prefix, program)]
    assert _assigns_api_token(commands[0].prefix + commands[0].program) is assigns


def test_a_review_is_waited_for_copied_released_and_destroyed_in_that_order():
    steps = [
        "cat /home/atlas/out/exit-code",
        "flyp ssh sftp get /home/atlas/out/draft.md",
        "flyp ssh sftp get /home/atlas/out/events.jsonl",
        "flyp image show --app atlas-reviewer",
        'flyp machine stop "$MACHINE_ID" --app atlas-reviewer\n',
        'flyp machine wait "$MACHINE_ID" --app atlas-reviewer --state stopped',
        'flyp machine destroy "$MACHINE_ID" --app atlas-reviewer\n',
    ]
    positions = [RUNBOOK.index(step) for step in steps]
    assert positions == sorted(positions)
    assert 'RUN_DIR="$HOME/atlas-runs/$NAME"' in RUNBOOK
    assert RUNBOOK.index("flyp machine list --app atlas-reviewer") < RUNBOOK.index(
        "-- review --event"
    )


def heading_body(heading: str, text: str | None = None) -> str:
    """Text from a heading through the next heading of the same or higher level.

    A ``#`` at column 0 inside a fenced block is not a heading. An unclosed
    fence hides every later heading, because the rest of the text stays inside
    that fence.
    """
    source = RUNBOOK if text is None else text
    start = source.index(f"{heading}\n")
    level = len(heading) - len(heading.lstrip("#"))
    rest = source[start + len(heading) + 1 :]
    in_fence = False
    kept: list[str] = []
    for line in rest.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            kept.append(line)
            continue
        if not in_fence and re.match(rf"#{{1,{level}}} ", line):
            break
        kept.append(line)
    return "".join(kept)


def flattened(text: str) -> str:
    return " ".join(text.split())


class PollLoop(NamedTuple):
    """One ``while`` poll in a fenced block, comments already dropped."""

    sleep_seconds: int
    deadline_seconds: int
    grep_argv: tuple[str, ...] | None


def _comment_stripped(block: str) -> str:
    lines = []
    for line in block.splitlines():
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(re.sub(r"\s+#.*$", "", line))
    return re.sub(r"\\\n\s*", " ", "\n".join(lines))


_START_LINE = re.compile(r"(?m)^start=\$\(\(\s*\$\(\s*date \+%s\s*\)\s*\)\)\s*$")
_LOOP_CONDITION = re.compile(
    r'^\[\s*-z\s+"\$[A-Za-z_][A-Za-z0-9_]*"\s*\]'
    r"\s*&&\s*"
    r'\[\s*"\$\(date \+%s\)"\s*-lt\s*"\$\(\(\s*start \+\s*3600\s*\)\)"\s*\]$'
)


def poll_loops(block: str) -> list[PollLoop]:
    """Sleep from the ``while`` body, deadline from the ``while`` condition.

    Full-line comments are dropped first, so a pattern that lives only in a
    comment is not part of the ``grep`` command. ``start=$(( $(date +%s) ))``
    must be the line before the ``while`` and must not appear in the body.
    The condition must be ``[ -z "$var" ] && [ "$(date +%s)" -lt "$(( start + 3600 ))" ]``.
    """
    code = _comment_stripped(block)
    found = []
    previous = 0
    for match in re.finditer(r"while\b(.*?)\bdo\b(.*?)done", code, flags=re.DOTALL):
        condition, body = match.group(1), match.group(2)
        before = code[previous : match.start()]
        assert len(_START_LINE.findall(before)) == 1, block
        assert not re.search(r"(?m)^start=", body), block
        condition = condition.strip().removesuffix(";").strip()
        assert _LOOP_CONDITION.fullmatch(condition), condition
        sleeps = [int(n) for n in re.findall(r"(?m)^\s*sleep\s+(\d+)\s*$", body)]
        deadlines = [int(n) for n in re.findall(r"start \+\s*(\d+)", condition)]
        assert len(sleeps) == 1, block
        assert deadlines == [3600], block
        greps = re.findall(r"(?m)^\s*(grep\b.*?)\s*(?:\|\||$)", body)
        assert len(greps) <= 1, block
        grep_argv = tuple(shlex.split(greps[0])) if greps else None
        found.append(PollLoop(sleeps[0], deadlines[0], grep_argv))
        previous = match.end()
    return found


def _e_patterns(argv: tuple[str, ...]) -> tuple[str, ...]:
    patterns = []
    index = 0
    while index < len(argv):
        if argv[index] == "-e":
            patterns.append(argv[index + 1])
            index += 2
            continue
        index += 1
    return tuple(patterns)


def test_heading_body_ignores_a_hash_inside_a_fence():
    sample = "### First\n\n```sh\n# Second\necho hi\n```\n\nstill in first\n\n### Second\n\ngone\n"
    body = heading_body("### First", sample)
    assert "still in first" in body
    assert "# Second" in body
    assert "gone" not in body


def test_a_stuck_tunnel_resets_the_personal_wireguard_peer():
    wait = heading_body("### Wait for the review to exit")
    assert (
        "Error: tunnel unavailable: Error contacting Fly.io API when probing "
        '"personal": timed out (context deadline exceeded)'
    ) in wait
    flat = flattened(wait)
    assert "stale WireGuard peer" in flat
    assert "A likely cause is a stale" in flat
    assert "the run did not confirm it" in flat
    assert "not the slow first connection" in flat
    assert "no `tunnel unavailable` line" in flat
    assert "WireGuard-over-WebSockets" in flat
    assert "did not isolate which of those changes" in flat
    assert "not a documented Fly behavior" in flat
    assert "evening of 2026-11-11, with flyctl" in flat
    resets = [
        command
        for command in fly_invocations(wait)
        if command.program[:3] == ("flyp", "wireguard", "reset")
    ]
    assert resets == [ShellCommand((), ("flyp", "wireguard", "reset", "personal"))]
    restarts = [
        command
        for command in fly_invocations(wait)
        if command.program[:2] == ("flyp", "agent")
    ]
    assert restarts == [ShellCommand((), ("flyp", "agent", "restart"))]
    copy = flattened(heading_body("### Copy the output off"))
    assert "tunnel unavailable" in copy
    assert "#wait-for-the-review-to-exit" in copy
    assert "sftp worked a few seconds after those steps" in copy


def _logs_polls(text: str) -> list[tuple[str, ShellCommand]]:
    expected = (
        "flyp",
        "logs",
        "--app",
        "atlas-reviewer",
        "--machine",
        '"$MACHINE_ID"',
        "--no-tail",
    )
    found = []
    for block in shell_blocks(text):
        logs = [
            command
            for command in shell_commands(block)
            if command.program[:3] == ("flyp", "logs", "--app")
        ]
        if not logs:
            continue
        assert logs == [ShellCommand((), expected)], block
        found.append((block, logs[0]))
    return found


def test_an_early_flyctl_return_is_polled_until_the_machines_own_line():
    recover = heading_body("### Recover a runner Sprite by name")
    flat = flattened(recover)
    assert 'returned at "Machine started" with wrapper status 0' in flat
    assert "Neither flyctl's exit status nor its return means the run finished" in flat
    assert "not a documented Fly behavior" in flat
    assert "evening of 2026-11-11, with flyctl" in flat
    assert "Do not take one `--no-tail` fetch right after flyctl returns." in flat
    assert "or until one hour passes, the same bound as the review poll" in flat
    assert '`--detach` returning, like the sweep returning at "Machine started"' in flat
    polls = _logs_polls(recover)
    # The sweep poll, the protocol-probe poll, and the one-shot read after
    # a wait that returned. A comment or a timeout wrapper cannot satisfy
    # the --machine pin: _logs_polls checks the peeled fly argv.
    assert len(polls) == 3
    sweep_block, probe_block, after_wait = (block for block, _ in polls)
    (sweep_poll,) = poll_loops(sweep_block)
    (probe_poll,) = poll_loops(probe_block)
    assert poll_loops(after_wait) == []
    assert sweep_poll.sleep_seconds > 0
    assert probe_poll.sleep_seconds > 0
    assert sweep_poll.deadline_seconds == 3600
    assert probe_poll.deadline_seconds == 3600
    # The exit line covers every Sprite the sweep found, or that it found
    # none. One Sprite's own line covers only that one.
    assert sweep_poll.grep_argv == (
        "grep",
        "-F",
        "-e",
        "Main child exited normally with code:",
    )
    assert probe_poll.grep_argv == (
        "grep",
        "-F",
        "-e",
        "Main child exited normally with code:",
    )
    assert _e_patterns(sweep_poll.grep_argv) == sweep_poll.grep_argv[3::2]
    assert _e_patterns(probe_poll.grep_argv) == (
        "Main child exited normally with code:",
    )
    (exit_block,) = [
        block
        for block in shell_blocks(heading_body("### Wait for the review to exit"))
        if "while " in block
    ]
    (exit_poll,) = poll_loops(exit_block)
    assert exit_poll.grep_argv is None
    assert exit_poll.deadline_seconds == 3600
    assert exit_poll.sleep_seconds > 0
    every_poll = [loop for block in shell_blocks(RUNBOOK) for loop in poll_loops(block)]
    assert every_poll == [exit_poll, sweep_poll, probe_poll]
    # The sweep's poll is the same block, and comes first.
    after_probe = recover.rsplit(probe_block, 1)[1]
    assert after_probe.lstrip("\n").startswith("```")
    probe_fallback = flattened(
        after_probe.split("```", 1)[1]
        .split("```", 1)[0]
        .split("probe-runner --sequence review", 1)[0]
    )
    assert "machine list" in probe_fallback
    assert "--force" in probe_fallback
    assert "sweep its runner by name" in probe_fallback
    assert "wrapper status 124" in flat
    assert "stderr stays on the terminal" in flat
    assert "was not measured" in flat
    assert (
        "One Sprite's `<name>: destroyed (verified absent)` line is not enough" in flat
    )
    assert "With any other code, read that Machine's full log" in flat
    assert (
        "If `$found` is empty after the hour, this Machine may still be running."
        in flat
    )
    destroys = [
        command
        for command in fly_invocations(recover)
        if command.program[:3] == ("flyp", "machine", "destroy")
    ]
    assert destroys == [
        ShellCommand(
            (),
            (
                "flyp",
                "machine",
                "destroy",
                '"$MACHINE_ID"',
                "--app",
                "atlas-reviewer",
                "--force",
            ),
        )
    ]
    (destroy_block,) = [
        block for block in shell_blocks(recover) if "machine destroy" in block
    ]
    assert 'grep -F -q -- "$MACHINE_ID" &&' in flattened(destroy_block)
    assert destroy_block.index("grep -F -q") < destroy_block.index("machine destroy")
    listed = [
        command.program
        for command in shell_commands(destroy_block)
        if command.program[:3] == ("flyp", "machine", "list")
    ]
    assert listed == [("flyp", "machine", "list", "--app", "atlas-reviewer")]
    assert destroy_block.index("machine list") < destroy_block.index("machine destroy")
    assert "as when the sweep poll's `$found` is empty" in flat
    assert (
        "The destroy runs only when the list output contains this Machine's ID:" in flat
    )


def prose_after_fence(section: str, marker: str) -> str:
    """Prose between the fence that contains ``marker`` and the next fence."""
    blocks = [block for block in shell_blocks(section) if marker in block]
    assert len(blocks) == 1, marker
    after_block = section.split(blocks[0], 1)[1]
    assert after_block.lstrip("\n").startswith("```")
    after_close = after_block.split("```", 1)[1]
    return after_close.split("```", 1)[0]


def test_a_failed_machine_wait_still_reaches_its_check():
    waits = [
        command
        for command in fly_invocations(RUNBOOK)
        if command.program[:3] == ("flyp", "machine", "wait")
    ]
    stopped = (
        "flyp",
        "machine",
        "wait",
        '"$MACHINE_ID"',
        "--app",
        "atlas-reviewer",
        "--state",
        "stopped",
    )
    destroyed = (
        "flyp",
        "machine",
        "wait",
        '"$MACHINE_ID"',
        "--app",
        "atlas-reviewer",
        "--state",
        "destroyed",
        "--wait-timeout",
        "1h",
    )
    assert [command.program for command in waits] == [stopped, stopped, destroyed]
    assert all(command.prefix == () for command in waits)
    release = flattened(
        prose_after_fence(
            heading_body("### Release and destroy the Machine"),
            'flyp machine wait "$MACHINE_ID" --app atlas-reviewer --state stopped',
        )
    )
    assert "errors or times out" in release
    assert "that exit is flyctl's, not the review's" in release
    assert "Do not skip `fly machine status`" in release
    assert "no `--force`" in release
    assert "go to [Hard stop](#hard-stop)" in release
    release_logs = [
        command
        for command in fly_invocations(
            heading_body("### Release and destroy the Machine")
        )
        if command.program[:2] == ("flyp", "logs")
    ]
    assert release_logs == [
        ShellCommand(
            (),
            (
                "flyp",
                "logs",
                "--app",
                "atlas-reviewer",
                "--machine",
                '"$MACHINE_ID"',
                "--no-tail",
            ),
        )
    ]
    hard = flattened(
        prose_after_fence(
            heading_body("### Hard stop"),
            'flyp machine wait "$MACHINE_ID" --app atlas-reviewer --state stopped',
        )
    )
    assert "errors or times out" in hard
    assert "does not say the Machine stopped" in hard
    assert "does not say whether `finally` ran" in hard
    assert "Continue to `fly machine destroy --force`" in hard
    assert heading_body("### Hard stop").count("#recover-a-runner-sprite-by-name") == 2
    recover = flattened(
        prose_after_fence(
            heading_body("### Recover a runner Sprite by name"),
            "--wait-timeout 1h",
        )
    )
    assert "errors or times out" in recover
    assert "the exit is flyctl's, not the probe's" in recover
    assert "logs have not been read yet" in recover
    assert "Do not stage the key" in recover
    assert "protocol-probe loop" in recover
    assert "did not show `code: 0`" in recover
    assert "The Machine may still be running" in recover
    assert "did not see `destroyed`" in recover
    assert "destroy it with `--force`" in recover
    assert "sweep its runner by name" in recover
    assert "as when the sweep poll's `$found` is empty" in recover


def test_a_non_rm_stop_kills_a_leftover_flyctl_after_the_machine_is_gone():
    body = flattened(heading_body("### Leftover flyctl after a stop"))
    assert "evening of 2026-11-11, with flyctl" in body
    assert "flyctl's exit means the Machine started" in body
    assert "That is the normal return." in body
    assert "still running 30 seconds after a mid-run `fly machine stop`" in body
    assert "killed it once the Machine had been destroyed" in body
    assert "not a documented Fly behavior" in body
    assert "does not show that every start without `--rm` keeps waiting" in body
    assert "has not returned in its shell" in body
    assert "kill that flyctl" in body
    assert "Ctrl-C" in body
    assert "pgrep -af 'fly machine run'" in body
    assert 'kill "$PID"' in body
    assert "`--name` is this run's name" in body
    assert "`review-pr<PR>-<first 12 chars of the SHA>`" in body
    assert "no `--rm`" in body
    assert "are not the Machine's state" in body
    assert "timeout 45" in body and "--detach" in body
    for heading in (
        "### Release and destroy the Machine",
        "### Hard stop",
    ):
        text = flattened(heading_body(heading))
        assert "#leftover-flyctl-after-a-stop" in text
        assert "If the flyctl that started this Machine is still running" in text


def test_runbook_has_a_hard_stop_and_recovers_sprites_by_name():
    assert (
        'flyp machine stop "$MACHINE_ID" --app atlas-reviewer --signal SIGINT --timeout 120'
        in RUNBOOK
    )
    assert 'flyp machine destroy "$MACHINE_ID" --app atlas-reviewer --force' in RUNBOOK
    assert "`fly apps destroy` does not remove Sprites" in RUNBOOK
    assert "sweep --runner" in RUNBOOK
    assert "runner Sprite for this review:" in RUNBOOK
    recover = RUNBOOK.split("### Recover a runner Sprite by name", 1)[1]
    sweep = block_with("-- sweep --event")
    assert "-- sweep --event /home/atlas/event.json --force-live" in sweep
    assert sweep.rstrip().endswith(")")
    assert recover.index("flyp machine list --app atlas-reviewer") < recover.index(
        sweep
    )


def test_runbook_publishes_a_per_commit_label_and_never_releases():
    assert 'LABEL="reviewer-$(git rev-parse --short=12 HEAD)"' in RUNBOOK
    assert 'IMAGE="registry.fly.io/atlas-reviewer:$LABEL"' in RUNBOOK
    deploys = [c for c in fly_commands(RUNBOOK) if " deploy " in f" {c} "]
    assert deploys
    for command in deploys:
        assert command.startswith("flyp deploy --build-only --push"), command
    assert f"flyp apps destroy {APP_NAME} --yes" in RUNBOOK


def test_runbook_records_the_accepted_costs():
    costs = RUNBOOK.split("## Accepted costs", 1)[1].split("\n## ", 1)[0]
    assert "every Machine of the app" in costs
    assert "whole dev lock" in costs


def test_runbook_keeps_what_the_first_deploy_showed():
    for text in (
        "--depot=false",
        "Do not run `fly secrets deploy`",
        "Main child exited normally with code:",
        "fly machine status <id>",
        "exit_code=",
        "fly logs --no-tail",
        "leave `fly.toml` unchanged",
        "## What the 2026-11-10 deploy showed",
    ):
        assert text in RUNBOOK, text
    assert RUNBOOK.index("flyp logs --app atlas-reviewer") < RUNBOOK.index(
        "-- review --event"
    )
    wait = RUNBOOK.split("### Wait for the review to exit", 1)[1].split("\n### ", 1)[0]
    flat = " ".join(wait.split())
    assert "they appear only when the hold ends or the Machine stops" in flat
    assert "never in place of the poll" in flat
    assert "2026-11-10" not in wait


def test_readme_points_at_the_runbook():
    assert "deploy-fly.md" in README
    assert "D37" in README
    flat = " ".join(README.split())
    for text in (
        "Do not run `fly secrets deploy`",
        "--depot=false",
        "Main child exited normally with code:",
        "exit_code=",
        "leave `fly.toml` unchanged",
        "Start `fly logs` before the run",
    ):
        assert text in flat, text


def test_the_image_installs_git_for_the_history_acquisition() -> None:
    """history_source.py shells out to git; the slim base image has none, and
    without it every service review stages no history and reads incomplete
    (D1334)."""
    text = (Path(__file__).resolve().parents[2] / "Dockerfile").read_text()
    assert re.search(r"apt-get install[^\n]*(\\\n[^\n]*)*\bgit\b", text)
