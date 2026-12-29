"""Capture the query_context the Superset frontend builds for each reference chart.

In the Superset UI the `query_context` is derived from the chart `params` by the plugin's
`buildQuery`. The example charts are stored with `query_context: null`, so the reference is taken
from the frontend itself: the script opens each chart of tests/fixtures/ui_references_<version>
in Explore with a headless browser and records the body of the `POST /api/v1/chart/data`
request. Instance-dependent values (datasource id) are removed, so the output is deterministic
for the same version and the same example charts.

Viz types without an example chart (handlebars) and controls the examples do not use (a formula annotation layer
on the scatter chart) are captured the same way on a chart the script creates with the fixed params in
CREATED_CHARTS on an example dataset (removed afterwards); the capture is named by the key.

On Superset 6.1, legacy plugins (`useLegacyApi`, e.g. cal_heatmap) do not call /api/v1/chart/data, and the examples have
no cal_heatmap. For them the script creates a chart with the fixed params in LEGACY_CHARTS on an example
dataset, saves it through Explore (Save, overwrite) and records the query_context of the PUT the frontend
sends (`saveModalActions` → `buildV1ChartDataPayload`); the chart is removed afterwards. On 7.0 the
calendar uses API v1 and is captured on opening, like other plugins.

Requires the test stack with the public examples (SUPERSET_LOAD_EXAMPLES=1) and Playwright
(`pip install playwright`; it uses the installed Chromium or `CHROME_PATH`).

Usage:
    SUPERSET_URL=... SUPERSET_USERNAME=... SUPERSET_PASSWORD=... \\
        python bin/scripts/extract_query_contexts.py 7.0.0rc3
"""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from supersetapiplus.client import SupersetClient  # noqa: E402
from supersetapiplus.query_string import QueryOperator, QueryStringFilter  # noqa: E402

CHART_DATA = "/api/v1/chart/data"
LEGACY_DATASET = "cleaned_sales_data"
# Legacy charts captured on save: viz_type -> params (controlPanel defaults of the plugin, Superset 6.1.0).
LEGACY_CHARTS = {
    "cal_heatmap": {
        "granularity_sqla": "order_date", "time_range": "No filter", "metrics": ["count"], "adhoc_filters": [],
        "domain_granularity": "month", "subdomain_granularity": "day", "linear_color_scheme": "blue_white_yellow",
        "cell_size": 10, "cell_padding": 2, "cell_radius": 0, "steps": 10, "y_axis_format": "SMART_NUMBER",
        "x_axis_time_format": "smart_date", "show_legend": True, "show_values": False, "show_metric_name": True,
    },
}
# Charts created and opened in Explore: capture name -> params (Superset 6.1.0 controls of the viz_type).
NO_TIME_FILTER = [{"clause": "WHERE", "comparator": "No filter", "expressionType": "SIMPLE",
                   "operator": "TEMPORAL_RANGE", "subject": "order_date"}]
# A formula annotation layer as the Explore annotation popover saves it (AnnotationLayer.tsx, applyAnnotation).
FORMULA_LAYER = {
    "name": "Upper limit", "annotationType": "FORMULA", "sourceType": "", "color": None, "opacity": "",
    "style": "dashed", "width": 2, "showMarkers": False, "hideLine": False, "overrides": {}, "show": True,
    "showLabel": True, "titleColumn": "", "descriptionColumns": [], "timeColumn": "", "intervalEndColumn": "",
    "value": "3000",
}
CREATED_CHARTS = {
    "handlebars": {
        "viz_type": "handlebars", "query_mode": "aggregate", "groupby": ["product_line"], "metrics": ["count"],
        "all_columns": [], "percent_metrics": [], "order_by_cols": [], "timeseries_limit_metric": "count",
        "order_desc": True, "row_limit": 10, "include_time": False, "show_totals": False,
        "adhoc_filters": NO_TIME_FILTER,
        "handlebarsTemplate": "<ul>{{#each data}}<li>{{product_line}}: {{count}}</li>{{/each}}</ul>",
    },
    "echarts_timeseries_scatter_formula_annotation": {
        "viz_type": "echarts_timeseries_scatter", "x_axis": "order_date", "time_grain_sqla": "P1M",
        "metrics": ["count"], "groupby": [], "adhoc_filters": NO_TIME_FILTER, "row_limit": 10000,
        "markerEnabled": True, "markerSize": 6, "annotation_layers": [FORMULA_LAYER],
    },
}
# Non-additive pivot rollups introduced in 7.0; public synthetic chart on cleaned_sales_data.
CREATED_CHARTS_7 = {
    "pivot_table_v2_non_additive": {
        "viz_type": "pivot_table_v2", "groupbyRows": ["country", "product_line"],
        "groupbyColumns": ["status"], "metrics": [{"expressionType": "SIMPLE", "aggregate": "AVG",
            "column": {"column_name": "sales", "type_generic": 0}, "label": "Average sales"}],
        "adhoc_filters": NO_TIME_FILTER, "rowTotals": True, "colTotals": True, "rowSubTotals": True,
        "colSubTotals": True, "showValuesAs": "actual", "transposePivot": False,
        "metricsLayout": "COLUMNS", "combineMetric": False, "row_limit": 10000,
    },
}


TIMEOUT_MS = 60_000


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def chart_id(client: SupersetClient, viz_type: str, title: str) -> int | None:
    query_filter = QueryStringFilter()
    query_filter.add("slice_name", QueryOperator.EQUAL, title)
    query_filter.add("viz_type", QueryOperator.EQUAL, viz_type)
    response = client.find(client.charts.base_url, query_filter, ["id"], page_size=2).json()
    return response["result"][0]["id"] if response["count"] == 1 else None


def scrub(value):
    """Removes instance-dependent ids: dataset column ids and the Explore url_params (slice_id)."""
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()
                if key != "url_params" and not (key == "id" and "column_name" in value)}
    return value


# form_data keys that identify the instance or the Explore session, not the chart.
INSTANCE_FORM_DATA = ("datasource", "slice_id", "dashboards", "url_params", "dashboardId")


def normalize(query_context: dict) -> dict:
    """Keeps the form_data given to buildQuery and what it produces, without instance ids."""
    form_data = {k: v for k, v in query_context["form_data"].items() if k not in INSTANCE_FORM_DATA}
    return {
        "form_data": scrub(form_data),
        "datasource": {"type": query_context["datasource"]["type"]},
        "queries": scrub(query_context["queries"]),
        "result_format": query_context.get("result_format"),
        "result_type": query_context.get("result_type"),
    }


def is_chart_data_of(request, pk: int) -> bool:
    """Only the request of this chart: a late request of the previous page must not be taken."""
    if CHART_DATA not in request.url or request.method != "POST" or not request.post_data:
        return False
    return json.loads(request.post_data).get("form_data", {}).get("slice_id") == pk


def capture(page, url: str, pk: int) -> dict:
    with page.expect_request(lambda r: is_chart_data_of(r, pk), timeout=TIMEOUT_MS) as info:
        page.goto(url)
    return json.loads(info.value.post_data)


def create_chart(client: SupersetClient, name: str, params: dict) -> int:
    """A chart with `params` on the example dataset, through the raw API (the library is not the reference)."""
    datasource = client.datasets.get_datasource(LEGACY_DATASET)
    params = {**params, "datasource": f"{datasource.id}__table"}
    return client.post(client.charts.base_url, json={
        "slice_name": f"superset-api-plus-reference-{name}", "viz_type": params["viz_type"],
        "datasource_id": datasource.id, "datasource_type": "table", "params": json.dumps(params)}).json()["id"]


def capture_created(client: SupersetClient, page, url: str, name: str, params: dict) -> dict:
    """Query context sent by Explore when it opens a chart created with `params`."""
    pk = create_chart(client, name, params)
    try:
        return capture(page, f"{url}/explore/?slice_id={pk}", pk)
    finally:
        client.charts.delete(pk)


def capture_on_save(client: SupersetClient, page, url: str, viz_type: str, params: dict) -> dict:
    """Query context sent by Explore when a legacy chart is saved."""
    pk = create_chart(client, viz_type, {"viz_type": viz_type, **params})
    try:
        page.goto(f"{url}/explore/?slice_id={pk}")
        page.wait_for_load_state("networkidle")
        page.click('[data-test="query-save-button"]')
        with page.expect_request(lambda r: r.method == "PUT" and f"/api/v1/chart/{pk}" in r.url,
                                 timeout=TIMEOUT_MS) as info:
            page.click('[data-test="btn-modal-save"]')
        return json.loads(json.loads(info.value.post_data)["query_context"])
    finally:
        client.charts.delete(pk)


def main(version: str) -> None:
    url = os.environ["SUPERSET_URL"].rstrip("/")
    client = SupersetClient(url, os.environ["SUPERSET_USERNAME"], os.environ["SUPERSET_PASSWORD"])
    client.enable_session_mode()
    references = ROOT / "tests" / "fixtures" / f"ui_references_{version}"
    target_dir = ROOT / "tests" / "fixtures" / f"ui_query_contexts_{version}"
    target_dir.mkdir(parents=True, exist_ok=True)

    index = json.loads((references / "INDEX.json").read_text())
    captured = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None)
        # The browser reuses the library's login session (cookie), avoiding the React login form.
        context = browser.new_context()
        context.add_cookies([{"name": c.name, "value": c.value, "url": url} for c in client.session.cookies])
        page = context.new_page()
        for viz_type, entry in sorted(index.items()):
            pk = chart_id(client, viz_type, entry["slice_name"])
            if pk is None:
                print(f"{viz_type}: chart '{entry['slice_name']}' not found - skipped", file=sys.stderr)
                continue
            write_json(target_dir / f"{viz_type}.json", normalize(capture(page, f"{url}/explore/?slice_id={pk}", pk)))
            captured[viz_type] = entry["slice_name"]
        for name, params in {**CREATED_CHARTS, **(CREATED_CHARTS_7 if version.startswith("7.") else {})}.items():
            write_json(target_dir / f"{name}.json", normalize(capture_created(client, page, url, name, params)))
            captured[name] = f"created and opened in Explore (params in CREATED_CHARTS, dataset {LEGACY_DATASET})"
        for viz_type, params in LEGACY_CHARTS.items():
            if int(version.split(".")[0]) >= 7:
                result = capture_created(client, page, url, viz_type, {"viz_type": viz_type, **params})
            else:
                result = capture_on_save(client, page, url, viz_type, params)
            write_json(target_dir / f"{viz_type}.json", normalize(result))
            captured[viz_type] = f"captured from Explore (params in LEGACY_CHARTS, dataset {LEGACY_DATASET})"
        browser.close()

    write_json(target_dir / "INDEX.json", captured)
    print(f"{len(captured)} query contexts in {target_dir}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1])
