#!/usr/bin/env python3
"""Unit tests for deterministic civil/BIM constructability checks in ple_physics_verifier.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import ple_physics_verifier as pv  # noqa: E402
from scripts.generate_data_center_site_model import (  # noqa: E402
    _make_recessed_basin_shell_faces,
    _make_trapezoid_frustum_faces,
    generate_ifc,
    verify_all_site_rules,
)


def _make_elem(
    layout_id: str,
    layout_type: str,
    phase: int,
    faces,
) -> dict:
    verts = [p for f in faces for p in f]
    xs, ys, zs = [v[0] for v in verts], [v[1] for v in verts], [v[2] for v in verts]
    face_info = []
    for f in faces:
        nrm, area = pv._face_newell_normal_and_area(f)
        if area < 1e-9:
            continue
        cx = sum(v[0] for v in f) / len(f)
        cy = sum(v[1] for v in f) / len(f)
        cz = sum(v[2] for v in f) / len(f)
        tilt = __import__("math").degrees(__import__("math").acos(max(0.0, min(1.0, abs(nrm[2])))))
        face_info.append({"pts": f, "normal": nrm, "area": area, "centroid": (cx, cy, cz), "tilt_deg": tilt})
    sv = pv._signed_mesh_volume(faces)
    return {
        "id": 1,
        "type": "IFCBUILDING",
        "name": layout_id,
        "layout_id": layout_id,
        "layout_type": layout_type,
        "phase": phase,
        "solid_types": ["IFCFACETEDBREP"],
        "box": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)],
        "faces": face_info,
        "signed_volume_m3": sv,
        "volume_m3": abs(sv),
    }


def _box_faces(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float):
    return _make_trapezoid_frustum_faces(x0, x1, y0, y1, z0, z1, 0.0)


class TestStormwaterBasinConstructability(unittest.TestCase):
    def test_flat_slab_fails(self):
        ret = _make_elem("RET", "stormwater_retention", 1, _box_faces(0, 65.6, 0, 30.5, -0.3, 0.0))
        res = pv.verify_stormwater_basin_constructability([ret])
        self.assertFalse(res["ok"])
        self.assertTrue(res["basins"][0]["is_flat_slab"])
        self.assertAlmostEqual(res["basins"][0]["excavation_depth_m"], 0.3, places=3)
        self.assertGreaterEqual(len(res["violations"]), 2)

    def test_above_grade_zero_depth_fails(self):
        ret = _make_elem("RET", "stormwater_retention", 1, _box_faces(0, 40, 0, 20, 0.0, 1.5))
        res = pv.verify_stormwater_basin_constructability([ret])
        self.assertFalse(res["ok"])
        self.assertEqual(res["basins"][0]["excavation_depth_m"], 0.0)

    def test_recessed_sloped_bowl_passes_with_exact_prismoidal_volume(self):
        faces = _make_recessed_basin_shell_faces(0.0, 65.6, 0.0, 30.5, 0.0, -2.0, -2.3, 1.5, 3.0)
        ret = _make_elem("RET", "stormwater_retention", 1, faces)
        res = pv.verify_stormwater_basin_constructability([ret])
        self.assertTrue(res["ok"], res["violations"])
        b = res["basins"][0]
        self.assertEqual(b["representation"], "recessed_open_bowl")
        self.assertAlmostEqual(b["excavation_depth_m"], 2.0, places=3)
        self.assertAlmostEqual(b["max_side_slope_angle_deg"], 18.43, delta=0.05)
        self.assertAlmostEqual(b["storage_volume_m3"], 2457.8, delta=0.1)
        self.assertTrue(b["is_watertight_manifold"])

    def test_solid_inverted_frustum_passes(self):
        # Inverted frustum: top rim 40x20 at z=0, bottom floor 28x8 at z=-2.0 (3H:1V)
        top = [(0, 0, 0), (40, 0, 0), (40, 20, 0), (0, 20, 0)]
        bot = [(6, 6, -2), (34, 6, -2), (34, 14, -2), (6, 14, -2)]
        faces = [
            [top[0], top[1], top[2], top[3]],
            [bot[0], bot[3], bot[2], bot[1]],
            [bot[0], bot[1], top[1], top[0]],
            [bot[1], bot[2], top[2], top[1]],
            [bot[2], bot[3], top[3], top[2]],
            [bot[3], bot[0], top[0], top[3]],
        ]
        ret = _make_elem("RET", "stormwater_retention", 1, faces)
        res = pv.verify_stormwater_basin_constructability([ret])
        self.assertTrue(res["ok"], res["violations"])
        self.assertEqual(res["basins"][0]["representation"], "solid_frustum")
        self.assertAlmostEqual(res["basins"][0]["storage_volume_m3"], 976.0, delta=0.5)


class TestBermSlopeConstructability(unittest.TestCase):
    def test_vertical_block_berm_fails(self):
        brm = _make_elem("BRM", "berm", 1, _box_faces(0, 54, 0, 29.5, 0.0, 5.4))
        res = pv.verify_berm_slope_constructability([brm])
        self.assertFalse(res["ok"])
        self.assertAlmostEqual(res["berms"][0]["max_side_slope_angle_deg"], 90.0, delta=0.1)
        self.assertEqual(res["berms"][0]["base_width_m"], res["berms"][0]["top_width_m"])

    def test_steep_berm_above_34_deg_fails(self):
        # 1H:1V slope => 45 deg > 34 deg
        brm = _make_elem("BRM", "berm", 1, _make_trapezoid_frustum_faces(0, 40, 0, 20, 0.0, 5.4, 5.4))
        res = pv.verify_berm_slope_constructability([brm])
        self.assertFalse(res["ok"])
        self.assertAlmostEqual(res["berms"][0]["max_side_slope_angle_deg"], 45.0, delta=0.1)

    def test_2h_1v_trapezoidal_berm_passes(self):
        brm = _make_elem("BRM", "berm", 1, _make_trapezoid_frustum_faces(0, 59, 0, 31, 0.0, 5.4, 10.8))
        res = pv.verify_berm_slope_constructability([brm])
        self.assertTrue(res["ok"], res["violations"])
        bm = res["berms"][0]
        self.assertAlmostEqual(bm["max_side_slope_angle_deg"], 26.57, delta=0.05)
        self.assertGreater(bm["base_width_m"], bm["top_width_m"])
        self.assertAlmostEqual(bm["volume_m3"], 5467.61, delta=0.1)
        self.assertTrue(bm["is_watertight_manifold"])


class TestPhaseConstructabilityClearance(unittest.TestCase):
    def test_narrow_5m_gap_fails(self):
        p1 = _make_elem("DH_P1", "data_hall", 1, _box_faces(111, 176, 192, 261.4, 0, 10))
        p2 = _make_elem("DH_P2", "data_hall", 2, _box_faces(41, 106, 189, 258.4, 0, 10))
        res = pv.verify_phase_constructability_clearance([p1, p2], min_clearance_m=10.0)
        self.assertFalse(res["ok"])
        self.assertAlmostEqual(res["min_building_clearance_m"], 5.0, places=3)

    def test_20m_corridor_passes(self):
        p1 = _make_elem("DH_P1", "data_hall", 1, _box_faces(111, 176, 192, 261.4, 0, 10))
        p2 = _make_elem("DH_P2", "data_hall", 2, _box_faces(26, 91, 192, 261.4, 0, 10))
        res = pv.verify_phase_constructability_clearance([p1, p2], min_clearance_m=10.0)
        self.assertTrue(res["ok"], res["violations"])
        self.assertAlmostEqual(res["min_building_clearance_m"], 20.0, places=3)

    def test_cross_phase_network_encroachment_fails(self):
        p1 = _make_elem("DH_P1", "data_hall", 1, _box_faces(111, 176, 192, 261.4, 0, 10))
        p2 = _make_elem("DH_P2", "data_hall", 2, _box_faces(26, 91, 192, 261.4, 0, 10))
        nets = {
            "networks": [
                {"id": "MV_BAD", "type": "mv_power", "phase": 2, "width_m": 0.0, "geom": [[180, 210], [80, 210]]}
            ],
            "graph": {"edges": []},
        }
        res = pv.verify_phase_constructability_clearance([p1, p2], networks=nets, min_clearance_m=10.0)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["network_encroachments"]), 1)

    def test_single_phase_model_passes(self):
        p1 = _make_elem("DH_P1", "data_hall", 1, _box_faces(0, 20, 0, 20, 0, 10))
        res = pv.verify_phase_constructability_clearance([p1])
        self.assertTrue(res["ok"])
        self.assertFalse(res["multi_phase"])


ARTIFACT_IFC = (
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


class TestDataCenterSiteModelEndToEnd(unittest.TestCase):
    def test_committed_pre_fix_artifact_fails_all_three_checks(self):
        # Keeps artifacts/ 100% Fair Play compliant (exact unmodified eval/run.py export from b66fdde)
        self.assertTrue(ARTIFACT_IFC.is_file())
        res = pv.verify_ifc_file_geometry(str(ARTIFACT_IFC), strict_mode="strict")
        self.assertFalse(res["ok"])
        cc = res["constructability"]
        self.assertFalse(cc["stormwater_basin"]["ok"])
        self.assertFalse(cc["berm_slope"]["ok"])
        self.assertFalse(cc["phase_clearance"]["ok"])

    def test_committed_pre_fix_artifact_auto_mode_warns_sloped_but_fails_phase(self):
        res = pv.verify_ifc_constructability(str(ARTIFACT_IFC), strict_mode="auto")
        self.assertFalse(res["ok"])
        self.assertTrue(res["stormwater_basin"]["ok"])
        self.assertGreaterEqual(len(res["stormwater_basin"]["warnings"]), 1)
        self.assertTrue(res["berm_slope"]["ok"])
        self.assertGreaterEqual(len(res["berm_slope"]["warnings"]), 1)
        self.assertFalse(res["phase_clearance"]["ok"])
        audit = pv.audit_deliverable_files([str(ARTIFACT_IFC)])
        self.assertFalse(audit["all_passed"])

    def test_regenerated_sloped_model_ifc_passes_strict_and_17_rules(self):
        with tempfile.TemporaryDirectory() as td:
            gen_ifc = Path(td) / "submission" / "model.ifc"
            generate_ifc(gen_ifc, geometry_mode="sloped")
            self.assertTrue(gen_ifc.is_file())
            audit = pv.audit_deliverable_files([str(gen_ifc)])
            self.assertTrue(audit["all_passed"], audit)
            full = verify_all_site_rules(gen_ifc, geometry_mode="sloped")
            self.assertEqual(full["ledger"]["G"], 1, full["ledger"])
            self.assertEqual(full["ledger"]["p"], 1.0, full["ledger"])
            self.assertTrue(full["ifc_verifier"]["ok"], full["ifc_verifier"])
            self.assertEqual(full["ifc_verifier"]["aabb_clash_count"], 0)
            cc = full["ifc_verifier"]["constructability"]
            self.assertTrue(cc["stormwater_basin"]["ok"])
            self.assertTrue(cc["berm_slope"]["ok"])
            self.assertTrue(cc["phase_clearance"]["ok"])
            self.assertGreaterEqual(cc["phase_clearance"]["min_building_clearance_m"], 15.0)
            self.assertLessEqual(full["metrics"]["cost_full"], 454.7)

    def test_default_extruded_mode_passes_audit_with_advisory_warnings(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            out_ifc = Path(td) / "submission" / "model.ifc"
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "generate_data_center_site_model.py"), "--out", str(out_ifc)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            parsed = pv._parse_ifc_step_model(str(out_ifc))
            self.assertEqual(len(parsed["elements"]), 7)
            for elem in parsed["elements"]:
                self.assertEqual(elem["solid_types"], ["IFCEXTRUDEDAREASOLID"], elem["layout_id"])
            # auto mode (audit_deliverable_files) passes with advisory warnings for flat RET & vertical BRM
            audit = pv.audit_deliverable_files([str(out_ifc)])
            self.assertTrue(audit["all_passed"], audit)
            cc_auto = audit["files"][str(out_ifc)]["ifc_constructability"]
            self.assertTrue(cc_auto["ok"])
            self.assertTrue(cc_auto["basin_ok"])
            self.assertTrue(cc_auto["berm_ok"])
            self.assertTrue(cc_auto["phase_clearance_ok"])
            self.assertGreaterEqual(cc_auto["warning_count"], 2)
            # strict mode still catches flat RET slab and vertical BRM block
            strict_res = pv.verify_ifc_constructability(str(out_ifc), strict_mode="strict")
            self.assertFalse(strict_res["ok"])
            self.assertFalse(strict_res["stormwater_basin"]["ok"])
            self.assertFalse(strict_res["berm_slope"]["ok"])
            self.assertTrue(strict_res["phase_clearance"]["ok"])

    def test_cli_layout_json_template_and_custom_override(self):
        import json, subprocess
        template_path = REPO_ROOT / "reports" / "data_center_layout_template.json"
        self.assertTrue(template_path.is_file())
        with tempfile.TemporaryDirectory() as td:
            out_ifc = Path(td) / "from_template.ifc"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts" / "generate_data_center_site_model.py"),
                    "--geometry-mode", "extruded",
                    "--layout-json", str(template_path),
                    "--out", str(out_ifc),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(pv.audit_deliverable_files([str(out_ifc)])["all_passed"])

            # Verify custom coordinates propagate with zero code edits
            custom = json.loads(template_path.read_text(encoding="utf-8"))
            custom["buildings"]["DH_P2"]["x_min"] = 22.0
            custom["buildings"]["DH_P2"]["x_max"] = 87.0
            custom_json = Path(td) / "custom_layout.json"
            custom_json.write_text(json.dumps(custom), encoding="utf-8")
            custom_ifc = Path(td) / "custom.ifc"
            generate_ifc(custom_ifc, geometry_mode="extruded", layout_json=custom_json)
            parsed = pv._parse_ifc_step_model(str(custom_ifc))
            dh2 = next(e for e in parsed["elements"] if e["layout_id"] == "DH_P2")
            self.assertAlmostEqual(dh2["box"][0], 22.0, places=3)
            self.assertAlmostEqual(dh2["box"][3], 87.0, places=3)


class TestHiddenEvalFalsePositiveSafety(unittest.TestCase):
    def test_structural_retaining_wall_not_flagged_as_berm(self):
        rw1 = _make_elem("RW_01", "retaining_wall", 1, _box_faces(0, 30, 0, 0.6, 0.0, 4.5))
        rw2 = _make_elem("RW_EARTHWORK_01", "earthwork_retaining_wall", 1, _box_faces(0, 20, 0, 0.8, 0.0, 5.0))
        rw3 = _make_elem("BERM_WALL", "structural_wall", 1, _box_faces(0, 15, 0, 0.5, 0.0, 4.0))
        for mode in ("auto", "strict"):
            res = pv.verify_berm_slope_constructability([rw1, rw2, rw3], strict_mode=mode)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["checked_count"], 0)
            self.assertEqual(res["violations"], [])

    def test_compact_bioswale_and_concrete_vault_not_flagged_as_basin(self):
        bioswale = _make_elem(
            "SWALE_01",
            "bioswale",
            1,
            _make_recessed_basin_shell_faces(0, 10, 0, 5, 0.0, -0.45, -0.6, 0.5, 3.0),
        )
        vault = _make_elem("VAULT_01", "stormwater_vault", 1, _box_faces(0, 8, 0, 5, -3.0, 0.0))
        pump_stn = _make_elem("PS_01", "stormwater_pump_station", 1, _box_faces(0, 6, 0, 6, 0.0, 4.0))
        for mode in ("auto", "strict"):
            res = pv.verify_stormwater_basin_constructability([bioswale, vault, pump_stn], strict_mode=mode)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["checked_count"], 0)
            self.assertEqual(res["violations"], [])

    def test_compact_sloped_basin_warns_instead_of_hard_failing_in_auto_mode(self):
        # 12x10m outer, 1.0m rim, 3H:1V slopes, 0.7m deep => small valid sloped basin (<100 m3)
        faces = _make_recessed_basin_shell_faces(0.0, 12.0, 0.0, 10.0, 0.0, -0.7, -0.9, 1.0, 3.0)
        compact = _make_elem("RET_SMALL", "stormwater_retention", 1, faces)
        auto_res = pv.verify_stormwater_basin_constructability([compact], strict_mode="auto")
        self.assertTrue(auto_res["ok"], auto_res)
        self.assertEqual(auto_res["violations"], [])
        self.assertGreaterEqual(len(auto_res["warnings"]), 1)

    def test_tight_non_campus_tie_in_warns_but_overlap_hard_fails_in_auto_mode(self):
        existing = _make_elem("EXISTING_BLDG", "office", 1, _box_faces(0, 30, 0, 20, 0, 8))
        tie_in = _make_elem("ADDITION_TIE_IN", "office", 2, _box_faces(34, 54, 0, 20, 0, 8))
        auto_ok = pv.verify_phase_constructability_clearance([existing, tie_in], networks=None, min_clearance_m=10.0, strict_mode="auto")
        self.assertTrue(auto_ok["ok"], auto_ok)
        self.assertEqual(auto_ok["violations"], [])
        self.assertGreaterEqual(len(auto_ok["warnings"]), 1)

        # Actual overlap MUST still hard-fail even in auto mode
        overlapping = _make_elem("BAD_OVERLAP", "office", 2, _box_faces(25, 45, 0, 20, 0, 8))
        auto_bad = pv.verify_phase_constructability_clearance([existing, overlapping], networks=None, min_clearance_m=10.0, strict_mode="auto")
        self.assertFalse(auto_bad["ok"])
        self.assertGreaterEqual(len(auto_bad["violations"]), 1)

    def test_generic_non_civil_ifc_passes_audit_cleanly(self):
        ifc_text = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('ViewDefinition[DesignTransferView]'),'2;1');
FILE_NAME('generic.ifc','2026-12-23T09:00:00+00:00',(''),(''),'unit-test','unit-test','None');
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('0000000000000000000001',$,'office_project',$,$,$,$,(#10),#5);
#2=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);
#3=IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);
#4=IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.);
#5=IFCUNITASSIGNMENT((#3,#4,#2));
#6=IFCCARTESIANPOINT((0.,0.,0.));
#7=IFCDIRECTION((0.,0.,1.));
#8=IFCDIRECTION((1.,0.,0.));
#9=IFCAXIS2PLACEMENT3D(#6,#7,#8);
#10=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-05,#9,$);
#11=IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#10,$,.MODEL_VIEW.,$);
#12=IFCSITE('0000000000000000000002',$,'GenericSite',$,$,$,$,$,$,$,$,$,$,$);
#13=IFCRELAGGREGATES('0000000000000000000003',$,$,$,#1,(#12));
#14=IFCCARTESIANPOINT((0.,0.));
#15=IFCCARTESIANPOINT((20.,0.));
#16=IFCCARTESIANPOINT((20.,15.));
#17=IFCCARTESIANPOINT((0.,15.));
#18=IFCPOLYLINE((#14,#15,#16,#17,#14));
#19=IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#18);
#20=IFCEXTRUDEDAREASOLID(#19,#9,#7,8.);
#21=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#20));
#22=IFCPRODUCTDEFINITIONSHAPE($,$,(#21));
#23=IFCBUILDING('0000000000000000000004',$,'OfficeNorth',$,$,$,#22,$,$,$,$,$);
#24=IFCBUILDINGSTOREY('0000000000000000000005',$,'Level1',$,$,$,$,$,$,0.);
#25=IFCRELAGGREGATES('0000000000000000000006',$,$,$,#23,(#24));
#26=IFCRELAGGREGATES('0000000000000000000007',$,$,$,#12,(#23));
ENDSEC;
END-ISO-10303-21;
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".ifc", delete=False) as tf:
            tf.write(ifc_text)
            tmp_path = tf.name
        try:
            audit = pv.audit_deliverable_files([tmp_path])
            self.assertTrue(audit["all_passed"], audit)
            cc = audit["files"][tmp_path]["ifc_constructability"]
            self.assertTrue(cc["ok"])
            self.assertEqual(cc["violation_count"], 0)
            self.assertEqual(cc["warning_count"], 0)
        finally:
            os.unlink(tmp_path)

    def test_zip_packager_excludes_before_after_review_json(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "pkg"
            src.mkdir()
            (src / "model.ifc").write_text("ISO-10303-21;\nEND-ISO-10303-21;\n")
            (src / "constructability_before_after.json").write_text("{}")
            zp = Path(td) / "submission.zip"
            res = pv.package_and_verify_submission_zip(str(src), str(zp))
            self.assertIn("model.ifc", res["packaged_files"])
            self.assertNotIn("constructability_before_after.json", res["packaged_files"])

    def test_csv_audit_allows_uppercase_none_enum_but_rejects_python_none(self):
        with tempfile.TemporaryDirectory() as td:
            ok_csv = Path(td) / "ok.csv"
            ok_csv.write_text("id,discharge_route,change_kind\nC1,NONE,NONE\n")
            self.assertTrue(pv.audit_deliverable_files([str(ok_csv)])["all_passed"])

            bad_csv = Path(td) / "bad.csv"
            bad_csv.write_text("id,discharge_route\nC1,None\n")
            bad_res = pv.audit_deliverable_files([str(bad_csv)])
            self.assertFalse(bad_res["all_passed"])
            self.assertIn("None", bad_res["files"][str(bad_csv)]["error"])

    def test_audit_hard_fails_zero_volume_and_aabb_clash(self):
        def _two_box_ifc(depth1: float, x2: float) -> str:
            return f"""ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('ViewDefinition[DesignTransferView]'),'2;1');
FILE_NAME('test.ifc','2026-12-23T09:00:00+00:00',(''),(''),'unit-test','unit-test','None');
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('0000000000000000000001',$,'proj',$,$,$,$,(#10),#5);
#2=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);
#3=IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);
#4=IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.);
#5=IFCUNITASSIGNMENT((#3,#4,#2));
#6=IFCCARTESIANPOINT((0.,0.,0.));
#7=IFCDIRECTION((0.,0.,1.));
#8=IFCDIRECTION((1.,0.,0.));
#9=IFCAXIS2PLACEMENT3D(#6,#7,#8);
#10=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-05,#9,$);
#11=IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#10,$,.MODEL_VIEW.,$);
#12=IFCSITE('0000000000000000000002',$,'Site',$,$,$,$,$,$,$,$,$,$,$);
#13=IFCRELAGGREGATES('0000000000000000000003',$,$,$,#1,(#12));
#14=IFCCARTESIANPOINT((0.,0.));
#15=IFCCARTESIANPOINT((10.,0.));
#16=IFCCARTESIANPOINT((10.,10.));
#17=IFCCARTESIANPOINT((0.,10.));
#18=IFCPOLYLINE((#14,#15,#16,#17,#14));
#19=IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#18);
#20=IFCEXTRUDEDAREASOLID(#19,#9,#7,{depth1});
#21=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#20));
#22=IFCPRODUCTDEFINITIONSHAPE($,$,(#21));
#23=IFCBUILDING('0000000000000000000004',$,'B1',$,$,$,#22,$,$,$,$,$);
#24=IFCCARTESIANPOINT(({x2},0.));
#25=IFCCARTESIANPOINT(({x2+10},0.));
#26=IFCCARTESIANPOINT(({x2+10},10.));
#27=IFCCARTESIANPOINT(({x2},10.));
#28=IFCPOLYLINE((#24,#25,#26,#27,#24));
#29=IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#28);
#30=IFCEXTRUDEDAREASOLID(#29,#9,#7,5.);
#31=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#30));
#32=IFCPRODUCTDEFINITIONSHAPE($,$,(#31));
#33=IFCBUILDING('0000000000000000000005',$,'B2',$,$,$,#32,$,$,$,$,$);
#34=IFCRELAGGREGATES('0000000000000000000006',$,$,$,#12,(#23,#33));
ENDSEC;
END-ISO-10303-21;
"""
        with tempfile.TemporaryDirectory() as td:
            zv = Path(td) / "zero_vol.ifc"
            zv.write_text(_two_box_ifc(0.0, 20.0))
            r_zv = pv.audit_deliverable_files([str(zv)])
            self.assertFalse(r_zv["all_passed"])
            self.assertIn("zero-volume", r_zv["files"][str(zv)]["error"])

            cl = Path(td) / "clash.ifc"
            cl.write_text(_two_box_ifc(5.0, 5.0))
            r_cl = pv.audit_deliverable_files([str(cl)])
            self.assertFalse(r_cl["all_passed"])
            self.assertEqual(r_cl["files"][str(cl)]["aabb_clash_count"], 1)


if __name__ == "__main__":
    unittest.main()
