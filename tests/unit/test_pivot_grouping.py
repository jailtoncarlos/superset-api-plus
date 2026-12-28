"""Pinned 7.0 pivot utilities.ts additive and displayed-rollup contracts."""
import pytest

from supersetapiplus.charts.pivot_grouping import client_aggregatable, grouping_levels


@pytest.mark.parametrize("metric,expected", [
    ("count", False), ({"expressionType": "SQL", "sqlExpression": "SUM(x)"}, False),
    ({"expressionType": "SIMPLE", "aggregate": "AVG"}, False),
    ({"expressionType": "SIMPLE", "aggregate": "SUM"}, True),
    ({"expressionType": "SIMPLE", "aggregate": "COUNT"}, True),
    ({"expressionType": "SIMPLE", "aggregate": "MIN", "column": {"type_generic": 0}}, True),
    ({"expressionType": "SIMPLE", "aggregate": "MAX", "column": {"type_generic": 1}}, False),
    ({"expressionType": "SIMPLE", "aggregate": "MIN"}, False),
])
def test_client_reduction_requires_a_proven_additive_metric(metric, expected):
    assert client_aggregatable(metric) is expected


def test_totals_and_subtotals_use_ordered_axis_prefixes():
    fd = {"groupbyRows": ["r1", "r2"], "groupbyColumns": ["c"],
          "rowTotals": True, "colTotals": True, "rowSubTotals": True}
    assert grouping_levels(fd) == [[], ["c"], ["r1"], ["r1", "c"], ["r1", "r2"], ["r1", "r2", "c"]]


@pytest.mark.parametrize("mode,expected", [
    ("actual", [["r", "c"]]), ("percent_row", [["r"], ["r", "c"]]),
    ("percent_col", [["c"], ["r", "c"]]),
    ("percent_total", [[], ["c"], ["r"], ["r", "c"]]),
])
def test_percent_denominator_levels_survive_disabled_totals_and_combined_metrics(mode, expected):
    assert grouping_levels({"groupbyRows": ["r"], "groupbyColumns": ["c"], "showValuesAs": mode,
                            "combineMetric": True, "metricsLayout": "ROWS"}) == expected


def test_transpose_and_empty_axes_keep_the_leaf():
    assert grouping_levels({"groupbyRows": ["r"], "groupbyColumns": ["c"], "transposePivot": True}) == [["c", "r"]]
    assert grouping_levels({"groupbyRows": [], "groupbyColumns": []}) == [[]]


def test_read_legacy_pivot_keeps_removed_control_and_absent_new_controls():
    from supersetapiplus.charts.pivot_table_v2 import PivotTableV2Option

    original = {"viz_type": "pivot_table_v2", "aggregateFunction": "Sum", "custom_control": 7}
    option = PivotTableV2Option.from_json(original)
    assert option.to_dict() == original


def test_additive_context_omits_grouping_sets_and_non_additive_deduplicates_labels():
    from supersetapiplus.charts.build_query import query_context_for

    base = {"datasource": "1__table", "viz_type": "pivot_table_v2", "groupbyRows": ["same"],
            "groupbyColumns": ["same"], "rowTotals": True, "colTotals": True, "adhoc_filters": []}
    additive = {"expressionType": "SIMPLE", "aggregate": "SUM", "column": {"column_name": "value"}}
    assert "grouping_sets" not in query_context_for({**base, "metrics": [additive]})["queries"][0]
    query = query_context_for({**base, "metrics": ["saved_metric"]})["queries"][0]
    assert query["grouping_sets"] == [[], ["same"], ["same"], ["same"]]


def test_one_non_additive_metric_makes_the_database_compute_every_level():
    from supersetapiplus.charts.build_query import query_context_for

    total = {"expressionType": "SIMPLE", "aggregate": "SUM", "column": {"column_name": "value"}}
    average = {**total, "aggregate": "AVG"}
    base = {"datasource": "1__table", "viz_type": "pivot_table_v2", "groupbyRows": ["r"], "groupbyColumns": ["c"],
            "rowTotals": True, "adhoc_filters": []}
    for metrics in ([total, average], [average, total]):
        query = query_context_for({**base, "metrics": metrics})["queries"][0]
        assert query["grouping_sets"] == [["r"], ["r", "c"]]
    assert "grouping_sets" not in query_context_for({**base, "metrics": [total, total]})["queries"][0]


@pytest.mark.parametrize("enabled,expected", [
    ("rowTotals", [["r1", "r2"], ["r1", "r2", "c1", "c2"]]),  # the total of a row collapses the columns
    ("colTotals", [["c1", "c2"], ["r1", "r2", "c1", "c2"]]),
    ("rowSubTotals", [["r1", "c1", "c2"], ["r1", "r2", "c1", "c2"]]),
    ("colSubTotals", [["r1", "r2", "c1"], ["r1", "r2", "c1", "c2"]]),
])
def test_each_total_control_adds_only_its_own_level(enabled, expected):
    assert grouping_levels({"groupbyRows": ["r1", "r2"], "groupbyColumns": ["c1", "c2"], enabled: True}) == expected


@pytest.mark.parametrize("layout,expected", [
    ("ROWS", [["r1", "r2"], ["r1", "r2", "c"]]),
    ("COLUMNS", [["c"], ["r1", "c"], ["r1", "r2", "c"]]),
])
def test_combined_metrics_leave_out_the_levels_that_collapse_the_axis_of_the_metrics(layout, expected):
    fd = {"groupbyRows": ["r1", "r2"], "groupbyColumns": ["c"], "metricsLayout": layout,
          "rowTotals": True, "colTotals": True, "rowSubTotals": True}
    assert grouping_levels({**fd, "combineMetric": True}) == expected
    assert len(grouping_levels(fd)) == 6


@pytest.mark.parametrize("generic,expected", [(False, False), (True, False), ("0", False), (0, True), (None, False)])
def test_min_max_numeric_column_check_matches_javascript_strict_equality(generic, expected):
    for aggregate in ("MIN", "MAX"):
        assert client_aggregatable({"expressionType": "SIMPLE", "aggregate": aggregate,
                                    "column": {"type_generic": generic}}) is expected
