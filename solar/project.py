"""PV/T project (ESE 5509, work package ii): Aquapark Brochów, Wrocław.

Compares configuration A (whole roof area with unglazed PV/T) with configuration B (roof area shared
between TOPCon PV and glazed flat-plate collectors) month by month.

Calculation chain for every month (average day, Duffie & Beckman / course weeks 2-4):
  mean daily H (PVGIS TMY) -> H_o, K̄_T -> H̄_d/H̄ (Erbs, monthly) -> hourly I, I_d (Collares-Pereira & Rabl,
  Liu & Jordan) -> R_b (hour average) -> I_T (HDKR) -> incidence angle modifiers -> collector / module models
  -> monthly heat and electricity -> comparison with the measured demand (Mika et al. 2025).

Pure Python (no Streamlit). Reuses the radiation functions of this app.
"""
import json
import math
import os

from solar import tilted
from solar.angles import (MEAN_DAY_OF_MONTH, cos_incidence, declination_deg, rb_hour_average,
                          sunset_hour_angle)
from solar.collectors import (FPC_DEFAULT, PV_DEFAULT, PVT_DEFAULT, cell_temp_noct, effective_angles,
                              flat_plate_q, iam_ashrae, pv_efficiency, pvt_point)
from solar.extraterrestrial import daily_extraterrestrial, hourly_extraterrestrial
from solar.split import collares_pereira_rabl, erbs_monthly, liu_jordan_rd

DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "wroclaw_inputs.json")

# Design assumptions (all stated in the report)
ROOF_AREA = 800.0          # usable flat roof [m²] (work package i)
RHO_G = 0.2                # ground (roof) reflectance
T_POOL = 30.0              # mean fluid temperature of the pool-water loop [°C]
T_HIGH = 50.0              # mean fluid temperature when serving DHW / ventilation / space heating [°C]
SYS_LOSS = 0.14            # PV/PVT system losses (inverter, cables, mismatch, soiling), PVGIS default
WIND_FACTOR = 0.7          # wind at the collectors = 0.7 × 10-m wind speed
PEF_EL = 1.9               # primary energy factor of electricity (EU Energy Efficiency Directive 2023/1791)
PEF_HEAT = 1.1 / 0.95      # displaced heat: natural gas (PEF 1.1) in a condensing boiler (η = 0.95)


def load_inputs(path=DATA):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------ demand
def typical_year_demand(inp):
    """
    Monthly typical-year demand [MWh] from the 25 measured months (Jul 2022 – Jul 2024):
    mean of all measured values of the same calendar month.
    """
    labels = inp["demand_fig2"]["labels"]
    roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
    heat, el = [[] for _ in range(12)], [[] for _ in range(12)]
    for lab, h, e in zip(labels, inp["demand_fig2"]["heat_MWh"], inp["demand_fig2"]["elec_MWh"]):
        m = roman.index(lab[:-2])
        heat[m].append(h)
        el[m].append(e)
    return [sum(v) / len(v) for v in heat], [sum(v) / len(v) for v in el]


def split_heat_demand(heat, inp):
    """
    Split the monthly heat demand into end uses with the annual shares of Mika et al. (Fig. 3):
    DHW uniform over the year, space heating ∝ heating degree days (base 15 °C), ventilation ∝ (30 °C − T_a),
    outdoor pool June–August, indoor pools = remainder.
    Returns dict of 12-month lists [MWh]: low (pool water, ~28-32 °C) and high (DHW, ventilation, space heating).
    """
    sh = inp["heat_end_use_shares"]
    total = sum(heat)
    tmean = [sum(m["T24"]) / 24 for m in inp["tmy"]]
    hdd = [max(0.0, 15.0 - t) * d for t, d in zip(tmean, DAYS)]
    vent_w = [max(0.0, 30.0 - t) * d for t, d in zip(tmean, DAYS)]
    s_norm = sum(v for k, v in sh.items() if not k.startswith("_"))
    def share(k):
        return sh[k] / s_norm * total
    dhw = [share("dhw") * d / 365 for d in DAYS]
    space = [share("space_heating") * w / sum(hdd) for w in hdd]
    vent = [share("ventilation") * w / sum(vent_w) for w in vent_w]
    outdoor_days = [d if i in (5, 6, 7) else 0 for i, d in enumerate(DAYS)]
    outdoor = [share("outdoor_pool") * d / sum(outdoor_days) for d in outdoor_days]
    indoor = [h - a - b - c - o for h, a, b, c, o in zip(heat, dhw, space, vent, outdoor)]
    return {"indoor": indoor, "outdoor": outdoor, "dhw": dhw, "space": space, "vent": vent,
            "low": [i + o for i, o in zip(indoor, outdoor)],
            "high": [a + b + c for a, b, c in zip(dhw, space, vent)]}


# ------------------------------------------------------------------ geometry of the roof
def noon_altitude_winter(lat):
    """Solar altitude at solar noon on 21 December: α = 90° − φ − 23.45°."""
    return 90.0 - lat - 23.45


def ground_cover_ratio(slope, lat):
    """
    Collector (gross) area / roof area for south-facing rows without mutual shading at noon on 21 Dec:
    row pitch d = L (cos β + sin β / tan α)  ->  GCR = L/d.
    """
    a = math.radians(noon_altitude_winter(lat))
    b = math.radians(slope)
    return 1.0 / (math.cos(b) + math.sin(b) / math.tan(a))


# ------------------------------------------------------------------ radiation: one average day per month
def month_hours(lat, mdata, month_index, slope, azimuth=0.0, rho=RHO_G):
    """Average day of a month, hour by hour (solar time). Energies in MJ/m², irradiance in W/m²."""
    n = MEAN_DAY_OF_MONTH[month_index]
    dec = declination_deg(n)
    ws = sunset_hour_angle(lat, dec)
    H = mdata["H"] * 0.0036                   # Wh/m² -> MJ/m²
    H0 = daily_extraterrestrial(lat, n, dec)
    KT = H / H0
    frac = erbs_monthly(KT, ws)
    Hd = frac * H
    th_d, th_g = effective_angles(slope)
    hours = []
    for start in range(24):
        w1, w2 = (start - 12) * 15.0, (start + 1 - 12) * 15.0
        if w2 <= -ws or w1 >= ws:
            continue
        mid = (start + 0.5 - 12) * 15.0
        I = collares_pereira_rabl(mid, ws) * H
        Id = min(liu_jordan_rd(mid, ws) * Hd, I)
        Ib = I - Id
        Io = hourly_extraterrestrial(lat, n, w1, w2, dec)
        rb = rb_hour_average(lat, dec, w1, w2, slope, azimuth)["rb"] or 0.0
        h = tilted.hdkr(I, Ib, Id, Io, rb, slope, rho)
        f = 1e6 / 3600.0                      # MJ/m² per hour -> W/m²
        beamlike = (h["beam"] + h["circumsolar"]) * f
        diff, gnd = h["diffuse"] * f, h["ground"] * f
        ci = max(-1.0, min(1.0, cos_incidence(lat, dec, mid, slope, azimuth)))
        theta = math.degrees(math.acos(ci)) if ci > 0 else 90.0
        hours.append({"start": start, "I": I, "Id": Id, "Ib": Ib, "rb": rb,
                      "IT": h["total"], "GT": h["total"] * f, "beam": beamlike, "diff": diff, "gnd": gnd,
                      "theta": theta, "th_d": th_d, "th_g": th_g,
                      "Ta": mdata["T24"][start], "u": WIND_FACTOR * mdata["W24"][start],
                      "iso_IT": tilted.isotropic(I, Ib, Id, rb, slope, rho)["total"]})
    return {"n": n, "dec": dec, "ws": ws, "H": H, "H0": H0, "KT": KT, "frac": frac, "Hd": Hd,
            "HT": sum(x["IT"] for x in hours), "HT_iso": sum(x["iso_IT"] for x in hours), "hours": hours}


def g_eff(h, b0):
    """Irradiance after incidence angle losses: beam at θ, sky diffuse and ground at their effective angles."""
    return (h["beam"] * iam_ashrae(h["theta"], b0) + h["diff"] * iam_ashrae(h["th_d"], b0)
            + h["gnd"] * iam_ashrae(h["th_g"], b0))


# ------------------------------------------------------------------ per m² of collector, one month
def pv_month(day, days, mod=PV_DEFAULT):
    e = wsum = tcw = 0.0
    for h in day["hours"]:
        if h["GT"] <= 0:
            continue
        tc = cell_temp_noct(h["Ta"], h["GT"], mod.noct, mod.eta_ref, mod.tau_alpha)
        eta = pv_efficiency(mod.eta_ref, mod.mu, tc)
        e += eta * g_eff(h, mod.b0)
        wsum += h["GT"]
        tcw += tc * h["GT"]
    return {"E_dc": e * days / 1000.0, "HT": wsum * days / 1000.0,     # kWh/m²
            "Tc": tcw / wsum if wsum else None}


def pvt_month(day, days, mod=PVT_DEFAULT, t_m=T_POOL):
    q = e = wsum = tcw = 0.0
    on_hours = 0
    for h in day["hours"]:
        if h["GT"] <= 0:
            continue
        ge = g_eff(h, mod.b0)
        qth, eta, tc, on = pvt_point(h["GT"], ge, t_m, h["Ta"], h["u"], mod)
        q += qth
        e += eta * ge
        wsum += h["GT"]
        tcw += tc * h["GT"]
        on_hours += on
    return {"Q": q * days / 1000.0, "E_dc": e * days / 1000.0, "HT": wsum * days / 1000.0,
            "Tc": tcw / wsum if wsum else None, "pump_hours_per_day": on_hours}


def fpc_month(day, days, c=FPC_DEFAULT, t_m=T_HIGH):
    q = wsum = 0.0
    for h in day["hours"]:
        if h["GT"] <= 0:
            continue
        q += flat_plate_q(g_eff(h, c.b0), t_m, h["Ta"], c)
        wsum += h["GT"]
    return {"Q": q * days / 1000.0, "HT": wsum * days / 1000.0}


# ------------------------------------------------------------------ whole system, one slope
def radiation_year(inp, slope, azimuth=0.0):
    lat = inp["site"]["lat"]
    return [month_hours(lat, inp["tmy"][i], i, slope, azimuth) for i in range(12)]


def per_m2_year(inp, slope, azimuth=0.0):
    """Monthly specific yields per m² gross collector area for the three technologies."""
    days = radiation_year(inp, slope, azimuth)
    out = []
    for i, d in enumerate(days):
        out.append({"day": d, "pv": pv_month(d, DAYS[i]), "pvt": pvt_month(d, DAYS[i]),
                    "fpc_hi": fpc_month(d, DAYS[i], t_m=T_HIGH), "fpc_lo": fpc_month(d, DAYS[i], t_m=T_POOL)})
    return out


def evaluate(spec, inp, slope, x_pv=None, roof=ROOF_AREA):
    """
    Configuration A (x_pv None): whole collector area PV/T.  Configuration B: share x_pv of the area PV,
    the rest flat-plate collectors. Collector area = GCR(β) × roof area.
    spec = per_m2_year(inp, slope). Returns monthly and annual results [MWh] and coverage.
    """
    heat, el = typical_year_demand(inp)
    dem = split_heat_demand(heat, inp)
    area = ground_cover_ratio(slope, inp["site"]["lat"]) * roof
    res = {"slope": slope, "area": area, "x_pv": x_pv, "months": []}
    for i, s in enumerate(spec):
        d_lo, d_hi = dem["low"][i], dem["high"][i]
        if x_pv is None:
            a_pvt = area
            e_el = s["pvt"]["E_dc"] * a_pvt * (1 - SYS_LOSS) / 1000.0
            q_lo = min(s["pvt"]["Q"] * a_pvt / 1000.0, d_lo)
            q_hi = 0.0
            ht = s["pvt"]["HT"] * a_pvt / 1000.0
            a_el, a_th = a_pvt, a_pvt
        else:
            a_pv, a_fpc = x_pv * area, (1 - x_pv) * area
            e_el = s["pv"]["E_dc"] * a_pv * (1 - SYS_LOSS) / 1000.0
            q50 = s["fpc_hi"]["Q"] * a_fpc / 1000.0
            q30 = s["fpc_lo"]["Q"] * a_fpc / 1000.0
            if q50 <= d_hi:
                q_hi, q_lo = q50, 0.0
            else:                              # part of the field serves the high-temperature loads
                f = d_hi / q50
                q_hi, q_lo = d_hi, min((1 - f) * q30, d_lo)
            ht = s["pv"]["HT"] * area / 1000.0
            a_el, a_th = a_pv, a_fpc
        res["months"].append({"E_el": e_el, "Q_lo": q_lo, "Q_hi": q_hi, "Q": q_lo + q_hi,
                              "D_el": el[i], "D_heat": heat[i], "D_lo": d_lo, "D_hi": d_hi, "H_on_area": ht})
    tot = {k: sum(m[k] for m in res["months"]) for k in res["months"][0]}
    tot["PES"] = PEF_EL * tot["E_el"] + PEF_HEAT * tot["Q"]
    tot["cov_el"] = tot["E_el"] / tot["D_el"]
    tot["cov_heat"] = tot["Q"] / tot["D_heat"]
    tot["cov_lo"] = tot["Q_lo"] / tot["D_lo"]
    tot["cov_hi"] = tot["Q_hi"] / tot["D_hi"]
    res["total"] = tot
    return res


def best_split(spec, inp, slope, step=0.05):
    """Share of PV in configuration B that maximises the primary energy savings."""
    best = None
    k = 0
    while k * step <= 1.0 + 1e-9:
        r = evaluate(spec, inp, slope, x_pv=round(k * step, 4))
        if best is None or r["total"]["PES"] > best["total"]["PES"]:
            best = r
        k += 1
    return best
