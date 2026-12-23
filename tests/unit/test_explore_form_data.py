"""The params of a chart normalized as Explore does before buildQuery (supersetapiplus/charts/explore.py).

References, both captured from Explore on the test stack with the examples (never built by the library):

- tests/fixtures/example_query_contexts_7.0.0rc3.json: for each example chart, the params Superset stores, the temporal
  columns of its dataset and the queries Explore sends (bin/scripts/extract_example_query_contexts.py);
- tests/fixtures/ui_controls_7.0.0rc3.json: the keys read by buildQuery that are controls of each viz_type
  (bin/scripts/extract_ui_controls.py).

Each issue fixed here has a test built on a chart read from Superset with legacy or incomplete params.
"""
import copy
import json
from pathlib import Path

import pytest

from supersetapiplus.charts.charts import Chart
from supersetapiplus.charts.explore import PROBED_KEYS, QUERY_CONTROLS, DatasetTime, explore_form_data
from supersetapiplus.charts.types import FilterOperatorType
from supersetapiplus.core.datasource import DataSource
from tests.integration.test_examples.references import portable

FIXTURES = Path(__file__).parent.parent / "fixtures"
CAPTURES = json.loads((FIXTURES / "example_query_contexts_7.0.0rc3.json").read_text())["charts"]
CONTROLS = json.loads((FIXTURES / "ui_controls_7.0.0rc3.json").read_text())


def read_chart(params: dict, viz_type: str | None = None) -> Chart:
    """A chart as read from Superset (GET /chart/{id}) with these params."""
    viz_type = viz_type or params["viz_type"]
    return Chart.for_viz_type(viz_type).from_json({
        "id": 1, "slice_name": "c", "viz_type": viz_type, "datasource_id": 1, "datasource_type": "table",
        "params": json.dumps({"datasource": "1__table", "viz_type": viz_type, **params}), "query_context": None})


def queries(context: dict) -> list[dict]:
    return [{key: value for key, value in portable(query).items() if key != "url_params"}
            for query in context["queries"]]


def test_controls_are_the_captured_ones():
    assert PROBED_KEYS == set(CONTROLS["probed"])
    assert {viz: sorted(keys) for viz, keys in QUERY_CONTROLS.items()} == CONTROLS["controls"]


@pytest.mark.parametrize("uuid", sorted(CAPTURES), ids=lambda uuid: f"{CAPTURES[uuid]['viz_type']}-{uuid[:8]}")
def test_example_chart_builds_the_queries_of_explore(uuid):
    capture = CAPTURES[uuid]
    chart = read_chart(copy.deepcopy(capture["params"]), capture["viz_type"])
    chart._dataset_time = DatasetTime(tuple(capture["dataset_time"]["columns"]), capture["dataset_time"]["main"])

    assert queries(chart.ui_query_context()) == queries(capture["query_context"])


def test_form_data_of_the_context_stays_the_stored_params():
    params = {"metric": "count", "groupby": ["a"], "since": "2000-01-01", "until": "now", "limit": 5}
    chart = read_chart({**params, "viz_type": "pie"})

    context = chart.ui_query_context()

    assert {key: context["form_data"][key] for key in params} == params
    assert {"since", "until", "time_range", "series_limit"} & set(context["queries"][0]) == {"series_limit"}


def test_legacy_since_until_become_the_time_range():
    """Issue #23: the stale range was sent instead of since/until (superset/legacy.py update_time_range); the range
    applies to the time filter of the chart (merge_extra_filters, superset/utils/core.py)."""
    time_filter = {"clause": "WHERE", "subject": "year", "operator": "TEMPORAL_RANGE", "comparator": "2014 : 2015",
                   "expressionType": "SIMPLE"}
    chart = read_chart({"viz_type": "treemap_v2", "metric": "count", "groupby": ["a"], "time_range": "Last year",
                        "since": "1960-01-01", "until": "now", "adhoc_filters": [time_filter]})

    query = chart.ui_query_context()["queries"][0]

    assert query["filters"] == [{"col": "year", "op": "TEMPORAL_RANGE", "val": "1960-01-01 : now"}]
    assert "time_range" not in query  # not a control of the treemap: Explore leaves it out


@pytest.mark.parametrize("params, key, expected", [
    ({"viz_type": "pie", "metric": "count", "groupby": ["a"]}, "orderby", [["count", False]]),  # sort_by_metric
    ({"viz_type": "table", "metrics": ["count"], "groupby": ["a"], "timeseries_limit_metric": "count"},
     "orderby", [["count", False]]),  # order_desc
    ({"viz_type": "table", "metrics": ["count"], "groupby": ["a"], "row_limit": None}, "row_limit", 10000),
])
def test_absent_or_null_controls_take_their_default(params, key, expected):
    """Issue #24: getControlState.ts gives the control default to a null or absent stored value."""
    assert read_chart(params).ui_query_context()["queries"][0][key] == expected


def test_box_plot_without_whiskers_gets_the_tukey_statistics():
    """Issue #24: without whiskerOptions the box plot returned the raw rows instead of the statistics."""
    chart = read_chart({"viz_type": "box_plot", "metrics": ["count"], "columns": ["a"], "groupby": ["b"]})

    assert chart.ui_query_context()["queries"][0]["post_processing"][0]["options"]["whisker_type"] == "tukey"


def test_stored_keys_that_are_not_controls_are_not_sent():
    """Issue #25: a leftover granularity_sqla became the query granularity (year read as epoch milliseconds), and a
    leftover limit the series limit of a chart without that control."""
    table = read_chart({"viz_type": "table", "metrics": ["count"], "groupby": ["year"], "granularity_sqla": "year"})
    pie = read_chart({"viz_type": "pie", "metric": "count", "groupby": ["a"], "limit": 25})

    assert "granularity" not in table.ui_query_context()["queries"][0]
    assert pie.ui_query_context()["queries"][0]["series_limit"] == 0


def test_legacy_time_column_becomes_the_x_axis():
    """Issue #26: xAxisMixin (mixins.tsx) moves granularity_sqla to the x axis; the query had __timestamp."""
    chart = read_chart({"viz_type": "echarts_timeseries_line", "metrics": ["count"], "groupby": [],
                        "granularity_sqla": "ds", "time_range": "No filter"})

    query = chart.ui_query_context()["queries"][0]

    assert query["columns"][0]["sqlExpression"] == "ds" and query["columns"][0]["columnType"] == "BASE_AXIS"
    assert "is_timeseries" not in query
    assert query["filters"] == [{"col": "ds", "op": "TEMPORAL_RANGE", "val": "No filter"}]


def test_controls_explore_takes_from_the_dataset():
    """The temporal lookup is recomputed from the dataset (issue #28, item 1) and the box plot takes its default
    temporal column; without the dataset the stored values are kept."""
    params = {"viz_type": "box_plot", "metrics": ["count"], "groupby": ["region"], "whiskerOptions": "Tukey",
              "temporal_columns_lookup": {"stale": True}}
    dataset = DatasetTime(columns=("day", "year"), main="year")

    explored = explore_form_data(params, {}, dataset)

    assert explored["temporal_columns_lookup"] == {"day": True, "year": True}
    assert explored["columns"] == ["year"]
    assert explore_form_data(params, {})["temporal_columns_lookup"] == {"stale": True}


def new_chart(viz_type: str) -> Chart:
    chart = Chart.for_viz_type(viz_type).instance(slice_name="new", datasource=DataSource(id=1, type="table"))
    chart.add_simple_metric("count")
    return chart


def time_filters(chart: Chart) -> list[dict]:
    return [f for f in json.loads(chart.to_json()["params"])["adhoc_filters"] if f.get("operator") == "TEMPORAL_RANGE"]


def test_chart_built_in_code_gets_the_default_time_filter_of_the_dataset():
    """Issue #22: as a new chart in the UI (datePickerInAdhocFilterMixin), so a dashboard time range applies."""
    chart = new_chart("pie")
    chart.add_simple_dimension("campus")

    chart.use_dataset_time(DatasetTime(columns=("day", "created"), main="created"))

    assert [{key: f[key] for key in ("clause", "subject", "operator", "comparator", "expressionType")}
            for f in time_filters(chart)] == [{"clause": "WHERE", "subject": "created", "operator": "TEMPORAL_RANGE",
                                               "comparator": "No filter", "expressionType": "SIMPLE"}]
    assert {"col": "created", "op": "TEMPORAL_RANGE", "val": "No filter"} in chart.ui_query_context()["queries"][0]["filters"]


def test_default_time_filter_keeps_the_legacy_time_column_and_range():
    """A chart built in code with granularity_sqla and time_range gets them as its time filter, as the UI does
    (datePickerInAdhocFilterMixin), not "No filter" on the dataset column: the query keeps the requested range."""
    chart = new_chart("pie")
    chart.add_simple_dimension("campus")
    chart.params.extra_fields.update(granularity_sqla="ds", time_range="Last week")
    legacy_since = new_chart("pie")
    legacy_since.add_simple_dimension("campus")
    legacy_since.params.extra_fields.update(granularity_sqla="ds", since="2026-01-01", until="2026-02-01")
    dataset = DatasetTime(columns=("ds", "created"), main="created")

    for each in (chart, legacy_since):
        each.use_dataset_time(dataset)

    assert [(f["subject"], f["comparator"]) for f in time_filters(chart)] == [("ds", "Last week")]
    assert {"col": "ds", "op": "TEMPORAL_RANGE", "val": "Last week"} in chart.ui_query_context()["queries"][0]["filters"]
    assert [(f["subject"], f["comparator"]) for f in time_filters(legacy_since)] == [("ds", "2026-01-01 : 2026-02-01")]


def test_default_time_filter_is_not_added_twice_nor_to_legacy_or_read_charts():
    with_filter = new_chart("pie")
    with_filter.add_simple_dimension("campus")
    with_filter.add_simple_filter("day", "Last week", operator=FilterOperatorType.TEMPORAL_RANGE)
    legacy = new_chart("cal_heatmap")
    read = read_chart({"viz_type": "pie", "metric": "count", "groupby": ["a"], "adhoc_filters": []})
    dataset = DatasetTime(columns=("day",))

    for chart in (with_filter, legacy, read):
        chart.use_dataset_time(dataset)

    assert [f["comparator"] for f in time_filters(with_filter)] == ["Last week"]
    assert time_filters(legacy) == []
    assert json.loads(read.to_json()["params"])["adhoc_filters"] == []



def test_new_time_comparison_and_resample_controls_reach_the_query():
    chart = read_chart({"viz_type": "echarts_timeseries_line", "x_axis": "day", "metrics": ["count"],
                        "time_compare": ["1 year ago"], "comparison_type": "values",
                        "time_compare_full_range": True, "resample_method": "asfreq", "resample_rule": "1D",
                        "resample_fill_time_range": True})
    chart._dataset_time = DatasetTime(("day",), "day")
    query = chart.ui_query_context()["queries"][0]
    assert query["time_compare_full_range"] is True
    resample = next(rule for rule in query["post_processing"] if rule["operation"] == "resample")
    assert resample["options"]["fill_time_range"] is True


def test_calendar_subdomain_is_a_captured_control_on_api_v1():
    chart = read_chart({"viz_type": "cal_heatmap", "granularity_sqla": "day", "metrics": ["count"],
                        "subdomain_granularity": "week", "time_range": "No filter"})
    assert chart.ui_query_context()["queries"][0]["extras"]["time_grain_sqla"] == "P1W"



def test_big_number_temporal_axis_defaults_to_the_dataset_without_overwriting_a_selected_axis():
    """7.0 BigNumberWithTrendline x_axis uses temporalColumnMixin/getTemporalColumns."""
    params = {"viz_type": "big_number", "metric": "count", "granularity": "legacy"}
    chart = read_chart(params)
    chart._dataset_time = DatasetTime(("first_day", "main_day"), "main_day")
    assert chart.explore_params()["x_axis"] == "main_day"
    selected = read_chart({**params, "x_axis": "first_day"})
    selected._dataset_time = chart._dataset_time
    assert selected.explore_params()["x_axis"] == "first_day"
