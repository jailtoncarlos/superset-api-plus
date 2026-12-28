"""Pure additive7 serialization, and which uuid add() sends (a stand-in client, no HTTP); server behavior is checked
against the real stack in tests/integration/test_additive_fields.py."""
from types import SimpleNamespace

import pytest

from supersetapiplus import Dashboard
from supersetapiplus.charts.charts import Charts
from supersetapiplus.charts.table import TableChart
from supersetapiplus.dashboards.dashboards import Dashboards
from supersetapiplus.dashboards.metadata import Metadata
from supersetapiplus.resources.datasets import Dataset, Datasets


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


class FakeClient:
    """Records what add() sends and answers with a new id and uuid, as POST does on Superset 7.0."""
    subjects = None

    def __init__(self):
        self.sent = []

    base_url = "http://superset.test/api/v1"

    @staticmethod
    def join_urls(*args):
        return "/".join(str(arg).strip("/") for arg in args)

    def post(self, url, json):
        self.sent.append(json)
        number = len(self.sent)
        return SimpleNamespace(json=lambda: {"id": number, "uuid": json.get("uuid") or f"created-{number}"})


@pytest.mark.parametrize("model,repository", [(Dashboard, Dashboards), (Dataset, Datasets), (TableChart, Charts)])
def test_adding_a_read_object_does_not_send_the_uuid_of_the_original(model, repository):
    client = FakeClient()
    copy = model.from_json({"id": 7, "uuid": "original"})
    copy.id = None  # clearing only the id, as before 7.0
    assert repository(client).add(copy) == 1
    assert "uuid" not in client.sent[0]
    assert copy.uuid == "created-1"
    repository(client).add(copy)  # what was just created is stored too: adding it again is another copy
    assert "uuid" not in client.sent[1] and copy.uuid == "created-2"
    assert copy.to_json(columns=list(model.PUT_FIELDS))["uuid"] == "created-2"  # an update keeps the identity


@pytest.mark.parametrize("model,repository", [(Dashboard, Dashboards), (Dataset, Datasets), (TableChart, Charts)])
def test_a_uuid_assigned_in_the_code_is_sent(model, repository):
    client = FakeClient()
    read = model.from_json({"id": 7, "uuid": "original"})
    read.uuid = "chosen"
    repository(client).add(read)
    again = model.from_json({"id": 7, "uuid": "original"})
    again.uuid = "original"
    repository(client).add(again)
    assert [payload["uuid"] for payload in client.sent] == ["chosen", "original"]
