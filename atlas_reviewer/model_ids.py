# SPDX-License-Identifier: MIT
"""The grammar of an OpenRouter model id and provider slug (#1656).

The funding registry, the model tiers and the route layer share one
grammar for these names. Each may still refuse a well-formed name for its
own reasons. This module imports nothing from ``atlas_reviewer``.
"""

from __future__ import annotations

import re

# `author/model`, lower case.
MODEL_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._+-]*/[a-z0-9][a-z0-9._+-]*$")
# A provider name, with optional `/`-separated endpoint parts.
PROVIDER_SLUG_PATTERN = re.compile(
    r"^[a-z0-9][a-z0-9._+-]*(?:/[a-z0-9][a-z0-9._+-]*)*$"
)
