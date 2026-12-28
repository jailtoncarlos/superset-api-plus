"""Deterministic SIP-40 error-type recovery; no live authentication or credentials."""

import pytest
import requests
import requests_mock

from supersetapiplus.client import SupersetClient
from supersetapiplus.exceptions import ComplexBadRequestError

HOST = "https://superset.example"
URL = f"{HOST}/api/v1/chart/"


def client_with_recovery(monkeypatch, *, use_csrf=True, session_mode=False):
    client = SupersetClient(HOST, use_csrf=use_csrf)
    client._session = requests.Session()
    client._session_mode = session_mode
    renewals = []
    monkeypatch.setattr(client, "enable_csrf", lambda *args, **kwargs: renewals.append("csrf"))
    monkeypatch.setattr(client, "enable_session_mode", lambda: renewals.append("session"))
    return client, renewals


@pytest.mark.parametrize(
    "message,error_type,session_mode,expected",
    [
        ("Validation failed.", "CSRF_ERROR", False, ["csrf"]),
        ("", "CSRF_ERROR", True, ["csrf"]),
        ("The CSRF token is invalid.", "GENERIC_BACKEND_ERROR", False, ["csrf"]),
        ("The CSRF session token is missing.", "CSRF_ERROR", True, ["session"]),
        ("Validation failed.", "GENERIC_BACKEND_ERROR", False, []),
        ("Validation failed.", "FUTURE_ERROR", False, []),
    ],
)
def test_error_type_recovers_without_matching_message_and_preserves_legacy_behavior(
    monkeypatch, message, error_type, session_mode, expected,
):
    client, renewals = client_with_recovery(monkeypatch, session_mode=session_mode)
    # Shape emitted by Superset 7.0 views/error_handling.py:257-273; message may vary.
    error = ComplexBadRequestError(errors=[{"message": message, "error_type": error_type, "level": "warning"}])
    assert client._renew_credentials(error) is bool(expected)
    assert renewals == expected


def test_disabled_csrf_does_not_renew_on_the_new_error_type(monkeypatch):
    client, renewals = client_with_recovery(monkeypatch, use_csrf=False)
    error = ComplexBadRequestError(errors=[{"message": "Validation failed.", "error_type": "CSRF_ERROR"}])
    assert not client._renew_credentials(error)
    assert renewals == []


@pytest.mark.parametrize("repeated_rejection", [False, True])
def test_rejected_request_is_replayed_at_most_once(monkeypatch, repeated_rejection):
    client, renewals = client_with_recovery(monkeypatch)
    body = {"errors": [{"message": "Validation failed.", "error_type": "CSRF_ERROR", "level": "warning"}]}
    second = {"status_code": 400, "json": body} if repeated_rejection else {"status_code": 200, "json": {"id": 1}}
    with requests_mock.Mocker() as mock:
        mock.post(URL, [{"status_code": 400, "json": body}, second])
        if repeated_rejection:
            with pytest.raises(ComplexBadRequestError):
                client.post(URL, json={"slice_name": "Synthetic chart"})
        else:
            assert client.post(URL, json={"slice_name": "Synthetic chart"}).json() == {"id": 1}
        assert mock.call_count == 2
        assert all(call.json() == {"slice_name": "Synthetic chart"} for call in mock.request_history)
    assert renewals == ["csrf"]
