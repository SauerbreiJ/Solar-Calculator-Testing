import pandas as pd
import streamlit as st

from solar.collectors import FPC_DEFAULT, PV_DEFAULT, PVT_DEFAULT
from solar.project import (MONTHS, PEF_EL, PEF_HEAT, ROOF_AREA, best_split, evaluate, ground_cover_ratio,
                           load_inputs, per_m2_year, split_heat_demand, typical_year_demand)
from ui.widgets import init

st.title("🏊 PV/T Project: Aquapark Brochów, Wrocław")
st.write("Configuration A covers the roof with unglazed PV/T. Configuration B shares it between TOPCon PV and "
         "glazed flat-plate collectors. Weather: PVGIS 5.3 TMY. Demand: measured monthly data (Mika et al. 2025). "
         "Every month is calculated as an average day with the chain of the Full Chain page "
         "(Erbs → r_t, r_d → R_b → HDKR) plus the collector models.")

inp = load_inputs()
lat = inp["site"]["lat"]
init("pj_slope", 15)
init("pj_x", 0.0)
c1, c2 = st.columns(2)
c1.slider("Slope β (°)", 10, 60, step=5, key="pj_slope")
c2.slider("Configuration B: PV share x", 0.0, 1.0, step=0.05, key="pj_x")
beta, x = st.session_state["pj_slope"], st.session_state["pj_x"]


@st.cache_data
def spec_for(b):
    return per_m2_year(inp, b)


spec = spec_for(beta)
A = evaluate(spec, inp, beta)
B = evaluate(spec, inp, beta, x_pv=x)
Bopt = best_split(spec, inp, beta)

st.markdown("#### ① Roof geometry")
c = st.columns(3)
c[0].metric("Usable roof", f"{ROOF_AREA:.0f} m²")
c[1].metric("Ground cover ratio", f"{ground_cover_ratio(beta, lat):.3f}")
c[2].metric("Collector area", f"{A['area']:.0f} m²")
st.caption("Row pitch without shading at solar noon on 21 December: d = L (cos β + sin β / tan α), "
           f"α = 90° − φ − 23.45° = {90 - lat - 23.45:.1f}°.")

st.markdown("#### ② Radiation and yields per m² collector")
rows = []
for i, s in enumerate(spec):
    d = s["day"]
    rows.append({"Month": MONTHS[i], "K̄_T": d["KT"], "H̄_d/H̄": d["frac"], "H_T (kWh/m²)": s["pv"]["HT"],
                 "PV E_dc": s["pv"]["E_dc"], "PV/T E_dc": s["pvt"]["E_dc"], "PV/T Q (30 °C)": s["pvt"]["Q"],
                 "FPC Q (50 °C)": s["fpc_hi"]["Q"], "T_c PV (°C)": s["pv"]["Tc"], "T_c PV/T (°C)": s["pvt"]["Tc"]})
df = pd.DataFrame(rows).set_index("Month")
st.dataframe(df.style.format("{:.2f}"), width="stretch")

st.markdown("#### ③ Comparison of the configurations (MWh per year)")
tab = pd.DataFrame([
    {"Configuration": "A: PV/T", "Electricity": A["total"]["E_el"], "Heat": A["total"]["Q"],
     "Primary energy savings": A["total"]["PES"], "Electricity covered": A["total"]["cov_el"],
     "Heat covered": A["total"]["cov_heat"]},
    {"Configuration": f"B: PV {x:.0%} / FPC {1 - x:.0%}", "Electricity": B["total"]["E_el"],
     "Heat": B["total"]["Q"], "Primary energy savings": B["total"]["PES"],
     "Electricity covered": B["total"]["cov_el"], "Heat covered": B["total"]["cov_heat"]},
    {"Configuration": f"B optimum: PV {Bopt['x_pv']:.0%}", "Electricity": Bopt["total"]["E_el"],
     "Heat": Bopt["total"]["Q"], "Primary energy savings": Bopt["total"]["PES"],
     "Electricity covered": Bopt["total"]["cov_el"], "Heat covered": Bopt["total"]["cov_heat"]},
]).set_index("Configuration")
st.dataframe(tab.style.format({"Electricity": "{:.1f}", "Heat": "{:.1f}", "Primary energy savings": "{:.1f}",
                               "Electricity covered": "{:.1%}", "Heat covered": "{:.1%}"}),
             width="stretch")
st.caption(f"Primary energy savings = {PEF_EL} · E_el + {PEF_HEAT:.2f} · Q (electricity PEF 1.9; heat from a gas "
           "condensing boiler, η = 0.95, gas PEF 1.1).")

st.markdown("#### ④ Monthly demand and solar supply (configuration A)")
heat, el = typical_year_demand(inp)
dem = split_heat_demand(heat, inp)
mon = pd.DataFrame({"Heat demand": heat, "Electricity demand": el,
                    "PV/T heat": [m["Q"] for m in A["months"]],
                    "PV/T electricity": [m["E_el"] for m in A["months"]]}, index=MONTHS)
st.bar_chart(mon, stack=False)

with st.expander("Products and model parameters"):
    st.write(f"**PV:** {PV_DEFAULT.name}: η = {PV_DEFAULT.eta_ref:.2%}, μ = {PV_DEFAULT.mu * 100:.2f} %/K, "
             f"NOCT {PV_DEFAULT.noct:.0f} °C")
    st.write(f"**PV/T:** {PVT_DEFAULT.name}: η_el = {PVT_DEFAULT.eta_ref:.1%}, μ = {PVT_DEFAULT.mu * 100:.2f} %/K, "
             f"a0 = {PVT_DEFAULT.a0}, a1 = {PVT_DEFAULT.a1} W/(m²K) at u = {PVT_DEFAULT.u_ref} m/s")
    st.write(f"**Flat plate:** {FPC_DEFAULT.name}: η0 = {FPC_DEFAULT.eta0}, a1 = {FPC_DEFAULT.a1}, "
             f"a2 = {FPC_DEFAULT.a2}")
