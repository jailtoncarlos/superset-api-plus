"""Pure additive7 serialization; server behavior is checked against the real stack."""
import pytest

from supersetapiplus import Dashboard
from supersetapiplus.charts.table import TableChart
from supersetapiplus.dashboards.metadata import Metadata
from supersetapiplus.resources.datasets import Dataset


@pytest.mark.parametrize("model,payload", [
    (Dashboard, {"uuid": "synthetic-uuid", "description": "Synthetic description"}),
    (Dataset, {"uuid": "synthetic-uuid", "currency_code_column": "currency"}),
    (TableChart, {"uuid": "synthetic-uuid", "normalization_changes": [{"changed": "synthetic"}]}),
])
def test_additive_fields_round_trip_without_changing_absence_or_null(model, payload):
    read = model.from_json(payload).to_dict()
    assert {key: read[key] for key in payload} == payload
    nulls = dict.fromkeys(payload)
    read_nulls = model.from_json(nulls).to_dict()
    assert {key: read_nulls[key] for key in payload} == nulls
    assert not set(payload) & set(model.from_json({}).to_dict())


def test_new_metadata_defaults_do_not_modify_legacy_metadata_read_back():
    new = Metadata().to_dict()
    assert new["expand_all_slices"] is False
    assert new["map_label_colors"] == {}
    assert "filter_scopes" not in new
    original = {"filter_scopes": {"legacy": "scope"}, "custom": 17}
    assert Metadata.from_json(original).to_dict() == original


def test_dashboard_async_mode_choices_are_extracted_from_backend_validation():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[2] / "bin/scripts/extract_superset_enums.py"
    spec = importlib.util.spec_from_file_location("extract_enums", path)
    extractor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extractor)
    source = 'async_mode = fields.Str(\n validate=OneOf(["default", "force_on", "force_off"]),\n    )'
    assert extractor.metadata_async_modes(source) == ["default", "force_on", "force_off"]
    with pytest.raises(ValueError):
        extractor.metadata_async_modes("async_mode = fields.Str()")
