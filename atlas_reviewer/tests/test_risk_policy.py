# SPDX-License-Identifier: MIT
"""Risk-based review policy (D1301)."""

from __future__ import annotations

import re

import pytest

from atlas_reviewer.repo_config import RiskRead, _risk, read_repo_config
from atlas_reviewer.risk_policy import (
    BYPASS_ALLOW,
    BYPASS_NEVER,
    CRITICAL,
    ELEVATED,
    HIGH,
    LOW,
    MEDIUM,
    NORMAL,
    TRIVIAL,
    RiskAssessment,
    RiskSignal,
    assess_risk,
    assess_risk_from_diff,
    ci_bypass_decision,
    diff_line_counts,
    is_security_path,
    org_ci_bypass,
)


def test_small_docs_change_is_trivial() -> None:
    risk = assess_risk(["README.md", "docs/a.md"], added=5, removed=2)
    assert risk.level == TRIVIAL
    assert risk.intent == "docs"
    assert risk.signal.level == LOW
    assert risk.trivial_ok


def test_small_test_only_change_is_trivial() -> None:
    assert assess_risk(["tests/test_a.py"], added=10).level == TRIVIAL


def test_big_docs_change_is_not_trivial() -> None:
    assert assess_risk(["docs/a.md"], added=500).level == NORMAL


def test_unknown_input_is_never_trivial() -> None:
    assert assess_risk([]).level == NORMAL


def test_plain_code_change_is_normal() -> None:
    risk = assess_risk(["src/util.py"], added=20)
    assert risk.level == NORMAL
    assert risk.signal.level == MEDIUM


@pytest.mark.parametrize(
    "path",
    ["src/auth/login.py", "app/payments/charge.py", "lib/crypto.go", "LICENSE"],
)
def test_security_and_legal_paths_are_elevated(path: str) -> None:
    risk = assess_risk([path], added=3)
    assert risk.level in (ELEVATED, CRITICAL)
    assert risk.signal.level == HIGH
    assert path not in risk.note


def test_docs_about_auth_are_not_security_code() -> None:
    assert assess_risk(["docs/auth.md"], added=3).level == TRIVIAL


def test_migration_is_elevated() -> None:
    assert assess_risk(["db/migrations/001.sql"], added=3).level == ELEVATED


@pytest.mark.parametrize(
    ("path", "security"),
    [
        ("src/processor.py", False),
        ("lib/lesson.py", False),
        ("app/authors.py", False),
        ("models/oracle.py", False),
        ("src/dataclass_utils.py", False),
        ("ui/Accessor.java", False),
        ("app/obsessions.rb", False),
        ("src/tokenizer.py", False),
        ("skills/reviewing-ai-authored-code/run.sh", False),
        ("hooks/queue-session-retro.sh", True),
        ("src/AuthService.ts", True),
        ("src/authservice.ts", True),
        ("src/auth_service.ts", True),
        ("src/OAuth2Client.kt", True),
        ("src/oauth2client.py", True),
        ("src/SSOLogin.java", True),
        ("app/LoginController.java", True),
        ("app/loginform.tsx", True),
        ("app/TokenStore.kt", True),
        ("src/sso.py", True),
        ("src/saml.py", True),
        ("src/cors.go", True),
        ("src/signing.py", True),
        ("app/checkout.rb", True),
        ("app/invoices.rb", True),
        ("src/html_escape.py", True),
    ],
)
def test_both_rankings_read_the_same_whole_security_words(path, security) -> None:
    """#1450: the risk score matched inside a word ("sso" in "processor"),
    and the audit's ranking lower-cased a camel-case name before it split
    it, so the login code of a TypeScript or Java repo ranked as filler."""
    from atlas_reviewer.repo_audit import file_risk

    risk = assess_risk([path], added=1)
    assert ("security-relevant" in risk.note) is security
    assert risk.level == (ELEVATED if security else NORMAL)
    assert (file_risk(path) >= 40) is security


# What the risk score matched, anywhere in the lower-cased path, before #1450.
_OLD_SECURITY = re.compile(
    r"(auth|login|session|password|passwd|credential|secret|token|crypt|"
    r"signing|permission|acl|rbac|oauth|jwt|sso|saml|csrf|cors|sanitiz|"
    r"escape|payment|billing|checkout|invoice|webhook)"
)


_FLAGGED = """
bcrypt.py scrypt.py webauthn.py unauthorized.py preauth.py authorise.py
reauthenticate.py authorisation/ auths.py authutils.py authtoken.py
apitoken.py jwtauth.py userlogin.py usersession.py signingkey.py
mycrypto.py escapes.py authority.py authorigin.py authorg.py
codesigning.py jobsession.rb secretarn.tf tokenissuer.go loginform.tsx
loginfooter.tsx pretokenauth.py azuresso.py googlessoclient.py
ssoprovider.py useraclservice.go networkacl.tf aclcheck.py myacls.py
JWTs.py ACLs.py SSOs.ts JWThelper.ts SAMLresponse.java CORSmiddleware.go
MyACLs.java CSRFtoken.ts WebAuthn.ts eventwebhooks.py prepayment.py
selfcheckout.js einvoice.py autobilling.py userpermissions.py
WebHook.java LogIn.java onLogIn.ts CheckOut.vue PassWord.cs webHooks.ts
rbacrules.yaml dbpassword.py chpasswd.c awscredentials.py unescape.c
htmlsanitizer.js processorauth.py authorauth.py
"""


@pytest.mark.parametrize("name", _FLAGGED.split())
def test_a_security_name_the_old_pattern_flagged_still_is(name) -> None:
    """Matching whole listed words dropped `webauthn.py` and `bcrypt.py`: a
    joined name that no list knows is flagged now, not missed (#1450)."""
    assert _OLD_SECURITY.search(name.lower()), "not a name the old pattern hit"
    assert is_security_path(f"src/{name}")


@pytest.mark.parametrize("shape", ["{}", "{}s", "my{}", "{}utils", "user{}service"])
def test_every_old_stem_counts_inside_a_joined_name(shape) -> None:
    stems = _OLD_SECURITY.pattern.strip("()").split("|")
    missed = [stem for stem in stems if not is_security_path(shape.format(stem))]
    assert missed == []


_ORDINARY_NAMES = """
preprocessor.py CompressorNode.ts lessons.py dissociate.py crossorigin.js
CrossOrigin.ts AccessObject.java ClassOptions.java blossom.py espresso.kt
coauthors.py authorship.py AuthorId.ts metaclass.py javaclient.py
datacluster.py JavaClass.java miracle.py detokenize.py tokenizers.rs
bloginfo.php loginfo.py logindex.go possessions.py assigning.py
logoutput.py dialogoutput.py catalogoutput.py DialogOutput.ts BlogIndex.ts
LogInfo.java blogIndex.ts CatalogOutlet.ts redesigning.py secretary.py landscape.py script.py corset.py
"""


@pytest.mark.parametrize("name", _ORDINARY_NAMES.split())
def test_an_ordinary_word_that_holds_a_stem_is_no_security_name(name) -> None:
    assert not is_security_path(f"src/{name}")


@pytest.mark.parametrize(
    ("text", "breaking"),
    [
        ("feat!: x", True),
        ("feat(api)!: x", True),
        ("Fix a thing\n\nrefactor(core)!: drop v1", True),
        ("BREAKING CHANGE: y", True),
        ("BREAKING-CHANGE: y", True),
        ("breaking: y", True),
        ("this has a breaking change in the API", True),
        ("Squash\n\n- fix: y\n- feat!: drop x", True),
        ("Squash\n\n  * feat(api)!: drop x", True),
        ("oh wow!: x", False),
        ("- oh wow!: x", False),
        ("feat(api): not groundbreaking changes", False),
    ],
)
def test_the_breaking_marker_is_read_in_every_form(text, breaking) -> None:
    risk = assess_risk(["src/a.py"], added=3, pr_text=text)
    assert (risk.level == ELEVATED) is breaking


def test_repo_risk_paths_raise() -> None:
    risk = assess_risk(["core/x.py"], added=3, sensitive_paths=["core/*"])
    assert risk.level == ELEVATED
    assert "review_risk_paths" in risk.note


def test_rename_counts_old_path() -> None:
    risk = assess_risk([("docs/a.md", "src/auth.py")], added=0)
    assert risk.level in (ELEVATED, CRITICAL)


def test_size_raises_score() -> None:
    assert assess_risk(["src/a.py"], added=2000).level in (ELEVATED, CRITICAL)
    assert (
        assess_risk(["src/a.py"], added=450).score
        > assess_risk(["src/a.py"], added=10).score
    )


def test_many_files_noted() -> None:
    risk = assess_risk([f"src/f{i}.py" for i in range(30)], added=10)
    assert "30 files" in risk.note


def test_security_stacking_goes_critical() -> None:
    risk = assess_risk(
        ["src/auth.py", "db/migrations/1.sql", "LICENSE"],
        added=900,
        risky_code=True,
        pr_text="security fix for CVE-2026-1",
    )
    assert risk.level == CRITICAL
    assert risk.score <= 100


def test_infra_and_dependency_are_normal() -> None:
    assert assess_risk([".github/workflows/ci.yml"], added=3).level == NORMAL
    dep = assess_risk(["package.json", "package-lock.json"], added=40)
    assert dep.intent == "dependency"
    assert dep.level == NORMAL


def test_pr_text_breaking_change_elevates() -> None:
    risk = assess_risk(["src/a.py"], added=3, pr_text="BREAKING CHANGE: x")
    assert risk.level == ELEVATED


def test_diff_line_counts_and_risky_code() -> None:
    diff = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1,2 @@\n"
        "-old\n+new\n+import subprocess; subprocess.run(x)\n"
    )
    assert diff_line_counts(diff) == (2, 1, True)
    risk = assess_risk_from_diff(diff, ["a.py"])
    assert risk is not None
    assert risk.level == ELEVATED


def test_from_diff_failure_is_none() -> None:
    assert assess_risk_from_diff("x", 5, pr_text="") is None  # type: ignore[arg-type]


def test_signal_and_assessment_validate() -> None:
    with pytest.raises(ValueError):
        RiskSignal("bad", ())
    with pytest.raises(ValueError):
        RiskAssessment(1, "bad", "docs", ())
    with pytest.raises(ValueError):
        RiskAssessment(101, TRIVIAL, "docs", ())


def test_org_ci_bypass_reading() -> None:
    assert org_ci_bypass({}) is None
    assert org_ci_bypass({"ATLAS_ORG_CI_BYPASS": "allow"}) == BYPASS_ALLOW
    assert org_ci_bypass({"ATLAS_ORG_CI_BYPASS": "NEVER"}) == BYPASS_NEVER
    assert org_ci_bypass({"ATLAS_ORG_CI_BYPASS": "maybe"}) == BYPASS_NEVER


def test_ci_bypass_off_by_default() -> None:
    trivial = assess_risk(["README.md"], added=1)
    assert ci_bypass_decision(trivial, None, None) is None
    assert ci_bypass_decision(trivial, BYPASS_NEVER, None) is None
    assert ci_bypass_decision(None, BYPASS_ALLOW, None) is None


def test_ci_bypass_org_never_overrides_repo_allow() -> None:
    trivial = assess_risk(["README.md"], added=1)
    decision = ci_bypass_decision(trivial, BYPASS_ALLOW, BYPASS_NEVER)
    assert decision is not None
    assert not decision.eligible


def test_ci_bypass_needs_trivial() -> None:
    risky = assess_risk(["src/auth.py"], added=1)
    decision = ci_bypass_decision(risky, BYPASS_ALLOW, None)
    assert decision is not None
    assert not decision.eligible
    trivial = assess_risk(["README.md"], added=1)
    ok = ci_bypass_decision(trivial, BYPASS_ALLOW, BYPASS_ALLOW)
    assert ok is not None and ok.eligible
    assert "recommendation" in ok.note


def test_repo_config_risk_lines() -> None:
    read = _risk("review_risk_paths: billing/*, auth/*\nreview_ci_bypass: allow\n")
    assert read == RiskRead(paths=("billing/*", "auth/*"), ci_bypass="allow")
    assert _risk("") == RiskRead()


def test_repo_config_risk_bad_lines_fail_safe() -> None:
    read = _risk("review_ci_bypass: yes\nreview_risk_paths: ,,\n")
    assert read.ci_bypass is None
    assert read.paths == ()
    assert "review_ci_bypass" in read.note and "review_risk_paths" in read.note
    twice = _risk("review_ci_bypass: allow\nreview_ci_bypass: allow\n")
    assert twice.ci_bypass is None and twice.note


def test_repo_config_default_has_risk() -> None:
    assert read_repo_config(b"").risk == RiskRead()


@pytest.mark.parametrize(
    "path",
    [
        "requirements.txt",
        "requirements-dev.txt",
        "REVIEW.md",
        ".code-quality-atlas/preferences.md",
        "skills/x/SKILL.md",
        "commands/atlas-review-pr.md",
        "AGENTS.md",
        "docs/build.sh",
        "docs/conf.py",
        "CMakeLists.txt",
    ],
)
def test_behavior_steering_files_are_never_trivial(path: str) -> None:
    risk = assess_risk([path], added=2)
    assert risk.level != TRIVIAL
    assert not risk.trivial_ok


def test_requirements_is_a_dependency_change() -> None:
    assert assess_risk(["requirements.txt"], added=1).intent == "dependency"


def test_diff_line_counts_count_body_lines_that_look_like_headers() -> None:
    diff = (
        "diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -1,2 +1,2 @@\n----\n++x\n"
    )
    assert diff_line_counts(diff) == (1, 1, False)


def test_eval_on_a_first_character_is_risky() -> None:
    diff = "diff --git a/t.py b/t.py\n--- a/t.py\n+++ b/t.py\n@@ -0,0 +1 @@\n+eval(x)\n"
    assert diff_line_counts(diff)[2] is True


def test_a_dependency_file_among_docs_is_not_trivial() -> None:
    risk = assess_risk(["tests/requirements.txt", "README.md"], added=2)
    assert risk.level != TRIVIAL


@pytest.mark.parametrize(
    "paths", [[("docs/old-review.md", "REVIEW.md")], [("docs/util.md", "src/util.py")]]
)
def test_rename_out_of_policy_or_source_is_not_trivial(paths: list) -> None:
    assert assess_risk(paths, added=0).level != TRIVIAL


def test_doc_to_doc_rename_stays_trivial() -> None:
    assert assess_risk([("docs/b.md", "docs/a.md")], added=0).level == TRIVIAL


def test_org_bypass_setting_reaches_the_review_child() -> None:
    from atlas_reviewer import service_run

    assert "ATLAS_ORG_CI_BYPASS" in service_run._CHILD_ALLOWED


def test_a_binary_change_is_not_trivial() -> None:
    diff = (
        "diff --git a/t/x.png b/t/x.png\nBinary files a/t/x.png and b/t/x.png differ\n"
    )
    risk = assess_risk_from_diff(diff, ["t/x.png"])
    assert risk is not None
    assert risk.level != TRIVIAL
    assert "could not be measured" in risk.note


def test_a_rename_counts_one_file_in_sensitivity_reasons() -> None:
    risk = assess_risk([("src/auth_new.py", "src/auth_old.py")], added=0)
    assert "1 changed file(s) touch security-relevant code" in risk.note


@pytest.mark.parametrize("call", ["eval (x)", "exec  (x)", "yaml.load (f)", "eval(x)"])
def test_risky_calls_match_with_or_without_a_space(call: str) -> None:
    diff = f"diff --git a/t.py b/t.py\n--- a/t.py\n+++ b/t.py\n@@ -0,0 +1 @@\n+{call}\n"
    assert diff_line_counts(diff)[2] is True
