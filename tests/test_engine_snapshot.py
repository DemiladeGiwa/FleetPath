"""
Pins full pipeline results for every region and vehicle class. A grid factor
or baseline update changes these numbers by design: run
scripts/snapshot_engine_results.py, then review the fixture diff to confirm
only the expected scenarios moved.
"""

import json
import math

import pytest

from scripts.snapshot_engine_results import SNAPSHOT_PATH, compute_snapshot

MONEY_TOL = 0.01
TONS_TOL = 0.001


def _load():
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def _diff(expected, actual, path=""):
    if isinstance(expected, dict) and isinstance(actual, dict):
        diffs = []
        for key in sorted(set(expected) | set(actual)):
            if key not in expected or key not in actual:
                diffs.append(f"{path}/{key}: missing on one side")
                continue
            diffs.extend(_diff(expected[key], actual[key], f"{path}/{key}"))
        return diffs
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)) and not isinstance(expected, bool):
        tol = TONS_TOL if path.endswith("co2e_tons") else MONEY_TOL
        if not math.isclose(expected, actual, abs_tol=tol):
            return [f"{path}: expected {expected}, got {actual}"]
        return []
    if expected != actual:
        return [f"{path}: expected {expected!r}, got {actual!r}"]
    return []


@pytest.fixture(scope="module")
def live_snapshot():
    return compute_snapshot()


def test_snapshot_covers_every_region_and_vehicle_class(live_snapshot):
    assert set(_load()["scenarios"]) == set(live_snapshot["scenarios"])


def test_engine_results_match_snapshot(live_snapshot):
    diffs = _diff(_load(), live_snapshot)
    assert not diffs, "Engine results moved:\n" + "\n".join(diffs[:40])


def test_snapshot_grid_factors_match_data_file(live_snapshot):
    for key, scenario in _load()["scenarios"].items():
        assert scenario["grid_factor_lb_per_mwh"] == live_snapshot["scenarios"][key]["grid_factor_lb_per_mwh"], key
