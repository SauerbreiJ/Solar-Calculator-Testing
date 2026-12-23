import altair as alt
import pandas as pd
import streamlit as st

from solar.collectors import FPC_DEFAULT, PV_DEFAULT, PVT_DEFAULT
from solar.project import (DAYS, MONTHS, PEF_EL, PEF_HEAT, ROOF_AREA, best_split, evaluate, ground_cover_ratio,
                           load_inputs, per_m2_year)
from sustainability import indicators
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
# Slider bar that stays at the top of the page while scrolling
st.html("""<style>
[data-testid="stLayoutWrapper"]:has(> .st-key-pj_controls), .st-key-pj_controls {
    position: sticky; top: 3.75rem; z-index: 99;
    background: light-dark(#ffffff, #171614);
}
.st-key-pj_controls {
    padding: 0.5rem 0.75rem 1.1rem; border-bottom: 1px solid rgba(128, 128, 128, 0.35);
}
</style>""")
with st.container(key="pj_controls"):
    c1, c2 = st.columns(2)
    c1.slider("Slope β (°)", 10, 60, step=5, key="pj_slope")
    c2.slider("Configuration B: PV share x (rest: flat-plate collectors)", 0.0, 1.0, step=0.05, key="pj_x")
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
    rows.append({"Month": MONTHS[i], "K̄_T (–)": d["KT"], "H̄_d/H̄ (–)": d["frac"], "H_T (kWh/m²)": s["pv"]["HT"],
                 "PV E_dc (kWh/m²)": s["pv"]["E_dc"], "PV/T E_dc (kWh/m²)": s["pvt"]["E_dc"],
                 "PV/T Q, 30 °C (kWh/m²)": s["pvt"]["Q"], "FPC Q, 50 °C (kWh/m²)": s["fpc_hi"]["Q"],
                 "T_c PV (°C)": s["pv"]["Tc"], "T_c PV/T (°C)": s["pvt"]["Tc"]})
df = pd.DataFrame(rows).set_index("Month")
st.dataframe(df.style.format("{:.2f}"), width="stretch")
st.caption("H_T, E_dc and Q are monthly totals per m² of gross collector area. E_dc is before system losses. "
           "T_c is the irradiance-weighted mean cell temperature.")

# Radiation on the collector plane by component, compared with the horizontal (kWh/m² per month)
comp = []
for i, s_ in enumerate(spec):
    hrs = s_["day"]["hours"]
    for name, key in (("Beam + circumsolar", "beam"), ("Sky diffuse", "diff"), ("Ground-reflected", "gnd")):
        comp.append({"Month": MONTHS[i], "Component": name,
                     "kWh/m²": sum(h[key] for h in hrs) * DAYS[i] / 1000.0})
horiz = pd.DataFrame({"Month": MONTHS, "kWh/m²": [s_["day"]["H"] / 0.0036 * DAYS[i] / 1000.0
                                                  for i, s_ in enumerate(spec)]})
bars = alt.Chart(pd.DataFrame(comp)).mark_bar().encode(
    x=alt.X("Month:N", sort=list(MONTHS), title=None),
    y=alt.Y("kWh/m²:Q", title="kWh/m² per month"),
    color=alt.Color("Component:N", sort=["Beam + circumsolar", "Sky diffuse", "Ground-reflected"],
                    legend=alt.Legend(orient="bottom", title=None)),
    order=alt.Order("Component:N", sort="ascending"),
    tooltip=["Month", "Component", alt.Tooltip("kWh/m²:Q", format=".1f")])
line = alt.Chart(horiz).mark_line(point=True, color="black").encode(
    x=alt.X("Month:N", sort=list(MONTHS)), y="kWh/m²:Q",
    tooltip=["Month", alt.Tooltip("kWh/m²:Q", format=".1f", title="Horizontal H")])
st.altair_chart(bars + line, width="stretch")
st.caption(f"Radiation on the collector plane by component (β = {beta}°, HDKR) compared with the horizontal "
           "(black line, PVGIS TMY).")

st.markdown("##### Annual performance per m² of gross collector area")


def year(tech, key):
    return sum(m[tech][key] for m in spec)


H_T = year("pv", "HT")
perf = []
for name, tech, e_key, q_key in (("PV (TOPCon)", "pv", "E_dc", None),
                                 ("PV/T (unglazed, T_m = 30 °C)", "pvt", "E_dc", "Q"),
                                 ("Flat-plate collector (T_m = 50 °C)", "fpc_hi", None, "Q"),
                                 ("Flat-plate collector (T_m = 30 °C)", "fpc_lo", None, "Q")):
    e = year(tech, e_key) if e_key else None
    q = year(tech, q_key) if q_key else None
    perf.append({"Technology": name, "Electricity DC (kWh/m²)": f"{e:.0f}" if e_key else "–",
                 "Heat (kWh/m²)": f"{q:.0f}" if q_key else "–", "η_el": f"{e / H_T:.1%}" if e_key else "–",
                 "η_th": f"{q / H_T:.1%}" if q_key else "–", "η_overall": f"{((e or 0) + (q or 0)) / H_T:.1%}"})
st.table(pd.DataFrame(perf).set_index("Technology"))
st.caption(f"Efficiencies are annual yields divided by the annual radiation on the collector plane, "
           f"H_T = {H_T:,.0f} kWh/m² (β = {beta}°). Electricity before system losses.")

st.markdown("##### Effect of cell temperature")
cell = pd.DataFrame([{"Month": MONTHS[i], "Module": name, "T_c (°C)": m[tech]["Tc"],
                      "η_el (%)": 100 * m[tech]["E_dc"] / m[tech]["HT"]}
                     for i, m in enumerate(spec) for name, tech in (("PV", "pv"), ("PV/T", "pvt"))])


def cell_chart(column, title, fmt):
    return alt.Chart(cell, title=title).mark_line(point=True).encode(
        x=alt.X("Month:N", sort=list(MONTHS), title=None),
        y=alt.Y(f"{column}:Q", scale=alt.Scale(zero=False)),
        color=alt.Color("Module:N", scale=alt.Scale(domain=["PV", "PV/T"], range=["#2a7de1", "#0fb78d"]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["Month", "Module", alt.Tooltip(f"{column}:Q", format=fmt)])


c = st.columns(2)
c[0].altair_chart(cell_chart("T_c (°C)", "(a) Cell temperature", ".1f"), width="stretch")
c[1].altair_chart(cell_chart("η_el (%)", "(b) Electrical efficiency", ".2f"), width="stretch")
cooler = [MONTHS[i] for i, m in enumerate(spec) if m["pvt"]["Tc"] < m["pv"]["Tc"] - 0.1]
warmer = [MONTHS[i] for i, m in enumerate(spec) if m["pvt"]["Tc"] > m["pv"]["Tc"] + 0.1]
diff = year("pvt", "E_dc") / year("pv", "E_dc") - 1
st.write(f"PV/T cells are cooler than PV cells in: **{', '.join(cooler) or 'no month'}**; "
         f"warmer in: **{', '.join(warmer) or 'no month'}**. "
         f"Annual electricity of PV/T per m² compared with PV: **{diff:+.1%}**.")
st.caption("Monthly values weighted by the irradiance. PV: NOCT model. PV/T: T_c = T_m + 5 K · G_T / 1000 while the pump "
           "runs, otherwise like a PV module. Efficiency: η = η_ref [1 + μ (T_c − 25 °C)], including reflection losses.")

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

st.markdown("##### Annual production and primary energy savings by PV share")
shares = []
for share in (None, 0.0, 0.25, 0.5, 0.75, 1.0):
    r = evaluate(spec, inp, beta, x_pv=share)
    e, q = r["total"]["E_el"], r["total"]["Q"]
    shares.append({
        "Configuration": "A: 100% PV/T" if share is None else f"B: x = {share:.0%}",
        "PV area (m²)": f"{r['area']:.0f} (PV/T)" if share is None else f"{share * r['area']:.0f}",
        "Collector area (m²)": "same modules" if share is None else f"{(1 - share) * r['area']:.0f}",
        "Electricity AC (MWh)": f"{e:.1f}", "Heat (MWh)": f"{q:.1f}", "Heat + electricity (MWh)": f"{e + q:.1f}",
        "PES (MWh)": f"{r['total']['PES']:.1f}"})
st.table(pd.DataFrame(shares).set_index("Configuration"))
st.caption(f"β = {beta}°, {A['area']:.0f} m² of collector area. PES: primary energy savings. "
           "x: PV share of the area in configuration B. This table shows fixed shares, so it only follows the slope.")

st.markdown("##### Optimum slope")


@st.cache_data
def slope_study():
    """Annual yield per m² and savings of the whole roof for slopes from 10° to 60°."""
    per_m2, roof = [], []
    for b in range(10, 61, 5):
        s_b = per_m2_year(inp, b)
        for name, tech, key in (("Flat plate, heat (50 °C)", "fpc_hi", "Q"), ("PV, electricity", "pv", "E_dc"),
                                ("PV/T, electricity", "pvt", "E_dc"), ("PV/T, heat (30 °C)", "pvt", "Q")):
            per_m2.append({"Slope β (°)": b, "Technology": name, "kWh/m²": sum(m[tech][key] for m in s_b)})
        for name, share in (("A: PV/T", None), ("B: 100% collectors", 0.0), ("B: 100% PV", 1.0)):
            r = evaluate(s_b, inp, b, x_pv=share)
            roof.append({"Slope β (°)": b, "Configuration": name, "PES (MWh)": r["total"]["PES"],
                         "Collector area (m²)": r["area"]})
    return pd.DataFrame(per_m2), pd.DataFrame(roof)


per_m2, roof = slope_study()
slope_axis = alt.X("Slope β (°):Q", scale=alt.Scale(domain=[10, 60]), axis=alt.Axis(values=list(range(10, 61, 10))))
marker = alt.Chart(pd.DataFrame({"Slope β (°)": [beta]})).mark_rule(strokeDash=[4, 4], color="#888").encode(x=slope_axis)
c = st.columns(2)
c[0].altair_chart(alt.Chart(per_m2, title="(a) Yield per m² of collector", height=440).mark_line(point=True).encode(
    x=slope_axis, y=alt.Y("kWh/m²:Q", title="kWh/m² per year"),
    color=alt.Color("Technology:N", legend=alt.Legend(orient="bottom", title=None, columns=1, labelLimit=300), scale=alt.Scale(
        domain=["Flat plate, heat (50 °C)", "PV, electricity", "PV/T, electricity", "PV/T, heat (30 °C)"],
        range=["#f4722b", "#2a7de1", "#8a5cd6", "#0fb78d"])),
    tooltip=["Technology", "Slope β (°)", alt.Tooltip("kWh/m²:Q", format=".0f")]) + marker, width="stretch")
c[1].altair_chart(alt.Chart(roof, title=f"(b) Whole {ROOF_AREA:.0f} m² roof", height=440).mark_line(point=True).encode(
    x=slope_axis, y=alt.Y("PES (MWh):Q", title="PES (MWh per year)"),
    color=alt.Color("Configuration:N", legend=alt.Legend(orient="bottom", title=None, columns=1, labelLimit=300), scale=alt.Scale(
        domain=["A: PV/T", "B: 100% collectors", "B: 100% PV"], range=["#0fb78d", "#f4722b", "#2a7de1"])),
    tooltip=["Configuration", "Slope β (°)", alt.Tooltip("PES (MWh):Q", format=".0f"),
             alt.Tooltip("Collector area (m²):Q", format=".0f")]) + marker, width="stretch")
st.caption("Per m², a collector yields most at medium slopes. On the fixed roof, steeper rows must stand further apart, "
           "so fewer collectors fit and flatter slopes save more. The lower limit is 15°, so that rain can clean the "
           "glass of the flat-plate collector. PES: primary energy savings. Dashed line: selected slope. PV and PV/T electricity almost coincide in (a).")

st.markdown("##### Optimum area share")
split_pes = pd.DataFrame([{"PV share x (%)": 5 * i, "Series": "Configuration B",
                           "PES (MWh)": evaluate(spec, inp, beta, x_pv=i / 20)["total"]["PES"]} for i in range(21)])
line_a = pd.DataFrame([{"PV share x (%)": v, "Series": "Configuration A (100% PV/T)", "PES (MWh)": A["total"]["PES"]}
                       for v in (0, 100)])
share_enc = dict(x=alt.X("PV share x (%):Q", title="PV share of the collector area in configuration B, x (%)"),
                 y=alt.Y("PES (MWh):Q", title="Primary energy savings (MWh per year)", scale=alt.Scale(zero=True)),
                 color=alt.Color("Series:N", legend=alt.Legend(orient="bottom", title=None, labelLimit=300), scale=alt.Scale(
                     domain=["Configuration A (100% PV/T)", "Configuration B"], range=["#0fb78d", "#f4722b"])),
                 tooltip=["Series", "PV share x (%)", alt.Tooltip("PES (MWh):Q", format=".1f")])
st.altair_chart(alt.Chart(line_a).mark_line(strokeWidth=3).encode(**share_enc)
                + alt.Chart(split_pes).mark_line(point=True).encode(**share_enc), width="stretch")
st.caption(f"β = {beta}°. Best PV share in configuration B: {Bopt['x_pv']:.0%} "
           f"({Bopt['total']['PES']:.1f} MWh per year). Configuration A: {A['total']['PES']:.1f} MWh per year.")

st.markdown("#### ④ Monthly demand and solar supply")
b_name = "100% collectors" if x == 0 else "100% PV" if x == 1 else f"{x:.0%} PV"
monthly = []
for name, a, b in [*zip(MONTHS, A["months"], B["months"]), ("Year", A["total"], B["total"])]:
    monthly.append({"Month": name, "A: heat (MWh)": f"{a['Q']:.1f}", "A: electricity (MWh)": f"{a['E_el']:.1f}",
                    f"B ({b_name}): heat (MWh)": f"{b['Q']:.1f}",
                    f"B ({b_name}): electricity (MWh)": f"{b['E_el']:.1f}",
                    "A: share of heat demand": f"{a['Q'] / a['D_heat']:.1%}",
                    "A: share of electricity demand": f"{a['E_el'] / a['D_el']:.1%}"})
st.table(pd.DataFrame(monthly).set_index("Month"))
st.caption(f"Monthly solar supply at β = {beta}° and share of the measured demand of 2023 covered by configuration A.")

names = ["Measured demand 2023", "A: PV/T", f"B: {b_name}"]
bars = pd.DataFrame([{"Month": MONTHS[i], "Series": name, "Energy": kind, "MWh": value}
                     for i, (a, b) in enumerate(zip(A["months"], B["months"]))
                     for kind, values in (("Heat", (a["D_heat"], a["Q"], b["Q"])),
                                          ("Electricity", (a["D_el"], a["E_el"], b["E_el"])))
                     for name, value in zip(names, values)])


def demand_chart(kind, title):
    return alt.Chart(bars[bars["Energy"] == kind], title=title).mark_bar().encode(
        x=alt.X("Month:N", sort=list(MONTHS), title=None),
        xOffset=alt.XOffset("Series:N", sort=names),
        y=alt.Y("MWh:Q", title="MWh per month", scale=alt.Scale(domain=[0, 120])),
        color=alt.Color("Series:N", scale=alt.Scale(domain=names, range=["#a6a6a6", "#0fb78d", "#f4722b"]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["Month", "Series", alt.Tooltip("MWh:Q", format=".1f")])


st.altair_chart(demand_chart("Heat", "(a) Heat"), width="stretch")
st.altair_chart(demand_chart("Electricity", "(b) Electricity"), width="stretch")
st.caption("Measured monthly demand of 2023 and solar supply of both configurations. Configuration B follows the "
           "PV share slider.")

st.markdown("#### ⑤ Sustainability: CO₂ and costs")
options = [("A: 100% PV/T", None), ("B: 100% collectors", 0.0), ("B: 50% PV / 50% collectors", 0.5),
           ("B: 100% PV", 1.0)]
if x not in (0.0, 0.5, 1.0):
    options.insert(2 if x < 0.5 else 3, (f"B: {x:.0%} PV (slider)", x))
sus = {name: indicators(spec, inp, share, beta) for name, share in options}
st.table(pd.DataFrame([
    {"Configuration": name, "CO₂ saving (t/a)": f"{r['co2_t']:.1f}",
     "Carbon payback (years)": f"{r['carbon_payback']:.2f}", "Investment (k€)": f"{r['invest'] / 1000:.0f}",
     "NPV over 25 years (k€)": f"{round(r['npv'] / 1000) + 0:.0f}", "Payback (years)": f"{r['payback']:.1f}"}
    for name, r in sus.items()]).set_index("Configuration"))

split = pd.DataFrame([{"x": s / 20, "Series": "Configuration B", **indicators(spec, inp, s / 20, beta)}
                      for s in range(21)])
points = pd.DataFrame([{"Series": "Configuration A (PV/T)", **sus["A: 100% PV/T"]}])
for frame in (split, points):
    frame["NPV (k€)"] = frame["npv"] / 1000
scale = alt.Scale(domain=["Configuration A (PV/T)", "Configuration B"], range=["#0fb78d", "#f4722b"])
axes = dict(x=alt.X("co2_t:Q", title="CO₂ saving (t per year)", scale=alt.Scale(zero=False, padding=20)),
            y=alt.Y("NPV (k€):Q", title="NPV over 25 years (k€)"),
            color=alt.Color("Series:N", scale=scale, legend=alt.Legend(orient="bottom", title=None)))
tips = [alt.Tooltip("co2_t:Q", format=".1f", title="CO₂ saving (t/a)"), alt.Tooltip("NPV (k€):Q", format=".0f")]
st.altair_chart(
    alt.Chart(split).mark_line(point=True).encode(
        **axes, order="x:Q", tooltip=[alt.Tooltip("x:Q", format=".0%", title="PV share x"), *tips])
    + alt.Chart(points).mark_point(size=160, filled=True).encode(**axes, tooltip=tips), width="stretch")
st.caption(f"β = {beta}°. Top right is best: high CO₂ saving and high profit. Configuration B runs from 100% collectors "
           "(lowest CO₂ saving) to 100% PV.")
with st.expander("Inputs and assumptions for CO₂ and costs"):
    st.markdown("""
- **Replaced energy:** grid electricity (0.553 kg CO₂/kWh, KOBiZE 2024) and heat from a gas boiler
  (0.202 kg CO₂/kWh of fuel, η = 0.95)
- **Manufacturing emissions:** PV 0.81 kg CO₂-eq/Wp, flat plate 104 kg/m², PV/T as PV plus 50 kg/m² (assumed)
- **Investment:** PV €750/kWp, PV/T €547/m², flat plate €450/m² (assumed)
- **Prices (assumed):** electricity €0.18/kWh, gas €0.07/kWh
- **Operation (assumed):** 1% (PV) or 1.5% (PV/T, flat plate) of the investment per year; pump electricity 1.5% of the heat
- **Lifetime (assumed):** 25 years, 5% discount rate, PV output −0.4% per year

All solar energy is assumed to be used on site. The existing gas cogeneration of the pool is not considered.
""")

with st.expander("Products and model parameters"):
    st.write(f"**PV:** {PV_DEFAULT.name}: η = {PV_DEFAULT.eta_ref:.2%}, μ = {PV_DEFAULT.mu * 100:.2f} %/K, "
             f"NOCT {PV_DEFAULT.noct:.0f} °C")
    st.write(f"**PV/T:** {PVT_DEFAULT.name}: η_el = {PVT_DEFAULT.eta_ref:.1%}, μ = {PVT_DEFAULT.mu * 100:.2f} %/K, "
             f"a0 = {PVT_DEFAULT.a0}, a1 = {PVT_DEFAULT.a1} W/(m²K) at u = {PVT_DEFAULT.u_ref} m/s, "
             f"a3 = {PVT_DEFAULT.a3} J/(m³K)")
    st.write(f"**Flat plate:** {FPC_DEFAULT.name}: η0 = {FPC_DEFAULT.eta0}, a1 = {FPC_DEFAULT.a1}, "
             f"a2 = {FPC_DEFAULT.a2}")
