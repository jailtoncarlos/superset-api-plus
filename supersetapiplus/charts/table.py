"""Charts."""
from dataclasses import replace
from typing import Any, ClassVar

from pydantic import Field

from supersetapiplus.charts.charts import Chart
from supersetapiplus.charts.metric import AdhocMetricColumn, Metric, OrderBy
from supersetapiplus.charts.options import Option
from supersetapiplus.charts.queries import ColumnConfig, Query
from supersetapiplus.charts.query_context import QueryContext
from supersetapiplus.charts.types import (
    ChartType,
    ComparisonColorScheme,
    ComparisonType,
    DateFormatType,
    MetricType,
    PercentMetricCalculation,
    QueryModeType,
    ResultFormat,
    ResultType,
    TimeGrain,
    TotalsAggregate,
)
from supersetapiplus.core.api_model import ApiModel
from supersetapiplus.core.typing import SerializableOptional
from supersetapiplus.dashboards.layout.sizing import SizingProfile, calibrated_profile
from supersetapiplus.exceptions import ValidationError


class TableOptionBase(Option):
    # Dimensions are optional in the UI (a table in raw mode or with metrics only, mixed series, pivot rows).
    _require_groupby: ClassVar[bool] = False
    conditional_formatting: SerializableOptional[list[Any]] = None
    temporal_columns_lookup: SerializableOptional[dict[str, bool]] = None
    annotation_layers: SerializableOptional[list[Any]] = None


class TableOption(TableOptionBase):
    totals_aggregate: TotalsAggregate = Field(default_factory=lambda: TotalsAggregate.ORIGINAL)
    row_limit: SerializableOptional[int] = 10000
    viz_type: ChartType = Field(default_factory=lambda: ChartType.TABLE)
    order_desc: SerializableOptional[bool] = True
    time_grain_sqla: SerializableOptional[TimeGrain] = Field(default_factory=lambda: TimeGrain.DAY)
    comparison_type: SerializableOptional[ComparisonType] = Field(default_factory=lambda: ComparisonType.VALUES)
    percent_metric_calculation: SerializableOptional[PercentMetricCalculation] = Field(
        default_factory=lambda: PercentMetricCalculation.ROW_LIMIT)
    query_mode: QueryModeType = Field(default_factory=lambda: QueryModeType.AGGREGATE)

    order_by_cols: list[Any] = Field(default_factory=list)

    server_pagination: SerializableOptional[bool] = False
    server_page_length: SerializableOptional[int] = 10
    show_totals: SerializableOptional[bool] = False

    table_timestamp_format: DateFormatType = Field(default_factory=lambda: DateFormatType.SMART_DATE)
    page_length: SerializableOptional[int] = None
    include_search: SerializableOptional[bool] = None
    show_cell_bars: bool = True

    align_pn: SerializableOptional[bool] = None
    color_pn: bool = True
    allow_rearrange_columns: SerializableOptional[bool] = None

    table_filter: SerializableOptional[bool] = None
    granularity_sqla: SerializableOptional[str] = None

    column_config: SerializableOptional[dict[str, ColumnConfig]] = None

    all_columns: SerializableOptional[list[Any]] = Field(default_factory=list)
    percent_metrics: SerializableOptional[list[Any]] = Field(default_factory=list)
    allow_render_html: SerializableOptional[bool] = True
    comparison_color_scheme: SerializableOptional[ComparisonColorScheme] = None

    timeseries_limit_metric: SerializableOptional[Metric] = None

    force: SerializableOptional[bool] = None
    result_format: SerializableOptional[ResultFormat] = None
    result_type: SerializableOptional[ResultType] = None

    def model_post_init(self, context: Any) -> None:
        super().model_post_init(context)
        # None becomes an empty list; MissingField (absent key, e.g. a table in raw mode) is kept.
        if self.metrics is None:
            self.metrics: list[Metric] = []
        if self.server_page_length == 0:
            self.server_page_length = 10

    def validate(self) -> None:  # type: ignore[override]  # facade method, not pydantic's deprecated classmethod
        super().validate()
        # In raw mode the table lists columns (all_columns) and does not use metrics.
        if str(self.query_mode) == str(QueryModeType.RAW):
            if not self.all_columns:
                raise ValidationError(message='Field all_columns cannot be empty when query_mode is raw.',
                                      solution='Inform the columns to be listed in all_columns.')
        # In aggregate mode Superset accepts only dimensions (distinct values), only
        # metrics, or both; only a table with none of the three is invalid.
        elif not (self.metrics or self.groupby or self.percent_metrics):
            raise ValidationError(message='Fields metrics, groupby and percent_metrics cannot all be empty.',
                                  solution='Use one of the add_simple_metric, add_custom_metric or '
                                           'add_simple_dimension methods.')

    def _add_column_config(self, label:str, column_config:ColumnConfig) -> None:
        if not isinstance(self.column_config, dict):
            self.column_config = {}
        self.column_config[label] = column_config


class TableFormData(TableOption):
    pass


class TableQueryObject(Query):
    granularity: SerializableOptional[str] = None
    time_offsets: list[str] = Field(default_factory=list)
    post_processing: list[Any] = Field(default_factory=list)



class TableQueryContext(QueryContext):
    form_data: TableFormData = Field(default_factory=TableFormData)
    queries: list[TableQueryObject] = Field(default_factory=list)

    @staticmethod
    def _table_order(automatic_order: OrderBy) -> OrderBy:
        # In the table the default direction is descending: invert the request on a copy, without changing
        # the caller's OrderBy (which may be the default value shared between calls).
        if not automatic_order:
            return automatic_order
        return replace(automatic_order, sort_ascending=not automatic_order.sort_ascending)

    def _add_simple_metric(self, metric: str, automatic_order: OrderBy) -> None:
        super()._add_simple_metric(metric, self._table_order(automatic_order))

    def _add_custom_metric(self, label: str,
                           automatic_order: OrderBy,
                           column: AdhocMetricColumn | None = None,
                           sql_expression: str | None = None,
                           aggregate: MetricType | None = None) -> None:
        super()._add_custom_metric(label, self._table_order(automatic_order), column, sql_expression, aggregate)

    def validate(self) -> None:  # type: ignore[override]  # facade method, not pydantic's deprecated classmethod
        super().validate()
        # gather all query metrics into one list
        query_metrics = [qm for q in self.queries if isinstance(q.metrics, list) for qm in q.metrics]
        # keep the form_data metrics that do not appear in query_metrics; in raw mode the table buildQuery sends
        # no metrics, and Explore keeps those of the aggregate mode in the form_data
        form_data_metrics = self.form_data.metrics if isinstance(self.form_data, ApiModel) else []
        if not isinstance(form_data_metrics, list) \
                or str(getattr(self.form_data, "query_mode", None)) == str(QueryModeType.RAW):
            form_data_metrics = []
        missing = [fm for fm in form_data_metrics if fm not in query_metrics]
        if missing:
            raise ValidationError(
                message=f'These metrics from form_data are missing in queries.metrics: {missing}',
                solution="Use add_simple_metric or add_custom_metric to ensure integrity."
            )

    def _default_query_object_class(self) -> type[Query]:
        return TableQueryObject


class TableChart(Chart):
    VIZ_TYPE: ClassVar[ChartType] = ChartType.TABLE
    viz_type: ChartType = Field(default_factory=lambda: ChartType.TABLE)
    params: TableOption = Field(default_factory=TableOption)
    query_context: TableQueryContext = Field(default_factory=TableQueryContext)

    def add_simple_metric(self, metric: MetricType,
                          automatic_order: OrderBy = OrderBy(),
                          column_config: ColumnConfig | None = None) -> None:
        super().add_simple_metric(metric, automatic_order)
        if column_config:
            self.params._add_column_config(str(metric), column_config)
            self.query_context.form_data._add_column_config(str(metric), column_config)


    def add_custom_metric(self, label: str,
                            automatic_order: OrderBy = OrderBy(),
                            column: AdhocMetricColumn | None = None,
                            sql_expression: str | None = None,
                            aggregate: MetricType | None = None,
                            column_config: ColumnConfig | None = None) -> None:
        super().add_custom_metric(label, automatic_order, column, sql_expression, aggregate)
        if column_config:
            self.params._add_column_config(label, column_config)
            self.query_context.form_data._add_column_config(label, column_config)

    def fix_label_column_width(self, column: str, profile: SizingProfile | None = None) -> int:
        """Fixes the width of the label column (``column_config[column].columnWidth``) to the width the sizing
        profile was calibrated with, so ``TableContent(fixed_label_width=True)`` estimates the rows as drawn.

        Args:
            column: the label column, as named in the chart data (a dimension name or an adhoc column label).
            profile: the sizing profile (default: the calibrated profile of the target Superset version).

        Returns the width in px. The other settings of the column are kept; params and form_data get the same value.
        """
        width = (profile or calibrated_profile()).table.label_column_width
        if width is None:
            raise ValueError("the sizing profile does not record the label column width it was calibrated with "
                             "(TableMeasures.label_column_width)")
        for target in (self.params, getattr(self.query_context, "form_data", None)):
            if not isinstance(target, TableOption):  # e.g. a chart read without a query context
                continue
            config = (target.column_config or {}).get(column) or ColumnConfig.from_json({})
            target._add_column_config(column, config.model_copy(update={"columnWidth": round(width)}))
        return round(width)

    @classmethod
    def _default_option_class(cls) -> type[Option]:
        return TableOption
