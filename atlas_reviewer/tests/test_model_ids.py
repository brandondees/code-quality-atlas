# SPDX-License-Identifier: MIT
"""The model-id and provider-slug patterns (#1656)."""

import pytest

from atlas_reviewer.model_ids import MODEL_ID_PATTERN, PROVIDER_SLUG_PATTERN


@pytest.mark.parametrize(
    ("value", "model_id", "slug"),
    [
        ("author/model", True, True),
        ("a1._+-/b2._+-", True, True),
        ("google-vertex", False, True),
        ("google-vertex/europe/west", False, True),
        ("Author/model", False, False),
        ("author/Model", False, False),
        ("-author/model", False, False),
        ("author/-model", False, False),
        ("author/", False, False),
        ("/model", False, False),
        ("author/model:free", False, False),
        ("author/model\n", False, False),
        ("", False, False),
    ],
)
def test_the_patterns(value, model_id, slug):
    assert (MODEL_ID_PATTERN.fullmatch(value) is not None) is model_id
    assert (PROVIDER_SLUG_PATTERN.fullmatch(value) is not None) is slug
