"""
Checks the calculation engine against expected values written out from the
baseline figures, so a silent formula change fails here even when the data is
unchanged. Fleet: 10 Type C school buses x 12,000 mi/yr, 12-year
holding period, unless stated.
"""

import json
from pathlib import Path

import pytest

from api.main import run_calculation_pipeline
from engine import emissions_calculator
from engine.emissions_calculator import calculate_pathway_emissions
from engine.models import ClimateConfig, FleetConfig, FleetInputPayload, RegionConfig
from engine.resolver import resolve_input_payload
from engine.tco_calculator import calculate_pathway_tco, electrolysis_carbon_intensity_kg_per_kg

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
LB_PER_KG = 2.20462


def _payload(state_prov="CA", vehicle_type="school_bus_typeC", cold=None):
    payload = FleetInputPayload(
        region=RegionConfig(state_prov=state_prov),
        fleet=FleetConfig(vehicle_type=vehicle_type, vehicle_count=10, annual_mileage_per_vehicle=12000, lifecycle_years=12),
        climate=ClimateConfig(cold_climate_flag=cold),
    )
    return resolve_input_payload(payload)


def _load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


# Emissions


def test_diesel_emissions_hand_computed():
    # 120,000 mi / 6.0 mpg = 20,000 gal x 22.45 lb/gal / 2,204.62 lb/t
    assert calculate_pathway_emissions("diesel", _payload()) == pytest.approx(203.663, abs=0.001)


def test_biodiesel_emissions_hand_computed():
    # 120,000 mi / 5.9 mpg x 17.96 lb/gal / 2,204.62
    assert calculate_pathway_emissions("biodiesel", _payload()) == pytest.approx(165.692, abs=0.001)


def test_cng_emissions_hand_computed():
    # 120,000 mi / 5.5 mi per DGE x 16.7 lb/DGE / 2,204.62
    assert calculate_pathway_emissions("cng", _payload()) == pytest.approx(165.273, abs=0.001)


def test_cng_factor_is_not_below_what_burning_the_gas_releases():
    # 6.384 lb CNG per DGE x 22,453 Btu/lb x 116.65 lb CO2 per million Btu
    combustion_floor = 6.384 * 22453 / 1e6 * 116.65
    stored = _load("afleet_baselines.json")["cng"]["emissions"]["carbon_intensity_combustion"]["default"]
    assert stored == pytest.approx(combustion_floor, rel=0.01)


def test_bev_emissions_hand_computed_mild_climate():
    # 120,000 mi x 1.7 kWh/mi x 430.0 lb/MWh / 1,000 / 2,204.62 (California, CAMX)
    assert calculate_pathway_emissions("bev", _payload("CA")) == pytest.approx(39.789, abs=0.001)


def test_bev_emissions_hand_computed_cold_climate():
    # Indiana is cold: 1.7 kWh/mi x 1.20 penalty, RFCW 916.1 lb/MWh
    assert calculate_pathway_emissions("bev", _payload("IN")) == pytest.approx(101.723, abs=0.001)


def test_bev_emissions_scale_linearly_with_grid_factor(monkeypatch):
    base = calculate_pathway_emissions("bev", _payload("TX"))
    entry = dict(emissions_calculator._GRID_FACTORS["ERCT"])
    entry["co2e_lb_per_mwh"] = entry["co2e_lb_per_mwh"] * 2
    monkeypatch.setitem(emissions_calculator._GRID_FACTORS, "ERCT", entry)
    assert calculate_pathway_emissions("bev", _payload("TX")) == pytest.approx(base * 2, abs=0.002)


def test_fuel_pathway_emissions_ignore_grid_factor(monkeypatch):
    fuels = ("diesel", "biodiesel", "cng")
    before = {ft: calculate_pathway_emissions(ft, _payload("TX")) for ft in fuels}
    entry = dict(emissions_calculator._GRID_FACTORS["ERCT"])
    entry["co2e_lb_per_mwh"] = 5000.0
    monkeypatch.setitem(emissions_calculator._GRID_FACTORS, "ERCT", entry)
    assert {ft: calculate_pathway_emissions(ft, _payload("TX")) for ft in fuels} == before


def test_electrolysis_carbon_intensity_hand_computed():
    # 57.5 kWh/kg x 0.430 lb/kWh x 0.45359237 kg/lb
    assert electrolysis_carbon_intensity_kg_per_kg("CA") == pytest.approx(11.215, abs=0.001)


# Cost


def test_diesel_tco_hand_computed_us():
    # capex 140,000 x 10 / 12 + fuel 20,000 gal x 6.522 + maintenance 120,000 mi x 0.225
    result = calculate_pathway_tco("diesel", _payload("CA"))
    assert result.currency == "USD"
    assert result.capex_vehicle_amortized == pytest.approx(116666.67, abs=0.01)
    assert result.opex_fuel == pytest.approx(130440.00, abs=0.01)
    assert result.opex_maintenance == pytest.approx(27000.00, abs=0.01)
    assert result.tco_total == pytest.approx(274106.67, abs=0.01)


def test_bev_tco_hand_computed_us():
    # Chargers: 10 L2 at 3,000 + 3,000; 2 DCFC at 27,900 + 62,700 -> 241,200 over 20 yrs.
    # Electricity: 204,000 kWh x 0.2739.
    # Charger O&M: hardware 85,800 x 0.005 + 12 x 255 comms + 85,800 x 0.07 / 20.
    result = calculate_pathway_tco("bev", _payload("CA"))
    assert result.capex_vehicle_amortized == pytest.approx(354166.67, abs=0.01)
    assert result.capex_infra_amortized == pytest.approx(12060.00, abs=0.01)
    assert result.opex_fuel == pytest.approx(55875.60, abs=0.01)
    assert result.opex_maintenance == pytest.approx(19200.00 + 429.00 + 3060.00 + 300.30, abs=0.01)
    assert result.tco_total == pytest.approx(445091.57, abs=0.01)


def test_every_region_has_its_own_diesel_and_electricity_price():
    baselines = _load("afleet_baselines.json")
    for code, entry in _load("state_crosswalk.json").items():
        table = "canadian_regional_pricing" if entry["country"] == "CA" else "us_regional_pricing"
        prices = baselines[table][code]
        assert prices["diesel"]["as_of_date"], code
        assert prices["electricity"]["source_agency"], code


def test_every_pathway_uses_the_regions_currency():
    for code, entry in _load("state_crosswalk.json").items():
        expected = "CAD" if entry["country"] == "CA" else "USD"
        for ft in ("diesel", "biodiesel", "bev", "hydrogen", "cng"):
            assert calculate_pathway_tco(ft, _payload(code)).currency == expected, (code, ft)


# Grid factor data


def test_grid_factor_value_fields_agree():
    for key, entry in _load("grid_factors.json").items():
        assert entry["grid_factor_lb_per_mwh"] == entry["co2e_lb_per_mwh"], key


def test_native_g_per_kwh_converts_to_stored_lb_per_mwh():
    for key, entry in _load("grid_factors.json").items():
        native = entry.get("co2e_g_per_kwh_native")
        if native is not None:
            assert round(native * LB_PER_KG, 1) == pytest.approx(entry["co2e_lb_per_mwh"], abs=0.05), key


def test_canadian_grid_factors_share_one_edition():
    editions = {
        entry["source_agency"].split(",")[0]
        for entry in _load("grid_factors.json").values()
        if entry["source_agency"].startswith("ECCC")
    }
    assert len(editions) == 1, editions


def test_us_grid_factors_share_one_egrid_release():
    releases = {
        entry["source_agency"].split("),")[0]
        for entry in _load("grid_factors.json").values()
        if entry["source_agency"].startswith("EPA eGRID")
    }
    assert len(releases) == 1, releases


# Assumptions matrix


def test_grid_factor_assumption_has_readable_label():
    output = run_calculation_pipeline(FleetInputPayload(region=RegionConfig(state_prov="ON")))
    bev = next(p for p in output.pathways if p.fuel_type == "bev")
    grid = next(a for a in bev.assumptions if a.param_id == "GRID_FACTOR_ON")
    assert grid.label == "Regional Grid Emissions Factor — ON"
