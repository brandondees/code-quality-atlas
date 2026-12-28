# SPDX-License-Identifier: MIT
# tests/test_manifest.py
import re
from pathlib import Path

import pytest

from tooling.manifest import (
    Entrypoint,
    Manifest,
    Mode,
    Skill,
    Source,
    ValidationError,
    _check_comment_truncation,
    load_manifest,
    validate,
)

ROOT = Path(__file__).resolve().parent.parent
# CWD-anchored, not a bare relative path (#409): a bare "tests/fixtures/..."
# broke every one of this line's many literal uses below when pytest ran
# from outside the repo root.
_BUILT_FROM_LINE = (
    f"      - {{ category: 2, source: "
    f"{ROOT / 'tests' / 'fixtures' / 'research_sample.md'}#2 }}\n"
)


def test_comment_truncation_caught_in_note_value():
    bad = (
        "router:\n"
        "  routes:\n"
        "    - when: Foo\n"
        "      run: [a]\n"
        "      note: design-time stuff,\n"
        "            RTO/RPO; pairs with #16 for the runtime side\n"
    )
    with pytest.raises(ValidationError, match="truncates the value"):
        _check_comment_truncation(bad, "x.yaml")


def test_comment_truncation_caught_on_key_line_value():
    bad = "synthesizer:\n  tensions:\n    - about: weigh against #14 owner\n"
    with pytest.raises(ValidationError, match="truncates the value"):
        _check_comment_truncation(bad, "x.yaml")


def test_comment_truncation_allows_quoted_and_blockscalar_and_real_comments():
    ok = (
        "skills:\n"
        "  - picker: >\n"
        "      A line that mentions #16 inside a block scalar is fine.\n"
        "    cross_ref: [4]    # primary owner: something  -- a real comment\n"
        "router:\n"
        "  routes:\n"
        '    - note: "RTO/RPO; pairs with #16 for the runtime side"\n'
        "      when: A change with no hash\n"
    )
    _check_comment_truncation(ok, "x.yaml")  # no raise


def test_real_manifest_passes_comment_truncation_guard():
    # the shipped manifest must stay clean (and load_manifest enforces the guard)
    load_manifest(str(ROOT / "skills" / "manifest.yaml"))


def test_real_manifest_has_cross_quality_tensions():
    # G31: the tensions table must cover pairs where neither side is restraint,
    # so cross-quality collisions get a default instead of falling back to the
    # generic "safer and simpler".
    m = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    cross_quality = [
        t for t in m.synthesizer.tensions if "checking-restraint" not in t.between
    ]
    # enforce pair-level coverage, not loose substrings: the three G31 pairs
    # whose lenses exist today must all be present.
    pairs = {tuple(sorted(t.between)) for t in cross_quality}
    assert len(cross_quality) >= 3
    assert (
        tuple(
            sorted(
                [
                    "reviewing-performance-and-efficiency",
                    "reviewing-accessibility-and-i18n",
                ]
            )
        )
        in pairs
    )
    assert (
        tuple(
            sorted(
                [
                    "reviewing-observability-and-operability",
                    "auditing-compliance-and-provenance",
                ]
            )
        )
        in pairs
    )
    assert (
        tuple(
            sorted(
                ["checking-idioms-and-consistency", "finding-maintainability-hotspots"]
            )
        )
        in pairs
    )
    validate(m, docs_root=str(ROOT))  # the new tensions reference real, distinct lenses


def test_load_manifest_parses_skill_and_sources():
    m = load_manifest(str(ROOT / "tests" / "fixtures" / "manifest_sample.yaml"))
    assert isinstance(m, Manifest)
    assert m.taxonomy_version == "v0.2"
    assert len(m.skills) == 1
    skill = m.skills[0]
    assert isinstance(skill, Skill)
    assert skill.name == "hunting-silent-failures"
    assert skill.shape == "diff"
    assert skill.wave == 1
    assert [s.section for s in skill.built_from] == [2, 4]
    assert skill.built_from[0].path == "tests/fixtures/research_sample.md"


def test_source_parses_path_and_section():
    s = Source(category=2, source="docs/research/cluster-1-correctness.md#2")
    assert s.path == "docs/research/cluster-1-correctness.md"
    assert s.section == 2


def test_source_without_fragment_raises_clear_error():
    with pytest.raises(ValueError, match="<path>#<section>"):
        Source(category=2, source="docs/research/cluster-1-correctness.md")


def test_source_with_nonnumeric_fragment_raises_clear_error():
    with pytest.raises(ValueError, match="non-negative integer"):
        Source(category=2, source="docs/research/cluster-1-correctness.md#two")


def test_source_rejects_bool_category():
    # bool is a subtype of int in Python (True == 1), so an unguarded category
    # would let `category: true` silently pass the `!=` comparison against a
    # real section 1 instead of raising -- the same class of gotcha already
    # guarded against for Skill.wave/.eval_min.
    with pytest.raises(ValueError, match="category must be an integer, got bool"):
        Source(category=True, source="docs/research/cluster-1-correctness.md#1")


def _write_manifest(tmp_path, text):
    p = tmp_path / "manifest.yaml"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_load_manifest_rejects_empty_file(tmp_path):
    path = _write_manifest(tmp_path, "")
    with pytest.raises(ValidationError, match="expected a YAML mapping"):
        load_manifest(path)


def test_load_manifest_rejects_list_root(tmp_path):
    path = _write_manifest(tmp_path, "- a\n- b\n")
    with pytest.raises(ValidationError, match="expected a YAML mapping"):
        load_manifest(path)


def test_load_manifest_rejects_missing_skills_key(tmp_path):
    path = _write_manifest(tmp_path, "taxonomy_version: v0.2\n")
    with pytest.raises(ValidationError, match="missing required key 'skills'"):
        load_manifest(path)


def test_load_manifest_wraps_malformed_yaml_as_validation_error(tmp_path):
    # Regression: syntactically-invalid YAML must raise ValidationError (like
    # every other malformed-input case in this function), not let a raw
    # yaml.YAMLError escape to a caller that only catches ValidationError
    # (found by the atlas's own review of PR #159, reproduced against
    # `tooling.cli eval --manifest <malformed>.yaml` crashing uncaught).
    path = _write_manifest(
        tmp_path, 'taxonomy_version: v0.2\nskills: [ { name: "oops"\n'
    )
    with pytest.raises(ValidationError, match="invalid YAML"):
        load_manifest(path)


def test_load_manifest_rejects_non_utf8_bytes(tmp_path):
    # Regression (PR #412 review, CodeRabbit): a manifest file with invalid
    # UTF-8 bytes must raise ValidationError, like every other malformed-
    # input case here — not let a raw UnicodeDecodeError escape `open(...).
    # read()` to a caller that only catches (OSError, ValidationError), as
    # `tooling.cli generate` does.
    path = tmp_path / "bad.yaml"
    path.write_bytes(b"taxonomy_version: v0.2\nskills: []\n\xff\xfe not valid utf-8\n")
    with pytest.raises(ValidationError, match="not valid UTF-8"):
        load_manifest(str(path))


def test_load_manifest_rejects_missing_taxonomy_version(tmp_path):
    path = _write_manifest(tmp_path, "skills: []\n")
    with pytest.raises(
        ValidationError, match="missing required key 'taxonomy_version'"
    ):
        load_manifest(path)


def test_load_manifest_rejects_non_string_taxonomy_version(tmp_path):
    # Regression: a YAML author dropping the conventional "v" prefix
    # (`taxonomy_version: 0.15` instead of `v0.15`) parses as a float, not a
    # string -- the same malformed-manifest-field shape every other
    # identifying field here already guards against, this one was simply
    # unswept.
    path = _write_manifest(tmp_path, "taxonomy_version: 0.15\nskills: []\n")
    with pytest.raises(
        ValidationError, match="'taxonomy_version' must be a non-empty string"
    ):
        load_manifest(path)


def test_load_manifest_rejects_null_taxonomy_version(tmp_path):
    path = _write_manifest(tmp_path, "taxonomy_version:\nskills: []\n")
    with pytest.raises(
        ValidationError, match="'taxonomy_version' must be a non-empty string"
    ):
        load_manifest(path)


def test_load_manifest_rejects_non_list_skills(tmp_path):
    path = _write_manifest(tmp_path, "taxonomy_version: v0.2\nskills: not-a-list\n")
    with pytest.raises(ValidationError, match="'skills' must be a list"):
        load_manifest(path)


def test_load_manifest_wraps_malformed_source(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n"
        "      - category: 2\n"
        "        source: docs/research/cluster-1-correctness.md\n",
    )  # no #section
    with pytest.raises(ValidationError, match="skill #0"):
        load_manifest(path)


def test_load_manifest_rejects_non_mapping_built_from_entry(tmp_path):
    """A built_from entry that isn't a mapping (e.g. a bare string) must raise
    a clear ValidationError, not a bare TypeError from `b["category"]`
    ("string indices must be integers") -- the same malformed-input shape
    drift.py's check_drift was hardened against for its own built_from parse
    (issue #555), just one layer earlier, at manifest-load time."""
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n"
        "      - just a string\n",
    )
    with pytest.raises(ValidationError, match="skill #0.*mapping"):
        load_manifest(path)


def test_load_manifest_rejects_non_string_built_from_source(tmp_path):
    """A built_from entry whose `source` is a non-string (e.g. `source: 5`)
    must raise a clear ValidationError, not a bare TypeError from
    Source.__post_init__'s `"#" not in self.source` ("argument of type 'int'
    is not iterable")."""
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n"
        "      - category: 2\n"
        "        source: 5\n",
    )
    with pytest.raises(ValidationError, match="skill #0.*source.*string"):
        load_manifest(path)


def _skill(**kw):
    base = {
        "name": "hunting-silent-failures",
        "description": "x",
        "shape": "diff",
        "wave": 1,
        # CWD-anchored, not a bare relative path (#409): validate() resolves
        # this against its own docs_root default (".") when a call site
        # doesn't override it, so a bare "tests/fixtures/..." here broke
        # every such call when pytest ran from outside the repo root.
        "built_from": [
            Source(2, f"{ROOT / 'tests' / 'fixtures' / 'research_sample.md'}#2")
        ],
    }
    base.update(kw)
    return Skill(**base)


def test_validate_accepts_good_manifest():
    validate(Manifest("v0.2", [_skill()]))  # no raise


def test_validate_rejects_reserved_word_in_name():
    with pytest.raises(ValidationError, match="reserved"):
        validate(Manifest("v0.2", [_skill(name="claude-helper")]))


def test_validate_rejects_bad_name_chars():
    with pytest.raises(ValidationError, match="name"):
        validate(Manifest("v0.2", [_skill(name="Hunting_Failures")]))


def test_validate_rejects_duplicate_names():
    with pytest.raises(ValidationError, match="duplicate"):
        validate(Manifest("v0.2", [_skill(), _skill()]))


def test_skill_defaults_to_preference_tier():
    assert _skill().tier == "preference"


def test_validate_accepts_floor_tier():
    validate(Manifest("v0.2", [_skill(tier="floor")]))  # no raise


def test_validate_rejects_bad_tier():
    with pytest.raises(ValidationError, match=r"tier must be floor\|preference"):
        validate(Manifest("v0.2", [_skill(tier="bogus")]))


def test_load_manifest_parses_tier(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    tier: floor\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].tier == "floor"


def test_load_manifest_defaults_tier_when_absent():
    m = load_manifest(str(ROOT / "tests" / "fixtures" / "manifest_sample.yaml"))
    assert m.skills[0].tier == "preference"


def test_skill_defaults_to_no_eval_min():
    assert _skill().eval_min is None


def test_validate_accepts_raised_eval_min():
    validate(Manifest("v0.2", [_skill(eval_min=20)]))  # no raise


def test_validate_rejects_eval_min_below_d8_baseline():
    with pytest.raises(ValidationError, match="eval_min must be >=3"):
        validate(Manifest("v0.2", [_skill(eval_min=2)]))


def test_load_manifest_parses_eval_min(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    eval_min: 27\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].eval_min == 27


def test_load_manifest_defaults_eval_min_to_none_when_absent():
    m = load_manifest(str(ROOT / "tests" / "fixtures" / "manifest_sample.yaml"))
    assert m.skills[0].eval_min is None


def test_load_manifest_treats_bare_cross_ref_as_empty_list(tmp_path):
    # #140: a bare "cross_ref:" (no value) parses as YAML null, not [] --
    # dict.get(key, []) only substitutes the default when the key is
    # *absent*, so a present-but-null key used to crash validate()'s
    # `for c in s.cross_ref:` with a bare TypeError.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    cross_ref:\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].cross_ref == []
    validate(m)  # no raise


def test_load_manifest_treats_bare_artifacts_as_empty_list(tmp_path):
    # #140: same YAML-null-vs-absent-key gap for "artifacts:" on a
    # diff-shaped skill, where it used to crash inside load_manifest's own
    # list comprehension before validate() was even reached.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    artifacts:\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].artifacts == []
    validate(m)  # no raise


def test_load_manifest_rejects_non_list_cross_ref(tmp_path):
    # Review follow-up on #140/#142: `or []` would have silently normalized
    # any falsy value (not just null) into an empty list, hiding a malformed
    # manifest instead of raising. `cross_ref: false` must still error.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    cross_ref: false\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    with pytest.raises(ValidationError, match="'cross_ref' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_non_list_artifacts(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        '    artifacts: ""\n'
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    with pytest.raises(ValidationError, match="'artifacts' must be a list"):
        load_manifest(path)


_BASE_SKILL_YAML = (
    "skills:\n"
    "  - name: hunting-silent-failures\n"
    "    description: x\n"
    "    shape: diff\n"
    "    wave: 1\n"
    "    built_from:\n" + _BUILT_FROM_LINE
)


def test_load_manifest_rejects_a_scalar_eval_min(tmp_path):
    # #381: eval_min: "5" used to reach _validate_skills' `eval_min < 3`
    # comparison unchecked and raise a bare TypeError (str < int).
    path = _write_manifest(
        tmp_path,
        f'taxonomy_version: v0.2\n{_BASE_SKILL_YAML}    eval_min: "5"\n',
    )
    with pytest.raises(ValidationError, match="'eval_min' must be an integer"):
        load_manifest(path)


def test_load_manifest_rejects_a_non_int_wave(tmp_path):
    # #381: wave was unchecked entirely; a mapping value passed straight
    # through to the Skill dataclass with no error at all.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: { a: 1 }\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    with pytest.raises(ValidationError, match="'wave' must be an integer"):
        load_manifest(path)


def test_load_manifest_defaults_wave_to_zero_when_absent(tmp_path):
    # #381: wave is read by nothing downstream, so requiring it at all was
    # pure authoring overhead — it's optional now, defaulting to 0.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].wave == 0


def test_load_manifest_rejects_a_non_bool_design(tmp_path):
    # design was read with a bare `s.get("design", False)` and no type check
    # at all -- a quoted `design: "false"` is a truthy Python string and would
    # silently flip the flag to True instead of raising, the opposite of what
    # the author wrote (unquoted `design: false` already parses as the real
    # YAML/Python bool and is unaffected).
    path = _write_manifest(
        tmp_path,
        f'taxonomy_version: v0.2\n{_BASE_SKILL_YAML}    design: "false"\n',
    )
    with pytest.raises(ValidationError, match="'design' must be a boolean"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_severity_order(tmp_path):
    # #381: a scalar severity_order (e.g. "Blocker") is itself a string of
    # length 7 with 7 distinct characters, so it silently satisfied
    # _validate_synthesizer's own length/duplicate checks and rendered
    # letter-by-letter into the generated synthesizer SKILL.md.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description: merge\n"
        "  severity_order: Blocker\n"
        "  tensions: []\n",
    )
    with pytest.raises(ValidationError, match="'severity_order' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_tension_between(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description: merge\n"
        "  severity_order: [Blocker, Nit]\n"
        "  tensions:\n"
        "    - between: hunting-silent-failures\n"
        "      about: x\n"
        "      resolve: y\n",
    )
    with pytest.raises(ValidationError, match="'between' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_route_run(tmp_path):
    # #381: Route.run was taken unchecked; a scalar string is truthy (so it
    # passed the "needs when and run" check) and then iterated character by
    # character against the known-skill-names set.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: route\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: hunting-silent-failures\n",
    )
    with pytest.raises(ValidationError, match="'run' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_non_list_router_routes(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: route\n"
        '  routes: "not a list"\n',
    )
    with pytest.raises(ValidationError, match="'routes' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_non_string_mode_name(tmp_path):
    # #381: Mode.name/floor bypassed _prose entirely; a non-string name
    # died as a raw TypeError inside _validate_modes' re.match call.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "modes:\n"
        "  - name: 3\n"
        "    breadth: x\n"
        "    floor: escalating\n"
        "    triggers: [a]\n",
    )
    with pytest.raises(ValidationError, match="'name' must be a string"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_mode_triggers(tmp_path):
    # #381: `triggers: quick` reached `list(raw_mode.get("triggers") or [])`
    # unchecked, and `list("quick")` silently split it into five one-letter
    # "triggers" instead of raising.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "modes:\n"
        "  - name: triage\n"
        "    breadth: x\n"
        "    floor: escalating\n"
        "    triggers: quick\n",
    )
    with pytest.raises(ValidationError, match="'triggers' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_prepass_discover(tmp_path):
    # #381: prepass's four list fields (discover/families/dispositions/rules)
    # were taken via `(p.get(x) or [])`, which passes a truthy non-list
    # (`discover: 5`) straight into a list comprehension that iterates it
    # character-by-character or index-by-index instead of raising — and
    # silently drops a falsy-but-present non-list (`discover: {}`) to []
    # instead of flagging it as malformed.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "prepass:\n"
        "  name: grounding-review-in-tool-output\n"
        "  description: ground findings in tool output\n"
        "  discover: 5\n",
    )
    with pytest.raises(ValidationError, match="'discover' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_prepass_families(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "prepass:\n"
        "  name: grounding-review-in-tool-output\n"
        "  description: ground findings in tool output\n"
        "  families: lint\n",
    )
    with pytest.raises(ValidationError, match="'families' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_falsy_non_list_prepass_dispositions(tmp_path):
    # A falsy-but-present non-list (an empty mapping) must still be flagged,
    # not silently normalized to [] the way `x.get(key) or []` would.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "prepass:\n"
        "  name: grounding-review-in-tool-output\n"
        "  description: ground findings in tool output\n"
        "  dispositions: {}\n",
    )
    with pytest.raises(ValidationError, match="'dispositions' must be a list"):
        load_manifest(path)


def test_load_manifest_rejects_a_scalar_prepass_rules(tmp_path):
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        f"{_BASE_SKILL_YAML}"
        "prepass:\n"
        "  name: grounding-review-in-tool-output\n"
        "  description: ground findings in tool output\n"
        "  rules: 0\n",
    )
    with pytest.raises(ValidationError, match="'rules' must be a list"):
        load_manifest(path)


def test_skill_construction_rejects_design_on_a_non_diff_shape():
    # #381: Skill(shape="repo", design=True) was constructible directly —
    # this invariant was enforced only by validate(), so a Skill built
    # outside the loader (a test fixture, a future call site) and never
    # validated could carry it silently.
    with pytest.raises(ValidationError, match="design applies only to diff-shaped"):
        Skill(
            name="x",
            description="d",
            shape="repo",
            built_from=[Source(1, "a#1")],
            design=True,
        )


def test_skill_construction_rejects_empty_artifacts_on_artifact_shape():
    with pytest.raises(ValidationError, match="non-empty `artifacts`"):
        Skill(
            name="x",
            description="d",
            shape="artifact",
            built_from=[Source(1, "a#1")],
            artifacts=[],
        )


def test_load_manifest_treats_bare_picker_as_empty_string(tmp_path):
    # Review follow-up on #142: picker=s.get("picker", "").strip() has the
    # same bare-null gap cross_ref/artifacts had -- .get(key, "") only
    # substitutes "" when the key is *absent*, not present-but-null, so a
    # bare "picker:" used to crash with AttributeError: 'NoneType' object
    # has no attribute 'strip'.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker:\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].picker == ""


def test_load_manifest_rejects_a_non_string_picker(tmp_path):
    # #347 weekly-audit follow-up: picker used to be `(s.get("picker") or
    # "").strip()`, which only guarded against null -- a non-string,
    # non-null value (e.g. a bare YAML number) is truthy, survives the
    # `or ""`, and crashes with AttributeError: 'int' object has no
    # attribute 'strip' instead of a ValidationError naming the field. Now
    # routed through the same _prose() type check every other prose field
    # gets, so this is a malformed-manifest error, not a crash.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: 42\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    with pytest.raises(ValidationError, match="'picker' must be a string, got int"):
        load_manifest(path)


def test_load_manifest_treats_bare_description_as_empty_string(tmp_path):
    # Same crash class, one field over: description is required (KeyError
    # caught if the key is absent), but a *present* bare "description:"
    # null slipped past that guard the same way picker's did.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description:\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].description == ""


def test_load_manifest_treats_bare_skill_name_as_empty_string(tmp_path):
    # #268: a present-but-null "name:" on a skill slips past the KeyError
    # guard and used to crash _NAME_RE.match(None) in _validate_skills with
    # a raw TypeError instead of the intended ValidationError.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name:\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].name == ""
    with pytest.raises(ValidationError, match="invalid name"):
        validate(m)


def test_load_manifest_does_not_strip_a_padded_skill_name_before_validation(tmp_path):
    # Round-2 review on #349: _prose()'s default strip=True would trim
    # ' valid-name ' to 'valid-name', silently passing it past _NAME_RE
    # where the original `s["name"] or ""` (no .strip()) preserved the
    # padding and correctly failed validation. name/slug are opted out via
    # strip=False specifically so this stays caught.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        '  - name: " valid-name "\n'
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE,
    )
    m = load_manifest(path)
    assert m.skills[0].name == " valid-name "
    with pytest.raises(ValidationError, match="invalid name"):
        validate(m)


def test_validate_rejects_unresolvable_source():
    bad = _skill(
        built_from=[
            Source(99, f"{ROOT / 'tests' / 'fixtures' / 'research_sample.md'}#99")
        ]
    )
    with pytest.raises(ValidationError, match="section #99"):
        validate(Manifest("v0.2", [bad]))


def test_validate_rejects_missing_source_file():
    """A built_from pointing at a non-existent file must raise ValidationError
    (with skill + path context), not a bare FileNotFoundError/OSError."""
    bad = _skill(built_from=[Source(2, "tests/fixtures/does_not_exist.md#2")])
    with pytest.raises(ValidationError, match="cannot read source file"):
        validate(Manifest("v0.2", [bad]))


def test_validate_rejects_invalid_utf8_source(tmp_path):
    """A source file with invalid UTF-8 must raise ValidationError (with context),
    not a leaked UnicodeDecodeError."""
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe not valid utf-8 \x80\x81")
    bad = _skill(built_from=[Source(2, "bad.md#2")])
    with pytest.raises(ValidationError, match="cannot read source file"):
        validate(Manifest("v0.2", [bad]), docs_root=str(tmp_path))


def test_g1_double_primary_rejected(tmp_path):
    doc = tmp_path / "r.md"
    doc.write_text(
        "## #2 Errors\n\n### Reviewable heuristics (skill-checklist seeds)\n- x\n"
    )
    src = f"{doc}#2"
    a = Skill(
        name="skill-a",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, src)],
    )
    b = Skill(
        name="skill-b",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, src)],
    )
    with pytest.raises(ValidationError, match="multiple primary owners"):
        validate(Manifest(taxonomy_version="v0", skills=[a, b]), docs_root="/")


def test_g1_cross_ref_resolves_double_booking(tmp_path):
    doc = tmp_path / "r.md"
    doc.write_text(
        "## #2 Errors\n\n### Reviewable heuristics (skill-checklist seeds)\n- x\n"
    )
    src = f"{doc}#2"
    a = Skill(
        name="skill-a",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, src)],
    )
    b = Skill(
        name="skill-b",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, src)],
        cross_ref=[2],
    )
    validate(Manifest(taxonomy_version="v0", skills=[a, b]), docs_root="/")


def test_g1_cross_ref_must_be_in_built_from(tmp_path):
    doc = tmp_path / "r.md"
    doc.write_text(
        "## #2 Errors\n\n### Reviewable heuristics (skill-checklist seeds)\n- x\n"
    )
    a = Skill(
        name="skill-a",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, f"{doc}#2")],
        cross_ref=[9],
    )
    with pytest.raises(ValidationError, match="not in built_from"):
        validate(Manifest(taxonomy_version="v0", skills=[a]), docs_root="/")


def test_duplicate_built_from_category_rejected(tmp_path):
    doc = tmp_path / "r.md"
    doc.write_text(
        "## #2 Errors\n\n### Reviewable heuristics (skill-checklist seeds)\n- x\n"
    )
    src = f"{doc}#2"
    a = Skill(
        name="skill-a",
        description="d",
        shape="diff",
        wave=1,
        built_from=[Source(2, src), Source(2, src)],
    )
    with pytest.raises(ValidationError, match="more than once"):
        validate(Manifest(taxonomy_version="v0", skills=[a]), docs_root="/")


from tooling.manifest import Artifact


def _artifact_skill(tmp_path, **kw):
    doc = tmp_path / "rubrics.md"
    doc.write_text(
        "## #101 SKILL.md\n\n### Reviewable heuristics (skill-checklist seeds)\n- x\n"
    )
    base = {
        "name": "reviewing-artifact-conventions",
        "description": "d",
        "shape": "artifact",
        "wave": 5,
        "built_from": [Source(101, f"{doc}#101")],
        "artifacts": [
            Artifact(
                name="SKILL.md",
                detect="a SKILL.md changes",
                rubric=101,
                slug="skill-md",
            )
        ],
    }
    base.update(kw)
    return Skill(**base)


def test_validate_accepts_artifact_shape(tmp_path):
    validate(Manifest("v0", [_artifact_skill(tmp_path)]), docs_root="/")  # no raise


def test_artifact_shape_requires_artifacts_table(tmp_path):
    with pytest.raises(ValidationError, match="non-empty `artifacts`"):
        validate(
            Manifest("v0", [_artifact_skill(tmp_path, artifacts=[])]), docs_root="/"
        )


def test_artifact_rubric_must_be_in_built_from(tmp_path):
    bad = _artifact_skill(
        tmp_path, artifacts=[Artifact(name="X", detect="y", rubric=999, slug="x")]
    )
    with pytest.raises(ValidationError, match="rubric #999 is not in built_from"):
        validate(Manifest("v0", [bad]), docs_root="/")


def test_artifacts_only_on_artifact_shape(tmp_path):
    bad = _artifact_skill(tmp_path, shape="diff")
    with pytest.raises(ValidationError, match="only valid on an artifact-shaped"):
        validate(Manifest("v0", [bad]), docs_root="/")


def test_artifact_slug_must_be_lowercase_hyphen(tmp_path):
    bad = _artifact_skill(
        tmp_path,
        artifacts=[Artifact(name="X", detect="y", rubric=101, slug="INVALID_slug")],
    )
    with pytest.raises(ValidationError, match="lowercase"):
        validate(Manifest("v0", [bad]), docs_root="/")


def test_load_manifest_treats_bare_artifact_slug_as_empty_string(tmp_path):
    # #304: same bug class as #268, on Artifact.slug instead of Skill.name.
    # a["slug"] was read straight off the dict with no null guard, so a
    # present-but-null "slug:" loaded as Artifact.slug = None and crashed
    # _NAME_RE.match(None) in _validate_skills with a raw TypeError.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: artifact\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "    artifacts:\n"
        "      - name: SKILL.md\n"
        "        detect: presence of SKILL.md\n"
        "        rubric: 2\n"
        "        slug:\n",
    )
    m = load_manifest(path)
    assert m.skills[0].artifacts[0].slug == ""
    with pytest.raises(ValidationError, match="artifact slug must be lowercase"):
        validate(m)


def test_artifact_duplicate_slug_rejected(tmp_path):
    a = Artifact(name="X", detect="y", rubric=101, slug="skill-md")
    bad = _artifact_skill(tmp_path, artifacts=[a, a])
    with pytest.raises(ValidationError, match="duplicate"):
        validate(Manifest("v0", [bad]), docs_root="/")


from tooling.manifest import Route, Router


def test_design_flag_only_on_diff_lenses():
    with pytest.raises(ValidationError, match="design"):
        validate(Manifest("v0.2", [_skill(shape="repo", design=True)]))


def test_router_route_must_run_known_skills():
    m = Manifest(
        "v0.2",
        [_skill(picker="p")],
        router=Router(
            name="choosing-review-lenses",
            description="d",
            routes=[Route(when="Bug fix", run=["no-such-lens"])],
        ),
    )
    with pytest.raises(ValidationError, match="unknown skill"):
        validate(m)


def test_router_requires_every_skill_to_have_a_picker():
    m = Manifest(
        "v0.2",
        [_skill()],  # no picker
        router=Router(
            name="choosing-review-lenses",
            description="d",
            routes=[Route(when="Bug fix", run=["hunting-silent-failures"])],
        ),
    )
    with pytest.raises(ValidationError, match="picker is required"):
        validate(m)


def test_router_route_shapes_must_be_known():
    m = Manifest(
        "v0.2",
        [_skill(picker="p")],
        router=Router(
            name="choosing-review-lenses",
            description="d",
            routes=[
                Route(when="Bug fix", run=["hunting-silent-failures"], shapes=["bogus"])
            ],
        ),
    )
    with pytest.raises(ValidationError, match="unknown shape"):
        validate(m)


def test_router_route_shapes_rejects_non_list_values():
    # A YAML mapping (e.g. `shapes: {diff: true}`) must not slip through by
    # iterating its keys, and a scalar must raise ValidationError rather than
    # a bare TypeError from `for shape in route.shapes`.
    for bad_shapes in ({"diff": True}, "diff", 5):
        m = Manifest(
            "v0.2",
            [_skill(picker="p")],
            router=Router(
                name="choosing-review-lenses",
                description="d",
                routes=[
                    Route(
                        when="Bug fix",
                        run=["hunting-silent-failures"],
                        shapes=bad_shapes,
                    )
                ],
            ),
        )
        with pytest.raises(ValidationError, match="must be a list of strings"):
            validate(m)


def test_router_route_shapes_must_be_non_empty_if_set():
    m = Manifest(
        "v0.2",
        [_skill(picker="p")],
        router=Router(
            name="choosing-review-lenses",
            description="d",
            routes=[Route(when="Bug fix", run=["hunting-silent-failures"], shapes=[])],
        ),
    )
    with pytest.raises(ValidationError, match="shapes must be non-empty"):
        validate(m)


def test_router_route_shapes_defaults_to_none_and_real_manifest_loads_them():
    real = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    decision_routes = [
        r for r in real.router.routes if r.when.startswith("A decision, not a diff")
    ]
    assert decision_routes and decision_routes[0].shapes == ["decision"]
    bug_fix_routes = [r for r in real.router.routes if r.when == "Bug fix"]
    assert bug_fix_routes and bug_fix_routes[0].shapes is None


def test_valid_router_accepted_and_real_manifest_loads():
    m = Manifest(
        "v0.2",
        [_skill(picker="p")],
        router=Router(
            name="choosing-review-lenses",
            description="d",
            routes=[Route(when="Bug fix", run=["hunting-silent-failures"])],
        ),
    )
    validate(m)  # no raise
    real = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    assert real.router is not None
    assert all(s.picker for s in real.skills)


def test_load_manifest_treats_bare_router_name_as_empty_string(tmp_path):
    # #268: same bug class as the skill-name gap, on Router.name. A
    # present-but-null "name:" slips past the KeyError guard and used to
    # crash _NAME_RE.match(None) in _validate_router.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name:\n"
        "  description: d\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: [hunting-silent-failures]\n",
    )
    m = load_manifest(path)
    assert m.router.name == ""
    with pytest.raises(ValidationError, match="invalid or duplicate name"):
        validate(m)


def test_load_manifest_treats_bare_router_description_as_empty_string(tmp_path):
    # Same bare-null gap as skill.description/picker (#142 review), one
    # struct over: router.description=r["description"].strip() used to
    # crash with AttributeError: 'NoneType' object has no attribute 'strip'
    # when "description:" was present but null.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description:\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: [hunting-silent-failures]\n",
    )
    m = load_manifest(path)
    assert m.router.description == ""


def test_load_manifest_treats_bare_router_body_as_empty_string(tmp_path):
    # Same bare-null gap, one field over: router.body=r.get("body", "")
    # only substitutes "" when the key is absent, not when it's
    # present-but-null, so `.strip()` would crash on None (CodeRabbit
    # review on #145).
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: [hunting-silent-failures]\n"
        "  body:\n",
    )
    m = load_manifest(path)
    assert m.router.body == ""


def test_load_manifest_treats_bare_route_note_as_empty_string(tmp_path):
    # Same bare-null gap, on a route's note field: note=x.get("note", "")
    # only substitutes "" when the key is absent, not when it's
    # present-but-null, leaking None where a str is expected (CodeRabbit
    # review on #145).
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: [hunting-silent-failures]\n"
        "      note:\n",
    )
    m = load_manifest(path)
    assert m.router.routes[0].note == ""


def test_load_manifest_rejects_a_non_string_route_note(tmp_path):
    # Same #347 follow-up as picker above: note=x.get("note") or "" also
    # only guarded against null, not against a non-string truthy value
    # (e.g. a bare YAML number), which would previously survive to a
    # caller expecting str with no error at all.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n"
        "    - when: Bug fix\n"
        "      run: [hunting-silent-failures]\n"
        "      note: 7\n",
    )
    with pytest.raises(ValidationError, match="'note' must be a string, got int"):
        load_manifest(path)


def test_load_manifest_rejects_a_non_string_route_when(tmp_path):
    # Round-2 review on #349: `when=x["when"]` bypassed _prose() entirely
    # (a pre-existing gap, not introduced by this PR's refactor). A numeric
    # `when` is truthy, so _validate_router's `if not route.when` check
    # accepted it silently -- it would only crash later, downstream, on a
    # caller like `route.when.startswith(...)`.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n"
        "    - when: 7\n"
        "      run: [hunting-silent-failures]\n",
    )
    with pytest.raises(ValidationError, match="'when' must be a string, got int"):
        load_manifest(path)


def test_load_manifest_rejects_a_non_string_artifact_name_or_detect(tmp_path):
    # Round-2 review on #349: Artifact.name/.detect bypassed _prose() (a
    # pre-existing gap): `if not a.name or not a.detect` in _validate_skills
    # is a truthy check, so a numeric value slipped past it silently.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: reviewing-artifact-conventions\n"
        "    description: x\n"
        "    shape: artifact\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "    artifacts:\n"
        "      - { name: 7, detect: y, rubric: 2, slug: x }\n",
    )
    with pytest.raises(ValidationError, match="'name' must be a string, got int"):
        load_manifest(path)


def test_load_manifest_rejects_a_bool_built_from_category(tmp_path):
    # bool is a subtype of int in Python (True == 1); an unguarded `category`
    # would let `category: true` silently resolve as category 1 instead of
    # raising -- see Source.__post_init__'s isinstance(..., bool) guard.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n"
        '      - { category: true, source: "tests/fixtures/research_sample.md#1" }\n',
    )
    with pytest.raises(ValidationError, match="category must be an integer, got bool"):
        load_manifest(path)


def test_load_manifest_rejects_a_bool_artifact_rubric(tmp_path):
    # Same bool-is-a-subtype-of-int gotcha, for the artifact-table sibling
    # field: an unguarded `rubric: true` would silently match category 1 in
    # _validate_skill_artifacts's `in built_cats` check.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: reviewing-artifact-conventions\n"
        "    description: x\n"
        "    shape: artifact\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "    artifacts:\n"
        "      - { name: X, detect: y, rubric: true, slug: x }\n",
    )
    with pytest.raises(
        ValidationError, match="artifact rubric must be an integer, got bool"
    ):
        load_manifest(path)


def test_load_manifest_rejects_non_mapping_artifact_entry(tmp_path):
    """An artifacts entry that isn't a mapping (e.g. YAML null) must raise a
    clear ValidationError, not a bare TypeError from `a["rubric"]`
    ("'NoneType' object is not subscriptable") -- the same malformed-input
    shape as the built_from guard, for the artifacts list."""
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: reviewing-artifact-conventions\n"
        "    description: x\n"
        "    shape: artifact\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "    artifacts:\n"
        "      - null\n",
    )
    with pytest.raises(ValidationError, match="skill #0.*artifact entry.*mapping"):
        load_manifest(path)


def test_load_manifest_treats_bare_router_routes_as_empty_list(tmp_path):
    # A present-but-null "routes:" key used to crash `for x in
    # r["routes"]` with TypeError: 'NoneType' object is not iterable
    # (CodeRabbit review on #145).
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n",
    )
    m = load_manifest(path)
    assert m.router.routes == []


def test_load_manifest_rejects_router_with_no_routes_key_at_all(tmp_path):
    # Regression (PR #411 review, round 1): a `router:` section that omits
    # `routes:` entirely — distinct from the present-but-null case above —
    # used to raise a raw, uncaught KeyError instead of a ValidationError.
    # The list-type check added for #381 read `r["routes"]` *before* the
    # try/except KeyError block that every other malformed-router case goes
    # through, reintroducing the exact failure signature #381 fixed
    # elsewhere in this same file.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n",
    )
    with pytest.raises(ValidationError, match="missing field 'routes'"):
        load_manifest(path)


def test_load_manifest_rejects_non_mapping_route_entry(tmp_path):
    # Regression (PR #411 review, round 1, Copilot finding): a routes entry
    # that isn't a mapping at all (a bare scalar or null) used to escape as
    # a raw, uncaught TypeError from _prose's `key not in mapping` check —
    # `in` doesn't raise for a string (a misleading "missing field" message)
    # but does for an int or None ("argument of type 'X' is not iterable").
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "router:\n"
        "  name: choosing-review-lenses\n"
        "  description: d\n"
        "  routes:\n"
        "    - 5\n",
    )
    with pytest.raises(ValidationError, match="must be a mapping"):
        load_manifest(path)


@pytest.mark.parametrize(
    "bad_router_yaml",
    [
        'router: "a string"\n',
        "router:\n  - 1\n  - 2\n",
        "router: 5\n",
        "router:\n",
    ],
)
def test_load_manifest_rejects_non_mapping_router_section(tmp_path, bad_router_yaml):
    # Regression (PR #411 review, round 2): the round-1 fix for the router
    # routes KeyError placed `raw_routes = r["routes"]` ahead of any check
    # that `r` (the `router:` section itself) is a mapping at all. A
    # `router:` value that's a bare string or list indexes with a string
    # key on a str/list, which raises a raw TypeError ("string indices must
    # be integers" / "list indices must be integers or slices, not str")
    # instead of the ValidationError every other malformed top-level
    # section produces. The int and null cases (`router: 5`, bare `router:`)
    # were already broken pre-#411 (dees-bot's round-2 table), not a new
    # regression, but get the same guard and the same test coverage.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    picker: p\n"
        "    built_from:\n" + _BUILT_FROM_LINE + bad_router_yaml,
    )
    with pytest.raises(ValidationError, match="router: must be a mapping"):
        load_manifest(path)


_VALID_SKILL_YAML = (
    "  - name: hunting-silent-failures\n"
    "    description: x\n"
    "    shape: diff\n"
    "    wave: 1\n"
    "    picker: p\n"
    "    built_from:\n" + _BUILT_FROM_LINE
)


@pytest.mark.parametrize(
    "bad_yaml,expected_match",
    [
        # Regression (PR #411 review, CodeRabbit): `x.get(key) or []` treats
        # any falsy value — not just an absent/null one — as an empty list,
        # so a non-list-but-falsy `tensions: {}` silently passed as though
        # no tensions were declared, while a truthy scalar (`tensions: 5`)
        # escaped the list comprehension as a raw TypeError.
        (
            "taxonomy_version: v0.2\nskills:\n"
            + _VALID_SKILL_YAML
            + "synthesizer:\n  name: s\n  description: d\n  tensions: {}\n",
            "synthesizer: 'tensions' must be a list, got dict",
        ),
        (
            "taxonomy_version: v0.2\nskills:\n"
            + _VALID_SKILL_YAML
            + "synthesizer:\n  name: s\n  description: d\n  tensions: 5\n",
            "synthesizer: 'tensions' must be a list, got int",
        ),
        (
            "taxonomy_version: v0.2\nskills:\n" + _VALID_SKILL_YAML + "modes: false\n",
            "'modes' must be a list, got bool",
        ),
        (
            "taxonomy_version: v0.2\nskills:\n" + _VALID_SKILL_YAML + "modes: 5\n",
            "'modes' must be a list, got int",
        ),
        (
            "taxonomy_version: v0.2\nskills:\n"
            + _VALID_SKILL_YAML
            + "entrypoints: 0\n",
            "'entrypoints' must be a list, got int",
        ),
        (
            "taxonomy_version: v0.2\nskills:\n"
            + _VALID_SKILL_YAML
            + "entrypoints: 5\n",
            "'entrypoints' must be a list, got int",
        ),
    ],
)
def test_load_manifest_rejects_non_list_optional_sequence_fields(
    tmp_path, bad_yaml, expected_match
):
    path = _write_manifest(tmp_path, bad_yaml)
    with pytest.raises(ValidationError, match=re.escape(expected_match)):
        load_manifest(path)


def test_load_manifest_rejects_non_mapping_skill_entry(tmp_path):
    # Regression (PR #411 review, CodeRabbit): a scalar entry in `skills:`
    # reached `s["built_from"]` and escaped as a raw, uncaught TypeError.
    path = _write_manifest(tmp_path, "taxonomy_version: v0.2\nskills:\n  - 5\n")
    with pytest.raises(ValidationError, match="skill #0: must be a mapping, got int"):
        load_manifest(path)


@pytest.mark.parametrize(
    "built_from_yaml,expected_type",
    [
        ("    built_from: 5\n", "int"),
        ("    built_from: {}\n", "dict"),
    ],
)
def test_load_manifest_rejects_non_list_built_from(
    tmp_path, built_from_yaml, expected_type
):
    # Regression (PR #411 review, CodeRabbit): a scalar `built_from` escaped
    # as a raw TypeError from the `for b in s["built_from"]` comprehension;
    # a falsy-but-present non-list (`built_from: {}`) silently iterated as
    # zero entries, producing a `Skill` with an empty source list that
    # `load_manifest` itself accepted (only a later, separate `validate()`
    # call would have caught the resulting emptiness).
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: x\n"
        "    description: d\n"
        "    shape: diff\n"
        "    picker: p\n" + built_from_yaml,
    )
    with pytest.raises(
        ValidationError,
        match=re.escape(f"skill #0: 'built_from' must be a list, got {expected_type}"),
    ):
        load_manifest(path)


from tooling.manifest import Synthesizer, Tension


def _two_lens_skills():
    return [
        _skill(picker="p"),
        _skill(
            name="checking-restraint",
            picker="brake",
            design=True,
            built_from=[
                Source(4, f"{ROOT / 'tests' / 'fixtures' / 'research_sample.md'}#4")
            ],
        ),
    ]


def _synth(**kw):
    base = {
        "name": "synthesizing-review-findings",
        "description": "d",
        "severity_order": ["Blocker", "Major", "Minor", "Nit"],
        "tensions": [
            Tension(
                between=["hunting-silent-failures", "checking-restraint"],
                about="a",
                resolve="r",
            )
        ],
    }
    base.update(kw)
    return Synthesizer(**base)


def test_synthesizer_tension_must_name_known_skills():
    m = Manifest(
        "v0.2",
        _two_lens_skills(),
        synthesizer=_synth(
            tensions=[
                Tension(
                    between=["hunting-silent-failures", "no-such-lens"],
                    about="a",
                    resolve="r",
                )
            ]
        ),
    )
    with pytest.raises(ValidationError, match="unknown skill"):
        validate(m)


def test_synthesizer_tension_needs_two_distinct_lenses():
    m = Manifest(
        "v0.2",
        _two_lens_skills(),
        synthesizer=_synth(
            tensions=[
                Tension(
                    between=["checking-restraint", "checking-restraint"],
                    about="a",
                    resolve="r",
                )
            ]
        ),
    )
    with pytest.raises(ValidationError, match="two distinct lenses"):
        validate(m)


def test_synthesizer_rejects_thin_severity_order():
    m = Manifest(
        "v0.2", _two_lens_skills(), synthesizer=_synth(severity_order=["Blocker"])
    )
    with pytest.raises(ValidationError, match="severity_order"):
        validate(m)


def test_synthesizer_name_must_not_collide_with_a_lens():
    m = Manifest(
        "v0.2", _two_lens_skills(), synthesizer=_synth(name="checking-restraint")
    )
    with pytest.raises(ValidationError, match="invalid or duplicate name"):
        validate(m)


def test_valid_synthesizer_accepted_and_real_manifest_loads():
    validate(Manifest("v0.2", _two_lens_skills(), synthesizer=_synth()))  # no raise
    real = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    assert real.synthesizer is not None
    assert real.synthesizer.severity_order[0] == "Blocker"
    assert all(t.between[0] != t.between[1] for t in real.synthesizer.tensions)


def test_load_manifest_treats_bare_synthesizer_name_as_empty_string(tmp_path):
    # #268: same bug class as the skill-name gap, on Synthesizer.name. A
    # present-but-null "name:" slips past the KeyError guard and used to
    # crash _NAME_RE.match(None) in _validate_synthesizer.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "synthesizer:\n"
        "  name:\n"
        "  description: d\n"
        "  severity_order: [Blocker, Major, Minor, Nit]\n",
    )
    m = load_manifest(path)
    assert m.synthesizer.name == ""
    with pytest.raises(ValidationError, match="invalid or duplicate name"):
        validate(m)


def test_load_manifest_treats_bare_synthesizer_description_as_empty_string(tmp_path):
    # Same bare-null gap as skill.description/picker (#142 review), one
    # struct over: synthesizer.description=sy["description"].strip() used
    # to crash with AttributeError: 'NoneType' object has no attribute
    # 'strip' when "description:" was present but null.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description:\n"
        "  severity_order: [Blocker, Major, Minor, Nit]\n",
    )
    m = load_manifest(path)
    assert m.synthesizer.description == ""


def test_load_manifest_treats_bare_tension_about_and_resolve_as_empty_string(tmp_path):
    # Same crash class, one field over: Tension.about/resolve had the
    # identical `t["about"].strip()` / `t["resolve"].strip()` gap.
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description: d\n"
        "  severity_order: [Blocker, Major, Minor, Nit]\n"
        "  tensions:\n"
        "    - between: [hunting-silent-failures, checking-restraint]\n"
        "      about:\n"
        "      resolve:\n",
    )
    m = load_manifest(path)
    assert m.synthesizer.tensions[0].about == ""
    assert m.synthesizer.tensions[0].resolve == ""


def test_load_manifest_treats_bare_synthesizer_tensions_as_empty_list(tmp_path):
    # A present-but-null "tensions:" key used to crash the list
    # comprehension `for t in sy.get("tensions", [])` with TypeError:
    # 'NoneType' object is not iterable -- .get(key, []) only substitutes
    # [] when the key is *absent*, not present-but-null (CodeRabbit
    # review on #145).
    path = _write_manifest(
        tmp_path,
        "taxonomy_version: v0.2\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n" + _BUILT_FROM_LINE + "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description: d\n"
        "  severity_order: [Blocker, Major, Minor, Nit]\n"
        "  tensions:\n",
    )
    m = load_manifest(path)
    assert m.synthesizer.tensions == []


# --- Depth modes (Plan 1) ---


def _manifest_with_body(tmp_path, body: str) -> str:
    # CWD-anchored source path (#409): a bare "tests/fixtures/..." literal
    # here broke every caller when pytest ran from outside the repo root.
    research_sample = ROOT / "tests" / "fixtures" / "research_sample.md"
    p = tmp_path / "manifest.yaml"
    p.write_text(
        "taxonomy_version: v0\n"
        "skills:\n"
        "  - name: hunting-silent-failures\n"
        "    description: x\n"
        "    shape: diff\n"
        "    wave: 1\n"
        "    built_from:\n"
        f"      - {{ category: 2, source: {research_sample}#2 }}\n" + body
    )
    return str(p)


def test_load_manifest_parses_modes(tmp_path):
    body = (
        "modes:\n"
        "  - name: triage\n"
        "    breadth: critical tier only\n"
        "    floor: Major\n"
        "    triggers: [triage, quick review]\n"
        "  - name: review\n"
        "    breadth: top 2-4 by relevance\n"
        "    floor: escalating\n"
        "    triggers: [review, review this PR]\n"
        "  - name: comprehensive\n"
        "    breadth: every relevant lens, uncapped\n"
        "    floor: Nit\n"
        "    triggers: [thorough, use all relevant lenses]\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert [mode.name for mode in m.modes] == ["triage", "review", "comprehensive"]
    assert m.modes[0].floor == "Major"
    assert m.modes[2].triggers == ["thorough", "use all relevant lenses"]


def test_load_manifest_defaults_modes_to_empty(tmp_path):
    m = load_manifest(_manifest_with_body(tmp_path, ""))
    assert m.modes == []


def test_load_manifest_missing_mode_breadth_error_names_the_file(tmp_path):
    # dees-bot round-1 atlas review on #349: routing `breadth` through
    # _prose() means a missing key now raises _prose()'s own
    # ValidationError directly, bypassing the wrapping `except (KeyError,
    # TypeError)` that used to add `in {path}` to the message. Locks in
    # that the file path is still present, just via _prose()'s own `where`
    # argument instead of the wrapping except clause.
    path = _manifest_with_body(
        tmp_path, "modes:\n  - name: triage\n    floor: Major\n    triggers: [triage]\n"
    )
    with pytest.raises(
        ValidationError, match=re.escape(path) + r".*missing field 'breadth'"
    ):
        load_manifest(path)


def _syn():
    from tooling.manifest import Synthesizer

    return Synthesizer(
        name="synthesizing-review-findings",
        description="d",
        severity_order=["Blocker", "Major", "Minor", "Nit"],
        tensions=[],
    )


def test_validate_accepts_modes_with_known_floors():
    modes = [
        Mode(
            name="triage",
            breadth="critical tier only",
            floor="Major",
            triggers=["triage"],
        ),
        Mode(name="review", breadth="top 2-4", floor="escalating", triggers=["review"]),
        Mode(
            name="comprehensive",
            breadth="all relevant",
            floor="Nit",
            triggers=["thorough"],
        ),
    ]
    validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=modes))  # no raise


def test_validate_rejects_unknown_mode_floor():
    bad = [
        Mode(
            name="triage",
            breadth="critical tier only",
            floor="Bogus",
            triggers=["triage"],
        )
    ]
    with pytest.raises(ValidationError, match="floor"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=bad))


def test_validate_rejects_duplicate_mode_names():
    dup = [
        Mode(name="review", breadth="b", floor="escalating", triggers=["review"]),
        Mode(name="review", breadth="b2", floor="Nit", triggers=["thorough"]),
    ]
    with pytest.raises(ValidationError, match="duplicate mode"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=dup))


def test_validate_rejects_mode_without_triggers():
    bad = [Mode(name="review", breadth="b", floor="escalating", triggers=[])]
    with pytest.raises(ValidationError, match="trigger"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=bad))


def test_validate_rejects_a_mode_that_names_an_unknown_lens():
    bad = [
        Mode(
            name="triage",
            breadth="b",
            floor="Major",
            triggers=["triage"],
            lenses=["no-such-lens"],
        )
    ]
    with pytest.raises(ValidationError, match="mode triage: unknown lens.*no-such"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=bad))


def test_real_manifest_declares_three_modes():
    m = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    names = [mode.name for mode in m.modes]
    assert names == ["triage", "review", "comprehensive"]
    # comprehensive must pin the floor at the least-severe level so long-tail findings surface
    assert m.synthesizer is not None
    least_severe = m.synthesizer.severity_order[-1]
    comprehensive = next(mode for mode in m.modes if mode.name == "comprehensive")
    assert comprehensive.floor == least_severe
    review = next(mode for mode in m.modes if mode.name == "review")
    assert review.floor == "escalating"


def test_load_manifest_treats_bare_mode_breadth_as_empty_string(tmp_path):
    # #309: a present-but-null "breadth:" on a mode slips past the
    # (KeyError, TypeError) guard around Mode(...) construction -- that
    # guard only catches errors from the dataclass assignment itself, which
    # never raises on None -- and used to crash `mode.breadth.strip()` in
    # _validate_modes with a raw AttributeError instead of a
    # ValidationError.
    body = (
        "modes:\n"
        "  - name: triage\n"
        "    breadth:\n"
        "    floor: Major\n"
        "    triggers: [triage]\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.modes[0].breadth == ""
    with pytest.raises(ValidationError, match="breadth must be non-empty"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=m.modes))


def test_load_manifest_treats_bare_mode_note_as_empty_string(tmp_path):
    # Same bare-null gap as skill.picker (#142 review): note=raw_mode.get(
    # "note", "") only substitutes "" when the key is absent, not when it's
    # present-but-null. A bare "note:" didn't crash here (nothing calls
    # .strip() on it in load_manifest), but it would crash downstream in
    # generate.py's modes_section, which does `m.note.strip()`.
    body = (
        "modes:\n"
        "  - name: triage\n"
        "    breadth: critical tier only\n"
        "    floor: Major\n"
        "    triggers: [triage]\n"
        "    note:\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.modes[0].note == ""


def test_load_manifest_treats_bare_mode_triggers_as_empty_list(tmp_path):
    # A present-but-null "triggers:" key used to crash
    # `list(raw_mode.get("triggers", []))` with TypeError: 'NoneType'
    # object is not iterable -- .get(key, []) only substitutes [] when
    # the key is absent, not present-but-null (CodeRabbit review on
    # #145). Downstream, validate() requires modes to have at least one
    # trigger, so this manifest is expected to load but then fail
    # validation with a clear message rather than crash at load time.
    body = (
        "modes:\n"
        "  - name: triage\n"
        "    breadth: critical tier only\n"
        "    floor: Major\n"
        "    triggers:\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.modes[0].triggers == []
    with pytest.raises(ValidationError, match="trigger"):
        validate(m)


# --- Collapsed entrypoints (Plan 2) ---


def test_load_manifest_parses_entrypoints(tmp_path):
    body = (
        "entrypoints:\n"
        "  - name: reviewing-a-change\n"
        "    description: review a diff/PR/change\n"
        "    shapes: [diff]\n"
        "  - name: reviewing-a-decision\n"
        "    description: review an ADR/RFC/decision\n"
        "    shapes: [decision]\n"
        "    include_design: true\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert [e.name for e in m.entrypoints] == [
        "reviewing-a-change",
        "reviewing-a-decision",
    ]
    assert m.entrypoints[0].shapes == ["diff"]
    assert m.entrypoints[1].include_design is True
    assert m.entrypoints[0].include_design is False  # default


def test_load_manifest_rejects_a_non_bool_include_design(tmp_path):
    # include_design was read with `bool(raw_ep.get("include_design", False))`
    # -- a blind coercion, not a validation. bool("false") is True, so a
    # quoted `include_design: "false"` would silently flip the entrypoint's
    # membership the opposite way from what the author wrote, instead of
    # raising (unquoted `include_design: false` already parses as the real
    # YAML/Python bool and is unaffected).
    body = (
        "entrypoints:\n"
        "  - name: reviewing-a-decision\n"
        "    description: d\n"
        "    shapes: [decision]\n"
        '    include_design: "false"\n'
    )
    with pytest.raises(ValidationError, match="'include_design' must be a boolean"):
        load_manifest(_manifest_with_body(tmp_path, body))


def test_load_manifest_defaults_entrypoints_to_empty(tmp_path):
    assert load_manifest(_manifest_with_body(tmp_path, "")).entrypoints == []


def test_load_manifest_treats_bare_entrypoint_name_as_empty_string(tmp_path):
    # #268: same bug class as the skill-name gap, on Entrypoint.name. A
    # present-but-null "name:" slips past the (KeyError, TypeError) guard
    # around Entrypoint(...) construction -- that guard only catches errors
    # from the dataclass assignment itself, which never raises on None --
    # and used to crash re.fullmatch(..., None) in _validate_entrypoints
    # with a raw TypeError instead of a ValidationError.
    body = (
        "synthesizer:\n"
        "  name: synthesizing-review-findings\n"
        "  description: d\n"
        "  severity_order: [Blocker, Major, Minor, Nit]\n"
        "entrypoints:\n"
        "  - name:\n"
        "    description: d\n"
        "    shapes: [diff]\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.entrypoints[0].name == ""
    with pytest.raises(ValidationError, match="name must be 1-64"):
        validate(m)


def test_load_manifest_treats_bare_entrypoint_description_as_empty_string(tmp_path):
    # Same bare-null gap as skill.description/picker (#142 review), one
    # struct over: entrypoint.description=raw_ep["description"].strip()
    # used to crash with AttributeError: 'NoneType' object has no
    # attribute 'strip' when "description:" was present but null.
    body = (
        "entrypoints:\n"
        "  - name: reviewing-a-change\n"
        "    description:\n"
        "    shapes: [diff]\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.entrypoints[0].description == ""


def test_load_manifest_treats_bare_entrypoint_body_as_empty_string(tmp_path):
    # Same bare-null gap, one field over: entrypoint.body=raw_ep.get(
    # "body", "") only substitutes "" when the key is absent, not when
    # it's present-but-null, so `.strip()` would crash on None
    # (CodeRabbit review on #145).
    body = (
        "entrypoints:\n"
        "  - name: reviewing-a-change\n"
        "    description: d\n"
        "    shapes: [diff]\n"
        "    body:\n"
    )
    m = load_manifest(_manifest_with_body(tmp_path, body))
    assert m.entrypoints[0].body == ""


def _eps():
    return [
        Entrypoint(name="reviewing-a-change", description="d", shapes=["diff"]),
        Entrypoint(name="auditing-a-repository", description="d", shapes=["repo"]),
        Entrypoint(
            name="reviewing-a-decision",
            description="d",
            shapes=["decision"],
            include_design=True,
        ),
        Entrypoint(name="reviewing-an-artifact", description="d", shapes=["artifact"]),
    ]


def test_validate_accepts_well_formed_entrypoints():
    skills = [_skill(name="hunting-silent-failures", shape="diff", picker="p")]
    validate(Manifest("v0", skills, synthesizer=_syn(), entrypoints=_eps()))  # no raise


def test_validate_rejects_entrypoint_name_colliding_with_skill():
    eps = [Entrypoint(name="hunting-silent-failures", description="d", shapes=["diff"])]
    with pytest.raises(ValidationError, match="collides"):
        validate(
            Manifest("v0", [_skill(picker="p")], synthesizer=_syn(), entrypoints=eps)
        )


def test_validate_rejects_unknown_entrypoint_shape():
    eps = [Entrypoint(name="reviewing-a-change", description="d", shapes=["bogus"])]
    with pytest.raises(ValidationError, match="shape"):
        validate(
            Manifest("v0", [_skill(picker="p")], synthesizer=_syn(), entrypoints=eps)
        )


def test_validate_rejects_orphaned_lens():
    # a diff lens exists but no entrypoint covers the diff shape → orphan
    skills = [_skill(name="hunting-silent-failures", shape="diff", picker="p")]
    eps = [Entrypoint(name="auditing-a-repository", description="d", shapes=["repo"])]
    with pytest.raises(ValidationError, match="not covered by any entrypoint"):
        validate(Manifest("v0", skills, synthesizer=_syn(), entrypoints=eps))


def test_real_manifest_declares_four_entrypoints_covering_all_lenses():
    # Coverage computed via entrypoint_lenses itself (tooling/generate_collapsed.py)
    # rather than a hand-copied re-implementation of its shape/design matching —
    # a divergence between the two would otherwise go unnoticed (#390).
    from tooling.generate_collapsed import entrypoint_lenses

    m = load_manifest(str(ROOT / "skills" / "manifest.yaml"))
    assert {e.name for e in m.entrypoints} == {
        "reviewing-a-change",
        "auditing-a-repository",
        "reviewing-a-decision",
        "reviewing-an-artifact",
    }
    covered = {s.name for ep in m.entrypoints for s in entrypoint_lenses(m, ep)}
    assert {s.name for s in m.skills} <= covered  # every lens covered


def test_validate_rejects_entrypoints_without_synthesizer():
    skills = [_skill(name="hunting-silent-failures", shape="diff", picker="p")]
    eps = [Entrypoint(name="reviewing-a-change", description="d", shapes=["diff"])]
    with pytest.raises(ValidationError, match="entrypoints require a synthesizer"):
        validate(Manifest("v0", skills, entrypoints=eps))  # no synthesizer


def test_validate_rejects_empty_entrypoint_description():
    skills = [_skill(name="hunting-silent-failures", shape="diff", picker="p")]
    eps = [Entrypoint(name="reviewing-a-change", description="", shapes=["diff"])]
    with pytest.raises(ValidationError, match="description must be non-empty"):
        validate(Manifest("v0", skills, synthesizer=_syn(), entrypoints=eps))


def test_validate_rejects_bad_mode_name():
    bad = [
        Mode(name="Quick Review", breadth="b", floor="escalating", triggers=["review"])
    ]
    with pytest.raises(ValidationError, match="invalid mode name"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=bad))


def test_validate_rejects_a_name_that_ends_in_a_newline(tmp_path):
    # `$` with `match` also accepts a final newline, and a name becomes a
    # directory name (#1504).
    with pytest.raises(ValidationError, match="invalid name"):
        validate(Manifest("v0", [_skill(name="abc\n")]))
    artifact = Artifact(name="X", detect="y", rubric=101, slug="abc\n")
    with pytest.raises(ValidationError, match="artifact slug must be lowercase"):
        validate(
            Manifest("v0", [_artifact_skill(tmp_path, artifacts=[artifact])]),
            docs_root="/",
        )
    synthesizer = _syn()
    synthesizer.name = "abc\n"
    with pytest.raises(ValidationError, match="invalid or duplicate name"):
        validate(Manifest("v0", [_skill()], synthesizer=synthesizer))
    mode = Mode(name="abc\n", breadth="b", floor="escalating", triggers=["review"])
    with pytest.raises(ValidationError, match="invalid mode name"):
        validate(Manifest("v0", [_skill()], synthesizer=_syn(), modes=[mode]))


def test_no_test_module_calls_load_manifest_with_a_bare_relative_path():
    """The same CWD-relative-literal bug (`pytest` run from outside the repo
    root fails because `load_manifest` -- which always opens its argument
    directly, with no docs_root involved -- was called with a bare relative
    string) recurred three times: #390 fixed five modules, #409 found seven
    more bare `load_manifest` calls against the manifest's own path in this
    module, and
    #409's own follow-up (#438) found 13 more in test_generate.py and one
    more in test_collapsed.py -- because each fix patched only the
    instances a manual audit happened to find, with nothing to catch a
    fourth. After every one of those fixes, every real `load_manifest` call
    in tests/ is anchored on ROOT (e.g. `str(ROOT / "skills" /
    "manifest.yaml")`) instead of a bare quoted literal, so a bare literal
    argument reappearing there is exactly this regression (dees-bot review
    on #438 suggested this guard).

    Deliberately scoped to `load_manifest` only, not `Source(...)`: a bare
    relative `Source` path is safe whenever the caller supplies an absolute
    `docs_root` at its own call site (several already-fixed modules do
    exactly that), so flagging every `Source(...)` literal would false-
    positive on that legitimate, already-CWD-safe pattern instead of the
    real bug -- a relative path with no absolute anchor anywhere in the
    resolution chain."""
    call_re = re.compile(
        r"""\bload_manifest\(\s*["'](?:skills/manifest\.yaml|tests/fixtures/[^"']*)["']"""
    )
    offenders = []
    for path in sorted((ROOT / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for m in call_re.finditer(text):
            offenders.append(f"{path.relative_to(ROOT)}: {m.group(0)!r}")
    assert not offenders, (
        "bare CWD-relative load_manifest(...) call(s) found -- anchor on "
        f"ROOT instead, the same fix applied for #390/#409/#438: {offenders}"
    )


# --- the identity rules the router, synthesizer and pre-pass share ---

from tooling.manifest import Prepass


def _identity_manifest(section: str, name: str, description: str) -> Manifest:
    return Manifest(
        "v0.2",
        [_skill(picker="p")],
        router=Router(name=name, description=description, routes=[])
        if section == "router"
        else None,
        synthesizer=_synth(name=name, description=description, tensions=[])
        if section == "synthesizer"
        else None,
        prepass=Prepass(name, description, [], [], [], [])
        if section == "prepass"
        else None,
    )


@pytest.mark.parametrize("section", ["router", "synthesizer", "prepass"])
@pytest.mark.parametrize(
    "name",
    ["Bad Name", "x" * 65, "hunting-silent-failures"],
    ids=["bad", "long", "dup"],
)
def test_one_off_skill_name_must_be_valid_and_unused(section, name):
    with pytest.raises(
        ValidationError, match=f"^{section}: invalid or duplicate name '{name}'$"
    ):
        validate(_identity_manifest(section, name, "d"))


@pytest.mark.parametrize("section", ["router", "synthesizer", "prepass"])
@pytest.mark.parametrize("description", ["", "x" * 1025], ids=["empty", "long"])
def test_one_off_skill_description_must_be_bounded(section, description):
    with pytest.raises(
        ValidationError,
        match=f"^{section}: description must be non-empty and <=1024 chars$",
    ):
        validate(_identity_manifest(section, "one-off", description))
