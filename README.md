# superset-api-plus

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Python Versions](https://img.shields.io/pypi/pyversions/superset-api-plus)](https://pypi.org/project/superset-api-plus/)
[![pre-commit](https://img.shields.io/badge/code%20style-pre--commit-blue)](https://pre-commit.com/)

> A typed Python client for the Apache Superset REST API: search, read and write charts, dashboards,
> datasets and databases, and build charts and dashboards in code that match what the Superset UI creates.

Target of this branch (`superset-7`): **Superset 7.0**, migration in progress, released as 3.0.0 after Superset
7.0.0 final (see `docs/superset-7-migration.md`) · Superset 6.1: releases 2.x from `main` · Python **3.10–3.14**.

---

## What it does

- **Charts in code that look like charts made in the UI.** New charts start from the parameters the
  Superset UI gives a new chart, and their `query_context` is derived from `params` by a port of the
  frontend `buildQuery`, so `/api/v1/chart/{id}/data`, reports and alerts see the same query as Explore.
- **Lossless round trip.** Reading an object and saving it back neither loses nor adds data: unmodeled keys
  are preserved and absent keys stay absent.
- **Dashboards**: layout builder (tabs, rows, markdown, charts) that writes `position_json` as the editor
  does, native filters with dependencies and chart scopes, chart association, and chart heights sized from the
  content (rows, bars, markdown text) with measures calibrated in a browser.
- **Both authentication modes**: JWT by default, including public endpoints on Superset 7.0, and the optional
  login-form session (cookie + CSRF), also with OAuth through a service login route.
- **Conformance checked in CI and pre-commit** against the OpenAPI specification and the Superset source
  (enums, controlPanel choices, UI defaults), and integration tests against a real Superset.

## Supported chart types

| `viz_type` | Class | Notes |
|---|---|---|
| `table` | `charts.table.TableChart` | aggregate and raw modes |
| `pie` | `charts.pie.PieChart` | one metric |
| `pivot_table_v2` | `charts.pivot_table_v2.PivotTableV2Chart` | dimensions go to rows (`groupbyRows`) |
| `echarts_timeseries_bar` | `charts.echarts_timeseries_bar.EchartsTimeseriesBarChart` | `set_x_axis()` |
| `mixed_timeseries` | `charts.mixed_timeseries.MixedTimeseriesChart` | `set_x_axis()`; query B in the `_b` keys |
| `big_number_total` | `charts.big_number_total.BigNumberTotalChart` | one metric, no dimension |
| `word_cloud` | `charts.word_cloud.WordCloudChart` | one metric, one dimension (`series`) |
| `treemap_v2` | `charts.treemap_v2.TreemapChart` | one metric; dimensions nest the rectangles |
| `echarts_timeseries_line` | `charts.echarts_timeseries_line.EchartsTimeseriesLineChart` | `set_x_axis()` |
| `echarts_area` | `charts.echarts_area.EchartsAreaChart` | `set_x_axis()` |
| `echarts_timeseries_scatter` | `charts.echarts_timeseries_scatter.EchartsTimeseriesScatterChart` | `set_x_axis()`; points |
| `handlebars` | `charts.handlebars.HandlebarsChart` | `set_template()`; aggregate or raw mode (`add_raw_column()`) |
| `big_number` | `charts.big_number.BigNumberChart` | one metric over `set_x_axis()` (trendline), no dimension |
| `funnel` | `charts.funnel.FunnelChart` | one metric; dimensions are the steps |
| `gauge_chart` | `charts.gauge_chart.GaugeChart` | one metric; optional dimensions (one pointer each) |
| `sunburst_v2` | `charts.sunburst_v2.SunburstChart` | one metric; dimensions build the `columns` hierarchy |
| `heatmap_v2` | `charts.heatmap_v2.HeatmapChart` | one metric, `set_x_axis()` and one dimension (Y axis) |
| `bubble_v2` | `charts.bubble_v2.BubbleChart` | metrics fill `x`, `y`, `size`; dimensions fill `entity`, `series` |
| `histogram_v2` | `charts.histogram_v2.HistogramChart` | `set_column()`; no metric; optional dimensions |
| `box_plot` | `charts.box_plot.BoxPlotChart` | `add_distribute_across()` |
| `cal_heatmap` | `charts.cal_heatmap.CalHeatmapChart` | legacy plugin; set `granularity_sqla`; `get_chart_data()` is not the calendar (see below) |

Other viz types are listed as read-only `UnsupportedObject` items, and `get()` on them raises
`UnsupportedTypeError`.

`cal_heatmap` renders from the query context on Superset 7.0 (plugin-chart-calendar): `chart.derive_query_context()`
builds the timeseries query of its buildQuery (time grain from `subdomain_granularity`), so
`client.charts.get_chart_data()`, reports and alerts return the calendar series.

---

## Installation

```bash
pip install superset-api-plus
```

## Connecting

```python
from supersetapiplus import SupersetClient

client = SupersetClient("https://superset.example.org", "username", "password")  # JWT (Bearer token)
# Optional cookie authentication: client.enable_session_mode()
```

A long-lived client renews what Superset rejects before processing a request, once per request, and sends
the request again: an expired JWT (refresh token), an expired session (new form login) and an expired CSRF
token. Errors keep the Superset SIP-40 fields typed (`error.superset_errors`: message, `error_type`,
`level`, issue codes), and `str(error)` gives their messages.

TLS certificates are verified by default (`verify=False` only for development). Timeouts and retries come
from `SUPERSET_API_PLUS_*` environment variables (see [Configuration](#configuration-through-environment-variables)).
The client never prompts for credentials: without them, login raises `MissingCredentialsError`.

### Instances with OAuth login

Session mode logs in through the database (or LDAP) login form. On an instance whose people log in through
OAuth (`AUTH_TYPE = AUTH_OAUTH`), `/login/` lists the providers and refuses the form (405), so
`enable_session_mode()` raises `SessionLoginError` saying so; a refused password raises it too. Two ways for an
automation with a local user (created with a password, e.g. `superset fab create-admin`):

- **JWT** is the default on Superset 7.0: request_loader hydrates the Bearer user before public endpoint
  checks, so reads and writes retain that identity even when Public has permissions. Superset 6.1 deployments
  with a permissive Public role require the session-mode workaround.
- **A database login route for service accounts**, next to the OAuth login, in the instance's `superset_config.py`;
  the client logs in through it:

```python
# superset_config.py of the instance
from flask_appbuilder.security.views import AuthDBView
from superset.security import SupersetSecurityManager


class ServiceLoginView(AuthDBView):
    route_base = "/service-login"  # the form at /service-login/login/


class SecurityManager(SupersetSecurityManager):
    def register_views(self) -> None:
        super().register_views()
        self.appbuilder.add_view_no_menu(ServiceLoginView())


CUSTOM_SECURITY_MANAGER = SecurityManager
```

```python
client.enable_session_mode(login_path="/service-login/login/")  # kept for the new logins of an expired session
```

The route accepts any local user with a password, so keep those accounts few and their passwords strong; people
without a local password (OAuth users) cannot use it.

## Searching and reading

```python
from supersetapiplus import QueryOperator, QueryStringFilter
from supersetapiplus.exceptions import MultipleFound, NotFound

query = QueryStringFilter()
query.add("slice_name", QueryOperator.STARTS_WITH, "Sales")
charts = client.charts.find(query, columns=["id", "slice_name", "viz_type"])  # typed objects, one page
chart = client.charts.find_one(query, full=True)  # NotFound / MultipleFound; full=True loads params
chart = client.charts.get(42)                      # TableChart, PieChart... by viz_type

chart.slice_name = "Sales by region"
chart.save()  # PUT with the fields the API accepts on update
```

`find_all()` walks every page and `count()` returns the total for a filter. The same methods exist on
`client.dashboards`, `client.datasets`, `client.databases`, `client.saved_queries`, `client.css_templates`
(CSS templates, applied to a dashboard through its `css` field) and `client.themes` (Superset 6.1 themes, see
"Dashboard themes").

Datasets:

```python
dataset = client.datasets.get_or_create("sales", database, schema="public")  # physical table
dataset.add_metric("revenue", "SUM(price * quantity)", d3format=",.2f")       # same name: updated
dataset.add_calculated_column("year", "EXTRACT(YEAR FROM sold_at)", type="INTEGER")
dataset.save()                 # metrics and columns are sent whole: Superset deletes the ones left out
dataset = dataset.refresh()    # columns synced with the table
copy = client.datasets.get(virtual_id).duplicate("sales_copy")              # virtual datasets only
```

`add_metric` and `add_calculated_column` need a dataset read with `client.datasets.get` (or returned by
the methods above): only it holds the stored metrics and columns.

Export and import:

```python
ids = [c.id for c in client.charts.iter_all()]       # pages requested as the iteration goes
client.charts.export(ids, "charts.zip", batch_size=50)  # one request per 50 ids, merged into one bundle
client.assets.import_file("charts.zip", passwords={"warehouse": "..."})  # the whole bundle at once
report = client.bundle_import.import_objects("charts.zip", passwords={"warehouse": "..."},
                                             continue_on_error=True, checkpoint="import.json")
report.imported, report.existing, report.failed      # one import per object, databases first
```

Roles and permissions (Flask-AppBuilder security API):

```python
from supersetapiplus import Role

role = Role(name="Viewer")
client.roles.add(role)
names = ["can read on Chart", "can read on Dashboard"]  # display names, as in a role file exported from the UI
role.set_permissions(client.permissions.find_by_display_names(names))  # replaces the whole list
[p.display_name for p in role.permissions()]
query = QueryStringFilter()
query.add("name", QueryOperator.EQUAL, "Public")
public = client.roles.find_one(query)
```

Subjects (Superset 7.0): editors, viewers and row level security rules refer to the subject of a user, role or
group, which Superset keeps for each of them. `client.subjects` reads them (the API is read-only):

```python
from supersetapiplus import SubjectType

subject = client.subjects.for_role(public.id)      # also for_user(user_id) and for_group(group_id)
subject.type == SubjectType.ROLE, subject.label    # (True, "Public")

dashboard.editors = [client.subjects.for_user(user_id)]  # charts, dashboards and datasets: subjects or their ids
dashboard.viewers = [subject]                            # dashboards and charts, with the ENABLE_VIEWERS flag
dashboard.save()                                         # read back as [{id, label, type}], sent as ids
```

The fields of Superset 6.1 still work and are deprecated (`DeprecationWarning`): `owners` (users) becomes
`editors` and a dashboard's `roles` become `viewers`; the library turns the users and roles into their subjects
before sending. Superset refuses to add viewers while `ENABLE_VIEWERS` is off (`UnprocessableEntityError`).

Row level security rules (the SQL clause Superset adds to the queries of some subjects on some datasets):

```python
from supersetapiplus import RowLevelSecurityFilterType, RowLevelSecurityRule

rule = RowLevelSecurityRule(
    name="Public sees active rows", filter_type=RowLevelSecurityFilterType.REGULAR,  # BASE: everyone but these
    tables=[dataset], subjects=[subject], clause="status = 'active'")  # datasets, subjects or their ids
# users=[user_id] takes users (and roles=[...], deprecated, roles): sent as their subjects.
# A Regular rule needs at least one subject; the library refuses one without it before sending.
client.row_level_security.add(rule)
rule.clause = "status <> 'archived'"
rule.save()
client.row_level_security.delete(rule.id)

# Idempotent setup: creates the rule, or replaces the rule with the same name; returns its id
client.row_level_security.create_or_update(rule)
```

## Creating a chart

```python
from supersetapiplus.charts.pie import PieChart
from supersetapiplus.charts.table import TableChart

datasource = client.datasets.get_datasource("sales")  # dataset by table name

pie = PieChart.instance(slice_name="Sales by region", datasource=datasource)
pie.add_simple_metric("count")          # name of a metric saved in the dataset
pie.add_simple_dimension("region")
pie.add_simple_filter("product", "A")
client.charts.add(pie)                  # returns the new id; pie.id is set

table = TableChart.instance(slice_name="Sales table", datasource=datasource)
table.add_custom_metric("Total sales", sql_expression="SUM(sales)")
table.add_simple_dimension("region")
client.charts.add(table)

rows = client.charts.get_chart_data(pie.id)[0]["data"]
# On 7.0, apply scoped static native-filter defaults of a saved dashboard:
# rows = client.charts.get_chart_data(pie.id, dashboard=dashboard)[0]["data"]
```

Chart types with their own keys (see the table of supported types):

```python
from supersetapiplus.charts.cal_heatmap import CalHeatmapChart
from supersetapiplus.charts.mixed_timeseries import MixedTimeseriesChart
from supersetapiplus.charts.word_cloud import WordCloudChart

words = WordCloudChart.instance(slice_name="Products", datasource=datasource)
words.add_simple_metric("count")
words.add_simple_dimension("product")      # the words: a word cloud has one dimension (series)
client.charts.add(words)

mixed = MixedTimeseriesChart.instance(slice_name="Sales over time", datasource=datasource)
mixed.set_x_axis("order_date")             # shared by query A and query B
mixed.add_simple_metric("count")           # query A; query B uses the `_b` keys (metrics_b, groupby_b...)
mixed.add_simple_dimension("region")
client.charts.add(mixed)

calendar = CalHeatmapChart.instance(slice_name="Daily sales", datasource=datasource)
calendar.add_simple_metric("count")
calendar.params.granularity_sqla = calendar.query_context.form_data.granularity_sqla = "order_date"
client.charts.add(calendar)
```

Reference lines over a timeseries chart (scatter, line, bar, area) are formula annotation layers, drawn by the
frontend from a mathjs expression of `x`; the layer is saved as the Explore annotation popover saves it:

```python
from supersetapiplus.charts.echarts_timeseries_scatter import EchartsTimeseriesScatterChart
from supersetapiplus.charts.types import AnnotationStyle

points = EchartsTimeseriesScatterChart.instance(slice_name="Daily orders", datasource=datasource)
points.set_x_axis("order_date")
points.add_simple_metric("count")
points.add_formula_annotation("Mean", "120")
points.add_formula_annotation("Upper limit", "150", style=AnnotationStyle.DASHED, color="#d62728",
                              show_label=True)
client.charts.add(points)
```

A Handlebars chart renders the rows of its query (`data` in the template) as HTML:

```python
from supersetapiplus.charts.handlebars import HandlebarsChart

notes = HandlebarsChart.instance(slice_name="Latest orders", datasource=datasource)
notes.add_raw_column("order_number")       # raw mode: one row per record
notes.add_raw_column("status")
notes.set_template("<ul>{{#each data}}<li>{{order_number}}: {{status}}</li>{{/each}}</ul>",
                   style="ul { margin: 0; }")
client.charts.add(notes)
```

A chart read from Superset keeps its stored `query_context`; call `chart.derive_query_context()` after
changing its `params` to store the one the UI would derive.

The timeseries line, bar and area charts and the mixed timeseries chart take custom ECharts options (the
"ECharts Options" control of Superset 6.1), merged by the frontend into the options the chart builds:

```python
mixed.set_echart_options({"legend": {"show": False}, "yAxis": {"axisLabel": {"color": "#666"}}})
mixed.set_echart_options(None)             # back to the default "{}"
```

Only the top-level keys Superset 6.1 accepts and static values are allowed (no formatter functions). Superset merges
objects key by key but replaces arrays and other values, so a `series` given there replaces the series of the chart.

## Building a dashboard

```python
from supersetapiplus import Dashboard
from supersetapiplus.dashboards.native_filters import FilterType

dashboard = Dashboard(dashboard_title="Sales")
client.dashboards.add(dashboard)

layout = dashboard.reset_layout()                # root, grid and title header, as the editor creates them
overview = layout.add_tab("Overview")
layout.add_markdown("## Sales by region", parent=layout.add_row(parent=overview), width=12, height=None)
row = layout.add_row(parent=overview)
layout.add_chart(pie, title="Share by region", parent=row, width=6)   # widths: 1-12 grid columns
layout.add_chart(table, parent=row, width=6)

filters = dashboard.json_metadata
filters.clear_native_filters()
region = filters.add_native_filter("Region", datasource.id, "region")
filters.add_native_filter("Product", datasource.id, "product", parent=region, charts=[table],
                          default_value=["A"])          # selected when the dashboard opens
filters.add_native_filter("Period", filter_type=FilterType.TIME)    # no dataset: time range filter

dashboard.save()
client.dashboards.attach_charts(dashboard)       # associates the charts of the layout with the dashboard
```

For common shapes, `layout.add_chart_grid(charts, columns=3)` places charts in rows of three and
`layout.add_chart_tabs({"Overview": [...], "Details": [...]}, columns=2)` creates one tab per title;
`layout.add_column(parent=row, width=6)` stacks components vertically, `add_chart(..., skip_existing=True)`
does not place a chart twice, and `layout.remove_chart(chart)` removes it with the rows left empty.

Before a dashboard is sent, its layout is checked against the rules of the dashboard renderer (the parent
and child types and nesting depths of the editor, cycles, components outside the tree):
`layout.problems()` lists them and `layout.validate()` raises. A layout built by the library must be valid
to be saved; a layout read from Superset is saved as read, with a `LayoutWarning` when it breaks a rule.

`client.dashboard_charts.add_chart(dashboard, chart, ...)` places a chart and associates it in one call;
`client.dashboards.copy()` copies a dashboard; `delete_many()` removes several objects at once. Dashboards
read from Superset are written back as read: only filters created by the library get recomputed scopes.

`dashboard.json_metadata.set_color_scheme("supersetColors")` sets the categorical color scheme and its
`color_scheme_domain`: the scheme's colors in the frontend registry of Superset 6.1.0, shipped with the package
(`supersetapiplus.dashboards.colors`). With a stale or missing domain the dashboard frontend asks to store it on every
visit (`PUT /api/v1/dashboard/<id>/colors`), which a user who cannot edit the dashboard gets refused. A scheme
configured on the instance (`EXTRA_CATEGORICAL_COLOR_SCHEMES`) takes its colors: `set_color_scheme(name, colors=[...])`.

`client.dashboard_colors.chart_labels(chart)` returns the labels a saved chart asks the dashboard color scale for
(series, slices, nodes or words, from its current data and the label rules of its plugin in Superset 6.1.0), or `None`
for charts without categorical colors (tables, big numbers, heatmaps); `dashboard_labels(dashboard_id)` gives them per
chart of a dashboard. They are what the dashboard's `map_label_colors` and `shared_label_colors` must cover. A word
cloud colors only the words that fit on the screen, so all the words of its query are returned.

Fill the label table explicitly after choosing the scheme, so labels keep the same colors across builds:

```python
dashboard.json_metadata.set_color_scheme("supersetColors")
labels = client.dashboard_colors.dashboard_labels(dashboard.id)
dashboard.set_label_colors_table(labels)
dashboard.save()
```

The default rule hashes each label and allocates in sorted label order, avoiding colors already assigned
within the same chart. A chart with more labels than the scheme has colors (the largest built-in scheme has
20) cannot have distinct ones: its colors repeat, each about the same number of times, and the result is still
the same on every build. This is the usual case of a word cloud, and it also applies to a chart with that many
series. A `LabelColorWarning` then says how many colors repeat in each chart. Explicit `label_colors` remain separate and their colors are reserved (ignoring
case). Shared labels are counted once per chart. A custom `rule(label, available_colors)` may choose one
of the available colors, which compare ignoring case and are stored as the scheme spells them. Allocation raises
`ValueError`, without changing the table, when no color scheme is set, when `label_colors` reserves every color,
and when charts that fit the scheme overlap so much that no distinct color is left for a label; the greedy
algorithm can also reject overlapping charts that another allocation could color. Use a larger palette in the
last two cases. Rebuild the table after changing the scheme or labels.
A word cloud includes every query word, while the frontend compares only words fitting the screen;
editors may still send a successful color-table PUT, while viewers cannot save that smaller set.

### Dashboard themes

A Superset 6.1 theme (an Ant Design configuration) can be bound to one dashboard. Its ECharts override tokens change
the charts drawn on that dashboard only: for every chart, or for one `viz_type`. An object given for `series` is
merged into each series of the chart, so its data and the Superset value formatter are kept:

```python
from supersetapiplus import Theme

theme = Theme(theme_name="Stacked bar labels")
theme.set_echarts_overrides(by_chart_type={
    "echarts_timeseries_bar": {"series": {"label": {"show": True, "position": "inside", "color": "#fff"}}},
})
client.themes.add(theme)

dashboard.set_theme(theme)   # or a theme id; set_theme(None) unbinds it
dashboard.save()
```

A dashboard saved without `set_theme` keeps the theme it has. A label placed inside the bar keeps the dark text
color of the theme unless the rule sets `color`. The theme configuration is checked as the 6.1 backend checks it
(`Theme.set_config`); the overrides take static values only, no formatter functions.

### Sizing charts to their content

A chart's height on a dashboard is fixed: a table with few rows leaves empty space below it, one with many rows
scrolls, and horizontal bars get thinner as they get more numerous. Give the layout what the chart shows and it
picks the height:

```python
from supersetapiplus.dashboards.layout.sizing import BarsContent, TableContent

layout.add_chart(table, "Sales by region", parent=row, width=6, height="auto",
                 content=TableContent(rows=8, labels=regions), max_rows=15)   # above 15 rows the table scrolls
layout.add_chart(bars, "Top products", parent=row, width=6, height="auto",
                 content=BarsContent(bars=10, labels=products))
layout.add_markdown("## Notes\n\nFigures of the last quarter.", width=12, height="auto")
```

Tables and pivot tables (`TableContent`: rows, labels, title, search box, pagination) and horizontal bars
(`BarsContent`: bars, labels, legend) are covered; the content stays in the library and is never written to
`position_json`. The formula comes from the chart's params; a `ChartRef` has none, so it is sized as a table
(`TableContent`) or horizontal bars (`BarsContent`) unless it declares its shape:
`ChartRef(chart_id, "Enrollments", shape=ChartShape.PIVOT_TABLE)` (`ChartShape` from the same `sizing` module).
A table's rows grow with the lines of its label. When the label column width is left to Superset, it changes with
the screen; `table.fix_label_column_width("region")` fixes it to the width the profile was calibrated with, and
`TableContent(..., fixed_label_width=True)` then estimates the rows as drawn.
Bar labels are wrapped by the query, so the chart shows the lines `BarsContent` was sized with:
`wrap_label_sql(expression, chars)` (from the `sizing` module) returns the PostgreSQL expression that wraps a label
as `wrap_label` does, for an adhoc column of the chart. It handles two pitfalls of Superset 6.1, which rewrites the
chart SQL: the newline is `chr(10)` (an `E'...'` string loses the regular expression backreference), and each line
starts with two spaces (the bar axis reserves a few px less than the longest label and clips its first letter).

```python
chart.add_custom_dimension("indicator", sql_expression=wrap_label_sql("indicator_name", 85))
```
When the layout is sent, the components placed with their content (and every markdown block)
are checked against it: `layout.sizing = "warn"` (default) emits a `SizingWarning` when a height cuts the content
or leaves too much empty space, `"strict"` raises `SizingError` (pivot tables, whose estimate is approximate, only
warn) and `"off"` skips the check.

The vertical native filter bar takes width from the grid, so text wraps more and charts need more height. The layout
of a dashboard leaves room for it when the dashboard has native filters shown vertically (the default orientation);
a layout on its own always does. `height="auto"` is computed when the component is placed, so add the native filters
first, or set the bar explicitly when the layout is built before them:

```python
dashboard.json_metadata.add_native_filter("Region", dataset=dataset_id, column="region")  # first the filters
layout.add_chart(table, "Sales by region", width=6, height="auto", content=TableContent(rows=8, labels=regions))

layout.vertical_filter_bar = True   # or: force it (False: filters on top, or none), then place the components
```

`client.dashboard_sizing.check(dashboard_id)` checks a dashboard already saved, without writing: it reads the
data each table, pivot table and bar chart shows and returns a report (`report.problems`, `report.summary()`).
A table's totals row (`show_totals`) takes the height of one more row. Components that scroll by design, such as a
table whose rows depend on the data or a free text table of fixed height, are listed in `scrolls` (chart ids or
component ids): a height below their content is not reported for them, more empty space than tolerated still is.

```python
report = client.dashboard_sizing.check(dashboard_id, max_rows=15, scrolls={chart_id, "CHART-free-text"})
```

`report.adjusted_layout()` returns a copy of the layout with the recommended height of each component that does
not fit; nothing is written until it is saved:

```python
dashboard = client.dashboards.get(dashboard_id)
dashboard.position_json = report.adjusted_layout()
dashboard.save()
```

The measures (chart frame, table rows, bar band, markdown styles) come from a profile calibrated in Chromium for
Superset 7.0.0 (the rc3 stack reports this normalized version), with the default theme on 1366 and 1920 px
screens (`bin/scripts/calibrate_sizing.py`). The 6.1 profile remains available explicitly. Measured
there: a table's label column left to Superset widens on the larger screen (`table.unfixed_label_chars_by_viewport`),
chart titles are not clamped (`frame.title_max_lines` is None: a long title wraps in as many lines as it needs) and
a horizontal bar takes 0.664 of its category band (`bars.bar_share`). Bar bounds can be given as the visible bar
thickness, converted with that ratio:

```python
profile = calibrated_profile()
profile = profile.model_copy(update={"bars": profile.bars.with_thickness(bar=30, min_bar=24, max_bar=40)})
layout.sizing_profile = profile
```

An instance with its own theme or CSS needs its own profile, calibrated with the CSS of its dashboards and written
outside the package, then loaded and set on the layout (`layout.sizing_profile = profile`) or passed to
`client.dashboard_sizing.check(..., profile=profile)`:

```bash
python bin/scripts/calibrate_sizing.py 7.0.0 --css dashboard.css --output sizing_profile.json
```

`client.dashboard_sizing.check_in_browser(dashboard_id)` looks at the dashboard itself: it opens it in Chromium on
each viewport of the profile, with the client's session (`client.enable_session_mode()`), and reports for each chart
and markdown block drawn whether its content scrolls, the empty space below a table or pivot table, the thickness of
horizontal bars and whether its title is clipped, against the profile's tolerances (`scrolls=` as in `check`). It
needs the `browser` extra and a Chromium (`CHROME_PATH`, or the one Playwright installs). Superset draws only the
tabs open when the dashboard loads: components in other tabs are reported as not shown. Each wait (opening the
dashboard, its charts drawn) may take `SUPERSET_API_PLUS_BROWSER_TIMEOUT` seconds (default 120, or `timeout=`), and
the browser verifies TLS certificates as the client does (`verify=False` ignores certificate errors). Bars are found
on the chart canvas by their saturated color: bars in grey or another low saturation color are not measured, and the
report says so in the component's `notes`.

```bash
pip install "superset-api-plus[browser]" && playwright install chromium
```

```python
report = client.dashboard_sizing.check_in_browser(dashboard_id)
print(report.summary())   # "Sales by region @ 1366 px: 180 px empty below the content (tolerated 112)", ...
```

## Errors

HTTP errors are mapped by status, whatever the body format: `UnauthorizedError` (401, also a rejected JWT),
`ForbiddenError` (403), `ResourceNotFoundError` (404) and `UnprocessableEntityError` (422), all subclasses of
`BadRequestError`, which carries the server `message` and the `errors` list. Logs mask passwords, tokens,
cookies and connection secrets.

---

## Project structure

The package is organized in layers; a layer imports only the layers below it (checked by `import-linter`):

```
supersetapiplus/
├── client.py      # SupersetClient: authentication and the resource repositories
├── services/      # operations across resources (charts and dashboards together)
├── charts/        # chart models per viz_type, buildQuery port, chart enums (charts/types)
├── dashboards/    # dashboard model, layout (position_json), native filters, json_metadata
├── resources/     # repositories (CRUD over HTTP); datasets, databases, saved queries, assets
├── auth/          # CSRF token and session mode
├── transport/     # HTTP session, retries, error mapping
└── core/          # models and serialization, fields, enums, masking of secrets (no HTTP)
```

Old module paths keep working with a `DeprecationWarning` (see the [CHANGELOG](CHANGELOG.md)).

---

## Development Setup

The test suites are described in [docs/testing.md](docs/testing.md) and the GitHub Actions workflows in
[docs/ci-pipeline.md](docs/ci-pipeline.md).

Dependencies are declared only in `pyproject.toml` (runtime `dependencies` and the `dev`, `test` and `graph`
extras) and locked in `uv.lock`. With [uv](https://docs.astral.sh/uv/):

```bash
uv sync --locked --all-extras        # creates .venv from the lock (Python from .python-version: 3.10)
uv run pytest tests/unit             # unit tests
uv lock --upgrade                    # refresh the lock to the newest allowed versions
uv build                             # sdist and wheel in dist/
```

Without uv, `pip install -e ".[dev,test]"` installs the same extras (the pre-commit hooks that import the
package need uv: they run with `uv run --locked`). If uv reports odd failures (a package that does not import
although its version is right), clear its cache with `uv cache clean`.

**Dependency floors.** The library runs inside an Airflow image installed with the official Airflow
constraints, so the runtime floors are the lowest versions the suite passes with, not the newest ones.
Check both ends after changing a dependency (`uv sync --resolution lowest-direct` would rewrite `uv.lock`, so
the floors are installed with `uv pip` in a separate environment):

```bash
uv venv /tmp/floors && VIRTUAL_ENV=/tmp/floors uv pip install --resolution lowest-direct ".[test]" \
  && /tmp/floors/bin/python -m pytest tests/unit                              # floors (CI job `lowest`)
uv sync --locked --all-extras && uv run pytest tests/unit                     # locked (newest)
uv pip install --constraint <airflow constraints URL> .                       # no conflict expected
```

### Pre-commit hooks

Install the hooks once per clone:

```bash
pre-commit install
```

On every commit they run, on the staged files:

- **ruff** (lint, configured in `pyproject.toml`) and **codespell**;
- **line endings**: files are normalized to LF (also enforced by `.gitattributes`);
- **complexity ratchet** (`bin/scripts/complexity_ratchet.py`): a commit is
  rejected when it adds a function with cyclomatic complexity above 10 (ruff C901) or makes an
  existing one more complex (no function of the package is above the limit today);
- **import layers** (`lint-imports`): the layer contracts of `[tool.importlinter]` in `pyproject.toml`;
- **Superset conformance**: request payloads and routes against the OpenAPI specification;
- **model attributes**: every enum declares its source in the Superset code, every `str` field is an enum
  or declared free text, and a new chart gets the params the UI gives it (see below);
- **mypy**: `mypy --strict` on the whole package (the legacy and compatibility modules listed in
  `[tool.mypy]` of `pyproject.toml` are exempt).

### Integration tests (test stack)

`docker-compose.yml` starts a disposable Superset (version set in `.env`, default 6.1.0) plus a
Postgres for test data. All settings come from `.env` (copy `.env.example`; `.env` is not versioned):

```bash
cp .env.example .env            # adjust SUPERSET_SECRET_KEY, credentials, port, version
docker compose -p superset-api-plus up -d --build
SUPERSET_INTEGRATION=1 pytest tests/integration -v
docker compose -p superset-api-plus down -v
```

The suite creates its own database, dataset, charts, dashboard and saved query (prefix
`zz-superset-api-plus-test`) and removes them. To target another instance instead, set
`SUPERSET_URL`, `SUPERSET_USERNAME`, `SUPERSET_PASSWORD` and `SUPERSET_TEST_DATABASE_URI`.

#### Tests on the Superset example dashboards

`tests/integration/test_examples/` has one module per example dashboard shipped with Superset
(`test_sales_dashboard.py`, `test_world_health.py`...). They run when the stack loads the examples
(`SUPERSET_LOAD_EXAMPLES=1` in `.env`; loading takes a few minutes) and are skipped otherwise. For each
dashboard (checks in `test_examples/checks.py`):

- **round trip** (read only): the dashboard and each chart placed on it, read and re-serialized with
  `to_json()`, give what Superset stored (`position_json`, `json_metadata`, `params`, `query_context`);
- **chart copies**: each chart of a modeled viz_type is copied through the library, with the query context
  derived from its params, and returns the data the original shows in the UI (an independent Explore query
  capture for that exact chart, replayed against `/api/v1/chart/data`);
- **dashboard copy**: a dashboard created through the library with the original layout and `json_metadata`,
  chart ids remapped to the copies as the Superset dashboard import does, reads back like the original.

Charts of a viz_type the library does not model yet are reported as `NotCoveredWarning` (in the pytest
warnings summary), not failed: the list shows what the library does not cover. They are copied through the
raw API, so the examples are never changed. The copies are removed at the end of each module.

The reference queries in `tests/fixtures/example_query_contexts_6.1.0.json` are generated by
`bin/scripts/extract_example_query_contexts.py 6.1.0`, with the same credentials and browser requirements as
`extract_query_contexts.py`. Captures are keyed by the example chart UUID, record the stored params and the
temporal columns of the dataset (what Explore reads to build the query), keep the key order of the Explore form_data
(buildQuery collects metrics and columns in that order) and are checked against the params;
missing or stale captures fail instead of falling back to the library's query builder. Charts whose copy returns
other data than the capture and that have an open issue are listed in `test_examples/known_divergences.py` and
reported as `KnownDivergenceWarning`; the check fails when one of them starts returning the data of the original. Regenerate them
from Explore when updating the examples or the target Superset version.

```bash
sed -i 's/^SUPERSET_LOAD_EXAMPLES=.*/SUPERSET_LOAD_EXAMPLES=1/' .env
docker compose -p superset-api-plus up -d --build      # wait until http://127.0.0.1:8089/health answers
SUPERSET_INTEGRATION=1 pytest tests/integration/test_examples -W always::UserWarning
```

In CI they run in the job `examples` of `.github/workflows/python-package.yaml`, in parallel with the other jobs,
with `SUPERSET_EXAMPLES_REQUIRED=1`: a stack that did not load the examples fails instead of skipping.

### Configuration through environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SUPERSET_API_PLUS_TIMEOUT_CONNECT` | `10` | connection timeout (s) |
| `SUPERSET_API_PLUS_TIMEOUT_READ` | `20` | read timeout (s) |
| `SUPERSET_API_PLUS_RETRIES` | `3` | retries on transient HTTP errors |
| `SUPERSET_API_PLUS_BACKOFF_FACTOR` | `0.5` | exponential backoff factor |

The examples in `examples/` read `SUPERSET_URL`, `SUPERSET_USERNAME` and `SUPERSET_PASSWORD`.

### Conformance with the Superset OpenAPI specification

`tests/unit/test_openapi_conformance.py` checks the library against an excerpt of the official
Superset OpenAPI specification (`tests/fixtures/superset_openapi_<version>.json`):

- POST/PUT payloads of charts, dashboards, datasets, databases and saved queries only carry
  fields accepted by `{Resource}RestApi.post/.put`, include the required ones and match the
  declared types;
- `POST_FIELDS`/`PUT_FIELDS` declared in each model are exactly the specification fields
  (the `/_info` endpoint is not a reliable source: in 6.1.0 charts report only `slice_name`);
- every route the library calls exists with the method used.

The specification types many fields only as `string`, while the Superset source defines them as
enums. An excerpt of the source (`tests/fixtures/superset_enums_<version>.json`, generated by
`bin/scripts/extract_superset_enums.py <version>`: backend and frontend enums, controlPanel `choices`,
option lists, settings and the Flask-AppBuilder filter operators) backs two checks:

- `tests/unit/test_enum_conformance.py`: every enum of the library declares its source and matches
  the official values (or, for free-form controls such as number formats, offers all of them);
- `tests/unit/test_attribute_types.py`: every `str` field of the models is declared free text with
  the reason; any other field must be typed with an enum.

The `superset-conformance` pre-commit hook runs the OpenAPI checks and the `model-attributes` hook
runs the attribute checks, whenever the library or the excerpts change. To target another Superset
version:

```bash
python bin/scripts/extract_openapi.py <version> > tests/fixtures/superset_openapi_<version>.json
python bin/scripts/extract_superset_enums.py <version> > tests/fixtures/superset_enums_<version>.json
# UI references (needs the test stack with SUPERSET_LOAD_EXAMPLES=1 and SUPERSET_VERSION=<version>):
SUPERSET_URL=... SUPERSET_USERNAME=... SUPERSET_PASSWORD=... python bin/scripts/extract_ui_references.py <version>
# UI defaults of a new chart (same stack, plus Playwright): checked by tests/unit/test_ui_defaults.py
SUPERSET_URL=... SUPERSET_USERNAME=... SUPERSET_PASSWORD=... python bin/scripts/extract_ui_defaults.py <version>
# point the fixture paths in tests/unit/test_*_conformance.py to the new files, run the tests and
# fix the reported divergences (POST_FIELDS/PUT_FIELDS, payloads, routes, enum values)
```

---

## License

Licensed under the **Apache License 2.0** (see `LICENSE`).

This project started as a fork of [opus-42/superset-api-client](https://github.com/opus-42/superset-api-client),
also licensed under the Apache License 2.0; see `NOTICE` for attribution.

---

## Author

Developed and maintained by **COSINF/DIGTI/IFRN**  
Information Systems Coordination  
Information Technology Management Directorate  
Federal Institute of Rio Grande do Norte
