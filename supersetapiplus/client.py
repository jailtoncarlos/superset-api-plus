"""
SupersetClient - A fully authenticated client for Apache Superset REST API using JWT.

This class is responsible for authenticating with Superset using username/password via the /security/login endpoint,
and managing authenticated sessions using JWT access tokens. It provides access to
Superset core API modules such as charts, dashboards, datasets, and more.

Features:
- JWT-based login with support for automatic token refresh.
- Simplified access to Superset objects and query execution.
"""

import json
import logging
import re
import warnings
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import requests
import requests.adapters
import requests.exceptions

from supersetapiplus.auth.csrf import CSRFSupportMixin
from supersetapiplus.auth.session import DEFAULT_LOGIN_PATH, SessionAuthMixin
from supersetapiplus.charts.charts import Charts
from supersetapiplus.core.types import LimitingFactor, SupersetErrorType
from supersetapiplus.dashboards.dashboards import Dashboards
from supersetapiplus.exceptions import (
    BadRequestError,
    MissingCredentialsError,
    QueryLimitReached,
    UnauthorizedError,
    UnsupportedServerVersionWarning,
)
from supersetapiplus.query_string import QueryStringFilter
from supersetapiplus.resources.assets import Assets
from supersetapiplus.resources.css_templates import CssTemplates
from supersetapiplus.resources.databases import Databases
from supersetapiplus.resources.datasets import Datasets
from supersetapiplus.resources.row_level_security import RowLevelSecurity
from supersetapiplus.resources.saved_queries import SavedQueries
from supersetapiplus.resources.security import Permissions, Roles, Subjects
from supersetapiplus.resources.themes import Themes
from supersetapiplus.services.bundle_import import BundleImport
from supersetapiplus.services.dashboard_charts import DashboardCharts
from supersetapiplus.services.dashboard_colors import DashboardColors
from supersetapiplus.services.dashboard_sizing import DashboardSizing
from supersetapiplus.transport.http import TIMEOUT_CONNECT, TIMEOUT_READ, RequestHandler

logger = logging.getLogger(__name__)

# Major Superset version this line of the library targets (AGENTS.md): 6 on main (releases 2.x), 7 on the superset-7
# branch (the migration, released as 3.0.0 after Superset 7.0.0 final).
TARGET_SERVER_MAJOR = 7
OTHER_LINE_HINT = "Superset 6.1 is supported by the superset-api-plus 2.x releases (branch main)."


class SupersetClient(CSRFSupportMixin, SessionAuthMixin):
    """Authenticated client for interacting with Superset REST API using JWT."""

    assets_cls = Assets
    dashboards_cls = Dashboards
    charts_cls = Charts
    datasets_cls = Datasets
    databases_cls = Databases
    saved_queries_cls = SavedQueries
    css_templates_cls = CssTemplates
    themes_cls = Themes
    roles_cls = Roles
    permissions_cls = Permissions
    subjects_cls = Subjects
    row_level_security_cls = RowLevelSecurity

    def __init__(self, host: str, username: str | None = None, password: str | None = None, provider: str = "db",
                 verify: bool = True, use_csrf: bool = True) -> None:
        """
        Initializes the Superset client with API URL and credentials.

        Args:
            host (str): Base URL of Superset instance (e.g., http://localhost:8088).
            username (str, optional): Superset username.
            password (str, optional): Superset password.
            provider (str, optional): Authentication provider. Default is "db".
            verify (bool, optional): Verify SSL certificates. Default is True.
        """
        self.use_csrf = use_csrf

        self.host = host
        self._base_url = self.join_urls(host, "api/v1")
        self.username = username
        self._password = password
        self.provider = provider
        self._verify = verify

        self._session: requests.Session | None = None
        self._session_cookie: requests.Session | None = None
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._csrf_token: str | None = None
        self._login_path = DEFAULT_LOGIN_PATH
        self._server_version: str | None = None
        self._server_version_read = False
        self._session_mode = False

        # Object wrappers
        self.assets = self.assets_cls(self)
        self.dashboards = self.dashboards_cls(self)
        self.charts = self.charts_cls(self)
        self.datasets = self.datasets_cls(self)
        self.databases = self.databases_cls(self)
        self.saved_queries = self.saved_queries_cls(self)
        self.css_templates = self.css_templates_cls(self)
        self.themes = self.themes_cls(self)
        self.roles = self.roles_cls(self)
        self.permissions = self.permissions_cls(self)
        self.subjects = self.subjects_cls(self)
        self.row_level_security = self.row_level_security_cls(self)
        # Operations across resources (charts and dashboards together).
        self.dashboard_charts = DashboardCharts(self)
        self.dashboard_sizing = DashboardSizing(self)
        self.dashboard_colors = DashboardColors(self)
        self.bundle_import = BundleImport(self)

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def access_token(self) -> str | None:
        """Returns JWT token via login endpoint."""
        if self._access_token is None:
            self._init_session()
        return self._access_token

    @property
    def session(self) -> requests.Session:
        """Authenticated session (JWT, or cookie after enable_session_mode()), created on first use."""
        if self._session is None:
            self._init_session()
        assert self._session is not None
        return self._session

    @staticmethod
    def get_headers(headers: dict[str, str] | None = None, json_body: bool = True) -> dict[str, str]:
        """Request headers; JSON Content-Type only when the body is JSON (not for multipart or no body)."""
        headers = dict(headers or {})
        if json_body:
            headers.setdefault("Content-Type", "application/json")
        return headers

    @property
    def server_version(self) -> str | None:
        """The Superset version the server reports (``GET /version``, ``version_string``, e.g. ``"7.0.0"``), read once;
        None when the server does not report it."""
        if not self._server_version_read:
            self._read_server_version(self.session)
        return self._server_version

    def _read_server_version(self, session: requests.Session) -> None:
        self._server_version_read = True
        try:
            # The configured timeouts, as every request of the HTTP layer; not through RequestHandler, which logs a
            # failure as an error: the version is a best-effort check (a server without /version is fine).
            response = session.get(self.join_urls(self.host, "version"), verify=self._verify,
                                   headers={"Accept": "application/json"}, timeout=(TIMEOUT_CONNECT, TIMEOUT_READ))
            response.raise_for_status()
            version = response.json().get("version_string")
        except (requests.exceptions.RequestException, ValueError, AttributeError) as error:
            logger.debug("Superset version not available: %s", error)
            return
        self._server_version = version if isinstance(version, str) else None

    def _check_server_version(self, session: requests.Session) -> None:
        """Warns once, after the first login, when the server's major version is not the one this release targets."""
        if self._server_version_read:
            return
        self._read_server_version(session)
        match = re.match(r"(\d+)\.", self._server_version or "")
        if match and int(match.group(1)) != TARGET_SERVER_MAJOR:
            warnings.warn(UnsupportedServerVersionWarning(
                f"This release of superset-api-plus targets Superset {TARGET_SERVER_MAJOR}.x; the server at {self.host} "
                f"runs {self._server_version}. {OTHER_LINE_HINT}"), stacklevel=3)

    def _init_session(self) -> None:
        if self._session is not None:
            logger.debug('Reusing authenticated session.')
            return
        logger.debug('Initializing authenticated session...')
        session = requests.Session()
        session.verify = self._verify
        self.authenticate(session)
        self._check_server_version(session)
        if self.use_csrf:
            self.enable_csrf(session, self._access_token, verify=self._verify)
        self._session = session

    def enable_session_mode(self, login_path: str | None = None) -> requests.Session:
        """Initializes a cookie-based (non-JWT) authenticated session through the login form.

        Args:
            login_path: path of the database login form, ``/login/`` by default. An instance whose people log in
                through OAuth can expose a database login route for service accounts (README, "Instances with OAuth
                login"); the path is kept for the new logins of an expired session.

        Raises:
            SessionLoginError: the page has no username and password form, or Superset refused the credentials.
        """
        if not self.username or self._password is None:
            raise MissingCredentialsError("SupersetClient needs a username and a password to log in.")
        if login_path is not None:
            self._login_path = login_path
        session = requests.Session()
        session.verify = self._verify
        self.enable_session_auth(session, self.username, self._password, self._login_path)
        self._check_server_version(session)
        # POST/PUT/DELETE with a cookie require the CSRF token ("The CSRF token is missing." in 6.1.0).
        if self.use_csrf:
            self.enable_csrf(session, verify=self._verify)
        self._session_cookie = session
        self._session = session
        self._session_mode = True
        self._access_token = self._refresh_token = None
        return self._session

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Authenticated request. Credentials the server rejects before processing the request are renewed
        once and the request is sent once more (see _renew_credentials); a second rejection is raised."""
        # No JSON Content-Type without a JSON body: Superset reads request.is_json (e.g. GET /chart/{pk}/data/)
        # and rejects an empty body declared as JSON.
        kwargs["headers"] = self.get_headers(kwargs.pop("headers", None), json_body=kwargs.get("json") is not None)
        kwargs.setdefault("verify", self._verify)
        file_positions = self._multipart_positions(kwargs.get("files"))
        try:
            return RequestHandler.request_with_retry(url=url, method=method, session=self.session, **kwargs)
        except BadRequestError as error:
            if not self._renew_credentials(error):
                raise
        for stream, position in file_positions:
            if position is None:
                raise requests.exceptions.UnrewindableBodyError("Cannot rewind an uploaded file for authentication retry.")
            try:
                stream.seek(position)
            except (AttributeError, OSError) as error:
                raise requests.exceptions.UnrewindableBodyError(
                    "Cannot rewind an uploaded file for authentication retry."
                ) from error
        return RequestHandler.request_with_retry(url=url, method=method, session=self.session, **kwargs)

    @staticmethod
    def _multipart_positions(files: Any) -> list[tuple[Any, int | None]]:
        """Remember stream offsets before requests consumes the multipart body, ignoring literal parts."""
        positions: list[tuple[Any, int | None]] = []
        parts = files.values() if isinstance(files, Mapping) else (value for _, value in (files or ()))
        for part in parts:
            stream = part[1] if isinstance(part, (tuple, list)) else part
            if not hasattr(stream, "read"):
                continue
            try:
                position = stream.tell()
            except (AttributeError, OSError):
                position = None
            positions.append((stream, position))
        return positions

    def _renew_credentials(self, error: BadRequestError) -> bool:
        """Renews what `error` says was rejected; False when there is nothing to renew.

        Superset 6.1.0 rejects these before processing the request, so sending it again (even a POST) does
        not repeat an operation:
        - 401: the JWT is renewed with the refresh token; in session mode (an expired or lost session
          cookie) the client logs in again through the form;
        - 400 whose SIP-40 error names the CSRF token ("The CSRF token is missing/invalid/has expired"): a
          new CSRF token for the same session; "The CSRF session token is missing" means, in session mode,
          that the session cookie was lost: a new login, which also fetches a new CSRF token.
          Superset 7.0 also identifies these errors with error_type=CSRF_ERROR, independently of the message.
        """
        if isinstance(error, UnauthorizedError):
            if self._session_mode:
                self.enable_session_mode()
                return True
            if self._refresh_token:
                self.refresh_access_token()
                return True
            return False
        errors = error.superset_errors
        messages = [e.message for e in errors]
        csrf_error = any(e.error_type == SupersetErrorType.CSRF_ERROR for e in errors)
        if not self.use_csrf or not (csrf_error or any("CSRF" in message for message in messages)):
            return False
        logger.debug("CSRF token rejected by Superset; renewing it.")
        if self._session_mode and any("CSRF session token" in message for message in messages):
            self.enable_session_mode()
        else:
            self.enable_csrf(self.session, self._access_token, verify=self._verify)
        return True

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, data: Any = None, json: Any = None, **kwargs: Any) -> requests.Response:
        return self._request("POST", url, data=data, json=json, **kwargs)

    def put(self, url: str, data: Any = None, **kwargs: Any) -> requests.Response:
        return self._request("PUT", url, data=data, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> requests.Response:
        return self._request("DELETE", url, **kwargs)

    def authenticate(self, session: requests.Session) -> None:
        """
        Authenticates via JWT (POST /security/login) and stores the access and refresh tokens.
        """
        # A library must not prompt on a terminal (it would hang a DAG or a service): credentials are required.
        if not self.username or self._password is None:
            raise MissingCredentialsError("SupersetClient needs a username and a password to log in.")

        login_resp = RequestHandler.request_with_retry(
            url=self.login_endpoint,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            json={
                "username": self.username,
                "password": self._password,
                "provider": self.provider,
                "refresh": True,
            },
            verify=self._verify,
            session=session
        )
        tokens = login_resp.json()
        self._access_token = tokens["access_token"]
        self._refresh_token = tokens.get("refresh_token")
        session.headers.update({"Authorization": f"Bearer {self._access_token}"})
        logger.debug("[OK] Token obtained successfully.")

    def refresh_access_token(self) -> None:
        """Renews the access JWT using the refresh token (POST /security/refresh)."""
        if not self._refresh_token:
            raise UnauthorizedError("No refresh token: authenticate again.")
        response = RequestHandler.request_with_retry(
            url=self.refresh_endpoint,
            method="POST",
            headers={"Authorization": f"Bearer {self._refresh_token}", "Accept": "application/json"},
            verify=self._verify,
        )
        self._access_token = response.json()["access_token"]
        self.session.headers["Authorization"] = f"Bearer {self._access_token}"
        logger.debug("[OK] Access token renewed.")

    def run(self, database_id: int, query: str, query_limit: int | None = None,
            schema: str | None = None) -> tuple[list[Any], list[Any]]:
        """
        Runs SQL through SQL Lab (POST /api/v1/sqllab/execute/), synchronously.

        Args:
            database_id (int): database id in Superset.
            query (str): SQL.
            query_limit (int, optional): row limit.
            schema (str, optional): default schema of the query.

        Returns:
            tuple: (columns, data), as returned by Superset.

        Raises:
            QueryLimitReached: the result was truncated by the display limit.
            NotImplementedError: Superset ran the query asynchronously (202).
        """
        payload = {"database_id": database_id, "sql": query, "runAsync": False}
        if query_limit:
            payload["queryLimit"] = query_limit
        if schema:
            payload["schema"] = schema

        response = self.post(self._sql_endpoint, json=payload)
        if response.status_code == 202:
            raise NotImplementedError("Superset ran the query asynchronously (202); "
                                      "use a database without asynchronous execution.")
        result = response.json()
        # Superset 6.x reports truncation in query.limitingFactor (DROPDOWN: cut by queryLimit);
        # displayLimitReached is the key of older versions.
        limiting_factor = (result.get("query") or {}).get("limitingFactor")
        if result.get("displayLimitReached") or limiting_factor in (
                LimitingFactor.DROPDOWN.value, LimitingFactor.QUERY_AND_DROPDOWN.value):
            raise QueryLimitReached("Display limit reached")
        return result["columns"], result["data"]

    def find(self, url: str, filter: QueryStringFilter, columns: list[str] | None = None, page_size: int = 100,
             page: int = 0, order_column: str | None = None, order_direction: str | None = None) -> requests.Response:
        """
        Performs a paginated API search with optional filters.

        Args:
            url (str): API resource URL.
            filter (QueryStringFilter): Filter object.
            columns (List[str], optional): Columns to include.
            page_size (int): Number of records per page.
            page (int): Page index.
            order_column (str, optional): Column to sort by.
            order_direction (str, optional): "asc" or "desc".

        Returns:
            requests.Response: JSON response with `count` and `result`.
        """
        query = {"page_size": page_size, "page": page, "filters": filter.filters, "columns": columns or []}
        if order_column:
            query["order_column"] = order_column
            query["order_direction"] = order_direction or "asc"
        params = {"q": json.dumps(query)}
        return self.get(url, params=params)

    @property
    def login_endpoint(self) -> str:
        return self.join_urls(self.base_url, "security/login")

    @property
    def refresh_endpoint(self) -> str:
        return self.join_urls(self.base_url, "security/refresh")

    @property
    def _sql_endpoint(self) -> str:
        return self.join_urls(self.base_url, "sqllab/execute/")

    @staticmethod
    def join_urls(*args: object) -> str:
        """Joins parts of a URL ensuring proper formatting."""
        parts = [str(part).strip("/") for part in args]
        if str(args[-1]).endswith("/"):
            parts.append("")  # Preserve trailing slash
        return "/".join(parts)

    def get_domain(self) -> str | None:
        parsed = urlparse(self.base_url)
        domain = parsed.hostname
        return domain
