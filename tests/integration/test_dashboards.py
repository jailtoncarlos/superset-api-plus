"""Dashboards against the real Superset: writing, chart association, layout and native filters."""
import json
import warnings

import pytest

from supersetapiplus.charts.build_query import query_context_for
from supersetapiplus.charts.charts import Chart
from supersetapiplus.core.datasource import DataSource
from supersetapiplus.core.types import SubjectType
from supersetapiplus.dashboards.dashboards import Dashboard
from supersetapiplus.dashboards.layout.sizing import BarsContent, Layout, TableContent, calibrated_profile, estimate_table
from supersetapiplus.dashboards.native_filters import FilterType
from supersetapiplus.datasets import Dataset
from supersetapiplus.exceptions import (
    BadRequestError,
    DashboardValidationError,
    NodePositionValidationError,
    NotFound,
    NullQueryContextDatasourceWarning,
    ResourceNotFoundError,
    SizingError,
    SizingWarning,
    UnprocessableEntityError,
)
from supersetapiplus.query_string import QueryOperator
from supersetapiplus.resources.css_templates import CssTemplate

from .conftest import URL, name_filter, new_chart, unique_name
from .server_version import is_superset_7


@pytest.fixture
def add_dashboard(client, cleanup):
    def create(title: str | None = None) -> Dashboard:
        dashboard = Dashboard(dashboard_title=title or unique_name("dash"))
        cleanup.dashboard(client.dashboards.add(dashboard))
        return dashboard
    return create


def charts_named(client, prefix: str) -> int:
    return client.charts.count(name_filter("slice_name", prefix, QueryOperator.STARTS_WITH))


def test_dashboard_created_read_updated_and_deleted(client, add_dashboard):
    dashboard = add_dashboard()

    fetched = client.dashboards.get(dashboard.id)
    assert fetched.position_json.to_dict() == dashboard.position_json.to_dict()
    assert fetched.json_metadata.to_dict() == dashboard.json_metadata.to_dict()
    fetched.dashboard_title = f"{dashboard.dashboard_title}-changed"
    fetched.save()
    assert client.dashboards.get(dashboard.id).dashboard_title.endswith("-changed")

    assert client.dashboards.delete(dashboard.id) is True
    with pytest.raises(ResourceNotFoundError):
        client.dashboards.get(dashboard.id)


def test_add_to_dashboard_appends_and_does_not_duplicate(client, add_chart, add_dashboard):
    chart, first, second = add_chart(), add_dashboard(), add_dashboard()

    client.charts.add_to_dashboard(chart, first.id)
    client.charts.add_to_dashboard(chart, second.id)
    client.charts.add_to_dashboard(chart, second.id)

    assert sorted(client.charts.dashboard_ids(chart.id)) == sorted([first.id, second.id])


def test_attach_charts_associates_every_chart_in_the_layout(client, add_chart, add_dashboard):
    charts, dashboard = [add_chart(), add_chart("pie")], add_dashboard()
    tab = dashboard.position.add_tab("Tab")
    for chart in charts:
        dashboard.position.add_chart(chart, chart.slice_name, parent=tab)
    dashboard.save()

    assert client.dashboards.attach_charts(dashboard) == [c.id for c in charts]
    assert sorted(c.id for c in client.dashboards.get(dashboard.id).get_charts()) == sorted(c.id for c in charts)



@pytest.mark.parametrize("null_fields", [("id",), ("type",), ("id", "type")])
def test_saving_a_chart_read_with_a_null_query_context_datasource_repairs_the_dashboard_datasets(
        client, add_chart, add_dashboard, null_fields):
    """Issue #36: a chart whose stored query_context points to datasource id null (charts imported through Superset
    6.0.0rc1) makes the dashboard datasets endpoint fail; saved through the library, the chart is repaired."""
    chart, dashboard = add_chart(), add_dashboard()
    client.charts.add_to_dashboard(chart, dashboard.id)
    context = json.loads(client.get(client.charts.object_url(chart.id)).json()["result"]["query_context"])
    expected_context = json.loads(json.dumps(context))
    expected = client.charts.get_chart_data(chart.id)[0]["data"]
    for field in null_fields:
        context["datasource"][field] = None
    client.put(client.charts.object_url(chart.id), json={"query_context": json.dumps(context)})
    datasets_url = client.join_urls(client.dashboards.object_url(dashboard.id), "datasets")
    if is_superset_7(client):
        assert [item["id"] for item in client.get(datasets_url).json()["result"]] == [chart.datasource_id]
        url = client.join_urls(client.charts.object_url(chart.id), "data/")
        with pytest.raises(BadRequestError, match="Field may not be null") as failure:
            client.get(url)
        assert failure.value.response.status_code == 400
    else:
        with pytest.raises(UnprocessableEntityError):
            client.get(datasets_url)

    with pytest.warns(NullQueryContextDatasourceWarning):
        stored = client.charts.get(chart.id)
    assert stored.query_context.datasource.id == chart.datasource_id
    assert stored.query_context.datasource.type == chart.datasource_type
    stored.save()
    assert client.charts.get_chart_data(chart.id)[0]["data"] == expected
    saved = client.get(client.charts.object_url(chart.id)).json()["result"]
    assert json.loads(saved["query_context"]) == expected_context
    assert [item["id"] for item in client.get(datasets_url).json()["result"]] == [chart.datasource_id]

def test_add_chart_requires_a_saved_dashboard_before_creating_anything(client, dataset):
    dashboard = client.dashboards.get_base_object()(dashboard_title=unique_name("unsaved"))
    dashboard._factory = client.dashboards
    prefix = unique_name("orphan")

    with pytest.raises(DashboardValidationError):
        dashboard.add_chart(new_chart("table", dataset, prefix), "Title")
    assert charts_named(client, prefix) == 0


def test_charts_sized_from_their_content_are_stored_without_the_content(client, dataset, add_dashboard, cleanup):
    dashboard = add_dashboard()
    dashboard.position_json.sizing = "strict"
    chart = new_chart("table", dataset)
    content = TableContent(rows=6, labels=["North", "South", "East", "West", "Center", "Islands"], title="Campus")

    try:
        dashboard.add_chart(chart, "Campus", width=6, height="auto", content=content)
    finally:
        if chart.id:
            cleanup.chart(chart.id)
    dashboard.position_json.add_markdown("## Notes\n\nRows by campus.", width=6, height="auto")
    dashboard.save()

    stored = client.dashboards.get(dashboard.id)
    assert stored.position_json.to_dict() == dashboard.position_json.to_dict()
    [component] = stored.position_json.components_of_type("CHART")
    expected = estimate_table(content, calibrated_profile(), Layout(columns=6)).recommended_units
    assert component.meta["height"] == expected
    assert "North" not in json.dumps(stored.position_json.to_dict())

    # A height changed to one that cuts the content is refused before anything is sent.
    component = dashboard.position_json.components_of_type("CHART")[0]
    component.meta["height"] = 5
    with pytest.raises(SizingError):
        dashboard.save()
    assert client.dashboards.get(dashboard.id).position_json.components_of_type("CHART")[0].meta["height"] == expected


def test_sizing_check_of_a_saved_dashboard_reports_without_writing(client, dataset, add_dashboard, cleanup):
    dashboard = add_dashboard()
    table, bars = new_chart("table", dataset), new_chart("echarts_timeseries_bar", dataset)
    bars.params.groupby = bars.query_context.form_data.groupby = []  # the categories are the x axis
    bars.set_x_axis("campus")
    bars.params.orientation = bars.query_context.form_data.orientation = "horizontal"
    try:
        dashboard.add_chart(table, "Campus table", width=6, height=100)  # two rows: far too tall
        dashboard.add_chart(bars, "Campus bars", width=6, height="auto",
                            content=BarsContent(bars=2, labels=["North", "South"]))
    finally:
        for chart in (table, bars):
            if chart.id:
                cleanup.chart(chart.id)
    dashboard.position_json.add_markdown("## Notes\n\nTwo campuses.", width=12, height="auto")
    dashboard.save()
    before = client.get(client.join_urls(client.dashboards.base_url, dashboard.id)).json()["result"]

    with pytest.warns(SizingWarning, match="Campus table: height 100 leaves more empty space"):
        report = client.dashboard_sizing.check(dashboard.id)

    by_title = {item.title: item for item in report.components}
    assert [item.title for item in report.problems] == ["Campus table"]
    assert by_title["Campus table"].estimate.max_units < 100
    assert by_title["Campus bars"].problem is None and by_title["Campus bars"].shape == "horizontal_bars"
    assert sum(item.shape == "markdown" and item.problem is None for item in report.components) == 1
    after = client.get(client.join_urls(client.dashboards.base_url, dashboard.id)).json()["result"]
    assert (after["changed_on"], after["position_json"]) == (before["changed_on"], before["position_json"])

    adjusted = report.adjusted_layout()  # built without writing; applied here to a test dashboard
    table_id = by_title["Campus table"].component_id
    assert adjusted.components[table_id]["meta"]["height"] == by_title["Campus table"].estimate.recommended_units
    dashboard.position_json = adjusted
    dashboard.save()
    with warnings.catch_warnings():
        warnings.simplefilter("error", SizingWarning)
        assert client.dashboard_sizing.check(dashboard.id).problems == []


def test_content_that_does_not_match_the_chart_is_refused_before_creating_it(client, dataset, add_dashboard):
    dashboard = add_dashboard()
    prefix = unique_name("mismatch")

    with pytest.raises(NodePositionValidationError, match="BarsContent"):
        dashboard.add_chart(new_chart("table", dataset, prefix), "Title", height="auto", content=BarsContent(bars=3))
    assert charts_named(client, prefix) == 0


def test_add_chart_creates_places_and_associates(client, dataset, add_dashboard, cleanup):
    dashboard = add_dashboard()
    chart = new_chart("table", dataset)

    try:
        dashboard.add_chart(chart, "Title on the dashboard")
    finally:
        if chart.id:  # created even if a later step failed
            cleanup.chart(chart.id)
    dashboard.save()

    stored = client.dashboards.get(dashboard.id)
    assert stored.position_json.chart_ids() == [chart.id]
    assert client.charts.dashboard_ids(chart.id) == [dashboard.id]


def test_get_charts_tolerates_an_unmodeled_viz_type(client, add_chart, add_dashboard, unmodeled_chart):
    chart, dashboard = add_chart(), add_dashboard()
    for chart_id in (chart.id, unmodeled_chart):
        client.charts.add_to_dashboard(chart_id, dashboard.id)

    charts = {getattr(c, "id", None): c for c in client.dashboards.get(dashboard.id).get_charts()}

    assert type(charts[chart.id]).__name__ == "TableChart"
    assert type(charts[unmodeled_chart]).__name__ == "UnsupportedObject"


def test_delete_with_exclude_charts_removes_the_charts(client, add_chart, add_dashboard):
    chart, dashboard = add_chart(), add_dashboard()
    client.charts.add_to_dashboard(chart, dashboard.id)

    assert client.dashboards.get(dashboard.id).delete(exclude_charts=True) is True
    for factory, pk in ((client.dashboards, dashboard.id), (client.charts, chart.id)):
        with pytest.raises(ResourceNotFoundError):
            factory.get(pk)


def test_get_chart_data_checks_the_dashboard(client, add_chart, add_dashboard):
    chart, own, other = add_chart(), add_dashboard(), add_dashboard()
    client.charts.add_to_dashboard(chart, own.id)

    assert client.charts.get_chart_data(chart.id, dashboard_id=own.id)[0]["rowcount"] == 2
    with pytest.raises(NotFound):
        client.charts.get_chart_data(chart.id, dashboard_id=other.id)


def test_add_and_attach_validates_before_creating_the_chart(client, dataset):
    prefix = unique_name("orphan")

    with pytest.raises(DashboardValidationError):
        client.charts.add_and_attach_to_dashboard(new_chart("table", dataset, prefix), "Title")
    assert charts_named(client, prefix) == 0


def test_dashboard_layout_and_native_filters_are_stored_as_built(client, dataset, add_chart, add_dashboard):
    chart, dashboard = add_chart(), add_dashboard()
    pos = dashboard.reset_layout()
    tab = pos.add_tab("Overview", parent=pos.add_tabs())
    pos.add_markdown("## Section", parent=pos.add_row(parent=tab), height=None, width=12)
    pos.add_chart(chart, title="Renamed", parent=pos.add_row(parent=tab), width=6, id="CHART-main")
    meta = dashboard.json_metadata
    meta.clear_native_filters()
    meta.add_filter_divider("Section", "Filters of the section")
    parent = meta.add_native_filter("Campus", dataset, "campus")
    meta.add_native_filter("Campus again", dataset, "campus", parent=[parent], inverseSelection=True)
    dashboard.save()
    client.dashboards.attach_charts(dashboard)

    stored = client.dashboards.get(dashboard.id)
    assert stored.position_json.to_dict() == dashboard.position_json.to_dict()
    assert stored.json_metadata.native_filter_configuration == dashboard.json_metadata.native_filter_configuration
    assert stored.json_metadata.native_filter_configuration[1]["chartsInScope"] == [chart.id]
    assert [c.id for c in stored.get_charts()] == [chart.id]


def test_time_filter_without_dataset_and_chart_scoped_filter_are_stored(client, dataset, add_chart, add_dashboard):
    first, second, dashboard = add_chart(), add_chart("pie"), add_dashboard()
    pos = dashboard.reset_layout()
    row = pos.add_row()
    for chart in (first, second):
        pos.add_chart(chart, parent=row, width=6)
    meta = dashboard.json_metadata
    meta.clear_native_filters()
    meta.add_native_filter("Period", filter_type=FilterType.TIME)
    meta.add_native_filter("Campus", dataset, "campus", charts=[first])
    dashboard.save()

    client.dashboards.attach_charts(dashboard)
    period, campus = client.dashboards.get(dashboard.id).json_metadata.native_filter_configuration
    assert period["targets"] == [{}] and period["filterType"] == "filter_time"
    assert campus["scope"] == {"rootPath": ["ROOT_ID"], "excluded": [second.id]}
    assert campus["chartsInScope"] == [first.id]


def test_layout_built_by_the_presets_is_stored_and_read_back_without_loss(client, add_chart, add_dashboard):
    charts, dashboard = [add_chart() for _ in range(3)], add_dashboard()
    layout = dashboard.reset_layout()
    layout.add_chart_tabs({"Overview": charts[:2], "Details": charts[2:]}, columns=2)
    column = layout.add_column(parent=layout.find_tab("Details"), width=6)
    layout.add_markdown("## Notes", parent=column, width=6)
    dashboard.save()

    stored = client.dashboards.get(dashboard.id)
    assert stored.position_json.to_dict() == dashboard.position_json.to_dict()
    assert stored.position_json.problems() == []

    stored.position_json.remove_chart(charts[2])
    stored.save()
    assert client.dashboards.get(dashboard.id).position_json.chart_ids() == [charts[0].id, charts[1].id]


def test_default_value_of_a_select_filter_filters_the_charts_when_the_dashboard_opens(
        client, dataset, add_chart, add_dashboard):
    chart, dashboard = add_chart(), add_dashboard()
    dashboard.reset_layout().add_chart(chart, width=12)
    meta = dashboard.json_metadata
    meta.clear_native_filters()
    meta.add_native_filter("Campus", client.datasets.get(dataset.id), "campus", default_value=["North"])
    dashboard.save()
    client.dashboards.attach_charts(dashboard)

    (stored,) = client.dashboards.get(dashboard.id).json_metadata.native_filter_configuration
    assert stored["defaultDataMask"]["filterState"] == {"value": ["North"], "label": "North",
                                                        "excludeFilterValues": True}
    # The dashboard applies the data mask to each chart in scope as extra_form_data of its form data.
    form_data = {**client.charts.get(chart.id).params.to_dict(), "dashboardId": dashboard.id,
                 "extra_form_data": stored["defaultDataMask"]["extraFormData"]}
    (result,) = client.post(client.join_urls(client.charts.base_url, "data"),
                            json=query_context_for(form_data)).json()["result"]
    assert [row["campus"] for row in result["data"]] == ["North"]
    assert {"column": "campus"} in result["applied_filters"] and result["rejected_filters"] == []


def test_native_filter_problems_report_a_column_missing_from_a_chart_dataset(client, database, dataset, add_chart,
                                                                            add_dashboard, cleanup):
    other = Dataset(table_name=unique_name("ds-no-campus"), schema="public", sql="select 5 as total",
                    database_id=database.id)
    cleanup.dataset(client.datasets.add(other))
    foreign = Chart.get_class("table", "supersetapiplus.charts.table").instance(
        slice_name=unique_name("table"), datasource=DataSource(id=other.id, type="table"))
    foreign.add_simple_metric("count")
    cleanup.chart(client.charts.add(foreign))
    chart, dashboard = add_chart(), add_dashboard()
    row = dashboard.reset_layout().add_row()
    for placed in (chart, foreign):
        dashboard.position.add_chart(placed, parent=row, width=6)
    dashboard.json_metadata.clear_native_filters()
    dashboard.json_metadata.add_native_filter("Campus", dataset, "campus")
    dashboard.save()
    client.dashboards.attach_charts(dashboard)

    assert client.dashboard_charts.native_filter_problems(dashboard) == [
        f"Filter 'Campus': column 'campus' is not in dataset {other.id} of chart {foreign.id}; Superset drops the "
        "filter for that chart without an error (rejected_filters: not_in_datasource), so the chart is not filtered."]
    # What the message states, observed on the server: the chart data is computed, the filter rejected.
    form_data = {**client.charts.get(foreign.id).params.to_dict(),
                 "extra_form_data": {"filters": [{"col": "campus", "op": "IN", "val": ["North"]}]}}
    (result,) = client.post(client.join_urls(client.charts.base_url, "data"),
                            json=query_context_for(form_data)).json()["result"]
    assert result["rejected_filters"] == [{"column": "campus", "reason": "not_in_datasource"}]


def test_editors_are_saved_as_ids_and_read_as_objects(client, add_dashboard):
    me = client.get(client.join_urls(URL, "api/v1/me/")).json()["result"]["id"]
    mine = client.subjects.for_user(me).id
    dashboard = add_dashboard()
    dashboard.editors = [mine]
    dashboard.certified_by = "Data team"
    dashboard.save()

    stored = client.dashboards.get(dashboard.id)
    assert [e["id"] for e in stored.editors] == [mine] and stored.editors[0]["type"] == SubjectType.USER
    assert stored.certified_by == "Data team"
    stored.dashboard_title += "-saved-back"
    stored.save()  # editors read as objects are sent back as ids
    assert [e["id"] for e in client.dashboards.get(dashboard.id).editors] == [mine]


def test_copy_and_delete_many(client, add_chart, add_dashboard, cleanup):
    chart, dashboard = add_chart(), add_dashboard()
    client.charts.add_to_dashboard(chart, dashboard.id)

    copy_id = cleanup.dashboard(client.dashboards.copy(dashboard, dashboard_title=f"{dashboard.dashboard_title}-copy"))
    copy = client.dashboards.get(copy_id)
    assert copy.dashboard_title.endswith("-copy") and copy_id != dashboard.id
    assert [c.id for c in copy.get_charts()] == [chart.id], "without duplicate_slices the copy shows the same charts"

    assert client.dashboards.delete_many([dashboard.id, copy_id]) is True
    for pk in (dashboard.id, copy_id):
        with pytest.raises(ResourceNotFoundError):
            client.dashboards.get(pk)


def test_dashboard_charts_service_associates_and_places(client, add_chart, add_dashboard):
    chart, dashboard = add_chart(), add_dashboard()

    client.dashboard_charts.add_chart(dashboard, chart, title="Via service", width=6)
    dashboard.save()

    stored = client.dashboards.get(dashboard.id)
    assert stored.position_json.chart_ids() == [chart.id]
    assert client.charts.dashboard_ids(chart.id) == [dashboard.id]


def test_css_template_created_found_by_name_updated_and_applied_to_a_dashboard(client, add_dashboard, cleanup):
    name = unique_name("css")
    template = CssTemplate(template_name=name, css=".dashboard-header { color: #2f5233; }")
    cleanup.css_template(client.css_templates.add(template))

    found = client.css_templates.find_one(name_filter("template_name", name))
    assert (found.id, found.css) == (template.id, template.css)
    found.css += "\n.chart-header { font-weight: bold; }"
    found.save()
    stored = client.css_templates.get(template.id)
    assert stored.css.endswith("font-weight: bold; }")

    dashboard = add_dashboard()
    dashboard.css = stored.css
    dashboard.save()
    assert client.dashboards.get(dashboard.id).css == stored.css


def test_browser_check_reports_what_the_dashboard_shows(client, dataset, add_dashboard, cleanup, chromium):
    """client.dashboard_sizing.check_in_browser on each viewport of the profile: a table sized to its content and a
    short markdown block pass; a table far too tall leaves empty space; markdown taller than its block scrolls,
    unless it scrolls by design. Nothing is written."""
    dashboard = add_dashboard()
    sized, tall = new_chart("table", dataset), new_chart("table", dataset)
    try:
        dashboard.add_chart(sized, "Sized table", width=12, height="auto", content=TableContent(rows=2))
        dashboard.add_chart(tall, "Tall table", width=6, height=100)
    finally:
        for chart in (sized, tall):
            if chart.id:
                cleanup.chart(chart.id)
    note = dashboard.position_json.add_markdown("## Notes\n\nTwo campuses.", width=12, height="auto")
    long = dashboard.position_json.add_markdown("## Long\n\n" + "A line of text that goes on. " * 80, width=4,
                                                height=20)
    dashboard.save()
    before = client.get(client.join_urls(client.dashboards.base_url, dashboard.id)).json()["result"]

    report = client.dashboard_sizing.check_in_browser(dashboard.id)

    profile = calibrated_profile()
    assert {item.viewport for item in report.components} == set(profile.viewports)
    by_title = {}
    for item in report.components:
        by_title.setdefault(item.title, []).append(item)
    assert all(item.shown and item.problems == () for item in by_title["Sized table"] + by_title[f"markdown {note.id}"]), report.summary()
    assert all("empty below the content" in " ".join(item.problems) for item in by_title["Tall table"])
    assert all(item.problems == ("the content scrolls",) for item in by_title[f"markdown {long.id}"])
    tolerated = client.dashboard_sizing.check_in_browser(dashboard.id, scrolls={long.id})
    assert not any(item.component_id == long.id and item.problems for item in tolerated.components)
    after = client.get(client.join_urls(client.dashboards.base_url, dashboard.id)).json()["result"]
    assert (after["changed_on"], after["position_json"]) == (before["changed_on"], before["position_json"])


def test_browser_check_of_a_dashboard_with_only_markdown(client, add_dashboard, chromium):
    """Markdown blocks are not always inside a chart holder: a dashboard with only markdown is measured."""
    dashboard = add_dashboard()
    note = dashboard.position_json.add_markdown("## Notes\n\nOnly text here.", width=6, height="auto")
    dashboard.save()

    report = client.dashboard_sizing.check_in_browser(dashboard.id)

    assert [(item.component_id, item.shown, item.problems) for item in report.components] == [
        (note.id, True, ())] * len(calibrated_profile().viewports)


def test_browser_check_tells_apart_a_chart_placed_in_a_closed_and_an_open_tab(client, dataset, add_dashboard,
                                                                              cleanup, chromium):
    """The same chart in a closed tab (earlier in the layout) and in an open one: the hidden placement is reported
    not shown and the drawn one measured; Superset draws only the first tab of each tab group."""
    dashboard = add_dashboard()
    chart = new_chart("table", dataset)
    cleanup.chart(client.charts.add(chart))
    layout = dashboard.position_json
    first = layout.add_tabs()
    layout.add_markdown("## Open tab", parent=layout.add_tab("Open", parent=first), width=6, height=20)
    hidden = layout.add_chart(chart, "Table", parent=layout.add_row(parent=layout.add_tab("Closed", parent=first)),
                              width=6, height=40)
    shown = layout.add_chart(chart, "Table", parent=layout.add_row(parent=layout.add_tab("Open", parent=layout.add_tabs())),
                             width=6, height=40)
    dashboard.save()
    client.dashboards.attach_charts(client.dashboards.get(dashboard.id))

    report = client.dashboard_sizing.check_in_browser(dashboard.id)

    for item in report.components:
        if item.component_id == hidden.id:
            assert not item.shown
        elif item.component_id == shown.id:
            assert item.shown and item.scrolls is False


def test_dashboard_context_applies_static_defaults_and_reports_scoped_filters(client, dataset, add_chart, add_dashboard):
    first, second, dashboard = add_chart(), add_chart(), add_dashboard()
    row = dashboard.reset_layout().add_row()
    for chart in (first, second):
        dashboard.position_json.add_chart(chart, parent=row, width=6)
    selected = dashboard.json_metadata.add_native_filter("Selected campus", dataset, "campus",
                                                          charts=[first], default_value=["North"])
    unset = dashboard.json_metadata.add_native_filter("No default", dataset, "campus", charts=[first])
    dashboard.save()
    client.dashboards.attach_charts(dashboard)
    read = client.dashboards.get(dashboard.id)
    filters = {item["id"]: item for item in read.json_metadata.native_filter_configuration}
    assert filters[selected.id]["chartsInScope"] == [first.id]
    assert filters[unset.id]["chartsInScope"] == [first.id]
    url = client.join_urls(client.charts.base_url, first.id, "data/")
    response = client.get(url, params={"filters_dashboard_id": dashboard.id, "format": "json", "type": "full"}).json()
    statuses = {item["id"]: item["status"] for item in response["dashboard_filters"]["filters"]}
    assert statuses == {selected.id: "applied", unset.id: "not_applied"}
    for context in (dashboard, dashboard.id):
        actual = client.charts.get_chart_data(first.id, dashboard=context)
        assert [item["data"] for item in actual] == [item["data"] for item in response["result"]]
        assert {row["campus"] for row in actual[0]["data"]} == {"North"}
    unfiltered = client.charts.get_chart_data(first.id)
    assert {row["campus"] for row in unfiltered[0]["data"]} == {"North", "South"}
    outside = client.get(client.join_urls(client.charts.base_url, second.id, "data/"),
                         params={"filters_dashboard_id": dashboard.id}).json()
    assert outside["dashboard_filters"]["filters"] == []
