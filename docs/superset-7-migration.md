# Superset 7.0 migration (branch `superset-7`)

Changes of the `superset-7` branch, which prepares superset-api-plus 3.0.0 for Superset 7.0. `main` keeps the
Superset 6.1 line (releases 2.x) and is merged into this branch after every change, so this file lists only what
the branch adds. When Superset 7.0.0 final is out, the branch is merged into `main` and this list becomes the
3.0.0 entry of CHANGELOG.md (task #73).

Plan, impact and decisions: `docs/studies/analysis/2026-11-24-superset-7.0-impact-and-migration.md`; feature #53.
Validation: the test stack runs the newest Superset 7.0 release (`7.0.0rc3` today) with the example dashboards
(`SUPERSET_LOAD_EXAMPLES=1`, `tests/integration/test_examples/`); the version is pinned in `.env.example`.

## Changed

* Query building follows the 7.0.0rc3 frontend shared query helpers, time-series/mixed/table/word-cloud/histogram
  builders and operators (#62). Generated real browser fixtures cover 21 new-chart defaults, 22 representative
  queries, 73 probed control keys across 21 types, and 80 public example charts; query comparisons remain exact. The Big Number temporal axis takes the
  dataset default as its frontend control does. Pivot leaf columns now follow rows then columns (respecting
  transpose); the remaining pivot model/default/grouping_sets migration is still #61, and new model controls #63.
  The four stale-capture replay gaps for Sales, Slack, Video Game Sales and World Health are removed after real
  data comparisons passed. USA Births Names keeps a strict gap only for the identified original frontend request timeout: the original frontend SQL's
  SQLite 3.46.1 co-routine join plan exceeds the test stack's read timeout, so its full replay remains unverified.
  Lookup, copy, other-chart and SDK-derived query timeouts still fail normally.
  The pivot model's missing transposePivot=False default is a separate strict #61 gap; capture comparisons stay exact.

* Target: Superset 7.0. `client.server_version` warns (`UnsupportedServerVersionWarning`) on a server whose major
  version is not 7; version `3.0.0.dev0` until the release (#85).
* The OpenAPI conformance checks the requests against the 7.0.0rc3 specification. The fields 7.0 added that the
  library does not model yet (`uuid`, dashboard `description` and `theme_id`, dataset `currency_code_column`...) are
  listed in the test until #69.

* Test stack and CI on Superset 7.0.0rc3 (`ENABLE_VIEWERS` on, `SOFT_DELETE` at its default). The integration
  tests that still fail on 7.0 are listed with the task that fixes each in `tests/integration/known_7_0_gaps.py` and
  marked `xfail(strict=True)` on a 7.0 server, so a fixed test fails until its entry is removed (#66).

* `cal_heatmap` renders from the v1 chart data API (plugin-chart-calendar): `derive_query_context()` builds the
  timeseries query of its 7.0 buildQuery (time grain from `subdomain_granularity`), so `get_chart_data()`, reports and
  alerts return the calendar series. `LEGACY_API_VIZ_TYPES` is empty and `LegacyChartDataWarning` is no longer
  emitted (kept for compatibility) (#60).

## Compatibility fixes found while checking #53

* Dashboard `fetch()` records reloaded editor/viewer relations as server state, matching the
  base repository. Clearing deprecated `roles` or `owners` after reload now revokes those subjects;
  a later explicit assignment to `viewers`/`editors` remains protected. The real integration test
  found the bug on the unchanged migration baseline, independently of #62.
* Example dashboard copy checks compare only `chartsInScope` membership independently of ID order.
  Superset 7.0.0rc3 (`c872f24`, `superset/dashboards/filter_scope.py`) recomputes scope caches in
  dashboard chart relationship order; a copy's new IDs need not retain the original's ordering.
  Requests, production serialization and remapping remain lossless. Missing, extra and duplicate
  scope IDs still fail, and other list ordering is still checked exactly. This does not claim
  completion of the native filter migration (#72), additive fields (#69), or the parent #53.

## Deprecated

* `owners` (users) on charts, dashboards and datasets, and a dashboard's `roles`: the fields Superset 7.0 replaced
  with `editors` and `viewers`; `roles` on row level security rules, replaced with `subjects` (and `users`). They
  still work: before sending, their users and roles are turned into subjects, with a `DeprecationWarning`. As on
  Superset 6.1, assigning them replaces the list (a role left out loses its access; an empty list clears it),
  keeping the subjects the code itself put in the new field; RLS `users` adds (#57, #58, #59).

## Added

* Superset 7.0 excerpts `tests/fixtures/superset_openapi_7.0.0rc3.json` and `superset_enums_7.0.0rc3.json`, generated
  by the extractors from the `7.0.0rc3` tag. The enum extractor reads the calendar plugin from
  `plugins/plugin-chart-calendar` and drops `pivot_table_v2.aggregateFunction` from 7.0 on, and leaves out of
  `migrated_viz_types` the migrations behind a feature flag (`table` → `ag-grid-table`); the 6.1.0 excerpts it
  regenerates are unchanged. The conformance tests still read the 6.1.0 excerpts until the models move to 7.0
  (#55).
* Subjects: `client.subjects` (read-only, `/api/v1/security/subject/`) with `for_user`, `for_role` and `for_group`,
  the `Subject` model and the `SubjectType` enum (`superset/subjects/types.py`, in the enum extractor from 7.0 on),
  the principal that editors, viewers and row level security rules refer to in 7.0 (#56).
* Editors and viewers: charts, dashboards and datasets have `editors`, and charts and dashboards `viewers` (with the
  `ENABLE_VIEWERS` feature flag; without it Superset refuses to add viewers, `UnprocessableEntityError`): subjects,
  read as objects and sent as ids (#57, #58).
* Soft delete (`SOFT_DELETE`, on by default in 7.0): a deleted chart, dashboard or dataset is archived.
  `find_archived()`, `restore(uuid)` and `purge(uuid)` on `client.charts`, `client.dashboards` and `client.datasets`
  (a dataset is purged with the impact token of `purge-impact`); the three models read their `uuid`. `get_or_create`
  of a table whose dataset is archived raises `UnprocessableEntityError` naming it. The integration tests purge what
  they archive, so a database can be deleted and a second run reuses the names (#65).
* Row level security rules name `subjects`; `users` takes users, sent as their subjects. A Regular rule without any
  subject is refused before sending, as Superset 7.0 requires one (#59).

### CSRF renewal by error type (#68)

Credential renewal also recognizes the SIP-40 `CSRF_ERROR` type even when its message does not contain
`CSRF`. The source is `superset/views/error_handling.py:257-273` at official 7.0.0rc3 commit
`c872f24ad025650d9691544e43163057278c65dd`. Existing text-based recovery and the session-cookie distinction remain;
disabled CSRF support never renews on this error. Synthetic response tests check both a successful replay and a
second rejection, which must propagate after a single renewal. This contribution does not claim a new live-server
authentication measurement.

### New controls and enum values (#63)

Chart options now expose the 7.0 advanced analytics and visual controls, including resampling range filling,
full-range comparisons, tooltip truncation, label positions, pie angles, box plot sliders and summary
aggregation. New charts use the captured 7.0 axis title margins and control defaults. Closed choices are
source-backed enums. Backend enums include multi-value columns and operators, Arrow results, semantic views,
CSRF errors and the new statistical aggregates; number formats include the new length and throughput choices.
The enum extractor keeps its 6.1 paths and adds the new sources only for 7.0.

The removed pivot aggregate control and pivot model defaults remain tracked separately in #61. Their exact
UI-default mismatches remain strict expected failures; other chart/default comparisons use the real 7.0 captures.

### Pivot model and non-additive rollups (#61)

New pivot charts omit the removed `aggregateFunction` control and use `showValuesAs="actual"`,
`transposePivot=False` and the captured subtotal-position defaults. The legacy aggregate enum/attribute remains
available so reading and writing old stored params preserves their values.

The query port emits ordered `grouping_sets` for non-additive metrics, including enabled totals/subtotals and
percent denominator levels. Only SIMPLE SUM/COUNT and numeric MIN/MAX metrics use frontend rollup reduction.
Saved metrics, SQL metrics and other aggregates require database rollups. Transpose, combined metrics and
repeated dimension labels follow the official plugin's rules. The leaf dimension emission order already
implemented in #62 is retained. A real Chromium capture on a synthetic AVG pivot and real saved-chart replay
verify the new query against the 7.0 frontend and backend; 6.1 fixtures remain unchanged.

### Additive resource fields and create responses (#69)

Datasets expose `currency_code_column` and accept `template_params` at creation; dashboards expose
`description`. Chart updates accept `normalization_changes`. Charts, dashboards and datasets accept an optional
UUID on create/update, and `add()` stores the UUID returned by the server alongside the new id. As before 7.0,
`add()` of an object read from Superset creates a copy with a fresh identity: neither the id nor the UUID that was
read is sent (the server refuses a UUID already in use with a 422). A UUID assigned in the code is sent:
to copy an object whose `uuid` you assigned and then saved with `save()`, set it to `None` before `add()`, or the
server answers 422.

New dashboard metadata omits legacy `filter_scopes` and includes the 7.0 `expand_all_slices=False` and
`map_label_colors={}` defaults. Metadata read from the server remains lossless, including legacy keys and
absence. The backend `async_mode` choices are represented by `DashboardAsyncMode` and extracted from the
pinned schema. Export/import checks recognize `tags.yaml` as a bundle sidecar rather than an independently
imported resource. The Misc Charts copy differs only in scope ordering, which the comparison ignores.

### Managed resources and input validation (#67)

Chart, dashboard and dataset PUT schemas accept `is_managed_externally` for wire compatibility but discard it
(`superset/utils/schema.py`, `DiscardIsManagedExternallyMixin`). Their update payloads therefore omit the
flag; reading it and lossless serialization retain it. Creation fields and database behavior are unchanged.
Already externally managed entities reject updates (including dataset refresh and version restore) with 403,
reported as `ForbiddenError`; clearing the flag in a PUT cannot bypass that server policy.

The 7.0 server validates dashboard CSS and chart/dashboard external URLs. External URLs must be absolute HTTP
or HTTPS URLs with a host; invalid schemes and relative URLs are rejected. Dashboard CSS rejects executable
constructs such as expression(), script URL schemes and dangerous imports. These checks remain authoritative
on the server, whose validation errors are surfaced by the client; no local CSS parser is introduced.

### JWT identity on public endpoints (#71)

Superset 7.0 security manager request_loader hydrates Bearer identity before public endpoint checks. JWT
remains the default even when Public has Dashboard read permissions. The real integration test strips Cookie
from GET requests (writes retain the anonymous CSRF session cookie), verifies the JWT user's creator subject and read/update behavior, and restores Public's
original permission list in finally. Session mode remains available, including login_path for service accounts;
Superset 6.1 permissive-Public deployments retain the documented session workaround.

### Server-applied dashboard filter defaults (#72)

`client.charts.get_chart_data(chart_id, dashboard=dashboard_or_id)` sends `filters_dashboard_id` so Superset
applies in-scope static native-filter defaults. The result remains the existing list of query results. The
older `dashboard_id` argument retains its membership-check behavior; conflicting arguments or an unsaved
Dashboard are rejected before a request. Server status metadata remains available through the raw API response.

Scope caches require charts associated with the saved dashboard, not merely present in position_json.
Library-created dividers now have empty chartsInScope/tabsInScope, matching the 7.0 backend; read metadata stays
lossless. Real tests compare stored scope membership, applied/not_applied statuses, filtered rows and an excluded
chart. Both prior native-filter strict expected failures are removed after real passes.

### Null query-context datasource repair retained (#136)

Superset 7.0 resolves dashboard datasets from the associated chart even if the stored query_context datasource
id or type is null. The chart data endpoint still rejects either null with 400, so the SDK retains its existing
read repair and NullQueryContextDatasourceWarning. Saving the repaired chart restores chart data while
preserving unrelated stored params/context. Real synthetic tests cover null id, null type and both: datasets
work before repair, raw chart data fails, then the warning/repair/save restores the original result rows.
The 6.1 datasets 422 expectation remains version-specific. No repair algorithm or params/context disagreement
guard was changed.

### Browser sizing and verified 7.0 geometry (#137)

The 7.0 ChartHolder, AnchorLink and Markdown ids/classes remain compatible with the measurement lookup.
The table plugin now reserves an inner inset before passing dimensions to DataTable; the calibration script
measures DataTable's actual inline-sized wrapper rather than the outer Styles element, with the legacy selector
retained as a fallback. The 7.0 calibration pivot uses an additive SIMPLE COUNT: the plugin deliberately ignores
cell limits for saved/non-additive metrics, so the old saved-count fixture could not provide bounded calibration.

The existing script generated and verified sizing_profile_7.0.0.json in Chromium against the rc3 stack, whose
/version endpoint reports normalized 7.0.0. Provenance records browser, font, viewports, theme, public dataset,
policy and minimum-height verification. That profile is now the branch default; the generated 6.1 profile remains
unchanged and explicitly loadable. No hand-adjusted geometry or arbitrary tolerance increase is used.

### Physical dataset lookup and catalog identity (#138)

The pinned 7.0 API's schema-qualified get_or_create lookup uses the catalog supplied literally, including null,
while CreateDatasetCommand fills an omitted catalog from the database default. On the local stack, creation
succeeds but repeating the omitted-catalog lookup returns 422 already-exists. Reusing the catalog returned by
creation makes the full-identity lookup succeed. The SDK does not guess a catalog or hide unrelated 422 errors.
While the server has this defect (#175), pass the catalog when you repeat the call:
`client.datasets.get_or_create(name, database, schema=schema, catalog=dataset.catalog)`, where `dataset` is what
the first call returned.

The local SQLite metadata schema also retains legacy UNIQUE(table_name); the historical Superset migration
attempts unsupported constraint alteration and suppresses its exception. No metadata schema or server migration
was changed here. The real refresh/duplicate/create/repeat test now uses the normalized returned catalog and
passes without its old expected-failure marker. The omitted-catalog upstream defect and legacy constraint
remain unresolved; the report to Superset is tracked in #175.

### Permission-denial response contract (#139)

A 403 from the chart-data permission decorator on Superset 7.0.0rc3 is a FAB 5.3
JSON message (`{"message": "Forbidden"}`), without a SIP-40 `errors` list. The SDK
already maps by HTTP status: it keeps `ForbiddenError.message`, leaves `errors`
absent when the server omitted it, and preserves a SIP-40 list whenever present.
No production exception repair is needed. The integration expectation now follows
the server version instead of requiring the 6.1 error list on 7.0.

Sources: official Superset commit `c872f24ad025650d9691544e43163057278c65dd`,
`superset/charts/data/api.py:260-268` (`@protect()`); Flask-AppBuilder tag `v5.3.0`,
`flask_appbuilder/api/__init__.py:826-833` (`BaseApi.response_403`). This contribution
does not change authentication, permission enforcement, retries or request replay.

### Current routes and synthetic conformance payloads (#70)

Chart data uses GET `/api/v1/chart/{id}/data/` or POST `/api/v1/chart/data`; `/explore/` is the frontend UI route.
Legacy `/superset/explore*` routes appear only in explicitly historical 6.1 release/research material. Current
conformance payloads use 7.0 subjects, resource UUIDs, dashboard description/metadata and dataset currency/template
fields against the generated 7.0 OpenAPI. Historical fixtures remain unchanged. CHANGELOG links these development
notes without declaring a release.
