"""CO2 and cost evaluation for the PV/T project (work package iii).

Put this file in the main folder of Solar-Calculator-Testing and run:  python sustainability.py
It uses the annual yields of solar/project.py. Assumptions are listed in Table 1 of work package (iii).
"""
from solar.project import evaluate, load_inputs, per_m2_year

SLOPE = 15
YEARS, RATE = 25, 0.05
DEGRADATION = 0.004            # loss of PV output per year
PUMP = 0.015                   # pump electricity per kWh of solar heat
CO2_EL = 0.553                 # kg CO2/kWh, grid electricity (KOBiZE, 2024)
CO2_HEAT = 0.202 / 0.95        # kg CO2/kWh, gas boiler
PRICE_EL = 0.18                # EUR/kWh
PRICE_HEAT = 0.07 / 0.95       # EUR/kWh, gas boiler
WP_PV, WP_PVT = 220.2, 218.0   # W per m2 of module


def indicators(spec, inp, x_pv=None):
    """x_pv=None: configuration A (PV/T). x_pv=0...1: configuration B with this PV share."""
    r = evaluate(spec, inp, SLOPE, x_pv)
    area, e, q = r["area"], r["total"]["E_el"] * 1000, r["total"]["Q"] * 1000   # m2, kWh
    if x_pv is None:
        invest = 547 * area
        om = 0.015 * invest
        embodied = (0.81 * WP_PVT + 50) * area
    else:
        a_pv, a_fpc = x_pv * area, (1 - x_pv) * area
        i_pv, i_fpc = 0.750 * WP_PV * a_pv, 450 * a_fpc
        invest, om = i_pv + i_fpc, 0.01 * i_pv + 0.015 * i_fpc
        embodied = 0.81 * WP_PV * a_pv + 104 * a_fpc
    co2 = e * CO2_EL + q * CO2_HEAT - PUMP * q * CO2_EL
    fixed = q * PRICE_HEAT - PUMP * q * PRICE_EL - om
    npv = -invest + sum((e * (1 - DEGRADATION) ** (y - 1) * PRICE_EL + fixed) / (1 + RATE) ** y
                        for y in range(1, YEARS + 1))
    return {"co2_t": co2 / 1000, "carbon_payback": embodied / co2, "invest": invest,
            "npv": npv, "payback": invest / (e * PRICE_EL + fixed)}


if __name__ == "__main__":
    inp = load_inputs()
    spec = per_m2_year(inp, SLOPE)
    print(f"{'Configuration':<22}{'t CO2/a':>9}{'C payback':>11}{'k EUR':>8}{'NPV kEUR':>10}{'Payback':>9}")
    for name, x in (("A: PV/T", None), ("B: 100% collectors", 0), ("B: 50% / 50%", 0.5), ("B: 100% PV", 1)):
        r = indicators(spec, inp, x)
        print(f"{name:<22}{r['co2_t']:9.1f}{r['carbon_payback']:11.2f}{r['invest']/1000:8.0f}"
              f"{r['npv']/1000:10.0f}{r['payback']:9.1f}")
