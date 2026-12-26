# 29-Task Deterministic Verification Sweep Report

- **Generated (UTC):** `2026-12-26T14:30:16Z`
- **Repo Commit:** `603f568`
- **Manifest Baseline Export Commit:** `6ab05b9` (unmodified `artifacts/`)
- **Loader:** `v8.0 dynamic loader (importlib.util.spec_from_file_location('kv', 'ple_physics_verifier.py'))`
- **Mode:** `audit_deliverable_files (IFC strict_mode='auto')`

## Aggregate KPIs

| Metric | Value |
|---|---:|
| Total Dev Tasks | 29 |
| Tasks with Deliverables | 27 |
| **PASS** | **26** |
| **FAIL** (hard error on unmodified baseline export) | **1** |
| **NO_FILES** (no deliverable exported in `b96-r1`) | **2** |
| Pass Rate (of tasks with deliverables) | 96.30% (26/27) |
| Total Hard Errors | 1 |
| Total Advisory Warnings | 7 |
| Mean `manifest.json` Reward | 0.4912 |

## Discipline Breakdown

| Discipline | Tasks | PASS | FAIL | NO_FILES | Hard Errors | Warnings | Mean Reward | Mean Steps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Civil / Site / BIM | 7 | 6 | 1 | 0 | 1 | 7 | 0.6781 | 57.0 |
| Electrical / DER / Utility | 9 | 8 | 0 | 1 | 0 | 0 | 0.4822 | 86.7 |
| Fire / CFD | 3 | 3 | 0 | 0 | 0 | 0 | 0.6600 | 57.0 |
| Mechanical / MEP | 4 | 4 | 0 | 0 | 0 | 0 | 0.2885 | 127.5 |
| Structural / Construction | 6 | 5 | 0 | 1 | 0 | 0 | 0.3376 | 96.8 |

## Verifier & Harness Hardening (Before / After)

| Change | Before | After |
|---|---|---|
| v8.0 tamper-proof runtime (`b66fdde`) | Solver could overwrite `/tmp/ple_physics_verifier.py`, causing audit `AttributeError` | Read-only guard + `.kavach_verifier_runtime.py` dynamic loader (`force=True`) |
| CSV uppercase `NONE` enum (`819578b` / PR #1) | 2 false-positive FAILs (`cooling-water-flush-plan`, `eor-review-corrections`); 25/27 passing | Allows exact uppercase `'NONE'` schema enum while rejecting Python `'None'` / `'null'` / `'nan'` / Excel errors |
| IFC constructability + `auto` mode (`819578b` + `f5aaf18`) | No 3D IFC basin/berm/phase checks; or sloped checks risked hard-failing spec-compliant extruded solids | `strict_mode='auto'` downgrades flat `RET`/vertical `BRM` to advisory warnings while hard-failing clashes, zero-volume, non-manifold Breps, and campus `<10 m` phase gap (`data-center-site-model` baseline `b66fdde` export flags 1 hard phase gap + 7 slope advisories) |
| Rules 5 & 6 prompt hardening (`df600c4` / PR #2) | 2 `NO_FILES` tasks (`solar-witness-test-package`: raw REST `Unauthenticated`; `foundation-strategy`: 73 steps, no checkpoint) | Rule 5 mandates MCP tools + clean auth fallback; Rule 6 mandates early `G=1` `output/submission.zip` checkpoint + `audit_deliverable_files` |

### `data-center-site-model` Constructability Reference (`reports/constructability_before_after.json`)

- Unmodified `b66fdde` export (strict mode): **8** violations (`RET` depth `0.3 m`, `BRM` slope `90.0°`, `DH_P1`–`DH_P2` gap `5.0 m`).
- Sloped Brep reference (`--geometry-mode sloped`): **0** violations (`RET` depth `2.0 m`, volume `2457.8 m³`, `BRM` slope `26.57°`, `DH_P1`–`DH_P2` gap `20.0 m`, full weighted cost `448.41` ≤ `454.7` ref).

## Per-Task Audit Table (29 Tasks)

| Task | Discipline | Files | Types (ZIP inner) | Reward | Steps | Audit | Err | Warn | Key Checks / Note |
|---|---|---:|---|---:|---:|:---:|---:|---:|---|
| `backfeed-energization-reply` | Electrical / DER / Utility | 3 | .docx, .log, .txt | 1.000 | 69 | **PASS** | 0 | 0 | docx_valid |
| `cooling-water-flush-plan` | Mechanical / MEP | 1 | .zip (.csv, .json, .md) | 0.461 | 111 | **PASS** | 0 | 0 | zip_check |
| `data-center-site-model` | Civil / Site / BIM | 1 | .ifc | 1.000 | 39 | **FAIL** | 1 | 7 | model.ifc: Phase constructability clearance violation: DH_P1(P1) <-> DH_P2(P2) is 5.00 m < required 10... |
| `data-hall-device-takeoff` | Electrical / DER / Utility | 1 | .zip (.csv, .md) | 0.383 | 151 | **PASS** | 0 | 0 | zip_check |
| `data-hall-mep-routing` | Mechanical / MEP | 1 | .py | 0.000 | 124 | **PASS** | 0 | 0 |  |
| `data-hall-mep-routing-offset` | Mechanical / MEP | 1 | .py | 0.000 | 160 | **PASS** | 0 | 0 |  |
| `division-26-specifications` | Electrical / DER / Utility | 1 | .zip (.docx, .xlsx) | 0.349 | 137 | **PASS** | 0 | 0 | zip_check |
| `emergency-spillway-check` | Civil / Site / BIM | 1 | .docx | 0.622 | 68 | **PASS** | 0 | 0 | docx_valid |
| `engineers-estimate-check` | Civil / Site / BIM | 1 | .docx | 0.543 | 39 | **PASS** | 0 | 0 | docx_valid |
| `eor-review-corrections` | Structural / Construction | 1 | .zip (.csv, .md, .xlsx) | 0.302 | 125 | **PASS** | 0 | 0 | zip_check |
| `fill-compaction-acceptance` | Civil / Site / BIM | 3 | .docx, .xlsx | 0.676 | 58 | **PASS** | 0 | 0 | docx_valid, xlsx_valid |
| `fire-solve-convergence` | Fire / CFD | 2 | .docx, .eml | 0.636 | 65 | **PASS** | 0 | 0 | docx_valid |
| `fire-test-validation-memo` | Fire / CFD | 1 | .docx | 0.808 | 65 | **PASS** | 0 | 0 | docx_valid |
| `footing-settlement-verification` | Civil / Site / BIM | 2 | .docx | 0.532 | 66 | **PASS** | 0 | 0 | docx_valid |
| `foundation-strategy` | Structural / Construction | 0 | — | 0.000 | 73 | **NO_FILES** | 0 | 0 | No deliverable written (`manifest files={}`). Ran 73 steps (mostly `opt.py`/`campus.py` sweeps), stopp... |
| `frame-extension-method` | Structural / Construction | 1 | .zip (.csv, .json, .md) | 0.806 | 81 | **PASS** | 0 | 0 | zip_check |
| `heat-rejection-life-cycle-cost` | Mechanical / MEP | 1 | .zip (.csv, .dxf, .md, .xlsx) | 0.692 | 115 | **PASS** | 0 | 0 | zip_check |
| `landscape-sheet-revision` | Civil / Site / BIM | 1 | .docx | 0.857 | 60 | **PASS** | 0 | 0 | docx_valid |
| `les-mesh-resolution` | Fire / CFD | 1 | .docx | 0.537 | 41 | **PASS** | 0 | 0 | docx_valid |
| `lv-cable-sizing` | Electrical / DER / Utility | 1 | .zip (.csv, .dxf, .md, .xlsx) | 0.907 | 76 | **PASS** | 0 | 0 | zip_check |
| `mv-conveyance-study` | Electrical / DER / Utility | 1 | .zip (.md, .xlsx) | 0.353 | 90 | **PASS** | 0 | 0 | zip_check |
| `permission-to-operate-memo` | Electrical / DER / Utility | 3 | .docx, .log, .txt | 0.909 | 90 | **PASS** | 0 | 0 | docx_valid |
| `pre-application-capacity-response` | Electrical / DER / Utility | 3 | .docx, .log, .txt | 0.231 | 91 | **PASS** | 0 | 0 | docx_valid |
| `roof-deck-design` | Structural / Construction | 1 | .zip (.dxf, .md, .xlsx) | 0.286 | 97 | **PASS** | 0 | 0 | zip_check |
| `seismic-diaphragm-shear` | Structural / Construction | 1 | .zip (.dxf, .json, .md, .xlsx) | 0.316 | 94 | **PASS** | 0 | 0 | zip_check |
| `shoring-design-verification` | Civil / Site / BIM | 3 | .docx, .pdf | 0.516 | 69 | **PASS** | 0 | 0 | docx_valid |
| `solar-supplemental-review` | Electrical / DER / Utility | 1 | .docx | 0.208 | 54 | **PASS** | 0 | 0 | docx_valid |
| `solar-witness-test-package` | Electrical / DER / Utility | 0 | — | 0.000 | 22 | **NO_FILES** | 0 | 0 | No deliverable written (`manifest files={}`). Ran 22 steps; probed local ports/creds and hit OpenProje... |
| `wind-diaphragm-shear` | Structural / Construction | 1 | .zip (.dxf, .md, .pdf, .xlsx) | 0.316 | 111 | **PASS** | 0 | 0 | zip_check |
