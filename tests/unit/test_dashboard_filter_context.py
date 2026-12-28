"""Pure dashboard-context validation; filter execution is tested against real Superset."""
import pytest

from supersetapiplus.charts.charts import Charts
from supersetapiplus.dashboards.dashboards import Dashboard
from supersetapiplus.exceptions import ValidationError


@pytest.mark.parametrize("dashboard,dashboard_id", [(Dashboard(), None), (Dashboard(id=2), 3), (2, 3)])
def test_invalid_dashboard_context_is_rejected_before_http(dashboard, dashboard_id):
    repository = Charts.__new__(Charts)
    with pytest.raises(ValidationError):
        repository.get_chart_data(1, dashboard_id=dashboard_id, dashboard=dashboard)


@pytest.mark.parametrize("dashboard", [Dashboard(), Dashboard.from_json({"dashboard_title": "synthetic partial"}),
                                       Dashboard(id=None), Dashboard.from_json({"id": True}),
                                       Dashboard.from_json({"id": "1"}), False, True, 0, -1, "1", 1.5])
def test_invalid_context_identity_never_reaches_http(dashboard):
    from types import SimpleNamespace

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid dashboard context reached HTTP")

    repository = Charts.__new__(Charts)
    repository.client = SimpleNamespace(get=forbidden, join_urls=forbidden, base_url="https://synthetic.invalid/api/v1")
    with pytest.raises(ValidationError):
        repository.get_chart_data(1, dashboard=dashboard)


@pytest.mark.parametrize("dashboard", [None, 1, Dashboard(id=1)])
def test_positive_context_identity_passes_validation(dashboard):
    from types import SimpleNamespace

    class ReachedRequest(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedRequest

    repository = Charts.__new__(Charts)
    repository.client = SimpleNamespace(get=reached, join_urls=reached, base_url="https://synthetic.invalid/api/v1")
    with pytest.raises(ReachedRequest):
        repository.get_chart_data(1, dashboard=dashboard)


@pytest.mark.parametrize("dashboard,expected", [(2, 2), (Dashboard(id=2), 2), (None, None)])
def test_the_dashboard_whose_filters_apply_is_sent_to_the_server(dashboard, expected):
    from types import SimpleNamespace

    requests = []

    def get(url, params=None):
        requests.append((url, params))
        return SimpleNamespace(json=lambda: {"result": [{"data": []}] if params else {"viz_type": "table"}})

    repository = Charts.__new__(Charts)
    repository.client = SimpleNamespace(get=get, base_url="https://synthetic.invalid/api/v1",
                                        join_urls=lambda *parts: "/".join(str(part).strip("/") for part in parts))
    assert repository.get_chart_data(1, dashboard=dashboard) == [{"data": []}]
    url, params = requests[-1]
    assert url.endswith("chart/1/data")
    assert params.get("filters_dashboard_id") == expected and ("filters_dashboard_id" in params) == bool(expected)
