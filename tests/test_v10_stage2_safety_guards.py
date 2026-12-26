"""Unit tests for v10 Stage 2 safety guards (PR #4)."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
import xml.sax.saxutils as saxutils
import zipfile
from pathlib import Path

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


def _write_xlsx_xml(
    path: Path,
    sheet_name: str,
    cells_xml: list[str],
    shared_strings: list[str] | None = None,
) -> None:
    """Writes a minimal valid OOXML .xlsx archive with explicit cell XML and optional sharedStrings."""
    rows_xml = "".join(f'<row r="{i}">{cxml}</row>' for i, cxml in enumerate(cells_xml, start=1))
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{rows_xml}</sheetData>"
        "</worksheet>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{saxutils.escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>',
    ]
    if shared_strings is not None:
        overrides.append(
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(overrides)}'
        "</Types>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if shared_strings is not None:
            si_xml = "".join(f"<si><t>{saxutils.escape(s)}</t></si>" for s in shared_strings)
            ss_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"{si_xml}</sst>"
            )
            zf.writestr("xl/sharedStrings.xml", ss_xml)


def _write_docx(path: Path, paragraphs: list[list[str]]) -> None:
    """Writes a minimal valid DOCX archive; each paragraph is a list of run strings (<w:t>)."""
    p_xml = []
    for runs in paragraphs:
        r_xml = "".join(
            f'<w:r><w:t xml:space="preserve">{saxutils.escape(txt)}</w:t></w:r>'
            for txt in runs
        )
        p_xml.append(f"<w:p>{r_xml}</w:p>")
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(p_xml)}<w:sectPr/></w:body></w:document>'
    )
    # Pad comment slightly if needed so minimal clean docs exceed the 200-byte emptiness check.
    if len(doc_xml) < 220:
        doc_xml += "<!-- minimal valid docx body padding -->"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml)


class TestXlsxErrorAndCachedValueAudit(unittest.TestCase):
    def test_error_tokens_hard_fail_standalone_and_in_zip(self):
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = Path(td) / "errors.xlsx"
            cells = [
                '<c r="A1" t="e"><v>#DIV/0!</v></c>',
                '<c r="B2" t="e"><v>#REF!</v></c>',
                '<c r="C3" t="e"><v>#VALUE!</v></c>',
                '<c r="D4" t="e"><v>#NAME?</v></c>',
                '<c r="E5" t="e"><v>#N/A</v></c>',
                '<c r="F6" t="e"><v>#NUM!</v></c>',
                '<c r="G7" t="e"><v>#NULL!</v></c>',
            ]
            _write_xlsx_xml(xlsx_path, "CalcSummary", cells)

            res = pv.audit_deliverable_files([str(xlsx_path)])
            self.assertFalse(res["all_passed"])
            err = res["files"][str(xlsx_path)]["error"]
            self.assertIn("CalcSummary!A1: #DIV/0!", err)
            self.assertIn("CalcSummary!B2: #REF!", err)
            self.assertIn("CalcSummary!E5: #N/A", err)
            # Capped at up to 5 locations
            self.assertNotIn("CalcSummary!F6", err)
            self.assertNotIn("CalcSummary!G7", err)

            # Same workbook inside a .zip must also hard-fail
            zip_path = Path(td) / "submission.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(xlsx_path, arcname="errors.xlsx")
            zres = pv.audit_deliverable_files([str(zip_path)])
            self.assertFalse(zres["all_passed"])
            self.assertIn("#DIV/0!", zres["files"][str(zip_path)]["error"])
            self.assertIn("#REF!", zres["files"][str(zip_path)]["error"])

    def test_uncached_formula_emits_advisory_warning_standalone_and_in_zip(self):
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = Path(td) / "uncached.xlsx"
            cells = [
                '<c r="A1"><v>10</v></c>',
                '<c r="A2"><v>25</v></c>',
                '<c r="A3"><f>SUM(A1:A2)</f></c>',
            ]
            _write_xlsx_xml(xlsx_path, "Totals", cells)

            res = pv.audit_deliverable_files([str(xlsx_path)])
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(xlsx_path)]
            self.assertTrue(finfo["xlsx_valid"])
            self.assertEqual(finfo["formula_count"], 1)
            self.assertEqual(finfo["uncached_formula_count"], 1)
            self.assertGreaterEqual(finfo["warning_count"], 1)
            joined = " ".join(finfo["warnings"])
            self.assertIn("libreoffice --headless --convert-to xlsx", joined)
            self.assertIn("Totals!A3", joined)

            # Also surfaces inside .zip as non-fatal warning
            zip_path = Path(td) / "bundle.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(xlsx_path, arcname="nested/uncached.xlsx")
            zres = pv.audit_deliverable_files([str(zip_path)])
            self.assertTrue(zres["all_passed"])
            zinfo = zres["files"][str(zip_path)]
            self.assertEqual(zinfo["uncached_formula_count"], 1)
            self.assertGreaterEqual(zinfo["warning_count"], 1)
            self.assertIn("nested/uncached.xlsx", " ".join(zinfo["warnings"]))

    def test_cached_live_formula_passes_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = Path(td) / "cached.xlsx"
            cells = [
                '<c r="A1"><v>10</v></c>',
                '<c r="A2"><v>25</v></c>',
                '<c r="A3"><f>SUM(A1:A2)</f><v>35</v></c>',
            ]
            _write_xlsx_xml(xlsx_path, "Totals", cells)

            res = pv.audit_deliverable_files([str(xlsx_path)])
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(xlsx_path)]
            self.assertTrue(finfo["xlsx_valid"])
            self.assertEqual(finfo["formula_count"], 1)
            self.assertEqual(finfo["uncached_formula_count"], 0)
            self.assertNotIn("warnings", finfo)

    def test_openpyxl_branch_error_and_uncached_behavior(self):
        """Exercises the openpyxl branch with a minimal stub module."""
        class _Cell:
            def __init__(self, coord: str, val):
                self.coordinate = coord
                self.value = val

        class _Sheet:
            def __init__(self, cells: dict[str, object]):
                self._cells = {k: _Cell(k, v) for k, v in cells.items()}

            def iter_rows(self, values_only=False):
                return [list(self._cells.values())]

            def __getitem__(self, coord: str):
                return self._cells[coord]

        class _WB:
            def __init__(self, sheets: dict[str, dict[str, object]]):
                self.sheetnames = list(sheets.keys())
                self._sheets = {k: _Sheet(v) for k, v in sheets.items()}

            def __getitem__(self, name: str):
                return self._sheets[name]

            def close(self):
                return None

        wb_data: dict[str, tuple[_WB, _WB]] = {}
        fake_oxl = types.ModuleType("openpyxl")
        fake_oxl.load_workbook = lambda path, data_only=False: wb_data[path][1 if data_only else 0]

        orig = sys.modules.get("openpyxl")
        sys.modules["openpyxl"] = fake_oxl
        try:
            with tempfile.TemporaryDirectory() as td:
                p_uncached = Path(td) / "oxl_uncached.xlsx"
                _write_xlsx_xml(p_uncached, "Sheet1", ['<c r="A1"><f>SUM(B1:B2)</f></c>'])
                wb_data[str(p_uncached)] = (
                    _WB({"Sheet1": {"A1": "=SUM(B1:B2)"}}),
                    _WB({"Sheet1": {"A1": None}}),
                )
                r_unc = pv.audit_deliverable_files([str(p_uncached)])
                self.assertTrue(r_unc["all_passed"])
                self.assertEqual(r_unc["files"][str(p_uncached)]["uncached_formula_count"], 1)
                self.assertIn("libreoffice --headless --convert-to xlsx", " ".join(r_unc["files"][str(p_uncached)]["warnings"]))

                p_err = Path(td) / "oxl_err.xlsx"
                _write_xlsx_xml(p_err, "Sheet1", ['<c r="A1"><f>1/0</f><v>#DIV/0!</v></c>'])
                wb_data[str(p_err)] = (
                    _WB({"Sheet1": {"A1": "=1/0", "B2": "#NUM!"}}),
                    _WB({"Sheet1": {"A1": "#DIV/0!", "B2": "#NUM!"}}),
                )
                r_err = pv.audit_deliverable_files([str(p_err)])
                self.assertFalse(r_err["all_passed"])
                self.assertIn("Sheet1!A1: #DIV/0!", r_err["files"][str(p_err)]["error"])
                self.assertIn("Sheet1!B2: #NUM!", r_err["files"][str(p_err)]["error"])
        finally:
            if orig is None:
                sys.modules.pop("openpyxl", None)
            else:
                sys.modules["openpyxl"] = orig


class TestPlaceholderScanner(unittest.TestCase):
    def test_detects_placeholders_in_md_docx_xlsx_auto_and_strict(self):
        with tempfile.TemporaryDirectory() as td:
            md_p = Path(td) / "report.md"
            md_p.write_text("Executive summary: final capacity is TBD pending review.\nOwner: [INSERT NAME]\n", encoding="utf-8")

            docx_p = Path(td) / "memo.docx"
            # Split run for [INSERT NAME] and XML-escaped <<PROJECT_NAME>>
            _write_docx(
                docx_p,
                [
                    ["Prepared for ", "[INSERT ", "NAME]", " on site."],
                    ["Reference code: <<PROJECT_NAME>> and status: TBD."],
                ],
            )

            xlsx_p = Path(td) / "schedule.xlsx"
            _write_xlsx_xml(
                xlsx_p,
                "Notes",
                ['<c r="A1" t="s"><v>0</v></c>', '<c r="A2" t="s"><v>1</v></c>'],
                shared_strings=["Action: TODO update note", "Contact: [placeholder: lead]"],
            )

            for p in (md_p, docx_p, xlsx_p):
                auto_res = pv.audit_deliverable_files([str(p)], strict_mode="auto")
                self.assertTrue(auto_res["all_passed"], f"auto mode should not hard-fail {p.name}")
                finfo = auto_res["files"][str(p)]
                self.assertGreaterEqual(finfo["placeholder_count"], 1)
                self.assertGreaterEqual(finfo["warning_count"], 1)
                self.assertIn("Unfilled placeholder marker", " ".join(finfo["warnings"]))

                strict_res = pv.audit_deliverable_files([str(p)], strict_mode="strict")
                self.assertFalse(strict_res["all_passed"], f"strict mode must hard-fail {p.name}")
                self.assertIn("Unfilled placeholder marker", strict_res["files"][str(p)]["error"])

            # Verify inside .zip as well
            zip_p = Path(td) / "pkg.zip"
            with zipfile.ZipFile(zip_p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(md_p, arcname="report.md")
                zf.write(docx_p, arcname="memo.docx")
                zf.write(xlsx_p, arcname="schedule.xlsx")

            z_auto = pv.audit_deliverable_files([str(zip_p)], strict_mode="auto")
            self.assertTrue(z_auto["all_passed"])
            self.assertGreaterEqual(z_auto["files"][str(zip_p)]["warning_count"], 3)

            z_strict = pv.audit_deliverable_files([str(zip_p)], strict_mode="strict")
            self.assertFalse(z_strict["all_passed"])
            self.assertIn("Unfilled placeholder marker", z_strict["files"][str(zip_p)]["error"])

    def test_zero_false_positives_on_normal_engineering_prose(self):
        with tempfile.TemporaryDirectory() as td:
            md_p = Path(td) / "clean_report.md"
            md_p.write_text(
                "All calculations are verified (DCR = 0.84 <= 1.00).\n"
                "We replaced the initial placeholder assumption with the measured bearing pressure of 240 kPa.\n"
                "The todo checklist from kickoff is closed; insert a gasket at flange F-3.\n"
                "Turbulence check holds for Re << 1 and Re >> 1000 asymptotic regimes.\n",
                encoding="utf-8",
            )
            res = pv.audit_deliverable_files([str(md_p)], strict_mode="strict")
            self.assertTrue(res["all_passed"])
            finfo = res["files"][str(md_p)]
            self.assertNotIn("placeholder_count", finfo)
            self.assertNotIn("warnings", finfo)


class TestStepBudgetSoftLandingGuard(unittest.TestCase):
    def test_skips_when_max_steps_lt_8(self):
        h = _import_harness()
        for max_steps in (0, 1, 5, 7):
            sent: set[int] = set()
            for step in range(max_steps + 2):
                self.assertIsNone(h._get_step_budget_nudge(step, max_steps, sent))
            self.assertEqual(sent, set())

    def test_fires_once_at_75_and_once_at_90(self):
        h = _import_harness()
        sent: set[int] = set()
        self.assertIsNone(h._get_step_budget_nudge(74, 100, sent))
        n75 = h._get_step_budget_nudge(75, 100, sent)
        self.assertIsNotNone(n75)
        self.assertIn("75%", n75)
        self.assertIn("G=1", n75)
        self.assertIn("NO_FILES", n75)
        self.assertIn("permissions", n75)
        self.assertIn("audit_deliverable_files", n75)
        # Does not repeat at 75% or 80%
        self.assertIsNone(h._get_step_budget_nudge(75, 100, sent))
        self.assertIsNone(h._get_step_budget_nudge(89, 100, sent))

        n90 = h._get_step_budget_nudge(90, 100, sent)
        self.assertIsNotNone(n90)
        self.assertIn("90%", n90)
        self.assertIn("NO_FILES", n90)
        self.assertIsNone(h._get_step_budget_nudge(90, 100, sent))
        self.assertIsNone(h._get_step_budget_nudge(100, 100, sent))

    def test_jump_straight_to_90_marks_both_thresholds(self):
        h = _import_harness()
        sent: set[int] = set()
        n90 = h._get_step_budget_nudge(95, 100, sent)
        self.assertIsNotNone(n90)
        self.assertIn("CRITICAL", n90)
        self.assertEqual(sent, {75, 90})
        self.assertIsNone(h._get_step_budget_nudge(96, 100, sent))


class TestPromptsAndZeroDevTaskLeaks(unittest.TestCase):
    def test_prompts_render_cleanly_with_stage2_guards_and_no_leaks(self):
        h = _import_harness()
        sp = h.SYSTEM_PROMPT.format(workdir="/app", mcp="", minutes=30)
        vs = h.VERIFIER_SYSTEM.format(workdir="/app")
        self.assertIn("libreoffice --headless --convert-to xlsx", sp)
        self.assertIn("audit_deliverable_files", sp)
        self.assertIn("#REF!", sp)
        self.assertIn("libreoffice --headless --convert-to xlsx", vs)
        self.assertIn("TODO`/`TBD`/`[INSERT ...]", vs)
        self.assertIn("mismatched headline numbers", vs)

        manifest_path = REPO_ROOT / "artifacts" / "manifest.json"
        banned = set(json.loads(manifest_path.read_text(encoding="utf-8")).get("tasks", {}).keys())
        harness_src = (REPO_ROOT / "harness.py").read_text(encoding="utf-8")
        verifier_src = (REPO_ROOT / "ple_physics_verifier.py").read_text(encoding="utf-8")
        for task_name in sorted(banned):
            self.assertNotIn(task_name, harness_src, f"dev task leak in harness.py: {task_name}")
            self.assertNotIn(task_name, verifier_src, f"dev task leak in ple_physics_verifier.py: {task_name}")


if __name__ == "__main__":
    unittest.main()
