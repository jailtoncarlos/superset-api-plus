"""The real7.0 compatibility PUT accepts and discards a managed flag."""

from supersetapiplus import Dashboard

from .conftest import unique_name


def test_dashboard_put_cannot_set_managed_flag(client, cleanup):
    dashboard = Dashboard(dashboard_title=unique_name("managed"))
    cleanup.dashboard(client.dashboards.add(dashboard))
    url = client.join_urls(client.dashboards.base_url, dashboard.id)
    client.put(url, json={"is_managed_externally": True})
    assert client.get(url).json()["result"]["is_managed_externally"] is False
