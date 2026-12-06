# Multi-Discipline Code-Gated & Verified PLE Agent Harness

An engineering agent harness for **Physical-Engineering's Last Exam (PLE)** built on `taskbridge.py` (`serve.py` / `harness.py`) and paired with `google-cloud/claude-opus-5-5` in `submission.yaml`.

## Architecture

- **`submission.yaml`**: Installs pinned Python 3.12 dependencies into `/opt/harness/venv` via `uv` and serves `{src}/serve.py` over PLE Serve Protocol v1.
- **`serve.py`**: Entrypoint invoking `taskbridge.run(harness.solve)`.
- **`harness.py`**:
  - Streamed Chat Completions (and automatic Responses API fallback) preserving signed Claude `thinking_blocks` and provider extra fields across multi-step tool loops.
  - Explicit Claude prompt cache breakpoints (`cache_control: {"type": "ephemeral"}`), parameter auto-remedy, deadline-aware exponential backoff retries, and automatic context-window compaction.
  - Full multi-server MCP discovery (`<server>__<tool>` direct binding for small catalogs, `mcp_find` / `mcp_call` search for large catalogs) and read-back state verification.
  - Cached multimodal PDF & image inspection (`inspect_pdf_or_image`) combining in-memory PDF caching, multi-page `pdfplumber` text/table extraction, and multi-page high-DPI `pypdfium2` PNG vision rendering.
  - Early deliverable checkpointing, two-stage `G=1` + `O'->1.0` constraint/optimization guidance, post-critic deliverable format auditing (`audit_deliverables`), and a fresh-context, read-only Senior Reviewer (`VERIFIER`) loop.
- **`ple_physics_verifier.py`**: Standalone engineering computation, `verify_constraint_ledger`, `optimize_discrete_catalog`, `verify_ifc_file_geometry` (3D AABB clash/hierarchy check), CAD/DXF writer, clean `.zip` packager, and recursive ZIP + cached-XLSX-formula deliverable audit module injected into `/tmp/ple_physics_verifier.py`.

## Verification

Run local verification (requires Linux/WSL2 + Docker + `MODEL_PROXY_URL` / `MODEL_PROXY_KEY`):

```bash
uv run python -m kit check ../ple-submission --cancel-test
uv run python eval/run.py ../ple-submission --env-file local.env
```
