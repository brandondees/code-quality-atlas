# SPDX-License-Identifier: MIT
# tests/test_repo_tarball_archive_under_cap.py
"""The live reviewer service reviews this repo's own pull requests from the
tarball GitHub serves at `/tarball/{sha}` -- the same bytes `git archive`
builds -- and refuses a review whose source tree is over its
source-archive cap (`source_archive.DEFAULT_ARCHIVE_BYTES`, the limits
object's own) before any model call. The parity anchors'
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
suite to skips. The discriminator is the staged context's own marker,
not `.git`'s presence: the reviewer service's staged copy is a work
tree of a **bare** repository (`bridge_staging` inits `repo.git` bare
and points the copy's `.git` file at it), so git answers
`--is-bare-repository` with `true` there and `false` in any checkout --
and absent-from-HEAD alone cannot carry the skip, because a committed
deletion (`git rm` + commit) produces the same probe result in a real
checkout; that shape is its own test below, which the reverted
discriminator (skip on absent-from-HEAD) fails. Mutants of this file
must be committed to be tested: every probe here reads HEAD's tree
(`git archive HEAD`, `git cat-file -e HEAD:`), so an uncommitted edit
to this file or to `.gitattributes` is invisible to them.
"""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from atlas_reviewer.snapshot import _REPO_LOCATION_VARS
from atlas_reviewer.source_archive import DEFAULT_ARCHIVE_BYTES

ROOT = Path(__file__).resolve().parent.parent
THIS_FILE = Path(__file__).resolve()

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


def _clean_git_env() -> dict[str, str]:
    """The caller's environment minus the repository-location overrides
    (`atlas_reviewer.snapshot._REPO_LOCATION_VARS`), so an exported
    `GIT_DIR` or `GIT_INDEX_FILE` in the invoking session cannot point a
    scratch clone's git at another repository -- the same strip the
    fixture builder's git subprocesses run under."""
    return {
        k: v for k, v in os.environ.items() if k not in _REPO_LOCATION_VARS
    }  # fmt: skip


def _not_a_checkout_reason() -> str | None:
    """Why this tree must not be asserted against checkout content, when
    that is the case: the reviewer service's staged copy is a work tree
    of a **bare** repository (`bridge_staging.stage_script` inits
    `{root}/repo.git` bare; `stage_copy_steps` points the copy's `.git`
    file at it), so git answers `--is-bare-repository` with `true` there
    and `false` in every real checkout -- CI's `actions/checkout`, a dev
    clone. A directory that is no git repository at all (a bare archive
    extraction a human might run pytest in) is neither, and gets the
    same skip: nothing here can assert checkout content without one."""
    out = subprocess.run(
        ["git", "rev-parse", "--is-bare-repository"],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if out.returncode != 0:
        return (
            "this tree is no git repository at all (a bare archive "
            "extraction) -- neither a checkout nor the staged copy; run "
            "from a checkout to assert the fixtures' presence"
        )
    if out.stdout.strip() == "true":
        return (
            "this tree is a work tree of a bare repository -- the "
            "reviewer service's staged copy of the source archive, whose "
            "HEAD is the archive's own tree (bridge_staging's repo.git); "
            "the export-ignored binaries are absent here by the rule this "
            "file guards -- run from a checkout to assert the fixtures' "
            "presence"
        )
    return None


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
    under atlas_reviewer's source-archive cap, so the live reviewer can
    stage this repo's own trees instead of refusing every review of it."""
    size = len(_head_tarball())
    assert size <= DEFAULT_ARCHIVE_BYTES, (
        f"`git archive HEAD` is {size} bytes, over the "
        f"{DEFAULT_ARCHIVE_BYTES}-byte upload cap (the source archive "
        "limits' own, atlas_reviewer/source_archive.py) the live reviewer "
        "refuses a source tree past -- "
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
    disk, so a deleted fixture binary fails CI instead of degrading the
    fixture tests to skips. The skip is reserved for the staged context's
    own marker (a bare repository at this tree's gitdir), never for
    absent-from-HEAD alone: a committed deletion also empties HEAD's
    tree of the binary, in a checkout, and is the regression this test
    exists to fail -- its own test below pins that shape."""
    not_a_checkout = _not_a_checkout_reason()
    if not_a_checkout is not None:
        pytest.skip(not_a_checkout)
    for name in _EXCLUDED_FIXTURE_BINARIES:
        tracked = subprocess.run(
            ["git", "cat-file", "-e", f"HEAD:{name}"],
            check=False,
            cwd=ROOT,
            capture_output=True,
            timeout=60,
        )
        assert tracked.returncode == 0, (
            f"{name} is not in HEAD's tree of this non-bare checkout -- a "
            "committed deletion (git rm + commit) removed a fixture binary "
            "from the repo. The export-ignore rules keep the binaries out "
            "of source archives only; every checkout reader (the "
            "committed-anchor tests, the fixture loader, the builder) "
            "needs them tracked and on disk. Restore the file."
        )
        assert (ROOT / name).is_file(), (
            f"{name} is tracked at HEAD but missing from the working tree "
            "-- the fixture binaries must not be deleted from the repo: "
            "the export-ignore rules keep them out of source archives "
            "only, and every checkout reader (the committed-anchor tests, "
            "the fixture loader, the builder) needs them on disk. Restore "
            "the file."
        )


def test_a_committed_deletion_fails_the_presence_pin_not_skips(tmp_path):
    """The committed-deletion shape -- `git rm` + commit, what a CI
    checkout carries after such a commit -- is a real, non-bare checkout
    whose HEAD no longer tracks a fixture binary: the presence pin must
    fail it, naming the file. The mutant this test exists to catch is
    the discriminator reverted to the absent-from-HEAD probe alone,
    which reads this same shape as the staged-archive skip: that run
    exits 0 with the fixture tests degraded to skips, the silent
    regression     the r1 fix round named."""
    not_a_checkout = _not_a_checkout_reason()
    if not_a_checkout is not None:
        # A staged tree's clone has no binaries to delete -- the shape
        # this test builds only exists where a checkout does.
        pytest.skip(not_a_checkout)
    clone = tmp_path / "clone"
    cloned = subprocess.run(
        ["git", "clone", "-q", f"file://{ROOT}", str(clone)],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
        env=_clean_git_env(),
    )
    assert cloned.returncode == 0, f"the scratch clone failed:\n{cloned.stderr}"

    def git(*args: str) -> None:
        # The identity rides this test's own `-c` flags, not the
        # environment or a global config: a CI runner has neither, and a
        # bare `git commit` exits 128 there ("Author identity unknown")
        # before the test reaches its assertion. A failing step names
        # itself and carries git's stderr, so the failure is legible
        # instead of a captured-and-swallowed CalledProcessError.
        run = subprocess.run(
            [
                "git",
                "-C",
                str(clone),
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.com",
                *args,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            env=_clean_git_env(),
        )
        assert run.returncode == 0, (
            f"the scratch clone's git step failed ({' '.join(args)}):\n{run.stderr}"
        )

    binary = _EXCLUDED_FIXTURE_BINARIES[0]
    (clone / binary).unlink()
    git("add", "-A")
    git("commit", "-qm", "drop the fixture binary")
    # The clone carries this file's *committed* text; the mutant check has
    # to grade the discriminator under review, so the clone runs this
    # file's current text, copied in before the pytest subprocess.
    shutil.copyfile(THIS_FILE, clone / "tests" / THIS_FILE.name)
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            (
                "tests/test_repo_tarball_archive_under_cap.py"
                "::test_the_fixture_binaries_are_present_in_a_real_checkout"
            ),
        ],
        check=False,
        cwd=clone,
        capture_output=True,
        text=True,
        timeout=600,
        env=_clean_git_env(),
    )
    assert run.returncode != 0, (
        "the committed-deletion shape did not fail the presence pin -- "
        f"the discriminator reads it as something else:\n{run.stdout}\n{run.stderr}"
    )
    assert binary in run.stdout, (
        f"the failure does not name the deleted binary:\n{run.stdout}"
    )
    assert "SKIPPED" not in run.stdout, (
        f"the committed-deletion shape was skipped, not failed "
        f"(the reverted discriminator's silent shape):\n{run.stdout}"
    )
