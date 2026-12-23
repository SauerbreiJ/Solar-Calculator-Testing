"""Collector and module models for the PV/T project: PV module, unglazed PV/T, glazed flat-plate collector.

Pure Python (no Streamlit). Irradiance G in W/m², temperatures in °C, efficiencies as fractions.
Equations: Duffie & Beckman (2013), ch. 5, 6 and 23; collector parameters per EN ISO 9806.
"""
import math
from dataclasses import dataclass


# ---------------------------------------------------------------- incidence angle modifiers
def iam_ashrae(theta_deg, b0):
    """K_τα = 1 − b0 (1/cos θ − 1), clipped to [0, 1]. θ = angle of incidence of the beam."""
    if theta_deg >= 89.0:
        return 0.0
    k = 1.0 - b0 * (1.0 / math.cos(math.radians(theta_deg)) - 1.0)
    return max(0.0, min(1.0, k))


def effective_angles(slope):
    """Effective incidence angles of sky-diffuse and ground-reflected radiation (D&B eq. 5.4.2/5.4.1)."""
    th_d = 59.7 - 0.1388 * slope + 0.001497 * slope ** 2
    th_g = 90.0 - 0.5788 * slope + 0.002693 * slope ** 2
    return th_d, th_g


# ---------------------------------------------------------------- PV module
@dataclass
class PVModule:
    name: str
    eta_ref: float        # module efficiency at STC [-]
    mu: float             # temperature coefficient of P_max [1/K], e.g. -0.0029
    noct: float           # NOCT / NMOT [°C]
    area: float           # module area [m²]
    p_stc: float          # rated power [W]
    b0: float = 0.05      # ASHRAE IAM coefficient of the front glass
    tau_alpha: float = 0.9


def cell_temp_noct(t_amb, g_t, noct, eta, tau_alpha=0.9):
    """T_c = T_a + (NOCT − 20)/800 · G_T · (1 − η/τα)   (D&B eq. 23.3.3)."""
    return t_amb + (noct - 20.0) / 800.0 * g_t * (1.0 - eta / tau_alpha)


def pv_efficiency(eta_ref, mu, t_cell):
    """η = η_ref [1 + μ (T_c − 25 °C)]   (D&B eq. 23.2.3, linear temperature model)."""
    return eta_ref * (1.0 + mu * (t_cell - 25.0))


# ---------------------------------------------------------------- glazed flat-plate collector
@dataclass
class FlatPlate:
    name: str
    eta0: float           # zero-loss efficiency (gross area)
    a1: float             # W/(m²K)
    a2: float             # W/(m²K²)
    b0: float = 0.10      # ASHRAE IAM coefficient


def flat_plate_q(g_eff, t_m, t_a, c: FlatPlate):
    """Useful heat per m² [W/m²]: q = η0 G_eff − a1 ΔT − a2 ΔT², ΔT = T_m − T_a. Pump off when q ≤ 0."""
    dt = t_m - t_a
    return max(0.0, c.eta0 * g_eff - c.a1 * dt - c.a2 * dt * dt)


# ---------------------------------------------------------------- unglazed liquid PV/T
@dataclass
class PVTModule:
    name: str
    eta_ref: float        # electrical efficiency at STC [-]
    mu: float             # temperature coefficient of P_max [1/K]
    noct: float           # NMOT [°C], used when the pump is off
    area: float           # gross area [m²]
    p_stc: float          # rated power [W]
    a0: float             # thermal zero-loss efficiency at the reference wind speed (PV at MPP)
    a1: float             # thermal loss coefficient at the reference wind speed [W/(m²K)]
    u_ref: float          # reference wind speed of a0, a1 [m/s]
    a3: float             # wind dependence of the heat losses [J/(m³K)]
    dt_cell: float = 5.0  # cell − mean fluid temperature at 1000 W/m² [K] (assumption)
    b0: float = 0.05      # ASHRAE IAM coefficient, electrical part
    b0_th: float = 0.10   # ASHRAE IAM coefficient, thermal part (certificate: K = 0.94 at 50°)


def pvt_point(g_t, g_eff, t_m, t_a, u, m: PVTModule):
    """
    One operating point of the unglazed PV/T.
    Thermal (EN ISO 9806, unglazed): q = a0 G_eff − [a1 + a3 (u − u_ref)] (T_m − T_a).
    The pump runs only if q > 0. Pump on: T_cell = T_m + dt_cell · G_T/1000.
    Pump off: no heat, the module behaves like a PV module (NMOT model).
    Returns (q_th [W/m²], eta_el [-], t_cell [°C], pump_on).
    """
    du = u - m.u_ref
    a1 = max(m.a1 + m.a3 * du, 0.5 * m.a1)
    q = m.a0 * g_eff - a1 * (t_m - t_a)
    if q > 0:
        tc = t_m + m.dt_cell * g_t / 1000.0
        return q, pv_efficiency(m.eta_ref, m.mu, tc), tc, True
    tc = cell_temp_noct(t_a, g_t, m.noct, m.eta_ref)
    return 0.0, pv_efficiency(m.eta_ref, m.mu, tc), tc, False


# ---------------------------------------------------------------- default products (datasheets)
PV_DEFAULT = PVModule("JinkoSolar Tiger Neo JKM440N-54HL4R-B (n-type TOPCon)",
                      eta_ref=0.2202, mu=-0.0029, noct=45.0, area=1.762 * 1.134, p_stc=440.0)

# a0, a1 per gross area at u = 1.3 m/s, PV at MPP: DualSun datasheet (854 W per module at T_m − T_a = 0 K).
# a3 and the IAM: Solar Keymark certificate 011-7S3217 P (EN ISO 9806:2017); its a6 = 0, so a0 does not depend on wind.
PVT_DEFAULT = PVTModule("DualSun SPRING4 425 TOPCon, insulated (unglazed PV/T)",
                        eta_ref=0.218, mu=-0.0031, noct=45.0, area=1.95, p_stc=425.0,
                        a0=0.438, a1=11.73, u_ref=1.3, a3=1.993)

FPC_DEFAULT = FlatPlate("Bosch FCC 220-2V (glazed flat plate)",
                        eta0=0.705, a1=3.78, a2=0.011)
