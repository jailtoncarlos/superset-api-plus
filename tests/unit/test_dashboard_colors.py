"""Categorical color schemes of the frontend and the dashboard's color_scheme_domain: pure logic, no HTTP.

The 6.1.0 dashboard frontend (src/dashboard/actions/dashboardState.ts) asks to store the domain whenever the stored
``color_scheme_domain`` is not, color by color, the colors of ``color_scheme`` in its categorical registry; the
extraction script (bin/scripts/extract_color_schemes.py) is checked here on synthetic sources, without network.
"""
import importlib.util
import json
import re
import warnings
from pathlib import Path

import pytest

from supersetapiplus.dashboards import colors
from supersetapiplus.dashboards.metadata import Metadata
from supersetapiplus.exceptions import LabelColorWarning

SCRIPT = Path(__file__).parents[2] / "bin" / "scripts" / "extract_color_schemes.py"
spec = importlib.util.spec_from_file_location("extract_color_schemes", SCRIPT)
extractor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extractor)

SETUP_TS = """
  registerColorSchemes(
    getCategoricalSchemeRegistry(),
    [
      ...CategoricalFirst,
      ...CategoricalSecond,
      ...extraCategoricalColorSchemes,
    ],
    'secondColors',
  );
  registerColorSchemes(getSequentialSchemeRegistry(), [...SequentialCommon], 'superset_seq_1');
"""
INDEX_TS = """
export { default as CategoricalFirst } from './first';
export { default as CategoricalSecond } from './second';
"""
FIRST_TS = """
const schemes = [
  {
    id: 'firstColors',
    label: 'First Colors',
    colors: [
      '#111111',
      '#222222',
    ],
  },
  {
    id: 'otherColors',
    label: 'Other Colors',
    group: ColorSchemeGroup.Featured,
    colors: [
      // Full color
      '#aaaaaa',
      // Pastels
      '#BBBBBB',
    ],
  },
].map(s => new CategoricalScheme(s));
"""
SECOND_TS = FIRST_TS.replace("firstColors", "secondColors").replace("otherColors", "thirdColors")
SOURCES = {extractor.SETUP_PATH: SETUP_TS, f"{extractor.CATEGORICAL_DIR}/index.ts": INDEX_TS,
           f"{extractor.CATEGORICAL_DIR}/first.ts": FIRST_TS, f"{extractor.CATEGORICAL_DIR}/second.ts": SECOND_TS}


def fetch(sources):
    return lambda version, path: sources[path]


def test_the_registered_schemes_are_extracted_in_order_with_the_default():
    result = extractor.extract("9.9.9", fetch(SOURCES))
    assert list(result["schemes"]) == ["firstColors", "otherColors", "secondColors", "thirdColors"]
    assert result["schemes"]["otherColors"] == {"label": "Other Colors", "colors": ["#aaaaaa", "#BBBBBB"]}
    assert result["default"] == "secondColors"
    assert result["provenance"]["paths"][-1] == f"{extractor.CATEGORICAL_DIR}/second.ts"


def test_a_scheme_marked_default_wins_over_the_default_key():
    sources = dict(SOURCES)
    sources[f"{extractor.CATEGORICAL_DIR}/first.ts"] = FIRST_TS.replace(
        "label: 'First Colors',", "label: 'First Colors',\n    isDefault: true,")
    assert extractor.extract("9.9.9", fetch(sources))["default"] == "firstColors"


@pytest.mark.parametrize(("path", "source", "message"), [
    (extractor.SETUP_PATH, "setupColors();\n", "categorical registration"),
    (f"{extractor.CATEGORICAL_DIR}/index.ts", "export * from './first';\n", "no export"),
    (f"{extractor.CATEGORICAL_DIR}/first.ts", re.sub(r"'(#\w+)'", r'"\1"', FIRST_TS), "no color"),
    (f"{extractor.CATEGORICAL_DIR}/second.ts", "const schemes = [];\n", "no scheme"),
])
def test_a_source_whose_format_changed_fails_instead_of_giving_an_empty_set(path, source, message):
    with pytest.raises(SystemExit, match=message):
        extractor.extract("9.9.9", fetch({**SOURCES, path: source}))


def test_the_shipped_schemes_record_their_provenance_and_default():
    shipped = json.loads((Path(colors.__file__).parent / "profiles" / "color_schemes_6.1.0.json").read_text())
    assert shipped["provenance"]["tag"] == "6.1.0" and len(shipped["provenance"]["sha"]) == 40
    assert colors.default_categorical_scheme() == "supersetColors"
    assert colors.categorical_scheme("supersetColors").colors[:3] == ("#1FA8C9", "#454E7C", "#5AC189")
    assert len(colors.categorical_scheme("d3Category10").colors) == 10


def test_an_unknown_scheme_or_version_is_refused():
    with pytest.raises(ValueError, match="unknown categorical color scheme 'noSuchColors'.*EXTRA_CATEGORICAL"):
        colors.categorical_scheme("noSuchColors")
    with pytest.raises(ValueError, match="no categorical color schemes for Superset 0.0.0"):
        colors.categorical_schemes("0.0.0")


def test_setting_the_scheme_fills_the_domain_with_its_colors_in_order():
    metadata = Metadata()
    metadata.set_color_scheme("d3Category10")
    assert metadata.color_scheme == "d3Category10"
    assert metadata.color_scheme_domain == list(colors.categorical_scheme("d3Category10").colors)
    assert metadata.to_dict()["color_scheme_domain"] == metadata.color_scheme_domain


def test_changing_the_scheme_of_a_read_dashboard_rewrites_the_domain():
    metadata = Metadata.from_json({"color_scheme": "d3Category10", "color_scheme_domain": ["#1f77b4"]})
    metadata.set_color_scheme("lyftColors")
    assert metadata.color_scheme_domain == list(colors.categorical_scheme("lyftColors").colors)


def test_an_instance_scheme_takes_its_colors_and_no_scheme_clears_the_domain():
    metadata = Metadata()
    metadata.set_color_scheme("instanceColors", colors=["#123456", "#654321"])
    assert (metadata.color_scheme, metadata.color_scheme_domain) == ("instanceColors", ["#123456", "#654321"])
    metadata.set_color_scheme("")
    assert (metadata.color_scheme, metadata.color_scheme_domain) == ("", [])
    with pytest.raises(ValueError, match="unknown categorical color scheme"):
        metadata.set_color_scheme("instanceColors")


def test_label_table_is_deterministic_and_counts_distinct_charts():
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("custom", colors=["#AA0000", "#00BB00", "#0000CC"])
    dashboard.json_metadata.label_colors = {"fixed": "#aa0000"}
    dashboard.set_label_colors_table({2: ["b", "a", "a"], 1: ["fixed", "a"]})
    first = dashboard.json_metadata.map_label_colors.copy()
    assert first["a"] != first["b"]
    assert "fixed" not in first
    assert "#aa0000" not in first.values()
    assert dashboard.json_metadata.shared_label_colors == ["a"]
    dashboard.set_label_colors_table({1: ["a", "fixed"], 2: ["a", "b"]})
    assert dashboard.json_metadata.map_label_colors == first


def test_label_table_failure_keeps_previous_metadata():
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("custom", colors=["#abc", "#def"])
    dashboard.json_metadata.map_label_colors = {"previous": "#abc"}
    with pytest.raises(ValueError, match="larger palette"):
        dashboard.set_label_colors_table({1: ["a", "b"], 2: ["b", "c"], 3: ["a", "c"]})
    assert dashboard.json_metadata.map_label_colors == {"previous": "#abc"}
    with pytest.raises(ValueError, match="color rule"):
        dashboard.set_label_colors_table({1: ["a"]}, rule=lambda label, palette: "invalid")


def test_empty_labels_clear_the_table_and_shared_labels():
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.map_label_colors = {"old": "#abc"}
    dashboard.json_metadata.shared_label_colors = ["old"]
    dashboard.set_label_colors_table({})
    assert dashboard.json_metadata.map_label_colors == {}
    assert dashboard.json_metadata.shared_label_colors == []


def test_overlapping_charts_reserve_colors_for_every_neighbor():
    from supersetapiplus.dashboards.colors import label_color_table
    labels = {1: ["a", "b"], 2: ["b", "c"], 3: ["a", "c"]}
    palette = ["#aa0000", "#00bb00", "#0000cc"]
    table, shared = label_color_table(labels, palette, {}, lambda label, choices: choices[0])
    assert len(set(table.values())) == 3
    assert shared == ["a", "b", "c"]
    assert label_color_table(dict(reversed(list(labels.items()))), palette, {},
                             lambda label, choices: choices[0]) == (table, shared)
    with pytest.raises(ValueError, match="larger palette"):
        label_color_table(labels, palette[:2], {})


def test_all_reserved_palette_colors_fail_but_explicit_only_labels_need_no_palette():
    from supersetapiplus.dashboards.colors import label_color_table
    assert label_color_table({1: ["fixed"]}, [], {"fixed": "#abc"}) == ({}, [])
    with pytest.raises(ValueError, match="larger palette"):
        label_color_table({1: ["new"]}, ["#ABC"], {"fixed": "#abc"})


def test_word_cloud_with_more_words_than_colors_repeats_them_evenly():
    """dashboard_labels() returns every word of the query: up to 100 by default, and the largest scheme has 20 colors."""
    from supersetapiplus import Dashboard
    words = [f"word {index}" for index in range(100)]
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("supersetColors")
    with pytest.warns(LabelColorWarning, match=r"in chart 1: 20\. "):
        dashboard.set_label_colors_table({1: words, 2: ["word 1", "word 2", "South"]})
    table = dashboard.json_metadata.map_label_colors
    assert set(table) == {*words, "South"}
    assert set(table.values()) == set(dashboard.json_metadata.color_scheme_domain)
    times = [[table[word] for word in words].count(color) for color in set(table.values())]
    assert max(times) - min(times) <= 1
    assert len({table[label] for label in ("word 1", "word 2", "South")}) == 3  # the other chart fits the scheme
    with pytest.warns(LabelColorWarning):
        dashboard.set_label_colors_table({2: ["South", "word 2", "word 1"], 1: words[::-1]})
    assert dashboard.json_metadata.map_label_colors == table


@pytest.mark.parametrize("series", [4, 7])
def test_chart_with_more_series_than_colors_uses_every_color_before_repeating(series):
    from supersetapiplus.dashboards.colors import label_color_table
    palette, labels = ["#aa0000", "#00bb00", "#0000cc"], [f"series {index}" for index in range(series)]
    table, _ = label_color_table({1: ["fixed", *labels]}, [*palette, "#dddddd"], {"fixed": "#DDDDDD"})
    times = sorted(list(table.values()).count(color) for color in palette)
    assert sum(times) == series and times[-1] - times[0] <= 1


def test_chart_with_as_many_series_as_colors_gets_distinct_colors():
    from supersetapiplus.dashboards.colors import categorical_scheme, label_color_table
    palette = categorical_scheme("supersetColors").colors
    table, _ = label_color_table({1: [f"series {index}" for index in range(len(palette))]}, palette, {})
    assert sorted(table.values()) == sorted(palette)


def test_warning_says_how_many_colors_repeat_in_each_chart():
    """25 series on a scheme of 20 colors: five colors are used twice. Charts that fit the scheme are not named."""
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("supersetColors")
    cities = [f"city {index}" for index in range(25)]
    with pytest.warns(LabelColorWarning) as caught:
        dashboard.set_label_colors_table({7: cities, 8: ["other", "city 1"], 9: [*cities[:21], "city 1"]})
    (warning,) = caught
    assert "Colors repeated in chart 7: 5; chart 9: " in str(warning.message)
    assert "chart 8" not in str(warning.message)
    assert warning.filename == __file__


def test_no_warning_when_the_labels_fit_the_scheme():
    """Twenty labels on twenty colors, plus one label with a color of its own."""
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("supersetColors")
    dashboard.json_metadata.label_colors = {"fixed": "#123456"}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dashboard.set_label_colors_table({1: ["fixed", *(f"series {index}" for index in range(20))], 2: ["series 1"]})
    assert len(set(dashboard.json_metadata.map_label_colors.values())) == 20


def test_warning_turned_into_an_error_keeps_the_previous_table():
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("custom", colors=["#abc"])
    dashboard.json_metadata.map_label_colors = {"previous": "#abc"}
    with warnings.catch_warnings():
        warnings.simplefilter("error", LabelColorWarning)
        with pytest.raises(LabelColorWarning, match="chart 1: 1"):
            dashboard.set_label_colors_table({1: ["a", "b"]})
    assert dashboard.json_metadata.map_label_colors == {"previous": "#abc"}


def test_labels_with_an_explicit_color_do_not_count_against_the_scheme():
    """The chart draws four labels on a scheme of three colors, but one of them brings its own color."""
    from supersetapiplus.dashboards.colors import label_color_table
    palette = ["#aa0000", "#00bb00", "#0000cc"]
    table, _ = label_color_table({1: ["fixed", "a", "b", "c"]}, palette, {"fixed": "#123456"},
                                 lambda label, choices: choices[0])
    assert table == dict(zip("abc", palette, strict=True))
    # The chart fits the scheme, so it never repeats a color, even when the other charts leave none for "c".
    overlapping = {1: ["fixed", "a", "b", "c"], 2: ["a", "a2", "a3"], 3: ["a3", "c"]}
    with pytest.raises(ValueError, match="'c'"):
        label_color_table(overlapping, palette, {"fixed": "#123456"}, lambda label, choices: choices[0])


@pytest.mark.parametrize("stored", [{}, {"label_colors": None}])
def test_a_read_dashboard_without_explicit_colors_gets_its_table(stored):
    from supersetapiplus.dashboards.dashboards import Dashboard
    dashboard = Dashboard.from_json({"id": 1, "json_metadata": json.dumps(stored)})
    dashboard.json_metadata.set_color_scheme("d3Category10")
    dashboard.set_label_colors_table({1: ["a", "b"]})
    assert set(dashboard.json_metadata.map_label_colors) == {"a", "b"}
    assert not dashboard.json_metadata.label_colors  # what was read stays as it was


@pytest.mark.parametrize("stored", [{}, {"color_scheme_domain": None}])
def test_a_read_dashboard_without_a_scheme_domain_asks_for_the_scheme(stored):
    from supersetapiplus.dashboards.dashboards import Dashboard
    dashboard = Dashboard.from_json({"id": 1, "json_metadata": json.dumps(stored)})
    with pytest.raises(ValueError, match="set_color_scheme"):
        dashboard.set_label_colors_table({1: ["a"]})


def test_colors_compare_ignoring_case_and_keep_the_spelling_of_the_scheme():
    from supersetapiplus.dashboards.colors import label_color_table
    palette = ["#1FA8C9", "#1fa8c9", "#Ff0000", "#454E7C"]
    choices_seen = []

    def lowercase_rule(label, choices):
        choices_seen.append(list(choices))
        return choices[0].lower()

    table, _ = label_color_table({1: ["a", "b"]}, palette, {"fixed": "#FF0000"}, lowercase_rule)
    assert table == {"a": "#1FA8C9", "b": "#454E7C"}
    assert choices_seen == [["#1FA8C9", "#454E7C"], ["#454E7C"]]


def test_label_table_without_a_color_scheme_asks_for_one():
    from supersetapiplus import Dashboard
    with pytest.raises(ValueError, match="set_color_scheme"):
        Dashboard().set_label_colors_table({1: ["a"]})


def test_table_round_trip_keeps_explicit_and_shared_labels():
    from supersetapiplus import Dashboard
    dashboard = Dashboard()
    dashboard.json_metadata.set_color_scheme("supersetColors")
    dashboard.set_label_colors_table({1: ["a", "b"], 2: ["b", "c"]})
    stored = Dashboard.from_json(dashboard.to_dict())
    assert stored.json_metadata.to_dict() == dashboard.json_metadata.to_dict()
