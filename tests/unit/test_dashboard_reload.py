"""Offline regression of the reload bookkeeping observed on the real 7.0 server.

The HTTP boundary only supplies the already-observed server structure; the integration
revocation test in test_editors.py verifies actual permissions on Superset.
"""
from types import SimpleNamespace

import pytest

from supersetapiplus.dashboards.dashboards import Dashboard, Dashboards
from supersetapiplus.resources.repository import _resolve_subject_aliases


@pytest.mark.parametrize("relation,alias", [("viewers", "roles"), ("editors", "owners")])
def test_dashboard_fetch_marks_server_relations_read_before_deprecated_alias_revocation(relation, alias):
    dashboard = Dashboard.from_json({"id": 1, "dashboard_title": "P", "position_json": "{}",
                                     "json_metadata": "{}", relation: [{"id": 201}]})
    result = {"id": 1, relation: [{"id": 201}, {"id": 202}]}
    client = SimpleNamespace(get=lambda url: SimpleNamespace(json=lambda: {"result": result}),
                             join_urls=lambda *parts: "/".join(str(part) for part in parts), base_url="api")
    repository = Dashboards(client)
    repository.fetch(dashboard)
    assert not dashboard.references_set_in_code(relation)
    setattr(dashboard, alias, [])
    subjects = SimpleNamespace(for_role=lambda pk: None, for_user=lambda pk: None)
    with pytest.warns(DeprecationWarning):
        _resolve_subject_aliases(dashboard, subjects)
    assert getattr(dashboard, relation) == []


def test_assignment_after_dashboard_fetch_remains_explicit_and_survives_alias_resolution():
    dashboard = Dashboard.from_json({"id": 1, "dashboard_title": "P", "position_json": "{}",
                                     "json_metadata": "{}", "viewers": [{"id": 201}]})
    client = SimpleNamespace(get=lambda url: SimpleNamespace(json=lambda: {"result": {"viewers": [{"id": 202}]}}),
                             join_urls=lambda *parts: "/".join(str(part) for part in parts), base_url="api")
    Dashboards(client).fetch(dashboard)
    dashboard.viewers = [203]
    dashboard.roles = []
    with pytest.warns(DeprecationWarning):
        _resolve_subject_aliases(dashboard, SimpleNamespace(for_role=lambda pk: None))
    assert dashboard.viewers == [203]
