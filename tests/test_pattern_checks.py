# SPDX-License-Identifier: MIT
"""The deterministic pattern checks (tooling/pattern_checks.py, D1247;
CQA007-CQA008 from D1651):
each rule's hit and its near-miss, the noqa marker, the CLI, and the gate
that keeps every tracked Python file clean, so a pattern the review lenses
used to find by hand fails CI instead."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest

from tooling import pattern_checks
from tooling.pattern_checks import Hit, check_source, is_test_path

SRC = "pkg/module.py"


def _codes(source: str, path: str = SRC) -> list[tuple[int, str]]:
    return [(hit.line, hit.code) for hit in check_source(textwrap.dedent(source), path)]


# --- The gate ---


def test_every_tracked_python_file_passes_the_pattern_checks() -> None:
    hits = pattern_checks.check_paths(pattern_checks.tracked_python_files())
    assert not hits, "pattern checks failed:\n" + "\n".join(map(str, hits))


# --- CQA001: import kept alive with del ---


def test_an_import_deleted_in_the_same_body_is_flagged_at_the_import() -> None:
    source = """
    def test_x():
        from pkg import helper
        del helper
    """
    assert _codes(source) == [(3, "CQA001")]


def test_aliases_and_dotted_imports_bind_the_name_del_names() -> None:
    source = """
    import os.path
    import json as j
    del os, j
    """
    assert _codes(source) == [(2, "CQA001"), (3, "CQA001")]


def test_deleting_a_name_no_import_bound_is_fine() -> None:
    source = """
    def f():
        value = 1
        del value
        import os
        return os
    """
    assert _codes(source) == []


# --- CQA002: HTTP handler without a timeout ---


def test_a_handler_without_a_class_level_timeout_is_flagged() -> None:
    source = """
    import http.server
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pass
    """
    assert _codes(source) == [(3, "CQA002")]


@pytest.mark.parametrize("assignment", ["timeout = 10", "timeout: float = 10.0"])
def test_a_class_level_timeout_satisfies_the_handler_rule(assignment: str) -> None:
    source = f"""
    from http.server import BaseHTTPRequestHandler
    class H(BaseHTTPRequestHandler):
        {assignment}
    """
    assert _codes(source) == []


def test_an_annotation_without_a_value_does_not_set_the_timeout() -> None:
    source = """
    from socketserver import StreamRequestHandler
    class H(StreamRequestHandler):
        timeout: float
    """
    assert _codes(source) == [(3, "CQA002")]


@pytest.mark.parametrize("assignment", ["timeout = None", "timeout: None = None"])
def test_a_class_level_none_is_no_timeout(assignment: str) -> None:
    source = f"""
    from http.server import BaseHTTPRequestHandler
    class H(BaseHTTPRequestHandler):
        {assignment}
    """
    assert _codes(source) == [(3, "CQA002")]


def test_test_modules_are_exempt_from_the_handler_and_call_rules() -> None:
    source = """
    from http.server import BaseHTTPRequestHandler
    from urllib.request import urlopen
    class H(BaseHTTPRequestHandler):
        pass
    urlopen("http://127.0.0.1")
    if raw.isdigit():
        pass
    """
    assert _codes(source, "pkg/tests/test_server.py") == []


# --- CQA003: network call without a timeout ---


@pytest.mark.parametrize(
    "call",
    [
        "urllib.request.urlopen(url)",
        "urlopen(url, data)",
        "http.client.HTTPConnection(host, 443)",
        "HTTPSConnection(host, 443)",
        "socket.create_connection((host, port))",
        "urlopen(url, timeout=None)",
        "urlopen(url, data, None)",
        "HTTPSConnection(host, timeout=None)",
        "socket.create_connection((host, port), None)",
    ],
)
def test_a_network_call_without_a_timeout_is_flagged(call: str) -> None:
    assert _codes(call) == [(1, "CQA003")]


@pytest.mark.parametrize(
    "call",
    [
        "urlopen(url, timeout=5)",
        "urlopen(url, None, 5)",
        "HTTPConnection(host, 443, 5)",
        "HTTPSConnection(host, timeout=5)",
        "socket.create_connection((host, port), 4)",
        "urlopen(url, **options)",
        "urlopen(*args)",
        "client.get(url)",
        "loop.create_connection(factory, host, port)",
    ],
)
def test_a_timeout_in_any_form_satisfies_the_call_rule(call: str) -> None:
    assert _codes(call) == []


def test_a_positional_tail_does_not_count_for_a_keyword_only_timeout() -> None:
    assert _codes("HTTPSConnection(host, 443, *rest)") == [(1, "CQA003")]


# --- CQA004: assert that cannot fail ---


@pytest.mark.parametrize("test", ["x or True", "x or 'reason'", "'always'", "1"])
def test_an_assert_a_truthy_constant_decides_is_flagged(test: str) -> None:
    assert _codes(f"assert {test}") == [(1, "CQA004")]


@pytest.mark.parametrize("test", ["x or y", "x and True", "x or False", "x == 'a'"])
def test_an_assert_that_can_fail_is_fine(test: str) -> None:
    assert _codes(f"assert {test}") == []


# --- CQA005: duplicate except-handler body ---


def test_adjacent_handlers_with_the_same_body_are_flagged_at_the_second() -> None:
    source = """
    try:
        go()
    except ValueError as exc:
        log(exc)
    except KeyError as exc:
        log(exc)
    """
    assert _codes(source) == [(6, "CQA005")]


def test_handlers_differing_in_body_binding_or_position_are_fine() -> None:
    source = """
    try:
        go()
    except ValueError as exc:
        log(exc)
    except KeyError as err:
        log(exc)
    except TypeError:
        stop()
    except OSError:
        log(exc)
    except:
        log(exc)
    """
    assert _codes(source) == []


# --- CQA006: isdigit/isnumeric without an isascii guard ---


@pytest.mark.parametrize(
    "condition",
    ["raw.isdigit()", "not raw.isnumeric()", "raw and raw.isdigit() or other"],
)
def test_an_unguarded_digit_check_is_flagged(condition: str) -> None:
    assert _codes(f"ok = {condition}") == [(1, "CQA006")]


@pytest.mark.parametrize(
    "condition",
    [
        "raw.isascii() and raw.isdigit()",
        "not (raw.isascii() and raw.isdigit())",
        "not raw.isascii() or not raw.isdigit()",
        "'12'.isdigit()",
        "raw.isdecimal()",
        "raw.isdigit(extra)",
    ],
)
def test_a_guarded_or_unrelated_check_is_fine(condition: str) -> None:
    assert _codes(f"ok = {condition}") == []


@pytest.mark.parametrize(
    "condition",
    [
        "raw.isdigit() or raw.isascii()",
        "not raw.isascii() and raw.isdigit()",
        "raw.isascii() or raw.isdigit()",
        "not (raw.isascii() or raw.isdigit())",
    ],
)
def test_an_isascii_call_that_does_not_guard_the_check_is_flagged(
    condition: str,
) -> None:
    assert _codes(f"ok = {condition}") == [(1, "CQA006")]


def test_a_longer_chain_keeps_its_guard() -> None:
    source = "bad = not raw or len(raw) > 9 or not raw.isascii() or not raw.isdigit()"
    assert _codes(source) == []
    assert _codes("ok = raw and raw.isascii() and raw.isdigit()") == []


def test_the_guard_must_name_the_same_value() -> None:
    assert _codes("ok = other.isascii() and raw.isdigit()") == [(1, "CQA006")]


# --- CQA007: git subprocess inherits the repository-location variables ---


def test_a_git_subprocess_without_env_is_flagged() -> None:
    source = """
    import subprocess
    subprocess.run(["git", "-C", root, "log"], check=True)
    subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root)
    """
    assert _codes(source) == [(3, "CQA007"), (4, "CQA007")]


def test_a_git_subprocess_with_env_or_kwargs_passes() -> None:
    source = """
    import subprocess
    subprocess.run(["git", "log"], env=git_env())
    subprocess.run(["git", "log"], **options)
    subprocess.run(["ls", "-l"])
    subprocess.run(argv)
    other.run(["git", "log"])
    run(["git", "log"])
    """
    assert _codes(source) == []


def test_a_bare_run_imported_from_elsewhere_is_not_subprocess() -> None:
    source = """
    from tooling.reviewer_deploy import run
    run(["git", "rev-parse", "HEAD"])
    """
    assert _codes(source) == []


def test_a_renamed_subprocess_import_counts() -> None:
    source = """
    from subprocess import check_output as out
    out(["git", "rev-parse", "HEAD"])
    """
    assert _codes(source) == [(3, "CQA007")]


def test_a_bare_imported_run_counts_too() -> None:
    source = """
    from subprocess import run
    run(["git", "status", "-z", "--porcelain"])
    """
    assert _codes(source) == [(3, "CQA007")]


def test_test_modules_may_run_git_without_env() -> None:
    source = """
    import subprocess
    subprocess.run(["git", "init"], cwd=tmp)
    """
    assert _codes(source, "tests/test_x.py") == []


# --- CQA008: git path listing without -z ---


@pytest.mark.parametrize(
    "argv",
    [
        '["git", "ls-files"]',
        '["git", "-C", str(root), "ls-tree", "-r", "--name-only", ref]',
        '["git", "diff", "--name-only", base]',
        '["git", "log", "--name-status", "-1"]',
        '["git", "status", "--porcelain"]',
        '["git", "status", "--porcelain=v2"]',
        '["git", "status", "-s"]',
        '["git", "status", "-sb"]',
        '["git", "diff", "--name-only", "-Ssize"]',
        '["git", "ls-files", "--", "-fizz"]',
    ],
)
def test_a_path_listing_without_z_is_flagged(argv: str) -> None:
    source = f"""
    import subprocess
    subprocess.run({argv}, env=env)
    """
    assert _codes(source) == [(3, "CQA008")]


@pytest.mark.parametrize(
    "argv",
    [
        '["git", "ls-files", "-z"]',
        '["git", "diff", "-z", "--name-only", base]',
        '["git", "status", "--porcelain", "-z"]',
        '["git", "status", "-sbz"]',
        '["git", "status"]',
        '["git", "log", "--oneline"]',
        '["git", "-C", "ls-files", "log"]',
        '["git", *args, "ls-files"]',
        '["git", "add", "--", "--name-only"]',
        '["git", "grep", "--null", "--name-only", "x"]',
    ],
)
def test_a_listing_with_z_or_no_listing_passes(argv: str) -> None:
    source = f"""
    import subprocess
    subprocess.run({argv}, env=env)
    """
    assert _codes(source) == []


def test_test_modules_are_held_to_z() -> None:
    source = """
    import subprocess
    subprocess.run(["git", "ls-files"], cwd=root)
    """
    assert _codes(source, "tests/test_x.py") == [(3, "CQA008")]


# --- noqa, paths, rendering ---


def test_a_noqa_marker_silences_only_the_codes_it_names() -> None:
    source = """
    assert x or True  # noqa: CQA004 -- reason
    assert x or True  # noqa: CQA001, E501
    """
    assert _codes(source) == [(3, "CQA004")]


@pytest.mark.parametrize("separator", ["\f", "\v", "\u2028", "\x85"])
def test_a_noqa_marker_is_read_off_the_line_ast_counts(separator: str) -> None:
    source = f"# one{separator}two\nassert x or True  # noqa: CQA004\nassert 1\n"
    assert [(hit.line, hit.code) for hit in check_source(source, SRC)] == [
        (3, "CQA004")
    ]


def test_a_hit_renders_as_path_line_code_message() -> None:
    assert str(Hit("a.py", 3, "CQA004", "msg")) == "a.py:3: CQA004 msg"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("pkg/tests/helpers.py", True),
        ("tests/test_x.py", True),
        ("pkg/test_x.py", True),
        ("pkg/x_test.py", True),
        ("conftest.py", True),
        ("pkg/testing.py", False),
        ("pkg/contest.py", False),
    ],
)
def test_test_modules_are_recognized_by_path(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected


def test_silenced_ignores_a_line_outside_the_file() -> None:
    assert pattern_checks._silenced(["x"], 5) == frozenset()


# --- CLI ---


def _write(tmp_path: Path, name: str, text: str) -> str:
    (tmp_path / name).write_text(text, encoding="utf-8")
    return name


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(pattern_checks, "ROOT", tmp_path)
    return tmp_path


def test_main_prints_each_hit_and_exits_1(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "bad.py").write_text("assert x or True\n", encoding="utf-8")
    (repo / "notes.md").write_text("assert x or True\n", encoding="utf-8")
    assert pattern_checks.main(["bad.py", "notes.md"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("bad.py:1: CQA004 ")
    assert out.count("\n") == 1


def test_main_exits_0_on_clean_files(repo: Path) -> None:
    (repo / "ok.py").write_text("assert x\n", encoding="utf-8")
    assert pattern_checks.main(["ok.py"]) == 0


def test_main_exits_2_on_an_unparsable_file(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "broken.py").write_text("def (:\n", encoding="utf-8")
    assert pattern_checks.main(["broken.py"]) == 2
    assert "cannot check" in capsys.readouterr().err


def test_main_without_paths_checks_the_tracked_python_files(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "bad.py").write_text("assert x or True\n", encoding="utf-8")
    seen: list[Path] = []

    def tracked(root: Path) -> list[str]:
        seen.append(root)
        return ["bad.py"]

    monkeypatch.setattr(pattern_checks, "tracked_python_files", tracked)
    assert pattern_checks.main([]) == 1
    assert seen == [repo]


def test_main_checks_the_tracked_python_files_under_a_directory(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("pkg/sub/bad.py", "pkg/untracked.py", "other/bad.py", "pkg/a.md"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("assert x or True\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    tracked = ["pkg/sub/bad.py", "other/bad.py", "pkg/a.md"]
    subprocess.run(["git", "add", *tracked], cwd=repo, check=True)
    assert pattern_checks.main(["pkg", "pkg/sub"]) == 1
    out = capsys.readouterr().out
    assert [line.split(":")[0] for line in out.splitlines()] == ["pkg/sub/bad.py"]


@pytest.mark.parametrize("missing", ["nosuch", "nosuch.py"])
def test_main_exits_2_on_a_path_that_does_not_exist(
    repo: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    assert pattern_checks.main([missing]) == 2
    assert missing in capsys.readouterr().err


def test_main_says_when_no_file_was_left_to_check(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "notes.md").write_text("", encoding="utf-8")
    assert pattern_checks.main(["notes.md"]) == 0
    assert "no Python file to check" in capsys.readouterr().err


def test_main_exits_2_outside_a_git_repository(repo: Path) -> None:
    assert pattern_checks.main([]) == 2
