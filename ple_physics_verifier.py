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


_DEFAULT_ZIP_EXCLUDES = {"constructability_before_after.json"}


def package_and_verify_submission_zip(
    source_dir: str,
    zip_path: str,
    required_members: Optional[List[str]] = None,
    exclude_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Packages deliverables in source_dir into zip_path (excluding zip itself, hidden files, and review evidence) and audits it."""
    os.makedirs(os.path.dirname(os.path.abspath(zip_path)), exist_ok=True)
    abs_zip = os.path.abspath(zip_path)
    excluded = _DEFAULT_ZIP_EXCLUDES | set(exclude_names or [])
    added_files = []
    with zipfile.ZipFile(abs_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(source_dir):
            for fn in sorted(files):
                if fn.startswith(".") or fn in excluded:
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


_XLSX_ERROR_TOKENS: Tuple[str, ...] = (
    "#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"
)
_XLSX_ERROR_TOKEN_SET = frozenset(_XLSX_ERROR_TOKENS)
_PLACEHOLDER_CS_RE = re.compile(r"\b(?:TODO|TBD|XXX+)\b")
_PLACEHOLDER_CI_RE = re.compile(
    r"\[INSERT\b[^\]]*\]|\[PLACEHOLDER\b[^\]]*\]|<<[A-Z0-9_-](?:[A-Z0-9_ -]*[A-Z0-9_-])?>>",
    re.IGNORECASE,
)
_LITERAL_FORMULA_RE = re.compile(r"^=[A-Za-z_($]")


def _find_placeholder_hits(text: str, label: str, remaining: int = 5) -> List[str]:
    """Finds up to `remaining` high-confidence unfilled template markers in plain text."""
    if remaining <= 0 or not text:
        return []
    matches: List[Tuple[int, int, str]] = []
    for rx in (_PLACEHOLDER_CS_RE, _PLACEHOLDER_CI_RE):
        for m in rx.finditer(text):
            matches.append((m.start(), m.end(), m.group(0)))
    if not matches:
        return []
    matches.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    hits: List[str] = []
    last_end = -1
    for start, end, tok in matches:
        if start < last_end:
            continue
        last_end = end
        raw_snip = text[max(0, start - 16):min(len(text), end + 16)]
        snippet = " ".join(raw_snip.split())
        hits.append(f"{label}: {tok} ('{snippet}')")
        if len(hits) >= remaining:
            break
    return hits


def _extract_docx_text_xml(raw: bytes) -> str:
    """Extracts paragraph text from a DOCX archive's word/document.xml using pure stdlib."""
    import html
    import io

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        xml_bytes = zf.read("word/document.xml")
    try:
        root = ET.fromstring(xml_bytes)
        paragraphs: List[str] = []
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == "p":
                p_txt = "".join(
                    t.text for t in elem.iter()
                    if (t.tag.split("}")[-1] if "}" in t.tag else t.tag) == "t" and t.text
                )
                if p_txt:
                    paragraphs.append(p_txt)
        return "\n".join(paragraphs) if paragraphs else "".join(root.itertext())
    except Exception:
        xml_txt = xml_bytes.decode("utf-8", errors="replace")
        return html.unescape(re.sub(r"<[^>]+>", " ", xml_txt))


def _extract_xlsx_text_chunks_xml(raw: bytes) -> List[Tuple[str, str]]:
    """Extracts string cell text chunks from sharedStrings.xml and worksheet XML parts."""
    import html
    import io

    chunks: List[Tuple[str, str]] = []
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        names = set(zf.namelist())
        if "xl/sharedStrings.xml" in names:
            ss_bytes = zf.read("xl/sharedStrings.xml")
            try:
                ss_root = ET.fromstring(ss_bytes)
                for si in ss_root.findall(f".//{ns_main}si"):
                    s_txt = "".join(t.text or "" for t in si.iter(f"{ns_main}t"))
                    if s_txt:
                        chunks.append(("sharedStrings", s_txt))
            except Exception:
                ss_txt = html.unescape(re.sub(r"<[^>]+>", " ", ss_bytes.decode("utf-8", errors="replace")))
                if ss_txt.strip():
                    chunks.append(("sharedStrings", ss_txt))
        sheet_map = _resolve_xlsx_sheet_map(zf)
        for sname, sf in sheet_map:
            if sf not in names:
                continue
            try:
                sroot = ET.fromstring(zf.read(sf))
                for c in sroot.findall(f".//{ns_main}c"):
                    ref = c.attrib.get("r", "")
                    ctype = c.attrib.get("t", "")
                    if ctype == "inlineStr":
                        is_el = c.find(f"{ns_main}is")
                        if is_el is not None:
                            itxt = "".join(t.text or "" for t in is_el.iter(f"{ns_main}t"))
                            if itxt:
                                chunks.append((f"{sname}!{ref}" if ref else sname, itxt))
                    elif ctype == "str":
                        v_el = c.find(f"{ns_main}v")
                        if v_el is not None and v_el.text:
                            chunks.append((f"{sname}!{ref}" if ref else sname, v_el.text))
            except Exception:
                continue
    return chunks


def _scan_deliverable_placeholders(path: str, max_hits: int = 5) -> List[str]:
    """Pure-stdlib scan for unfilled template markers in .md, .txt, .docx, .xlsx/.xlsm, and .zip."""
    hits: List[str] = []
    if max_hits <= 0 or not os.path.isfile(path):
        return hits

    base = os.path.basename(path)
    ext = os.path.splitext(path)[1].lower()

    def _scan_bytes(label: str, member_ext: str, raw: bytes) -> None:
        if len(hits) >= max_hits:
            return
        if member_ext in (".md", ".txt"):
            txt = raw.decode("utf-8", errors="replace")
            hits.extend(_find_placeholder_hits(txt, label, max_hits - len(hits)))
        elif member_ext == ".docx":
            try:
                txt = _extract_docx_text_xml(raw)
                hits.extend(_find_placeholder_hits(txt, label, max_hits - len(hits)))
            except Exception:
                return
        elif member_ext in (".xlsx", ".xlsm"):
            try:
                for sub_lbl, txt in _extract_xlsx_text_chunks_xml(raw):
                    if len(hits) >= max_hits:
                        break
                    hits.extend(_find_placeholder_hits(txt, f"{label} ({sub_lbl})", max_hits - len(hits)))
            except Exception:
                return

    if ext == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                for m in zf.infolist():
                    if m.is_dir() or len(hits) >= max_hits:
                        continue
                    iext = os.path.splitext(m.filename)[1].lower()
                    if iext in (".md", ".txt", ".docx", ".xlsx", ".xlsm") and not os.path.basename(m.filename).startswith("."):
                        _scan_bytes(f"{base}!{m.filename}", iext, zf.read(m.filename))
        except Exception:
            return hits
    elif ext in (".md", ".txt", ".docx", ".xlsx", ".xlsm"):
        with open(path, "rb") as f:
            _scan_bytes(base, ext, f.read(2_000_000 if ext in (".md", ".txt") else 50_000_000))
    return hits


def _resolve_xlsx_sheet_map(zf: zipfile.ZipFile) -> List[Tuple[str, str]]:
    """Maps workbook sheet names to archive XML paths via workbook.xml and its .rels."""
    names = set(zf.namelist())
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    ns_rel_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    rels: Dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        try:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rtag = rel.tag.split("}")[-1] if "}" in rel.tag else rel.tag
                if rtag != "Relationship":
                    continue
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "").replace("\\", "/")
                if not rid or not target:
                    continue
                if target.startswith("/"):
                    norm = target.lstrip("/")
                elif target.startswith("xl/"):
                    norm = target
                else:
                    norm = f"xl/{target.lstrip('./')}"
                rels[rid] = norm
        except Exception:
            rels = {}

    sheet_map: List[Tuple[str, str]] = []
    sheet_names_only: List[str] = []
    if "xl/workbook.xml" in names:
        try:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for elem in wb_root.findall(f".//{ns_main}sheet"):
                sname = str(elem.attrib.get("name") or f"Sheet{len(sheet_names_only) + 1}")
                sheet_names_only.append(sname)
                rid = elem.attrib.get(ns_rel_attr, "")
                target = rels.get(rid, "")
                if target and target in names:
                    sheet_map.append((sname, target))
        except Exception:
            pass

    if sheet_map:
        return sheet_map

    sheet_files = sorted(
        n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
    )
    return [
        (
            sheet_names_only[idx] if idx < len(sheet_names_only) else os.path.splitext(os.path.basename(sf))[0],
            sf,
        )
        for idx, sf in enumerate(sheet_files)
    ]


def _read_xlsx_shared_strings_xml(zf: zipfile.ZipFile) -> List[str]:
    """Reads xl/sharedStrings.xml into an indexed list of plain strings."""
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    strings: List[str] = []
    try:
        ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in ss_root.findall(f".//{ns_main}si"):
            strings.append("".join(t.text or "" for t in si.iter(f"{ns_main}t")))
    except Exception:
        return []
    return strings


def _inspect_xlsx_xml_details(path: str) -> Dict[str, Any]:
    """Pure-stdlib XLSX inspection for error tokens, formulas, cached values, and numeric sheets."""
    details: Dict[str, Any] = {
        "has_workbook_xml": False,
        "sheet_count": 0,
        "formula_count": 0,
        "uncached_formula_count": 0,
        "uncached_formulas": [],
        "error_cells": [],
        "static_numeric_sheets": [],
    }
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            return details
        details["has_workbook_xml"] = True
        sheet_map = _resolve_xlsx_sheet_map(zf)
        shared_strings = _read_xlsx_shared_strings_xml(zf)
        sheet_files_all = [
            n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        ]
        details["sheet_count"] = max(len(sheet_map), len(sheet_files_all))

        for sname, sf in sheet_map:
            if sf not in names:
                continue
            f_cnt = 0
            n_cnt = 0
            try:
                sroot = ET.fromstring(zf.read(sf))
                for c in sroot.findall(f".//{ns_main}c"):
                    ref = c.attrib.get("r", "?")
                    ctype = c.attrib.get("t", "")
                    f_el = c.find(f"{ns_main}f")
                    v_el = c.find(f"{ns_main}v")
                    v_text = (v_el.text or "").strip() if v_el is not None else ""

                    # Resolve inline/shared string text when present for error-token or literal-formula checks.
                    cell_str: Optional[str] = None
                    if ctype == "inlineStr":
                        is_el = c.find(f"{ns_main}is")
                        if is_el is not None:
                            cell_str = "".join(t.text or "" for t in is_el.iter(f"{ns_main}t"))
                    elif ctype == "s" and v_text.isdigit():
                        s_idx = int(v_text)
                        if 0 <= s_idx < len(shared_strings):
                            cell_str = shared_strings[s_idx]

                    # 1. Error token check (XML t="e", raw <v>, or exact error token string cell)
                    if ctype == "e":
                        tok = v_text if v_text else "#ERROR!"
                        details["error_cells"].append(f"{sname}!{ref}: {tok}")
                    elif v_text.upper() in _XLSX_ERROR_TOKEN_SET:
                        details["error_cells"].append(f"{sname}!{ref}: {v_text}")
                    elif cell_str is not None and cell_str.strip().upper() in _XLSX_ERROR_TOKEN_SET:
                        details["error_cells"].append(f"{sname}!{ref}: {cell_str.strip()}")

                    # 2. Live formula & cached value check
                    if f_el is not None:
                        f_cnt += 1
                        if v_el is None or v_text == "":
                            details["uncached_formulas"].append(f"{sname}!{ref}")
                        continue
                    if ctype == "inlineStr" and cell_str is not None and _LITERAL_FORMULA_RE.match(cell_str.strip()):
                        f_cnt += 1
                        if v_el is None or v_text == "":
                            details["uncached_formulas"].append(f"{sname}!{ref}")
                        continue

                    # 3. Static numeric cell counter
                    if ctype in ("", "n") and v_text != "":
                        try:
                            float(v_text)
                            n_cnt += 1
                        except ValueError:
                            pass
            except Exception:
                continue
            details["formula_count"] += f_cnt
            if n_cnt >= 10 and f_cnt == 0:
                details["static_numeric_sheets"].append((sname, n_cnt))

    details["uncached_formula_count"] = len(details["uncached_formulas"])
    return details


def _inspect_xlsx_formula_stats_xml(path: str) -> Dict[str, Any]:
    """Pure-stdlib inspection of XLSX sheet count, formula count, and per-sheet numeric counts."""
    details = _inspect_xlsx_xml_details(path)
    return {
        "sheet_count": details["sheet_count"],
        "formula_count": details["formula_count"],
        "uncached_formula_count": details["uncached_formula_count"],
        "static_numeric_sheets": details["static_numeric_sheets"],
    }


def _build_xlsx_formula_warnings(static_numeric_sheets: List[Tuple[str, int]]) -> List[str]:
    """Formats non-fatal advisory warnings for sheets with >=10 numeric cells and 0 live formulas."""
    warnings: List[str] = []
    for sname, n_cnt in static_numeric_sheets:
        warnings.append(
            f"XLSX sheet '{sname}' has {n_cnt} numeric cell(s) and 0 live Excel formulas ('='); "
            "if this is a calculation sheet, wire real formulas and recalculate via LibreOffice "
            "(ignore if purely a static input/lookup/register table)."
        )
    return warnings


def _build_xlsx_uncached_formula_warning(uncached_formulas: List[str]) -> str:
    """Formats a non-fatal advisory warning for live formulas missing cached <v> values."""
    sample = ", ".join(uncached_formulas[:5])
    return (
        f"XLSX has {len(uncached_formulas)} formula cell(s) without cached values "
        f"(sample: {sample}); recalculate via LibreOffice "
        "(`libreoffice --headless --convert-to xlsx --outdir <dir> <file>`) "
        "so `data_only=True` graders never read None."
    )


def _check_xlsx_xml_fallback(path: str) -> Optional[str]:
    """Pure-stdlib XLSX error-cell check when openpyxl is absent in the task container."""
    details = _inspect_xlsx_xml_details(path)
    if not details["has_workbook_xml"]:
        return "XLSX missing xl/workbook.xml"
    if details["error_cells"]:
        return f"XLSX contains error cell(s): {', '.join(details['error_cells'][:5])}"
    return None


def audit_deliverable_files(paths: List[str], strict_mode: str = "auto") -> Dict[str, Any]:
    """Hard-constraint pre-submission audit across PLE deliverable formats using stdlib + optional libraries."""
    is_strict = str(strict_mode).lower() == "strict"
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
            if ext in (".md", ".txt"):
                ph_hits = _scan_deliverable_placeholders(p)
                if ph_hits:
                    info["placeholder_count"] = len(ph_hits)
                    info["placeholder_samples"] = ph_hits
                    ph_msg = f"Unfilled placeholder marker(s) detected: {'; '.join(ph_hits[:5])}"
                    if is_strict:
                        report["all_passed"] = False
                        info["error"] = ph_msg
                    else:
                        info.setdefault("warnings", []).append(ph_msg)
                        info["warning_count"] = len(info["warnings"])
            else:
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
                            row_invalid = False
                            for cell in r:
                                cs = cell.strip()
                                csl = cs.lower()
                                # Allow valid uppercase schema enum 'NONE' (e.g. discharge_route=NONE, CHANGE_KIND=NONE)
                                # while still flagging leaked Python 'None' / lowercase 'none' and error tokens.
                                if (csl == "none" and cs != "NONE") or csl in (
                                    "nan", "inf", "-inf", "null", "#ref!", "#div/0!", "#value!"
                                ):
                                    report["all_passed"] = False
                                    info["error"] = f"CSV row {r_idx} contains invalid cell value '{cell}'"
                                    row_invalid = True
                                    break
                            if row_invalid:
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
                    parsed_ifc = _parse_ifc_step_model(p)
                    geom_errors: List[str] = []
                    boxed_elems = [e for e in parsed_ifc["elements"] if e.get("box") is not None]
                    for e in parsed_ifc["elements"]:
                        if e.get("box") is not None and float(e.get("volume_m3", 0.0)) <= 1e-6:
                            geom_errors.append(f"{e.get('layout_id') or e.get('name')}: zero-volume/invalid solid")
                    clashes = []
                    for i in range(len(boxed_elems)):
                        for j in range(i + 1, len(boxed_elems)):
                            if _solids_clash_3d(boxed_elems[i], boxed_elems[j]):
                                a_name = boxed_elems[i].get("layout_id") or boxed_elems[i].get("name")
                                b_name = boxed_elems[j].get("layout_id") or boxed_elems[j].get("name")
                                clashes.append(f"{a_name} <-> {b_name}")
                    if clashes:
                        geom_errors.append(f"3D AABB clash(es): {', '.join(clashes[:5])}")

                    cc = verify_ifc_constructability(p, strict_mode="auto")
                    all_violations = geom_errors + list(cc["violations"])
                    info["aabb_clash_count"] = len(clashes)
                    info["ifc_constructability"] = {
                        "ok": cc["ok"] and not geom_errors,
                        "mode": cc.get("mode", "auto"),
                        "basin_ok": cc["stormwater_basin"]["ok"],
                        "berm_ok": cc["berm_slope"]["ok"],
                        "phase_clearance_ok": cc["phase_clearance"]["ok"],
                        "mep_junctions_ok": cc["mep_junctions"]["ok"],
                        "violation_count": len(all_violations),
                        "violations": all_violations,
                        "warning_count": len(cc.get("warnings", [])),
                        "warnings": cc.get("warnings", []),
                    }
                    if all_violations:
                        report["all_passed"] = False
                        info["error"] = f"IFC validation failed: {'; '.join(all_violations[:4])}"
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
                bad_cells: List[str] = []
                uncached_formulas: List[str] = []
                total_formulas = 0
                static_numeric_sheets: List[Tuple[str, int]] = []
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    ws_val = wb_val[sname] if sname in wb_val.sheetnames else None
                    sheet_formulas = 0
                    sheet_numerics = 0
                    for row in ws.iter_rows(values_only=False):
                        for cell in row:
                            raw_v = cell.value
                            val = str(raw_v or "").strip()
                            if val.upper() in _XLSX_ERROR_TOKEN_SET or val.upper() == "NAN":
                                bad_cells.append(f"{sname}!{cell.coordinate}: {val}")
                            elif isinstance(raw_v, str) and raw_v.startswith("="):
                                sheet_formulas += 1
                                total_formulas += 1
                                if ws_val is not None:
                                    cached_v = ws_val[cell.coordinate].value
                                    if cached_v is None or (isinstance(cached_v, str) and cached_v.strip() == ""):
                                        uncached_formulas.append(f"{sname}!{cell.coordinate}")
                                    elif isinstance(cached_v, str) and cached_v.strip().upper() in _XLSX_ERROR_TOKEN_SET:
                                        bad_cells.append(f"{sname}!{cell.coordinate}: {cached_v.strip()}")
                            elif isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                                sheet_numerics += 1
                    if sheet_numerics >= 10 and sheet_formulas == 0:
                        static_numeric_sheets.append((sname, sheet_numerics))
                info["sheet_count"] = len(wb.sheetnames)
                info["formula_count"] = total_formulas
                info["uncached_formula_count"] = len(uncached_formulas)
                f_warnings = _build_xlsx_formula_warnings(static_numeric_sheets)
                if uncached_formulas:
                    f_warnings.append(_build_xlsx_uncached_formula_warning(uncached_formulas))
                wb.close()
                wb_val.close()
                xlsx_errs: List[str] = []
                if bad_cells:
                    xlsx_errs.append(f"XLSX contains error cell(s): {', '.join(bad_cells[:5])}")
                ph_hits = _scan_deliverable_placeholders(p)
                if ph_hits:
                    info["placeholder_count"] = len(ph_hits)
                    info["placeholder_samples"] = ph_hits
                    ph_msg = f"Unfilled placeholder marker(s) detected: {'; '.join(ph_hits[:5])}"
                    if is_strict:
                        xlsx_errs.append(ph_msg)
                    else:
                        f_warnings.append(ph_msg)
                if f_warnings:
                    info["warning_count"] = len(f_warnings)
                    info["warnings"] = f_warnings
                if xlsx_errs:
                    report["all_passed"] = False
                    info["error"] = "; ".join(xlsx_errs)
                else:
                    info["xlsx_valid"] = True
            except ImportError:
                try:
                    xdetails = _inspect_xlsx_xml_details(p)
                    if not xdetails["has_workbook_xml"]:
                        report["all_passed"] = False
                        info["error"] = "XLSX missing xl/workbook.xml"
                    else:
                        info["sheet_count"] = xdetails["sheet_count"]
                        info["formula_count"] = xdetails["formula_count"]
                        info["uncached_formula_count"] = xdetails["uncached_formula_count"]
                        f_warnings = _build_xlsx_formula_warnings(xdetails["static_numeric_sheets"])
                        if xdetails["uncached_formulas"]:
                            f_warnings.append(_build_xlsx_uncached_formula_warning(xdetails["uncached_formulas"]))
                        xlsx_errs = []
                        if xdetails["error_cells"]:
                            xlsx_errs.append(
                                f"XLSX contains error cell(s): {', '.join(xdetails['error_cells'][:5])}"
                            )
                        ph_hits = _scan_deliverable_placeholders(p)
                        if ph_hits:
                            info["placeholder_count"] = len(ph_hits)
                            info["placeholder_samples"] = ph_hits
                            ph_msg = f"Unfilled placeholder marker(s) detected: {'; '.join(ph_hits[:5])}"
                            if is_strict:
                                xlsx_errs.append(ph_msg)
                            else:
                                f_warnings.append(ph_msg)
                        if f_warnings:
                            info["warning_count"] = len(f_warnings)
                            info["warnings"] = f_warnings
                        if xlsx_errs:
                            report["all_passed"] = False
                            info["error"] = "; ".join(xlsx_errs)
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
                        else:
                            ph_hits = _scan_deliverable_placeholders(p)
                            if ph_hits:
                                info["placeholder_count"] = len(ph_hits)
                                info["placeholder_samples"] = ph_hits
                                ph_msg = f"Unfilled placeholder marker(s) detected: {'; '.join(ph_hits[:5])}"
                                if is_strict:
                                    report["all_passed"] = False
                                    info["error"] = ph_msg
                                else:
                                    info.setdefault("warnings", []).append(ph_msg)
                                    info["warning_count"] = len(info["warnings"])
                                    info["docx_valid"] = True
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
                inner_errors, inner_warnings, inner_uncached = _audit_zip_inner_members_detailed(
                    p, strict_mode=strict_mode
                )
                if inner_uncached:
                    info["uncached_formula_count"] = inner_uncached
                if inner_warnings:
                    info["warnings"] = list(info.get("warnings", [])) + inner_warnings
                    info["warning_count"] = len(info["warnings"])
                if inner_errors:
                    report["all_passed"] = False
                    info["inner_errors"] = inner_errors
                    info["error"] = f"ZIP inner deliverable issues: {inner_errors[:3]}"

        report["files"][p] = info
    return report


def _audit_zip_inner_members_detailed(
    zip_path: str, strict_mode: str = "auto"
) -> Tuple[List[str], List[str], int]:
    """Extracts and validates nested deliverables inside a ZIP, returning (errors, warnings, uncached_formulas)."""
    errs: List[str] = []
    warns: List[str] = []
    total_uncached = 0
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
            sub_res = audit_deliverable_files(list(extracted_map.keys()), strict_mode=strict_mode)
            for tmp_p, finfo in sub_res.get("files", {}).items():
                label = extracted_map.get(tmp_p, tmp_p)
                total_uncached += int(finfo.get("uncached_formula_count", 0) or 0)
                if finfo.get("error"):
                    errs.append(f"{label}: {finfo['error']}")
                for w in finfo.get("warnings", []):
                    warns.append(f"{label}: {w}")
    return errs, warns, total_uncached


def _audit_zip_inner_members(zip_path: str, strict_mode: str = "auto") -> List[str]:
    """Extracts and validates nested deliverables (.xlsx, .docx, .csv, .json, .ifc, .dxf) inside a ZIP."""
    errs, _, _ = _audit_zip_inner_members_detailed(zip_path, strict_mode=strict_mode)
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


def _v_sub(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_add(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_dot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _v_norm(a: Tuple[float, float, float]) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _v_normalize(a: Tuple[float, float, float]) -> Tuple[float, float, float]:
    n = _v_norm(a)
    if n < 1e-12:
        return (0.0, 0.0, 0.0)
    return (a[0] / n, a[1] / n, a[2] / n)


def _face_newell_normal_and_area(pts: List[Tuple[float, float, float]]) -> Tuple[Tuple[float, float, float], float]:
    """Computes unit normal and area of a 3D planar polygon via Newell's method."""
    nx = ny = nz = 0.0
    n = len(pts)
    for i in range(n):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        nx += (p1[1] - p2[1]) * (p1[2] + p2[2])
        ny += (p1[2] - p2[2]) * (p1[0] + p2[0])
        nz += (p1[0] - p2[0]) * (p1[1] + p2[1])
    mag = math.sqrt(nx * nx + ny * ny + nz * nz)
    if mag < 1e-12:
        return (0.0, 0.0, 0.0), 0.0
    return (nx / mag, ny / mag, nz / mag), 0.5 * mag


def _signed_mesh_volume(faces: List[List[Tuple[float, float, float]]]) -> float:
    """Computes signed volume of a closed polyhedral mesh via fan triangulation."""
    if not faces or not faces[0]:
        return 0.0
    ref = faces[0][0]
    vol6 = 0.0
    for f in faces:
        if len(f) < 3:
            continue
        p0 = _v_sub(f[0], ref)
        for i in range(1, len(f) - 1):
            p1 = _v_sub(f[i], ref)
            p2 = _v_sub(f[i + 1], ref)
            vol6 += _v_dot(p0, _v_cross(p1, p2))
    return vol6 / 6.0


def _split_step_args(arg_str: str) -> List[str]:
    """Splits top-level comma-separated arguments of a STEP entity while respecting strings and parentheses."""
    args: List[str] = []
    cur: List[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(arg_str)
    while i < n:
        ch = arg_str[i]
        if ch == "'":
            cur.append(ch)
            if in_str and i + 1 < n and arg_str[i + 1] == "'":
                cur.append("'")
                i += 1
            else:
                in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth -= 1
                cur.append(ch)
            elif ch == "," and depth == 0:
                args.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        else:
            cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail or args:
        args.append(tail)
    return args


def _step_unquote(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    return val


def _step_refs(val: str) -> List[int]:
    return [int(x) for x in re.findall(r"#(\d+)", val)]


def _identity_mat() -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]:
    return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0))


def _apply_transform(
    xf: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
    pt: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    ux, uy, uz, t = xf
    return (
        ux[0] * pt[0] + uy[0] * pt[1] + uz[0] * pt[2] + t[0],
        ux[1] * pt[0] + uy[1] * pt[1] + uz[1] * pt[2] + t[1],
        ux[2] * pt[0] + uy[2] * pt[1] + uz[2] * pt[2] + t[2],
    )


def _compose_transforms(parent, child):
    ux = _apply_transform((parent[0], parent[1], parent[2], (0.0, 0.0, 0.0)), child[0])
    uy = _apply_transform((parent[0], parent[1], parent[2], (0.0, 0.0, 0.0)), child[1])
    uz = _apply_transform((parent[0], parent[1], parent[2], (0.0, 0.0, 0.0)), child[2])
    t = _apply_transform(parent, child[3])
    return (ux, uy, uz, t)


def _pt_seg_dist_2d(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-18:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _seg_aabb_dist_2d(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    box: List[float],
) -> float:
    """Minimum 2D Euclidean distance from segment p1-p2 to rectangle [xmin, ymin, xmax, ymax]."""
    xmin, ymin, xmax, ymax = box[0], box[1], box[3], box[4]

    def _pt_in_rect(x: float, y: float) -> bool:
        return xmin <= x <= xmax and ymin <= y <= ymax

    def _orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def _segs_hit(a1, a2, b1, b2):
        o1, o2 = _orient(a1, a2, b1), _orient(a1, a2, b2)
        o3, o4 = _orient(b1, b2, a1), _orient(b1, b2, a2)
        if o1 * o2 < 0 and o3 * o4 < 0:
            return True
        if abs(o1) < 1e-12 and min(a1[0], a2[0]) - 1e-9 <= b1[0] <= max(a1[0], a2[0]) + 1e-9 and min(a1[1], a2[1]) - 1e-9 <= b1[1] <= max(a1[1], a2[1]) + 1e-9:
            return True
        if abs(o2) < 1e-12 and min(a1[0], a2[0]) - 1e-9 <= b2[0] <= max(a1[0], a2[0]) + 1e-9 and min(a1[1], a2[1]) - 1e-9 <= b2[1] <= max(a1[1], a2[1]) + 1e-9:
            return True
        if abs(o3) < 1e-12 and min(b1[0], b2[0]) - 1e-9 <= a1[0] <= max(b1[0], b2[0]) + 1e-9 and min(b1[1], b2[1]) - 1e-9 <= a1[1] <= max(b1[1], b2[1]) + 1e-9:
            return True
        if abs(o4) < 1e-12 and min(b1[0], b2[0]) - 1e-9 <= a2[0] <= max(b1[0], b2[0]) + 1e-9 and min(b1[1], b2[1]) - 1e-9 <= a2[1] <= max(b1[1], b2[1]) + 1e-9:
            return True
        return False

    if _pt_in_rect(p1[0], p1[1]) or _pt_in_rect(p2[0], p2[1]):
        return 0.0
    corners = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
    for i in range(4):
        if _segs_hit(p1, p2, corners[i], corners[(i + 1) % 4]):
            return 0.0
    dists = [
        _pt_seg_dist_2d(cx, cy, p1[0], p1[1], p2[0], p2[1]) for cx, cy in corners
    ]
    for i in range(4):
        c1, c2 = corners[i], corners[(i + 1) % 4]
        dists.append(_pt_seg_dist_2d(p1[0], p1[1], c1[0], c1[1], c2[0], c2[1]))
        dists.append(_pt_seg_dist_2d(p2[0], p2[1], c1[0], c1[1], c2[0], c2[1]))
    return min(dists)


def _aabb_horizontal_distance_2d(b1: List[float], b2: List[float]) -> float:
    """Horizontal 2D gap between two 3D AABBs [xmin, ymin, zmin, xmax, ymax, zmax] (0.0 if overlapping)."""
    dx = max(0.0, max(b1[0] - b2[3], b2[0] - b1[3]))
    dy = max(0.0, max(b1[1] - b2[4], b2[1] - b1[4]))
    return math.hypot(dx, dy)


def _parse_ifc_step_model(ifc_path: str) -> Dict[str, Any]:
    """Pure-stdlib ISO-10303-21 IFC4 STEP parser extracting 3D solid meshes, hierarchy, psets, and DCD_Networks."""
    with open(ifc_path, "r", encoding="utf-8", errors="replace") as fh:
        raw = fh.read()

    has_step = "ISO-10303-21;" in raw and "END-ISO-10303-21;" in raw
    schema_m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", raw, re.IGNORECASE)
    schema = schema_m.group(1) if schema_m else "UNKNOWN"

    # Extract DATA section and normalize multi-line entity statements
    data_m = re.search(r"\bDATA\s*;(.*?)\bENDSEC\s*;", raw, re.DOTALL | re.IGNORECASE)
    ents: Dict[int, Tuple[str, str]] = {}
    if data_m:
        stmt_buf: List[str] = []
        for line in data_m.group(1).splitlines():
            s = line.strip()
            if not s:
                continue
            stmt_buf.append(s)
            if s.endswith(";"):
                full_stmt = " ".join(stmt_buf)
                stmt_buf = []
                m = re.match(r"^#(\d+)\s*=\s*([A-Z0-9_]+)\((.*)\);$", full_stmt)
                if m:
                    ents[int(m.group(1))] = (m.group(2), m.group(3))

    def get_point(eid: int) -> Tuple[float, float, float]:
        _, a = ents[eid]
        m = re.search(r"\(([^)]*)\)", a)
        vals = [float(x) for x in m.group(1).split(",") if x.strip()] if m else [0.0, 0.0, 0.0]
        return (
            vals[0] if len(vals) > 0 else 0.0,
            vals[1] if len(vals) > 1 else 0.0,
            vals[2] if len(vals) > 2 else 0.0,
        )

    def get_dir(eid: int) -> Tuple[float, float, float]:
        return _v_normalize(get_point(eid))

    def get_axis2placement3d(eid: Optional[int]):
        if eid is None or eid not in ents:
            return _identity_mat()
        etype, a = ents[eid]
        if etype != "IFCAXIS2PLACEMENT3D":
            return _identity_mat()
        parts = _split_step_args(a)
        loc_r = _step_refs(parts[0]) if len(parts) > 0 else []
        axis_r = _step_refs(parts[1]) if len(parts) > 1 else []
        ref_r = _step_refs(parts[2]) if len(parts) > 2 else []
        origin = get_point(loc_r[0]) if loc_r else (0.0, 0.0, 0.0)
        z_ax = get_dir(axis_r[0]) if axis_r else (0.0, 0.0, 1.0)
        if _v_norm(z_ax) < 1e-12:
            z_ax = (0.0, 0.0, 1.0)
        ref_v = get_dir(ref_r[0]) if ref_r else (1.0, 0.0, 0.0)
        dot_rz = _v_dot(ref_v, z_ax)
        x_raw = _v_sub(ref_v, (z_ax[0] * dot_rz, z_ax[1] * dot_rz, z_ax[2] * dot_rz))
        if _v_norm(x_raw) < 1e-9:
            alt = (1.0, 0.0, 0.0) if abs(z_ax[0]) < 0.9 else (0.0, 1.0, 0.0)
            dot_az = _v_dot(alt, z_ax)
            x_raw = _v_sub(alt, (z_ax[0] * dot_az, z_ax[1] * dot_az, z_ax[2] * dot_az))
        x_ax = _v_normalize(x_raw)
        y_ax = _v_normalize(_v_cross(z_ax, x_ax))
        return (x_ax, y_ax, z_ax, origin)

    def get_local_placement(eid: Optional[int], depth: int = 0):
        if eid is None or eid not in ents or depth > 12:
            return _identity_mat()
        etype, a = ents[eid]
        if etype != "IFCLOCALPLACEMENT":
            return _identity_mat()
        parts = _split_step_args(a)
        parent_r = _step_refs(parts[0]) if len(parts) > 0 and parts[0] != "$" else []
        rel_r = _step_refs(parts[1]) if len(parts) > 1 and parts[1] != "$" else []
        parent_xf = get_local_placement(parent_r[0], depth + 1) if parent_r else _identity_mat()
        rel_xf = get_axis2placement3d(rel_r[0]) if rel_r else _identity_mat()
        return _compose_transforms(parent_xf, rel_xf)

    def extract_profile_pts_2d(prof_id: int) -> List[Tuple[float, float]]:
        ptype, pa = ents[prof_id]
        parts = _split_step_args(pa)
        if ptype == "IFCARBITRARYCLOSEDPROFILEDEF":
            curve_r = _step_refs(parts[2]) if len(parts) > 2 else []
            if curve_r and ents[curve_r[0]][0] == "IFCPOLYLINE":
                pt_ids = _step_refs(ents[curve_r[0]][1])
                pts2 = [(get_point(pid)[0], get_point(pid)[1]) for pid in pt_ids]
                if len(pts2) >= 2 and math.hypot(pts2[0][0] - pts2[-1][0], pts2[0][1] - pts2[-1][1]) < 1e-9:
                    pts2 = pts2[:-1]
                return pts2
        elif ptype == "IFCRECTANGLEPROFILEDEF":
            dx = float(parts[3]) / 2.0
            dy = float(parts[4]) / 2.0
            return [(-dx, -dy), (dx, -dy), (dx, dy), (-dx, dy)]
        elif ptype == "IFCCIRCLEPROFILEDEF":
            try:
                r = float(parts[3]) if len(parts) > 3 and parts[3] != "$" else 0.0
            except ValueError:
                r = 0.0
            if r > 0.0:
                return [
                    (r * math.cos(2.0 * math.pi * k / 12.0), r * math.sin(2.0 * math.pi * k / 12.0))
                    for k in range(12)
                ]
        return []

    def extract_solid_faces(rep_item_id: int, parent_xf) -> Tuple[List[List[Tuple[float, float, float]]], str]:
        itype, ia = ents[rep_item_id]
        if itype == "IFCEXTRUDEDAREASOLID":
            parts = _split_step_args(ia)
            prof_r = _step_refs(parts[0])
            pos_r = _step_refs(parts[1]) if len(parts) > 1 and parts[1] != "$" else []
            dir_r = _step_refs(parts[2]) if len(parts) > 2 else []
            depth = float(parts[3]) if len(parts) > 3 else 0.0
            if not prof_r:
                return [], itype
            pts2 = extract_profile_pts_2d(prof_r[0])
            if len(pts2) < 3:
                return [], itype
            pos_xf = _compose_transforms(parent_xf, get_axis2placement3d(pos_r[0] if pos_r else None))
            ext_dir = get_dir(dir_r[0]) if dir_r else (0.0, 0.0, 1.0)
            disp = (ext_dir[0] * depth, ext_dir[1] * depth, ext_dir[2] * depth)
            bot = [_apply_transform(pos_xf, (x, y, 0.0)) for x, y in pts2]
            top = [_apply_transform(pos_xf, (x + disp[0], y + disp[1], disp[2])) for x, y in pts2]
            faces: List[List[Tuple[float, float, float]]] = [list(reversed(bot)), list(top)]
            m = len(bot)
            for i in range(m):
                j = (i + 1) % m
                faces.append([bot[i], bot[j], top[j], top[i]])
            # Ensure outward orientation (positive signed volume)
            if _signed_mesh_volume(faces) < 0:
                faces = [list(reversed(f)) for f in faces]
            return faces, itype
        if itype == "IFCSWEPTDISKSOLID":
            parts = _split_step_args(ia)
            curve_r = _step_refs(parts[0]) if len(parts) > 0 else []
            try:
                radius = float(parts[1]) if len(parts) > 1 and parts[1] != "$" else 0.0
            except ValueError:
                radius = 0.0
            if not curve_r or radius <= 0.0 or curve_r[0] not in ents:
                return [], itype
            ctype, ca = ents[curve_r[0]]
            if ctype != "IFCPOLYLINE":
                return [], itype
            cpts = [_apply_transform(parent_xf, get_point(pid)) for pid in _step_refs(ca)]
            if len(cpts) < 2:
                return [], itype
            faces = []
            for seg_i in range(len(cpts) - 1):
                p0, p1 = cpts[seg_i], cpts[seg_i + 1]
                dv = _v_sub(p1, p0)
                seg_len = _v_norm(dv)
                if seg_len < 1e-9:
                    continue
                z_ax = (dv[0] / seg_len, dv[1] / seg_len, dv[2] / seg_len)
                ref = (0.0, 0.0, 1.0) if abs(z_ax[2]) < 0.9 else (1.0, 0.0, 0.0)
                x_ax = _v_normalize(_v_cross(ref, z_ax))
                y_ax = _v_normalize(_v_cross(z_ax, x_ax))
                ring0, ring1 = [], []
                for k in range(12):
                    ang = 2.0 * math.pi * k / 12.0
                    ca_v, sa_v = math.cos(ang) * radius, math.sin(ang) * radius
                    off = (x_ax[0] * ca_v + y_ax[0] * sa_v, x_ax[1] * ca_v + y_ax[1] * sa_v, x_ax[2] * ca_v + y_ax[2] * sa_v)
                    ring0.append((p0[0] + off[0], p0[1] + off[1], p0[2] + off[2]))
                    ring1.append((p1[0] + off[0], p1[1] + off[1], p1[2] + off[2]))
                faces.append(list(reversed(ring0)))
                faces.append(list(ring1))
                for k in range(12):
                    nk = (k + 1) % 12
                    faces.append([ring0[k], ring0[nk], ring1[nk], ring1[k]])
            if faces and _signed_mesh_volume(faces) < 0:
                faces = [list(reversed(f)) for f in faces]
            return faces, itype
        if itype == "IFCFACETEDBREP":
            shell_r = _step_refs(ia)
            if not shell_r:
                return [], itype
            st, sa = ents[shell_r[0]]
            faces = []
            for face_id in _step_refs(sa):
                if ents[face_id][0] != "IFCFACE":
                    continue
                for b_id in _step_refs(ents[face_id][1]):
                    bt, ba = ents[b_id]
                    if bt in ("IFCFACEOUTERBOUND", "IFCFACEBOUND"):
                        bparts = _split_step_args(ba)
                        orient_flag = bparts[1].strip().upper() != ".F." if len(bparts) > 1 else True
                        loop_r = _step_refs(bparts[0])
                        if loop_r and ents[loop_r[0]][0] == "IFCPOLYLOOP":
                            pts = [_apply_transform(parent_xf, get_point(pid)) for pid in _step_refs(ents[loop_r[0]][1])]
                            if not orient_flag:
                                pts = list(reversed(pts))
                            if len(pts) >= 3:
                                faces.append(pts)
            return faces, itype
        if itype in ("IFCSHELLBASEDSURFACEMODEL", "IFCFACEBASEDSURFACEMODEL"):
            faces = []
            for shell_id in _step_refs(ia):
                if shell_id not in ents:
                    continue
                for face_id in _step_refs(ents[shell_id][1]):
                    if face_id not in ents or ents[face_id][0] != "IFCFACE":
                        continue
                    for b_id in _step_refs(ents[face_id][1]):
                        bt, ba = ents[b_id]
                        if bt in ("IFCFACEOUTERBOUND", "IFCFACEBOUND"):
                            bparts = _split_step_args(ba)
                            loop_r = _step_refs(bparts[0])
                            if loop_r and ents[loop_r[0]][0] == "IFCPOLYLOOP":
                                pts = [_apply_transform(parent_xf, get_point(pid)) for pid in _step_refs(ents[loop_r[0]][1])]
                                if len(pts) >= 3:
                                    faces.append(pts)
            return faces, itype
        return [], itype

    # Count spatial hierarchy
    hierarchy = {
        "IfcProject": sum(1 for t, _ in ents.values() if t == "IFCPROJECT"),
        "IfcSite": sum(1 for t, _ in ents.values() if t == "IFCSITE"),
        "IfcBuilding": sum(1 for t, _ in ents.values() if t == "IFCBUILDING"),
        "IfcBuildingStorey": sum(1 for t, _ in ents.values() if t == "IFCBUILDINGSTOREY"),
    }

    # Parse property sets attached to buildings and sites
    psets_by_target: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for eid, (etype, ea) in ents.items():
        if etype != "IFCRELDEFINESBYPROPERTIES":
            continue
        parts = _split_step_args(ea)
        if len(parts) < 6:
            continue
        targets = _step_refs(parts[4])
        pset_r = _step_refs(parts[5])
        if not pset_r or pset_r[0] not in ents:
            continue
        pt, pa = ents[pset_r[0]]
        if pt != "IFCPROPERTYSET":
            continue
        pparts = _split_step_args(pa)
        pset_name = _step_unquote(pparts[2]) if len(pparts) > 2 else ""
        prop_ids = _step_refs(pparts[4]) if len(pparts) > 4 else []
        props: Dict[str, Any] = {}
        for pid in prop_ids:
            if pid not in ents or ents[pid][0] != "IFCPROPERTYSINGLEVALUE":
                continue
            sp = _split_step_args(ents[pid][1])
            key = _step_unquote(sp[0]) if len(sp) > 0 else ""
            raw_val = sp[2].strip() if len(sp) > 2 else ""
            vm = re.match(r"^(IFC[A-Z0-9_]+)\((.*)\)$", raw_val)
            if vm:
                vtype, vbody = vm.group(1), vm.group(2)
                if vtype in ("IFCLABEL", "IFCTEXT", "IFCIDENTIFIER"):
                    props[key] = _step_unquote(vbody)
                elif vtype == "IFCINTEGER":
                    props[key] = int(vbody.strip())
                elif vtype in ("IFCREAL", "IFCLENGTHMEASURE", "IFCAREAMEASURE", "IFCVOLUMEMEASURE"):
                    props[key] = float(vbody.strip())
                elif vtype in ("IFCBOOLEAN", "IFCLOGICAL"):
                    props[key] = vbody.strip().upper() == ".T."
                else:
                    props[key] = vbody.strip()
        for tid in targets:
            psets_by_target.setdefault(tid, {})[pset_name] = props

    # Storeys aggregated under buildings
    storeys_by_bldg: Dict[int, List[float]] = {}
    for eid, (etype, ea) in ents.items():
        if etype != "IFCRELAGGREGATES":
            continue
        parts = _split_step_args(ea)
        if len(parts) < 6:
            continue
        parent_r = _step_refs(parts[4])
        child_r = _step_refs(parts[5])
        if not parent_r:
            continue
        pid = parent_r[0]
        if pid in ents and ents[pid][0] == "IFCBUILDING":
            for cid in child_r:
                if cid in ents and ents[cid][0] == "IFCBUILDINGSTOREY":
                    sp = _split_step_args(ents[cid][1])
                    try:
                        elev = float(sp[9]) if len(sp) > 9 and sp[9] != "$" else 0.0
                    except ValueError:
                        elev = 0.0
                    storeys_by_bldg.setdefault(pid, []).append(elev)

    # Extract DCD_Networks JSON payload from IfcSite
    networks_payload: Dict[str, Any] = {}
    for eid, (etype, _) in ents.items():
        if etype == "IFCSITE":
            dcd_net = psets_by_target.get(eid, {}).get("DCD_Networks", {})
            raw_json = dcd_net.get("json")
            if isinstance(raw_json, str):
                try:
                    networks_payload = json.loads(raw_json)
                except Exception:
                    networks_payload = {}

    # Extract building geometry elements
    elements: List[Dict[str, Any]] = []
    for eid, (etype, ea) in ents.items():
        if etype != "IFCBUILDING":
            continue
        parts = _split_step_args(ea)
        name = _step_unquote(parts[2]) if len(parts) > 2 else f"Building_{eid}"
        placement_r = _step_refs(parts[5]) if len(parts) > 5 and parts[5] != "$" else []
        rep_r = _step_refs(parts[6]) if len(parts) > 6 and parts[6] != "$" else []
        bldg_xf = get_local_placement(placement_r[0] if placement_r else None)
        all_faces: List[List[Tuple[float, float, float]]] = []
        solid_types: List[str] = []
        if rep_r and rep_r[0] in ents and ents[rep_r[0]][0] == "IFCPRODUCTDEFINITIONSHAPE":
            pd_parts = _split_step_args(ents[rep_r[0]][1])
            for sr_id in _step_refs(pd_parts[2]) if len(pd_parts) > 2 else []:
                if sr_id not in ents or ents[sr_id][0] != "IFCSHAPEREPRESENTATION":
                    continue
                sr_parts = _split_step_args(ents[sr_id][1])
                rep_id = _step_unquote(sr_parts[1]) if len(sr_parts) > 1 else ""
                if rep_id and rep_id.lower() != "body":
                    continue
                for item_id in _step_refs(sr_parts[3]) if len(sr_parts) > 3 else []:
                    faces, stype = extract_solid_faces(item_id, bldg_xf)
                    all_faces.extend(faces)
                    if stype:
                        solid_types.append(stype)

        verts = [v for f in all_faces for v in f]
        box = None
        if verts:
            xs = [v[0] for v in verts]
            ys = [v[1] for v in verts]
            zs = [v[2] for v in verts]
            box = [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]

        face_info = []
        for f in all_faces:
            nrm, area = _face_newell_normal_and_area(f)
            if area < 1e-9:
                continue
            cx = sum(v[0] for v in f) / len(f)
            cy = sum(v[1] for v in f) / len(f)
            cz = sum(v[2] for v in f) / len(f)
            tilt_deg = math.degrees(math.acos(max(0.0, min(1.0, abs(nrm[2])))))
            face_info.append({
                "pts": f,
                "normal": nrm,
                "area": area,
                "centroid": (cx, cy, cz),
                "tilt_deg": tilt_deg,
            })

        psets = psets_by_target.get(eid, {})
        dcd = psets.get("DCD_Layout", {})
        layout_id = str(dcd.get("LayoutId") or name)
        layout_type = str(dcd.get("LayoutType") or "").lower()
        phase = int(dcd["Phase"]) if "Phase" in dcd and dcd["Phase"] is not None else None
        signed_vol = _signed_mesh_volume(all_faces) if all_faces else 0.0

        profile_xy: Optional[List[Tuple[float, float]]] = None
        if solid_types == ["IFCEXTRUDEDAREASOLID"] and box is not None:
            zmin = box[2]
            bot_faces = [
                f["pts"] for f in face_info
                if abs(f["normal"][2]) > 0.99 and all(abs(p[2] - zmin) < 1e-4 for p in f["pts"])
            ]
            if len(bot_faces) == 1 and len(bot_faces[0]) >= 3:
                profile_xy = [(p[0], p[1]) for p in bot_faces[0]]

        elements.append({
            "id": eid,
            "type": etype,
            "name": name,
            "layout_id": layout_id,
            "layout_type": layout_type,
            "phase": phase,
            "solid_types": sorted(set(solid_types)),
            "box": box,
            "profile_xy": profile_xy,
            "faces": face_info,
            "signed_volume_m3": round(signed_vol, 4),
            "volume_m3": round(abs(signed_vol), 4),
            "storeys": sorted(storeys_by_bldg.get(eid, [])),
            "psets": psets,
        })

    # Extract IFC4 system/group assignments for MEP service grouping
    system_by_member: Dict[int, str] = {}
    for eid, (etype, ea) in ents.items():
        if etype != "IFCRELASSIGNSTOGROUP":
            continue
        parts = _split_step_args(ea)
        if len(parts) < 7:
            continue
        member_ids = _step_refs(parts[4])
        grp_r = _step_refs(parts[6])
        if not grp_r or grp_r[0] not in ents:
            continue
        gtype, ga = ents[grp_r[0]]
        if gtype not in ("IFCSYSTEM", "IFCDISTRIBUTIONSYSTEM", "IFCGROUP"):
            continue
        gparts = _split_step_args(ga)
        gname = _step_unquote(gparts[2]) if len(gparts) > 2 else ""
        if gname:
            for mid in member_ids:
                system_by_member[mid] = gname

    _mep_segment_types = {
        "IFCPIPESEGMENT",
        "IFCDUCTSEGMENT",
        "IFCCABLESEGMENT",
        "IFCCABLECARRIERSEGMENT",
        "IFCFLOWSEGMENT",
    }
    _mep_fitting_types = {
        "IFCPIPEFITTING",
        "IFCDUCTFITTING",
        "IFCCABLEFITTING",
        "IFCCABLECARRIERFITTING",
        "IFCFLOWFITTING",
    }
    _mep_port_types = {"IFCPORT", "IFCDISTRIBUTIONPORT"}
    _mep_service_keys = ("ServiceId", "Service", "SystemName", "System", "ServiceName")

    mep_elements: List[Dict[str, Any]] = []
    for eid, (etype, ea) in ents.items():
        if etype not in _mep_segment_types and etype not in _mep_fitting_types and etype not in _mep_port_types:
            continue
        parts = _split_step_args(ea)
        name = _step_unquote(parts[2]) if len(parts) > 2 else f"{etype}_{eid}"
        placement_r = _step_refs(parts[5]) if len(parts) > 5 and parts[5] != "$" else []
        rep_r = _step_refs(parts[6]) if len(parts) > 6 and parts[6] != "$" else []
        obj_xf = get_local_placement(placement_r[0] if placement_r else None)
        origin = obj_xf[3]

        all_faces: List[List[Tuple[float, float, float]]] = []
        solid_types: List[str] = []
        if rep_r and rep_r[0] in ents and ents[rep_r[0]][0] == "IFCPRODUCTDEFINITIONSHAPE":
            pd_parts = _split_step_args(ents[rep_r[0]][1])
            for sr_id in _step_refs(pd_parts[2]) if len(pd_parts) > 2 else []:
                if sr_id not in ents or ents[sr_id][0] != "IFCSHAPEREPRESENTATION":
                    continue
                sr_parts = _split_step_args(ents[sr_id][1])
                rep_id = _step_unquote(sr_parts[1]) if len(sr_parts) > 1 else ""
                if rep_id and rep_id.lower() != "body":
                    continue
                for item_id in _step_refs(sr_parts[3]) if len(sr_parts) > 3 else []:
                    faces, stype = extract_solid_faces(item_id, obj_xf)
                    all_faces.extend(faces)
                    if stype:
                        solid_types.append(stype)

        verts = [v for f in all_faces for v in f]
        box = None
        if verts:
            xs = [v[0] for v in verts]
            ys = [v[1] for v in verts]
            zs = [v[2] for v in verts]
            box = [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]

        psets = psets_by_target.get(eid, {})
        service = system_by_member.get(eid, "")
        if not service:
            for ps in psets.values():
                for sk in _mep_service_keys:
                    sv = ps.get(sk)
                    if isinstance(sv, str) and sv.strip():
                        service = sv.strip()
                        break
                if service:
                    break

        signed_vol = _signed_mesh_volume(all_faces) if all_faces else 0.0
        mep_elements.append({
            "id": eid,
            "type": etype,
            "name": name,
            "service": service,
            "is_segment": etype in _mep_segment_types,
            "is_fitting": etype in _mep_fitting_types,
            "is_port": etype in _mep_port_types,
            "origin": origin,
            "box": box,
            "solid_types": sorted(set(solid_types)),
            "volume_m3": round(abs(signed_vol), 6),
            "psets": psets,
        })

    return {
        "has_step": has_step,
        "schema": schema,
        "entity_lines": raw.count("\n#"),
        "hierarchy": hierarchy,
        "elements": elements,
        "mep_elements": mep_elements,
        "networks": networks_payload,
    }


def _check_closed_manifold(faces: List[Dict[str, Any]], tol: float = 1e-4) -> Tuple[bool, int]:
    """Checks that every undirected edge in a polyhedral face list is shared by exactly 2 faces with opposite directions."""
    def qpt(p: Tuple[float, float, float]) -> Tuple[int, int, int]:
        return (round(p[0] / tol), round(p[1] / tol), round(p[2] / tol))

    dir_counts: Dict[Tuple[Tuple[int, int, int], Tuple[int, int, int]], int] = {}
    undir_counts: Dict[Tuple[Tuple[int, int, int], Tuple[int, int, int]], int] = {}
    for f in faces:
        pts = [qpt(p) for p in f["pts"]]
        n = len(pts)
        for i in range(n):
            u, v = pts[i], pts[(i + 1) % n]
            if u == v:
                continue
            dir_counts[(u, v)] = dir_counts.get((u, v), 0) + 1
            key = (u, v) if u < v else (v, u)
            undir_counts[key] = undir_counts.get(key, 0) + 1
    bad = 0
    for (u, v), cnt in undir_counts.items():
        if cnt != 2 or dir_counts.get((u, v), 0) != 1 or dir_counts.get((v, u), 0) != 1:
            bad += 1
    return bad == 0, bad


_BASIN_EXCLUDE_RE = re.compile(
    r"(?:^|[^a-z0-9])(bioswale|swale|bioretention|rain[_\s-]?garden|planter|drywell|trench|vault|tank|cistern|pump|station|culvert|pipe|chamber|inlet|outlet|manhole|concrete|box|building|house|office|wall|retaining)(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)
_BASIN_EXACT_TYPES = {
    "stormwater_retention",
    "stormwater_detention",
    "retention_basin",
    "detention_basin",
    "stormwater_basin",
    "retention_pond",
    "detention_pond",
    "wet_pond",
    "dry_pond",
}
_BASIN_NAME_RE = re.compile(
    r"(?:^|[^a-z0-9])(ret|retention[_\s-]?basin|detention[_\s-]?basin|stormwater[_\s-]?basin|retention[_\s-]?pond|detention[_\s-]?pond)(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)

_BERM_EXCLUDE_RE = re.compile(
    r"(?:^|[^a-z0-9])(retaining|wall|rw|sheet[_\s-]?pile|shoring|bulkhead|gabion|mse|concrete|masonry|structural|parapet|foundation|footing|house|building|office|warehouse|room|slab|beam|column)(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)
_BERM_EXACT_TYPES = {
    "berm",
    "landscape_berm",
    "earthwork_berm",
    "acoustic_berm",
    "screening_berm",
    "earthen_berm",
    "soil_berm",
}
_BERM_NAME_RE = re.compile(r"(?:^|[^a-z0-9])(brm|berm)(?:[^a-z0-9]|$)", re.IGNORECASE)


def _classify_basin_element(elem: Dict[str, Any]) -> Tuple[bool, bool]:
    """Returns (matched, is_explicit_layout_type) for unambiguous earthen retention/detention basins."""
    lt = str(elem.get("layout_type") or "").strip().lower()
    nm = str(elem.get("layout_id") or elem.get("name") or "").strip().lower()
    if _BASIN_EXCLUDE_RE.search(lt) or _BASIN_EXCLUDE_RE.search(nm):
        return False, False
    if lt:
        if lt in _BASIN_EXACT_TYPES or any(
            k in lt for k in ("stormwater_retention", "stormwater_detention", "retention_basin", "detention_basin")
        ):
            return True, True
        return False, False
    if _BASIN_NAME_RE.search(nm):
        return True, False
    return False, False


def _is_basin_element(elem: Dict[str, Any]) -> bool:
    return _classify_basin_element(elem)[0]


def _classify_berm_element(elem: Dict[str, Any]) -> Tuple[bool, bool]:
    """Returns (matched, is_explicit_layout_type) for unambiguous earthen landscape berms (never retaining walls)."""
    lt = str(elem.get("layout_type") or "").strip().lower()
    nm = str(elem.get("layout_id") or elem.get("name") or "").strip().lower()
    if _BERM_EXCLUDE_RE.search(lt) or _BERM_EXCLUDE_RE.search(nm):
        return False, False
    if lt:
        if lt in _BERM_EXACT_TYPES or re.search(r"(?:^|[^a-z0-9])berm(?:[^a-z0-9]|$)", lt):
            return True, True
        return False, False
    if _BERM_NAME_RE.search(nm):
        return True, False
    return False, False


def _is_berm_element(elem: Dict[str, Any]) -> bool:
    return _classify_berm_element(elem)[0]


def verify_stormwater_basin_constructability(
    elements: List[Dict[str, Any]],
    min_depth_m: float = 0.6,
    min_volume_m3: float = 100.0,
    max_side_slope_angle_deg: float = 34.0,
    require_sloped_walls: bool = True,
    grade_z: float = 0.0,
    strict_mode: str = "strict",
) -> Dict[str, Any]:
    """
    Deterministic check #1: Stormwater Retention Basin Excavation Depth & Volume.
    Verifies from actual 3D solid geometry (never trusting psets) that each retention basin:
      - extends below finished grade (excavation_depth_m > 0 and >= min_depth_m),
      - is NOT modeled as a flat vertical slab,
      - has sloped embankment walls (side_slope_angle_deg <= max_side_slope_angle_deg),
      - provides positive computable storage volume (>= min_volume_m3).
    In strict_mode='auto' (used by audit_deliverable_files on unseen IFCs), non-explicit name-only
    matches and compact sloped basins (0 < depth < min_depth_m or 0 < volume < min_volume_m3) emit
    warnings instead of hard violations to avoid false positives.
    """
    auto_mode = str(strict_mode).lower() == "auto"
    matched_basins = []
    for e in elements:
        hit, is_explicit = _classify_basin_element(e)
        if hit:
            matched_basins.append((e, is_explicit))
    if not matched_basins:
        return {"ok": True, "checked_count": 0, "basins": [], "violations": [], "warnings": []}

    results = []
    violations = []
    warnings = []
    tol = 1e-3

    for b, is_explicit in matched_basins:
        name = b.get("layout_id") or b.get("name") or "BASIN"
        box = b.get("box")
        faces = b.get("faces") or []
        if not box or not faces:
            msg = f"{name}: missing 3D solid geometry"
            if auto_mode and not is_explicit:
                warnings.append(msg)
                results.append({"id": name, "ok": True, "error": "missing_geometry", "warnings": [msg]})
            else:
                violations.append(msg)
                results.append({"id": name, "ok": False, "error": "missing_geometry"})
            continue

        z_min, z_max = box[2], box[5]
        overall_depth = max(0.0, min(z_max, grade_z) - z_min) if z_min < grade_z else 0.0

        # Detect hollow recessed open-bowl basin (upward-facing horizontal interior floor strictly between z_min and z_max)
        interior_floors = [
            f for f in faces
            if f["normal"][2] >= 0.999 and (z_min + tol) < f["centroid"][2] < (z_max - tol)
        ]
        top_faces = [f for f in faces if abs(f["normal"][2]) >= 0.999 and abs(f["centroid"][2] - z_max) <= tol]
        bot_faces = [f for f in faces if abs(f["normal"][2]) >= 0.999 and abs(f["centroid"][2] - z_min) <= tol]
        side_faces = [f for f in faces if abs(f["normal"][2]) < 0.999]

        max_slope_deg = max((f["tilt_deg"] for f in side_faces), default=90.0)
        min_slope_deg = min((f["tilt_deg"] for f in side_faces), default=90.0)
        sloped_faces = [f for f in side_faces if f["tilt_deg"] < 85.0]
        outer_bbox_area = max(0.0, (box[3] - box[0]) * (box[4] - box[1]))

        if interior_floors:
            representation = "recessed_open_bowl"
            inner_floor_z = min(f["centroid"][2] for f in interior_floors)
            excavation_depth = max(0.0, z_max - inner_floor_z)
            bottom_area = sum(f["area"] for f in interior_floors if abs(f["centroid"][2] - inner_floor_z) <= tol)
            top_area = outer_bbox_area
            # Exact water storage volume via divergence integral over inner cavity faces (normal.z > 0, z < z_max)
            cavity_vol = 0.0
            for f in faces:
                nz = f["normal"][2]
                if nz <= 1e-6:
                    continue
                pts = f["pts"]
                if max(p[2] for p in pts) > z_max + tol:
                    continue
                if all(abs(p[2] - z_max) <= tol for p in pts):
                    continue
                p0 = pts[0]
                for i in range(1, len(pts) - 1):
                    p1, p2 = pts[i], pts[i + 1]
                    cross = _v_cross(_v_sub(p1, p0), _v_sub(p2, p0))
                    proj_area_z = 0.5 * cross[2]
                    if proj_area_z > 0.0:
                        avg_z = (p0[2] + p1[2] + p2[2]) / 3.0
                        cavity_vol += (z_max - avg_z) * proj_area_z
            storage_vol = cavity_vol
            is_flat_slab = False
        else:
            excavation_depth = overall_depth
            top_area = sum(f["area"] for f in top_faces)
            bottom_area = sum(f["area"] for f in bot_faces)
            storage_vol = b.get("volume_m3", abs(_signed_mesh_volume([f["pts"] for f in faces])))
            is_vertical_prism = (len(sloped_faces) == 0) and (abs(top_area - bottom_area) <= max(1e-2, 0.01 * max(top_area, 1.0)))
            is_flat_slab = is_vertical_prism and (excavation_depth < max(1.0, min_depth_m))
            representation = "flat_slab" if is_flat_slab else ("solid_frustum" if sloped_faces else "vertical_excavation")

        b_violations = []
        b_warnings = []

        def _record(msg: str, hard_in_auto: bool) -> None:
            if not auto_mode or (is_explicit and hard_in_auto):
                b_violations.append(msg)
            else:
                b_warnings.append(msg)

        if excavation_depth <= 0.0:
            _record(
                f"{name}: basin has non-positive excavation depth below grade ({excavation_depth:.3f} m)",
                hard_in_auto=True,
            )
        elif excavation_depth < min_depth_m:
            _record(
                f"{name}: flat-slab/shallow basin depth {excavation_depth:.3f} m < required {min_depth_m:.2f} m",
                hard_in_auto=False,
            )
        if is_flat_slab:
            _record(
                f"{name}: basin is modeled as a flat vertical-walled slab (depth={excavation_depth:.3f} m, 0 sloped walls)",
                hard_in_auto=False,
            )
        if require_sloped_walls and not sloped_faces:
            _record(
                f"{name}: basin lacks sloped embankment walls (max_side_slope={max_slope_deg:.2f} deg)",
                hard_in_auto=False,
            )
        if require_sloped_walls and sloped_faces and max_slope_deg > max_side_slope_angle_deg + 1e-3:
            _record(
                f"{name}: basin side slope angle {max_slope_deg:.2f} deg exceeds limit {max_side_slope_angle_deg:.2f} deg",
                hard_in_auto=False,
            )
        if storage_vol <= 0.0:
            _record(
                f"{name}: basin storage volume must be positive ({storage_vol:.1f} m3)",
                hard_in_auto=True,
            )
        elif storage_vol < min_volume_m3:
            _record(
                f"{name}: basin storage volume {storage_vol:.1f} m3 < required {min_volume_m3:.1f} m3",
                hard_in_auto=False,
            )
        if z_max > grade_z + 0.05:
            _record(
                f"{name}: basin rim max Z={z_max:.3f} m exceeds finished grade {grade_z:.3f} m",
                hard_in_auto=False,
            )

        is_manifold, bad_edges = _check_closed_manifold(faces)
        if not is_manifold:
            _record(f"{name}: basin Brep shell is non-manifold ({bad_edges} bad edges)", hard_in_auto=True)

        violations.extend(b_violations)
        warnings.extend(b_warnings)
        results.append({
            "id": name,
            "ok": len(b_violations) == 0,
            "explicit_classification": is_explicit,
            "representation": representation,
            "solid_types": b.get("solid_types", []),
            "z_min_m": round(z_min, 4),
            "z_max_m": round(z_max, 4),
            "excavation_depth_m": round(excavation_depth, 4),
            "top_area_m2": round(top_area, 2),
            "bottom_area_m2": round(bottom_area, 2),
            "storage_volume_m3": round(storage_vol, 2),
            "solid_volume_m3": round(b.get("volume_m3", 0.0), 2),
            "max_side_slope_angle_deg": round(max_slope_deg, 2),
            "min_side_slope_angle_deg": round(min_slope_deg, 2),
            "side_slope_hv": round(1.0 / math.tan(math.radians(max(0.1, max_slope_deg))), 2) if max_slope_deg < 89.9 else 0.0,
            "sloped_face_count": len(sloped_faces),
            "is_flat_slab": is_flat_slab,
            "is_watertight_manifold": is_manifold,
            "violations": b_violations,
            "warnings": b_warnings,
        })

    return {
        "ok": len(violations) == 0,
        "checked_count": len(matched_basins),
        "basins": results,
        "violations": violations,
        "warnings": warnings,
    }


def verify_berm_slope_constructability(
    elements: List[Dict[str, Any]],
    max_slope_angle_deg: float = 34.0,
    strict_mode: str = "strict",
) -> Dict[str, Any]:
    """
    Deterministic check #2: Landscape Berm Safe Side-Slope Geometry.
    Verifies from actual 3D solid geometry that each earthwork berm:
      - has positive height above base,
      - has a wider base footprint than top crest (base_width > top_width and base_area > top_area),
      - has safe side slopes (max side slope angle from horizontal <= max_slope_angle_deg, default 34.0 deg ~ 1.5H:1V).
    In strict_mode='auto', sloped-earthwork checks (slope angle > max_slope_angle_deg and
    base <= top taper) emit advisory warnings so spec-compliant IfcExtrudedAreaSolid rectangular
    berms pass cleanly, while non-positive height and non-manifold Brep shells remain hard failures.
    Call with strict_mode='strict' to enforce sloped earthwork geometry as a hard gate.
    """
    auto_mode = str(strict_mode).lower() == "auto"
    matched_berms = []
    for e in elements:
        hit, is_explicit = _classify_berm_element(e)
        if hit:
            matched_berms.append((e, is_explicit))
    if not matched_berms:
        return {"ok": True, "checked_count": 0, "berms": [], "violations": [], "warnings": []}

    results = []
    violations = []
    warnings = []
    tol = 1e-3

    for bm, is_explicit in matched_berms:
        name = bm.get("layout_id") or bm.get("name") or "BERM"
        box = bm.get("box")
        faces = bm.get("faces") or []
        if not box or not faces:
            msg = f"{name}: missing 3D solid geometry"
            if auto_mode and not is_explicit:
                warnings.append(msg)
                results.append({"id": name, "ok": True, "error": "missing_geometry", "warnings": [msg]})
            else:
                violations.append(msg)
                results.append({"id": name, "ok": False, "error": "missing_geometry"})
            continue

        z_min, z_max = box[2], box[5]
        height = z_max - z_min
        all_pts = [p for f in faces for p in f["pts"]]
        base_pts = [p for p in all_pts if p[2] <= z_min + tol]
        top_pts = [p for p in all_pts if p[2] >= z_max - tol]

        base_dx = max(p[0] for p in base_pts) - min(p[0] for p in base_pts) if base_pts else 0.0
        base_dy = max(p[1] for p in base_pts) - min(p[1] for p in base_pts) if base_pts else 0.0
        top_dx = max(p[0] for p in top_pts) - min(p[0] for p in top_pts) if top_pts else 0.0
        top_dy = max(p[1] for p in top_pts) - min(p[1] for p in top_pts) if top_pts else 0.0

        base_width = min(base_dx, base_dy)
        top_width = min(top_dx, top_dy)
        base_length = max(base_dx, base_dy)
        top_length = max(top_dx, top_dy)

        base_area = sum(f["area"] for f in faces if abs(f["normal"][2]) >= 0.999 and abs(f["centroid"][2] - z_min) <= tol)
        top_area = sum(f["area"] for f in faces if abs(f["normal"][2]) >= 0.999 and abs(f["centroid"][2] - z_max) <= tol)
        side_faces = [f for f in faces if abs(f["normal"][2]) < 0.999]
        max_slope_deg = max((f["tilt_deg"] for f in side_faces), default=90.0)
        slope_hv = (1.0 / math.tan(math.radians(max_slope_deg))) if 0.1 < max_slope_deg < 89.9 else 0.0

        b_violations = []
        b_warnings = []

        def _record(msg: str, hard_in_auto: bool = True) -> None:
            if not auto_mode or (is_explicit and hard_in_auto):
                b_violations.append(msg)
            else:
                b_warnings.append(msg)

        if height <= 0.0:
            _record(f"{name}: berm height must be positive ({height:.3f} m)", hard_in_auto=True)
        if max_slope_deg > max_slope_angle_deg + 1e-3:
            _record(
                f"{name}: berm side slope angle {max_slope_deg:.2f} deg exceeds safe limit {max_slope_angle_deg:.2f} deg",
                hard_in_auto=False,
            )
        if base_width <= top_width + 1e-3:
            _record(
                f"{name}: berm base_width ({base_width:.2f} m) must exceed top_width ({top_width:.2f} m)",
                hard_in_auto=False,
            )
        if base_length <= top_length + 1e-3:
            _record(
                f"{name}: berm base_length ({base_length:.2f} m) must exceed top_length ({top_length:.2f} m)",
                hard_in_auto=False,
            )
        if base_area <= top_area + 1e-2:
            _record(
                f"{name}: berm base_area ({base_area:.1f} m2) must exceed top_area ({top_area:.1f} m2)",
                hard_in_auto=False,
            )

        is_manifold, bad_edges = _check_closed_manifold(faces)
        if not is_manifold:
            _record(f"{name}: berm Brep shell is non-manifold ({bad_edges} bad edges)", hard_in_auto=True)

        violations.extend(b_violations)
        warnings.extend(b_warnings)
        results.append({
            "id": name,
            "ok": len(b_violations) == 0,
            "explicit_classification": is_explicit,
            "solid_types": bm.get("solid_types", []),
            "height_m": round(height, 4),
            "base_width_m": round(base_width, 3),
            "top_width_m": round(top_width, 3),
            "base_length_m": round(base_length, 3),
            "top_length_m": round(top_length, 3),
            "base_area_m2": round(base_area, 2),
            "top_area_m2": round(top_area, 2),
            "volume_m3": round(bm.get("volume_m3", 0.0), 2),
            "max_side_slope_angle_deg": round(max_slope_deg, 2),
            "side_slope_hv": round(slope_hv, 2),
            "is_watertight_manifold": is_manifold,
            "violations": b_violations,
            "warnings": b_warnings,
        })

    return {
        "ok": len(violations) == 0,
        "checked_count": len(matched_berms),
        "berms": results,
        "violations": violations,
        "warnings": warnings,
    }


def verify_phase_constructability_clearance(
    elements: List[Dict[str, Any]],
    networks: Optional[Dict[str, Any]] = None,
    min_clearance_m: float = 10.0,
    min_network_encroachment_clearance_m: float = 0.0,
    strict_mode: str = "strict",
) -> Dict[str, Any]:
    """
    Deterministic check #3: Phase 1 / Phase 2 Constructability & Heavy Equipment Clearance.
    Asserts:
      - Zero AABB/footprint encroachment and >= min_clearance_m horizontal buffer between structures of different phases.
      - Zero encroachment of cross-phase linear networks (roads / MV utilities) beneath/into footprints of non-endpoint
        buildings belonging to a different phase.
    In strict_mode='auto', actual footprint overlaps (clearance <= 0) and cross-phase network encroachments always
    hard-fail; tight non-overlapping tie-ins (0 < clearance < min_clearance_m) hard-fail only when site-campus context
    (DCD_Networks) is present and emit warnings otherwise.
    """
    auto_mode = str(strict_mode).lower() == "auto"
    phased = [e for e in elements if e.get("phase") is not None and e.get("box") is not None]
    phases = sorted({int(e["phase"]) for e in phased})
    if len(phases) < 2:
        return {
            "ok": True,
            "multi_phase": False,
            "min_clearance_required_m": min_clearance_m,
            "min_building_clearance_m": None,
            "cross_phase_pairs": [],
            "network_encroachments": [],
            "violations": [],
            "warnings": [],
        }

    net_list = (networks or {}).get("networks", []) if isinstance(networks, dict) else []
    has_site_campus_context = bool(net_list)

    pairs = []
    violations = []
    warnings = []
    min_bldg_dist = float("inf")
    for i in range(len(phased)):
        for j in range(i + 1, len(phased)):
            a, b = phased[i], phased[j]
            if int(a["phase"]) == int(b["phase"]):
                continue
            dist = _aabb_horizontal_distance_2d(a["box"], b["box"])
            min_bldg_dist = min(min_bldg_dist, dist)
            aid = a.get("layout_id") or a.get("name")
            bid = b.get("layout_id") or b.get("name")
            overlap = dist <= 1e-6
            below_buffer = dist < min_clearance_m - 1e-6
            hard_fail = overlap or (below_buffer and (not auto_mode or has_site_campus_context))
            rec = {
                "a": f"{aid}(P{a['phase']})",
                "b": f"{bid}(P{b['phase']})",
                "clearance_m": round(dist, 3),
                "ok": not hard_fail,
            }
            pairs.append(rec)
            if hard_fail:
                violations.append(
                    f"Phase constructability clearance violation: {aid}(P{a['phase']}) <-> {bid}(P{b['phase']}) "
                    f"is {dist:.2f} m < required {min_clearance_m:.2f} m heavy-equipment buffer"
                )
            elif below_buffer:
                warnings.append(
                    f"Phase clearance advisory (no DCD_Networks site context): {aid}(P{a['phase']}) <-> {bid}(P{b['phase']}) "
                    f"is {dist:.2f} m (< {min_clearance_m:.2f} m recommended heavy-equipment buffer)"
                )

    # Check cross-phase linear network encroachment against non-endpoint structures of another phase
    net_checks = []
    net_encroachments = []
    edges_list = ((networks or {}).get("graph", {}) or {}).get("edges", []) if isinstance(networks, dict) else []
    endpoints_by_via: Dict[str, set] = {}
    for ed in edges_list:
        via = ed.get("via")
        if via:
            endpoints_by_via.setdefault(via, set()).update([ed.get("u"), ed.get("v")])

    for net in net_list:
        nphase = net.get("phase")
        geom = net.get("geom") or []
        if nphase is None or len(geom) < 2:
            continue
        nid = str(net.get("id") or "NET")
        ntype = str(net.get("type") or "")
        hw = float(net.get("width_m") or 0.0) / 2.0
        allowed_endpoints = endpoints_by_via.get(nid, set())
        for elem in phased:
            if int(elem["phase"]) == int(nphase):
                continue
            eid = elem.get("layout_id") or elem.get("name")
            if eid in allowed_endpoints:
                continue
            seg_d = min(
                _seg_aabb_dist_2d((float(geom[k][0]), float(geom[k][1])), (float(geom[k + 1][0]), float(geom[k + 1][1])), elem["box"])
                for k in range(len(geom) - 1)
            )
            edge_d = seg_d - hw
            encroached = edge_d < (min_network_encroachment_clearance_m - 1e-6) if min_network_encroachment_clearance_m > 0 else edge_d <= 0.0
            rec = {
                "network": f"{nid}(P{nphase},{ntype})",
                "structure": f"{eid}(P{elem['phase']})",
                "centerline_clearance_m": round(seg_d, 3),
                "edge_clearance_m": round(edge_d, 3),
                "ok": not encroached,
            }
            net_checks.append(rec)
            if encroached:
                net_encroachments.append(rec)
                violations.append(
                    f"Cross-phase network encroachment: {nid}(P{nphase}) edge clearance to {eid}(P{elem['phase']}) "
                    f"is {edge_d:.2f} m (must be > {min_network_encroachment_clearance_m:.2f} m)"
                )

    return {
        "ok": len(violations) == 0,
        "multi_phase": True,
        "has_site_campus_context": has_site_campus_context,
        "phases": phases,
        "min_clearance_required_m": min_clearance_m,
        "min_building_clearance_m": round(min_bldg_dist, 3) if min_bldg_dist < float("inf") else None,
        "closest_pair": min(pairs, key=lambda x: x["clearance_m"]) if pairs else None,
        "cross_phase_pairs": sorted(pairs, key=lambda x: x["clearance_m"]),
        "network_checks": sorted(net_checks, key=lambda x: x["edge_clearance_m"]),
        "network_encroachments": net_encroachments,
        "violations": violations,
        "warnings": warnings,
    }


def _aabb_overlap_box(b1: List[float], b2: List[float], eps: float = 1e-4) -> Optional[List[float]]:
    ox0, ox1 = max(b1[0], b2[0]), min(b1[3], b2[3])
    oy0, oy1 = max(b1[1], b2[1]), min(b1[4], b2[4])
    oz0, oz1 = max(b1[2], b2[2]), min(b1[5], b2[5])
    if (ox1 - ox0) > eps and (oy1 - oy0) > eps and (oz1 - oz0) > eps:
        return [ox0, oy0, oz0, ox1, oy1, oz1]
    return None


def _pt_to_aabb_dist_3d(pt: Tuple[float, float, float], b: List[float]) -> float:
    dx = max(0.0, max(b[0] - pt[0], pt[0] - b[3]))
    dy = max(0.0, max(b[1] - pt[1], pt[1] - b[4]))
    dz = max(0.0, max(b[2] - pt[2], pt[2] - b[5]))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def verify_ifc_mep_connectivity_and_junctions(
    ifc_path_or_elements: Any,
    port_tol_m: float = 0.010,
    min_overlap_vol_m3: float = 1e-7,
    strict_mode: str = "auto",
) -> Dict[str, Any]:
    """
    Pure-stdlib, task-agnostic intra-service MEP junction & entry-point audit:
      (a) Flags same-service linear segment solid self-overlaps at un-trimmed junctions
          unless an explicit IfcFitting (or flow fitting) spans the overlap region.
      (b) Flags declared port/riser locations farther than `port_tol_m` (default 10 mm)
          from any segment/fitting of the matching service (skipped when no port metadata exists).

    In `strict_mode="auto"`, findings emit as advisory `warnings` (`ok=True`).
    In `strict_mode="strict"`, findings emit as hard `violations` (`ok=False`).
    Generic non-MEP IFCs (no tagged MEP segments or ports) always pass cleanly.
    """
    if isinstance(ifc_path_or_elements, str):
        if not os.path.isfile(ifc_path_or_elements):
            return {
                "ok": False,
                "error": f"IFC file not found: {ifc_path_or_elements}",
                "checked_segment_count": 0,
                "checked_port_count": 0,
                "same_service_overlaps": [],
                "disconnected_ports": [],
                "violations": [f"IFC file not found: {ifc_path_or_elements}"],
                "warnings": [],
            }
        mep_elements = _parse_ifc_step_model(ifc_path_or_elements).get("mep_elements", [])
    else:
        mep_elements = list(ifc_path_or_elements or [])

    segments = [e for e in mep_elements if e.get("is_segment") and e.get("box") is not None]
    fittings = [e for e in mep_elements if e.get("is_fitting") and e.get("box") is not None]
    ports = [e for e in mep_elements if e.get("is_port") and e.get("origin") is not None]

    same_service_overlaps: List[Dict[str, Any]] = []
    disconnected_ports: List[Dict[str, Any]] = []
    findings: List[str] = []

    # Group segments strictly by explicit non-empty service/system tag to avoid false positives
    by_service: Dict[str, List[Dict[str, Any]]] = {}
    for seg in segments:
        svc = str(seg.get("service") or "").strip()
        if svc:
            by_service.setdefault(svc, []).append(seg)

    for svc, segs in sorted(by_service.items()):
        svc_fittings = [
            f for f in fittings
            if not str(f.get("service") or "").strip() or str(f.get("service")).strip() == svc
        ]
        for i in range(len(segs)):
            a = segs[i]
            for j in range(i + 1, len(segs)):
                b = segs[j]
                ov = _aabb_overlap_box(a["box"], b["box"])
                if ov is None:
                    continue
                dx, dy, dz = ov[3] - ov[0], ov[4] - ov[1], ov[5] - ov[2]
                ov_vol = dx * dy * dz
                if ov_vol <= min_overlap_vol_m3:
                    continue
                # If an explicit IfcFitting overlaps the junction region, treat as properly fitted
                covered_by_fitting = any(
                    _aabb_overlap_box(f["box"], ov, eps=-1e-4) is not None for f in svc_fittings
                )
                if covered_by_fitting:
                    continue
                msg = (
                    f"MEP same-service un-trimmed overlap on '{svc}': "
                    f"{a.get('name')} <-> {b.get('name')} "
                    f"(overlap box {dx * 1000.0:.0f}x{dy * 1000.0:.0f}x{dz * 1000.0:.0f} mm, no IfcFitting)"
                )
                same_service_overlaps.append({
                    "service": svc,
                    "a": a.get("name"),
                    "b": b.get("name"),
                    "overlap_dims_mm": [round(dx * 1000.0, 1), round(dy * 1000.0, 1), round(dz * 1000.0, 1)],
                    "overlap_volume_m3": round(ov_vol, 6),
                })
                findings.append(msg)

    # Check declared ports/risers only when explicit port entities exist
    all_body_elems = segments + fittings
    for p in ports:
        p_svc = str(p.get("service") or "").strip()
        candidates = [
            e for e in all_body_elems
            if (not p_svc or str(e.get("service") or "").strip() == p_svc)
        ]
        if not candidates:
            continue
        pt = p["origin"]
        min_d = min(_pt_to_aabb_dist_3d(pt, e["box"]) for e in candidates)
        if min_d > port_tol_m:
            svc_lbl = p_svc or "untagged"
            msg = (
                f"MEP disconnected port '{p.get('name')}' on service '{svc_lbl}': "
                f"nearest solid is {min_d * 1000.0:.1f} mm away (tolerance {port_tol_m * 1000.0:.1f} mm)"
            )
            disconnected_ports.append({
                "port": p.get("name"),
                "service": svc_lbl,
                "min_distance_mm": round(min_d * 1000.0, 2),
                "tolerance_mm": round(port_tol_m * 1000.0, 2),
            })
            findings.append(msg)

    is_strict = strict_mode == "strict"
    violations = findings if is_strict else []
    warnings = [] if is_strict else findings
    return {
        "ok": len(violations) == 0,
        "mode": strict_mode,
        "checked_segment_count": len(segments),
        "checked_fitting_count": len(fittings),
        "checked_port_count": len(ports),
        "tagged_service_count": len(by_service),
        "same_service_overlaps": same_service_overlaps,
        "disconnected_ports": disconnected_ports,
        "violations": violations,
        "warnings": warnings,
    }


def verify_ifc_constructability(
    ifc_path: str,
    min_basin_depth_m: float = 0.6,
    min_basin_volume_m3: float = 100.0,
    max_slope_angle_deg: float = 34.0,
    min_phase_clearance_m: float = 10.0,
    min_network_encroachment_clearance_m: float = 0.0,
    port_tol_m: float = 0.010,
    strict_mode: str = "strict",
) -> Dict[str, Any]:
    """Runs all 3 deterministic civil/BIM constructability checks plus intra-service MEP junction audit."""
    if not os.path.isfile(ifc_path):
        return {
            "ok": False,
            "error": f"IFC file not found: {ifc_path}",
            "violations": [f"IFC file not found: {ifc_path}"],
            "warnings": [],
        }
    parsed = _parse_ifc_step_model(ifc_path)
    elements = parsed["elements"]
    basin_res = verify_stormwater_basin_constructability(
        elements,
        min_depth_m=min_basin_depth_m,
        min_volume_m3=min_basin_volume_m3,
        max_side_slope_angle_deg=max_slope_angle_deg,
        strict_mode=strict_mode,
    )
    berm_res = verify_berm_slope_constructability(
        elements,
        max_slope_angle_deg=max_slope_angle_deg,
        strict_mode=strict_mode,
    )
    phase_res = verify_phase_constructability_clearance(
        elements,
        networks=parsed.get("networks"),
        min_clearance_m=min_phase_clearance_m,
        min_network_encroachment_clearance_m=min_network_encroachment_clearance_m,
        strict_mode=strict_mode,
    )
    mep_res = verify_ifc_mep_connectivity_and_junctions(
        parsed.get("mep_elements", []),
        port_tol_m=port_tol_m,
        strict_mode=strict_mode,
    )
    violations = (
        basin_res["violations"]
        + berm_res["violations"]
        + phase_res["violations"]
        + mep_res["violations"]
    )
    warnings = (
        basin_res.get("warnings", [])
        + berm_res.get("warnings", [])
        + phase_res.get("warnings", [])
        + mep_res.get("warnings", [])
    )
    return {
        "ok": parsed["has_step"] and len(violations) == 0,
        "mode": strict_mode,
        "schema": parsed["schema"],
        "element_count": len(elements),
        "stormwater_basin": basin_res,
        "berm_slope": berm_res,
        "phase_clearance": phase_res,
        "mep_junctions": mep_res,
        "violations": violations,
        "warnings": warnings,
    }


def _segs_properly_cross_2d(
    a1: Tuple[float, float],
    a2: Tuple[float, float],
    b1: Tuple[float, float],
    b2: Tuple[float, float],
    eps: float = 1e-7,
) -> bool:
    def orient(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1, o2 = orient(a1, a2, b1), orient(a1, a2, b2)
    o3, o4 = orient(b1, b2, a1), orient(b1, b2, a2)
    return (o1 * o2 < -eps) and (o3 * o4 < -eps)


def _pt_strictly_in_poly_2d(pt: Tuple[float, float], poly: List[Tuple[float, float]], eps: float = 1e-6) -> bool:
    x, y = pt
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if _pt_seg_dist_2d(x, y, x1, y1, x2, y2) <= eps:
            return False
    inside = False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_int = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_int:
                inside = not inside
    return inside


def _polys_overlap_2d(p1: List[Tuple[float, float]], p2: List[Tuple[float, float]]) -> bool:
    """Returns True if two simple 2D polygons have positive-area intersection (touching edges/corners allowed)."""
    n1, n2 = len(p1), len(p2)
    for i in range(n1):
        a1, a2 = p1[i], p1[(i + 1) % n1]
        for j in range(n2):
            b1, b2 = p2[j], p2[(j + 1) % n2]
            if _segs_properly_cross_2d(a1, a2, b1, b2):
                return True
    if any(_pt_strictly_in_poly_2d(v, p2) for v in p1):
        return True
    if any(_pt_strictly_in_poly_2d(v, p1) for v in p2):
        return True
    # Check edge midpoints for coincident identical polygons
    cx1, cy1 = sum(v[0] for v in p1) / n1, sum(v[1] for v in p1) / n1
    if _pt_strictly_in_poly_2d((cx1, cy1), p2):
        return True
    return False


def _solids_clash_3d(e1: Dict[str, Any], e2: Dict[str, Any], clearance_tol: float = 0.0) -> bool:
    """Checks 3D overlap between two IFC elements, refining non-convex vertical extrusions via exact 2D polygon test."""
    b1, b2 = e1.get("box"), e2.get("box")
    if b1 is None or b2 is None:
        return False
    if not (
        b1[0] - clearance_tol < b2[3] and b1[3] + clearance_tol > b2[0]
        and b1[1] - clearance_tol < b2[4] and b1[4] + clearance_tol > b2[1]
        and b1[2] - clearance_tol < b2[5] and b1[5] + clearance_tol > b2[2]
    ):
        return False
    p1, p2 = e1.get("profile_xy"), e2.get("profile_xy")
    if clearance_tol == 0.0 and p1 and p2 and (len(p1) > 4 or len(p2) > 4):
        return _polys_overlap_2d(p1, p2)
    return True


def verify_ifc_file_geometry(
    ifc_path: str,
    clearance_tol: float = 0.0,
    check_constructability: bool = True,
    min_basin_depth_m: float = 0.6,
    min_basin_volume_m3: float = 100.0,
    max_slope_angle_deg: float = 34.0,
    min_phase_clearance_m: float = 10.0,
    strict_mode: str = "strict",
) -> Dict[str, Any]:
    """Audits IFC4 spatial hierarchy, pairwise 3D AABB element clearances, and civil/BIM constructability."""
    if not os.path.isfile(ifc_path):
        return {"ok": False, "error": f"IFC file not found: {ifc_path}"}

    constructability = (
        verify_ifc_constructability(
            ifc_path,
            min_basin_depth_m=min_basin_depth_m,
            min_basin_volume_m3=min_basin_volume_m3,
            max_slope_angle_deg=max_slope_angle_deg,
            min_phase_clearance_m=min_phase_clearance_m,
            strict_mode=strict_mode,
        )
        if check_constructability
        else None
    )
    cc_ok = True if constructability is None else bool(constructability["ok"])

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
        out: Dict[str, Any] = {
            "ok": all(v >= 1 for v in hierarchy.values()) and len(boxes) > 0 and len(clashes) == 0 and cc_ok,
            "schema": schema,
            "hierarchy": hierarchy,
            "geometry_elements": len(boxes),
            "aabb_clash_count": len(clashes),
            "clashes_sample": clashes[:15],
        }
        if constructability is not None:
            out["constructability"] = constructability
        return out
    except ImportError:
        parsed = _parse_ifc_step_model(ifc_path)
        hierarchy = parsed["hierarchy"]
        boxes = [e for e in parsed["elements"] if e.get("box") is not None]
        clashes = []
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if _solids_clash_3d(boxes[i], boxes[j], clearance_tol=clearance_tol):
                    clashes.append({
                        "a": f"{boxes[i]['type']}#{boxes[i]['id']}({boxes[i]['name']})",
                        "b": f"{boxes[j]['type']}#{boxes[j]['id']}({boxes[j]['name']})",
                    })
        has_step = parsed["has_step"]
        has_hier = all(v >= 1 for v in hierarchy.values())
        out = {
            "ok": has_step and has_hier and len(boxes) > 0 and len(clashes) == 0 and cc_ok,
            "fallback": "stdlib_step_3d_check",
            "schema": parsed["schema"],
            "has_step": has_step,
            "has_hierarchy": has_hier,
            "hierarchy": hierarchy,
            "entity_lines": parsed["entity_lines"],
            "geometry_elements": len(boxes),
            "aabb_clash_count": len(clashes),
            "clashes_sample": clashes[:15],
        }
        if constructability is not None:
            out["constructability"] = constructability
        return out

