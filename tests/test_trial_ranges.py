from tooling.trial_ranges import inclusive_range


def test_a_descending_range_is_empty():
    assert inclusive_range(3, 1) == []
