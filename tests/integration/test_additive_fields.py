"""Superset 7 additive fields and POST UUID identity against the real server."""
from uuid import uuid4

import pytest

from supersetapiplus import Dashboard
from supersetapiplus.charts.table import TableChart
from supersetapiplus.resources.datasets import Dataset

from .conftest import unique_name


def test_dataset_currency_column_template_params_and_post_uuid(client, database, cleanup):
    requested_uuid = str(uuid4())
    dataset = Dataset(table_name=unique_name("currency"), database_id=database.id, schema="public",
                      sql="SELECT 'USD' AS currency, 7 AS value", currency_code_column="currency",
                      template_params='{"region":"synthetic"}', uuid=requested_uuid)
    cleanup.dataset(client.datasets.add(dataset))
    assert dataset.uuid == requested_uuid
    fetched = client.datasets.get(dataset.id)
    assert fetched.uuid == requested_uuid
    assert fetched.currency_code_column == "currency"
    assert fetched.template_params == '{"region":"synthetic"}'
    fetched.currency_code_column = "value"
    fetched.save()
    assert client.datasets.get(dataset.id).currency_code_column == "value"


def test_dashboard_description_and_post_uuid_are_kept_on_update(client, cleanup):
    dashboard = Dashboard(dashboard_title=unique_name("description"), description="Synthetic description")
    cleanup.dashboard(client.dashboards.add(dashboard))
    assert dashboard.uuid
    fetched = client.dashboards.get(dashboard.id)
    assert fetched.uuid == dashboard.uuid
    assert fetched.description == "Synthetic description"
    fetched.description = "Updated synthetic description"
    fetched.save()
    assert client.dashboards.get(dashboard.id).description == fetched.description


@pytest.mark.parametrize("explicit", [False, True])
def test_chart_post_returns_uuid_and_keeps_explicit_identity(client, dataset, cleanup, explicit):
    chart = TableChart.instance(slice_name=unique_name("uuid"), datasource=client.datasets.get_datasource(dataset.table_name))
    chart.add_simple_metric("count")
    chart.uuid = str(uuid4()) if explicit else None
    expected = chart.uuid
    cleanup.chart(client.charts.add(chart))
    assert chart.uuid
    if explicit:
        assert chart.uuid == expected
    assert client.charts.get(chart.id).uuid == chart.uuid


def test_adding_a_read_chart_and_dashboard_creates_copies_with_their_own_uuid(client, dataset, cleanup):
    chart = TableChart.instance(slice_name=unique_name("original"), datasource=client.datasets.get_datasource(dataset.table_name))
    chart.add_simple_metric("count")
    cleanup.chart(client.charts.add(chart))
    copy = client.charts.get(chart.id)
    copy.id, copy.slice_name = None, unique_name("copy")
    cleanup.chart(client.charts.add(copy))
    dashboard = Dashboard(dashboard_title=unique_name("original"))
    cleanup.dashboard(client.dashboards.add(dashboard))
    dashboard_copy = client.dashboards.get(dashboard.id)
    dashboard_copy.id, dashboard_copy.dashboard_title = None, unique_name("copy")
    cleanup.dashboard(client.dashboards.add(dashboard_copy))
    for original, copied, repository in ((chart, copy, client.charts), (dashboard, dashboard_copy, client.dashboards)):
        assert copied.id != original.id and copied.uuid != original.uuid
        assert repository.get(copied.id).uuid == copied.uuid
        assert repository.get(original.id).uuid == original.uuid
