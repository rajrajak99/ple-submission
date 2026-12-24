#!/usr/bin/env python3
"""
Read-only 29-task deterministic verification sweep report generator.

Loads `ple_physics_verifier.py` via the exact v8.0 dynamic loader pattern
(`importlib.util.spec_from_file_location("kv", ...)`), runs `audit_deliverable_files`
across every task in `artifacts/manifest.json` without modifying anything inside
`artifacts/`, and writes:
  - `reports/dev_sweep_summary.json`
  - `reports/dev_sweep_summary.md`
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
VERIFIER_PATH = REPO_ROOT / "ple_physics_verifier.py"
OUT_JSON = REPO_ROOT / "reports" / "dev_sweep_summary.json"
OUT_MD = REPO_ROOT / "reports" / "dev_sweep_summary.md"

TASK_DISCIPLINES: Dict[str, str] = {
    # Civil / Geotechnical / Water / Site
    "data-center-site-model": "Civil / Site / BIM",
    "emergency-spillway-check": "Civil / Site / BIM",
    "engineers-estimate-check": "Civil / Site / BIM",
    "fill-compaction-acceptance": "Civil / Site / BIM",
    "footing-settlement-verification": "Civil / Site / BIM",
    "landscape-sheet-revision": "Civil / Site / BIM",
    "shoring-design-verification": "Civil / Site / BIM",
    # Structural / Construction
    "eor-review-corrections": "Structural / Construction",
    "foundation-strategy": "Structural / Construction",
    "frame-extension-method": "Structural / Construction",
    "roof-deck-design": "Structural / Construction",
    "seismic-diaphragm-shear": "Structural / Construction",
    "wind-diaphragm-shear": "Structural / Construction",
    # Electrical / DER / Utility
    "backfeed-energization-reply": "Electrical / DER / Utility",
    "data-hall-device-takeoff": "Electrical / DER / Utility",
    "division-26-specifications": "Electrical / DER / Utility",
    "lv-cable-sizing": "Electrical / DER / Utility",
    "mv-conveyance-study": "Electrical / DER / Utility",
    "permission-to-operate-memo": "Electrical / DER / Utility",
    "pre-application-capacity-response": "Electrical / DER / Utility",
    "solar-supplemental-review": "Electrical / DER / Utility",
    "solar-witness-test-package": "Electrical / DER / Utility",
    # Mechanical / MEP
    "cooling-water-flush-plan": "Mechanical / MEP",
    "data-hall-mep-routing": "Mechanical / MEP",
    "data-hall-mep-routing-offset": "Mechanical / MEP",
    "heat-rejection-life-cycle-cost": "Mechanical / MEP",
    # Fire / CFD
    "fire-solve-convergence": "Fire / CFD",
    "fire-test-validation-memo": "Fire / CFD",
    "les-mesh-resolution": "Fire / CFD",
}

NO_FILES_ROOT_CAUSES: Dict[str, str] = {
    "foundation-strategy": (
        "No deliverable written (`manifest files={}`). Ran 73 steps (mostly `opt.py`/`campus.py` sweeps), "
        "stopping mid-command at step 72 without checkpointing `output/submission.zip`. Addressed by Rule 6."
    ),
    "solar-witness-test-package": (
        "No deliverable written (`manifest files={}`). Ran 22 steps; probed local ports/creds and hit "
        "OpenProject REST `Unauthenticated` at step 21 instead of using MCP tools. Addressed by Rule 5."
    ),
}


def _load_verifier_v8() -> Any:
    """Loads ple_physics_verifier.py using the exact v8.0 harness dynamic loader path."""
    spec = importlib.util.spec_from_file_location("kv", str(VERIFIER_PATH))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to create module spec for {VERIFIER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_short_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            text=True,
        ).strip()
    except Exception:
        return "unknown"


def _collect_file_types(paths: List[str]) -> Dict[str, Any]:
    outer_exts: List[str] = []
    inner_exts: List[str] = []
    for p in paths:
        ext = os.path.splitext(p)[1].lower() or os.path.basename(p)
        outer_exts.append(ext)
        if ext == ".zip":
            try:
                with zipfile.ZipFile(p, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        iext = os.path.splitext(info.filename)[1].lower() or os.path.basename(info.filename)
                        inner_exts.append(iext)
            except Exception:
                inner_exts.append("corrupt_zip")
    return {
        "outer": sorted(set(outer_exts)),
        "inner_zip": sorted(set(inner_exts)),
    }


def _extract_trajectory_steps(task_dir: Path) -> int | None:
    tj = task_dir / "trajectory.json"
    if not tj.is_file():
        return None
    try:
        data = json.loads(tj.read_text(encoding="utf-8"))
        return len(data.get("steps", []))
    except Exception:
        return None


def _extract_checks(audit_files: Dict[str, Any]) -> tuple[List[str], int, int, List[str], List[str]]:
    checks: set[str] = set()
    hard_errors: List[str] = []
    warnings: List[str] = []

    for fp, info in audit_files.items():
        fname = os.path.basename(fp)
        for key in ("json_valid", "xlsx_valid", "docx_valid", "dxf_valid"):
            if key in info:
                checks.add(key)
        if "row_count" in info:
            checks.add("csv_valid")
        if "zip_path" in info or "member_count" in info:
            checks.add("zip_check")
        if "ifc_entity_count" in info:
            checks.add("ifc_step")
        if "aabb_clash_count" in info:
            checks.add(f"aabb_clash({info['aabb_clash_count']})")
        if "ifc_constructability" in info:
            cc = info["ifc_constructability"]
            checks.add(
                f"ifc_constructability(mode={cc.get('mode')},basin={cc.get('basin_ok')},"
                f"berm={cc.get('berm_ok')},phase={cc.get('phase_clearance_ok')})"
            )
            for w in cc.get("warnings", []):
                warnings.append(f"{fname}: {w}")
            for vmsg in cc.get("violations", []):
                hard_errors.append(f"{fname}: {vmsg}")
        if info.get("error") and "ifc_constructability" not in info:
            hard_errors.append(f"{fname}: {info['error']}")
        elif info.get("error") and not hard_errors:
            hard_errors.append(f"{fname}: {info['error']}")

    return sorted(checks), len(hard_errors), len(warnings), hard_errors, warnings


def run_sweep() -> Dict[str, Any]:
    verifier = _load_verifier_v8()
    manifest = json.loads((ARTIFACTS_DIR / "manifest.json").read_text(encoding="utf-8"))
    manifest_tasks = manifest.get("tasks", {})

    task_records: List[Dict[str, Any]] = []
    disc_stats: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "total": 0,
            "pass": 0,
            "fail": 0,
            "no_files": 0,
            "hard_errors": 0,
            "warnings": 0,
            "reward_sum": 0.0,
            "reward_count": 0,
            "total_steps": 0,
            "steps_count": 0,
        }
    )

    for task_name in sorted(manifest_tasks.keys()):
        minfo = manifest_tasks[task_name]
        discipline = TASK_DISCIPLINES.get(task_name, "Other")
        task_dir = ARTIFACTS_DIR / task_name
        files_dir = task_dir / "files"
        paths = (
            [
                os.path.join(r, fn)
                for r, _, fs in os.walk(files_dir)
                for fn in sorted(fs)
            ]
            if files_dir.is_dir()
            else []
        )
        steps = _extract_trajectory_steps(task_dir)
        reward = float(minfo.get("reward", 0.0)) if minfo.get("reward") is not None else None
        ended = minfo.get("ended")
        ftypes = _collect_file_types(paths)

        if not paths:
            status = "NO_FILES"
            checks: List[str] = []
            hard_err_cnt = 0
            warn_cnt = 0
            hard_errors: List[str] = []
            warnings: List[str] = []
            note = NO_FILES_ROOT_CAUSES.get(task_name, "No deliverable files exported in manifest.")
        else:
            audit_res = verifier.audit_deliverable_files(paths)
            checks, hard_err_cnt, warn_cnt, hard_errors, warnings = _extract_checks(audit_res.get("files", {}))
            status = "PASS" if audit_res.get("all_passed") else "FAIL"
            note = ""
            if status == "FAIL" and hard_errors:
                note = hard_errors[0]
            elif warn_cnt > 0:
                note = f"{warn_cnt} advisory warning(s)"

        rec = {
            "task": task_name,
            "discipline": discipline,
            "manifest_reward": round(reward, 6) if reward is not None else None,
            "manifest_ended": ended,
            "trajectory_steps": steps,
            "file_count": len(paths),
            "file_types": ftypes["outer"],
            "zip_inner_types": ftypes["inner_zip"],
            "audit_status": status,
            "hard_error_count": hard_err_cnt,
            "warning_count": warn_cnt,
            "checks_triggered": checks,
            "hard_errors": hard_errors,
            "warnings": warnings,
            "note": note,
        }
        task_records.append(rec)

        ds = disc_stats[discipline]
        ds["total"] += 1
        ds["pass" if status == "PASS" else ("fail" if status == "FAIL" else "no_files")] += 1
        ds["hard_errors"] += hard_err_cnt
        ds["warnings"] += warn_cnt
        if reward is not None:
            ds["reward_sum"] += reward
            ds["reward_count"] += 1
        if steps is not None:
            ds["total_steps"] += steps
            ds["steps_count"] += 1

    total_tasks = len(task_records)
    pass_count = sum(1 for r in task_records if r["audit_status"] == "PASS")
    fail_count = sum(1 for r in task_records if r["audit_status"] == "FAIL")
    no_files_count = sum(1 for r in task_records if r["audit_status"] == "NO_FILES")
    with_files = pass_count + fail_count
    total_hard_errors = sum(r["hard_error_count"] for r in task_records)
    total_warnings = sum(r["warning_count"] for r in task_records)
    rewards = [r["manifest_reward"] for r in task_records if r["manifest_reward"] is not None]
    mean_reward = round(sum(rewards) / len(rewards), 4) if rewards else None

    discipline_summary = []
    for disc in sorted(disc_stats.keys()):
        ds = disc_stats[disc]
        discipline_summary.append(
            {
                "discipline": disc,
                "total": ds["total"],
                "pass": ds["pass"],
                "fail": ds["fail"],
                "no_files": ds["no_files"],
                "hard_errors": ds["hard_errors"],
                "warnings": ds["warnings"],
                "mean_manifest_reward": round(ds["reward_sum"] / ds["reward_count"], 4)
                if ds["reward_count"]
                else None,
                "mean_steps": round(ds["total_steps"] / ds["steps_count"], 1)
                if ds["steps_count"]
                else None,
            }
        )

    before_after_path = REPO_ROOT / "reports" / "constructability_before_after.json"
    bim_comparison = None
    if before_after_path.is_file():
        ba = json.loads(before_after_path.read_text(encoding="utf-8"))
        bim_comparison = {
            "before_violations": ba.get("before", {}).get("violation_count"),
            "after_violations": ba.get("after", {}).get("violation_count"),
            "ret_depth_before_m": ba.get("before", {}).get("basin", {}).get("excavation_depth_m"),
            "ret_depth_after_m": ba.get("after", {}).get("basin", {}).get("excavation_depth_m"),
            "ret_volume_after_m3": ba.get("after", {}).get("basin", {}).get("storage_volume_m3"),
            "brm_slope_before_deg": ba.get("before", {}).get("berm", {}).get("max_side_slope_angle_deg"),
            "brm_slope_after_deg": ba.get("after", {}).get("berm", {}).get("max_side_slope_angle_deg"),
            "phase_gap_before_m": ba.get("before", {}).get("phase_clearance", {}).get("min_building_clearance_m"),
            "phase_gap_after_m": ba.get("after", {}).get("phase_clearance", {}).get("min_building_clearance_m"),
            "after_cost_full": ba.get("after", {}).get("site_metrics", {}).get("cost_full"),
        }

    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_commit": _git_short_sha(),
        "verifier_loader": "v8.0 dynamic loader (importlib.util.spec_from_file_location('kv', 'ple_physics_verifier.py'))",
        "audit_mode": "audit_deliverable_files (IFC strict_mode='auto')",
        "manifest_harness_commit": (manifest.get("harness") or {}).get("commit"),
        "aggregate": {
            "total_tasks": total_tasks,
            "with_deliverables": with_files,
            "pass": pass_count,
            "fail": fail_count,
            "no_files": no_files_count,
            "pass_rate_of_with_deliverables": round(pass_count / with_files, 4) if with_files else 0.0,
            "total_hard_errors": total_hard_errors,
            "total_advisory_warnings": total_warnings,
            "mean_manifest_reward": mean_reward,
        },
        "disciplines": discipline_summary,
        "hardening_summary": [
            {
                "change": "v8.0 tamper-proof runtime (`b66fdde`)",
                "before": "Solver could overwrite `/tmp/ple_physics_verifier.py`, causing audit `AttributeError`",
                "after": "Read-only guard + `.kavach_verifier_runtime.py` dynamic loader (`force=True`)",
            },
            {
                "change": "CSV uppercase `NONE` enum (`819578b` / PR #1)",
                "before": "2 false-positive FAILs (`cooling-water-flush-plan`, `eor-review-corrections`); 25/27 passing",
                "after": "Allows exact uppercase `'NONE'` schema enum while rejecting Python `'None'` / `'null'` / `'nan'` / Excel errors",
            },
            {
                "change": "IFC constructability + `auto` mode (`819578b` + `f5aaf18`)",
                "before": "No 3D IFC basin/berm/phase checks; or sloped checks risked hard-failing spec-compliant extruded solids",
                "after": "`strict_mode='auto'` downgrades flat `RET`/vertical `BRM` to advisory warnings while hard-failing clashes, zero-volume, non-manifold Breps, and campus `<10 m` phase gap (`data-center-site-model` baseline `b66fdde` export flags 1 hard phase gap + 7 slope advisories)",
            },
            {
                "change": "Rules 5 & 6 prompt hardening (`df600c4` / PR #2)",
                "before": "2 `NO_FILES` tasks (`solar-witness-test-package`: raw REST `Unauthenticated`; `foundation-strategy`: 73 steps, no checkpoint)",
                "after": "Rule 5 mandates MCP tools + clean auth fallback; Rule 6 mandates early `G=1` `output/submission.zip` checkpoint + `audit_deliverable_files`",
            },
        ],
        "data_center_sloped_benchmark": bim_comparison,
        "tasks": task_records,
    }


def _render_markdown(report: Dict[str, Any]) -> str:
    agg = report["aggregate"]
    lines: List[str] = [
        "# 29-Task Deterministic Verification Sweep Report",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Repo Commit:** `{report['repo_commit']}`",
        f"- **Manifest Baseline Export Commit:** `{(report['manifest_harness_commit'] or '')[:7]}` (unmodified `artifacts/`)",
        f"- **Loader:** `{report['verifier_loader']}`",
        f"- **Mode:** `{report['audit_mode']}`",
        "",
        "## Aggregate KPIs",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Total Dev Tasks | {agg['total_tasks']} |",
        f"| Tasks with Deliverables | {agg['with_deliverables']} |",
        f"| **PASS** | **{agg['pass']}** |",
        f"| **FAIL** (hard error on unmodified baseline export) | **{agg['fail']}** |",
        f"| **NO_FILES** (no deliverable exported in `b96-r1`) | **{agg['no_files']}** |",
        f"| Pass Rate (of tasks with deliverables) | {agg['pass_rate_of_with_deliverables'] * 100:.2f}% ({agg['pass']}/{agg['with_deliverables']}) |",
        f"| Total Hard Errors | {agg['total_hard_errors']} |",
        f"| Total Advisory Warnings | {agg['total_advisory_warnings']} |",
        f"| Mean `manifest.json` Reward | {agg['mean_manifest_reward']:.4f} |",
        "",
        "## Discipline Breakdown",
        "",
        "| Discipline | Tasks | PASS | FAIL | NO_FILES | Hard Errors | Warnings | Mean Reward | Mean Steps |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for d in report["disciplines"]:
        lines.append(
            f"| {d['discipline']} | {d['total']} | {d['pass']} | {d['fail']} | {d['no_files']} | "
            f"{d['hard_errors']} | {d['warnings']} | {d['mean_manifest_reward']:.4f} | {d['mean_steps']:.1f} |"
        )

    lines.extend([
        "",
        "## Verifier & Harness Hardening (Before / After)",
        "",
        "| Change | Before | After |",
        "|---|---|---|",
    ])
    for h in report["hardening_summary"]:
        lines.append(f"| {h['change']} | {h['before']} | {h['after']} |")

    bc = report.get("data_center_sloped_benchmark")
    if bc:
        lines.extend([
            "",
            "### `data-center-site-model` Constructability Reference (`reports/constructability_before_after.json`)",
            "",
            f"- Unmodified `b66fdde` export (strict mode): **{bc['before_violations']}** violations "
            f"(`RET` depth `{bc['ret_depth_before_m']} m`, `BRM` slope `{bc['brm_slope_before_deg']}°`, "
            f"`DH_P1`–`DH_P2` gap `{bc['phase_gap_before_m']} m`).",
            f"- Sloped Brep reference (`--geometry-mode sloped`): **{bc['after_violations']}** violations "
            f"(`RET` depth `{bc['ret_depth_after_m']} m`, volume `{bc['ret_volume_after_m3']} m³`, "
            f"`BRM` slope `{bc['brm_slope_after_deg']}°`, `DH_P1`–`DH_P2` gap `{bc['phase_gap_after_m']} m`, "
            f"full weighted cost `{bc['after_cost_full']}` ≤ `454.7` ref).",
        ])

    lines.extend([
        "",
        "## Per-Task Audit Table (29 Tasks)",
        "",
        "| Task | Discipline | Files | Types (ZIP inner) | Reward | Steps | Audit | Err | Warn | Key Checks / Note |",
        "|---|---|---:|---|---:|---:|:---:|---:|---:|---|",
    ])
    for r in report["tasks"]:
        ft = ", ".join(r["file_types"]) if r["file_types"] else "—"
        if r["zip_inner_types"]:
            ft += f" ({', '.join(r['zip_inner_types'])})"
        rew = f"{r['manifest_reward']:.3f}" if r["manifest_reward"] is not None else "—"
        stps = str(r["trajectory_steps"]) if r["trajectory_steps"] is not None else "—"
        detail = r["note"] if r["note"] else ", ".join(r["checks_triggered"][:3])
        detail = detail.replace("|", "\\|").replace("\n", " ")
        if len(detail) > 105:
            detail = detail[:102] + "..."
        lines.append(
            f"| `{r['task']}` | {r['discipline']} | {r['file_count']} | {ft} | {rew} | {stps} | "
            f"**{r['audit_status']}** | {r['hard_error_count']} | {r['warning_count']} | {detail} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    report = run_sweep()
    for out_p in (OUT_JSON, OUT_MD):
        resolved = out_p.resolve()
        if ARTIFACTS_DIR.resolve() in resolved.parents or resolved == ARTIFACTS_DIR.resolve():
            raise RuntimeError(f"Refusing to write inside artifacts/: {resolved}")
        out_p.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(_render_markdown(report), encoding="utf-8")
    agg = report["aggregate"]
    print(
        f"Wrote {OUT_JSON.relative_to(REPO_ROOT)} and {OUT_MD.relative_to(REPO_ROOT)} | "
        f"PASS={agg['pass']} FAIL={agg['fail']} NO_FILES={agg['no_files']} "
        f"HARD_ERR={agg['total_hard_errors']} WARN={agg['total_advisory_warnings']}"
    )


if __name__ == "__main__":
    main()
