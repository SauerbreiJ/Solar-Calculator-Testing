"""Checks of the PV/T project model against PVGIS and basic balances. Run: python -m pytest tests -q"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from solar.project import (evaluate, ground_cover_ratio, load_inputs, per_m2_year, split_heat_demand,
                           demand_2023, SYS_LOSS)
from solar.collectors import PV_DEFAULT, PVT_DEFAULT, pv_efficiency, pvt_point

INP = load_inputs()


def test_tilted_irradiation_matches_pvgis():
    spec = per_m2_year(INP, 40)
    ht = sum(s["pv"]["HT"] for s in spec)
    assert abs(ht / INP["pvgis_reference"]["H_i_year_kWh_m2"] - 1) < 0.03


def test_pv_specific_yield_close_to_pvgis():
    spec = per_m2_year(INP, 40)
    kwp_m2 = PV_DEFAULT.p_stc / PV_DEFAULT.area / 1000
    y = sum(s["pv"]["E_dc"] for s in spec) * (1 - SYS_LOSS) / kwp_m2
    assert abs(y / INP["pvgis_reference"]["E_pv_year_kWh_per_kWp"] - 1) < 0.06


def test_gcr_limits():
    assert math.isclose(ground_cover_ratio(0, 51.06), 1.0)
    assert ground_cover_ratio(40, 51.06) < ground_cover_ratio(15, 51.06) < 1


def test_heat_split_closes():
    heat, _ = demand_2023(INP)
    d = split_heat_demand(heat, INP)
    for i in range(12):
        assert math.isclose(d["low"][i] + d["high"][i], heat[i], rel_tol=1e-9)
        assert d["low"][i] > 0


def test_supply_never_exceeds_demand():
    spec = per_m2_year(INP, 15)
    for r in (evaluate(spec, INP, 15), evaluate(spec, INP, 15, x_pv=0.0)):
        for m in r["months"]:
            assert m["Q_lo"] <= m["D_lo"] + 1e-9 and m["Q_hi"] <= m["D_hi"] + 1e-9
            assert m["E_el"] <= m["D_el"]


def test_temperature_coefficient():
    assert math.isclose(pv_efficiency(0.22, -0.0029, 35), 0.22 * (1 - 0.029))


def test_pvt_matches_certificate():
    """Solar Keymark 011-7S3217 P: 854 / 625 / 167 W per collector at ΔT = 0 / 10 / 30 K (1000 W/m², 1.3 m/s)."""
    for dt, p in ((0, 854), (10, 625), (30, 167)):
        q, *_ = pvt_point(1000, 1000, 20 + dt, 20, 1.3, PVT_DEFAULT)
        assert abs(q * PVT_DEFAULT.area - p) < 3
