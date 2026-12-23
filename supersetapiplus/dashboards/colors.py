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
    """Assign colors in sorted label order, avoiding collisions within each chart.

    Fail explicitly if the deterministic greedy allocation cannot find a color. This does not
    attempt exhaustive graph coloring. Explicit colors are reserved across the entire dashboard.
    """
    available = list(dict.fromkeys(color.lower() for color in palette
                                  if color.lower() not in {value.lower() for value in explicit.values()}))
    charts = [set(labels) for labels in labels_by_chart.values()]
    labels = sorted(set().union(*charts)) if charts else []
    result: dict[str, str] = {}
    for label in labels:
        if label in explicit:
            continue
        neighbors = set().union(*(chart for chart in charts if label in chart))
        used = {result[other] for other in neighbors if other in result}
        choices = [color for color in available if color not in used]
        if not choices:
            raise ValueError(f"No available color for label {label!r}; use a larger palette.")
        chosen = rule(label, choices)
        if chosen not in choices:
            raise ValueError("The color rule must return one of the available palette colors.")
        result[label] = chosen
    shared = [label for label in labels if sum(label in chart for chart in charts) > 1]
    return result, shared
