"""
Custom Exceptions module for superset-api-plus.

Defines specialized exception classes for error handling in the Superset API client,
including HTTP errors, validation errors, and domain-specific exceptions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from requests import HTTPError

from supersetapiplus.core.types import ErrorLevel, SupersetErrorType


class NotFound(Exception):
    """
    Raised when a requested resource is not found.

    Indicates that a lookup returned zero results when exactly one was expected.
    """
    pass


class MultipleFound(Exception):
    """
    Raised when a lookup returns multiple resources instead of exactly one.

    Indicates that more than one matching resource was found where only one was expected.
    """
    pass


class QueryLimitReached(Exception):
    """
    Raised when a query exceeds the maximum number of display rows configured in Superset.

    Used by the `run` method to halt processing if the Superset server reports that
    the display limit was reached.
    """
    pass


@dataclass(frozen=True)
class SupersetError:
    """An error of a SIP-40 body (`superset/errors.py` SupersetError): message, type, level and `extra`.

    `error_type` and `level` are the Superset enums; a value this library does not know (a newer Superset)
    is kept as the text received.
    """
    message: str
    error_type: SupersetErrorType | str | None = None
    level: ErrorLevel | str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SupersetError:
        return cls(message=str(data.get("message", "")), error_type=_enum_or_text(SupersetErrorType, data.get("error_type")),
                   level=_enum_or_text(ErrorLevel, data.get("level")), extra=dict(data.get("extra") or {}))

    @property
    def issue_codes(self) -> list[dict[str, Any]]:
        """Issue codes of the error (`extra.issue_codes`: `code` and `message`)."""
        return [issue for issue in self.extra.get("issue_codes") or [] if isinstance(issue, dict)]

    def __str__(self) -> str:
        text = f"{self.message} ({self.error_type})" if self.error_type else self.message
        issues = [str(issue.get("message")) for issue in self.issue_codes if issue.get("message")]
        return f"{text} [{'; '.join(issues)}]" if issues else text


def _enum_or_text(enum: Any, value: Any) -> Any:
    if value is None:
        return None
    try:
        return enum(value)
    except ValueError:
        return str(value)


class BadRequestError(HTTPError):
    """
    Represents an HTTP error response from Superset (the base of the status-specific errors).

    `message` holds the `message` of the body (for 422, the errors per field) and `errors` the list of
    Superset errors (SIP-40 body `{"errors": [...]}`), when present, also available typed in
    `superset_errors`. `str()` gives the messages, with the error type and the issue code messages.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.message: Any = kwargs.pop("message", None)
        self.errors: list[dict[str, Any]] | None = kwargs.pop("errors", None)
        super().__init__(*args, **kwargs)

    @property
    def superset_errors(self) -> list[SupersetError]:
        """The SIP-40 errors of the body, typed (empty when the body has no `errors` list)."""
        return [SupersetError.from_dict(error) for error in self.errors or [] if isinstance(error, dict)]

    def __str__(self) -> str:
        if self.superset_errors:
            return "\n".join(str(error) for error in self.superset_errors)
        if isinstance(self.message, str):
            return self.message
        return json.dumps(self.message, indent=4)


class UnauthorizedError(BadRequestError):
    """HTTP 401: missing, invalid or expired credentials (the client tries to renew the JWT once)."""


class ForbiddenError(BadRequestError):
    """HTTP 403: authenticated user without permission for the resource."""


class ResourceNotFoundError(BadRequestError):
    """HTTP 404: resource does not exist in Superset (e.g. GET /chart/{id} with an invalid id)."""


class UnprocessableEntityError(BadRequestError):
    """HTTP 422: body rejected by schema validation; `message` holds the errors per field."""


class ComplexBadRequestError(BadRequestError):
    """
    Error response with a list of Superset errors (SIP-40 body) and a status without a specific class.

    401/403/404/422 bodies with `errors` raise the status class instead (with the same `errors`).
    """


class ItemPositionValidationError(Exception):
    """
    Raised for invalid dashboard item position specifications.

    Indicates that the provided position does not conform to expected rules or format.
    """
    pass


class AcceptChildError(Exception):
    """
    Raised when attempting to add a child item in a position that does not allow it.
    """

    def __init__(self, message: str = 'Item position does not allow including children'):
        super().__init__(message)


class LoadJsonError(Exception):
    """
    Raised when JSON loading or parsing fails.

    Indicates that provided content could not be converted to a valid JSON object.
    """
    pass


class ValidationError(Exception):
    """
    Generic validation error with an optional solution hint.

    Provides a `message` describing the validation failure and
    an optional `solution` suggesting how to correct the issue.
    """

    def __init__(self, message: str, solution: str | None = 'No solution provided.'):
        super().__init__(message, solution)
        self.message = message
        self.solution = solution


class NodePositionValidationError(ValidationError):
    """
    Validation error specific to node position constraints in trees or graphs.
    """

    def __init__(self, message: str, solution: str | None = None):
        super().__init__(message, solution)


class SizingError(NodePositionValidationError):
    """With ``position_json.sizing = "strict"``, a component placed with its content has a height that does not fit
    it (supersetapiplus.dashboards.layout.sizing); raised before the layout is sent."""


class LayoutWarning(UserWarning):
    """A dashboard layout read from Superset breaks a rule of the dashboard renderer; it is sent as read."""


class LabelColorWarning(UserWarning):
    """A chart has more labels than available colors, so its label color table repeats some of them."""


class SizingWarning(UserWarning):
    """A dashboard component's height does not fit its content (supersetapiplus.dashboards.layout.sizing): the
    content is cut or scrolls, or too much empty space is left. Its own class, not a LayoutWarning, so it can be
    filtered on its own."""


class LegacyChartDataWarning(UserWarning):
    """The chart data of a viz_type whose plugin does not render from its v1 query context: Superset answers it, but
    it is not what the chart shows. Superset 7.0 moved the last modeled one (cal_heatmap) to the v1 chart data API,
    so the library no longer emits it; kept for compatibility."""


class UnsupportedServerVersionWarning(UserWarning):
    """The server runs a Superset version this release of the library does not target (see
    `SupersetClient.server_version`): requests may be rejected or written in a shape the server does not expect."""


class NullQueryContextDatasourceWarning(UserWarning):
    """A chart read from Superset whose query_context points to a null datasource id or type: the library fills it from
    the chart's datasource_id/datasource_type, so saving the chart repairs it (Superset cannot process the null)."""


class DashboardValidationError(ValidationError):
    """
    Validation error for dashboard configuration issues.
    """

    def __init__(self, message: str, solution: str | None = None):
        super().__init__(message, solution)


class ChartValidationError(ValidationError):
    """
    Validation error for chart configuration or usage issues.
    """

    def __init__(self, message: str, solution: str | None = None):
        super().__init__(message, solution)


class UnsupportedTypeError(NotImplementedError):
    """Object type (e.g. a chart viz_type) with no corresponding model in the library."""


class UnboundModelError(RuntimeError):
    """A model not bound to a Superset client was asked to reach the server (save, fetch, delete...)."""


class MissingCredentialsError(ValueError):
    """The client has no username or password to log in (the library never prompts for them)."""


class SessionLoginError(RuntimeError):
    """The session login through the login form failed: the page has no form for a username and password (an
    instance with ``AUTH_OAUTH``, for example), or Superset refused the credentials. ``auth_type`` is the
    ``AUTH_TYPE`` the login page declares, when it declares one."""

    def __init__(self, message: str, auth_type: int | None = None) -> None:
        super().__init__(message)
        self.auth_type = auth_type
