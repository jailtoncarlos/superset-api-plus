"""Dashboards."""
import json
import warnings
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from pydantic import Field
from pydantic.fields import FieldInfo
from typing_extensions import Self

from supersetapiplus.core.api_model import ApiModel
from supersetapiplus.core.references import SavedChart
from supersetapiplus.core.types import SubjectType
from supersetapiplus.core.typing import SerializableNotToJson, SerializableOptional
from supersetapiplus.dashboards.colors import ColorRule, label_color_table, repeated_colors, stable_label_color
from supersetapiplus.dashboards.layout import DashboardLayout, Height, LayoutParent
from supersetapiplus.dashboards.layout.sizing import BarsContent, TableContent
from supersetapiplus.dashboards.metadata import Metadata
from supersetapiplus.deprecation import module_aliases
from supersetapiplus.exceptions import DashboardValidationError, LabelColorWarning, UnsupportedTypeError
from supersetapiplus.resources.repository import SoftDeleteRepository, UnsupportedObject
from supersetapiplus.resources.themes import Theme


def default_metadata() -> Metadata:
    return Metadata()


def default_metadata_position() -> DashboardLayout:
    return DashboardLayout.empty()


class Dashboard(ApiModel):
    """A dashboard: title, layout (`position_json`, see DashboardLayout), `json_metadata` (native filters,
    colors, cross-filters), owners and roles. Read with `client.dashboards.get()`, create with `add()`."""
    JSON_FIELDS: ClassVar[list[str]] = ['json_metadata', 'position_json']
    PRESERVE_EXTRA_FIELDS: ClassVar[bool] = False
    # Fields accepted by the API (OpenAPI 7.0.0rc3: DashboardRestApi.post / DashboardRestApi.put).
    POST_FIELDS: ClassVar[tuple[str, ...]] = (
        "certification_details", "certified_by", "css", "dashboard_title", "description", "editors", "external_url",
        "is_managed_externally", "json_metadata", "position_json", "published", "slug", "theme_id", "viewers",
        "uuid",
    )
    PUT_FIELDS: ClassVar[tuple[str, ...]] = (
        "certification_details", "certified_by", "css", "dashboard_title", "description", "editors", "external_url",
        "is_managed_externally", "json_metadata", "position_json", "published", "slug", "tags", "theme_id",
        "viewers",
        "uuid",
    )

    ID_REFERENCE_FIELDS: ClassVar[tuple[str, ...]] = ("editors", "viewers")
    # Superset 7.0: owners (users) and roles (dashboard RBAC) are deprecated aliases of editors and viewers (subjects).
    SUBJECT_ALIASES: ClassVar[dict[str, tuple[str, SubjectType, bool]]] = {
        "owners": ("editors", SubjectType.USER, True), "roles": ("viewers", SubjectType.ROLE, True)}

    dashboard_title: str = ''
    description: str | None = None

    published: SerializableOptional[bool] = None
    id: int | None = None
    css: SerializableOptional[str] = None
    slug: SerializableOptional[str] = None
    # Subjects who may edit or view the dashboard (Superset 7.0; viewers need the ENABLE_VIEWERS feature flag), as
    # read or their ids; sent as ids. editors absent on create unless set: Superset then makes the current user an
    # editor. owners and roles: deprecated, users and roles turned into editors and viewers when sent.
    # UUID is accepted on create/update in Superset 7.0 and returned by POST.
    uuid: str | None = None
    editors: SerializableOptional[list[Any]] = None
    viewers: SerializableOptional[list[Any]] = None
    owners: SerializableNotToJson[list[Any] | None] = None
    roles: SerializableNotToJson[list[Any] | None] = None
    certified_by: SerializableOptional[str] = None
    certification_details: SerializableOptional[str] = None
    external_url: SerializableOptional[str] = None
    is_managed_externally: SerializableOptional[bool] = None
    # Theme of the dashboard (Superset 6.1 themes, client.themes): read from the `theme` object Superset returns,
    # sent as `theme_id`. Absent unless read or set, so a save never unbinds a theme chosen in the UI.
    theme_id: SerializableOptional[int] = None

    json_metadata: Metadata = Field(default_factory=Metadata)
    position_json: SerializableOptional[DashboardLayout] = Field(default_factory=DashboardLayout.empty)

    def model_post_init(self, context: Any) -> None:
        super().model_post_init(context)
        self._charts_slice_names: list[str] = []
        self._bind_layout()

    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if name == "position_json":  # every layout this dashboard holds follows its filter bar (see _bind_layout)
            self._bind_layout()

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Self:
        obj = super().from_json(data)
        obj._charts_slice_names = obj._extra_fields.get('charts', [])
        obj._read_theme(obj._extra_fields)
        return obj

    def _read_theme(self, data: dict[str, Any]) -> None:
        """The theme binding read from Superset: GET /dashboard/{id} returns the bound theme as an object
        ({"id", "theme_name", ...}) or null, not as theme_id. A pending unbind (set_theme(None)) is dropped."""
        if "theme" in data:
            theme = data["theme"]
            self.__dict__["theme_id"] = theme.get("id") if isinstance(theme, dict) else None
            self._unbind_theme = False

    def set_label_colors_table(self, labels_by_chart: Mapping[int, Sequence[str]],
                               rule: ColorRule = stable_label_color) -> None:
        """Fill categorical colors from chart labels using the configured scheme domain.

        Explicit label colors are preserved and reserved. Allocation is deterministic. A chart gets
        distinct colors, unless it has more labels than the scheme has colors: then colors repeat evenly, and a
        LabelColorWarning says how many repeat in each chart.
        Raises ValueError without a color scheme, or when overlapping charts leave no distinct color for a
        label. Nothing is changed on failure.
        Word clouds include all query words; editors may still store the smaller visible set.
        """
        # A dashboard read from Superset may have neither key (or null): both read as empty here, not changed.
        table, shared = label_color_table(labels_by_chart, self.json_metadata.color_scheme_domain or [],
                                         self.json_metadata.label_colors or {}, rule)
        if repeated := repeated_colors(labels_by_chart, table):
            charts = "; ".join(f"chart {chart_id}: {count}" for chart_id, count in repeated.items())
            warnings.warn("Charts with more labels than available colors use the same color for two or more labels. "
                          f"Colors repeated in {charts}. Use a larger palette or fewer labels to tell them apart.",
                          LabelColorWarning, stacklevel=2)
        self.json_metadata.map_label_colors = table
        self.json_metadata.shared_label_colors = shared

    def set_theme(self, theme: Theme | int | None) -> None:
        """Binds the dashboard to a theme (a saved Theme or its id), or unbinds it with None; sent on the next
        ``save()``/``add()``. The dashboard page then renders inside that theme, ECharts overrides included."""
        theme_id = theme if theme is None or isinstance(theme, int) else theme.id
        if theme is not None and theme_id is None:
            raise UnsupportedTypeError("The theme has no id: save it first (client.themes.add(theme)).")
        self.theme_id = theme_id
        self._unbind_theme = theme_id is None

    def _left_out(self, name: str, info: FieldInfo, serialized: Any) -> bool:
        if name == "theme_id" and getattr(self, "_unbind_theme", False):
            return False  # unbound with set_theme(None): sent as null
        return super()._left_out(name, info, serialized)

    @property
    def charts_slice_names(self) -> list[str]:
        return self._charts_slice_names

    @property
    def metadata(self) -> Metadata:
        return self.json_metadata

    @property
    def position(self) -> DashboardLayout:
        """The layout (`position_json`); a dashboard stored without one gets an empty layout."""
        if not isinstance(self.position_json, DashboardLayout):
            self.position_json = DashboardLayout.empty(self.dashboard_title)
        return self.position_json

    def reset_layout(self) -> DashboardLayout:
        """Replaces the layout with an empty one (root, grid and title header); returns the new layout."""
        self.position_json = DashboardLayout.empty(self.dashboard_title)
        return self.position_json

    def _bind_layout(self) -> None:
        """The layout's sizing estimates follow whether this dashboard shows the vertical native filter bar. Bound
        when the dashboard is built and whenever ``position_json`` is assigned, so every builder path
        (``position_json``, ``position``, ``reset_layout()``) sizes with it."""
        if isinstance(self.position_json, DashboardLayout):
            self.position_json.follow_dashboard_filter_bar(self._shows_vertical_filter_bar)

    def _shows_vertical_filter_bar(self) -> bool:
        """Read at each estimate: the json_metadata as it is now (filters added after the layout was taken count)."""
        return isinstance(self.json_metadata, Metadata) and self.json_metadata.shows_vertical_filter_bar()

    def to_dict(self, columns: list[str] | None = None, convert_to_json: bool = False) -> dict[str, Any]:
        # Native filter scopes (chartsInScope/tabsInScope) are derived from the layout, as the editor does.
        if isinstance(self.position_json, DashboardLayout):
            if self.position_json.created_by_library:
                self.position_json.set_title(self.dashboard_title)
            if isinstance(self.json_metadata, Metadata):
                self.json_metadata.update_native_filter_scopes(self.position_json)
        return super().to_dict(columns, convert_to_json)

    def add_chart(self, chart: SavedChart, title: str, parent: LayoutParent = None, height: Height = 50, width: int = 4,
                  id: str | None = None, content: TableContent | BarsContent | None = None,
                  max_rows: int | None = None) -> None:
        """Places the chart in the layout and associates it with this dashboard in Superset (see DashboardCharts).

        The dashboard must be saved (have an id); a chart without an id is created first. `content`, `max_rows` and
        ``height="auto"`` size it from its content (DashboardLayout.add_chart).
        """
        if not self.id:
            raise DashboardValidationError('To add charts, first save the dashboard. Do this by calling the '
                                           'client.dashboards.add([this-dashboard]) method.')
        self._repository().client.dashboard_charts.add_chart(self, chart, title, parent, height=height, width=width,
                                                             id=id, content=content, max_rows=max_rows)

    @property
    def colors(self) -> dict[str, str]:
        """Get dashboard color mapping."""
        return self.json_metadata.label_colors

    @colors.setter
    def colors(self, value: dict[str, str]) -> None:
        """Set dashboard color mapping."""
        self.json_metadata.label_colors = dict(value)

    def update_colors(self, value: dict[str, str]) -> None:
        """Update dashboard colors."""
        colors = self.colors
        colors.update(value)
        self.colors = colors

    def get_charts(self) -> list[Any]:
        """Charts associated with the dashboard in Superset (GET /dashboard/{id}/charts), as library objects."""
        client = self._repository().client
        url = client.join_urls(self._repository().base_url, self.id, "charts")
        charts: list[Any] = []
        for item in client.get(url).json()["result"]:
            try:
                charts.append(client.charts.get(item["id"]))
            except UnsupportedTypeError:
                charts.append(UnsupportedObject(item, factory=client.charts))
        return charts

    def delete(self, exclude_charts: bool = False) -> bool:
        """Deletes the dashboard; with exclude_charts=True, also deletes the associated charts."""
        charts = self.get_charts() if exclude_charts else []
        deleted: bool = self._repository().delete(id=self.id)
        if deleted:
            for chart in charts:
                self._repository().client.charts.delete(chart.id)
        return deleted


class Dashboards(SoftDeleteRepository):
    endpoint = "dashboard/"
    DELETED_STATE_FILTER = "dashboard_deleted_state"

    def fetch(self, obj: ApiModel) -> None:
        """Reloads the fields of `obj` from Superset, its theme binding included (read from the `theme` object, which
        is not a field), so a save after a fetch keeps the theme the server has."""
        result = self.client.get(self.object_url(getattr(obj, "id", None))).json().get("result")
        field_names = obj.field_names()
        for key, value in result.items():
            if key in field_names:
                setattr(obj, key, json.loads(value or "{}") if key in obj.JSON_FIELDS else value)
        obj.mark_references_read(result)
        if isinstance(obj, Dashboard):
            obj._read_theme(result)

    def copy(self, dashboard: Dashboard | int | str, dashboard_title: str | None = None,
             duplicate_slices: bool = False, css: str | None = None) -> int:
        """Copy a dashboard (an object, its id or its slug); returns the id of the copy.

        `duplicate_slices` also copies its charts (otherwise the copy shows the same charts). The copy keeps
        the json_metadata of the original (required by DashboardCopySchema).
        """
        source_id = dashboard.id if isinstance(dashboard, Dashboard) else dashboard
        if source_id is None:
            raise DashboardValidationError("Save the dashboard before copying it (dashboard.id is empty).")
        source = dashboard if isinstance(dashboard, Dashboard) else self.get(source_id)
        payload = {"json_metadata": source.to_json()["json_metadata"], "duplicate_slices": duplicate_slices,
                   "dashboard_title": dashboard_title or f"{source.dashboard_title} (copy)"}
        if css is not None:
            payload["css"] = css
        response = self.client.post(self.client.join_urls(self.base_url, source.id, "copy/"), json=payload)
        new_id: int = response.json()["result"]["id"]
        return new_id

    def attach_charts(self, dashboard: Dashboard) -> list[int]:
        """Associates with the dashboard every chart present in its layout (see DashboardCharts)."""
        attached: list[int] = self.client.dashboard_charts.attach_charts(dashboard)
        return attached

    def _default_object_class(self) -> type[ApiModel]:
        return Dashboard


# Old names, kept as aliases that emit DeprecationWarning.
__getattr__ = module_aliases(__name__, globals(), {"defult_metadata": "default_metadata",
    "defult_metadata_position": "default_metadata_position"})
