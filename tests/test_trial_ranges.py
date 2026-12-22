from tooling.trial_ranges import inclusive_range


def test_inclusive_range_is_empty_when_first_exceeds_last() -> None:
    assert inclusive_range(3, 1) == []
