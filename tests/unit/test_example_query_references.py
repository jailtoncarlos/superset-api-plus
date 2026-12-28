"""Reference rebinding, drift detection and the replay harness's narrow timeout boundary.

Network timeouts are injected only to test exception routing: the server cannot produce them
reliably for unrelated operations. Server data/payload behavior is checked by real integration tests.
"""
import copy
import json

import pytest

from tests.integration.test_examples.references import params_fingerprint, reference_context


@pytest.fixture
def source():
    return {"id": 7, "uuid": "example-table", "slice_name": "Table", "viz_type": "table",
            "datasource_id": 42, "datasource_type": "table",
            "params": json.dumps({"datasource": "99__table", "metrics": ["count"], "slice_id": 7})}


@pytest.fixture
def captures(source):
    return {source["uuid"]: {"slice_name": "Table", "viz_type": "table",
                             "params_sha256": params_fingerprint(source),
                             "query_context": {"datasource": {"type": "table"},
                                               "form_data": {"metrics": ["count"]},
                                               "queries": [{"metrics": ["count"], "filters": [
                                                   {"col": "region", "op": "==", "val": "North"}]}]}}}


def test_rebinding_keeps_the_frontend_query_and_does_not_mutate_the_capture(source, captures):
    before = copy.deepcopy(captures)

    context = reference_context(source, captures)

    assert context["datasource"] == {"id": 42, "type": "table"}
    assert context["form_data"]["datasource"] == "42__table"
    assert "slice_id" not in context["form_data"]
    assert context["queries"] == before["example-table"]["query_context"]["queries"]
    context["queries"][0]["filters"].clear()
    assert captures == before


def test_another_chart_of_the_same_type_cannot_reuse_the_reference(source, captures):
    source["uuid"] = "another-table"

    with pytest.raises(AssertionError, match="No frontend query capture"):
        reference_context(source, captures)


def test_changed_metrics_require_a_new_frontend_capture(source, captures):
    source["params"] = json.dumps({"metrics": ["sum__sales"]})

    with pytest.raises(AssertionError, match="Stale frontend query capture"):
        reference_context(source, captures)


def test_capture_fingerprint_is_portable_between_test_stacks(source, captures):
    source["params"] = json.dumps({"datasource": "101__table", "metrics": ["count"],
                                   "slice_id": 88, "dashboards": [12], "url_params": {"foo": "bar"}})

    assert reference_context(source, captures)["queries"][0]["metrics"] == ["count"]



def test_only_the_identified_original_post_promotes_its_timeout(source, captures):
    """Inject a nondeterministic network timeout without guessing any server response or payload schema."""
    from types import SimpleNamespace

    from requests.exceptions import ReadTimeout

    from tests.integration.test_examples.checks import original_chart_result
    from tests.integration.test_examples.references import SLOW_ORIGINAL_QUERY_UUID, OriginalFrontendQueryTimeout

    def timeout(*args, **kwargs):
        raise ReadTimeout("synthetic read deadline")

    client = SimpleNamespace(charts=SimpleNamespace(base_url="https://superset.example/api/v1/chart"),
                             join_urls=lambda *parts: "/".join(parts), post=timeout)
    with pytest.raises(ReadTimeout):
        original_chart_result(client, source, captures)
    entry = captures[source["uuid"]]
    source["uuid"] = SLOW_ORIGINAL_QUERY_UUID
    with pytest.raises(OriginalFrontendQueryTimeout):
        original_chart_result(client, source, {source["uuid"]: entry})


@pytest.mark.parametrize("site", ["lookup", "sdk_copy_query"])
def test_replay_timeouts_outside_the_original_post_are_not_expected(site, source, monkeypatch, tmp_path):
    """The strict known-gap exception must never hide failures before/after the original request."""
    from types import SimpleNamespace

    from requests.exceptions import ReadTimeout

    from tests.integration.test_examples import checks
    from tests.integration.test_examples.references import SLOW_ORIGINAL_QUERY_UUID

    def timeout(*args, **kwargs):
        raise ReadTimeout("synthetic read deadline")

    source["uuid"] = SLOW_ORIGINAL_QUERY_UUID
    capture_file = tmp_path / "captures.json"
    capture_file.write_text(json.dumps({"charts": {}}))
    monkeypatch.setattr(checks, "QUERY_CAPTURES", capture_file)
    monkeypatch.setattr(checks, "stored", timeout if site == "lookup" else lambda *args: source)
    monkeypatch.setattr(checks, "original_chart_result", lambda *args: [{"data": []}])
    client = SimpleNamespace(charts=SimpleNamespace(get_chart_data=timeout))
    with pytest.raises(ReadTimeout):
        checks.ExampleDashboardChecks().test_chart_copies_keep_the_params_and_return_the_data_of_the_original(
            client, {1: SimpleNamespace(viz_type="table")}, {1: 2})



@pytest.mark.parametrize("failure", ["prior_data", "prior_params", "current_params"])
def test_an_eligible_later_timeout_cannot_hide_replay_differences(failure, monkeypatch, tmp_path):
    """A complete earlier chart and the current parameter comparison must fail before timeout escape."""
    from types import SimpleNamespace

    from tests.integration.test_examples import checks
    from tests.integration.test_examples.references import SLOW_ORIGINAL_QUERY_UUID, OriginalFrontendQueryTimeout

    params = json.dumps({"metrics": ["count"]})
    original = {1: {"uuid": "earlier-chart", "params": params},
                2: {"uuid": SLOW_ORIGINAL_QUERY_UUID, "params": params}}
    copies = {101: dict(original[1]), 102: dict(original[2])}
    if failure in ("prior_params", "current_params"):
        copies[101 if failure == "prior_params" else 102]["params"] = json.dumps({"metrics": ["different"]})
    calls = []

    def original_result(client, source, captures):
        calls.append(source["uuid"])
        if source["uuid"] == SLOW_ORIGINAL_QUERY_UUID:
            raise OriginalFrontendQueryTimeout("synthetic eligible original timeout")
        return [{"data": [{"value": 1}]}]

    capture_file = tmp_path / "captures.json"
    capture_file.write_text(json.dumps({"charts": {}}))
    monkeypatch.setattr(checks, "QUERY_CAPTURES", capture_file)
    monkeypatch.setattr(checks, "stored", lambda client, repository, pk: {**original, **copies}[pk])
    monkeypatch.setattr(checks, "original_chart_result", original_result)
    client = SimpleNamespace(charts=SimpleNamespace(get_chart_data=lambda pk: [
        {"data": [{"value": 2 if failure == "prior_data" else 1}]}]))
    modeled = {1: SimpleNamespace(viz_type="table"), 2: SimpleNamespace(viz_type="echarts_area")}
    with pytest.raises(AssertionError):
        checks.ExampleDashboardChecks().test_chart_copies_keep_the_params_and_return_the_data_of_the_original(
            client, modeled, {1: 101, 2: 102})
    assert SLOW_ORIGINAL_QUERY_UUID not in calls
