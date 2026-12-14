# SPDX-License-Identifier: MIT
"""Declared setup outputs and path arguments in the setup grammar (D1265,
the any-language environment carrier's first slice)."""

from __future__ import annotations

import pytest

from atlas_reviewer.repo_config import parse_setup_commands, read_repo_config

from .helpers import source_tarball

COMMANDS = "review_setup_commands: npm ci\n"


# ------------------------------------------------- path arguments


def test_a_setup_argument_may_carry_a_relative_path():
    read = parse_setup_commands(
        "review_setup_commands: bundle install --path vendor/bundle\n"
    )
    assert read.commands == (("bundle", "install", "--path", "vendor/bundle"),)
    assert read.notes == ()


@pytest.mark.parametrize(
    "arg",
    ["/etc/passwd", "../x", "a/../b", "a/./b", "a//b", "a/", "./a", "..", "."],
)
def test_a_path_argument_must_be_relative_and_traversal_free(arg):
    read = parse_setup_commands(f"review_setup_commands: tool --dir {arg}\n")
    assert read.commands == (), arg
    assert read.notes and "review_setup_commands:" in read.notes[0], arg


def test_the_verify_line_takes_the_same_path_arguments():
    from atlas_reviewer.repo_config import parse_verify_commands

    read = parse_verify_commands(
        "review_verify_commands: {python} -m pytest --collect-only -q tests/unit\n"
    )
    assert read.commands == (
        ("{python}", "-m", "pytest", "--collect-only", "-q", "tests/unit"),
    )
    assert parse_verify_commands("review_verify_commands: x ../y\n").commands == ()


# ------------------------------------------------- the outputs line


def test_an_outputs_line_parses_beside_the_commands_line():
    read = parse_setup_commands(
        COMMANDS + "review_setup_outputs: node_modules, ~/.npm, vendor/bundle\n"
    )
    assert read.commands == (("npm", "ci"),)
    assert read.outputs == ("node_modules", "~/.npm", "vendor/bundle")
    assert read.notes == ()


def test_no_outputs_line_reads_as_no_outputs():
    assert parse_setup_commands(COMMANDS).outputs == ()


def test_an_outputs_line_alone_is_unusable_and_names_its_key():
    read = parse_setup_commands("review_setup_outputs: node_modules\n")
    assert read.commands == ()
    assert read.outputs == ()
    assert len(read.notes) == 1
    assert "review_setup_outputs:" in read.notes[0]


@pytest.mark.parametrize(
    "value",
    [
        "",
        "/abs",
        "../up",
        "a/../b",
        "~/",
        "~",
        "~/../x",
        "~user/x",
        "a\\b",
        "a, a",
        "node_modules, node_modules/.bin",
        "~/.cargo, ~/.cargo/bin",
        "a, b, c, d, e",
        "with space",
    ],
)
def test_an_unusable_outputs_line_fails_the_whole_spec_open(value):
    read = parse_setup_commands(COMMANDS + f"review_setup_outputs: {value}\n")
    assert read.commands == (), value
    assert read.outputs == (), value
    assert read.notes and "review_setup_outputs:" in read.notes[-1], value
    # The note never echoes the rejected text (the shortest values are
    # substrings of the note's own `~/` wording).
    if len(value.strip()) > 2:
        assert value not in read.notes[-1]


def test_the_outputs_key_twice_is_unusable():
    read = parse_setup_commands(
        COMMANDS + "review_setup_outputs: a\nreview_setup_outputs: a\n"
    )
    assert read.commands == ()
    assert "2 review_setup_outputs: lines" in read.notes[0]


def test_sibling_outputs_sharing_a_prefix_are_not_nested():
    read = parse_setup_commands(COMMANDS + "review_setup_outputs: node, node_modules\n")
    assert read.outputs == ("node", "node_modules")


def test_the_outputs_key_draws_no_unsupported_note_in_the_merge_base_read():
    tarball = source_tarball(
        {"REVIEW.md": (COMMANDS + "review_setup_outputs: node_modules\n").encode()},
        top="example-app",
    )
    assert read_repo_config(tarball).unsupported_notes == ()
