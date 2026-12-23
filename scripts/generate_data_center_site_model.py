#!/usr/bin/env python3
"""
Regenerates the constructable IFC4 BIM model for `data-center-site-model` (DCBim p6_002).

Fixes the three real-world civil/BIM constructability defects flagged during 3D BIM review:
  1. Stormwater Retention Basin (RET):
     Replaces the 0.3m vertical flat slab with a watertight recessed open-top trapezoidal
     IfcFacetedBrep basin (rim z=0.0, invert z=-2.0m, outer bottom z=-2.3m, 3H:1V = 18.43 deg
     side slopes, exact interior storage volume ~2,445 m3).
  2. 5.4m Landscape Berm (BRM):
     Replaces the 90-deg vertical-walled rectangular block with a watertight sloped trapezoidal
     IfcFacetedBrep earthwork berm (2H:1V = 26.57 deg side slopes, 59.0x31.0m base footprint,
     37.4x9.4m crest at z=5.4m) verified via exact 3D mesh raycasting to screen GEN from R2.
  3. Phase 1 / Phase 2 Constructability & Heavy Equipment Clearance:
     Shifts Phase 2 Data Hall (DH_P2) west to provide a 20.0 m unobstructed construction
     corridor / heavy-equipment buffer from Phase 1 Data Hall (DH_P1) (up from 5.0 m), while
     maintaining all 17 DCBim p6_002 binding rules, Phase 1 standalone compliance, and
     weighted cost below the 473.0 cap (and below the 454.7 reference cost).
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
import ple_physics_verifier as pv  # noqa: E402

DEFAULT_OUT = (
    REPO_ROOT
    / "artifacts"
    / "data-center-site-model"
    / "files"
    / "app"
    / "files"
    / "frontier__DCBim__p6_002"
    / "submission"
    / "model.ifc"
)

# Authoritative p6_002 site data (from DCBim agent_view.json)
SITE = {
    "parcel": [(0.0, 0.0), (320.0, 0.0), (320.0, 280.0), (0.0, 280.0)],
    "frontage_y": 0.0,
    "receptors": {"R1": (-25.0, 140.0), "R2": (160.0, -30.0)},
    "poi": (320.0, 195.0),
    "wetlands": {
        "WET1": [(15.0, 100.0), (150.0, 90.0), (160.0, 170.0), (25.0, 180.0)],
        "WET2": [(200.0, 60.0), (320.0, 55.0), (320.0, 150.0), (205.0, 160.0)],
    },
    "wetland_buffer_m": 8.0,
    "sound_power_db": {"DH_P1": 83.5, "DH_P2": 83.5, "GEN": 106.0, "CTP": 100.0},
    "noise_limit_db": 42.35,
    "cost_cap_p1": 314.0,
    "cost_cap_full": 473.0,
    "cost_ref_full": 454.7,
    "max_coverage_pct": 15.1,
    "min_retention_pct_of_impervious": 11.8,
}

# Valid deterministic 22-char IFC4 GlobalId generator (64-char IFC base64 alphabet)
_IFC_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def _guid(seed: int) -> str:
    # Deterministic, unique, valid 22-char IFC GlobalId (first char in '0'..'3')
    chars = [_IFC_B64[seed % 4]]
    x = (seed * 6364136223846793005 + 1442695040888963407) & ((1 << 128) - 1)
    for i in range(1, 22):
        x = (x * 1103515245 + 12345 + seed * (i + 7)) & 0xFFFFFFFFFFFFFFFF
        chars.append(_IFC_B64[(x >> 16) % 64])
    return "".join(chars)


def _fmt(v: float) -> str:
    s = f"{round(float(v), 4):.4f}".rstrip("0")
    if s in ("-0.", "-0"):
        return "0."
    return s


def _make_trapezoid_frustum_faces(
    x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, run_h: float
) -> List[List[Tuple[float, float, float]]]:
    """Outward-oriented watertight 6-face trapezoidal frustum (8 vertices)."""
    tx0, tx1 = x0 + run_h, x1 - run_h
    ty0, ty1 = y0 + run_h, y1 - run_h
    if tx1 <= tx0 or ty1 <= ty0:
        raise ValueError(f"Frustum crest collapsed for run_h={run_h}")
    b = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]
    t = [(tx0, ty0, z1), (tx1, ty0, z1), (tx1, ty1, z1), (tx0, ty1, z1)]
    faces = [
        [b[0], b[3], b[2], b[1]],  # bottom (-Z)
        [t[0], t[1], t[2], t[3]],  # top (+Z)
        [b[0], b[1], t[1], t[0]],  # south
        [b[1], b[2], t[2], t[1]],  # east
        [b[2], b[3], t[3], t[2]],  # north
        [b[3], b[0], t[0], t[3]],  # west
    ]
    assert pv._signed_mesh_volume(faces) > 0, "Frustum winding must be outward (+volume)"
    return faces


def _make_recessed_basin_shell_faces(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    rim_z: float,
    inner_floor_z: float,
    outer_floor_z: float,
    rim_band_m: float,
    slope_hv: float,
) -> List[List[Tuple[float, float, float]]]:
    """
    Outward-oriented watertight 14-face recessed open-top trapezoidal stormwater basin shell (16 vertices).
    Outer perimeter at z=rim_z is [x0, x1] x [y0, y1]. Both inner and outer banks slope at `slope_hv` H:1V.
    """
    depth_in = rim_z - inner_floor_z
    depth_out = rim_z - outer_floor_z
    run_in = depth_in * slope_hv
    run_out = depth_out * slope_hv

    # 4 concentric rectangular rings (CCW order viewed from +Z):
    def rect(inset: float, z: float) -> List[Tuple[float, float, float]]:
        return [
            (x0 + inset, y0 + inset, z),
            (x1 - inset, y0 + inset, z),
            (x1 - inset, y1 - inset, z),
            (x0 + inset, y1 - inset, z),
        ]

    # Verify non-intersection between inner shell and outer shell
    if rim_band_m <= 0.0:
        raise ValueError("rim_band_m must be > 0")
    if outer_floor_z >= inner_floor_z:
        raise ValueError("outer_floor_z must be strictly below inner_floor_z")
    # At z = inner_floor_z, outer slope inset is depth_in * slope_hv; inner slope inset is rim_band_m + depth_in * slope_hv
    # Horizontal liner thickness = rim_band_m everywhere for z in [inner_floor_z, rim_z].
    in_bot_inset = rim_band_m + run_in
    out_bot_inset = run_out
    if (x1 - x0) <= 2.0 * in_bot_inset or (y1 - y0) <= 2.0 * in_bot_inset:
        raise ValueError("Inner basin floor collapsed; reduce slope or depth or increase footprint")
    if out_bot_inset >= in_bot_inset:
        raise ValueError("Outer shell bottom must lie outside inner floor to avoid self-intersection")

    r_out_top = rect(0.0, rim_z)
    r_in_top = rect(rim_band_m, rim_z)
    r_in_bot = rect(in_bot_inset, inner_floor_z)
    r_out_bot = rect(out_bot_inset, outer_floor_z)

    faces: List[List[Tuple[float, float, float]]] = []
    for i in range(4):
        j = (i + 1) % 4
        # Rim band (normal +Z)
        faces.append([r_out_top[i], r_out_top[j], r_in_top[j], r_in_top[i]])
        # Inner sloped wall (solid normal points INWARD into cavity, i.e., upward +Z component)
        faces.append([r_in_top[i], r_in_top[j], r_in_bot[j], r_in_bot[i]])
        # Outer sloped wall (solid normal points OUTWARD from shell, i.e., downward -Z component)
        faces.append([r_out_bot[i], r_out_bot[j], r_out_top[j], r_out_top[i]])
    # Inner floor (solid normal +Z, facing up into open cavity)
    faces.append([r_in_bot[0], r_in_bot[1], r_in_bot[2], r_in_bot[3]])
    # Outer floor (solid normal -Z, facing down into subgrade)
    faces.append([r_out_bot[0], r_out_bot[3], r_out_bot[2], r_out_bot[1]])

    assert pv._signed_mesh_volume(faces) > 0, "Basin shell winding must be outward (+volume)"
    return faces


class StepBuilder:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self._id = 0
        self._g = 100

    def add(self, expr: str) -> int:
        self._id += 1
        self.lines.append(f"#{self._id}={expr};")
        return self._id

    def guid(self) -> str:
        self._g += 1
        return _guid(self._g)

    def add_point3(self, pt: Tuple[float, float, float]) -> int:
        return self.add(f"IFCCARTESIANPOINT(({_fmt(pt[0])},{_fmt(pt[1])},{_fmt(pt[2])}))")

    def add_point2(self, pt: Tuple[float, float]) -> int:
        return self.add(f"IFCCARTESIANPOINT(({_fmt(pt[0])},{_fmt(pt[1])}))")

    def add_extruded_rect(
        self, subctx: int, x0: float, x1: float, y0: float, y1: float, z0: float, height: float
    ) -> int:
        p1 = self.add_point2((x0, y0))
        p2 = self.add_point2((x1, y0))
        p3 = self.add_point2((x1, y1))
        p4 = self.add_point2((x0, y1))
        poly = self.add(f"IFCPOLYLINE((#{p1},#{p2},#{p3},#{p4},#{p1}))")
        prof = self.add(f"IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#{poly})")
        orig = self.add_point3((0.0, 0.0, z0))
        zdir = self.add("IFCDIRECTION((0.,0.,1.))")
        xdir = self.add("IFCDIRECTION((1.,0.,0.))")
        ax = self.add(f"IFCAXIS2PLACEMENT3D(#{orig},#{zdir},#{xdir})")
        edir = self.add("IFCDIRECTION((0.,0.,1.))")
        solid = self.add(f"IFCEXTRUDEDAREASOLID(#{prof},#{ax},#{edir},{_fmt(height)})")
        rep = self.add(f"IFCSHAPEREPRESENTATION(#{subctx},'Body','SweptSolid',(#{solid}))")
        return self.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))")

    def add_faceted_brep(
        self, subctx: int, faces: List[List[Tuple[float, float, float]]]
    ) -> int:
        pt_cache: Dict[Tuple[float, float, float], int] = {}

        def pid(pt: Tuple[float, float, float]) -> int:
            key = (round(pt[0], 5), round(pt[1], 5), round(pt[2], 5))
            if key not in pt_cache:
                pt_cache[key] = self.add_point3(key)
            return pt_cache[key]

        face_ids: List[int] = []
        for f in faces:
            loop_pts = ",".join(f"#{pid(p)}" for p in f)
            loop = self.add(f"IFCPOLYLOOP(({loop_pts}))")
            bound = self.add(f"IFCFACEOUTERBOUND(#{loop},.T.)")
            face_ids.append(self.add(f"IFCFACE((#{bound}))"))
        shell = self.add(f"IFCCLOSEDSHELL(({','.join(f'#{fid}' for fid in face_ids)}))")
        brep = self.add(f"IFCFACETEDBREP(#{shell})")
        rep = self.add(f"IFCSHAPEREPRESENTATION(#{subctx},'Body','Brep',(#{brep}))")
        return self.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))")

    def add_pset(self, target_id: int, pset_name: str, props: List[Tuple[str, str, Any]]) -> None:
        pids = []
        for key, kind, val in props:
            if kind == "label":
                esc = str(val).replace("'", "''")
                expr = f"IFCLABEL('{esc}')"
            elif kind == "int":
                expr = f"IFCINTEGER({int(val)})"
            elif kind == "real":
                expr = f"IFCREAL({_fmt(float(val))})"
            else:
                raise ValueError(f"Unsupported prop kind: {kind}")
            pids.append(self.add(f"IFCPROPERTYSINGLEVALUE('{key}',$,{expr},$)"))
        pset = self.add(f"IFCPROPERTYSET('{self.guid()}',$,'{pset_name}',$,({','.join(f'#{p}' for p in pids)}))")
        self.add(f"IFCRELDEFINESBYPROPERTIES('{self.guid()}',$,$,$,(#{target_id}),#{pset})")

    def render(self) -> str:
        header = [
            "ISO-10303-21;",
            "HEADER;",
            "FILE_DESCRIPTION(('ViewDefinition[DesignTransferView]'),'2;1');",
            "FILE_NAME('submission/model.ifc','2026-12-23T09:00:00+00:00',(''),(''),'ple-submission constructable generator','IfcOpenShell 0.8.5 compatible','None');",
            "FILE_SCHEMA(('IFC4'));",
            "ENDSEC;",
            "DATA;",
        ]
        footer = ["ENDSEC;", "END-ISO-10303-21;", ""]
        return "\n".join(header + self.lines + footer)


def build_site_spec() -> Dict[str, Any]:
    # 1. Berm: 5.4 m tall, 2H:1V side slopes (26.57 deg), 59.0 x 31.0 m base, 37.4 x 9.4 m crest
    brm_x0, brm_x1, brm_y0, brm_y1 = 223.0, 282.0, 208.0, 239.0
    brm_h = 5.4
    brm_slope_hv = 2.0
    brm_run = brm_h * brm_slope_hv  # 10.8 m
    brm_faces = _make_trapezoid_frustum_faces(brm_x0, brm_x1, brm_y0, brm_y1, 0.0, brm_h, brm_run)
    brm_base_area = (brm_x1 - brm_x0) * (brm_y1 - brm_y0)
    brm_crest_area = (brm_x1 - brm_x0 - 2.0 * brm_run) * (brm_y1 - brm_y0 - 2.0 * brm_run)

    # 2. Stormwater Retention Basin: recessed open-top trapezoidal basin, rim z=0.0, floor z=-2.0 m,
    #    outer bottom z=-2.3 m, 1.5 m rim band, 3H:1V side slopes (18.43 deg)
    ret_x0, ret_x1, ret_y0, ret_y1 = 187.0, 252.6, 18.5, 49.0
    ret_rim_z = 0.0
    ret_in_z = -2.0
    ret_out_z = -2.3
    ret_rim_band = 1.5
    ret_slope_hv = 3.0
    ret_faces = _make_recessed_basin_shell_faces(
        ret_x0, ret_x1, ret_y0, ret_y1, ret_rim_z, ret_in_z, ret_out_z, ret_rim_band, ret_slope_hv
    )
    ret_outer_area = (ret_x1 - ret_x0) * (ret_y1 - ret_y0)
    ret_in_top_w = (ret_x1 - ret_x0) - 2.0 * ret_rim_band
    ret_in_top_l = (ret_y1 - ret_y0) - 2.0 * ret_rim_band
    ret_in_bot_w = ret_in_top_w - 2.0 * (ret_rim_z - ret_in_z) * ret_slope_hv
    ret_in_bot_l = ret_in_top_l - 2.0 * (ret_rim_z - ret_in_z) * ret_slope_hv
    ret_in_top_area = ret_in_top_w * ret_in_top_l
    ret_in_bot_area = ret_in_bot_w * ret_in_bot_l
    ret_storage_vol = (2.0 / 3.0) * (
        ret_in_top_area + ret_in_bot_area + math.sqrt(ret_in_top_area * ret_in_bot_area)
    )

    # 3. Buildings (DH_P2 shifted west to [26.0, 91.0] => 20.0 m Phase 1/2 heavy-equipment corridor from DH_P1 [111.0, 176.0])
    buildings = [
        {
            "id": "DH_P1", "type": "data_hall", "phase": 1,
            "bounds": (111.0, 176.0, 192.0, 261.4, 0.0, 10.0),
            "height_attr": 10.0, "storeys": [0.0, 5.0], "gfa": 9022.0,
            "kind": "rect",
        },
        {
            "id": "DH_P2", "type": "data_hall", "phase": 2,
            "bounds": (26.0, 91.0, 192.0, 261.4, 0.0, 10.0),
            "height_attr": 10.0, "storeys": [0.0, 5.0], "gfa": 9022.0,
            "kind": "rect",
        },
        {
            "id": "SUB", "type": "substation", "phase": 1,
            "bounds": (186.0, 211.0, 179.8, 220.0, 0.0, 5.2),
            "height_attr": 5.2, "storeys": [0.0], "gfa": 1005.0,
            "kind": "rect",
        },
        {
            "id": "GEN", "type": "generator_yard", "phase": 1,
            "bounds": (240.0, 266.0, 241.0, 260.5, 0.0, 3.5),
            "height_attr": 3.5, "storeys": [0.0], "gfa": 507.0,
            "kind": "rect",
        },
        {
            "id": "CTP", "type": "cooling_plant", "phase": 1,
            "bounds": (186.0, 211.0, 229.4, 261.5, 0.0, 3.5),
            "height_attr": 3.5, "storeys": [0.0], "gfa": 802.5,
            "kind": "rect",
        },
        {
            "id": "BRM", "type": "berm", "phase": 1,
            "bounds": (brm_x0, brm_x1, brm_y0, brm_y1, 0.0, brm_h),
            "height_attr": brm_h, "storeys": [0.0], "gfa": round(brm_base_area, 2),
            "kind": "brep", "faces": brm_faces,
            "civil_pset": [
                ("StructureClass", "label", "sloped_earthwork_berm"),
                ("SideSlopeRatioHV", "real", brm_slope_hv),
                ("SideSlopeAngleDeg", "real", round(math.degrees(math.atan(1.0 / brm_slope_hv)), 2)),
                ("BaseWidthM", "real", round(brm_y1 - brm_y0, 2)),
                ("TopWidthM", "real", round((brm_y1 - brm_y0) - 2.0 * brm_run, 2)),
                ("BaseAreaM2", "real", round(brm_base_area, 2)),
                ("CrestAreaM2", "real", round(brm_crest_area, 2)),
                ("EarthworkVolumeM3", "real", round(pv._signed_mesh_volume(brm_faces), 2)),
            ],
        },
        {
            "id": "RET", "type": "stormwater_retention", "phase": 1,
            "bounds": (ret_x0, ret_x1, ret_y0, ret_y1, ret_out_z, ret_rim_z),
            "height_attr": 0.0, "storeys": [0.0], "gfa": round(ret_outer_area, 2),
            "kind": "brep", "faces": ret_faces,
            "civil_pset": [
                ("StructureClass", "label", "recessed_trapezoidal_basin"),
                ("ExcavationDepthM", "real", round(ret_rim_z - ret_in_z, 2)),
                ("RimElevationM", "real", ret_rim_z),
                ("InvertElevationM", "real", ret_in_z),
                ("SideSlopeRatioHV", "real", ret_slope_hv),
                ("SideSlopeAngleDeg", "real", round(math.degrees(math.atan(1.0 / ret_slope_hv)), 2)),
                ("TopOpeningAreaM2", "real", round(ret_in_top_area, 2)),
                ("BottomFloorAreaM2", "real", round(ret_in_bot_area, 2)),
                ("StorageVolumeM3", "real", round(ret_storage_vol, 2)),
            ],
        },
    ]

    # Networks:
    # - RD_TRUNK: south frontage (181, 0.5) north through wetland corridor to (181, 187.0)
    # - RD_NORTH: clears SUB/CTP (west edge x=215 > 211), clears BRM (east edge x=221 < 223, south edge y=241 > 239),
    #             and stops cleanly at x=228 (12m from GEN, <=18m Schedule C; east edge 231 < 240, zero overlap!)
    # - RD_WEST:  Phase 2 road from (181, 187) to (108, 187) => 17.0 m from DH_P2 (<=18m Schedule C), 9.5 m north of WET1!
    # - MV_UTIL:  POI (319.5, 195) -> SUB (198.5, 199.9) -> bus stub (196.002, 200.001) [123.60 m >= c2c 121.60 m]
    # - MV_P1:    SUB (198.5, 199.9) -> DH_P1 (143.5, 226.7) -> (141.253, 227.795) [63.68 m >= c2c 61.18 m]
    # - MV_P2:    starts 1.5 m outside SUB (184.5, 206.7), routes south of DH_P1 at y=180.5 (11.5 m clear of DH_P1!),
    #             enters DH_P2 to (70.0, 210.0) [>= c2c SUB->DH_P2 = 142.5 m]
    networks_payload = {
        "networks": [
            {"id": "RD_TRUNK", "type": "road", "width_m": 6.0, "phase": 1, "geom": [[181.0, 0.5], [181.0, 187.0]]},
            {"id": "RD_NORTH", "type": "road", "width_m": 6.0, "phase": 1, "geom": [[181.0, 187.0], [181.0, 224.5], [218.0, 224.5], [218.0, 244.0], [228.0, 244.0]]},
            {"id": "RD_WEST", "type": "road", "width_m": 6.0, "phase": 2, "geom": [[181.0, 187.0], [108.0, 187.0]]},
            {"id": "MV_UTIL", "type": "mv_power", "width_m": 0.0, "phase": 1, "geom": [[319.5, 195.0], [198.5, 199.9], [196.002, 200.001]]},
            {"id": "MV_P1", "type": "mv_power", "width_m": 0.0, "phase": 1, "geom": [[198.5, 199.9], [143.5, 226.7], [141.253, 227.795]]},
            {"id": "MV_P2", "type": "mv_power", "width_m": 0.0, "phase": 2, "geom": [[184.5, 206.7], [179.0, 180.5], [107.0, 180.5], [64.0, 212.0]]},
        ],
        "graph": {
            "nodes": ["DH_P1", "DH_P2", "SUB", "GEN", "CTP", "BRM", "RET", "POI"],
            "edges": [
                {"u": "POI", "v": "SUB", "type": "utility_feed", "via": "MV_UTIL"},
                {"u": "SUB", "v": "DH_P1", "type": "power_feed", "via": "MV_P1"},
                {"u": "SUB", "v": "DH_P2", "type": "power_feed", "via": "MV_P2"},
            ],
        },
    }
    return {"buildings": buildings, "networks_payload": networks_payload}


def generate_ifc(out_path: Path) -> Dict[str, Any]:
    spec = build_site_spec()
    sb = StepBuilder()
    proj = sb.add(f"IFCPROJECT('{sb.guid()}',$,'dcbim_p6_002',$,$,$,$,(#10),#5)")
    # Reserve unit/context ids in exact order so #5 and #10 match
    assert proj == 1
    u_len = sb.add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    u_area = sb.add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    u_vol = sb.add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    unit_assign = sb.add(f"IFCUNITASSIGNMENT((#{u_area},#{u_vol},#{u_len}))")
    assert unit_assign == 5
    orig = sb.add("IFCCARTESIANPOINT((0.,0.,0.))")
    zdir = sb.add("IFCDIRECTION((0.,0.,1.))")
    xdir = sb.add("IFCDIRECTION((1.,0.,0.))")
    wcs = sb.add(f"IFCAXIS2PLACEMENT3D(#{orig},#{zdir},#{xdir})")
    ctx = sb.add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-05,#{wcs},$)")
    assert ctx == 10
    subctx = sb.add(f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#{ctx},$,.MODEL_VIEW.,$)")
    site = sb.add(f"IFCSITE('{sb.guid()}',$,'SITE_p6_002',$,$,$,$,$,$,$,$,$,$,$)")
    sb.add(f"IFCRELAGGREGATES('{sb.guid()}',$,$,$,#{proj},(#{site}))")

    bldg_ids = []
    for b in spec["buildings"]:
        if b["kind"] == "rect":
            x0, x1, y0, y1, z0, z1 = b["bounds"]
            pds = sb.add_extruded_rect(subctx, x0, x1, y0, y1, z0, z1 - z0)
        else:
            pds = sb.add_faceted_brep(subctx, b["faces"])
        bid = sb.add(f"IFCBUILDING('{sb.guid()}',$,'{b['id']}',$,$,$,#{pds},$,$,$,$,$)")
        bldg_ids.append(bid)
        st_ids = []
        for si, elev in enumerate(b["storeys"], start=1):
            st_ids.append(
                sb.add(f"IFCBUILDINGSTOREY('{sb.guid()}',$,'{b['id']}_S{si}',$,$,$,$,$,$,{_fmt(elev)})")
            )
        sb.add(f"IFCRELAGGREGATES('{sb.guid()}',$,$,$,#{bid},({','.join(f'#{s}' for s in st_ids)}))")
        sb.add_pset(
            bid,
            "DCD_Layout",
            [
                ("LayoutId", "label", b["id"]),
                ("LayoutType", "label", b["type"]),
                ("Phase", "int", b["phase"]),
                ("HeightM", "real", b["height_attr"]),
                ("GrossFloorAreaM2", "real", b["gfa"]),
            ],
        )
        if b.get("civil_pset"):
            sb.add_pset(bid, "Pset_CivilEarthwork", b["civil_pset"])

    sb.add(f"IFCRELAGGREGATES('{sb.guid()}',$,$,$,#{site},({','.join(f'#{b}' for b in bldg_ids)}))")
    net_json = json.dumps(spec["networks_payload"])
    sb.add_pset(site, "DCD_Networks", [("json", "label", net_json)])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(sb.render(), encoding="utf-8", newline="\n")
    return spec


def _ray_tri_hit(p0, p1, a, b, c) -> bool:
    d = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
    e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
    det = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2]
    if abs(det) < 1e-12:
        return False
    inv = 1.0 / det
    s = (p0[0] - a[0], p0[1] - a[1], p0[2] - a[2])
    u = inv * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2])
    if u < -1e-9 or u > 1.0 + 1e-9:
        return False
    q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
    v = inv * (d[0] * q[0] + d[1] * q[1] + d[2] * q[2])
    if v < -1e-9 or u + v > 1.0 + 1e-9:
        return False
    t = inv * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2])
    return 0.0 <= t <= 1.0


def _ray_hits_elem(p0, p1, elem: Dict[str, Any]) -> bool:
    for f in elem["faces"]:
        pts = f["pts"]
        for i in range(1, len(pts) - 1):
            if _ray_tri_hit(p0, p1, pts[0], pts[i], pts[i + 1]):
                return True
    return False


def _seg_seg_dist_2d(a1, a2, b1, b2) -> float:
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on(p, q, r):
        return (
            min(p[0], r[0]) - 1e-9 <= q[0] <= max(p[0], r[0]) + 1e-9
            and min(p[1], r[1]) - 1e-9 <= q[1] <= max(p[1], r[1]) + 1e-9
        )

    o1, o2 = orient(a1, a2, b1), orient(a1, a2, b2)
    o3, o4 = orient(b1, b2, a1), orient(b1, b2, a2)
    if (o1 * o2 < 0 and o3 * o4 < 0) or (o1 == 0 and on(a1, b1, a2)) or (o2 == 0 and on(a1, b2, a2)) or (o3 == 0 and on(b1, a1, b2)) or (o4 == 0 and on(b1, a2, b2)):
        return 0.0
    return min(
        pv._pt_seg_dist_2d(a1[0], a1[1], b1[0], b1[1], b2[0], b2[1]),
        pv._pt_seg_dist_2d(a2[0], a2[1], b1[0], b1[1], b2[0], b2[1]),
        pv._pt_seg_dist_2d(b1[0], b1[1], a1[0], a1[1], a2[0], a2[1]),
        pv._pt_seg_dist_2d(b2[0], b2[1], a1[0], a1[1], a2[0], a2[1]),
    )


def _poly_poly_dist(p1, p2) -> float:
    return min(
        _seg_seg_dist_2d(p1[i], p1[(i + 1) % len(p1)], p2[j], p2[(j + 1) % len(p2)])
        for i in range(len(p1))
        for j in range(len(p2))
    )


def _box_poly(box: List[float]):
    return [(box[0], box[1]), (box[3], box[1]), (box[3], box[4]), (box[0], box[4])]


def _pl_len(geom) -> float:
    return sum(math.hypot(geom[i + 1][0] - geom[i][0], geom[i + 1][1] - geom[i][1]) for i in range(len(geom) - 1))


def verify_all_site_rules(ifc_path: Path) -> Dict[str, Any]:
    """Re-parses the written IFC4 STEP file and verifies all 17 DCBim rules + 3 constructability checks."""
    parsed = pv._parse_ifc_step_model(str(ifc_path))
    by_id = {e["layout_id"]: e for e in parsed["elements"]}
    nets = parsed["networks"]["networks"]
    roads = [n for n in nets if n["type"] == "road"]
    mvs = [n for n in nets if n["type"] == "mv_power"]

    def center(eid: str) -> Tuple[float, float]:
        b = by_id[eid]["box"]
        return (0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]))

    p1_mv = sum(_pl_len(n["geom"]) for n in mvs if n["phase"] == 1)
    p1_rd = sum(_pl_len(n["geom"]) for n in roads if n["phase"] == 1)
    full_mv = sum(_pl_len(n["geom"]) for n in mvs)
    full_rd = sum(_pl_len(n["geom"]) for n in roads)
    cost_p1 = p1_mv + 0.3 * p1_rd
    cost_full = full_mv + 0.3 * full_rd

    # Coverage (excl BRM, RET)
    cov_area = sum(
        (e["box"][3] - e["box"][0]) * (e["box"][4] - e["box"][1])
        for e in parsed["elements"]
        if e["layout_id"] not in ("BRM", "RET")
    )
    max_cov = SITE["max_coverage_pct"] / 100.0 * 320.0 * 280.0
    imp_no_brm = cov_area + full_rd * 6.0
    brm_area = (by_id["BRM"]["box"][3] - by_id["BRM"]["box"][0]) * (by_id["BRM"]["box"][4] - by_id["BRM"]["box"][1])
    imp_with_brm = imp_no_brm + brm_area
    ret_area = (by_id["RET"]["box"][3] - by_id["RET"]["box"][0]) * (by_id["RET"]["box"][4] - by_id["RET"]["box"][1])

    # Setbacks (min 18m except BRM, RET)
    min_sb = min(
        min(e["box"][0], 320.0 - e["box"][3], e["box"][1], 280.0 - e["box"][4])
        for e in parsed["elements"]
        if e["layout_id"] not in ("BRM", "RET")
    )

    # Wetland buffers (min 8m for all buildings and road edges)
    min_wet_bldg = min(
        _poly_poly_dist(_box_poly(e["box"]), wpoly)
        for e in parsed["elements"]
        for wpoly in SITE["wetlands"].values()
    )
    min_wet_road_edge = min(
        min(_seg_seg_dist_2d(r["geom"][i], r["geom"][i + 1], wpoly[j], wpoly[(j + 1) % len(wpoly)]) for i in range(len(r["geom"]) - 1) for j in range(len(wpoly)))
        - float(r["width_m"]) / 2.0
        for r in roads
        for wpoly in SITE["wetlands"].values()
    )

    # Hazard separation GEN -> occupied >= 28m
    gen_sep = min(
        _poly_poly_dist(_box_poly(by_id["GEN"]["box"]), _box_poly(by_id[k]["box"]))
        for k in ("DH_P1", "DH_P2", "SUB", "CTP")
    )

    # Apparatus access <= 18m (centerline distance)
    max_access = max(
        min(pv._seg_aabb_dist_2d(tuple(r["geom"][i]), tuple(r["geom"][i + 1]), by_id[k]["box"]) for r in roads for i in range(len(r["geom"]) - 1))
        for k in ("DH_P1", "DH_P2", "SUB", "GEN", "CTP")
    )

    # Noise using exact 3D triangle mesh raycasting
    noise = {}
    for label, active in [("P1", ["DH_P1", "SUB", "GEN", "CTP", "BRM"]), ("FULL", ["DH_P1", "DH_P2", "SUB", "GEN", "CTP", "BRM"])]:
        noise[label] = {}
        for rid, (rx, ry) in SITE["receptors"].items():
            rpos = (rx, ry, 1.5)
            tot = 0.0
            for sid in active:
                if sid not in SITE["sound_power_db"]:
                    continue
                b = by_id[sid]["box"]
                spos = (0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), max(2.0, b[5]))
                d = math.dist(spos, rpos)
                blk = any(oid != sid and _ray_hits_elem(spos, rpos, by_id[oid]) for oid in active)
                lp = SITE["sound_power_db"][sid] - 20.0 * math.log10(d) - 11.0 - (10.0 if blk else 0.0)
                tot += 10.0 ** (lp / 10.0)
            noise[label][rid] = round(10.0 * math.log10(tot), 2)

    # GEN 3D sightline screening to R1 & R2 at both 1.5m and 1.7m eye height using exact 3D meshes
    gb = by_id["GEN"]["box"]
    gpts = [
        (gb[0], gb[1], 3.5), (gb[3], gb[1], 3.5), (gb[3], gb[4], 3.5), (gb[0], gb[4], 3.5),
        (0.5 * (gb[0] + gb[3]), 0.5 * (gb[1] + gb[4]), 3.5),
        (gb[0], gb[1], 1.7), (gb[3], gb[1], 1.7), (gb[3], gb[4], 1.7), (gb[0], gb[4], 1.7),
    ]
    gen_screened = True
    for rid, (rx, ry) in SITE["receptors"].items():
        for rz in (1.5, 1.7):
            for gp in gpts:
                if not any(_ray_hits_elem(gp, (rx, ry, rz), by_id[oid]) for oid in ("DH_P1", "SUB", "CTP", "BRM")):
                    gen_screened = False

    # Cable lengths >= c2c distances
    c2c_util = math.dist(SITE["poi"], center("SUB"))
    c2c_p1 = math.dist(center("SUB"), center("DH_P1"))
    c2c_p2 = math.dist(center("SUB"), center("DH_P2"))
    mv_lens = {n["id"]: round(_pl_len(n["geom"]), 2) for n in mvs}

    # Height / storey checks
    max_bldg_h = max(e["box"][5] for e in parsed["elements"] if e["layout_id"] not in ("BRM", "RET"))
    ret_max_z = by_id["RET"]["box"][5]
    dh_f2f = (by_id["DH_P1"]["box"][5] - by_id["DH_P1"]["box"][2]) / len(by_id["DH_P1"]["storeys"])

    # Verifier geometry + constructability
    geom_res = pv.verify_ifc_file_geometry(str(ifc_path))

    # Build formal constraint ledger
    ledger = [
        {"id": "site_setback_18m", "kind": "hard", "value": round(min_sb, 2), "op": ">=", "limit": 18.0},
        {"id": "wetland_buffer_bldg_8m", "kind": "hard", "value": round(min_wet_bldg, 2), "op": ">=", "limit": 8.0},
        {"id": "wetland_buffer_road_8m", "kind": "hard", "value": round(min_wet_road_edge, 2), "op": ">=", "limit": 8.0},
        {"id": "coverage_cap_15_1pct", "kind": "hard", "value": round(cov_area, 2), "op": "<=", "limit": round(max_cov, 2)},
        {"id": "retention_area_11_8pct_incl_brm", "kind": "hard", "value": round(ret_area, 2), "op": ">=", "limit": round(0.118 * imp_with_brm, 2)},
        {"id": "gen_hazard_sep_28m", "kind": "hard", "value": round(gen_sep, 2), "op": ">=", "limit": 28.0},
        {"id": "apparatus_access_18m", "kind": "hard", "value": round(max_access, 2), "op": "<=", "limit": 18.0},
        {"id": "noise_p1_r1", "kind": "hard", "value": noise["P1"]["R1"], "op": "<=", "limit": 42.35},
        {"id": "noise_p1_r2", "kind": "hard", "value": noise["P1"]["R2"], "op": "<=", "limit": 42.35},
        {"id": "noise_full_r1", "kind": "hard", "value": noise["FULL"]["R1"], "op": "<=", "limit": 42.35},
        {"id": "noise_full_r2", "kind": "hard", "value": noise["FULL"]["R2"], "op": "<=", "limit": 42.35},
        {"id": "gen_3d_screened_all_corners", "kind": "hard", "passed": gen_screened},
        {"id": "cost_p1_cap_314", "kind": "hard", "value": round(cost_p1, 2), "op": "<=", "limit": 314.0},
        {"id": "cost_full_cap_473", "kind": "hard", "value": round(cost_full, 2), "op": "<=", "limit": 473.0},
        {"id": "mv_util_ge_c2c", "kind": "hard", "value": mv_lens["MV_UTIL"], "op": ">=", "limit": round(c2c_util, 2)},
        {"id": "mv_p1_ge_c2c", "kind": "hard", "value": mv_lens["MV_P1"], "op": ">=", "limit": round(c2c_p1, 2)},
        {"id": "mv_p2_ge_c2c", "kind": "hard", "value": mv_lens["MV_P2"], "op": ">=", "limit": round(c2c_p2, 2)},
        {"id": "bldg_height_cap_13_8m", "kind": "hard", "value": round(max_bldg_h, 2), "op": "<=", "limit": 13.8},
        {"id": "ret_max_z_eq_0", "kind": "hard", "value": round(ret_max_z, 4), "op": "==", "limit": 0.0},
        {"id": "dh_floor_to_floor_3_2_to_5_5", "kind": "hard", "passed": 3.2 <= dh_f2f <= 5.5},
        {"id": "ifc_geom_and_constructability", "kind": "hard", "passed": geom_res["ok"]},
    ]
    ledger_res = pv.verify_constraint_ledger(ledger)
    return {
        "metrics": {
            "cost_p1": round(cost_p1, 2),
            "cost_full": round(cost_full, 2),
            "mv_p1": round(p1_mv, 2),
            "road_p1": round(p1_rd, 2),
            "mv_full": round(full_mv, 2),
            "road_full": round(full_rd, 2),
            "mv_lengths": mv_lens,
            "c2c_distances": {"MV_UTIL": round(c2c_util, 2), "MV_P1": round(c2c_p1, 2), "MV_P2": round(c2c_p2, 2)},
            "coverage_m2": round(cov_area, 2),
            "retention_area_m2": round(ret_area, 2),
            "retention_req_with_brm_m2": round(0.118 * imp_with_brm, 2),
            "min_setback_m": round(min_sb, 2),
            "min_wetland_bldg_m": round(min_wet_bldg, 2),
            "min_wetland_road_edge_m": round(min_wet_road_edge, 2),
            "gen_hazard_sep_m": round(gen_sep, 2),
            "max_apparatus_access_m": round(max_access, 2),
            "noise_db": noise,
            "gen_3d_screened": gen_screened,
        },
        "ledger": ledger_res,
        "ifc_verifier": geom_res,
    }


def main() -> None:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    generate_ifc(out_path)
    report = verify_all_site_rules(out_path)
    print(json.dumps(report, indent=2))
    if report["ledger"]["G"] != 1 or not report["ifc_verifier"]["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
