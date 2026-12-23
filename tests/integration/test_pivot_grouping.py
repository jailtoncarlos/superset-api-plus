"""Real 7.0 non-additive pivot query replay on public examples."""
import copy
import json
from pathlib import Path

from supersetapiplus.charts.build_query import query_context_for
from supersetapiplus.charts.pivot_table_v2 import PivotTableV2Chart

from .conftest import unique_name


def test_saved_non_additive_pivot_matches_frontend_rollup_data(client, cleanup):
    reference = json.loads((Path(__file__).parents[1] / "fixtures/ui_query_contexts_7.0.0rc3" /
                            "pivot_table_v2_non_additive.json").read_text())
    datasource = client.datasets.get_datasource("cleaned_sales_data")
    form_data = {**reference["form_data"], "datasource": f"{datasource.id}__table"}
    derived = query_context_for(form_data)
    assert [{k: v for k, v in query.items() if k != "url_params"}
            for query in derived["queries"]] == reference["queries"]
    original = {**copy.deepcopy(reference), "datasource": {"id": datasource.id, "type": "table"},
                "form_data": form_data}
    expected = client.post(client.join_urls(client.charts.base_url, "data"), json=original).json()["result"]
    chart = PivotTableV2Chart.instance(slice_name=unique_name("pivot-rollups"), datasource=datasource)
    chart.params = chart.params.from_json(form_data)
    chart.derive_query_context()
    cleanup.chart(client.charts.add(chart))
    actual = client.charts.get_chart_data(chart.id)
    assert [result["data"] for result in actual] == [result["data"] for result in expected]
    assert any("country__superset_grouping" in row for row in actual[0]["data"])
    stored = client.charts.get(chart.id)
    assert stored.params.showValuesAs == "actual"
    assert "aggregateFunction" not in stored.params.to_dict()
