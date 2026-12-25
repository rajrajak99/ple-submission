"""Unit tests for v9 Stage 2 Rank-1 hardening upgrades (#1-#5)."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import ple_physics_verifier as pv  # noqa: E402


def _import_harness():
    """Imports harness.py even when optional runtime dependencies ('openai', 'websockets') are absent."""
    if "openai" not in sys.modules:
        fake_openai = types.ModuleType("openai")
        fake_openai.AsyncOpenAI = object
        fake_openai.OpenAIError = Exception
        fake_openai.APIError = Exception
        sys.modules["openai"] = fake_openai
    if "websockets" not in sys.modules:
        ws_mod = types.ModuleType("websockets")
        ws_asyncio = types.ModuleType("websockets.asyncio")
        ws_server = types.ModuleType("websockets.asyncio.server")
        ws_server.serve = lambda *a, **kw: None
        ws_exceptions = types.ModuleType("websockets.exceptions")
        ws_exceptions.ConnectionClosed = Exception
        ws_mod.asyncio = ws_asyncio
        ws_asyncio.server = ws_server
        ws_mod.exceptions = ws_exceptions
        sys.modules["websockets"] = ws_mod
        sys.modules["websockets.asyncio"] = ws_asyncio
        sys.modules["websockets.asyncio.server"] = ws_server
        sys.modules["websockets.exceptions"] = ws_exceptions
    import harness  # noqa: E402

    return harness


def _write_minimal_xlsx(path: Path, sheet_name: str, numeric_vals: list[float], formulas: list[tuple[str, str, float]]) -> None:
    """Writes a minimal valid OOXML .xlsx archive with pure stdlib."""
    rows_xml = []
    for idx, val in enumerate(numeric_vals, start=1):
        rows_xml.append(f'<row r="{idx}"><c r="A{idx}"><v>{val}</v></c></row>')
    base = len(numeric_vals)
    for fi, (expr, _unused, cached) in enumerate(formulas, start=1):
        r = base + fi
        rows_xml.append(f'<row r="{r}"><c r="A{r}"><f>{expr}</f><v>{cached}</v></c></row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        "</worksheet>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def _write_mep_ifc(
    path: Path,
    *,
    with_fitting: bool = False,
    port_xy: tuple[float, float, float] | None = None,
    include_segments: bool = True,
) -> None:
    """Writes a minimal valid IFC4 STEP model with two overlapping same-service pipe segments."""
    lines = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('ViewDefinition[DesignTransferView]'),'2;1');",
        "FILE_NAME('test_mep.ifc','2026-12-25T00:00:00+00:00',(''),(''),'unit-test','unit-test','None');",
        "FILE_SCHEMA(('IFC4'));",
        "ENDSEC;",
        "DATA;",
        "#1=IFCPROJECT('0ProjGuid0000000000001',$,'TestMEP',$,$,$,$,(#10),#5);",
        "#2=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);",
        "#3=IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);",
        "#4=IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.);",
        "#5=IFCUNITASSIGNMENT((#2,#3,#4));",
        "#6=IFCCARTESIANPOINT((0.,0.,0.));",
        "#7=IFCDIRECTION((0.,0.,1.));",
        "#8=IFCDIRECTION((1.,0.,0.));",
        "#9=IFCAXIS2PLACEMENT3D(#6,#7,#8);",
        "#10=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-05,#9,$);",
        "#11=IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#10,$,.MODEL_VIEW.,$);",
        "#12=IFCSITE('0SiteGuid0000000000001',$,'Site',$,$,$,$,$,$,$,$,$,$,$);",
        "#13=IFCBUILDING('0BldgGuid0000000000001',$,'Hall',$,$,$,$,$,$,$,$,$);",
        "#14=IFCBUILDINGSTOREY('0StryGuid0000000000001',$,'L1',$,$,$,$,$,$,0.);",
        "#15=IFCSYSTEM('0SysGuid00000000000001',$,'CHW-1',$,$);",
    ]
    members = []
    if include_segments:
        # Segment A: x in [0, 5.1], y in [-0.1, 0.1], z in [2.0, 2.2]
        lines += [
            "#20=IFCRECTANGLEPROFILEDEF(.AREA.,$,$,5.1,0.2);",
            "#21=IFCCARTESIANPOINT((2.55,0.,2.0));",
            "#22=IFCAXIS2PLACEMENT3D(#21,#7,#8);",
            "#23=IFCEXTRUDEDAREASOLID(#20,#22,#7,0.2);",
            "#24=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#23));",
            "#25=IFCPRODUCTDEFINITIONSHAPE($,$,(#24));",
            "#26=IFCPIPESEGMENT('0SegAGuid0000000000001',$,'Pipe_A',$,$,$,#25,$,$);",
            # Segment B: x in [4.9, 5.1], y in [-0.1, 4.0], z in [2.0, 2.2] -> overlaps A by 0.2x0.2x0.2 m
            "#30=IFCRECTANGLEPROFILEDEF(.AREA.,$,$,0.2,4.1);",
            "#31=IFCCARTESIANPOINT((5.0,1.95,2.0));",
            "#32=IFCAXIS2PLACEMENT3D(#31,#7,#8);",
            "#33=IFCEXTRUDEDAREASOLID(#30,#32,#7,0.2);",
            "#34=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#33));",
            "#35=IFCPRODUCTDEFINITIONSHAPE($,$,(#34));",
            "#36=IFCPIPESEGMENT('0SegBGuid0000000000001',$,'Pipe_B',$,$,$,#35,$,$);",
        ]
        members.extend(["#26", "#36"])
    if with_fitting:
        lines += [
            "#40=IFCRECTANGLEPROFILEDEF(.AREA.,$,$,0.3,0.3);",
            "#41=IFCCARTESIANPOINT((5.0,0.0,1.95));",
            "#42=IFCAXIS2PLACEMENT3D(#41,#7,#8);",
            "#43=IFCEXTRUDEDAREASOLID(#40,#42,#7,0.3);",
            "#44=IFCSHAPEREPRESENTATION(#11,'Body','SweptSolid',(#43));",
            "#45=IFCPRODUCTDEFINITIONSHAPE($,$,(#44));",
            "#46=IFCPIPEFITTING('0FitGuid00000000000001',$,'Elbow_1',$,$,$,#45,$,$);",
        ]
        members.append("#46")
    if port_xy is not None:
        px, py, pz = port_xy
        lines += [
            f"#50=IFCCARTESIANPOINT(({px},{py},{pz}));",
            "#51=IFCAXIS2PLACEMENT3D(#50,#7,#8);",
            "#52=IFCLOCALPLACEMENT($,#51);",
            "#53=IFCDISTRIBUTIONPORT('0PrtGuid00000000000001',$,'Entry_Port',$,$,#52,$,$);",
        ]
        members.append("#53")
    if members:
        lines.append(f"#60=IFCRELASSIGNSTOGROUP('0RelGrp00000000000001',$,$,$,({','.join(members)}),$,#15);")
    lines += ["ENDSEC;", "END-ISO-10303-21;", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


class _FakeSession:
    def __init__(self, workdir: Path, mcp_servers=None):
        self.workdir = str(workdir)
        self.mcp_servers = mcp_servers or []
        self.instruction = "Test instruction"
        self.limits = {"exec_timeout_sec": 60}
        self.final_message = ""
        self.logs: list[str] = []

    def time_left(self):
        return 600.0

    async def log(self, msg: str):
        self.logs.append(msg)

    async def read_file(self, path: str) -> bytes:
        return Path(path).read_bytes()


class TestPromptAndMcpCatalog(unittest.TestCase):
    def test_prompts_format_cleanly_with_new_guards(self):
        h = _import_harness()
        sp = h.SYSTEM_PROMPT.format(workdir="/app", mcp=h.MCP_DIRECT.format(catalog="srv: srv__list"), minutes=30)
        vs = h.VERIFIER_SYSTEM.format(workdir="/app")
        self.assertIn("Zero-Gambling Robust Feasibility Guard", sp)
        self.assertIn("ACL & Confidentiality Check", sp)
        self.assertIn("Persistent Solver", sp)
        self.assertIn("<discovered_mcp_tools>", sp)
        self.assertIn("probability guess", vs)
        self.assertIn("third-party applicant PII", vs)
        # Ensure zero dev-task names leaked into harness prompts
        for banned in ("data-hall-mep", "roof-deck-design", "wind-diaphragm", "seismic-diaphragm", "solar-supplemental", "pre-application-capacity", "data-center-site-model"):
            self.assertNotIn(banned, sp)
            self.assertNotIn(banned, vs)

    def test_connect_all_mcp_emits_discovered_manifest(self):
        h = _import_harness()
        orig_cls = h.MCPServer

        class FakeServer:
            def __init__(self, session, spec):
                self.name = spec["name"]
                self.tools = [{"name": "list_items", "description": "List items", "inputSchema": {"type": "object"}}]

            async def start(self):
                return None

        h.MCPServer = FakeServer
        try:
            sess = _FakeSession(Path("/tmp"), mcp_servers=[{"name": "tracker"}])
            reg, tools, note = asyncio.run(h.connect_all_mcp(sess))
            self.assertIn("tracker__list_items", reg)
            self.assertEqual(len(tools), 1)
            self.assertIn("<discovered_mcp_tools>", note)
            self.assertIn("tracker: tracker__list_items", note)
        finally:
            h.MCPServer = orig_cls


class TestDuplicateImageDedup(unittest.TestCase):
    def test_full_png_dedup_allows_roi_and_modified_file(self):
        h = _import_harness()
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "sheet.png"
            buf = io.BytesIO()
            Image.new("RGB", (400, 300), color=(20, 80, 140)).save(buf, format="PNG")
            img_path.write_bytes(buf.getvalue())

            sess = _FakeSession(Path(td))
            agent = h.Agent(sess, {}, [], "sys", "usr")

            # 1st full read -> attached
            r1 = json.loads(asyncio.run(agent.inspect_pdf_or_image(str(img_path))))
            self.assertTrue(r1["vision_attached"])
            self.assertEqual(len(agent._pending_images), 1)

            # 2nd identical full read -> deduplicated, no duplicate attachment
            r2 = json.loads(asyncio.run(agent.inspect_pdf_or_image(str(img_path))))
            self.assertFalse(r2["vision_attached"])
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(len(agent._pending_images), 1)

            # Zoomed ROI crop -> always allowed
            r3 = json.loads(asyncio.run(agent.inspect_pdf_or_image(str(img_path), crop_box=[0.0, 0.0, 0.5, 0.5])))
            self.assertTrue(r3["vision_attached"])
            self.assertEqual(len(agent._pending_images), 2)

            # Modified image bytes (new SHA-256) -> re-attached cleanly
            buf2 = io.BytesIO()
            Image.new("RGB", (400, 300), color=(200, 40, 40)).save(buf2, format="PNG")
            img_path.write_bytes(buf2.getvalue())
            r4 = json.loads(asyncio.run(agent.inspect_pdf_or_image(str(img_path))))
            self.assertTrue(r4["vision_attached"])
            self.assertEqual(len(agent._pending_images), 3)


class TestXlsxFormulaPresenceAudit(unittest.TestCase):
    def test_static_numeric_sheet_emits_advisory_warning_not_hard_fail(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "static_calcs.xlsx"
            _write_minimal_xlsx(p, "Calculations", [float(i) for i in range(1, 16)], [])
            res = pv.audit_deliverable_files([str(p)])
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(p)]
            self.assertEqual(finfo["sheet_count"], 1)
            self.assertEqual(finfo["formula_count"], 0)
            self.assertEqual(finfo["warning_count"], 1)
            self.assertIn("0 live Excel formulas", finfo["warnings"][0])

    def test_live_formulas_sheet_passes_with_zero_warnings(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "live_calcs.xlsx"
            _write_minimal_xlsx(p, "Calculations", [float(i) for i in range(1, 13)], [("SUM(A1:A12)", "", 78.0)])
            res = pv.audit_deliverable_files([str(p)])
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(p)]
            self.assertEqual(finfo["sheet_count"], 1)
            self.assertEqual(finfo["formula_count"], 1)
            self.assertNotIn("warnings", finfo)

    def test_small_static_table_does_not_warn(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "small_inputs.xlsx"
            _write_minimal_xlsx(p, "Inputs", [1.0, 2.0, 3.0, 4.0, 5.0], [])
            res = pv.audit_deliverable_files([str(p)])
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(p)]
            self.assertEqual(finfo["formula_count"], 0)
            self.assertNotIn("warnings", finfo)


class TestMepJunctionAndPortAudit(unittest.TestCase):
    def test_untrimmed_same_service_overlap_warns_auto_fails_strict(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "untrimmed.ifc"
            _write_mep_ifc(p, with_fitting=False)
            auto_res = pv.verify_ifc_mep_connectivity_and_junctions(str(p), strict_mode="auto")
            self.assertTrue(auto_res["ok"])
            self.assertEqual(len(auto_res["same_service_overlaps"]), 1)
            self.assertEqual(len(auto_res["warnings"]), 1)

            strict_res = pv.verify_ifc_mep_connectivity_and_junctions(str(p), strict_mode="strict")
            self.assertFalse(strict_res["ok"])
            self.assertEqual(len(strict_res["violations"]), 1)

            audit = pv.audit_deliverable_files([str(p)])
            self.assertTrue(audit["all_passed"])
            self.assertGreaterEqual(audit["files"][str(p)]["ifc_constructability"]["warning_count"], 1)

    def test_explicit_fitting_clears_same_service_overlap(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "fitted.ifc"
            _write_mep_ifc(p, with_fitting=True)
            res = pv.verify_ifc_mep_connectivity_and_junctions(str(p), strict_mode="strict")
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["same_service_overlaps"]), 0)
            self.assertEqual(len(res["violations"]), 0)

    def test_disconnected_port_flagged_above_10mm_and_passes_within_10mm(self):
        with tempfile.TemporaryDirectory() as td:
            p_bad = Path(td) / "bad_port.ifc"
            _write_mep_ifc(p_bad, with_fitting=True, port_xy=(-0.05, 0.0, 2.1))
            bad_auto = pv.verify_ifc_mep_connectivity_and_junctions(str(p_bad), strict_mode="auto")
            self.assertTrue(bad_auto["ok"])
            self.assertEqual(len(bad_auto["disconnected_ports"]), 1)
            self.assertGreater(bad_auto["disconnected_ports"][0]["min_distance_mm"], 10.0)

            bad_strict = pv.verify_ifc_mep_connectivity_and_junctions(str(p_bad), strict_mode="strict")
            self.assertFalse(bad_strict["ok"])
            self.assertEqual(len(bad_strict["violations"]), 1)

            p_ok = Path(td) / "ok_port.ifc"
            _write_mep_ifc(p_ok, with_fitting=True, port_xy=(-0.005, 0.0, 2.1))
            ok_res = pv.verify_ifc_mep_connectivity_and_junctions(str(p_ok), strict_mode="strict")
            self.assertTrue(ok_res["ok"])
            self.assertEqual(len(ok_res["disconnected_ports"]), 0)

    def test_generic_non_mep_ifc_has_zero_false_positives(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "generic.ifc"
            _write_mep_ifc(p, with_fitting=False, port_xy=None, include_segments=False)
            res = pv.verify_ifc_mep_connectivity_and_junctions(str(p), strict_mode="strict")
            self.assertTrue(res["ok"])
            self.assertEqual(res["checked_segment_count"], 0)
            self.assertEqual(res["checked_port_count"], 0)
            self.assertEqual(res["warnings"], [])
            self.assertEqual(res["violations"], [])


if __name__ == "__main__":
    unittest.main()
