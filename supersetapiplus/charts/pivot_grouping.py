"""Superset 7 pivot rollup levels (plugin-chart-pivot-table/src/plugin/utilities.ts)."""
from typing import Any


def client_aggregatable(metric: object) -> bool:
    """Only proven additive SIMPLE metrics permit frontend totals reduction."""
    if not isinstance(metric, dict) or metric.get("expressionType") != "SIMPLE":
        return False
    aggregate = metric.get("aggregate")
    if aggregate in ("SUM", "COUNT"):
        return True
    column = metric.get("column")
    generic = column.get("type_generic") if isinstance(column, dict) else None
    return aggregate in ("MIN", "MAX") and not isinstance(generic, bool) and generic == 0


def prefixes(dimensions: list[Any], totals: bool, subtotals: bool) -> list[list[Any]]:
    """Keep the leaf, enabled intermediate prefixes and enabled collapsed level."""
    return [dimensions[:length] for length in range(len(dimensions) + 1)
            if length == len(dimensions) or (totals if length == 0 else subtotals)]


def grouping_levels(form_data: dict[str, Any]) -> list[list[Any]]:
    """Ordered displayed levels, including percent denominators and combined-metric rules."""
    rows, columns = form_data.get("groupbyRows") or [], form_data.get("groupbyColumns") or []
    if form_data.get("transposePivot"):
        rows, columns = columns, rows
    mode = form_data.get("showValuesAs")
    collapsed_rows = mode in ("percent_col", "percent_total")
    collapsed_columns = mode in ("percent_row", "percent_total")
    row_levels = prefixes(rows, bool(form_data.get("colTotals") or collapsed_rows), bool(form_data.get("rowSubTotals")))
    col_levels = prefixes(columns, bool(form_data.get("rowTotals") or collapsed_columns),
                          bool(form_data.get("colSubTotals")))
    levels = [(row, column) for row in row_levels for column in col_levels]
    if form_data.get("combineMetric"):
        levels = [level for level in levels if keep_combined_level(
            level, rows, columns, form_data.get("metricsLayout"), collapsed_rows, collapsed_columns)]
    return [[*row, *column] for row, column in levels]


def keep_combined_level(level: tuple[list[Any], list[Any]], rows: list[Any], columns: list[Any],
                        layout: object, collapsed_rows: bool, collapsed_columns: bool) -> bool:
    """Forced denominators survive the combined-metric subtotal filter."""
    row, column = level
    forced = (collapsed_rows and not row) or (collapsed_columns and not column)
    full = len(row) == len(rows) if layout == "ROWS" else len(column) == len(columns)
    return bool(forced or full)
