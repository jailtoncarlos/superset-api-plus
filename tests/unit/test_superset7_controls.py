"""Pure option serialization and operator contracts from the pinned Superset 7.0 sources."""
import pytest

from supersetapiplus.charts.filters import filter_comparator
from supersetapiplus.charts.types import FilterOperatorType
from supersetapiplus.charts.pie import PieOption
from supersetapiplus.core.sentinels import MissingField


@pytest.mark.parametrize("operator", [FilterOperatorType.CONTAINS_ANY, FilterOperatorType.CONTAINS_ALL])
def test_multi_value_operators_keep_multiple_comparators(operator):
    assert filter_comparator(operator, ["one", "two"]) == ["one", "two"]
    assert filter_comparator(operator, "one") == ["one"]


@pytest.mark.parametrize("operator", [FilterOperatorType.IS_EMPTY, FilterOperatorType.IS_NOT_EMPTY])
def test_empty_operators_need_no_comparator(operator):
    assert filter_comparator(operator, None) is None


def test_new_control_defaults_do_not_appear_in_read_legacy_params():
    params = PieOption.from_json({"viz_type": "pie", "unknown_control": 17})
    assert isinstance(params.startAngle, MissingField)
    assert params.to_dict() == {"viz_type": "pie", "unknown_control": 17}


def test_new_enum_extractor_sources_preserve_the_6_1_contract():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[2] / "bin/scripts/extract_superset_enums.py"
    spec = importlib.util.spec_from_file_location("extract_enums", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.frontend_enums("6.1.0") == module.FRONTEND
    assert module.constant_choices("6.1.0") == module.CONST_CHOICES
    assert "table.totals_aggregate" not in {key for key, _, _ in module.choice_controls("6.1.0")}
    assert "table.totals_aggregate" in {key for key, _, _ in module.choice_controls("7.0.0rc3")}
