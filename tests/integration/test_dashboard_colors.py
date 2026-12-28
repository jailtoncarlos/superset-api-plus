"""Color labels of saved charts and dashboards (client.dashboard_colors), from the chart data the real Superset
returns for the query the UI builds: the labels each plugin registers in the categorical color scale."""
from supersetapiplus.charts.types.time import TimeGrain
from supersetapiplus.dashboards.dashboards import Dashboard

from .conftest import new_chart, unique_name


def test_labels_of_saved_charts_come_from_their_data(client, dataset, cleanup, add_chart):
    pie, table = add_chart("pie"), add_chart("table")
    bars = new_chart("echarts_timeseries_bar", dataset)
    bars.set_x_axis("day")
    cleanup.chart(client.charts.add(bars))

    assert sorted(client.dashboard_colors.chart_labels(pie.id)) == ["North", "South"]
    assert sorted(client.dashboard_colors.chart_labels(bars)) == ["North", "South"]  # one series per campus
    assert client.dashboard_colors.chart_labels(table.id) is None


def test_a_chart_read_by_id_gets_the_query_explore_builds_with_the_dataset_temporal_columns(client, dataset,
                                                                                            cleanup):
    """Explore hides the time grain of a chart whose x axis is not temporal (the dataset's temporal columns say so):
    a chart read by id is queried without it, not with a time grain on a numeric x axis."""
    bars = new_chart("echarts_timeseries_bar", dataset)
    bars.set_x_axis("total")
    bars.params.time_grain_sqla = TimeGrain.DAY
    cleanup.chart(client.charts.add(bars))
    saved = client.charts.get(bars.id)

    assert sorted(client.dashboard_colors.chart_labels(saved)) == ["North", "South"]
    assert [column.get("timeGrain") for column in saved.ui_query_context()["queries"][0]["columns"]
            if isinstance(column, dict)] == [None]


def test_labels_of_a_dashboard_are_given_per_chart_that_registers_labels(client, cleanup, add_chart):
    pie, word_cloud, table = add_chart("pie"), add_chart("word_cloud"), add_chart("table")
    dashboard = Dashboard(dashboard_title=unique_name("dash"))
    cleanup.dashboard(client.dashboards.add(dashboard))
    for chart in (pie, word_cloud, table):
        client.charts.add_to_dashboard(chart, dashboard.id)

    labels = client.dashboard_colors.dashboard_labels(dashboard.id)
    assert {chart_id: sorted(chart_labels) for chart_id, chart_labels in labels.items()} == {
        pie.id: ["North", "South"], word_cloud.id: ["North", "South"]}


def test_label_color_table_is_stored_without_explicit_labels(client, cleanup, add_chart):
    pie = add_chart("pie")
    dashboard = Dashboard(dashboard_title=unique_name("colors"))
    dashboard.json_metadata.set_color_scheme("supersetColors")
    dashboard.json_metadata.label_colors = {"North": "#ff0000"}
    dashboard.set_label_colors_table({pie.id: ["North", "South"]})
    cleanup.dashboard(client.dashboards.add(dashboard))
    stored = client.dashboards.get(dashboard.id).json_metadata
    assert stored.map_label_colors == dashboard.json_metadata.map_label_colors
    assert stored.label_colors == {"North": "#ff0000"}
    assert "North" not in stored.map_label_colors


def test_viewer_does_not_store_colors_on_reload_or_after_all_tabs(client, cleanup, add_chart, chromium):
    """Exercise the frontend's color synchronization, with no dashboard write permission."""
    import os
    import uuid

    import pytest
    from playwright.sync_api import sync_playwright

    from supersetapiplus.exceptions import ForbiddenError
    from supersetapiplus.resources.security import Role

    from .conftest import URL, name_filter, new_client, only_test_stack

    if only_test_stack.args[0]:
        pytest.skip("creates a user: local test stack only")
    gamma = client.roles.find_one(name_filter("name", "Gamma"))
    role = Role(name=unique_name("color-viewer"))
    cleanup.role(client.roles.add(role))
    role.set_permissions(client.permissions.find_by_display_names(["all datasource access on all_datasource_access"]))
    username, password = unique_name("color-viewer"), f"Viewer-{uuid.uuid4().hex}!"
    user = client.post(client.join_urls(URL, "api/v1/security/users/"), json={
        "username": username, "password": password, "first_name": "Color", "last_name": "Viewer",
        "email": f"{username}@example.com", "active": True, "roles": [gamma.id, role.id]}).json()
    try:
        charts = [add_chart("pie"), add_chart("pie")]
        dashboard = Dashboard(dashboard_title=unique_name("color-tabs"), published=True)
        layout = dashboard.reset_layout()
        for index, chart in enumerate(charts):
            tab = layout.add_tab(f"Colors {index + 1}")
            layout.add_chart(chart, parent=layout.add_row(parent=tab), width=12, height=50)
        dashboard.json_metadata.set_color_scheme("supersetColors")
        dashboard.set_label_colors_table({chart.id: ["North", "South"] for chart in charts})
        cleanup.dashboard(client.dashboards.add(dashboard))
        client.dashboards.attach_charts(dashboard)
        viewer = new_client(username=username, password=password)
        with pytest.raises(ForbiddenError):
            viewer.put(client.join_urls(URL, f"api/v1/dashboard/{dashboard.id}/colors"), json={})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None)
            context = browser.new_context()
            context.add_cookies([{"name": name, "value": value, "url": URL}
                                for name, value in viewer.session.cookies.get_dict().items()])
            page = context.new_page()
            writes = []
            page.on("request", lambda request: writes.append(request.url)
                    if request.method == "PUT" and request.url.endswith(f"/dashboard/{dashboard.id}/colors") else None)
            page.goto(f"{URL}/superset/dashboard/{dashboard.id}/", wait_until="networkidle")
            page.locator("canvas").first.wait_for(state="visible")
            page.reload(wait_until="networkidle")
            page.locator("canvas").first.wait_for(state="visible")
            assert writes == []
            page.get_by_text("Colors 2", exact=True).click()
            page.wait_for_load_state("networkidle")
            page.reload(wait_until="networkidle")
            page.goto("about:blank")  # unload is when 6.1 persists its computed color table
            assert writes == []
            context.close()
            browser.close()
        assert client.dashboards.get(dashboard.id).json_metadata.map_label_colors == (
            dashboard.json_metadata.map_label_colors)
    finally:
        client.delete(client.join_urls(URL, "api/v1/security/users", user["id"]))
