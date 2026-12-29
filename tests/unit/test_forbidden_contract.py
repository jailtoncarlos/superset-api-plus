"""Deterministic 403 body preservation; the actual FAB denial is checked in integration.

Built responses also cover the SIP-40 variant without requiring the server to switch
permission decorators or error handlers on demand.
"""
import pytest

from supersetapiplus.exceptions import ForbiddenError
from supersetapiplus.transport.http import RequestHandler
from tests.unit.test_transport import response


@pytest.mark.parametrize("body", [
    {"message": "Forbidden"},
    {"message": "Synthetic denied request", "errors": [
        {"message": "Synthetic permission required", "error_type": "GENERIC_BACKEND_ERROR", "level": "error"}]},
])
def test_forbidden_keeps_server_message_and_optional_error_list(body):
    with pytest.raises(ForbiddenError) as caught:
        RequestHandler.raise_for_status(response(403, body))
    error = caught.value
    assert error.message == body["message"]
    assert error.errors == body.get("errors")
    assert [item.message for item in error.superset_errors] == [item["message"] for item in body.get("errors", [])]
    assert error.response.json() == body
