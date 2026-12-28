"""Pure scope comparison regression observed on the Superset 7.0 Sales copy."""
from copy import deepcopy

from tests.integration.test_examples.checks import differences, ordered_scope_ids, remap_metadata


def test_copy_scope_order_is_compared_without_mutating_or_reordering_the_request():
    original = {
        "native_filter_configuration": [{"chartsInScope": [1, 2, 3], "scope": {"excluded": [2, 1]}}],
        "chart_configuration": {"1": {"id": 1, "crossFilters": {"chartsInScope": [1, 3, 2]}}},
        "timed_refresh_immune_slices": [3, 1],
    }
    before = deepcopy(original)
    mapped = remap_metadata(original, {1: 30, 2: 10, 3: 20})
    assert mapped["native_filter_configuration"][0]["chartsInScope"] == [30, 10, 20]
    normalized = ordered_scope_ids(mapped)
    assert normalized["native_filter_configuration"][0]["chartsInScope"] == [10, 20, 30]
    assert normalized["chart_configuration"]["30"]["crossFilters"]["chartsInScope"] == [10, 20, 30]
    assert normalized["timed_refresh_immune_slices"] == [20, 30]
    assert mapped["native_filter_configuration"][0]["chartsInScope"] == [30, 10, 20]
    assert original == before


def test_scope_comparison_still_rejects_missing_extra_and_duplicate_ids_and_other_list_order():
    expected = {"chartsInScope": [3, 1, 2], "excluded": [3, 1]}
    assert differences(ordered_scope_ids(expected), ordered_scope_ids({**expected, "chartsInScope": [1, 2, 3]})) == []
    for changed in ([1, 2], [1, 2, 3, 4], [1, 2, 2], [1, 2, 3, 3]):
        assert differences(ordered_scope_ids(expected), ordered_scope_ids({**expected, "chartsInScope": changed}))
    assert differences(ordered_scope_ids(expected), ordered_scope_ids({**expected, "excluded": [1, 3]}))
