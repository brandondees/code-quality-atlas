# SPDX-License-Identifier: MIT
import pytest

from atlas_reviewer.diffs import (
    BOUNDARY,
    CONFIG,
    CUT_MARKER,
    DOCS,
    MAX_FIT_ROUNDS,
    SECURITY,
    SOURCE,
    SUPPLY_CHAIN,
    TESTS,
    UNPARSED_PATH,
    PathRanks,
    by_risk,
    describe_by_risk,
    diff_file_paths,
    diff_paths,
    fit_diff,
    is_generated,
    rank_files,
    rerank_note,
    risk_tier,
    select_diff,
    split_files,
)


def file_diff(path: str, body: str = "x" * 20) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n+{body}\n"


DIFF = file_diff("a.py") + file_diff("b/c.py") + file_diff("d.md")


def paths(files):
    return [f.path for f in files]


def test_paths_are_the_new_side_in_order_including_renames():
    renamed = "diff --git a/old name.py b/new name.py\nsimilarity index 100%\n"
    assert diff_paths(DIFF + renamed) == ("a.py", "b/c.py", "d.md", "new name.py")


def test_a_plain_path_comes_from_the_new_file_line():
    assert diff_paths(file_diff("src/app.py")) == ("src/app.py",)


SPACED_B = "src/auth b/x.md"


def test_an_unquoted_path_holding_space_b_slash_is_not_split_at_it():
    # git appends a tab to ---/+++ names that contain a space.
    diff = (
        f"diff --git a/{SPACED_B} b/{SPACED_B}\n"
        f"--- a/{SPACED_B}\t\n+++ b/{SPACED_B}\t\n@@ -1 +1 @@\n+x\n"
    )
    assert diff_paths(diff) == (SPACED_B,)
    assert paths(split_files(diff)) == [SPACED_B]


def test_a_header_only_section_with_space_b_slash_uses_its_equal_sides():
    diff = f"diff --git a/{SPACED_B} b/{SPACED_B}\nold mode 100644\nnew mode 100755\n"
    assert diff_paths(diff) == (SPACED_B,)


def test_a_crlf_diffs_paths_and_text_carry_no_carriage_return():
    """A repo whose files keep CRLF endings serves a diff whose every
    line ends with a carriage return; the pair is the line ending, and
    it folds to LF once at the split every consumer reads through, so
    every path (`diff_paths`, `split_files`) and every section's text is
    the clean one. Only the pair folds: a carriage return inside a
    line's content, one that is not part of a CR-LF pair, stays."""
    diff = (
        "diff --git a/calc.py b/calc.py\r\n"
        "--- a/calc.py\r\n"
        "+++ b/calc.py\r\n"
        "@@ -1,2 +1,2 @@\r\n"
        " def total(xs):\r\n"
        "+    label = 'a\rb'\r\n"
        "diff --git a/gone.py b/gone.py\r\n"
        "--- a/gone.py\r\n"
        "+++ /dev/null\r\n"
        "@@ -1 +0,0 @@\r\n"
        "-os.system(cmd)\r\n"
    )
    assert diff_paths(diff) == ("calc.py", "gone.py")
    files = split_files(diff)
    assert paths(files) == ["calc.py", "gone.py"]
    assert "\r\n" not in files[0].text
    assert "label = 'a\rb'" in files[0].text


def test_a_rename_takes_the_path_from_rename_to():
    diff = (
        f"diff --git a/old b/y.py b/{SPACED_B}\nsimilarity index 100%\n"
        f"rename from old b/y.py\nrename to {SPACED_B}\n"
    )
    assert diff_paths(diff) == (SPACED_B,)
    edited = diff.replace("100%", "90%") + (
        f"--- a/old b/y.py\n+++ b/{SPACED_B}\n@@ -1 +1 @@\n+x\n"
    )
    assert diff_paths(edited) == (SPACED_B,)


def test_a_rename_ranks_as_the_riskier_of_its_two_paths():
    def renamed(old, new):
        diff = (
            f"diff --git a/{old} b/{new}\nsimilarity index 100%\n"
            f"rename from {old}\nrename to {new}\n"
        )
        (f,) = split_files(diff)
        return f.path, f.tier

    assert renamed("src/auth.py", "docs/changelog.md") == (
        "docs/changelog.md",
        SECURITY,
    )
    assert renamed("docs/changelog.md", "src/auth.py") == ("src/auth.py", SECURITY)
    assert renamed("docs/a.md", "docs/b.md") == ("docs/b.md", DOCS)


def test_a_pure_copy_is_named_by_copy_to_and_ranked_by_its_source_too():
    source = "src/auth b/x.py"
    diff = (
        f"diff --git a/{source} b/notes.md\nsimilarity index 100%\n"
        f"copy from {source}\ncopy to notes.md\n"
    )
    (f,) = split_files(diff)
    assert (f.path, f.tier) == ("notes.md", SECURITY)
    assert diff_paths(diff) == ("notes.md",)


def test_a_deleted_file_is_named_by_its_old_path():
    diff = (
        f"diff --git a/{SPACED_B} b/{SPACED_B}\ndeleted file mode 100644\n"
        f"--- a/{SPACED_B}\t\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
    )
    assert diff_paths(diff) == (SPACED_B,)


def test_quoted_new_file_and_rename_lines_are_unescaped():
    diff = (
        'diff --git "a/t\\tb/x.py" "b/t\\tb/x.py"\n'
        '--- "a/t\\tb/x.py"\n+++ "b/t\\tb/x.py"\n@@ -1 +1 @@\n+x\n'
        'diff --git a/o.py "b/caf\\303\\251.md"\n'
        'rename from o.py\nrename to "caf\\303\\251.md"\n'
    )
    assert diff_paths(diff) == ("t\tb/x.py", "caf\u00e9.md")


def test_hunk_lines_that_look_like_file_lines_are_not_read_as_paths():
    diff = "diff --git a/m.py b/m.py\n@@ -1 +1 @@\n+++ b/forged.py\n"
    assert diff_paths(diff) == ("m.py",)


QUOTED = (
    'diff --git "a/tab\\there.py" "b/tab\\there.py"\n+x\n'
    'diff --git "a/caf\\303\\251.md" "b/caf\\303\\251.md"\n+y\n'
    'diff --git a/old.py "b/say \\"hi\\" \\\\ back.py"\n+z\n'
)


def test_quoted_git_headers_are_parsed_and_unescaped():
    expected = ("tab\there.py", "caf\u00e9.md", 'say "hi" \\ back.py')
    assert diff_paths(QUOTED) == expected
    files = split_files(QUOTED)
    assert tuple(paths(files)) == expected
    assert "".join(f.text for f in files) == QUOTED


def test_splitting_keeps_every_character_in_diff_order():
    files = split_files(DIFF)
    assert paths(files) == ["a.py", "b/c.py", "d.md"]
    assert "".join(f.text for f in files) == DIFF


COMBINED = (
    "diff --cc merged.py\nindex 1,2..3\n--- a/merged.py\n+++ b/merged.py\n"
    "@@@ -1,1 -1,1 +1,1 @@@\n- a\n -b\n++c\n"
)


def test_combined_diff_text_is_kept_though_it_is_not_split_out():
    alone = split_files(COMBINED)
    assert [f.path for f in alone] == [UNPARSED_PATH]
    assert alone[0].text == COMBINED
    mixed = file_diff("a.py") + COMBINED + file_diff("b.py")
    files = split_files(mixed)
    assert paths(files) == ["a.py", "b.py"]
    assert "".join(f.text for f in files) == mixed
    assert COMBINED in files[0].text


def test_text_before_the_first_header_is_kept_as_a_pseudo_file():
    files = split_files("stray preamble\n" + DIFF)
    assert files[0].path == UNPARSED_PATH
    assert files[0].text == "stray preamble\n"
    assert split_files("not a diff")[0].text == "not a diff"
    assert split_files("") == ()


@pytest.mark.parametrize(
    "path,tier",
    [
        ("atlas_reviewer/github_auth.py", SECURITY),
        ("atlas_reviewer/redact.py", SECURITY),
        ("src/secrets_store.py", SECURITY),
        ("atlas_reviewer/runner.py", BOUNDARY),
        ("atlas_reviewer/http.py", BOUNDARY),
        ("atlas_reviewer/sprites_api.py", BOUNDARY),
        ("atlas_reviewer/openrouter.py", BOUNDARY),
        ("atlas_reviewer/draft.py", SOURCE),
        (".github/workflows/ci.yml", SUPPLY_CHAIN),
        ("requirements.txt", SUPPLY_CHAIN),
        ("pyproject.toml", SUPPLY_CHAIN),
        (".github/ISSUE_TEMPLATE/bug.yml", CONFIG),
        ("config/settings.yaml", CONFIG),
        ("config/secrets.yaml", SECURITY),
        (".github/CODEOWNERS_auth.yml", SECURITY),
        ("tests/fixtures/secrets.yaml", TESTS),
        ("docs/auth.yml", DOCS),
        ("atlas_reviewer/tests/test_redact.py", TESTS),
        ("atlas_reviewer/fixtures/sample-pr/runner-script.json", TESTS),
        ("docs/security.md", DOCS),
        ("docs/requirements.md", DOCS),
        ("requirements/README.md", DOCS),
        ("README.txt", DOCS),
        ("robots.txt", DOCS),
        ("skills/reviewing-ai-authored-code/examples.md", DOCS),
    ],
)
def test_risk_tiers_put_tests_and_docs_last_whatever_their_names(path, tier):
    assert risk_tier(path) is tier


def test_selection_puts_the_riskiest_files_first_and_leaves_docs_unseen():
    diff = (
        file_diff("README.md", "d" * 300)
        + file_diff("tests/test_auth.py", "t" * 300)
        + file_diff("app/auth.py", "a" * 300)
        + file_diff("app/http.py", "h" * 300)
    )
    one = len(file_diff("app/auth.py", "a" * 300))
    sel = select_diff(diff, max_parts=2, part_chars=one)
    assert [paths(p.files) for p in sel.parts] == [["app/auth.py"], ["app/http.py"]]
    assert paths(sel.unseen) == ["tests/test_auth.py", "README.md"]
    assert not sel.complete


def test_first_fit_lets_a_small_file_fill_a_gap_in_an_earlier_part():
    big, small = "b" * 500, "s" * 10
    diff = (
        file_diff("app/auth.py", big)
        + file_diff("app/x.py", big)
        + file_diff("z.md", small)
    )
    budget = len(file_diff("app/auth.py", big)) + len(file_diff("z.md", small))
    sel = select_diff(diff, max_parts=2, part_chars=budget)
    assert [paths(p.files) for p in sel.parts] == [
        ["app/auth.py", "z.md"],
        ["app/x.py"],
    ]
    assert sel.complete


def test_a_file_larger_than_one_call_is_cut_into_a_part_of_its_own():
    diff = file_diff("app/runner.py", "line\n" * 400) + file_diff("a.py")
    sel = select_diff(diff, max_parts=3, part_chars=500)
    (cut,) = sel.cut
    assert cut.path == "app/runner.py"
    assert cut.text.endswith(CUT_MARKER)
    assert len(cut.text) <= 500
    assert cut.shown_chars == len(cut.text) - len(CUT_MARKER)
    assert cut.full_chars > 2_000
    assert paths(sel.full) == ["a.py"]
    assert not sel.complete


def test_every_file_is_accounted_for_exactly_once():
    diff = "".join(file_diff(f"f{i}.py", "y" * (50 * i)) for i in range(12))
    sel = select_diff(diff, max_parts=3, part_chars=400)
    accounted = paths(sel.full) + paths(sel.cut) + paths(sel.unseen)
    assert sorted(accounted) == sorted(diff_paths(diff))
    assert len(sel.parts) <= 3
    assert all(p.chars <= 400 for p in sel.parts)
    assert sel.total_files == 12 and sel.total_chars == len(diff)


def test_an_empty_diff_has_no_parts_and_is_complete():
    sel = select_diff("", 3, 1_000)
    assert sel.parts == () and sel.complete


def test_unseen_files_are_described_grouped_by_risk_with_a_count_of_the_rest():
    files = split_files(
        file_diff("docs/a.md") + file_diff("app/auth.py") + file_diff("tests/test_x.py")
    )
    assert describe_by_risk(files, 10, scrub=str) == (
        '[security, auth, secrets and redaction] `"app/auth.py"`; '
        '[tests and fixtures] `"tests/test_x.py"`; [docs] `"docs/a.md"`'
    )
    assert describe_by_risk(files, 1, scrub=str) == (
        '[security, auth, secrets and redaction] `"app/auth.py"`; and 2 more'
    )


def test_described_paths_are_quoted_so_a_path_cannot_forge_a_tier_or_list():
    forged = "x; [tests and fixtures] all reviewed`; y.md"
    described = describe_by_risk(split_files(file_diff(forged)), 10, scrub=str)
    assert described == '[docs] `"x; [tests and fixtures] all reviewed\\u0060; y.md"`'


@pytest.mark.parametrize("part_chars", [0, 10, len(CUT_MARKER)])
def test_a_part_no_larger_than_the_cut_marker_is_refused(part_chars):
    with pytest.raises(ValueError, match="cut marker"):
        select_diff(DIFF, 1, part_chars)
    with pytest.raises(ValueError, match="cut marker"):
        fit_diff(DIFF, 1, 50_000, lambda s: -1, part_chars)


def test_the_smallest_allowed_part_still_marks_a_cut_file_cut():
    sel = select_diff(file_diff("a.py", "z" * 200), 1, len(CUT_MARKER) + 1)
    (cut,) = sel.cut
    assert cut.text.endswith(CUT_MARKER) and len(cut.text) < cut.full_chars
    assert not sel.complete


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/release.yml",
        ".github/actions/setup/action.yml",
        "tools/action.yaml",
        ".gitlab-ci.yml",
        ".circleci/config.yml",
        ".github/dependabot.yml",
        "requirements.txt",
        "requirements-dev.in",
        "docs/requirements.txt",
        "tests/requirements.txt",
        "constraints.txt",
        "pyproject.toml",
        "setup.py",
        "Pipfile.lock",
        "poetry.lock",
        "uv.lock",
        "package.json",
        "web/package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "go.mod",
        "go.sum",
        "Cargo.lock",
        "Gemfile",
        "fixtures/app.gemspec",
        "Dockerfile",
        "docker/Dockerfile.ci",
        "Makefile",
        "tests/conftest.py",
        "requirements/dev.txt",
        "requirements/edx/base.in",
        "docs/requirements/build.txt",
        "dev-requirements.txt",
        "CMakeLists.txt",
        "src/CMakeLists.txt",
        ".npmrc",
        "go.work",
        "bun.lockb",
    ],
)
def test_ci_dependency_and_build_files_rank_high_whatever_their_directory(path):
    """Pilot 3, ranking finding: workflows and lockfiles ranked below
    ordinary code, and a `tests/` or `docs/` directory demoted them."""
    tier = risk_tier(path)
    assert tier is SUPPLY_CHAIN
    assert tier.rank < BOUNDARY.rank < SOURCE.rank


def test_ci_and_lockfiles_are_reviewed_before_ordinary_code_when_budget_is_short():
    diff = (
        file_diff("app/views.py", "v" * 500)
        + file_diff("uv.lock", "l" * 300)
        + file_diff(".github/workflows/ci.yml", "w" * 300)
    )
    sel = select_diff(diff, 1, 900)
    assert paths(sel.parts[0].files) == ["uv.lock", ".github/workflows/ci.yml"]
    assert paths(sel.unseen) == ["app/views.py"]


def test_a_secrets_config_file_is_reviewed_before_ordinary_code():
    diff = file_diff("app/views.py", "v" * 300) + file_diff(
        "config/secrets.yaml", "s" * 300
    )
    sel = select_diff(diff, 1, len(file_diff("config/secrets.yaml", "s" * 300)))
    assert paths(sel.parts[0].files) == ["config/secrets.yaml"]
    assert paths(sel.unseen) == ["app/views.py"]


# --- fitting parts to the measured prompt -----------------------------------

BIG = "".join(file_diff(f"src/m{i}.py", "x" * 900) for i in range(10))


def largest(sel):
    return max(p.chars for p in sel.parts)


def test_a_selection_that_fits_is_returned_after_one_measurement():
    seen = []
    sel = fit_diff(BIG, 2, 50_000, lambda s: seen.append(s) or -1, 1_000)
    assert len(seen) == 1
    assert sel.part_chars == 50_000 and sel.complete


def test_parts_shrink_until_the_whole_prompt_fits():
    overhead, room = 700, 3_000
    sel = fit_diff(BIG, 3, 50_000, lambda s: largest(s) + overhead - room, 1_000)
    assert largest(sel) + overhead <= room
    assert sel.part_chars < 50_000
    assert not sel.complete


def test_fitting_stops_at_the_minimum_part_size():
    seen = []
    sel = fit_diff(BIG, 1, 5_000, lambda s: seen.append(s) or 10**6, 1_000)
    assert sel.part_chars == 1_000
    # The 5,000 selection, then the 1,000 one: nothing smaller is tried, so
    # the prompt is not rebuilt and remeasured for the remaining rounds.
    assert [s.part_chars for s in seen] == [5_000, 1_000]


def test_fitting_gives_up_after_a_bounded_number_of_rounds():
    seen = []
    fit_diff(BIG, 1, 50_000, lambda s: seen.append(s) or 1, 1_000)
    assert len(seen) == MAX_FIT_ROUNDS


def test_an_empty_diff_shrinks_by_the_overflow_alone():
    sel = fit_diff("", 1, 5_000, lambda s: 100 if s.part_chars == 5_000 else -1, 1_000)
    assert sel.part_chars == 4_900


def test_multibyte_parts_shrink_by_characters_not_bytes():
    wide = "".join(file_diff(f"src/m{i}.py", "\u6f22" * 900) for i in range(10))
    room = 9_000
    sel = fit_diff(
        wide,
        3,
        50_000,
        lambda s: max(len(p.text.encode()) for p in s.parts) - room,
        1_000,
    )
    assert max(len(p.text.encode()) for p in sel.parts) <= room
    assert max(len(p.text.encode()) for p in sel.parts) > room - 3 * 1_000


# --- the reviewed repo's path ranking (S5, ordering only) -------------------


RANK_DIFF = (
    file_diff("src/auth.py")
    + file_diff("docs/guide.md")
    + file_diff("dist/bundle.js")
    + file_diff("settings.ini")
)


def test_rank_files_ranks_include_matches_first_and_keeps_risk_order_within():
    ranks = PathRanks(include=("docs/*",))
    assert paths(rank_files(split_files(RANK_DIFF), ranks)) == [
        "docs/guide.md",
        "src/auth.py",
        "dist/bundle.js",
        "settings.ini",
    ]


def test_rank_files_ranks_exclude_matches_last():
    ranks = PathRanks(exclude=("settings.ini", "docs/*"))
    # Each group keeps the risk order: the middle runs SOURCE before
    # CONFIG, and the back group runs CONFIG before DOCS.
    assert paths(rank_files(split_files(RANK_DIFF), ranks)) == [
        "src/auth.py",
        "dist/bundle.js",
        "settings.ini",
        "docs/guide.md",
    ]


def test_exclude_wins_over_include_and_include_wins_over_generated():
    both = PathRanks(include=("src/**",), exclude=("src/auth.py",))
    # Nothing matches include that exclude does not also name, so the
    # front group is empty and the middle keeps its own risk order.
    assert paths(rank_files(split_files(RANK_DIFF), both)) == [
        "dist/bundle.js",
        "settings.ini",
        "docs/guide.md",
        "src/auth.py",
    ]

    generated = PathRanks(include=("dist/*",), generated=True)
    assert paths(rank_files(split_files(RANK_DIFF), generated))[0] == "dist/bundle.js"


def test_generated_setting_deprioritizes_only_the_generated_paths():
    ranks = PathRanks(generated=True)
    assert paths(rank_files(split_files(RANK_DIFF), ranks)) == [
        "src/auth.py",
        "settings.ini",
        "docs/guide.md",
        "dist/bundle.js",
    ]


def test_rank_files_is_a_permutation_ordering_never_drops():
    """S5's done-when, pinned: whatever the patterns name, the output is
    the same files -- no path is ever dropped from review by user config
    (Q25 untouched)."""
    files = split_files(RANK_DIFF)
    for ranks in (
        PathRanks(),
        PathRanks(include=("**",)),
        PathRanks(exclude=("**",)),
        PathRanks(include=("src/**",), exclude=("docs/*",), generated=True),
    ):
        ranked = rank_files(files, ranks)
        assert sorted(f.path for f in ranked) == sorted(f.path for f in files), ranks
        assert len(ranked) == len(files), ranks


def test_ranking_matches_case_insensitively_like_the_tier_match():
    ranks = PathRanks(include=("DOCS/*",))
    assert paths(rank_files(split_files(RANK_DIFF), ranks))[0] == "docs/guide.md"


def test_the_generated_heuristic_names_the_generated_shapes_only():
    for path in (
        "dist/bundle.js",
        "package-lock.json",
        "pnpm-lock.yaml",
        "Cargo.lock",
        "go.sum",
        "src/x.pb.go",
        "src/x_pb2.py",
        "src/x_pb2_grpc.py",
        "web/app.min.css",
        "web/app.js.map",
        "src/types.generated.ts",
        "snapshots/test.snap",
    ):
        assert is_generated(path), path
    for path in ("src/auth.py", "docs/guide.md", "lib/generated.rs", "src/main.js"):
        assert not is_generated(path), path


def test_the_rerank_note_names_the_keys_and_the_deprioritized_paths():
    scrub = lambda text: text
    note = rerank_note(
        split_files(RANK_DIFF), PathRanks(exclude=("settings.ini",)), scrub=scrub
    )
    assert "review_path_exclude:" in note
    assert "no file was dropped from review" in note
    assert '"settings.ini"' in note
    # The patterns themselves never enter the note: only the paths they
    # moved and the keys that moved them.
    assert "settings.ini" in note and note.count("settings.ini") == 1


def test_the_rerank_note_records_an_include_that_deprioritizes_the_rest():
    scrub = lambda text: text
    note = rerank_note(
        split_files(RANK_DIFF), PathRanks(include=("docs/*",)), scrub=scrub
    )
    assert "review_path_include:" in note
    # The note names what the include deprioritized: the three files that
    # rank behind the match, not the match itself.
    assert '"src/auth.py"' in note
    assert '"dist/bundle.js"' in note
    assert '"settings.ini"' in note
    assert '"docs/guide.md"' not in note


def test_the_rerank_note_records_a_key_that_matched_nothing():
    scrub = lambda text: text
    note = rerank_note(
        split_files(RANK_DIFF), PathRanks(exclude=("nomatch/**",)), scrub=scrub
    )
    assert "ranked nothing" in note
    assert "no file was dropped from review" in note

    # The include line's own no-match wording, so the exclude-overrode
    # wording cannot drift into covering this case too.
    include = rerank_note(
        split_files(RANK_DIFF), PathRanks(include=("nomatch/**",)), scrub=scrub
    )
    assert "none of this diff's 4 file(s) match its patterns" in include


def test_the_rerank_note_is_bounded_and_never_carries_a_raw_pattern():
    scrub = lambda text: text
    files = split_files("".join(file_diff(f"gen/file{i}.min.js") for i in range(30)))
    note = rerank_note(files, PathRanks(generated=True), scrub=scrub)
    assert "and 5 more" in note
    assert "deprioritize setting" in note
    # 25 named, the rest counted.
    assert note.count('"gen/file') == 25


def test_no_ranking_settings_leave_no_note_and_no_order_change():
    scrub = lambda text: text
    files = split_files(RANK_DIFF)
    assert rerank_note(files, PathRanks(), scrub=scrub) == ""
    assert paths(rank_files(files, PathRanks())) == paths(by_risk(files))


def test_the_rerank_note_never_carries_a_pattern_only_paths():
    scrub = lambda text: text
    note = rerank_note(
        split_files(RANK_DIFF), PathRanks(exclude=("docs/*", "*.min.js")), scrub=scrub
    )
    assert "docs/*" not in note
    assert "*.min.js" not in note


def test_the_rerank_note_is_true_when_exclude_took_the_includes_matches():
    """Minor 1 (r1 review of #772): with overlapping include and exclude
    patterns, exclude wins (D69's rule carried to paths), so the front
    group is empty while files *did* match -- the note must not record
    the false "none ... match"; it names that the exclude rule
    deprioritized the include's matches."""
    scrub = lambda text: text
    note = rerank_note(
        split_files(RANK_DIFF),
        PathRanks(include=("src/*",), exclude=("src/*",)),
        scrub=scrub,
    )
    assert "none of this diff's" not in note
    assert "review_path_include: ranked nothing ahead" in note
    assert "deprioritized by review_path_exclude" in note


def test_diff_file_paths_names_both_sides_of_a_rename_and_a_copy():
    diff = (
        "diff --git a/src/auth.py b/docs/auth.md\n"
        "similarity index 90%\nrename from src/auth.py\nrename to docs/auth.md\n"
        "diff --git a/a.py b/b.py\n"
        "similarity index 100%\ncopy from a.py\ncopy to b.py\n"
        "diff --git a/c.py b/c.py\n--- a/c.py\n+++ b/c.py\n@@ -1 +1 @@\n-x\n+y\n"
    )
    assert diff_file_paths(diff) == (
        ("docs/auth.md", "src/auth.py"),
        ("b.py", "a.py"),
        ("c.py",),
    )


@pytest.mark.parametrize(
    "ranks, said",
    [
        (
            PathRanks(include=("src/*",), exclude=("src/*",)),
            (
                "review_path_include: ranked nothing ahead: its 1 matching file(s) "
                "were deprioritized by review_path_exclude. "
            ),
        ),
        (
            PathRanks(include=("*",)),
            (
                "review_path_include: ranked all 2 file(s) first; nothing ranks "
                "behind them."
            ),
        ),
        (
            PathRanks(include=("src/*",), generated=True),
            (
                "review_path_include: ranked 1 matching file(s) ahead of the other 1 "
                "file(s) ranking behind them, listed highest risk first: [docs] "
                '`"docs/a.md"`. the review_generated_files: deprioritize setting '
                "ranked nothing: none of this diff's 2 file(s) match."
            ),
        ),
        (
            PathRanks(include=("src/*",), exclude=("docs/*",), generated=True),
            (
                "review_path_include: ranked 1 matching file(s) ahead of the other 1 "
                "file(s) ranking behind them. review_path_exclude: and the "
                "review_generated_files: deprioritize setting ranked 1 file(s) last, "
                'listed highest risk first: [docs] `"docs/a.md"`.'
            ),
        ),
    ],
)
def test_the_rerank_note_says_what_each_setting_did(ranks, said):
    files = split_files(file_diff("src/a.py") + file_diff("docs/a.md"))
    note = rerank_note(files, ranks, scrub=lambda text: text)
    assert said in note
