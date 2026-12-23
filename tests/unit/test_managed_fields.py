"""Wire-compatible discarded7.0 field remains readable without being sent on update."""
import pytest

from supersetapiplus import Dashboard
from supersetapiplus.charts.table import TableChart
from supersetapiplus.resources.datasets import Dataset


@pytest.mark.parametrize("model", [Dashboard, TableChart, Dataset])
def test_managed_flag_is_preserved_but_excluded_from_update(model):
    assert "is_managed_externally" in model.POST_FIELDS
    assert "is_managed_externally" not in model.PUT_FIELDS
    read = model.from_json({"is_managed_externally": True})
    assert read.to_dict()["is_managed_externally"] is True
