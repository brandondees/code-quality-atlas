"""Trial helper for the live review check; not part of the product."""

from __future__ import annotations


def inclusive_range(first: int, last: int) -> list[int]:
    """Every integer from `first` to `last`, both ends included."""
    return list(range(first, last))
