# SPDX-License-Identifier: MIT
# tests/test_repo_tarball_archive_under_cap.py
"""The live reviewer service reviews this repo's own pull requests from the
tarball GitHub serves at `/tarball/{sha}` -- the same bytes `git archive`
builds -- and refuses a review whose source tree is over its
`MAX_TARBALL_BYTES` upload cap before any model call. The parity anchors'
eval fixtures (D97) landed six multi-megabyte binaries under
`atlas_reviewer/fixtures/pr640/` and `pr661/`, pushing that archive to
~35 MB against a 9 MiB cap: every review of this repo was refused, with no
diff-level signal anywhere in the repo that anything had broken.

The fix is `.gitattributes` `export-ignore` on the six binaries; this is
the guard that keeps it from silently regressing. It fails when
`git archive HEAD` grows past the cap again -- most plausibly a new large
fixture landing without its own export-ignore line -- naming the cap and
the rule file so the fix is one deliberate line away, the same shape the
private-name guard's per-fixture entry expects.

One context these rules deliberately change: the tree the reviewer
service stages from GitHub's tarball is the archive, so the suite its
`run_tests` tool runs against it lacks the six binaries. The tests that
need them (`atlas_reviewer/tests/test_snapshot.py`'s committed-anchor
tests) skip with a reason naming `.gitattributes` rather than failing
there; this guard, running in CI's checkout, is what keeps a checkout
honest. The size is the whole assertion,
not the file list: what the service needs
is an archive under its cap, whatever ships in it. A second test pins the
exclusions themselves -- the six binaries absent, the fixtures' small text
files still present -- so the rule's narrowing (binaries, not whole
directories) is stated where a future edit to `.gitattributes` can break
it on purpose rather than by drift. A third test closes the mirror side:
in a real checkout the binaries must be present (tracked at HEAD and on
disk), so a deleted fixture binary fails CI instead of degrading the
suite to skips; the same test skips in an archive-staged tree, where
HEAD's tree does not track the binaries and a checkout assertion would
be a phantom failure in the reviewer's own run_tests.
"""

import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from atlas_reviewer.runner import MAX_TARBALL_BYTES

ROOT = Path(__file__).resolve().parent.parent

# The archive members `.gitattributes` export-ignores, and one small text
# file per anchor that must stay in. Member names are unprefixed: this
# archive is built without --prefix, matching GitHub's /tarball/{sha} bytes
# the way atlas_reviewer's own guest unpack reads them.
_EXCLUDED_FIXTURE_BINARIES = (
    "atlas_reviewer/fixtures/pr640/history.bundle",
    "atlas_reviewer/fixtures/pr640/source.tar.gz",
    "atlas_reviewer/fixtures/pr640/source-771925a.tar.gz",
    "atlas_reviewer/fixtures/pr661/history.bundle",
    "atlas_reviewer/fixtures/pr661/source.tar.gz",
    "atlas_reviewer/fixtures/pr661/source-f82b4bf.tar.gz",
)
_KEPT_FIXTURE_TEXT = (
    "atlas_reviewer/fixtures/pr640/FIXTURE.md",
    "atlas_reviewer/fixtures/pr661/FIXTURE.md",
)


def _head_tarball() -> bytes:
    return subprocess.run(
        ["git", "archive", "--format=tar.gz", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=120,
    ).stdout  # fmt: skip


def test_head_archive_is_under_the_upload_cap():
    """`git archive HEAD` -- what GitHub's /tarball/{sha} serves -- stays
    under atlas_reviewer's MAX_TARBALL_BYTES, so the live reviewer can
    stage this repo's own trees instead of refusing every review of it."""
    size = len(_head_tarball())
    assert size <= MAX_TARBALL_BYTES, (
        f"`git archive HEAD` is {size} bytes, over the "
        f"{MAX_TARBALL_BYTES}-byte upload cap (atlas_reviewer/runner.py's "
        "MAX_TARBALL_BYTES) the live reviewer refuses a source tree past -- "
        "this repo's own PRs would be refused before any model call. Add an "
        "export-ignore line for the new large file to .gitattributes (the "
        "six existing exclusions are named there), or shrink what landed."
    )


def test_the_fixture_binaries_are_export_ignored_and_the_text_stays():
    """The exclusions are the six fixture binaries, and the fixtures' small
    text files still ship: the rule is scoped to what overflows the cap,
    not to whole fixture directories a reviewer might want to read."""
    with tarfile.open(fileobj=io.BytesIO(_head_tarball())) as tar:
        members = tar.getnames()
    present = [name for name in _EXCLUDED_FIXTURE_BINARIES if name in members]
    assert not present, (
        f"{present} are in `git archive HEAD` -- .gitattributes' "
        "export-ignore lines for them are gone or no longer match, and the "
        "archive is back at ~35 MB, over the reviewer's upload cap. Restore "
        "the lines (or add ones matching the new fixture's binaries)."
    )
    missing = [name for name in _KEPT_FIXTURE_TEXT if name not in members]
    assert not missing, (
        f"{missing} are missing from `git archive HEAD` -- .gitattributes "
        "now excludes more of the fixtures than the six binaries (a whole "
        "directory, say). The fixtures' small text files are reviewer-facing "
        "content; narrow the rule back to the binaries."
    )


def test_the_fixture_binaries_are_present_in_a_real_checkout():
    """A checkout -- CI's, a dev clone's -- carries the binaries the
    export-ignore rules drop from archives: each tracked at HEAD and on
    disk. The discriminator is HEAD's tree, not `.git`'s presence (the
    reviewer service's staged tree carries a git repository too, a bare
    one whose HEAD is the archive's own tree): a binary absent from
    HEAD's tree is the staged-archive context, where this suite has no
    business asserting checkout content, so it skips with the reason
    named; a binary tracked at HEAD but missing on disk is the
    regression this test exists for -- the fixture tests would report
    skips there, silently, instead of the deletion."""
    for name in _EXCLUDED_FIXTURE_BINARIES:
        tracked = subprocess.run(
            ["git", "cat-file", "-e", f"HEAD:{name}"],
            check=False,
            cwd=ROOT,
            capture_output=True,
            timeout=60,
        )
        if tracked.returncode != 0:
            pytest.skip(
                f"{name} is not in HEAD's tree: this is an archive-staged "
                "tree (the export-ignored binaries are absent there), not "
                "a checkout -- run from a checkout to assert the fixtures' "
                "presence"
            )
        assert (ROOT / name).is_file(), (
            f"{name} is tracked at HEAD but missing from the working tree "
            "-- the fixture binaries must not be deleted from the repo: "
            "the export-ignore rules keep them out of source archives "
            "only, and every checkout reader (the committed-anchor tests, "
            "the fixture loader, the builder) needs them on disk. Restore "
            "the file."
        )
