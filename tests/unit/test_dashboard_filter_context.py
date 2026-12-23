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
