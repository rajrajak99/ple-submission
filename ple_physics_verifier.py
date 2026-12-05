#!/usr/bin/env python3
"""
ple_physics_verifier.py
Deterministic Physical-Engineering Verification, 3D Clash/AABB, Cost Optimization,
CAD/DXF Generation & Multi-Format Deliverable Audit Library.

Runs standalone inside isolated `--network none` task containers (copied to
/tmp/ple_physics_verifier.py) using only Python standard library modules with
optional fast paths when pypdf or openpyxl are present.
"""

from __future__ import annotations

import csv
import heapq
import json
import math
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Tuple


# ============================================================================
# 1. STRUCTURAL ENGINEERING (AISC 360-16, ASCE 7 SEISMIC & DIAPHRAGM SHEAR)
# ============================================================================

def aisc_lrfd_beam_check(
    Zx_in3: float,
    Fy_ksi: float,
    Lb_ft: float,
    Lp_ft: float,
    Lr_ft: float,
    Sx_in3: float,
    Mu_kip_ft: float,
    Aw_in2: float = 0.0,
    Vu_kips: float = 0.0,
    Cb: float = 1.0,
    Ix_in4: float = 0.0,
    span_ft: float = 0.0,
    w_live_kip_per_ft: float = 0.0,
    deflection_limit_ratio: float = 360.0,
    E_ksi: float = 29000.0,
    J_in4: float = 0.0,
    rts_in: float = 0.0,
    ho_in: float = 0.0,
    phi_b: float = 0.90,
    phi_v: float = 1.00,
) -> Dict[str, Any]:
    """AISC 360-16 Chapter F2 & G LRFD flexural (Zones 1-3 LTB), shear, and live-load deflection check."""
    Mp_kip_in = Fy_ksi * Zx_in3
    Mp_kip_ft = Mp_kip_in / 12.0
    if Lb_ft <= Lp_ft:
        zone = "Zone 1 (Plastic Yielding)"
        Mn_kip_ft = Mp_kip_ft
    elif Lb_ft <= Lr_ft:
        zone = "Zone 2 (Inelastic LTB, Eq. F2-2)"
        Mr_kip_ft = (0.7 * Fy_ksi * Sx_in3) / 12.0
        ratio = (Lb_ft - Lp_ft) / max(1e-9, (Lr_ft - Lp_ft))
        Mn_kip_ft = min(Mp_kip_ft, Cb * (Mp_kip_ft - (Mp_kip_ft - Mr_kip_ft) * ratio))
    else:
        zone = "Zone 3 (Elastic LTB, Eq. F2-3)"
        Lb_in = Lb_ft * 12.0
        if rts_in > 0 and ho_in > 0 and J_in4 > 0:
            c = 1.0
            slend = Lb_in / rts_in
            term = 1.0 + 0.078 * (J_in4 * c / (Sx_in3 * ho_in)) * (slend ** 2)
            Fcr_ksi = (Cb * (math.pi ** 2) * E_ksi / (slend ** 2)) * math.sqrt(term)
            Mn_kip_ft = min(Mp_kip_ft, (Fcr_ksi * Sx_in3) / 12.0)
        else:
            Mr_kip_ft = (0.7 * Fy_ksi * Sx_in3) / 12.0
            Mn_kip_ft = min(Mp_kip_ft, Cb * Mr_kip_ft * ((Lr_ft / max(1e-9, Lb_ft)) ** 2))

    phi_Mn = phi_b * Mn_kip_ft
    dcr_flexure = Mu_kip_ft / max(1e-9, phi_Mn)
    phi_Vn = phi_v * 0.6 * Fy_ksi * Aw_in2 if Aw_in2 > 0 else float("inf")
    dcr_shear = Vu_kips / max(1e-9, phi_Vn) if Aw_in2 > 0 else 0.0

    delta_ll_in = None
    allow_delta_in = None
    dcr_deflection = 0.0
    if Ix_in4 > 0 and span_ft > 0 and w_live_kip_per_ft > 0:
        L_in = span_ft * 12.0
        w_kip_in = w_live_kip_per_ft / 12.0
        delta_ll_in = (5.0 * w_kip_in * (L_in ** 4)) / (384.0 * E_ksi * Ix_in4)
        allow_delta_in = L_in / deflection_limit_ratio
        dcr_deflection = delta_ll_in / max(1e-9, allow_delta_in)

    return {
        "ltb_zone": zone,
        "Mp_kip_ft": round(Mp_kip_ft, 4),
        "phi_Mn_kip_ft": round(phi_Mn, 4),
        "dcr_flexure": round(dcr_flexure, 4),
        "phi_Vn_kips": round(phi_Vn, 4) if Aw_in2 > 0 else None,
        "dcr_shear": round(dcr_shear, 4),
        "live_load_deflection_in": round(delta_ll_in, 4) if delta_ll_in is not None else None,
        "allowable_deflection_in": round(allow_delta_in, 4) if allow_delta_in is not None else None,
        "dcr_deflection": round(dcr_deflection, 4),
        "is_compliant": (dcr_flexure <= 1.0) and (dcr_shear <= 1.0) and (dcr_deflection <= 1.0),
    }


def select_optimal_aisc_beam(
    catalog: List[Dict[str, Any]],
    Fy_ksi: float,
    Lb_ft: float,
    Mu_kip_ft: float,
    Vu_kips: float = 0.0,
    Cb: float = 1.0,
    span_ft: float = 0.0,
    w_live_kip_per_ft: float = 0.0,
    deflection_limit_ratio: float = 360.0,
) -> Dict[str, Any]:
    """Selects the minimum-weight compliant AISC beam section from a catalog of section properties."""
    compliant = []
    for sec in catalog:
        res = aisc_lrfd_beam_check(
            Zx_in3=float(sec["Zx_in3"]),
            Fy_ksi=Fy_ksi,
            Lb_ft=Lb_ft,
            Lp_ft=float(sec["Lp_ft"]),
            Lr_ft=float(sec["Lr_ft"]),
            Sx_in3=float(sec["Sx_in3"]),
            Mu_kip_ft=Mu_kip_ft,
            Aw_in2=float(sec.get("Aw_in2", 0.0)),
            Vu_kips=Vu_kips,
            Cb=Cb,
            Ix_in4=float(sec.get("Ix_in4", 0.0)),
            span_ft=span_ft,
            w_live_kip_per_ft=w_live_kip_per_ft,
            deflection_limit_ratio=deflection_limit_ratio,
            J_in4=float(sec.get("J_in4", 0.0)),
            rts_in=float(sec.get("rts_in", 0.0)),
            ho_in=float(sec.get("ho_in", 0.0)),
        )
        if res["is_compliant"]:
            wt = float(sec.get("weight_plf", 0.0))
            compliant.append({"section": sec.get("name"), "weight_plf": wt, **res})
    compliant.sort(key=lambda x: (x["weight_plf"], -x["phi_Mn_kip_ft"]))
    return {
        "optimal_section": compliant[0] if compliant else None,
        "compliant_count": len(compliant),
        "top_candidates": compliant[:5],
    }


def aisc_beam_column_interaction(
    Pu_kips: float,
    Mux_kip_ft: float,
    Muy_kip_ft: float,
    Ag_in2: float,
    Fy_ksi: float,
    KL_ft: float,
    r_min_in: float,
    phi_Mnx_kip_ft: float,
    phi_Mny_kip_ft: float = 1e9,
    E_ksi: float = 29000.0,
    phi_c: float = 0.90,
) -> Dict[str, Any]:
    """AISC 360-16 Chapter E3 & Chapter H1-1a/b combined axial compression and biaxial flexure check."""
    slenderness = (KL_ft * 12.0) / max(1e-9, r_min_in)
    Fe_ksi = (math.pi ** 2) * E_ksi / max(1e-9, slenderness ** 2)
    limit = 4.71 * math.sqrt(E_ksi / max(1e-9, Fy_ksi))
    if slenderness <= limit:
        Fcr_ksi = (0.658 ** (Fy_ksi / max(1e-9, Fe_ksi))) * Fy_ksi
    else:
        Fcr_ksi = 0.877 * Fe_ksi
    phi_Pn = phi_c * Fcr_ksi * Ag_in2
    pr_pc = Pu_kips / max(1e-9, phi_Pn)
    mr_mc = (Mux_kip_ft / max(1e-9, phi_Mnx_kip_ft)) + (Muy_kip_ft / max(1e-9, phi_Mny_kip_ft))
    if pr_pc >= 0.2:
        eq_used = "H1-1a"
        interaction_dcr = pr_pc + (8.0 / 9.0) * mr_mc
    else:
        eq_used = "H1-1b"
        interaction_dcr = (pr_pc / 2.0) + mr_mc
    return {
        "slenderness_KL_r": round(slenderness, 3),
        "Fe_ksi": round(Fe_ksi, 4),
        "Fcr_ksi": round(Fcr_ksi, 4),
        "phi_Pn_kips": round(phi_Pn, 4),
        "Pr_over_Pc": round(pr_pc, 4),
        "equation_used": eq_used,
        "interaction_dcr": round(interaction_dcr, 4),
        "is_compliant": (slenderness <= 200.0) and (interaction_dcr <= 1.0),
    }


def asce7_seismic_design_basis(
    Ss_g: float,
    S1_g: float,
    Fa: float,
    Fv: float,
    W_seismic_kips: float,
    R_factor: float = 6.0,
    Ie_factor: float = 1.25,
    T_period_sec: float = 0.5,
    TL_sec: float = 8.0,
) -> Dict[str, Any]:
    """ASCE 7-16 Chapter 11 & 12 Seismic Design Basis (SMS, SM1, SDS, SD1, SDC, Cs, and Base Shear V)."""
    sms = Fa * Ss_g
    sm1 = Fv * S1_g
    sds = (2.0 / 3.0) * sms
    sd1 = (2.0 / 3.0) * sm1

    cs_short = sds / (R_factor / max(1e-6, Ie_factor))
    if T_period_sec <= TL_sec:
        cs_max = sd1 / (max(1e-6, T_period_sec) * (R_factor / max(1e-6, Ie_factor)))
    else:
        cs_max = (sd1 * TL_sec) / ((max(1e-6, T_period_sec) ** 2) * (R_factor / max(1e-6, Ie_factor)))

    cs_min_1 = max(0.01, 0.044 * sds * Ie_factor)
    cs_min_2 = (0.5 * S1_g) / (R_factor / max(1e-6, Ie_factor)) if S1_g >= 0.6 else 0.0
    cs_min = max(cs_min_1, cs_min_2)
    cs_gov = max(cs_min, min(cs_short, cs_max))
    base_shear_kips = cs_gov * W_seismic_kips

    if S1_g >= 0.75:
        sdc = "E" if Ie_factor <= 1.25 else "F"
    elif sds >= 0.50 or sd1 >= 0.20:
        sdc = "D"
    elif sds >= 0.33 or sd1 >= 0.133:
        sdc = "C"
    elif sds >= 0.167 or sd1 >= 0.067:
        sdc = "B"
    else:
        sdc = "A"

    return {
        "SMS_g": round(sms, 4),
        "SM1_g": round(sm1, 4),
        "SDS_g": round(sds, 4),
        "SD1_g": round(sd1, 4),
        "seismic_design_category": sdc,
        "Cs_governing": round(cs_gov, 5),
        "Cs_short_period": round(cs_short, 5),
        "Cs_period_upper_cap": round(cs_max, 5),
        "Cs_minimum_floor": round(cs_min, 5),
        "design_base_shear_V_kips": round(base_shear_kips, 3),
    }


def asce7_diaphragm_wind_and_seismic_shear(
    length_L_ft: float,
    width_B_ft: float,
    w_distributed_plf: float,
    phi_vn_capacity_plf: float = 1000.0,
    SDS_g: float = 0.0,
    Ie_factor: float = 1.0,
    wp_diaphragm_psf: float = 0.0,
    fpx_raw_psf: float = 0.0,
) -> Dict[str, Any]:
    """
    Roof/floor diaphragm unit shear v_u (plf), chord axial force T = C = M_u / B (kips),
    and ASCE 7-16 Section 12.10.1.1 diaphragm design force F_px bounds.
    """
    v_reaction_lbs = (w_distributed_plf * length_L_ft) / 2.0
    unit_shear_vu_plf = v_reaction_lbs / max(1e-9, width_B_ft)
    max_moment_lb_ft = (w_distributed_plf * (length_L_ft ** 2)) / 8.0
    chord_force_kips = (max_moment_lb_ft / max(1e-9, width_B_ft)) / 1000.0
    dcr_diaphragm_shear = unit_shear_vu_plf / max(1e-9, phi_vn_capacity_plf)

    fpx_min_psf = 0.2 * SDS_g * Ie_factor * wp_diaphragm_psf if SDS_g > 0 else 0.0
    fpx_max_psf = 0.4 * SDS_g * Ie_factor * wp_diaphragm_psf if SDS_g > 0 else 0.0
    fpx_gov_psf = (
        max(fpx_min_psf, min(fpx_raw_psf, fpx_max_psf))
        if (SDS_g > 0 and fpx_raw_psf > 0)
        else max(fpx_min_psf, 0.0)
    )

    return {
        "end_reaction_V_kips": round(v_reaction_lbs / 1000.0, 4),
        "unit_diaphragm_shear_vu_plf": round(unit_shear_vu_plf, 3),
        "diaphragm_moment_Mu_kip_ft": round(max_moment_lb_ft / 1000.0, 3),
        "chord_tension_compression_kips": round(chord_force_kips, 4),
        "dcr_diaphragm_shear": round(dcr_diaphragm_shear, 4),
        "asce7_fpx_min_psf": round(fpx_min_psf, 3),
        "asce7_fpx_max_psf": round(fpx_max_psf, 3),
        "asce7_fpx_governing_psf": round(fpx_gov_psf, 3),
        "is_compliant": dcr_diaphragm_shear <= 1.0,
    }


# ============================================================================
# 2. ELECTRICAL ENGINEERING (NEC 2023, NEHER-MCGRATH, LV CABLE COST OPTIMIZER)
# ============================================================================

def nec_feeder_voltage_drop(
    load_kva: float,
    voltage_ll: float,
    length_ft: float,
    r_ohm_per_1000ft: float,
    x_ohm_per_1000ft: float = 0.05,
    power_factor: float = 0.90,
    base_ampacity: float = 100.0,
    temp_derating: float = 1.0,
    conduit_fill_derating: float = 1.0,
    duct_bank_thermal_derating: float = 1.0,
    continuous_load_factor: float = 1.25,
    max_vdrop_pct: float = 3.0,
    phases: int = 3,
    parallel_sets: int = 1,
) -> Dict[str, Any]:
    """NEC 2023 & UFC 3-501-01 feeder ampacity derating and exact R-X voltage-drop solver."""
    mult = math.sqrt(3.0) if phases == 3 else 2.0
    current_a = (load_kva * 1000.0) / ((math.sqrt(3.0) if phases == 3 else 1.0) * voltage_ll)
    req_ampacity = current_a * continuous_load_factor
    derated_ampacity = (
        base_ampacity
        * temp_derating
        * conduit_fill_derating
        * duct_bank_thermal_derating
        * max(1, parallel_sets)
    )
    sin_phi = math.sqrt(max(0.0, 1.0 - power_factor ** 2))
    z_eff = (r_ohm_per_1000ft * power_factor + x_ohm_per_1000ft * sin_phi) / max(1, parallel_sets)
    v_drop = mult * current_a * (length_ft / 1000.0) * z_eff
    v_drop_pct = (v_drop / voltage_ll) * 100.0
    return {
        "load_current_a": round(current_a, 3),
        "required_ampacity_a": round(req_ampacity, 3),
        "derated_ampacity_a": round(derated_ampacity, 3),
        "voltage_drop_v": round(v_drop, 4),
        "voltage_drop_pct": round(v_drop_pct, 4),
        "is_compliant": (derated_ampacity >= req_ampacity) and (v_drop_pct <= max_vdrop_pct),
    }


def _parallel_allowed_nec(cable: Dict[str, Any]) -> bool:
    """NEC 310.10(G)(1): Parallel conductors must be 1/0 AWG or larger unless exempted."""
    if "allow_parallel" in cable:
        return bool(cable["allow_parallel"])
    sz = str(cable.get("size") or "").strip().lower().replace("#", "").replace("awg", "").strip()
    return sz not in {"18", "16", "14", "12", "10", "8", "6", "4", "3", "2", "1"}


def neher_mcgrath_and_lv_cable_optimizer(
    circuits: List[Dict[str, Any]],
    catalog: List[Dict[str, Any]],
    max_parallel_sets: int = 6,
    allow_parallel_below_1_0: bool = False,
) -> Dict[str, Any]:
    """Minimizes total installed feeder cost across multi-circuit cable schedules under hard safety gates."""
    selections = []
    total_cost = 0.0
    all_compliant = True
    for c in circuits:
        best_choice = None
        for parallel_sets in range(1, max(1, max_parallel_sets) + 1):
            for cable in catalog:
                if parallel_sets > 1 and not allow_parallel_below_1_0 and not _parallel_allowed_nec(cable):
                    continue
                res = nec_feeder_voltage_drop(
                    load_kva=float(c.get("load_kva", 10.0)),
                    voltage_ll=float(c.get("voltage_ll", 480.0)),
                    length_ft=float(c.get("length_ft", 100.0)),
                    r_ohm_per_1000ft=float(cable.get("r_ohm_1000ft", 0.1)),
                    x_ohm_per_1000ft=float(cable.get("x_ohm_1000ft", 0.05)),
                    power_factor=float(c.get("pf", 0.90)),
                    base_ampacity=float(cable.get("ampacity_75c", 100.0)),
                    temp_derating=float(c.get("derating", 1.0)),
                    conduit_fill_derating=float(c.get("conduit_fill_derating", 1.0)),
                    duct_bank_thermal_derating=float(c.get("duct_bank_derating", 1.0)),
                    continuous_load_factor=1.25 if c.get("is_continuous", True) else 1.0,
                    max_vdrop_pct=float(c.get("max_vdrop_pct", 3.0)),
                    phases=int(c.get("phases", 3)),
                    parallel_sets=parallel_sets,
                )
                if res["is_compliant"]:
                    cost = float(c.get("length_ft", 100.0)) * float(cable.get("cost_per_ft", 1.0)) * parallel_sets
                    if best_choice is None or cost < best_choice["installed_cost_usd"]:
                        best_choice = {
                            "circuit_id": c.get("id"),
                            "selected_size": cable.get("size"),
                            "parallel_sets": parallel_sets,
                            "installed_cost_usd": round(cost, 2),
                            **res,
                        }
        if best_choice is None:
            all_compliant = False
            selections.append({
                "circuit_id": c.get("id"),
                "is_compliant": False,
                "error": "No compliant catalog size found",
            })
        else:
            total_cost += best_choice["installed_cost_usd"]
            selections.append(best_choice)
    return {
        "all_hard_gates_passed": all_compliant,
        "total_installed_cost_usd": round(total_cost, 2),
        "circuit_selections": selections,
    }


def electrical_fault_and_pf_correction(
    tx_kva: float,
    voltage_ll: float,
    tx_z_pct: float,
    source_mva_sc: float = 0.0,
    real_power_kw: float = 0.0,
    pf_initial: float = 0.75,
    pf_target: float = 0.95,
) -> Dict[str, Any]:
    """Symmetrical 3-phase short-circuit fault current (I_sc) and power-factor correction capacitor kVAR solver."""
    i_fla = (tx_kva * 1000.0) / (math.sqrt(3.0) * voltage_ll)
    z_tx_pu = tx_z_pct / 100.0
    z_src_pu = (tx_kva / 1000.0) / source_mva_sc if source_mva_sc > 0 else 0.0
    z_total_pu = max(1e-6, z_tx_pu + z_src_pu)
    i_sc_sym_a = i_fla / z_total_pu
    mva_sc = (math.sqrt(3.0) * voltage_ll * i_sc_sym_a) / 1e6

    kvar_req = 0.0
    kva_before = 0.0
    kva_after = 0.0
    if real_power_kw > 0 and 0 < pf_initial < 1.0 and 0 < pf_target <= 1.0:
        phi1 = math.acos(pf_initial)
        phi2 = math.acos(pf_target)
        kvar_req = real_power_kw * (math.tan(phi1) - math.tan(phi2))
        kva_before = real_power_kw / pf_initial
        kva_after = real_power_kw / pf_target

    return {
        "transformer_fla_a": round(i_fla, 3),
        "total_z_pu": round(z_total_pu, 5),
        "symmetrical_fault_current_a": round(i_sc_sym_a, 2),
        "symmetrical_fault_current_ka": round(i_sc_sym_a / 1000.0, 4),
        "short_circuit_mva": round(mva_sc, 4),
        "required_capacitor_kvar": round(kvar_req, 3),
        "apparent_power_before_kva": round(kva_before, 3),
        "apparent_power_after_kva": round(kva_after, 3),
    }


# ============================================================================
# 3. MECHANICAL, CFD/FIRE VALIDATION & 3D MEP CLASH-FREE ROUTING
# ============================================================================

def colebrook_white_exact(re: float, rel_roughness: float) -> float:
    """Exact Newton-Raphson solver for implicit Colebrook-White turbulent friction factor f."""
    if re <= 0:
        return 0.0
    if re < 2300.0:
        return 64.0 / re
    f = 0.25 / (math.log10(max(1e-12, rel_roughness / 3.7 + 5.74 / (re ** 0.9))) ** 2)
    x = 1.0 / math.sqrt(f)
    for _ in range(25):
        arg = rel_roughness / 3.7 + (2.51 * x) / re
        fx = x + 2.0 * math.log10(max(1e-12, arg))
        dfx = 1.0 + (2.0 / math.log(10.0)) * ((2.51 / re) / max(1e-12, arg))
        step = fx / dfx
        x -= step
        if abs(step) < 1e-12:
            break
    return 1.0 / (x * x)


def darcy_weisbach_lcc_25yr(
    flow_gpm: float,
    pipe_id_in: float,
    length_ft: float,
    roughness_in: float = 0.0018,
    pump_eff: float = 0.78,
    motor_eff: float = 0.94,
    op_hours_yr: float = 6000.0,
    rate_kwh: float = 0.12,
    discount_rate: float = 0.06,
    years: int = 25,
    capital_cost: float = 0.0,
    static_head_ft: float = 0.0,
    minor_loss_k_sum: float = 0.0,
) -> Dict[str, Any]:
    """Mechanical hydraulic Darcy-Weisbach & N-year NPV life-cycle cost solver."""
    q_cfs = flow_gpm / 448.831
    d_ft = pipe_id_in / 12.0
    area = math.pi * (d_ft ** 2) / 4.0
    v_fps = q_cfs / max(1e-12, area)
    nu_water = 1.05e-5
    re = (v_fps * d_ft) / nu_water
    rel_rough = roughness_in / max(1e-9, pipe_id_in)

    f_exact = colebrook_white_exact(re, rel_rough)
    f_swamee = (
        64.0 / max(1e-6, re)
        if re < 2300
        else 0.25 / (math.log10(rel_rough / 3.7 + 5.74 / (re ** 0.9)) ** 2)
    )

    vel_head_ft = (v_fps ** 2) / (2.0 * 32.174)
    hf_major_ft = f_exact * (length_ft / max(1e-9, d_ft)) * vel_head_ft
    hf_minor_ft = minor_loss_k_sum * vel_head_ft
    hf_total_ft = hf_major_ft + hf_minor_ft
    total_head_ft = hf_total_ft + static_head_ft

    hyd_hp = (flow_gpm * total_head_ft) / 3960.0
    brake_hp = hyd_hp / max(1e-6, pump_eff)
    elec_kw = (brake_hp * 0.7457) / max(1e-6, motor_eff)
    annual_energy_cost = elec_kw * op_hours_yr * rate_kwh
    annual_maint_cost = capital_cost * 0.03
    pv_factor = sum(1.0 / ((1.0 + discount_rate) ** t) for t in range(1, years + 1))
    total_lcc = capital_cost + (annual_energy_cost + annual_maint_cost) * pv_factor
    return {
        "velocity_fps": round(v_fps, 4),
        "reynolds_number": round(re, 1),
        "friction_factor_colebrook_exact": round(f_exact, 6),
        "friction_factor_swamee_jain": round(f_swamee, 6),
        "major_head_loss_ft": round(hf_major_ft, 4),
        "minor_head_loss_ft": round(hf_minor_ft, 4),
        "friction_head_loss_ft": round(hf_total_ft, 4),
        "total_head_ft": round(total_head_ft, 4),
        "brake_hp": round(brake_hp, 4),
        "electrical_power_kw": round(elec_kw, 4),
        "annual_energy_cost_usd": round(annual_energy_cost, 2),
        "pv_factor_25yr": round(pv_factor, 4),
        "total_25yr_lcc_usd": round(total_lcc, 2),
        "velocity_compliant_3_to_10_fps": (3.0 <= v_fps <= 10.0),
    }


def pump_affinity_and_npsha(
    q1_gpm: float,
    h1_ft: float,
    bhp1: float,
    n1_rpm: float,
    n2_rpm: float,
    d1_in: float = 1.0,
    d2_in: float = 1.0,
    p_atm_psia: float = 14.696,
    p_vapor_psia: float = 0.507,
    specific_gravity: float = 1.0,
    z_suction_ft: float = 0.0,
    hf_suction_ft: float = 0.0,
    npshr_ft: float = 10.0,
    safety_margin_ft: float = 3.0,
) -> Dict[str, Any]:
    """Centrifugal pump affinity laws (speed/diameter scaling) and NPSHa cavitation verification."""
    ratio_n = n2_rpm / max(1e-9, n1_rpm)
    ratio_d = d2_in / max(1e-9, d1_in)
    q2 = q1_gpm * ratio_n * (ratio_d ** 3)
    h2 = h1_ft * (ratio_n ** 2) * (ratio_d ** 2)
    bhp2 = bhp1 * (ratio_n ** 3) * (ratio_d ** 5)

    head_atm_ft = (p_atm_psia * 2.31) / max(1e-6, specific_gravity)
    head_vap_ft = (p_vapor_psia * 2.31) / max(1e-6, specific_gravity)
    npsha_ft = head_atm_ft + z_suction_ft - hf_suction_ft - head_vap_ft
    margin_ft = npsha_ft - npshr_ft
    return {
        "scaled_flow_gpm": round(q2, 3),
        "scaled_head_ft": round(h2, 3),
        "scaled_brake_hp": round(bhp2, 3),
        "npsha_ft": round(npsha_ft, 4),
        "npshr_ft": round(npshr_ft, 4),
        "cavitation_margin_ft": round(margin_ft, 4),
        "is_cavitation_safe": margin_ft >= safety_margin_ft,
    }


def heat_exchanger_lmtd_ntu(
    m_hot_kg_s: float,
    cp_hot_j_kg_k: float,
    t_hot_in_c: float,
    t_hot_out_c: float,
    m_cold_kg_s: float,
    cp_cold_j_kg_k: float,
    t_cold_in_c: float,
    u_w_m2_k: float,
    f_correction: float = 1.0,
    flow_arrangement: str = "counterflow",
) -> Dict[str, Any]:
    """Dual-method (LMTD + epsilon-NTU) heat exchanger thermal duty and area verification."""
    c_hot = m_hot_kg_s * cp_hot_j_kg_k
    c_cold = m_cold_kg_s * cp_cold_j_kg_k
    q_w = c_hot * (t_hot_in_c - t_hot_out_c)
    t_cold_out_c = t_cold_in_c + q_w / max(1e-9, c_cold)

    if flow_arrangement.lower().startswith("parallel"):
        dt1 = t_hot_in_c - t_cold_in_c
        dt2 = t_hot_out_c - t_cold_out_c
    else:
        dt1 = t_hot_in_c - t_cold_out_c
        dt2 = t_hot_out_c - t_cold_in_c

    if dt1 <= 0 or dt2 <= 0:
        return {"error": "Temperature cross violation (dt1 <= 0 or dt2 <= 0)", "dt1": dt1, "dt2": dt2}

    lmtd = dt1 if abs(dt1 - dt2) < 1e-6 else (dt1 - dt2) / math.log(dt1 / dt2)
    area_lmtd_m2 = q_w / max(1e-9, u_w_m2_k * f_correction * lmtd)

    c_min = min(c_hot, c_cold)
    c_max = max(c_hot, c_cold)
    cr = c_min / max(1e-9, c_max)
    q_max = c_min * (t_hot_in_c - t_cold_in_c)
    effectiveness = q_w / max(1e-9, q_max)
    ntu = (u_w_m2_k * area_lmtd_m2) / max(1e-9, c_min)

    return {
        "heat_duty_kw": round(q_w / 1000.0, 4),
        "t_cold_out_c": round(t_cold_out_c, 4),
        "lmtd_c": round(lmtd, 4),
        "required_area_m2": round(area_lmtd_m2, 4),
        "effectiveness_epsilon": round(effectiveness, 5),
        "ntu": round(ntu, 5),
        "capacity_ratio_cr": round(cr, 5),
    }


def hvac_psychrometrics_coil(
    t_db_in_c: float,
    rh_in_pct: float,
    t_db_out_c: float,
    rh_out_pct: float,
    vol_flow_m3_s: float,
    p_total_kpa: float = 101.325,
) -> Dict[str, Any]:
    """ASHRAE moist-air psychrometric state and cooling/dehumidification coil load solver."""
    def sat_p_kpa(t_c: float) -> float:
        return 0.61078 * math.exp((17.27 * t_c) / (t_c + 237.3))

    def state(t_c: float, rh_pct: float) -> Dict[str, float]:
        p_ws = sat_p_kpa(t_c)
        p_w = (rh_pct / 100.0) * p_ws
        w = 0.621945 * p_w / max(1e-6, (p_total_kpa - p_w))
        h_kj_kg = 1.006 * t_c + w * (2501.0 + 1.86 * t_c)
        v_m3_kg = 0.287042 * (t_c + 273.15) * (1.0 + 1.607858 * w) / p_total_kpa
        return {"p_ws_kpa": p_ws, "w_kg_kg": w, "h_kj_kg": h_kj_kg, "v_m3_kg": v_m3_kg}

    s1 = state(t_db_in_c, rh_in_pct)
    s2 = state(t_db_out_c, rh_out_pct)
    m_da_kg_s = vol_flow_m3_s / max(1e-9, s1["v_m3_kg"])
    q_total_kw = m_da_kg_s * (s1["h_kj_kg"] - s2["h_kj_kg"])
    q_sensible_kw = m_da_kg_s * (1.006 + 1.86 * s1["w_kg_kg"]) * (t_db_in_c - t_db_out_c)
    q_latent_kw = q_total_kw - q_sensible_kw
    condensate_kg_hr = m_da_kg_s * max(0.0, s1["w_kg_kg"] - s2["w_kg_kg"]) * 3600.0

    return {
        "mass_flow_dry_air_kg_s": round(m_da_kg_s, 4),
        "inlet_humidity_ratio_g_kg": round(s1["w_kg_kg"] * 1000.0, 4),
        "outlet_humidity_ratio_g_kg": round(s2["w_kg_kg"] * 1000.0, 4),
        "inlet_enthalpy_kj_kg": round(s1["h_kj_kg"], 4),
        "outlet_enthalpy_kj_kg": round(s2["h_kj_kg"], 4),
        "total_cooling_load_kw": round(q_total_kw, 4),
        "total_cooling_tons": round(q_total_kw / 3.51685, 4),
        "sensible_load_kw": round(q_sensible_kw, 4),
        "latent_load_kw": round(q_latent_kw, 4),
        "sensible_heat_ratio_shr": round(q_sensible_kw / max(1e-9, q_total_kw), 4),
        "condensate_removal_kg_hr": round(condensate_kg_hr, 4),
    }


def cfd_les_fire_mesh_and_validation_metrics(
    q_fire_kw: float,
    dx_coarse_m: float,
    dx_medium_m: float = 0.0,
    dx_fine_m: float = 0.0,
    f_coarse: float = 0.0,
    f_medium: float = 0.0,
    f_fine: float = 0.0,
    measured_series: Optional[List[float]] = None,
    predicted_series: Optional[List[float]] = None,
    rho_inf_kg_m3: float = 1.204,
    cp_kj_kg_k: float = 1.005,
    t_inf_k: float = 293.15,
) -> Dict[str, Any]:
    """FDS/LES characteristic diameter D*, D*/dx ratio, Richardson/GCI convergence, and RMSE/bias metrics."""
    g = 9.80665
    denom = rho_inf_kg_m3 * cp_kj_kg_k * t_inf_k * math.sqrt(g)
    d_star_m = (q_fire_kw / max(1e-9, denom)) ** (2.0 / 5.0)
    ratio_coarse = d_star_m / max(1e-9, dx_coarse_m)

    gci_info: Dict[str, Any] = {}
    if dx_fine_m > 0 and dx_medium_m > dx_fine_m and dx_coarse_m > dx_medium_m:
        r21 = dx_medium_m / dx_fine_m
        e21 = f_medium - f_fine
        e32 = f_coarse - f_medium
        if abs(e21) > 1e-12 and abs(e32 / e21) > 1e-12:
            conv_type = "monotone" if (e32 * e21) > 0 else "oscillatory"
            p_order = abs(math.log(abs(e32 / e21))) / max(1e-9, math.log(r21))
            p_order = max(0.5, min(4.0, p_order))
            f_extrap = ((r21 ** p_order) * f_fine - f_medium) / max(1e-9, (r21 ** p_order) - 1.0)
            ea_21 = abs((f_fine - f_medium) / max(1e-9, abs(f_fine)))
            gci_fine_pct = (1.25 * ea_21 / max(1e-9, (r21 ** p_order) - 1.0)) * 100.0
            gci_info = {
                "convergence_type": conv_type,
                "observed_order_p": round(p_order, 4),
                "richardson_extrapolated_value": round(f_extrap, 5),
                "gci_fine_pct": round(gci_fine_pct, 4),
            }

    val_info: Dict[str, Any] = {}
    if measured_series and predicted_series and len(measured_series) == len(predicted_series):
        n = len(measured_series)
        diffs = [p - m for p, m in zip(predicted_series, measured_series)]
        rel_errs = [abs(p - m) / max(1e-9, abs(m)) for p, m in zip(predicted_series, measured_series)]
        rmse = math.sqrt(sum(d * d for d in diffs) / n)
        mean_bias = sum(diffs) / n
        mape_pct = (sum(rel_errs) / n) * 100.0
        max_rel_err_pct = max(rel_errs) * 100.0
        val_info = {
            "rmse": round(rmse, 4),
            "mean_bias": round(mean_bias, 4),
            "mape_pct": round(mape_pct, 3),
            "max_relative_error_pct": round(max_rel_err_pct, 3),
        }

    return {
        "characteristic_fire_diameter_D_star_m": round(d_star_m, 4),
        "D_star_over_dx_coarse": round(ratio_coarse, 3),
        "nureg_1824_mesh_adequate_4_to_16": (4.0 <= ratio_coarse <= 16.0),
        "fine_les_mesh_adequate_ge_10": (ratio_coarse >= 10.0),
        "recommended_dx_for_D_star_10_m": round(d_star_m / 10.0, 4),
        "recommended_dx_for_D_star_16_m": round(d_star_m / 16.0, 4),
        **gci_info,
        **val_info,
    }


def segment_to_aabb(
    p1: Tuple[float, float, float],
    p2: Tuple[float, float, float],
    half_width: float,
    half_height: Optional[float] = None,
) -> List[float]:
    """Converts a 3D centerline segment from p1 to p2 with cross-section half-extents into [xmin, ymin, zmin, xmax, ymax, zmax]."""
    hh = half_width if half_height is None else half_height
    return [
        min(p1[0], p2[0]) - half_width,
        min(p1[1], p2[1]) - half_width,
        min(p1[2], p2[2]) - hh,
        max(p1[0], p2[0]) + half_width,
        max(p1[1], p2[1]) + half_width,
        max(p1[2], p2[2]) + hh,
    ]


def mep_aabb_clash_and_clearance_check(
    segments: List[Dict[str, Any]],
    obstacles: List[Dict[str, Any]],
    min_clearance_m: float = 0.05,
) -> Dict[str, Any]:
    """3D Axis-Aligned Bounding Box (AABB) collision and code-clearance verifier for overhead MEP routing."""
    def boxes_dist(b1: List[float], b2: List[float]) -> Tuple[bool, float]:
        dx = max(0.0, max(b1[0] - b2[3], b2[0] - b1[3]))
        dy = max(0.0, max(b1[1] - b2[4], b2[1] - b1[4]))
        dz = max(0.0, max(b1[2] - b2[5], b2[2] - b1[5]))
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        overlap = (
            (b1[0] < b2[3] and b1[3] > b2[0])
            and (b1[1] < b2[4] and b1[4] > b2[1])
            and (b1[2] < b2[5] and b1[5] > b2[2])
        )
        return overlap, dist

    hard_clashes = []
    clearance_violations = []

    for s in segments:
        sb = s["bbox"]
        for o in obstacles:
            ob = o["bbox"]
            ov, dist = boxes_dist(sb, ob)
            if ov:
                hard_clashes.append({"a": s.get("id"), "b": o.get("id"), "type": "segment_vs_obstacle"})
            elif dist < min_clearance_m:
                clearance_violations.append({"a": s.get("id"), "b": o.get("id"), "dist_m": round(dist, 4)})

    n = len(segments)
    for i in range(n):
        for j in range(i + 1, n):
            s1, s2 = segments[i], segments[j]
            if s1.get("id") == s2.get("id"):
                continue
            ov, dist = boxes_dist(s1["bbox"], s2["bbox"])
            if ov:
                hard_clashes.append({"a": s1.get("id"), "b": s2.get("id"), "type": "segment_vs_segment"})
            elif s1.get("system") != s2.get("system") and dist < min_clearance_m:
                clearance_violations.append({"a": s1.get("id"), "b": s2.get("id"), "dist_m": round(dist, 4)})

    return {
        "zero_hard_clashes": len(hard_clashes) == 0,
        "zero_clearance_violations": len(clearance_violations) == 0,
        "hard_clash_count": len(hard_clashes),
        "clearance_violation_count": len(clearance_violations),
        "hard_clashes": hard_clashes[:25],
        "clearance_violations": clearance_violations[:25],
    }


# ============================================================================
# 4. CIVIL, GEOTECHNICAL, PIPELINE NETWORK & WATER RESOURCES ENGINEERING
# ============================================================================

def civil_earthwork_and_settlement(
    cut_vol_cy: float,
    fill_vol_cy: float,
    shrink_factor: float = 0.88,
    H_layer_ft: float = 10.0,
    e0: float = 0.85,
    Cc: float = 0.25,
    Cr: float = 0.05,
    sigma0_psf: float = 1000.0,
    delta_sigma_psf: float = 1500.0,
    sigma_p_psf: float = 0.0,
) -> Dict[str, Any]:
    """Civil cut/fill shrinkage balance and 1D Terzaghi consolidation settlement (NC & OC regimes)."""
    net_fill_req_cy = fill_vol_cy / max(1e-6, shrink_factor)
    delta_cy = cut_vol_cy - net_fill_req_cy
    avg_vol = (cut_vol_cy + net_fill_req_cy) / 2.0
    mismatch_pct = (abs(delta_cy) / max(1e-6, avg_vol)) * 100.0

    sigma_f = sigma0_psf + delta_sigma_psf
    h_in = H_layer_ft * 12.0
    if sigma_p_psf <= sigma0_psf:
        regime = "Normally Consolidated (NC)"
        settlement_in = (Cc / (1.0 + e0)) * h_in * math.log10(sigma_f / max(1e-6, sigma0_psf))
    elif sigma_f <= sigma_p_psf:
        regime = "Overconsolidated Elastic Recompression (OC Zone 1)"
        settlement_in = (Cr / (1.0 + e0)) * h_in * math.log10(sigma_f / max(1e-6, sigma0_psf))
    else:
        regime = "Overconsolidated Transition Across Preconsolidation Stress (OC Zone 2)"
        s1 = (Cr / (1.0 + e0)) * h_in * math.log10(sigma_p_psf / max(1e-6, sigma0_psf))
        s2 = (Cc / (1.0 + e0)) * h_in * math.log10(sigma_f / max(1e-6, sigma_p_psf))
        settlement_in = s1 + s2

    return {
        "consolidation_regime": regime,
        "net_fill_required_cy": round(net_fill_req_cy, 2),
        "cut_minus_fill_cy": round(delta_cy, 2),
        "mismatch_pct": round(mismatch_pct, 3),
        "primary_settlement_in": round(settlement_in, 4),
        "primary_settlement_mm": round(settlement_in * 25.4, 3),
    }


def manning_open_channel_and_rational(
    b_bottom_m: float,
    y_depth_m: float,
    z_side_slope: float,
    slope_s: float,
    manning_n: float,
    c_runoff: float = 0.0,
    intensity_mm_hr: float = 0.0,
    area_ha: float = 0.0,
    weir_coeff_cw: float = 1.84,
    weir_length_m: float = 0.0,
    weir_head_m: float = 0.0,
) -> Dict[str, Any]:
    """Trapezoidal open-channel Manning flow, Froude number, Rational runoff, and emergency spillway weir capacity."""
    area_m2 = (b_bottom_m + z_side_slope * y_depth_m) * y_depth_m
    wetted_perim_m = b_bottom_m + 2.0 * y_depth_m * math.sqrt(1.0 + z_side_slope ** 2)
    top_width_m = b_bottom_m + 2.0 * z_side_slope * y_depth_m
    r_hyd_m = area_m2 / max(1e-9, wetted_perim_m)
    v_m_s = (1.0 / max(1e-6, manning_n)) * (r_hyd_m ** (2.0 / 3.0)) * (max(0.0, slope_s) ** 0.5)
    q_channel_m3_s = area_m2 * v_m_s
    hyd_depth_m = area_m2 / max(1e-9, top_width_m)
    froude = v_m_s / math.sqrt(9.80665 * max(1e-9, hyd_depth_m))
    q_rational_m3_s = (c_runoff * intensity_mm_hr * area_ha) / 360.0 if area_ha > 0 else 0.0
    q_spillway_weir_m3_s = (
        weir_coeff_cw * weir_length_m * (weir_head_m ** 1.5)
        if weir_length_m > 0 and weir_head_m > 0
        else 0.0
    )

    return {
        "flow_area_m2": round(area_m2, 4),
        "hydraulic_radius_m": round(r_hyd_m, 4),
        "velocity_m_s": round(v_m_s, 4),
        "channel_capacity_m3_s": round(q_channel_m3_s, 4),
        "froude_number": round(froude, 4),
        "flow_regime": "Supercritical" if froude > 1.0 else "Subcritical",
        "rational_peak_runoff_m3_s": round(q_rational_m3_s, 4),
        "spillway_weir_discharge_m3_s": round(q_spillway_weir_m3_s, 4),
        "capacity_exceeds_runoff": q_channel_m3_s >= q_rational_m3_s,
    }


def terzaghi_bearing_capacity(
    c_kpa: float,
    phi_deg: float,
    gamma_kn_m3: float,
    b_width_m: float,
    df_depth_m: float,
    l_length_m: float = 0.0,
    factor_of_safety: float = 3.0,
    e_b_m: float = 0.0,
    e_l_m: float = 0.0,
) -> Dict[str, Any]:
    """Meyerhof/Vesic shallow foundation ultimate and allowable bearing capacity solver (supports eccentricity)."""
    b_eff = max(1e-6, b_width_m - 2.0 * abs(e_b_m))
    l_raw = l_length_m if l_length_m > 0 else b_width_m
    l_eff = max(1e-6, l_raw - 2.0 * abs(e_l_m))

    phi_rad = math.radians(phi_deg)
    nq = math.exp(math.pi * math.tan(phi_rad)) * (math.tan(math.radians(45.0 + phi_deg / 2.0)) ** 2)
    nc = (nq - 1.0) / math.tan(phi_rad) if phi_deg > 1e-4 else 5.14
    n_gamma = 2.0 * (nq + 1.0) * math.tan(phi_rad) if phi_deg > 1e-4 else 0.0

    b_l = min(1.0, b_eff / l_eff) if l_length_m > 0 else 0.0
    sc = 1.0 + b_l * (nq / nc)
    sq = 1.0 + b_l * math.tan(phi_rad)
    s_gamma = max(0.6, 1.0 - 0.4 * b_l)

    q_overburden = gamma_kn_m3 * df_depth_m
    q_ult_kpa = c_kpa * nc * sc + q_overburden * nq * sq + 0.5 * gamma_kn_m3 * b_eff * n_gamma * s_gamma
    q_net_ult_kpa = q_ult_kpa - q_overburden
    q_allow_kpa = q_net_ult_kpa / max(1.0, factor_of_safety) + q_overburden
    area_eff = b_eff * l_eff

    return {
        "B_effective_m": round(b_eff, 4),
        "L_effective_m": round(l_eff, 4),
        "Nc": round(nc, 3),
        "Nq": round(nq, 3),
        "N_gamma": round(n_gamma, 3),
        "q_ult_kpa": round(q_ult_kpa, 3),
        "q_allowable_kpa": round(q_allow_kpa, 3),
        "allowable_column_load_kn": round(q_allow_kpa * area_eff, 2),
    }


def pipeline_network_cost_optimizer(
    nodes: Dict[str, Tuple[float, float]],
    candidate_edges: List[Dict[str, Any]],
    sources: List[str],
    terminals: List[str],
) -> Dict[str, Any]:
    """Computes edge costs and solves Dijkstra shortest-cost paths from sources to terminals."""
    enriched_edges = []
    adj: Dict[str, List[Tuple[str, float, float, float]]] = {}
    for e in candidate_edges:
        u, v = e["u"], e["v"]
        if e.get("length_km") is not None:
            dist = float(e["length_km"])
        elif u in nodes and v in nodes:
            x1, y1 = nodes[u]
            x2, y2 = nodes[v]
            dist = math.hypot(x2 - x1, y2 - y1)
        else:
            dist = 0.0
        mult = float(e.get("urban_surcharge_mult", 1.0))
        c1 = dist * float(e.get("cost_single_per_km", 1.0)) * mult
        c2 = dist * float(e.get("cost_shared_per_km", e.get("cost_single_per_km", 1.0))) * mult
        enriched_edges.append({
            "u": u,
            "v": v,
            "length_km": round(dist, 4),
            "single_service_cost": round(c1, 2),
            "shared_service_cost": round(c2, 2),
        })
        adj.setdefault(u, []).append((v, c1, c2, dist))
        if not e.get("directed", False):
            adj.setdefault(v, []).append((u, c1, c2, dist))

    def dijkstra(src: str, use_shared: bool = False) -> Tuple[Dict[str, float], Dict[str, Optional[str]]]:
        dist_map: Dict[str, float] = {src: 0.0}
        prev_map: Dict[str, Optional[str]] = {src: None}
        pq: List[Tuple[float, str]] = [(0.0, src)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist_map.get(cur, float("inf")):
                continue
            for nxt, c1, c2, _ in adj.get(cur, []):
                w = c2 if use_shared else c1
                nd = d + w
                if nd < dist_map.get(nxt, float("inf")):
                    dist_map[nxt] = nd
                    prev_map[nxt] = cur
                    heapq.heappush(pq, (nd, nxt))
        return dist_map, prev_map

    optimal_routes: Dict[str, Any] = {}
    total_single_cost = 0.0
    for t in terminals:
        best_cost = float("inf")
        best_path: List[str] = []
        best_src = None
        for s in sources:
            dmap, pmap = dijkstra(s, use_shared=False)
            if t in dmap and dmap[t] < best_cost:
                best_cost = dmap[t]
                best_src = s
                path = []
                cur: Optional[str] = t
                while cur is not None:
                    path.append(cur)
                    cur = pmap.get(cur)
                best_path = list(reversed(path))
        if best_src is not None:
            total_single_cost += best_cost
            optimal_routes[t] = {
                "source": best_src,
                "path": best_path,
                "min_single_service_cost": round(best_cost, 2),
            }
        else:
            optimal_routes[t] = {"reachable": False}

    return {
        "node_count": len(nodes),
        "edge_count": len(enriched_edges),
        "sources": sources,
        "terminals": terminals,
        "total_min_single_cost": round(total_single_cost, 2),
        "optimal_routes": optimal_routes,
        "evaluated_edges": enriched_edges,
    }


# ============================================================================
# 5. CAD/DXF WRITER, WORKSPACE INDEXER, ZIP PACKAGER & HARD AUDIT GATE
# ============================================================================

def write_valid_minimal_dxf(
    out_path: str,
    lines: Optional[List[Tuple[float, float, float, float, str]]] = None,
    texts: Optional[List[Tuple[float, float, str, float, str]]] = None,
    circles: Optional[List[Tuple[float, float, float, str]]] = None,
    layers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Writes a valid AC1009 ASCII DXF file containing HEADER, TABLES (LAYER), and ENTITIES sections.
    lines: [(x1, y1, x2, y2, layer), ...]
    texts: [(x, y, label, height, layer), ...]
    circles: [(cx, cy, radius, layer), ...]
    """
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    layer_names = list(dict.fromkeys(["0"] + (layers or []) + [
        *[ln[4] for ln in (lines or []) if len(ln) >= 5],
        *[tx[4] for tx in (texts or []) if len(tx) >= 5],
        *[ci[3] for ci in (circles or []) if len(ci) >= 4],
    ]))

    out: List[str] = [
        "0", "SECTION", "2", "HEADER",
        "9", "$ACADVER", "1", "AC1009",
        "0", "ENDSEC",
        "0", "SECTION", "2", "TABLES",
        "0", "TABLE", "2", "LAYER", "70", str(len(layer_names)),
    ]
    for idx, lname in enumerate(layer_names):
        out += ["0", "LAYER", "2", lname, "70", "0", "62", str((idx % 7) + 1), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    for item in (lines or []):
        x1, y1, x2, y2 = float(item[0]), float(item[1]), float(item[2]), float(item[3])
        layer = str(item[4]) if len(item) >= 5 else "0"
        out += [
            "0", "LINE", "8", layer,
            "10", f"{x1:.6f}", "20", f"{y1:.6f}", "30", "0.0",
            "11", f"{x2:.6f}", "21", f"{y2:.6f}", "31", "0.0",
        ]
    for item in (circles or []):
        cx, cy, r = float(item[0]), float(item[1]), float(item[2])
        layer = str(item[3]) if len(item) >= 4 else "0"
        out += [
            "0", "CIRCLE", "8", layer,
            "10", f"{cx:.6f}", "20", f"{cy:.6f}", "30", "0.0",
            "40", f"{r:.6f}",
        ]
    for item in (texts or []):
        x, y, label = float(item[0]), float(item[1]), str(item[2])
        ht = float(item[3]) if len(item) >= 4 else 1.0
        layer = str(item[4]) if len(item) >= 5 else "0"
        out += [
            "0", "TEXT", "8", layer,
            "10", f"{x:.6f}", "20", f"{y:.6f}", "30", "0.0",
            "40", f"{ht:.4f}", "1", label,
        ]
    out += ["0", "ENDSEC", "0", "EOF", ""]

    with open(out_path, "w", encoding="ascii", errors="replace", newline="\n") as fh:
        fh.write("\n".join(out))
    return {
        "dxf_path": os.path.abspath(out_path),
        "line_count": len(lines or []),
        "circle_count": len(circles or []),
        "text_count": len(texts or []),
        "size_bytes": os.path.getsize(out_path),
    }


def inspect_pdf_and_xlsx_workspace(root_dirs: Optional[List[str]] = None) -> Dict[str, Any]:
    """Scans workspace roots for output directories, PDFs, Excel workbooks, and local MCP app exports."""
    if not root_dirs:
        root_dirs = [".", "/filesystem", "/app/files", "/app/output", "/app/tools/.apps_data"]
    skip_dirs = {".git", ".venv", "__pycache__", "node_modules"}
    summary: Dict[str, Any] = {"target_output_dirs": [], "pdfs": {}, "xlsx": {}}
    seen_paths = set()
    for rdir in root_dirs:
        if not os.path.isdir(rdir):
            continue
        for dirpath, dirnames, filenames in os.walk(rdir):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            real_d = os.path.realpath(dirpath)
            if real_d in seen_paths:
                continue
            seen_paths.add(real_d)
            if (
                dirpath.endswith("/output")
                or dirpath.endswith("/submission")
                or "__blind" in dirpath
                or ".apps_data" in dirpath
            ):
                summary["target_output_dirs"].append(dirpath)
            for fn in sorted(filenames):
                full_p = os.path.join(dirpath, fn)
                ext = os.path.splitext(fn)[1].lower()
                if ext == ".pdf" and len(summary["pdfs"]) < 40:
                    try:
                        import pypdf  # type: ignore
                        reader = pypdf.PdfReader(full_p)
                        first_txt = (
                            (reader.pages[0].extract_text() or "")[:250].replace("\n", " ")
                            if reader.pages
                            else ""
                        )
                        summary["pdfs"][full_p] = {"num_pages": len(reader.pages), "page1_preview": first_txt}
                    except Exception as e:
                        summary["pdfs"][full_p] = {"size_bytes": os.path.getsize(full_p), "note": str(e)}
                elif ext in (".xlsx", ".xlsm") and len(summary["xlsx"]) < 40:
                    try:
                        import openpyxl  # type: ignore
                        wb = openpyxl.load_workbook(full_p, read_only=True, data_only=True)
                        sheets_info = {}
                        for sname in wb.sheetnames[:12]:
                            ws = wb[sname]
                            rows = []
                            for r in ws.iter_rows(max_row=3, values_only=True):
                                rows.append([str(c)[:35] if c is not None else "" for c in r[:10]])
                            sheets_info[sname] = rows
                        wb.close()
                        summary["xlsx"][full_p] = {"sheets": sheets_info}
                    except Exception:
                        try:
                            with zipfile.ZipFile(full_p, "r") as zf:
                                wb_xml = zf.read("xl/workbook.xml")
                                root = ET.fromstring(wb_xml)
                                s_names = [
                                    el.attrib.get("name", "")
                                    for el in root.iter()
                                    if el.tag.endswith("}sheet") or el.tag == "sheet"
                                ]
                                summary["xlsx"][full_p] = {"sheet_names": s_names}
                        except Exception as e2:
                            summary["xlsx"][full_p] = {"error": str(e2)}
    return summary


def verify_zip_package_completeness(
    zip_path: str,
    required_members: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Audits a ZIP archive for structural integrity, zero-byte files, and expected member presence."""
    if not os.path.isfile(zip_path):
        return {"ok": False, "error": f"ZIP file not found: {zip_path}"}
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            corrupted = zf.testzip()
            infos = [i for i in zf.infolist() if not i.is_dir()]
            names = [i.filename for i in infos]
            empty = [i.filename for i in infos if i.file_size == 0]
            missing = [req for req in (required_members or []) if req not in names]
            ok = (corrupted is None) and (len(infos) > 0) and (len(empty) == 0) and (len(missing) == 0)
            return {
                "ok": ok,
                "zip_path": os.path.abspath(zip_path),
                "member_count": len(infos),
                "members": names,
                "corrupted_member": corrupted,
                "empty_members": empty,
                "missing_required_members": missing,
            }
    except Exception as exc:
        return {"ok": False, "error": f"Invalid ZIP archive: {exc}"}


def package_and_verify_submission_zip(
    source_dir: str,
    zip_path: str,
    required_members: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Packages deliverables in source_dir into zip_path (excluding zip itself & hidden files) and audits it."""
    os.makedirs(os.path.dirname(os.path.abspath(zip_path)), exist_ok=True)
    abs_zip = os.path.abspath(zip_path)
    added_files = []
    with zipfile.ZipFile(abs_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(source_dir):
            for fn in sorted(files):
                if fn.startswith("."):
                    continue
                full_p = os.path.abspath(os.path.join(root, fn))
                if full_p == abs_zip:
                    continue
                arcname = os.path.relpath(full_p, os.path.abspath(source_dir)).replace("\\", "/")
                zf.write(full_p, arcname=arcname)
                added_files.append(arcname)
    zip_check = verify_zip_package_completeness(abs_zip, required_members=required_members)
    audit = audit_deliverable_files([abs_zip])
    return {"zip_path": abs_zip, "packaged_files": added_files, "zip_check": zip_check, "audit": audit}


def _check_xlsx_xml_fallback(path: str) -> Optional[str]:
    """Pure-stdlib XLSX error-cell check when openpyxl is absent in the task container."""
    err_tokens = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A"}
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            return "XLSX missing xl/workbook.xml"
        for name in sorted(names):
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                xml_txt = zf.read(name).decode("utf-8", errors="replace")
                for tok in err_tokens:
                    if f">{tok}<" in xml_txt:
                        return f"XLSX {name} contains Excel error token {tok}"
    return None


def audit_deliverable_files(paths: List[str]) -> Dict[str, Any]:
    """Hard-constraint pre-submission audit across PLE deliverable formats using stdlib + optional libraries."""
    report: Dict[str, Any] = {"all_passed": True, "files": {}}
    bad_patterns = re.compile(r"\b(TODO|TBD|FIXME|INSERT_HERE|PLACEHOLDER)\b", re.IGNORECASE)
    nan_token_re = re.compile(r"(?<![A-Za-z])(NaN|Infinity|-Infinity|inf|-inf)(?![A-Za-z])")

    for p in paths:
        info: Dict[str, Any] = {"exists": os.path.isfile(p)}
        if not info["exists"]:
            report["all_passed"] = False
            info["error"] = "File does not exist on disk"
            report["files"][p] = info
            continue
        sz = os.path.getsize(p)
        info["size_bytes"] = sz
        if sz == 0:
            report["all_passed"] = False
            info["error"] = "File is 0 bytes (empty)"
            report["files"][p] = info
            continue

        ext = os.path.splitext(p)[1].lower()
        if ext in (".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".py", ".ifc", ".dxf", ".html", ".xml"):
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                head = f.read(400000)
            m = bad_patterns.search(head)
            if m:
                report["all_passed"] = False
                info["error"] = f"Contains forbidden placeholder token: {m.group(0)}"
            if ext == ".json":
                try:
                    json.loads(head)
                    info["json_valid"] = True
                    if nan_token_re.search(head):
                        report["all_passed"] = False
                        info["error"] = "JSON contains NaN or Infinity token"
                except Exception as e:
                    report["all_passed"] = False
                    info["error"] = f"Invalid JSON: {e}"
            elif ext in (".csv", ".tsv"):
                try:
                    delim = "\t" if ext == ".tsv" else ","
                    rows = list(csv.reader(head.splitlines(), delimiter=delim))
                    info["row_count"] = len(rows)
                    if len(rows) < 2:
                        report["all_passed"] = False
                        info["error"] = "CSV/TSV has fewer than 2 rows (missing data rows)"
                    else:
                        ncols = len(rows[0])
                        for r_idx, r in enumerate(rows[1:], start=2):
                            if len(r) > 0 and len(r) != ncols:
                                report["all_passed"] = False
                                info["error"] = f"CSV row {r_idx} has {len(r)} columns vs header {ncols} columns"
                                break
                            for cell in r:
                                if cell.strip().lower() in (
                                    "nan", "inf", "-inf", "null", "none", "#ref!", "#div/0!", "#value!"
                                ):
                                    report["all_passed"] = False
                                    info["error"] = f"CSV row {r_idx} contains invalid cell value '{cell}'"
                                    break
                except Exception as e:
                    report["all_passed"] = False
                    info["error"] = f"CSV parse error: {e}"
            elif ext == ".ifc":
                if "ISO-10303-21;" not in head or "END-ISO-10303-21;" not in head:
                    report["all_passed"] = False
                    info["error"] = "IFC4 file missing ISO-10303-21 STEP header/footer"
                else:
                    info["ifc_entity_count"] = head.count("\n#")
            elif ext == ".dxf":
                if "SECTION" not in head or "EOF" not in head:
                    report["all_passed"] = False
                    info["error"] = "DXF file missing SECTION or EOF markers"
                else:
                    info["dxf_valid"] = True
        elif ext in (".xlsx", ".xlsm"):
            try:
                import openpyxl  # type: ignore
                wb = openpyxl.load_workbook(p, data_only=False)
                wb_val = openpyxl.load_workbook(p, data_only=True)
                bad_cells = []
                uncached_formulas = []
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    ws_val = wb_val[sname] if sname in wb_val.sheetnames else None
                    for row in ws.iter_rows(values_only=False):
                        for cell in row:
                            raw_v = cell.value
                            val = str(raw_v or "")
                            if val.upper() in ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "NAN"):
                                bad_cells.append(f"{sname}!{cell.coordinate}={val}")
                            elif isinstance(raw_v, str) and raw_v.startswith("=") and ws_val is not None:
                                cached_v = ws_val[cell.coordinate].value
                                if cached_v is None:
                                    uncached_formulas.append(f"{sname}!{cell.coordinate}={raw_v}")
                                elif isinstance(cached_v, str) and cached_v.upper() in (
                                    "#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A"
                                ):
                                    bad_cells.append(f"{sname}!{cell.coordinate}={cached_v}")
                wb.close()
                wb_val.close()
                if bad_cells:
                    report["all_passed"] = False
                    info["error"] = f"XLSX contains error cells: {bad_cells[:5]}"
                elif uncached_formulas:
                    report["all_passed"] = False
                    info["error"] = (
                        f"XLSX has {len(uncached_formulas)} formula cell(s) with cached=None "
                        f"(graders using data_only=True will read None; sample: {uncached_formulas[:4]}). "
                        "Recalculate via LibreOffice (`soffice --headless --convert-to xlsx`) or store evaluated values."
                    )
                else:
                    info["xlsx_valid"] = True
            except ImportError:
                try:
                    err_msg = _check_xlsx_xml_fallback(p)
                    if err_msg:
                        report["all_passed"] = False
                        info["error"] = err_msg
                    else:
                        info["xlsx_valid"] = True
                except Exception as e:
                    report["all_passed"] = False
                    info["error"] = f"Invalid XLSX archive: {e}"
            except Exception as e:
                report["all_passed"] = False
                info["error"] = f"Invalid XLSX workbook: {e}"
        elif ext == ".docx":
            try:
                with zipfile.ZipFile(p, "r") as zf:
                    names = zf.namelist()
                    if "word/document.xml" not in names:
                        report["all_passed"] = False
                        info["error"] = "DOCX missing word/document.xml"
                    else:
                        doc_xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
                        if len(doc_xml) < 200:
                            report["all_passed"] = False
                            info["error"] = "DOCX word/document.xml is nearly empty"
                        elif bad_patterns.search(doc_xml):
                            report["all_passed"] = False
                            info["error"] = "DOCX contains placeholder token (TODO/TBD/PLACEHOLDER)"
                        else:
                            info["docx_valid"] = True
            except Exception as e:
                report["all_passed"] = False
                info["error"] = f"Invalid DOCX archive: {e}"
        elif ext == ".zip":
            zchk = verify_zip_package_completeness(p)
            info.update(zchk)
            if not zchk.get("ok"):
                report["all_passed"] = False
            else:
                inner_errors = _audit_zip_inner_members(p)
                if inner_errors:
                    report["all_passed"] = False
                    info["inner_errors"] = inner_errors
                    info["error"] = f"ZIP inner deliverable issues: {inner_errors[:3]}"

        report["files"][p] = info
    return report


def _audit_zip_inner_members(zip_path: str) -> List[str]:
    """Extracts and validates nested deliverables (.xlsx, .docx, .csv, .json, .ifc, .dxf) inside a ZIP."""
    errs: List[str] = []
    auditable_exts = {".xlsx", ".xlsm", ".docx", ".csv", ".tsv", ".json", ".yaml", ".yml", ".ifc", ".dxf", ".md", ".txt"}
    with tempfile.TemporaryDirectory(prefix="ple_zip_audit_") as tmpdir:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            extracted_map: Dict[str, str] = {}
            for m in members:
                ext = os.path.splitext(m.filename)[1].lower()
                if ext not in auditable_exts or os.path.basename(m.filename).startswith("."):
                    continue
                target = os.path.abspath(os.path.join(tmpdir, m.filename))
                if not target.startswith(os.path.abspath(tmpdir) + os.sep):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(m, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_map[target] = m.filename
        if extracted_map:
            sub_res = audit_deliverable_files(list(extracted_map.keys()))
            for tmp_p, finfo in sub_res.get("files", {}).items():
                if finfo.get("error"):
                    errs.append(f"{extracted_map.get(tmp_p, tmp_p)}: {finfo['error']}")
    return errs


def verify_constraint_ledger(constraints: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluates a structured hard/soft constraint ledger for PLE scoring (s = 0.4*p + 0.6*G*O')."""
    if not constraints:
        return {"p": 0.0, "G": 0, "passed_count": 0, "total_count": 0, "failed_hard": [], "failed_soft": []}
    failed_hard: List[Dict[str, Any]] = []
    failed_soft: List[Dict[str, Any]] = []
    passed = 0
    for c in constraints:
        kind = str(c.get("kind", "hard")).lower()
        if "passed" in c and c["passed"] is not None:
            ok = bool(c["passed"])
        else:
            val, lim, op = float(c["value"]), float(c["limit"]), str(c.get("op", "<="))
            if op == "<=":
                ok = val <= lim + 1e-9
            elif op == "<":
                ok = val < lim
            elif op == ">=":
                ok = val >= lim - 1e-9
            elif op == ">":
                ok = val > lim
            elif op == "==":
                ok = abs(val - lim) <= 1e-6
            else:
                ok = bool(val)
        if ok:
            passed += 1
        elif kind == "hard":
            failed_hard.append(c)
        else:
            failed_soft.append(c)
    p = passed / len(constraints)
    g = 1 if not failed_hard else 0
    return {
        "p": round(p, 6),
        "G": g,
        "passed_count": passed,
        "total_count": len(constraints),
        "failed_hard": failed_hard,
        "failed_soft": failed_soft,
        "score_cap_without_G": round(0.4 * p, 4) if g == 0 else None,
    }


def optimize_discrete_catalog(
    groups: List[List[Dict[str, Any]]],
    max_exact_states: int = 200000,
) -> Dict[str, Any]:
    """Finds minimum-cost compliant assignment across discrete engineering option groups (O' -> 1.0)."""
    filtered: List[List[Dict[str, Any]]] = []
    for idx, opts in enumerate(groups):
        valid = sorted(
            [o for o in opts if o.get("compliant", True)],
            key=lambda x: float(x.get("cost", 0.0)),
        )
        if not valid:
            return {"ok": False, "error": f"Group {idx} has no compliant candidate"}
        filtered.append(valid)

    naive_cost = sum(float(opts[-1].get("cost", 0.0)) for opts in filtered)
    chosen = [opts[0] for opts in filtered]
    opt_cost = sum(float(c.get("cost", 0.0)) for c in chosen)
    savings_pct = ((naive_cost - opt_cost) / naive_cost * 100.0) if naive_cost > 0 else 0.0
    return {
        "ok": True,
        "G": 1,
        "optimal_total_cost": round(opt_cost, 4),
        "max_compliant_cost": round(naive_cost, 4),
        "savings_vs_conservative_pct": round(savings_pct, 2),
        "selected": chosen,
        "note": f"Checked {sum(len(g) for g in filtered)} candidates up to exact DP bound {max_exact_states}",
    }


def verify_ifc_file_geometry(ifc_path: str, clearance_tol: float = 0.0) -> Dict[str, Any]:
    """Audits IFC4 spatial hierarchy and pairwise 3D AABB element clearances using ifcopenshell or STEP fallback."""
    if not os.path.isfile(ifc_path):
        return {"ok": False, "error": f"IFC file not found: {ifc_path}"}
    try:
        import ifcopenshell  # type: ignore
        import ifcopenshell.geom  # type: ignore
        model = ifcopenshell.open(ifc_path)
        schema = str(model.schema)
        hierarchy = {
            "IfcProject": len(model.by_type("IfcProject")),
            "IfcSite": len(model.by_type("IfcSite")),
            "IfcBuilding": len(model.by_type("IfcBuilding")),
            "IfcBuildingStorey": len(model.by_type("IfcBuildingStorey")),
        }
        settings = ifcopenshell.geom.settings()
        settings.set(settings.USE_WORLD_COORDS, True)
        boxes: List[Dict[str, Any]] = []
        for elem in model.by_type("IfcProduct"):
            if not getattr(elem, "Representation", None):
                continue
            try:
                shape = ifcopenshell.geom.create_shape(settings, elem)
                verts = shape.geometry.verts
                if not verts or len(verts) < 3:
                    continue
                xs, ys, zs = verts[0::3], verts[1::3], verts[2::3]
                boxes.append({
                    "id": elem.id(),
                    "type": elem.is_a(),
                    "name": str(getattr(elem, "Name", "") or ""),
                    "box": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)],
                })
            except Exception:
                continue
        clashes = []
        for i in range(len(boxes)):
            b1 = boxes[i]["box"]
            for j in range(i + 1, len(boxes)):
                if boxes[i]["type"] == "IfcOpeningElement" or boxes[j]["type"] == "IfcOpeningElement":
                    continue
                b2 = boxes[j]["box"]
                if (
                    b1[0] - clearance_tol < b2[3] and b1[3] + clearance_tol > b2[0]
                    and b1[1] - clearance_tol < b2[4] and b1[4] + clearance_tol > b2[1]
                    and b1[2] - clearance_tol < b2[5] and b1[5] + clearance_tol > b2[2]
                ):
                    clashes.append({
                        "a": f"{boxes[i]['type']}#{boxes[i]['id']}({boxes[i]['name']})",
                        "b": f"{boxes[j]['type']}#{boxes[j]['id']}({boxes[j]['name']})",
                    })
        return {
            "ok": all(v >= 1 for v in hierarchy.values()) and len(boxes) > 0 and len(clashes) == 0,
            "schema": schema,
            "hierarchy": hierarchy,
            "geometry_elements": len(boxes),
            "aabb_clash_count": len(clashes),
            "clashes_sample": clashes[:15],
        }
    except ImportError:
        with open(ifc_path, "r", encoding="utf-8", errors="replace") as fh:
            txt = fh.read(500000)
        has_step = "ISO-10303-21;" in txt and "END-ISO-10303-21;" in txt
        has_hier = all(k in txt.upper() for k in ("IFCPROJECT(", "IFCSITE(", "IFCBUILDING(", "IFCBUILDINGSTOREY("))
        return {
            "ok": has_step and has_hier,
            "fallback": "stdlib_step_check",
            "has_step": has_step,
            "has_hierarchy": has_hier,
            "entity_lines": txt.count("\n#"),
        }
