"""Categorical color schemes of the Superset frontend, for the color keys of a dashboard's ``json_metadata``.

On load, the dashboard frontend (``src/dashboard/actions/dashboardState.ts``, Superset 6.1.0) compares the stored
``color_scheme_domain`` with the colors of ``color_scheme`` in its categorical registry and, when they differ, asks to
store the fresh ones (``PUT /api/v1/dashboard/<id>/colors``), which a user who cannot edit the dashboard gets refused.
The schemes of that registry are shipped in ``profiles/`` of this package, written by
``bin/scripts/extract_color_schemes.py`` from the frontend source of each version. An instance may register more
(``EXTRA_CATEGORICAL_COLOR_SCHEMES``): their colors are not known here.
"""
import functools
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from typing import Any

#: Superset version whose schemes are used when none is given (the target of this release line).
DEFAULT_SCHEMES_VERSION = "6.1.0"


@dataclass(frozen=True)
class CategoricalColorScheme:
    """A categorical color scheme of the frontend registry: its id (the dashboard's ``color_scheme``), label and
    colors in order (the dashboard's ``color_scheme_domain``)."""
    id: str
    label: str
    colors: tuple[str, ...]


@functools.cache
def _registry(version: str) -> dict[str, Any]:
    path = resources.files(__package__).joinpath("profiles").joinpath(f"color_schemes_{version}.json")
    if not path.is_file():
        raise ValueError(f"no categorical color schemes for Superset {version}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def categorical_schemes(version: str = DEFAULT_SCHEMES_VERSION) -> dict[str, CategoricalColorScheme]:
    """The categorical schemes the frontend of `version` registers, by id, in registration order."""
    schemes: dict[str, dict[str, Any]] = _registry(version)["schemes"]
    return {scheme_id: CategoricalColorScheme(scheme_id, scheme["label"], tuple(scheme["colors"]))
            for scheme_id, scheme in schemes.items()}


def default_categorical_scheme(version: str = DEFAULT_SCHEMES_VERSION) -> str:
    """Id of the scheme the frontend of `version` uses by default (and in place of an unknown one)."""
    return str(_registry(version)["default"])


def categorical_scheme(scheme_id: str, version: str = DEFAULT_SCHEMES_VERSION) -> CategoricalColorScheme:
    """The categorical scheme `scheme_id` of the frontend of `version`; ValueError when it does not register it."""
    schemes = categorical_schemes(version)
    if scheme_id not in schemes:
        raise ValueError(f"unknown categorical color scheme {scheme_id!r}: Superset {version} registers "
                         f"{', '.join(schemes)}. For a scheme configured on the instance "
                         "(EXTRA_CATEGORICAL_COLOR_SCHEMES), pass its colors.")
    return schemes[scheme_id]


ColorRule = Callable[[str, Sequence[str]], str]


def stable_label_color(label: str, palette: Sequence[str]) -> str:
    """Choose a palette color reproducibly across Python processes."""
    if not palette:
        raise ValueError("A label color needs at least one available palette color.")
    return palette[int.from_bytes(hashlib.sha256(label.encode()).digest(), "big") % len(palette)]


def label_color_table(labels_by_chart: Mapping[int, Sequence[str]], palette: Sequence[str],
                      explicit: Mapping[str, str], rule: ColorRule = stable_label_color
                      ) -> tuple[dict[str, str], list[str]]:
    """Assign colors in sorted label order: the table (label -> color) and the labels drawn by two or more charts.

    A chart whose labels fit the palette gets distinct colors; ValueError when the greedy allocation cannot do it
    (it does not attempt exhaustive graph coloring). A chart with more labels than colors, as most word clouds,
    repeats colors, each one as few times as the other charts allow, and does not restrict the others.
    Explicit colors are reserved across the entire dashboard. Colors compare ignoring case and keep the spelling of
    `palette`.
    """
    reserved = {color.lower() for color in explicit.values()}
    spelling: dict[str, str] = {}
    for color in palette:
        if color.lower() not in reserved:
            spelling.setdefault(color.lower(), color)
    available = list(spelling.values())
    charts = [set(labels) for labels in labels_by_chart.values()]
    labels = sorted(set().union(*charts))
    result: dict[str, str] = {}
    for label in labels:
        if label in explicit:
            continue
        repeated: Counter[str] = Counter()  # in the charts that cannot give each label its own color
        taken: set[str] = set()
        for chart in charts:
            if label in chart:
                used = [result[other] for other in chart if other in result]
                if len(chart - explicit.keys()) > len(available):
                    repeated.update(used)
                else:
                    taken.update(used)
        free = [color for color in available if color not in taken]
        if not free:
            raise ValueError(_no_color_message(label, palette, available))
        fewest = min(repeated[color] for color in free)
        choices = [color for color in free if repeated[color] == fewest]
        chosen = spelling.get(rule(label, choices).lower())
        if chosen not in choices:
            raise ValueError("The color rule must return one of the available palette colors.")
        result[label] = chosen
    shared = [label for label in labels if sum(label in chart for chart in charts) > 1]
    return result, shared


def repeated_colors(labels_by_chart: Mapping[int, Sequence[str]], table: Mapping[str, str]) -> dict[int, int]:
    """How many colors of `table` two or more labels of the same chart use, for the charts where that happens."""
    result = {}
    for chart_id, labels in labels_by_chart.items():
        uses = Counter(table[label].lower() for label in set(labels) if label in table)
        if repeated := sum(times > 1 for times in uses.values()):
            result[chart_id] = repeated
    return result


def _no_color_message(label: str, palette: Sequence[str], available: Sequence[str]) -> str:
    if not palette:
        return f"No color for label {label!r}: call json_metadata.set_color_scheme() first."
    if not available:
        return f"No color for label {label!r}: label_colors reserves every color of the scheme; use a larger palette."
    return (f"No color for label {label!r}: the charts that draw it already use the {len(available)} available "
            "colors; use a larger palette.")
