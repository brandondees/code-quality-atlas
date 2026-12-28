# SPDX-License-Identifier: MIT
"""The dependency advisory lookup (D1321): pins read off the diff's added
lines, the OSV replies folded into one line per pinned version, and every
lookup failure turned into a note rather than an exception."""

from __future__ import annotations

import http.server
import json
import threading
import time

import pytest

from atlas_reviewer import dependency_advisories as da
from atlas_reviewer.http import HttpResponse, StreamWindow, UrllibStreamingTransport
from atlas_reviewer.ports import BoundaryError


def _diff(path: str, hunk: str) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n{hunk}"


def _pins(diff: str) -> list[tuple[str, str, str, str, int]]:
    """The pins that are sent to OSV."""
    return [
        (p.ecosystem, p.name, p.version, p.path, p.line)
        for p in da.pinned_versions(diff)
        if not p.held
    ]


def _held(diff: str) -> list[tuple[str, str]]:
    """The pins that are named in the note and never sent."""
    return [(p.name, p.version) for p in da.pinned_versions(diff) if p.held]


# ------------------------------------------------------------------- pins


def test_requirements_pins_only_added_exact_versions():
    diff = _diff(
        "requirements-dev.txt",
        "@@ -1,3 +1,4 @@\n"
        " flask==3.0.0\n"
        "-requests==2.32.5\n"
        "+requests[socks]==2.19.0\n"
        "+urllib3>=1.24\n"
        "+# a comment\n",
    )
    assert _pins(diff) == [("PyPI", "requests", "2.19.0", "requirements-dev.txt", 2)]


@pytest.mark.parametrize(
    "path",
    [
        "requirements/base.txt",
        "requirements/dev.in",
        "dev-requirements.txt",
        "constraints.txt",
    ],
)
def test_every_pip_requirements_file_yields_its_pins(path):
    """Issue #1538: only a file name that starts with `requirements` was
    read, and nothing said the other pins went unchecked."""
    diff = _diff(path, "@@ -1 +1,2 @@\n flask==3.0.0\n+foo==1.2.3\n")
    assert _pins(diff) == [("PyPI", "foo", "1.2.3", path, 2)]


def test_a_requirement_carried_on_over_two_lines_is_one_pin():
    diff = _diff(
        "requirements/dev.txt",
        "@@ -1,5 +1,9 @@\n"
        "+foo \\\n+==1.2.3\n"
        " bar \\\n-    ==1.0\n+    ==2.0 \\\n+    --hash=sha256:aa\n"
        " baz==3.0 \\\n+    --hash=sha256:bb\n"
        "+qux==4.0\n",
    )
    path = "requirements/dev.txt"
    assert _pins(diff) == [
        ("PyPI", "foo", "1.2.3", path, 1),
        ("PyPI", "bar", "2.0", path, 4),
        ("PyPI", "qux", "4.0", path, 8),
    ]


def test_a_name_at_a_hunks_end_takes_no_version_from_the_next():
    diff = _diff(
        "requirements.txt", "@@ -1 +1,2 @@\n+foo \\\n@@ -9 +10,2 @@\n+==1.2.3\n"
    )
    assert _pins(diff) == []


def test_a_comment_line_is_not_carried_on_to_the_pin_below_it():
    diff = _diff(
        "requirements.txt",
        "@@ -0,0 +1,4 @@\n+# see C:\\pins\\\n+foo==1.2.3\n+bar==1.3\\\n+# why\\\n",
    )
    assert [pin[1:3] for pin in _pins(diff)] == [("foo", "1.2.3"), ("bar", "1.3")]


def test_a_requirement_over_very_many_lines_is_read_in_linear_time():
    """The author picks how many lines carry on: 80,000 of them took 25 s
    when each was joined to all those before it."""
    lines = 40_000
    diff = _diff(
        "requirements.txt",
        f"@@ -0,0 +1,{lines} @@\n" + ("+" + "a" * 60 + "\\\n") * lines,
    )
    started = time.process_time()
    assert _pins(diff) == []
    assert time.process_time() - started < 2


def test_a_version_that_is_more_than_a_plain_one_pins_nothing():
    """`===` takes any text, and a part of it is another version."""
    diff = _diff(
        "requirements.txt",
        "@@ -0,0 +1,3 @@\n+foo===1.2~vendor\n+bar===1.3; python_version > '3'\n+baz==1.4,<2\n",
    )
    assert [pin[1:3] for pin in _pins(diff)] == [("bar", "1.3"), ("baz", "1.4")]


def test_a_lockfile_bump_takes_its_name_from_a_context_line():
    diff = _diff(
        "uv.lock",
        '@@ -40,4 +40,4 @@\n [[package]]\n name = "requests"\n'
        '-version = "2.32.5"\n+version = "2.19.0"\n source = { registry = "https://pypi.org/simple" }\n',
    )
    assert _pins(diff) == [("PyPI", "requests", "2.19.0", "uv.lock", 42)]


def test_uv_lock_skips_a_package_from_another_index():
    diff = _diff(
        "uv.lock",
        '@@ -40,4 +40,4 @@\n [[package]]\n name = "internal"\n'
        '+version = "1.0"\n source = { registry = "https://pypi.corp.example/simple" }\n',
    )
    assert _pins(diff) == []


def test_a_wildcard_pin_pins_nothing():
    diff = _diff(
        "requirements.txt",
        "@@ -0,0 +1,4 @@\n+a==1.0.*\n+b==2.0.\n+c==1.10.*\n+d==3.12.*\n",
    )
    assert _pins(diff) == []


def test_pypi_names_count_once_across_spellings():
    diff = _diff(
        "requirements.txt",
        "@@ -0,0 +1,2 @@\n+python_multipart==0.0.6\n+Python.Multipart==0.0.6\n",
    )
    assert _pins(diff) == [("PyPI", "python_multipart", "0.0.6", "requirements.txt", 1)]


def test_uv_lock_skips_the_projects_own_and_path_packages():
    """Only a registry package is looked up: the project's own editable
    package, a virtual or path one, would be sent as a public name."""
    diff = _diff(
        "uv.lock",
        "@@ -1,12 +1,12 @@\n"
        ' [[package]]\n name = "myproj"\n-version = "0.1.0"\n+version = "0.2.0"\n'
        ' source = { editable = "." }\n'
        ' [[package]]\n name = "local"\n+version = "1.0"\n source = { path = "x" }\n'
        ' [[package]]\n name = "requests"\n+version = "2.19.0"\n'
        ' source = { registry = "https://pypi.org/simple" }\n',
    )
    assert _pins(diff) == [("PyPI", "requests", "2.19.0", "uv.lock", 11)]


def test_cargo_lock_skips_a_crate_with_no_registry_source():
    diff = _diff(
        "Cargo.lock",
        "@@ -1,8 +1,8 @@\n"
        ' [[package]]\n name = "myapp"\n+version = "0.2.0"\n dependencies = [\n'
        ' [[package]]\n name = "serde"\n+version = "1.0.0"\n'
        ' source = "registry+https://github.com/rust-lang/crates.io-index"\n',
    )
    assert _pins(diff) == [("crates.io", "serde", "1.0.0", "Cargo.lock", 7)]


def test_poetry_lock_needs_the_whole_block_with_a_hashed_file():
    """A registry package names no source; a directory or git package
    lists no files; a URL or file package can list hashed files but has a
    `[package.source]` table. Only a block seen whole, hashed and with no
    source, is sent."""
    diff = _diff(
        "poetry.lock",
        "@@ -1,30 +1,30 @@\n"
        ' [[package]]\n name = "mylib"\n+version = "0.2.0"\n files = []\n'
        ' [[package]]\n name = "requests"\n+version = "2.19.0"\n'
        " files = [\n"
        '+    {file = "requests-2.19.0.whl", hash = "sha256:ab"},\n'
        " ]\n"
        " [package.dependencies]\n"
        ' idna = ">=2.5"\n'
        ' [[package]]\n name = "fromurl"\n+version = "1.0"\n'
        " files = [\n"
        '     {file = "fromurl-1.0.tar.gz", hash = "sha256:cd"},\n'
        " ]\n"
        " [package.source]\n"
        ' type = "url"\n'
        ' url = "https://files.corp.example/fromurl-1.0.tar.gz"\n'
        " [metadata]\n",
    )
    assert _pins(diff) == [("PyPI", "requests", "2.19.0", "poetry.lock", 7)]


def test_poetry_lock_sends_nothing_for_a_block_the_hunk_cuts():
    """A bump whose hunk ends before the next package header cannot show
    that no source table follows, so it is not sent."""
    diff = _diff(
        "poetry.lock",
        "@@ -1,6 +1,6 @@\n"
        ' [[package]]\n name = "requests"\n-version = "2.32.5"\n+version = "2.19.0"\n'
        " files = [\n"
        '+    {file = "requests-2.19.0.whl", hash = "sha256:ab"},\n',
    )
    assert _pins(diff) == []


def _pdm_block(name: str, version: str) -> str:
    return (
        f'+[[package]]\n+name = "{name}"\n+version = "{version}"\n'
        f'+files = [\n+    {{file = "{name}.whl", hash = "sha256:ab"}},\n+]\n'
    )


def test_a_new_lockfiles_last_package_is_sent():
    """Issue #1617: pdm writes `[metadata]` first, so no header follows the
    last package, and it was skipped with no word."""
    blocks = _pdm_block("certifi", "2020.1.1") + _pdm_block("urllib3", "1.24")
    diff = _diff(
        "pdm.lock",
        '@@ -0,0 +1,14 @@\n+[metadata]\n+lock_version = "4.5"\n' + blocks,
    )
    assert [pin[1:3] for pin in _pins(diff)] == [
        ("certifi", "2020.1.1"),
        ("urllib3", "1.24"),
    ]
    assert _held(diff) == []
    from_url = diff + '+url = "https://files.corp.example/urllib3.whl"\n'
    from_url = from_url.replace("+1,14", "+1,15")
    assert [pin[1] for pin in _pins(from_url)] == ["certifi"]
    assert _held(from_url) == []


@pytest.mark.parametrize("header", ["@@ -40,3 +40,9 @@", "@@ -0,0 +1,900 @@"])
def test_a_package_the_hunk_cuts_is_named_and_not_sent(header):
    """The rest of its block can hold a private source. A new file's hunk
    with fewer lines than its header counts was cut too."""
    diff = _diff(
        "poetry.lock",
        f"{header}\n"
        + _pdm_block("requests", "2.19.0")
        + "@@ -90,1 +96,7 @@\n"
        + _pdm_block("idna", "2.5"),
    )
    assert _pins(diff) == []
    assert _held(diff) == [("requests", "2.19.0"), ("idna", "2.5")]


def test_a_whole_package_with_no_hashed_file_is_named_and_not_sent():
    """It shows no private source, and nothing that shows the public one."""
    diff = _diff(
        "poetry.lock",
        '@@ -0,0 +1,6 @@\n+[[package]]\n+name = "mylib"\n+version = "0.2.0"\n'
        '+[[package]]\n+name = "last"\n+version = "1.0"\n',
    )
    assert _pins(diff) == []
    assert _held(diff) == [("mylib", "0.2.0"), ("last", "1.0")]


def test_pdm_lock_skips_a_package_with_its_own_url():
    diff = _diff(
        "pdm.lock",
        "@@ -1,14 +1,14 @@\n"
        ' [[package]]\n name = "direct"\n+version = "1.0"\n'
        ' url = "https://files.corp.example/direct-1.0.tar.gz"\n'
        ' files = [\n    {file = "direct-1.0.tar.gz", hash = "sha256:ab"},\n ]\n'
        ' [[package]]\n name = "idna"\n+version = "2.5"\n'
        ' files = [\n    {file = "idna-2.5.whl", hash = "sha256:cd"},\n ]\n'
        " [[package]]\n",
    )
    assert _pins(diff) == [("PyPI", "idna", "2.5", "pdm.lock", 10)]


@pytest.mark.parametrize("last", [True, False])
@pytest.mark.parametrize(
    "marker", ["url", "path", "git", "editable", "[package.source]"]
)
@pytest.mark.parametrize("file", ["poetry.lock", "pdm.lock"])
def test_a_foreign_source_above_the_name_keeps_the_package_from_osv(file, marker, last):
    """TOML keys have no order. The marker counts for its own package only,
    also when a hunk starts at it, and not for the next one."""
    source = marker if marker.startswith("[") else f'{marker} = "../corp"'
    private = _pdm_block("corp-lib", "1.0").replace(
        "+[[package]]\n", f"+[[package]]\n+{source}\n"
    )
    public = _pdm_block("idna", "2.5")
    blocks = public + private if last else private + public
    count = blocks.count("\n")
    assert [p[1] for p in _pins(_diff(file, f"@@ -0,0 +1,{count} @@\n{blocks}"))] == [
        "idna"
    ]
    after_a_gap = private.removeprefix("+[[package]]\n") + public + "+[[package]]\n"
    diff = _diff(file, f"@@ -1 +1 @@\n [[package]]\n@@ -9,0 +9,99 @@\n{after_a_gap}")
    assert [p[1] for p in _pins(diff)] == ["idna"]
    assert _held(diff) == []


def test_a_package_whose_top_the_hunk_cuts_is_named_and_not_sent():
    """Its private source can stand above the first line in view."""
    seen = _pdm_block("corp-lib", "1.0").removeprefix("+[[package]]\n")
    diff = _diff("pdm.lock", f"@@ -40,0 +40,9 @@\n{seen}+[[package]]\n")
    assert _pins(diff) == []
    assert _held(diff) == [("corp-lib", "1.0")]


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("uv.lock", 'source = { registry = "https://pypi.corp.example/simple" }'),
        ("Cargo.lock", 'source = "registry+https://crates.corp.example/index"'),
    ],
)
def test_a_private_source_above_the_name_is_not_sent_from_uv_or_cargo(file, source):
    diff = _diff(
        file,
        f'@@ -0,0 +1,4 @@\n+[[package]]\n+{source}\n+name = "corp-lib"\n'
        '+version = "1.0"\n',
    )
    assert _pins(diff) == []


def test_pdm_lock_skips_a_package_whose_files_come_from_another_server():
    """`pdm lock --static-urls` writes each file's address, the one place
    where pdm.lock shows a private index. A dependency's own `url` says
    nothing about the package that needs it."""
    corp = _pdm_block("corp-lib", "1.0").replace(
        'file = "', 'url = "https://pypi.corp.example/packages/'
    )
    pypi = _pdm_block("idna", "2.5").replace(
        'file = "', 'url = "https://files.pythonhosted.org/packages/ab/'
    )
    needs = _pdm_block("needs", "3.0") + (
        '+[package.dependencies]\n+corp-lib = {url = "https://corp.example/c.whl"}\n'
    )
    for blocks, sent in ((pypi + corp + needs, ["idna", "needs"]), (corp, [])):
        count = blocks.count("\n")
        diff = _diff("pdm.lock", f"@@ -0,0 +1,{count} @@\n{blocks}")
        assert [p[1] for p in _pins(diff)] == sent
        assert _held(diff) == []


def test_a_toml_table_header_ends_the_current_package():
    """A version line under a new table that names no package pins
    nothing: the `[package.metadata]` table's own version is not the
    package's."""
    diff = _diff(
        "Cargo.lock",
        '@@ -1,3 +1,4 @@\n name = "serde"\n [metadata]\n+version = "9.9.9"\n',
    )
    assert _pins(diff) == []


def test_a_hunk_start_ends_the_current_package():
    diff = _diff(
        "poetry.lock",
        '@@ -1,1 +1,1 @@\n name = "a"\n@@ -9,1 +9,2 @@\n x\n+version = "1.0"\n',
    )
    assert _pins(diff) == []


def test_package_lock_reads_scoped_and_nested_packages():
    diff = _diff(
        "web/package-lock.json",
        "@@ -10,6 +10,6 @@\n"
        '     "node_modules/@babel/core": {\n'
        '-      "version": "7.0.0",\n'
        '+      "version": "7.1.0",\n'
        '+      "resolved": "https://registry.npmjs.org/@babel/core/-/core-7.1.0.tgz",\n'
        '     "node_modules/a/node_modules/lodash": {\n'
        '+      "version": "4.17.15",\n'
        '+      "resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.15.tgz",\n'
        '     "node_modules/@corp/secret": {\n'
        '+      "version": "1.0.0",\n'
        '+      "resolved": "https://npm.corp.example/@corp/secret-1.0.0.tgz",\n'
        '     "node_modules/fromgit": {\n'
        '+      "version": "2.0.0",\n'
        '+      "resolved": "git+ssh://git@github.com/a/fromgit.git#abc",\n',
    )
    assert _pins(diff) == [
        ("npm", "@babel/core", "7.1.0", "web/package-lock.json", 11),
        ("npm", "lodash", "4.17.15", "web/package-lock.json", 14),
    ]


def test_go_mod_reads_require_lines_and_skips_replace():
    diff = _diff(
        "go.mod",
        "@@ -1,9 +1,12 @@\n"
        " module example.com/app\n"
        "+require golang.org/x/text v0.3.0\n"
        " require (\n"
        "+\tgolang.org/x/net v0.7.0 // indirect\n"
        " )\n"
        " replace (\n"
        "+\tgolang.org/x/crypto v0.1.0 => ./crypto\n"
        "+\tgolang.org/x/sys v0.1.0\n"
        " )\n"
        "@@ -30,2 +33,3 @@\n"
        "\tgithub.com/a/b v1.0.0\n"
        "+\tgithub.com/c/d v1.2.3\n",
    )
    assert _pins(diff) == [
        ("Go", "golang.org/x/text", "v0.3.0", "go.mod", 2),
        ("Go", "golang.org/x/net", "v0.7.0", "go.mod", 4),
        ("Go", "github.com/c/d", "v1.2.3", "go.mod", 34),
    ]


@pytest.mark.parametrize("block", ["exclude", "replace", "retract"])
def test_go_mod_reads_the_block_from_the_hunk_heading(block):
    """Issue #1387: an excluded version is often the known-bad one, and it
    was reported as required when `exclude (` stood above the hunk."""
    diff = _diff(
        "go.mod",
        f"@@ -30,2 +30,3 @@ {block} (\n \tgithub.com/a/b v1.0.0\n"
        "+\tgithub.com/evil/x v1.2.3\n"
        "@@ -60,2 +61,3 @@ require (\n \tgithub.com/c/d v1.0.0\n"
        "+\tgithub.com/e/f v1.2.3\n",
    )
    assert [pin[1] for pin in _pins(diff)] == ["github.com/e/f"]


def test_package_lock_looks_an_alias_up_under_its_real_name():
    """Issue #1387: npm writes the real name as the entry's `name`."""
    resolved = '"resolved": "https://registry.npmjs.org/lodash/-/lodash-4.17.20.tgz"'
    diff = _diff(
        "package-lock.json",
        "@@ -9,6 +9,6 @@\n"
        '     "node_modules/my-alias": {\n'
        '       "name": "lodash",\n'
        '-      "version": "4.17.21",\n'
        '+      "version": "4.17.20",\n'
        f"+      {resolved},\n"
        '     "node_modules/plain": {\n'
        '+      "version": "1.0.0",\n'
        f"+      {resolved},\n",
    )
    assert [pin[1:3] for pin in _pins(diff)] == [
        ("lodash", "4.17.20"),
        ("plain", "1.0.0"),
    ]


def test_package_lock_any_other_key_ends_the_current_package():
    """A workspace's own `packages/x` entry is a local package: its version
    is not the previous `node_modules/x` link entry's."""
    diff = _diff(
        "package-lock.json",
        "@@ -1,6 +1,6 @@\n"
        '     "node_modules/mylocal": {\n'
        '       "link": true\n'
        "     },\n"
        '     "packages/mylocal": {\n'
        '+      "version": "1.2.0",\n',
    )
    assert _pins(diff) == []


def test_gemfile_lock_reads_specs_under_gem_only():
    """The section comes from git's hunk heading or a visible column-0
    heading; PATH and GIT specs are local and never sent, and a hunk with
    no known section sends nothing."""
    diff = _diff(
        "Gemfile.lock",
        "@@ -2,4 +2,4 @@ GEM\n   remote: https://rubygems.org/\n"
        "   specs:\n-    rack (2.2.3)\n+    rack (2.0.0)\n"
        "+      rack-test (>= 1.0)\n"
        " \n PATH\n   remote: engines/billing\n   specs:\n+    billing (0.2.0)\n"
        "@@ -40,2 +44,2 @@ PATH\n   specs:\n+    mylocal (1.0.0)\n"
        "@@ -60,2 +64,2 @@\n   specs:\n+    unknown (1.0.0)\n",
    )
    assert _pins(diff) == [("RubyGems", "rack", "2.0.0", "Gemfile.lock", 4)]


@pytest.mark.parametrize(
    ("hunk", "sent"),
    [
        ("@@ -0,0 +1,9 @@\n+GEM\n+  remote: https://rubygems.org/\n", True),
        ("@@ -2,3 +2,4 @@ GEM\n   remote: https://rubygems.org/\n", True),
        ("@@ -0,0 +1,9 @@\n+GEM\n+  remote: https://gems.corp.example/\n", False),
        # Older Bundlers write one section for every source, and a spec in
        # it can come from any of them.
        (
            (
                "@@ -1,4 +1,5 @@\n GEM\n   remote: https://rubygems.org/\n"
                "   remote: https://gems.corp.example/\n"
            ),
            False,
        ),
        (
            (
                "@@ -1,4 +1,5 @@\n GEM\n   remote: https://gems.corp.example/\n"
                "   remote: https://rubygems.org/\n"
            ),
            False,
        ),
        # A source line above the hunk may be private.
        ("@@ -3,3 +3,4 @@ GEM\n   remote: https://rubygems.org/\n", False),
        ("@@ -40,3 +40,4 @@ GEM\n     rails (8.0.0)\n", False),
        (
            "@@ -1,4 +1,5 @@\n GEM\n   remote: https://rubygems.org.evil.example/\n",
            False,
        ),
        # The section before was public; this one is not.
        (
            (
                "@@ -1,9 +1,9 @@\n GEM\n   remote: https://rubygems.org/\n   specs:\n \n"
                " GEM\n   remote: https://gems.corp.example/\n"
            ),
            False,
        ),
    ],
)
def test_a_gem_is_sent_only_when_its_section_shows_rubygems_org(hunk, sent):
    """Issue #1616: gems from a private gem server were sent to OSV."""
    diff = _diff("Gemfile.lock", hunk + "   specs:\n+    acme-billing (2.4.0)\n")
    gem = ("acme-billing", "2.4.0")
    assert [pin[1:3] for pin in _pins(diff)] == ([gem] if sent else [])
    assert _held(diff) == ([] if sent else [gem])


def test_a_version_one_file_shows_to_be_public_is_sent():
    """The same version is not shown to be public in the first file."""
    spec = "   specs:\n+    rack (2.0.0)\n"
    diff = _diff("a/Gemfile.lock", "@@ -9,2 +9,3 @@ GEM\n" + spec) + _diff(
        "b/Gemfile.lock",
        "@@ -1,3 +1,4 @@\n GEM\n   remote: https://rubygems.org/\n" + spec,
    )
    assert _pins(diff) == [("RubyGems", "rack", "2.0.0", "b/Gemfile.lock", 4)]
    assert _held(diff) == []


def test_a_gems_platform_is_no_part_of_its_version():
    """Issue #1615: sent whole, `1.18.9-x86_64-linux-gnu` reads as a version
    before 1.18.9, so the fixed one was reported as affected. Each platform
    was also a pin of its own."""
    diff = _diff(
        "Gemfile.lock",
        "@@ -2,2 +2,6 @@ GEM\n   remote: https://rubygems.org/\n   specs:\n"
        "+    nokogiri (1.18.9-aarch64-linux-gnu)\n"
        "+    nokogiri (1.18.9-x86_64-linux-gnu)\n"
        "+    nokogiri (1.18.9)\n"
        "+    rails (8.0.0.beta1)\n",
    )
    assert _pins(diff) == [
        ("RubyGems", "nokogiri", "1.18.9", "Gemfile.lock", 4),
        ("RubyGems", "rails", "8.0.0.beta1", "Gemfile.lock", 7),
    ]


def test_other_files_pin_nothing_and_repeats_count_once():
    diff = _diff("src/app.py", "@@ -1 +1 @@\n+requests==2.19.0\n") + _diff(
        "a/requirements.txt", "@@ -1 +1,2 @@\n+Requests==2.19.0\n+requests==2.19.0\n"
    )
    assert _pins(diff) == [("PyPI", "Requests", "2.19.0", "a/requirements.txt", 1)]


# ----------------------------------------------------------------- lookup


PIN = da.Pinned("PyPI", "requests", "2.19.0", "requirements.txt", 3)


def _vuln(
    vid: str,
    severity: str | None = None,
    aliases: tuple[str, ...] = (),
    fixed: tuple[str, ...] = (),
    name: str = "requests",
) -> dict[str, object]:
    record: dict[str, object] = {
        "id": vid,
        "aliases": list(aliases),
        "summary": f"summary of {vid}",
        "affected": [
            {
                "package": {"name": name, "ecosystem": "PyPI"},
                "ranges": [
                    {
                        "type": "ECOSYSTEM",
                        "events": [{"introduced": "0"}] + [{"fixed": f} for f in fixed],
                    },
                    {"type": "GIT", "events": [{"fixed": "v9-from-git"}]},
                ],
            }
        ],
    }
    if severity is not None:
        record["database_specific"] = {"severity": severity}
    return record


class FakeOsv:
    def __init__(self, batch: object, details: dict[str, object] | None = None):
        self.batch = batch
        self.details = details or {}
        self.calls: list[str] = []

    def __call__(self, url: str, body: bytes, timeout_s: float) -> bytes:
        assert timeout_s == da.CALL_TIMEOUT_S
        query = json.loads(body)
        if url == da.OSV_BATCH_URL:
            self.calls.append("batch")
            reply = self.batch
        else:
            name = query["package"]["name"]
            self.calls.append(name)
            reply = self.details[name]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, bytes) else json.dumps(reply).encode()


def _clock(step: float = 0.0):
    now = [0.0]

    def tick() -> float:
        now[0] += step
        return now[0]

    return tick


def test_no_pins_make_no_call():
    osv = FakeOsv({"results": []})
    assert da.lookup((), osv, _clock(), scrub=str) == da.Lookup((), 0)
    assert osv.calls == []


def test_alias_groups_keep_the_rated_record_and_drop_low():
    """A rated GHSA record wins over its unrated PYSEC alias, whichever
    comes first, and keeps a fixed version the alias named when it names
    none; a LOW advisory is dropped; an unrated one with no rated alias
    stays, marked UNRATED."""
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}]},
        {
            "requests": {
                "vulns": [
                    _vuln("PYSEC-1", aliases=("GHSA-a",), fixed=("2.20.0", "a" * 40)),
                    _vuln("GHSA-a", "HIGH", aliases=("PYSEC-1", "CVE-1")),
                    _vuln("GHSA-b", "LOW", fixed=("2.21.0",)),
                    _vuln("PYSEC-9", fixed=("3.0",)),
                    _vuln("GHSA-c", "MODERATE", fixed=("2.31.0",)),
                    _vuln("GHSA-d", "CRITICAL", fixed=("2.40",), name="other"),
                ]
            }
        },
    )
    found = da.lookup((PIN,), osv, _clock(), scrub=str)
    assert found.note == ""
    assert found.checked == 1
    assert [(a.id, a.severity, a.fixed) for a in found.advisories] == [
        ("GHSA-d", "CRITICAL", ()),
        ("GHSA-a", "HIGH", ("2.20.0",)),
        ("GHSA-c", "MEDIUM", ("2.31.0",)),
        ("PYSEC-9", "UNRATED", ("3.0",)),
    ]


def test_a_severe_alias_wins_over_a_low_record_seen_first():
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}]},
        {
            "requests": {
                "vulns": [
                    _vuln("PYSEC-1", "LOW", aliases=("GHSA-1",), fixed=("2.20.0",)),
                    _vuln("GHSA-1", "HIGH", aliases=("PYSEC-1",)),
                    _vuln("GHSA-2", "MODERATE", aliases=("PYSEC-2",)),
                    _vuln("PYSEC-2", "LOW", aliases=("GHSA-2",)),
                ]
            }
        },
    )
    found = da.lookup((PIN,), osv, _clock(), scrub=str)
    assert [(a.id, a.severity, a.fixed) for a in found.advisories] == [
        ("GHSA-1", "HIGH", ("2.20.0",)),
        ("GHSA-2", "MEDIUM", ()),
    ]


def test_the_fix_is_read_under_the_registrys_canonical_name():
    """OSV answers a `python_multipart` query with records for
    `python-multipart`; their fixed versions still count."""
    pin = da.Pinned("PyPI", "Python_Multipart", "0.0.6", "requirements.txt", 1)
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}]},
        {
            "Python_Multipart": {
                "vulns": [
                    _vuln("GHSA-m", "HIGH", fixed=("0.0.7",), name="python-multipart")
                ]
            }
        },
    )
    found = da.lookup((pin,), osv, _clock(), scrub=str)
    assert [a.fixed for a in found.advisories] == [("0.0.7",)]


def test_external_ids_and_fixes_stay_on_one_bounded_line():
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}]},
        {
            "requests": {
                "vulns": [
                    _vuln(
                        "GHSA-a\n- forged line " + "y" * 200,
                        "HIGH",
                        aliases=("CVE-1\nforged",),
                        fixed=("2.20.0\n- forged " + "z" * 100,),
                    )
                ]
            }
        },
    )
    found = da.lookup((PIN,), osv, _clock(), scrub=str)
    block, _ = da.advisories_block(found, None)
    assert block is not None
    body = block.content.text.split("\n")[2:]
    assert len(body) == 1
    (advisory,) = found.advisories
    assert len(advisory.id) == da.ID_CHARS
    assert advisory.aliases == ("CVE-1 forged",)
    assert all(len(f) <= da.FIXED_CHARS for f in advisory.fixed)


def test_the_block_is_one_line_per_pin_most_severe_first():
    other = da.Pinned("npm", "lodash", "4.17.15", "package-lock.json", 11)
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}, {"vulns": [{"id": "y"}]}]},
        {
            "requests": {"vulns": [_vuln("GHSA-c", "MODERATE", fixed=("2.31.0",))]},
            "lodash": {
                "vulns": [
                    _vuln("GHSA-l", "HIGH", ("CVE-7",), ("4.17.21",), name="lodash"),
                    _vuln("GHSA-m", "MODERATE", fixed=("4.17.21",), name="lodash"),
                ]
            },
        },
    )
    found = da.lookup((PIN, other), osv, _clock(), scrub=str)
    block, note = da.advisories_block(found, None)
    assert note == ""
    assert block is not None
    assert block.label == "dependency-advisories"
    lines = block.content.text.split("\n")
    assert lines[0].startswith("Known advisories for package versions")
    assert lines[2:] == [
        (
            "- package-lock.json:11 npm lodash 4.17.15: 2 advisories (1 HIGH, 1 "
            "MEDIUM): GHSA-l (CVE-7) HIGH, GHSA-m MEDIUM; fixed in: 4.17.21; "
            "worst: summary of GHSA-l"
        ),
        (
            "- requirements.txt:3 PyPI requests 2.19.0: 1 advisories (1 MEDIUM): "
            "GHSA-c MEDIUM; fixed in: 2.31.0; worst: summary of GHSA-c"
        ),
    ]


def test_a_pin_with_no_advisory_is_not_looked_up_and_builds_no_block():
    osv = FakeOsv({"results": [{}]})
    found = da.lookup((PIN,), osv, _clock(), scrub=str)
    assert osv.calls == ["batch"]
    assert found == da.Lookup((), 1)
    assert da.advisories_block(found, None) == (None, "")


@pytest.mark.parametrize(
    ("batch", "cause"),
    [
        (BoundaryError("OSV answered HTTP 503"), "OSV answered HTTP 503"),
        (OSError("reset"), "OSError"),
        (b"not json", "JSONDecodeError"),
        ({"results": []}, "ValueError"),
        ({}, "KeyError"),
    ],
)
def test_a_failed_batch_is_a_note_naming_what_went_unchecked(batch, cause):
    found = da.lookup((PIN,), FakeOsv(batch), _clock(), scrub=str)
    assert found.advisories == ()
    assert found.note == (
        f"Dependency advisory lookup (OSV) failed ({cause}); the 1 package "
        "version(s) this change pins were not checked for known advisories."
    )


@pytest.mark.parametrize("batch", [[], {"results": ["x"]}])
def test_a_malformed_batch_leaves_every_pin_unchecked(batch):
    """A non-object reply, or a result that is not an object, is not a
    clean answer for that pin: the whole batch is named unchecked."""
    found = da.lookup((PIN,), FakeOsv(batch), _clock(), scrub=str)
    assert found.advisories == ()
    assert found.note.startswith("Dependency advisory lookup (OSV) failed (TypeError)")


def test_a_non_object_detail_reply_is_a_note():
    osv = FakeOsv({"results": [{"vulns": [{"id": "x"}]}]}, {"requests": []})
    found = da.lookup((PIN,), osv, _clock(), scrub=str)
    assert found.note == (
        "Dependency advisory lookup (OSV): the advisory details for requests "
        "2.19.0 could not be read (TypeError); OSV lists advisories for it."
    )


def test_a_lookup_past_its_wall_is_a_note_and_the_review_goes_on():
    release = threading.Event()

    def stuck(url: str, body: bytes, timeout_s: float) -> bytes:
        release.wait(5)
        return b'{"results": [{}]}'

    found = da.lookup_bounded((PIN,), stuck, _clock(), wall_s=0.05, scrub=str)
    release.set()
    assert found == da.Lookup(
        (),
        0,
        "Dependency advisory lookup (OSV) did not finish within 0 seconds; the 1 "
        "package version(s) this change pins were not checked for known advisories.",
    )
    assert da.lookup_bounded((), stuck, _clock(), scrub=str) == da.Lookup((), 0)


def test_a_lookup_that_crashes_says_so_and_not_that_it_timed_out():
    """Issue #1387: a reply nested too deep raises RecursionError."""

    def crash(url: str, body: bytes, timeout_s: float) -> bytes:
        raise RecursionError("deep")

    found = da.lookup_bounded((PIN,), crash, _clock(), scrub=str)
    assert found == da.Lookup(
        (),
        0,
        "Dependency advisory lookup (OSV) failed (RecursionError); the 1 package "
        "version(s) this change pins were not checked for known advisories.",
    )


def test_a_lookup_within_its_wall_returns_its_result():
    found = da.lookup_bounded((PIN,), FakeOsv({"results": [{}]}), _clock(), scrub=str)
    assert found == da.Lookup((), 1)


def test_a_failed_detail_names_the_package_and_keeps_the_rest():
    other = da.Pinned("PyPI", "flask", "0.1", "requirements.txt", 4)
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}, {"vulns": [{"id": "y"}]}]},
        {
            "requests": BoundaryError("OSV answered HTTP 500"),
            "flask": {"vulns": [_vuln("GHSA-f", "HIGH", name="flask")]},
        },
    )
    found = da.lookup((PIN, other), osv, _clock(), scrub=str)
    assert [a.id for a in found.advisories] == ["GHSA-f"]
    assert found.note == (
        "Dependency advisory lookup (OSV): the advisory details for requests "
        "2.19.0 could not be read (OSV answered HTTP 500); OSV lists "
        "advisories for it."
    )


def test_details_stop_at_the_bound_and_name_the_rest(monkeypatch):
    monkeypatch.setattr(da, "MAX_DETAILS", 1)
    pins = tuple(
        da.Pinned("PyPI", f"p{i}", "1.0", "requirements.txt", i) for i in (1, 2, 3)
    )
    osv = FakeOsv(
        {"results": [{"vulns": [{"id": "x"}]}] * 3},
        {"p1": {"vulns": [_vuln("GHSA-1", "HIGH", name="p1")]}},
    )
    found = da.lookup(pins, osv, _clock(), scrub=str)
    assert osv.calls == ["batch", "p1"]
    assert [a.id for a in found.advisories] == ["GHSA-1"]
    assert "2 affected package versions past the 1-package detail bound" in found.note
    assert found.note.endswith("p2 1.0, p3 1.0.")


def test_details_stop_at_the_deadline():
    osv = FakeOsv({"results": [{"vulns": [{"id": "x"}]}]})
    found = da.lookup((PIN,), osv, _clock(step=da.DEADLINE_S + 1), scrub=str)
    assert osv.calls == ["batch"]
    assert found.note == (
        "Dependency advisory lookup (OSV): the 20-second lookup deadline "
        "passed before these affected package versions were looked up in "
        "full: requests 2.19.0."
    )


def test_pins_past_the_package_bound_are_named_not_sent(monkeypatch):
    monkeypatch.setattr(da, "MAX_PACKAGES", 1)
    other = da.Pinned("PyPI", "flask", "0.1", "requirements.txt", 4)
    osv = FakeOsv({"results": [{}]})
    found = da.lookup((PIN, other), osv, _clock(), scrub=str)
    assert found.checked == 1
    assert found.note == (
        "Dependency advisory lookup (OSV): 1 of 2 pinned package versions "
        "were past the 1-package bound and not checked."
    )


HELD = da.Pinned("RubyGems", "acme`<b>", "2.4.0", "Gemfile.lock", 4, held=True)


def test_a_held_pin_is_named_and_never_sent():
    """Its name comes from the diff, so it is quoted in the note."""
    bodies: list[bytes] = []

    def post(url: str, body: bytes, timeout_s: float) -> bytes:
        bodies.append(body)
        return b'{"results": [{}]}'

    found = da.lookup((HELD, PIN), post, _clock(), scrub=str)
    assert b"acme" not in b"".join(bodies)
    assert found.checked == 1
    assert found.note == (
        "Dependency advisory lookup (OSV): 1 pinned package version(s) were not "
        "checked, because the diff does not show that they come from the public "
        'registry: `"acme\\u0060\\u003cb> 2.4.0"`.'
    )


HELD_NOTE = (
    " Another 1 pinned package version(s) were not checked, because the diff does "
    "not show that they come from the public registry: "
    '`"acme\\u0060\\u003cb> 2.4.0"`.'
)


def test_a_lookup_that_ends_early_still_names_the_held_pins():
    """OSV was never asked about them, so its failure is not their reason."""

    def crash(url: str, body: bytes, timeout_s: float) -> bytes:
        raise RecursionError("deep")

    release = threading.Event()

    def stuck(url: str, body: bytes, timeout_s: float) -> bytes:
        release.wait(5)
        return b"{}"

    pins = (HELD, PIN)
    failed = da.lookup(pins, FakeOsv({"results": []}), _clock(), scrub=str)
    crashed = da.lookup_bounded(pins, crash, _clock(), scrub=str)
    late = da.lookup_bounded(pins, stuck, _clock(), wall_s=0.05, scrub=str)
    release.set()
    for found, cause in (
        (failed, "failed (ValueError)"),
        (crashed, "failed (RecursionError)"),
        (late, "did not finish within 0 seconds"),
    ):
        assert found.note == (
            f"Dependency advisory lookup (OSV) {cause}; the 1 package version(s) "
            "this change pins were not checked for known advisories." + HELD_NOTE
        )


def test_a_held_name_is_scrubbed_before_it_is_quoted():
    """Quoting rewrites the backtick, so a later scrub would miss the value."""
    found = da.lookup(
        (HELD,), FakeOsv({}), _clock(), scrub=lambda t: t.replace("acme`", "[gone]")
    )
    assert '`"[gone]\\u003cb> 2.4.0"`' in found.note


def test_a_change_with_only_held_pins_makes_no_call():
    osv = FakeOsv({"results": []})
    found = da.lookup((HELD,) * 12, osv, _clock(), scrub=str)
    assert osv.calls == []
    assert found.checked == 0
    assert found.note.count("2.4.0") == da.MAX_HELD_NAMED
    assert found.note.endswith(" (+2 more).")


def _many() -> da.Lookup:
    return da.Lookup(
        tuple(
            da.Advisory(
                da.Pinned("PyPI", f"pkg{i}", "1.0", "requirements.txt", i),
                f"GHSA-{i}",
                (),
                "HIGH",
                ("2.0",),
                "x" * 100,
            )
            for i in range(60)
        ),
        60,
    )


def test_the_block_is_cut_at_its_cap_on_a_whole_line():
    block, note = da.advisories_block(_many(), None)
    assert note == ""
    assert block is not None
    text = block.content.text
    assert len(text) <= da.ADVISORIES_CHARS + 60
    assert text.endswith("more lines dropped at the block's cap.)")
    assert text.split("\n")[-2].endswith("x" * 100)


def test_no_room_leaves_the_block_out_with_a_note():
    block, note = da.advisories_block(_many(), 100)
    assert block is None
    assert note.startswith(
        "Dependency advisory lookup (OSV) found 60 advisories, but the model's "
        "input room could not hold the block, so no lens saw them: pkg0 1.0 GHSA-0"
    )


def test_transport_post_sends_json_and_refuses_a_non_200():
    class Transport:
        def __init__(self, status: int):
            self.status = status
            self.seen: list[tuple[object, ...]] = []

        def request(self, *_args, **_kwargs):
            raise AssertionError("a per-read socket timeout does not bound a reply")

        def stream(self, method, url, headers, body, window, max_bytes=None):
            self.seen.append(
                (method, url, headers["Content-Type"], body, window, max_bytes)
            )
            return HttpResponse(self.status, {}, b'{"ok": 1}')

    ok = Transport(200)
    assert da.transport_post(ok)(da.OSV_QUERY_URL, b"{}", 5.0) == b'{"ok": 1}'
    assert ok.seen == [
        (
            "POST",
            da.OSV_QUERY_URL,
            "application/json",
            b"{}",
            StreamWindow(5.0),
            da.MAX_REPLY_BYTES,
        )
    ]
    with pytest.raises(BoundaryError, match="OSV answered HTTP 429"):
        da.transport_post(Transport(429))(da.OSV_QUERY_URL, b"{}", 5.0)


class _Trickle(http.server.BaseHTTPRequestHandler):
    """Answers 200 and then sends one body byte every 50 ms for ~3 s, so
    no single read ever waits long enough for a socket timeout."""

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Length", "60")
        self.end_headers()
        try:
            for _ in range(60):
                self.wfile.write(b" ")
                self.wfile.flush()
                time.sleep(0.05)
        except OSError:
            pass

    def log_message(self, *_args):
        pass


def test_a_reply_that_keeps_trickling_is_cut_at_the_call_window():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Trickle)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    try:
        post = da.transport_post(
            UrllibStreamingTransport(allowed_schemes=frozenset({"http"}))
        )
        url = f"http://127.0.0.1:{server.server_address[1]}/v1/querybatch"
        started = time.monotonic()
        with pytest.raises(BoundaryError):
            post(url, b"{}", 0.5)
        assert time.monotonic() - started < 2.0
    finally:
        server.shutdown()
        server.server_close()


def test_on_unless_turned_off():
    assert da.enabled({})
    assert da.enabled({"ATLAS_DEPENDENCY_ADVISORIES": "1"})
    assert not da.enabled({"ATLAS_DEPENDENCY_ADVISORIES": "0"})


def test_a_cut_list_says_how_much_was_cut():
    items = tuple(
        da.Advisory(PIN, f"GHSA-{i}", (), "HIGH", (f"2.{i}", f"3.{i}"), "s")
        for i in range(10)
    )
    line = da.render(items).split("\n")[2]
    assert "GHSA-7 HIGH (+2 more);" in line
    assert "fixed in: 2.0, 3.0, 2.1, 3.1, 2.2, 3.2 (+14 more);" in line


def test_one_advisory_with_many_fixed_versions_says_how_many_were_cut():
    reply = {
        "id": "GHSA-x",
        "affected": [
            {
                "package": {"name": PIN.name, "ecosystem": PIN.ecosystem},
                "ranges": [
                    {
                        "type": "ECOSYSTEM",
                        "events": [{"fixed": f"2.{i}"} for i in range(7)],
                    }
                ],
            }
        ],
    }
    advisory = da._advisory(PIN, reply)
    assert len(advisory.fixed) == 7
    line = da.render((advisory,)).split("\n")[2]
    assert "fixed in: 2.0, 2.1, 2.2, 2.3, 2.4, 2.5 (+1 more);" in line
