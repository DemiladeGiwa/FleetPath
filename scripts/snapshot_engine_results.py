"""
Writes tests/fixtures/engine_results_snapshot.json: full pipeline results for
every crosswalk region and supported vehicle class at the default fleet
profile. tests/test_engine_snapshot.py compares the live engine against it.

Regenerate only after a deliberate data or method change, and review the diff:
    python scripts/snapshot_engine_results.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.main import run_calculation_pipeline  # noqa: E402
from engine.emissions_calculator import get_grid_factor_lb_per_mwh  # noqa: E402
from engine.models import FleetConfig, FleetInputPayload, RegionConfig  # noqa: E402
from engine.vehicle_classes import SUPPORTED_VEHICLE_TYPES  # noqa: E402

SNAPSHOT_PATH = ROOT / "tests" / "fixtures" / "engine_results_snapshot.json"

PATHWAY_FIELDS = (
    "currency",
    "tco_total",
    "capex_vehicle_amortized",
    "capex_infra_amortized",
    "opex_fuel",
    "opex_maintenance",
    "incentives_applied",
    "lifecycle_co2e_tons",
    "hydrogen_supply",
)


def regions():
    crosswalk = json.loads((ROOT / "data" / "state_crosswalk.json").read_text(encoding="utf-8"))
    return sorted(crosswalk)


def scenario_key(region: str, vehicle_type: str) -> str:
    return f"{region}/{vehicle_type}"


def build_payload(region: str, vehicle_type: str) -> FleetInputPayload:
    return FleetInputPayload(
        region=RegionConfig(state_prov=region),
        fleet=FleetConfig(vehicle_type=vehicle_type),
    )


def compute_snapshot() -> dict:
    scenarios = {}
    for region in regions():
        for vehicle_type in SUPPORTED_VEHICLE_TYPES:
            output = run_calculation_pipeline(build_payload(region, vehicle_type))
            scenarios[scenario_key(region, vehicle_type)] = {
                "grid_factor_lb_per_mwh": get_grid_factor_lb_per_mwh(region),
                "verdict": {
                    "winner_pathway": output.verdict.winner_pathway,
                    "payback_years": output.verdict.payback_years,
                    "emissions_reduction_pct": output.verdict.emissions_reduction_pct,
                },
                "pathways": {
                    p.fuel_type: {field: getattr(p, field) for field in PATHWAY_FIELDS}
                    for p in output.pathways
                },
            }
    return {
        "fleet_profile": FleetConfig().model_dump(),
        "scenarios": scenarios,
    }


def main() -> None:
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(compute_snapshot(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {SNAPSHOT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
