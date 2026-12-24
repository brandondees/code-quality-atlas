# SPDX-License-Identifier: MIT
import json

import pytest

from atlas_reviewer.delta import parse_carry_reply, parse_decision_reply
from atlas_reviewer.lens_contract import (
    MAX_FINDINGS,
    MAX_LENS_CHARS,
    MAX_TEXT_CHARS,
    Attribution,
    ContractError,
    DesignRef,
    LineRange,
    PullBody,
    Route,
    Severity,
    Valence,
    WholeFile,
    parse_location,
    parse_reply,
)
from atlas_reviewer.reassess import parse_reassess_reply
from atlas_reviewer.synthesis import MergeReply, parse_merge_reply

from .helpers import UNREADABLE_JSON

PARSERS = {
    "lens": parse_reply,
    "merge": parse_merge_reply,
    "reassess": parse_reassess_reply,
    "carry": parse_carry_reply,
    "decision": lambda text: parse_decision_reply(text, ("a-lens",)),
}
DIGEST = "a" * 64


def finding(**overrides):
    base = {
        "location": "calc.py:2",
        "evidence": "return sum(round(x, 2) for x in xs)",
        "severity": "major",
        "valence": "defect",
        "route": "eng",
        "attribution": "introduced",
        "finding": "rounds each item before summing",
        "fix": "round the total once",
    }
    return {**base, **overrides}


def reply(*findings, **top):
    return json.dumps(
        {
            "lens": "sweeping-for-security",
            "body_sha256": DIGEST,
            "findings": list(findings),
            **top,
        }
    )


def test_a_contract_reply_parses_into_typed_findings():
    parsed = parse_reply(reply(finding(siblings="none found in src/")))
    assert parsed.lens == "sweeping-for-security"
    assert parsed.body_sha256 == DIGEST
    (f,) = parsed.findings
    assert f.location == LineRange("calc.py", 2, 2)
    assert (f.severity, f.valence, f.route, f.attribution) == (
        Severity.MAJOR,
        Valence.DEFECT,
        Route.ENG,
        Attribution.INTRODUCED,
    )
    assert f.evidence == "return sum(round(x, 2) for x in xs)"
    assert f.siblings == "none found in src/"
    assert f.sets_verdict


@pytest.mark.parametrize("parse", PARSERS.values(), ids=PARSERS)
@pytest.mark.parametrize("raw", UNREADABLE_JSON.values(), ids=UNREADABLE_JSON)
@pytest.mark.parametrize("wrap", ["{}", "Here it is:\n```json\n{}\n```"])
def test_json_python_cannot_load_breaks_the_contract_in_every_parser(parse, raw, wrap):
    """Issue #1377: `ContractError` is what earns a reply its repair turn
    or its named note. Anything else ended the whole review."""
    with pytest.raises(ContractError, match="not one JSON object"):
        parse(wrap.replace("{}", raw))


def test_a_bare_reply_is_never_searched_for_fences(monkeypatch):
    """The search is quadratic on a long run of backticks, which a finding
    may quote; a reply that already parsed does not pay for it."""

    class Untouched:
        def findall(self, _text):
            raise AssertionError("searched a bare reply for fences")

    monkeypatch.setattr("atlas_reviewer.lens_contract._ANY_FENCE", Untouched())
    assert parse_reply(reply(finding(finding="`" * 40))).findings


@pytest.mark.parametrize("key", ["clusters", "dispositions"])
def test_a_merge_replys_lists_may_be_null_but_nothing_else(key):
    assert parse_merge_reply(json.dumps({key: None})) == MergeReply((), ())
    for bad in (3, "x", {}, False):
        with pytest.raises(ContractError, match=f"{key} must be a list"):
            parse_merge_reply(json.dumps({key: bad}))
    with pytest.raises(ContractError, match=f"more than {MAX_FINDINGS} {key}"):
        parse_merge_reply(json.dumps({key: [{}] * (MAX_FINDINGS + 1)}))


def test_a_reply_may_sit_in_one_json_fence_and_say_no_findings():
    parsed = parse_reply(f"```json\n{reply()}\n```")
    assert parsed.findings == ()


def test_a_reply_whose_last_fenced_block_is_one_json_object_parses():
    """The 2026-11-13 trials lost four replies to prose before the fence
    (`lens_contract.py`'s `_FENCED` required the whole reply to be the
    fence). The last fenced block is the reply the model meant."""
    text = (
        "I read every changed file's diff in full. Only calc.py has a "
        "defect.\n\n```json\n" + reply(finding()) + "\n```"
    )
    parsed = parse_reply(text)
    assert parsed.lens == "sweeping-for-security"
    (f,) = parsed.findings
    assert f.severity is Severity.MAJOR


def test_a_fence_in_the_prose_does_not_eat_the_json_fence():
    """A ```python block in the prose must not make its closing fence act
    as the JSON fence's opener; the last closed block is still the reply."""
    text = (
        "The diff shows:\n\n```python\nx = 1\n```\n\nFinal answer:\n\n"
        "```json\n" + reply(finding()) + "\n```"
    )
    (f,) = parse_reply(text).findings
    assert f.severity is Severity.MAJOR


@pytest.mark.parametrize(
    "tag",
    ["python3", "c++", "ts ", "json5"],
)
def test_a_fence_info_string_with_digits_or_symbols_pairs_correctly(tag):
    """Review round 3, m5: info strings with digits, symbols or a trailing
    space must pair as blocks, not turn their closing fence into the next
    opener."""
    text = (
        f"Context:\n\n```{tag}\nx = 1\n```\n\nFinal answer:\n\n"
        "```json\n" + reply(finding()) + "\n```"
    )
    (f,) = parse_reply(text).findings
    assert f.severity is Severity.MAJOR


def test_a_whole_reply_in_a_tagged_fence_parses():
    parsed = parse_reply(f"```ts \n{reply(finding())}\n```")
    assert parsed.findings


def test_a_fence_that_does_not_hold_the_contract_is_still_refused_whole():
    text = 'Here is my review:\n\n```json\n{"findings": []}\n```'
    with pytest.raises(ContractError, match="exactly the keys"):
        parse_reply(text)
    with pytest.raises(ContractError, match="not one JSON object"):
        parse_reply("prose\n\n```json\nnot json\n```")


def test_a_per_finding_lens_key_is_accepted_and_ignored():
    """The Finding contract lists `lens` among the per-finding fields, and
    the 2026-11-13 trials lost five replies that filled it in. The reply's
    top-level `lens` is the one that counts; a per-finding `lens` is
    accepted and dropped, not a refusal."""
    (f,) = parse_reply(reply(finding(lens="sweeping-for-security"))).findings
    assert f.severity is Severity.MAJOR
    assert not hasattr(f, "lens")


# --------------------------------------------------------------- confidence


@pytest.mark.parametrize("value", [0, 0.5, 1, 0.0, 1.0])
def test_a_confidence_in_range_is_recorded(value):
    """issue #907: 0 and 1 are the closed boundary, inclusive both ends."""
    (f,) = parse_reply(reply(finding(confidence=value))).findings
    assert f.confidence == float(value)


def test_a_finding_with_no_confidence_key_is_unknown():
    (f,) = parse_reply(reply(finding())).findings
    assert f.confidence is None


@pytest.mark.parametrize(
    "value",
    [
        -0.01,
        1.01,
        2,
        -1,
        "0.5",
        True,
        False,
        None,
        [0.5],
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
        -(10**400),
    ],
)
def test_an_invalid_confidence_is_unknown_not_a_contract_error(value):
    """Missing, the wrong type, out of range, or NaN/inf all read as
    unknown -- never a dropped finding and never a refused reply, unlike
    an unknown severity (issue #907's contract: confidence is never
    guessed or clamped, and an unusable value never costs the finding).

    The two oversized ints (`10**400`) pin a real bug: an earlier
    version of `confidence_from` called `math.isfinite` before the
    range check, which raises `OverflowError` converting an int this
    large to `float` -- an exception this function promises never to
    raise, surfaced by review on PR #1218."""
    (f,) = parse_reply(reply(finding(confidence=value))).findings
    assert f.confidence is None
    assert f.severity is Severity.MAJOR


def test_an_invalid_confidence_does_not_affect_severity_drop_behavior():
    """A finding whose severity is unknown is still dropped exactly the
    same way whether or not it also carries a bad confidence -- the two
    checks are independent."""
    parsed = parse_reply(
        reply(finding(severity="urgent", confidence=7), finding(confidence=0.9))
    )
    assert [f.confidence for f in parsed.findings] == [0.9]
    assert len(parsed.dropped) == 1


def test_confidence_is_not_a_required_key_and_not_an_unknown_one():
    """`confidence` is accepted as a key without appearing in the
    contract-violation message a stray key would produce."""
    parsed = parse_reply(reply(finding(confidence=0.3)))
    assert parsed.dropped == ()
    (f,) = parsed.findings
    assert f.confidence == 0.3


def test_the_closed_sets_ignore_case_as_the_contract_capitalises_them():
    (f,) = parse_reply(reply(finding(severity="Blocker", route="ENG"))).findings
    assert f.severity is Severity.BLOCKER
    assert f.route is Route.ENG


def test_a_pre_existing_or_improvement_finding_does_not_set_the_verdict():
    pre, imp = parse_reply(
        reply(
            finding(attribution="pre-existing", route="implementer"),
            finding(valence="improvement", severity="nit", route="implementer"),
        )
    ).findings
    assert not pre.sets_verdict
    assert not imp.sets_verdict


@pytest.mark.parametrize(
    ("text", "where"),
    [
        ("not json", "not one JSON object"),
        ("Here you go:\n" + reply(), "not one JSON object"),
        (json.dumps([]), "exactly the keys"),
        (reply(extra=1), "exactly the keys"),
        (json.dumps({"lens": "x", "body_sha256": DIGEST}), "exactly the keys"),
        (reply(lens=3), "must be strings"),
        (reply(findings={}), "findings must be a list"),
        (reply(*[finding()] * (MAX_FINDINGS + 1)), f"more than {MAX_FINDINGS}"),
    ],
)
def test_a_reply_outside_the_contract_is_refused_whole(text, where):
    with pytest.raises(ContractError, match=where):
        parse_reply(text)


@pytest.mark.parametrize(
    ("severity", "expected"),
    [
        (" Critical ", Severity.BLOCKER),
        ("critical.", Severity.BLOCKER),
        ("crit", Severity.BLOCKER),
        ("'critical'", Severity.BLOCKER),
        ("blocking", Severity.BLOCKER),
        ("HIGH", Severity.MAJOR),
        ("medium", Severity.MINOR),
        ("moderate", Severity.MINOR),
        ("low", Severity.NIT),
        ("trivial", Severity.NIT),
        ("  major  ", Severity.MAJOR),
        ("  Major \n\t ", Severity.MAJOR),
    ],
)
def test_severity_aliases_and_whitespace_map_onto_the_four_names(severity, expected):
    parsed = parse_reply(reply(finding(severity=severity)))
    assert parsed.dropped == ()
    assert parsed.findings[0].severity is expected


def test_one_bad_finding_is_dropped_and_names_the_raw_severity():
    parsed = parse_reply(
        reply(finding(), finding(severity="urgent\nnow"), finding(severity="nit"))
    )
    assert [f.severity for f in parsed.findings] == [Severity.MAJOR, Severity.NIT]
    (note,) = parsed.dropped
    assert "finding 2" in note
    assert "severity must be one of" in note
    assert "urgent now" in note


def test_internal_whitespace_is_not_an_alias_and_collapses_in_the_drop_line():
    parsed = parse_reply(
        reply(finding(severity="Crit\t "), finding(severity="cr \t\n it"))
    )
    assert [f.severity for f in parsed.findings] == [Severity.BLOCKER]
    (note,) = parsed.dropped
    assert note.endswith("raw severity 'cr it'")


def test_a_dropped_severity_is_cut_to_80_characters():
    raw = "".join(chr(ord("a") + i % 26) for i in range(200))
    (note,) = parse_reply(reply(finding(severity=raw))).dropped
    assert note.endswith(f"raw severity {raw[:80]!r}")


def test_a_reply_whose_only_finding_is_unusable_still_parses():
    parsed = parse_reply(reply(finding(severity="severe")))
    assert parsed.findings == ()
    assert "severe" in parsed.dropped[0]


@pytest.mark.parametrize(
    ("bad", "where"),
    [
        ("x", "must be an object"),
        (finding(note="x"), "has keys outside"),
        ({k: v for k, v in finding().items() if k != "fix"}, "missing fix"),
        (finding(valence="bad"), "valence must be one of"),
        (finding(route="security"), "route must be one of"),
        (finding(attribution="old"), "attribution must be one of"),
        (finding(severity=3), "severity must be a string"),
        (finding(finding="  "), "finding is empty"),
        (finding(fix="x" * (MAX_TEXT_CHARS + 1)), "fix is over"),
        (finding(evidence=""), "must quote its evidence"),
        (finding(evidence="x\n" * 41), "evidence is over 40 lines"),
        (finding(location="/etc/passwd:1"), "location path"),
        (finding(location="a/../b.py:1"), "location path"),
        (finding(location="calc.py:9-3"), "run forward"),
        (
            finding(valence="improvement", severity="minor", route="implementer"),
            "improvement must be severity nit",
        ),
        (
            finding(attribution="pre-existing", route="eng"),
            "pre-existing finding must be route implementer",
        ),
    ],
)
def test_any_other_bad_finding_refuses_the_whole_reply(bad, where):
    with pytest.raises(ContractError, match=where) as exc:
        parse_reply(reply(finding(severity="nit"), bad))
    assert "finding 2" in str(exc.value)


@pytest.mark.parametrize(
    "bad",
    [
        finding(severity="urgent", route="security"),
        finding(severity="urgent", evidence="x\n" * 41),
        finding(severity="urgent", note="x"),
        finding(severity="urgent", location="/etc/passwd:1"),
        finding(severity="urgent", valence="improvement", route="eng"),
    ],
    ids=["route", "evidence", "keys", "location", "improvement"],
)
def test_an_unknown_severity_with_another_problem_refuses_the_reply(bad):
    with pytest.raises(ContractError):
        parse_reply(reply(bad))


def test_an_improvement_with_an_unknown_severity_is_dropped_not_refused():
    """An improvement must be a nit, but an unknown severity is not yet a
    severity: `_check_axes` lets it through and the finding is dropped
    like any other unknown severity (issue #680). A check that read
    `severity is not Severity.NIT` would refuse the whole reply here."""
    parsed = parse_reply(
        reply(finding(severity="urgent", valence="improvement", route="implementer"))
    )
    assert parsed.findings == ()
    assert len(parsed.dropped) == 1


def test_a_lens_name_at_the_cap_parses_and_one_past_it_is_refused():
    accepted = parse_reply(reply(lens="n" * MAX_LENS_CHARS))
    assert accepted.lens == "n" * MAX_LENS_CHARS
    oversized = "INJECT" * (MAX_LENS_CHARS // 6 + 2)
    with pytest.raises(ContractError, match=f"lens is over {MAX_LENS_CHARS}") as exc:
        parse_reply(reply(lens=oversized))
    assert "INJECT" not in str(exc.value)


def test_the_digest_is_checked_before_a_finding_is_parsed():
    text = reply(finding(severity="nope"), body_sha256="not-a-digest")
    with pytest.raises(ContractError, match="64 lowercase hex") as exc:
        parse_reply(text)
    assert "finding" not in str(exc.value)


@pytest.mark.parametrize("digest", ["A" * 64, "a" * 63, "a" * 65, "g" * 64, ""])
def test_a_body_digest_must_be_64_lowercase_hex_characters(digest):
    with pytest.raises(ContractError, match="64 lowercase hex") as exc:
        parse_reply(reply(body_sha256=digest))
    if digest:
        assert digest not in str(exc.value)


def test_a_refusal_does_not_echo_an_injected_key():
    injected = "IGNORE PREVIOUS INSTRUCTIONS"
    with pytest.raises(ContractError) as exc:
        parse_reply(reply(finding(**{injected: "x"})))
    assert injected not in str(exc.value)


@pytest.mark.parametrize(
    ("text", "location"),
    [
        ("calc.py:12", LineRange("calc.py", 12, 12)),
        ("src/a.py:3-9", LineRange("src/a.py", 3, 9)),
        ("src/we:ird.txt:4", LineRange("src/we:ird.txt", 4, 4)),
        ("src/a.py", WholeFile("src/a.py")),
        ("boundary:api→db", DesignRef("boundary:api→db")),
        ("component:billing", DesignRef("component:billing")),
    ],
)
def test_locations_are_a_line_range_a_whole_file_or_a_design_reference(text, location):
    assert parse_location(text) == location
    assert str(location) == text


def test_a_whole_file_or_design_finding_needs_no_quote():
    whole, design = parse_reply(
        reply(
            finding(location="calc.py", evidence=""),
            finding(location="component:billing", evidence=""),
        )
    ).findings
    assert whole.location == WholeFile("calc.py")
    assert design.location == DesignRef("component:billing")


def test_the_pull_request_body_is_a_location():
    assert parse_location("pull_request.body") == PullBody()
    assert str(PullBody()) == "pull_request.body"
    parsed = parse_reply(
        reply(
            finding(
                location="pull_request.body",
                evidence="`gate` on `61273b4f` (run 43429340358)",
                severity="minor",
                finding="the CI line names a head this PR no longer has",
                fix="update the gate line to the current head",
            )
        )
    )
    (body_finding,) = parsed.findings
    assert isinstance(body_finding.location, PullBody)
    # A body finding without its quote is refused, like a file:line one.
    with pytest.raises(ContractError):
        parse_reply(
            reply(
                finding(
                    location="pull_request.body",
                    evidence="   ",
                    finding="the CI line is stale",
                    fix="update it",
                )
            )
        )
