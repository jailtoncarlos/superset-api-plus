"""Superset 7.0.0rc3 query contracts not exercised by the public example captures.

Expected values follow the frontend query helpers, plugin buildQuery functions and operators
at tag 7.0.0rc3 (c872f24), as cited in charts/build_query.py; no HTTP is involved.
"""
import pytest

from supersetapiplus.charts import build_query as bq


@pytest.mark.parametrize("kind", ["table", "query", "dataset", "sl_table", "saved_query", "semantic_view"])
def test_datasource_types_and_supplied_force_nonce(kind):
    context = bq.build_query_context({"datasource": f"7__{kind}", "force": True, "force_nonce": "refresh-one"})
    assert context["datasource"] == {"id": 7, "type": kind}
    assert context["force_nonce"] == "refresh-one"
    assert "force_nonce" not in bq.build_query_context({"datasource": f"7__{kind}"})


def test_semantic_view_series_limit_requires_grouping():
    plain = {"datasource": "7__semantic_view", "metrics": ["count"], "series_limit": 5}
    assert bq.build_query_context(plain)["queries"][0]["series_limit"] == 0
    grouped = {**plain, "series_columns": ["region"]}
    assert bq.build_query_context(grouped)["queries"][0]["series_limit"] == 5
    inferred = {**plain, "is_timeseries": True, "columns": ["day"]}
    assert bq.build_query_context(inferred, lambda base: [{**base, "is_timeseries": True}])["queries"][0][
        "series_limit"] == 5


def test_time_comparison_rename_matches_the_offset_suffix():
    fd = {"x_axis": "day", "metrics": ["1 year ago sales"], "time_compare": ["1 year ago", "2 years ago"],
          "comparison_type": "values"}
    operator = bq.rename_operator(fd, {"metrics": fd["metrics"]})
    assert operator["options"]["columns"] == {
        "1 year ago sales__1 year ago": "1 year ago", "1 year ago sales__2 years ago": "2 years ago"}


def test_resampling_can_fill_the_selected_time_range():
    fd = {"resample_method": "zerofill", "resample_rule": "1D", "resample_fill_time_range": True}
    assert bq.resample_operator(fd, {})["options"] == {
        "method": "asfreq", "rule": "1D", "fill_value": 0, "fill_time_range": True}


@pytest.mark.parametrize("axis,extras,panel,expected", [
    ({"sqlExpression": "day", "label": "day", "timeGrain": "P1M"}, "P1W", "P1Y", "P1M"),
    ("day", "P1W", "P1Y", "P1W"), ("day", None, "P1Y", "P1Y"), ("day", None, None, "P1D"),
])
def test_forecast_grain_uses_axis_then_query_then_panel_then_daily(axis, extras, panel, expected):
    fd = {"x_axis": axis, "forecastEnabled": True, "time_grain_sqla": panel}
    assert bq.prophet_operator(fd, {"extras": {"time_grain_sqla": extras}})["options"]["time_grain"] == expected


def test_histogram_having_supplies_the_required_aggregate():
    fd = {"datasource": "7__table", "column": "value", "adhoc_filters": [
        {"clause": "HAVING", "expressionType": "SQL", "sqlExpression": "COUNT(*) > 1"}]}
    query = bq.build_histogram(fd)["queries"][0]
    assert query["metrics"] == [{"expressionType": "SQL", "sqlExpression": "COUNT(*)", "label": "COUNT(*)"}]
    assert "metrics" not in bq.build_histogram({**fd, "adhoc_filters": []})["queries"][0]


def test_totals_override_only_simple_metrics_and_reapply_percent_contribution():
    simple = {"expressionType": "SIMPLE", "aggregate": "COUNT_DISTINCT", "column": {"column_name": "id"},
              "label": "users"}
    sql = {"expressionType": "SQL", "sqlExpression": "SUM(amount)", "label": "amount"}
    fd = {"datasource": "7__table", "viz_type": "table", "groupby": ["region"],
          "metrics": [simple, sql, "saved"], "percent_metrics": ["saved"], "show_totals": True,
          "totals_aggregate": "AVG", "query_mode": "aggregate"}
    main, totals = bq.build_table(fd)["queries"]
    assert main["metrics"][0]["aggregate"] == "COUNT_DISTINCT"
    assert totals["metrics"] == [{**simple, "aggregate": "AVG"}, sql, "saved"]
    assert totals["post_processing"] == [rule for rule in main["post_processing"]
                                         if rule["operation"] == "contribution"]


@pytest.mark.parametrize("limit,page,expected", [(5, 10, 5), (100, 10, 10), (0, 10, 10), (None, None, 0),
                                                 ("invalid", "invalid", 0)])
def test_first_server_page_is_capped_by_the_configured_limit(limit, page, expected):
    fd = {"datasource": "7__table", "viz_type": "table", "metrics": ["count"],
          "server_pagination": True, "server_page_length": page, "row_limit": limit}
    assert bq.build_table(fd)["queries"][0]["row_limit"] == expected



def test_word_cloud_can_disable_its_series_order():
    fd = {"datasource": "7__table", "metric": "count", "series": "word", "row_limit": 10,
          "sort_by_series": False, "sort_by_metric": True}
    assert bq.build_word_cloud(fd)["queries"][0]["orderby"] == [["count", False]]


def test_timeseries_full_comparison_range_and_operator_order():
    fd = {"datasource": "7__table", "x_axis": "day", "metrics": ["count"], "groupby": ["region"],
          "time_compare": ["1 year ago"], "comparison_type": "values", "time_compare_full_range": True,
          "contributionMode": "row"}
    query = bq.build_timeseries(fd)["queries"][0]
    assert query["time_compare_full_range"] is True
    operations = [rule["operation"] for rule in query["post_processing"]]
    assert operations.index("contribution") < operations.index("rename")
    assert bq.build_timeseries({**fd, "time_compare": []})["queries"][0]["time_compare_full_range"] is False


def test_mixed_queries_keep_series_limit_sort_fields():
    fd = {"datasource": "7__table", "x_axis": "day", "metrics": ["count"], "metrics_b": ["total"],
          "groupby": ["region"], "groupby_b": ["region"], "order_desc": True, "order_desc_b": False,
          "series_limit_metric": "count", "series_limit_metric_b": "total"}
    first, second = bq.build_mixed_timeseries(fd)["queries"]
    assert first["order_desc"] is True and second["order_desc"] is False
    assert first["series_limit_metric"] == "count" and second["series_limit_metric"] == "total"


def test_comparison_metric_controls_are_collected_in_order():
    query = bq.build_query_object({"left_metric": "sales", "right_metric": "profit"})
    assert query["metrics"] == ["sales", "profit"]



@pytest.mark.parametrize("transpose,expected", [(False, ["row", "column"]), (True, ["column", "row"])])
def test_pivot_leaf_columns_follow_the_frontend_axis_order(transpose, expected):
    fd = {"datasource": "7__table", "metrics": ["count"], "groupbyRows": ["row"],
          "groupbyColumns": ["column"], "transposePivot": transpose}
    assert bq.build_pivot_table_v2(fd)["queries"][0]["columns"] == expected


@pytest.mark.parametrize("limit,expected", [(5000, 5000), ("250", 250), (0, 0)])
def test_a_download_keeps_the_configured_row_limit_and_skips_the_page_size(limit, expected):
    fd = {"datasource": "7__table", "viz_type": "table", "metrics": ["count"], "result_format": "csv",
          "server_pagination": True, "server_page_length": 10, "row_limit": limit}
    queries = bq.build_table(fd)["queries"]
    assert [(query["row_limit"], query["row_offset"]) for query in queries] == [(expected, 0)]


def test_a_download_without_a_configured_limit_sends_none():
    fd = {"datasource": "7__table", "viz_type": "table", "metrics": ["count"], "result_format": "xlsx"}
    assert "row_limit" not in bq.build_table(fd)["queries"][0]


def test_an_unknown_datasource_type_becomes_a_table():
    assert bq.build_query_context({"datasource": "7__druid"})["datasource"] == {"id": 7, "type": "table"}
