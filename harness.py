#!/usr/bin/env python3
"""
harness.py (v8.0 Rank-1 Verified Multi-Discipline Engineering Agent Harness)
Combines battle-tested OpenAI/Claude/Gemini streaming, signed thinking-block
preservation, prompt caching, automatic context compaction, full multi-server
MCP discovery + state read-back, cached multi-page PDF/image vision, CAD/IFC
3D clash & visual inspection, early deliverable checkpointing, G=1/O'->1.0
optimization loops, tamper-proof verifier runtime, and independent Critic loop.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import pathlib
import posixpath
import re
import shlex
import sys
import types
from typing import Any, Optional

import openai
import taskbridge

MODEL = os.environ.get("MODEL_NAME", "claude-opus-5-5")
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
EFFORT = os.environ.get("REASONING_EFFORT") or (
    "max" if any(m in MODEL.lower() for m in MAX_EFFORT_MODELS) else "high"
)
RESPONSES_MODELS = ("gpt-6",)
RESPONSES_ONLY = re.compile(
    r"/v1/responses|not supported.{0,80} in /v1/chat/completions"
)
CACHE_MARK = "claude" in MODEL.lower()
COMPACT_AT_TOKENS = int(os.environ.get("COMPACT_AT_TOKENS", "150000"))
TOOL_RESULT_CHARS = 30_000
DIRECT_MCP_CHARS = 40_000
MAX_TOOLS = 128
KEEP_RECENT_RESULTS = 12
FINISH_MARGIN_SEC = 180
VERIFIER_MIN_LEFT_SEC = 240
MAX_VERIFY_ROUNDS = 2
MAX_TURNS_SAFETY_CAP = 250
RETRY_WAITS = (5, 15, 30, 60, 120)

CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many"
    r" tokens|prompt is too long|maximum prompt length"
    r"|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
WINDOW_RE = re.compile(
    r"maximum context length (?:is |of )?(\d+)"
    r"|context (?:window|length|size)(?: limit)?(?: is| of)? (\d+)"
    r"|tokens? > (\d+) maximum|maximum number of tokens allowed \((\d+)\)"
    r"|maximum prompt length is (\d+)",
    re.I,
)
PROMPT_RE = re.compile(
    r"(\d+) input tokens|(\d+) in the messages|prompt is too long: (\d+)"
    r"|input token count \((\d+)\)|request contains (\d+) tokens",
    re.I,
)
MIN_OUTPUT = 1024
UNREAD_KEEP = 600
CONTEXT_MARGIN = 1024
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not"
    r" (allowed|permitted)"
    r"|extra (inputs|fields)|unexpected",
    re.I,
)
CALL_FIELDS = {"index", "id", "type", "function"}
FUNCTION_FIELDS = {"name", "arguments"}
DELTA_FIELDS = {
    "role",
    "content",
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "annotations",
    "reasoning_content",
    "reasoning",
}
BAD_REQUEST = frozenset({
    "invalid_request_error",
    "context_length_exceeded",
    "invalid_value",
    "invalid_prompt",
})

VERIFIER_LIB_PATH = pathlib.Path(__file__).with_name("ple_physics_verifier.py")


def _load_verifier_code() -> str:
  """Reads ple_physics_verifier.py beside harness.py for container injection."""
  if VERIFIER_LIB_PATH.is_file():
    return VERIFIER_LIB_PATH.read_text(encoding="utf-8")
  return ""


def _create_client() -> openai.AsyncOpenAI:
  """Initializes the AsyncOpenAI client from evaluator-injected environment vars."""
  return openai.AsyncOpenAI(
      base_url=os.environ.get("OPENAI_BASE_URL") or os.environ.get("MODEL_BASE_URL"),
      api_key=os.environ.get("OPENAI_API_KEY") or os.environ.get("MODEL_API_KEY") or "none",
      max_retries=0,
      timeout=900,
  )


client: Optional[openai.AsyncOpenAI] = None


def get_client() -> openai.AsyncOpenAI:
  """Returns the singleton AsyncOpenAI client, creating it on first use."""
  global client
  if client is None:
    client = _create_client()
  return client


SYSTEM_PROMPT = """You are an autonomous Principal Physical Engineer solving a task inside an isolated Linux container (no internet access). Your built-in tools act inside it starting in `{workdir}`: `bash`, `read_file`, `write_file`, `edit_file`, `inspect_pdf_or_image`, and `audit_deliverables`.{mcp}

MANDATORY ENGINEERING WORKFLOW:
1. READ, DISCOVER & EXTRACT CONSTRAINT LEDGER FIRST:
   - Read the full instruction and inspect files across `{workdir}`, `/app`, `/filesystem`, and `/app/tools/.apps_data/` (plus any MCP tools) before writing deliverables.
   - Check dates, addenda, and revision numbers when multiple documents exist so superseding revisions always override older sheets.
   - For PDF plans, drawings, schedules, or scanned exhibits, use `inspect_pdf_or_image` to extract text/tables AND visually read high-resolution rendered crops.
   - Build an explicit constraint checklist (`verify_constraint_ledger` in `/tmp/ple_physics_verifier.py`) covering every code limit, safety margin, clearance, filename, and revision rule. Missing even ONE hard constraint sets `G=0` and caps score at `0.40`.
2. STRICT SCOPE ON SIMPLE TASKS:
   - When the task explicitly asks for specific output file(s) and says not to create any other files, obey strictly: create only the requested file(s) with exact content, verify them, and reply concisely.
3. ZERO MENTAL ARITHMETIC — PYTHON VERIFICATION, ROBUST `G=1`, & PERSISTENT MODULE:
   - Never guess calculations, unit conversions, load combinations, LTB buckling, diaphragm shear, NEC voltage drop/derating, Colebrook-White hydraulics, psychrometrics, CFD/GCI, 3D MEP clash/clearance, settlement, or life-cycle costs in prose.
   - Use `/tmp/ple_physics_verifier.py` via `bash` (`aisc_lrfd_beam_check`, `select_optimal_aisc_beam`, `aisc_beam_column_interaction`, `asce7_seismic_design_basis`, `asce7_diaphragm_wind_and_seismic_shear`, `nec_feeder_voltage_drop`, `neher_mcgrath_and_lv_cable_optimizer`, `electrical_fault_and_pf_correction`, `colebrook_white_exact`, `darcy_weisbach_lcc_25yr`, `pump_affinity_and_npsha`, `heat_exchanger_lmtd_ntu`, `hvac_psychrometrics_coil`, `cfd_les_fire_mesh_and_validation_metrics`, `segment_to_aabb`, `mep_aabb_clash_and_clearance_check`, `verify_ifc_file_geometry`, `verify_ifc_constructability`, `verify_ifc_mep_connectivity_and_junctions`, `verify_stormwater_basin_constructability`, `verify_berm_slope_constructability`, `verify_phase_constructability_clearance`, `civil_earthwork_and_settlement`, `manning_open_channel_and_rational`, `terzaghi_bearing_capacity`, `pipeline_network_cost_optimizer`, `optimize_discrete_catalog`, `verify_constraint_ledger`, `write_valid_minimal_dxf`, `verify_zip_package_completeness`, `package_and_verify_submission_zip`, `audit_deliverable_files`).
   - Scoring is `s = 0.4*p + 0.6*G*O'`. First guarantee 100% hard constraint compliance (`G=1`), THEN run a second numerical/discrete optimization pass (`scipy.optimize`, `optimize_discrete_catalog`, shortest-path/cost sweep) to minimize installed cost/weight/routing while maintaining `G=1`.
   - **Zero-Gambling Robust Feasibility Guard:** Whenever any requirement has an ambiguous interpretation (e.g., fastener/anchor count rounding, alternate load or torsion sign convention, boundary-line rounding, or unlisted construction/erection stage), NEVER gamble on the looser reading to save 1–5% cost when budget headroom exists — design to satisfy `G=1` under ALL plausible readings (forfeiting `G` destroys `0.60` of total score).
   - **Persistent Solver & Drawing-Cache Discipline:** Maintain ONE persistent Python solver module (e.g., `/tmp/work/model.py`) updated cleanly via `edit_file` instead of rewriting dozens of inline heredocs. Inspect each full drawing/image once and use `crop_box` ROI zooms for detail checks rather than re-reading identical full PNGs.
4. CAD / BIM (.ifc / .dxf) & WORKBOOK (.xlsx) RIGOR:
   - For any 3D IFC/BIM or 2D DXF deliverable: run `verify_ifc_file_geometry` (which includes `verify_ifc_constructability` — recessed stormwater basin depth/volume/slopes, berm earthwork side slopes <= 34 deg with base_width > top_width, Phase 1/2 heavy-equipment clearance >= 10 m with zero cross-phase encroachment — AND `verify_ifc_mep_connectivity_and_junctions` checking un-trimmed same-service solid self-overlaps and declared port/riser snap distance <= 10 mm) AND render orthographic Top (`XY`) + Side (`XZ`/`YZ`) plots to `/tmp/preview_*.png` (NEVER inside deliverable folders) and inspect them visually with `inspect_pdf_or_image`.
   - For `.xlsx` workbooks and `templates/`: inspect EVERY file in `templates/` first (all sheet names, column headers, units, enums, and notes) and preserve schemas verbatim. After creating or editing any `.xlsx` workbook with formulas, recalculate it with LibreOffice headless (`libreoffice --headless --convert-to xlsx --outdir <dir> <file>`) if available, and verify via `audit_deliverable_files` that cached values are populated (so `data_only=True` never reads `None`) and zero Excel error tokens (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`, `#NULL!`) exist. Prefer live Excel formulas (`=`) on calculation sheets.
   - For `submission.zip`: NEVER run `zip submission.zip ...` on top of an existing archive (which can leave stale members); always remove any old `submission.zip` first or use `package_and_verify_submission_zip` + `audit_deliverables`.
5. MCP WORLD-APP DISCIPLINE & CONFIDENTIALITY:
   - Never probe local ports, `/opt/*` credentials, or call raw REST/GraphQL/`curl` endpoints for OpenProject (`/api/v3`), Wiki.js (`/graphql`), Nextcloud, or other world apps via `bash` — always use exposed MCP tools (`<server>__<tool>`, `mcp_find`, `mcp_call`) and verify created items via MCP read tools before finishing.
   - If any app endpoint or tool returns an auth error (`401`/`403`/`Unauthenticated`/`not authorized`), do NOT retry raw HTTP/scraping loops: switch immediately to the corresponding MCP tool, or if no working MCP tool exists, note the access gap explicitly and complete the deliverable from available filesystem records.
   - **ACL & Confidentiality Check:** Before uploading files or posting comments/notes in shared folders, trackers, or world apps, check reader/group permissions (ACLs) and NEVER place third-party applicant PII or confidential identifiers inside external-readable spaces.
6. EARLY CHECKPOINTING & EXACT DELIVERABLES:
   - As soon as you have a valid, feasible (`G=1`) baseline — well before exhausting your step or time budget (never spend extended optimization loops with zero files on disk) — write and package a complete baseline `output/submission.zip` (or primary deliverable) using `package_and_verify_submission_zip` + `audit_deliverable_files`.
   - After that checkpoint is safely on disk, iteratively optimize (`O'->1.0`) and cleanly overwrite `output/submission.zip` (never appending onto a stale archive), re-running `audit_deliverable_files` after each overwrite.
   - You have about {minutes} minutes in total; remaining time appears after tool results.
   - When all deliverables are verified on disk, stop calling tools and write a complete final summary citing created paths, verified numerical results, and governing code checks."""

VERIFIER_SYSTEM = """You are an independent Senior Engineering Reviewer auditing deliverables created in `{workdir}` inside a Linux container (no internet access).
You ONLY inspect and verify using `bash`, `read_file`, `inspect_pdf_or_image`, `audit_deliverables`, and read-only MCP tools — DO NOT create, overwrite, or modify any project files.

Audit every requirement rigorously against the original task instruction:
1. DELIVERABLE & FORMAT INTEGRITY: Exact file paths, filenames, ZIP members, DOCX/PDF/IFC/DXF validity, XLSX live formulas and cached values (after creating/editing any formula `.xlsx`, recalculate via `libreoffice --headless --convert-to xlsx --outdir <dir> <file>` if available and verify via `audit_deliverable_files` that cached values are populated and zero `#REF!`/`#DIV/0!`/`#VALUE!`/`#NAME?`/`#N/A` error tokens exist; flag calculation sheets with >= 10 numeric cells and 0 formulas), and zero stray debug files inside deliverable folders.
2. HARD CONSTRAINT, GEOMETRY & ZERO-GAMBLING AUDIT (`G = 1`): Verify EVERY numerical limit, code constraint (`DCR <= 1.0`, settlement, bearing, voltage drop, ampacity, 3D clearances/clashes across beams/sprinklers/pipes, civil/BIM constructability via `verify_ifc_constructability`, and intra-service MEP junction overlaps / port snap tolerances via `verify_ifc_mep_connectivity_and_junctions`), and addendum supersession—recompute critical numbers in Python if needed. **Reject** any candidate final answer that admits an unmitigated hard-limit failure, unverified critical interpretation, or "probability guess" while budget/cost-cap headroom remains; require `G=1` across all plausible readings.
3. COST / OBJECTIVE OPTIMIZATION HEADROOM (`O' -> 1.0`): If this is a design/sizing/routing optimization task, check whether the solution stopped at an overly conservative baseline (`DCR` far below 1.0 / obvious cost or routing excess) when substantial time remains. Flag concrete optimization headroom if cost/objective can clearly be tightened safely without gambling on `G=1`.
4. EXTERNAL MCP STATE, CONFIDENTIALITY & FINAL SUMMARY: If MCP servers exist, read back sent emails/tickets/work packages to confirm they exist cleanly; check folder/tracker ACLs and reader groups to ensure no third-party applicant PII or confidential identifiers were exposed in external-readable spaces; verify `final_message` accurately matches disk files and numbers.
5. PLACEHOLDERS & CROSS-FILE CONSISTENCY: Reject final outputs containing unfilled placeholders (`TODO`/`TBD`/`[INSERT ...]`) or mismatched headline numbers between narrative memos/reports and accompanying `.xlsx`/`.json` calculations.

If EVERY check passes cleanly with no glaring unoptimized headroom, reply with the single word PASS and nothing else.
Otherwise reply with a concise numbered list of concrete gaps, citing exact paths, failing checks, and numbers so the engineer can fix them immediately."""

MCP_DIRECT = """

<discovered_mcp_tools>
The following local MCP servers and tools were pre-discovered before step 1 (exposed directly as `<server>__<tool>` — never scan ports or probe REST APIs via bash):
{catalog}
</discovered_mcp_tools>"""

MCP_CATALOG = """

<discovered_mcp_tools>
The following local MCP servers and tools were pre-discovered before step 1. Use `mcp_find` to inspect schemas and `mcp_call` to invoke them (never waste turns scanning ports or probing REST APIs via bash):
{catalog}
</discovered_mcp_tools>"""

SUMMARY_PROMPT = (
    "The conversation is getting long, so earlier turns will be removed. "
    "Write concise technical notes that let you continue seamlessly: exact task requirements, "
    "findings from files/drawings/MCP, every created or modified file (path and current state), "
    "verified numerical results and decisions so far, and remaining work."
)


def tool_def(
    name: str, description: str, required: list[str], **properties: Any
) -> dict[str, Any]:
  """Builds an OpenAI function-tool specification dictionary."""
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": properties,
              "required": required,
          },
      },
  }


CORE_TOOLS = [
    tool_def(
        "bash",
        "Run a bash command in the task container and return exit code and output. Each call starts a fresh shell in workdir; only files persist.",
        ["command"],
        command={"type": "string"},
        timeout_sec={"type": "integer", "description": "Stop command after this many seconds (default 120, max 600)."},
    ),
    tool_def(
        "read_file",
        "Read a UTF-8 text file from the task container.",
        ["path"],
        path={"type": "string"},
    ),
    tool_def(
        "write_file",
        "Create or overwrite a text file in the task container; parent directories are created.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={"type": "boolean", "description": "Append to existing file instead of overwriting."},
    ),
    tool_def(
        "edit_file",
        "Replace exact text in a text file inside the task container.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
    tool_def(
        "inspect_pdf_or_image",
        "Inspect a PDF page (text, extracted tables, and high-res rendered PNG image sent directly to vision) or an image file (.png/.jpg) from the task container. Optional normalized crop_box=[x0, y0, x1, y1] in 0..1.",
        ["path"],
        path={"type": "string", "description": "Path to PDF or image file in task container."},
        page_number={"type": "integer", "description": "1-indexed PDF page number (default 1)."},
        crop_box={
            "type": "array",
            "items": {"type": "number"},
            "description": "Optional [x0, y0, x1, y1] normalized crop coordinates in [0.0, 1.0].",
        },
        pages={
            "type": "array",
            "items": {"type": "integer"},
            "description": "Optional list of up to 4 1-indexed PDF pages to render in one call.",
        },
        dpi={"type": "integer", "description": "Render resolution in DPI (default 200, max 300)."},
    ),
    tool_def(
        "audit_deliverables",
        "Run deterministic multi-format deliverable validation on created files (.docx, .xlsx, .csv, .json, .dxf, .ifc, .zip, .py, .md) inside the task container.",
        ["paths"],
        paths={"type": "array", "items": {"type": "string"}, "description": "List of file paths to validate."},
    ),
]
READ_ONLY_NAMES = {"bash", "read_file", "inspect_pdf_or_image", "audit_deliverables"}
MCP_CATALOG_TOOLS = [
    tool_def(
        "mcp_find",
        "Search the task's MCP tools matching a query and inspect their JSON parameter schemas.",
        ["query"],
        query={"type": "string", "description": "Tool name or keywords describing capability needed."},
    ),
    tool_def(
        "mcp_call",
        "Invoke one of the task's MCP tools by exact catalog name.",
        ["tool", "arguments"],
        tool={"type": "string"},
        arguments={"type": "object"},
    ),
]


def clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
  """Truncates `text` in the middle if it exceeds `limit` characters."""
  if len(text) <= limit:
    return text
  head = limit * 2 // 3
  return f"{text[:head]}\n[... {len(text) - limit} characters cut ...]\n{text[-(limit - head):]}"


def parse_arguments(call: dict[str, Any]) -> dict[str, Any] | str:
  """Parses JSON arguments and rewrites invalid calls to '{}' so history stays API-valid."""
  def reject(constant: str) -> None:
    raise ValueError(f"{constant} is not valid JSON")

  try:
    args = json.loads(call["arguments"] or "{}", parse_constant=reject)
    if not isinstance(args, dict):
      raise ValueError("arguments must be a JSON object")
    call["arguments"] = json.dumps(args, ensure_ascii=False).encode("utf-8", "replace").decode("utf-8")
    return args
  except ValueError as exc:
    call["arguments"] = "{}"
    return f"error: invalid JSON arguments ({exc}); send the tool call again"


def unique_name(name: str, taken: Any) -> str:
  """Truncates function name to <= 64 chars and ensures uniqueness."""
  candidate, n = name[:64], 1
  while candidate in taken:
    n += 1
    candidate = f"{name[:63 - len(str(n))]}_{n}"
  return candidate


def visible(text: str) -> str:
  """Strips inline `<think>...</think>` blocks from response content."""
  return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def extra_fields(part: Any, known: set[str]) -> dict[str, Any]:
  """Extracts provider-specific `model_extra` fields not in `known`."""
  fields = getattr(part, "model_extra", None) or {}
  return {k: v for k, v in fields.items() if k not in known and v is not None}


def thinking_blocks(blocks: list[dict[str, Any]], new: list[Any]) -> list[dict[str, Any]]:
  """Accumulates streamed Claude `thinking_blocks` deltas."""
  out = [dict(b) for b in blocks]
  for b in new:
    if not isinstance(b, dict):
      continue
    last = out[-1] if out else None
    if (
        last is None
        or last.get("signature")
        or last.get("data")
        or b.get("data")
        or last.get("type") != b.get("type")
    ):
      out.append(dict(b))
      continue
    last["thinking"] = (last.get("thinking") or "") + (b.get("thinking") or "")
    if b.get("signature"):
      last["signature"] = b["signature"]
  return out


def merged(old: Any, new: Any, key: str = "") -> Any:
  """Merges streamed delta extra fields recursively."""
  if key == "thinking_blocks" and isinstance(new, list):
    return thinking_blocks(old if isinstance(old, list) else [], new)
  if isinstance(old, dict) and isinstance(new, dict):
    return {**old, **{k: merged(old.get(k), v, k) for k, v in new.items()}}
  if isinstance(old, list) and isinstance(new, list):
    return old + new
  return new


def signed(block: Any) -> bool:
  """Returns True if Claude thinking block carries a valid signature or redacted data."""
  return isinstance(block, dict) and bool(block.get("signature") or block.get("data"))


def drop_thinking(message: dict[str, Any], unless: Any = lambda _: False) -> dict[str, Any]:
  """Filters unsigned thinking blocks so Anthropic tool loops remain valid."""
  if isinstance(message.get("thinking_blocks"), list):
    message["thinking_blocks"] = [b for b in message["thinking_blocks"] if unless(b)]
  fields = message.get("provider_specific_fields")
  if isinstance(fields, dict) and isinstance(fields.get("thinking_blocks"), list):
    message["provider_specific_fields"] = {
        **fields,
        "thinking_blocks": [b for b in fields["thinking_blocks"] if unless(b)],
    }
  return message


def marked(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Adds Claude explicit prompt cache breakpoints on system prompt and newest message."""
  if not CACHE_MARK or not messages:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}],
      }
    elif isinstance(content, list) and content:
      last_block = content[-1]
      if isinstance(last_block, dict):
        out[i] = {
            **m,
            "content": [*content[:-1], {**last_block, "cache_control": {"type": "ephemeral"}}],
        }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


def response_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Converts internal Chat Completions message list into Responses API input items."""
  items: list[dict[str, Any]] = []
  for m in messages:
    if m["role"] == "tool":
      items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
    elif m["role"] != "assistant":
      content = m["content"]
      if isinstance(content, list):
        conv = []
        for b in content:
          if isinstance(b, dict) and b.get("type") == "image_url":
            conv.append({"type": "input_image", "image_url": (b.get("image_url") or {}).get("url", "")})
          elif isinstance(b, dict) and b.get("type") == "text":
            conv.append({"type": "input_text", "text": b.get("text", "")})
          else:
            conv.append(b)
        items.append({"role": m["role"], "content": conv})
      else:
        items.append({"role": m["role"], "content": content})
    elif "output_items" in m:
      calls = iter(m.get("tool_calls") or [])
      for item in m["output_items"]:
        call = next(calls, None) if item.get("type") == "function_call" else None
        if call:
          item = {
              **item,
              "call_id": call["id"],
              "name": call["function"]["name"],
              "arguments": call["function"]["arguments"],
          }
        items.append(item)
    else:
      if m.get("content"):
        items.append({"role": "assistant", "content": m["content"]})
      items += [
          {
              "type": "function_call",
              "call_id": c["id"],
              "name": c["function"]["name"],
              "arguments": c["function"]["arguments"],
          }
          for c in m.get("tool_calls") or []
      ]
  return items


def chat_usage(usage: Any) -> Any:
  """Normalizes Responses API usage onto Chat Completions usage shape."""
  if usage is None:
    return None
  details = getattr(usage, "input_tokens_details", None)
  return types.SimpleNamespace(
      prompt_tokens=usage.input_tokens or 0,
      completion_tokens=usage.output_tokens or 0,
      prompt_tokens_details=types.SimpleNamespace(
          cached_tokens=getattr(details, "cached_tokens", 0) or 0
      ),
  )


class MCPServer(taskbridge.MCPClient):
  """Wrapper around taskbridge.MCPClient storing discovered tool definitions."""

  def __init__(self, session: taskbridge.Session, server_spec: dict[str, Any]):
    super().__init__(session, server_spec["url"], client="kavach-ple-harness")
    self.name = str(server_spec.get("name") or "mcp")
    self.tools: list[dict[str, Any]] = []

  async def start(self) -> None:
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(self, name: str, arguments: dict[str, Any]) -> str:
    result = await self.call_tool(name, arguments)
    parts = []
    content = result.get("content") if isinstance(result.get("content"), list) else []
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind == "resource":
        parts.append(json.dumps(item.get("resource"))[:TOOL_RESULT_CHARS])
      elif kind == "resource_link":
        parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'unknown'} content omitted]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class Reply:
  """Accumulates a streamed completion reply, extra reasoning/signature fields, and tool calls."""

  def __init__(self) -> None:
    self.text, self.reasoning = "", ""
    self.calls: dict[int, dict[str, Any]] = {}
    self.usage: Any = None
    self.finish: Optional[str] = None
    self.extra: dict[str, Any] = {}
    self._by_index: dict[int, int] = {}
    self._by_id: dict[str, int] = {}
    self._last: Optional[int] = None

  def add_call(self, part: Any) -> None:
    index = getattr(part, "index", None)
    call_id = getattr(part, "id", None) or ""
    function = getattr(part, "function", None)
    name = (getattr(function, "name", None) or "") if function else ""
    key = self._by_index.get(index) if index is not None else None
    if key is not None and call_id and self.calls[key]["id"] not in ("", call_id):
      key = None
    if key is not None and not call_id and name and self._another_call(self.calls[key], name):
      key = None
    if key is None and call_id:
      key = self._by_id.get(call_id)
    if (
        key is None
        and index is None
        and not call_id
        and self._last is not None
        and not (name and self._another_call(self.calls[self._last], name))
    ):
      key = self._last
    if key is None:
      key = len(self.calls)
      self.calls[key] = {"id": "", "name": "", "arguments": "", "extra": {}, "function_extra": {}}
    if index is not None:
      self._by_index[index] = key
    if call_id:
      self._by_id[call_id] = key
    call = self.calls[key]
    call["id"] = call["id"] or call_id
    call["name"] = call["name"] or name
    call["arguments"] += (getattr(function, "arguments", None) or "") if function else ""
    call["extra"] = merged(call["extra"], extra_fields(part, CALL_FIELDS))
    if function:
      call["function_extra"] = merged(call["function_extra"], extra_fields(function, FUNCTION_FIELDS))
    self._last = key

  @staticmethod
  def _another_call(call: dict[str, Any], name: str) -> bool:
    if not call["name"]:
      return False
    if name != call["name"]:
      return True
    try:
      return isinstance(json.loads(call["arguments"]), dict)
    except ValueError:
      return False

  def message(self) -> dict[str, Any]:
    message: dict[str, Any] = {**self.extra, "role": "assistant", "content": self.text or None}
    if self.calls:
      message["tool_calls"] = [
          {
              **c["extra"],
              "id": c["id"],
              "type": "function",
              "function": {**c["function_extra"], "name": c["name"], "arguments": c["arguments"]},
          }
          for c in self.calls.values()
      ]
    if self.reasoning:
      message["reasoning_content"] = self.reasoning
    return drop_thinking(message, unless=signed)


class OutOfTime(Exception):
  pass


class CutOff(asyncio.TimeoutError):
  pass


class StreamBadRequest(openai.OpenAIError):
  pass


class StreamCut(openai.OpenAIError):
  pass


def stream_error(error: Any) -> openai.OpenAIError:
  def field(name: str) -> Any:
    return error.get(name) if isinstance(error, dict) else getattr(error, name, None)

  msg = str(field("message") or "")
  if ({field("type"), field("code")} & BAD_REQUEST) or CONTEXT_FULL.search(msg):
    return StreamBadRequest(msg)
  return StreamCut(f"stream error: {msg}")


async def connect_all_mcp(
    session: taskbridge.Session,
) -> tuple[dict[str, tuple[MCPServer, dict[str, Any]]], list[dict[str, Any]], str]:
  """Initializes every MCP server in session.mcp_servers and returns (registry, tools_list, prompt_note)."""
  registry: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
  for s_spec in session.mcp_servers:
    server = MCPServer(session, s_spec)
    try:
      await server.start()
    except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
      await session.log(f"MCP server {server.name} unavailable: {exc}")
      continue
    for t in server.tools:
      clean = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{t['name']}")
      registry[unique_name(clean, registry)] = (server, t)
    await session.log(f"MCP server {server.name}: {len(server.tools)} tools ready")

  if not registry:
    return registry, [], ""

  functions = [
      {
          "type": "function",
          "function": {
              "name": name,
              "description": (t.get("description") or t["name"])[:1024],
              "parameters": (
                  {k: v for k, v in (t.get("inputSchema") or {}).items() if k != "$schema"}
                  or {"type": "object", "properties": {}}
              ),
          },
      }
      for name, (_, t) in registry.items()
  ]
  servers: dict[str, list[str]] = {}
  for name, (server, _) in registry.items():
    servers.setdefault(server.name, []).append(name)
  catalog = "\n".join(f"{s}: {', '.join(names)}" for s, names in servers.items())
  if (
      len(json.dumps(functions)) <= DIRECT_MCP_CHARS
      and len(CORE_TOOLS) + len(functions) <= MAX_TOOLS
  ):
    return registry, functions, MCP_DIRECT.format(catalog=catalog)

  return registry, list(MCP_CATALOG_TOOLS), MCP_CATALOG.format(catalog=catalog)


def _get_step_budget_nudge(
    step: int,
    max_steps: int,
    sent_thresholds: set[int],
) -> Optional[str]:
  """Returns a one-time soft-landing nudge at 75% and 90% of `max_steps` (skipped if max_steps < 8)."""
  if max_steps < 8 or step < 0:
    return None
  pct = (step / max_steps) * 100.0
  if pct >= 90.0 and 90 not in sent_thresholds:
    sent_thresholds.add(75)
    sent_thresholds.add(90)
    return (
        f"\n[STEP BUDGET CRITICAL — {step}/{max_steps} steps ({int(pct)}%)] "
        "Stop all open-ended exploration immediately. Freeze your best conservative G=1 feasible "
        "solution, write all required deliverables to the EXACT requested output path (check directory "
        "permissions instead of silently falling back to an unrelated directory), run "
        "`audit_deliverable_files`, and finalize cleanly now so you never finish with NO_FILES."
    )
  if pct >= 75.0 and 75 not in sent_thresholds:
    sent_thresholds.add(75)
    return (
        f"\n[STEP BUDGET SOFT-LANDING — {step}/{max_steps} steps ({int(pct)}%)] "
        "Stop open-ended exploration and begin wrapping up: freeze your best conservative G=1 feasible "
        "solution, write all required deliverables to the exact requested output path (check directory "
        "permissions instead of silently falling back to an unrelated directory), run "
        "`audit_deliverable_files`, and finalize cleanly so you never finish with NO_FILES."
    )
  return None


class Agent:
  """Deadline-aware tool-calling agent supporting multimodal inspection, MCP, and compaction."""

  def __init__(
      self,
      session: taskbridge.Session,
      mcp_registry: dict[str, tuple[MCPServer, dict[str, Any]]],
      tools: list[dict[str, Any]],
      system_prompt: str,
      initial_user_prompt: str,
      *,
      read_only: bool = False,
      finish_margin: Optional[float] = None,
      reserve_floor: float = 0.0,
      update_final: bool = True,
      max_steps: Optional[int] = None,
  ) -> None:
    self.session = session
    self.mcp = mcp_registry
    self.tools = list(tools)
    self.read_only = read_only
    self.update_final = update_final
    self.verifier_injected = False
    self.touched_files: list[str] = []
    self.wrote_deliverable = False
    self.tool_call_count = 0
    self._pending_images: list[tuple[str, str]] = []
    self._pdf_cache: dict[str, bytes] = {}
    self._seen_full_images: dict[str, tuple[str, list[int]]] = {}
    self._checkpoint_nudged = False
    self._wrap_nudged = False
    self.max_steps = MAX_TURNS_SAFETY_CAP if max_steps is None else int(max_steps)
    self._step_budget_thresholds: set[int] = set()

    left = session.time_left()
    self.initial_time_left = left
    if finish_margin is None:
      self.finish_margin = (
          FINISH_MARGIN_SEC if left is None else min(FINISH_MARGIN_SEC, max(left, 0.0) / 4.0)
      )
    else:
      self.finish_margin = finish_margin
    self.reserve_floor = reserve_floor

    self.messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": initial_user_prompt},
    ]
    self.prompt_tokens = 0
    self.output_ceiling = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
    self.context_window: Optional[int] = None
    self.max_output = self.output_ceiling
    self.token_limit = "max_completion_tokens"
    self.effort = {"reasoning_effort": EFFORT}
    self.responses = MODEL.lower().startswith(RESPONSES_MODELS)

  def effective_stop_margin(self) -> float:
    return max(self.finish_margin, self.reserve_floor)

  async def ensure_verifier_lib(self, force: bool = False) -> None:
    """Writes /tmp/ple_physics_verifier.py and internal .kavach_verifier_runtime.py into the task container."""
    if not force and (self.verifier_injected or self.read_only):
      return
    self.verifier_injected = True
    code = _load_verifier_code()
    if not code:
      return
    for dest in ("/tmp/ple_physics_verifier.py", "/tmp/.kavach_verifier_runtime.py"):
      try:
        await self.session.write_file(dest, code)
      except Exception as exc:
        await self.session.log(f"[harness] Warning writing {dest}: {exc}")

  async def run(self) -> str:
    nudges, head = 0, ""
    for turn_idx in range(self.max_steps):
      left = self.session.time_left()
      if left is not None and left <= self.effective_stop_margin():
        return await self.finish("Time budget reached for this phase.")
      try:
        reply = await self.complete(head=head)
      except OutOfTime:
        return await self.finish("Approaching time limit and model is unreachable.")
      except CutOff:
        return await self.finish("Step time limit reached while streaming.")

      arguments = [parse_arguments(call) for call in reply.calls.values()]
      if reply.text or reply.calls:
        self.messages.append(reply.message())
      text = visible(head + reply.text)
      if self.update_final and text:
        self.session.final_message = text

      if not reply.calls:
        if visible(reply.text) and reply.finish == "length":
          nudges, head = 0, head + reply.text
          self.messages.append({
              "role": "user",
              "content": (
                  f"Your reply was cut off at the {self.max_output}-token limit. "
                  "Continue where it stopped; write large content to files using write_file."
              ),
          })
          continue
        if visible(reply.text) or nudges >= 2:
          return text or self.session.final_message
        nudges += 1
        self.messages.append({
            "role": "user",
            "content": "Continue the task; when complete, reply with your concise final engineering summary.",
        })
        continue

      nudges, head = 0, ""
      self._pending_images.clear()
      for call, args in zip(reply.calls.values(), arguments):
        self.tool_call_count += 1
        result = await self.run_tool(call["name"], args) if isinstance(args, dict) else args
        if reply.finish == "length" and isinstance(args, str):
          result += f" Your reply hit the {self.max_output}-token output limit; write large files in parts."
        self.messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})

      is_trivial = _is_trivial_check(
          str(self.messages[1].get("content", "")) if len(self.messages) > 1 else "",
          self.tool_call_count,
          self.touched_files,
      )
      left = self.session.time_left()
      if left is not None:
        usable = max(0.0, left - self.reserve_floor)
        self.messages[-1]["content"] += f"\n[{int(usable // 60)} minutes left]"
        if not self.read_only and not is_trivial:
          if (
              not self.wrote_deliverable
              and not self._checkpoint_nudged
              and (
                  turn_idx >= 28
                  or (self.initial_time_left and usable < 0.45 * self.initial_time_left)
              )
          ):
            found = await _scan_modified_deliverables(self.session, self.touched_files, True)
            non_tmp = [f for f in found if not f.startswith("/tmp/")]
            if non_tmp:
              self.wrote_deliverable = True
            else:
              self._checkpoint_nudged = True
              self.messages[-1]["content"] += (
                  "\n[PACING CHECKPOINT] No deliverable files detected on disk yet. "
                  "Write an initial valid deliverable package soon, assert all hard constraints (G=1), "
                  "then run an optimization pass (O'->1.0) so you never time out empty."
              )
          if usable <= 600 and not self._wrap_nudged:
            self._wrap_nudged = True
            self.messages[-1]["content"] += (
                "\n[FINAL WRAP-UP] Less than 10 minutes remain in this phase. "
                "Finalize deliverables, run audit_deliverables, verify MCP state if used, and prepare final summary."
            )

      if not self.read_only and not is_trivial:
        step_nudge = _get_step_budget_nudge(
            turn_idx + 1, self.max_steps, self._step_budget_thresholds
        )
        if step_nudge:
          self.messages[-1]["content"] += step_nudge

      if self._pending_images:
        blocks: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": "Visual inspection images for requested PDF/image region(s): "
                + ", ".join(lbl for lbl, _ in self._pending_images),
            }
        ]
        for _, b64 in self._pending_images:
          blocks.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"}})
        self.messages.append({"role": "user", "content": blocks})
        self._pending_images.clear()

      if self.prompt_tokens > self.compact_at():
        await self.compact()

    return await self.finish("Maximum turn cap reached.")

  async def finish(self, why: str) -> str:
    self.messages.append({
        "role": "user",
        "content": f"{why} Stop calling tools now and reply with your final summary of what you delivered, paths, and verified results.",
    })
    left = self.session.time_left()
    reserve = 0.0 if left is None else max(0.0, left - max(5.0, taskbridge.time_share(left, 30) or 5.0))
    try:
      reply = await self.complete(tool_choice="none", reserve=reserve, head="")
      text = visible(reply.text)
      if text:
        self.messages.append({"role": "assistant", "content": text})
    except (CutOff, openai.OpenAIError, OutOfTime):
      text = ""
    return text or self.session.final_message

  def find_mcp(self, query: str) -> str:
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item: tuple[str, tuple[MCPServer, dict[str, Any]]]) -> int:
      name, (_, t) = item
      txt = f"{name} {t.get('description') or ''}".lower()
      return (query == name) * 100 + sum(w in name.lower() for w in words) * 3 + sum(w in txt for w in words)

    best = [it for it in sorted(self.mcp.items(), key=score, reverse=True)[:8] if score(it) > 0]
    if not best:
      return f"no MCP tool matches {query!r}; check server catalog in system prompt"
    found = [
        f"{name}: {(t.get('description') or '')[:400]}\nparameters: {json.dumps(t.get('inputSchema') or {})}"
        for name, (_, t) in best
    ]
    while len(found) > 1 and len("\n\n".join(found)) > TOOL_RESULT_CHARS:
      found.pop()
    return "\n\n".join(found)

  async def complete(
      self,
      tool_choice: str = "auto",
      reserve: Optional[float] = None,
      head: Optional[str] = None,
  ) -> Reply:
    reserve = self.effective_stop_margin() if reserve is None else reserve
    waits = iter(RETRY_WAITS)
    while True:
      try:
        reply = await self.stream(self.messages, tool_choice, reserve, head)
        if reply.finish is None:
          raise StreamCut("stream ended without finish_reason")
        await self.record(reply)
        return reply
      except openai.APIStatusError as exc:
        if exc.status_code == 400 and await self.remedy(str(exc)):
          continue
        if not (exc.status_code in (408, 409, 429) or exc.status_code >= 500):
          raise
        failure: Exception = exc
      except StreamBadRequest as exc:
        if await self.remedy(str(exc)):
          continue
        raise
      except (openai.APIError, StreamCut) as exc:
        failure = exc
      wait = next(waits, None)
      if wait is None:
        raise failure
      left = self.session.time_left()
      if left is not None and left - wait < reserve:
        await self.session.log(f"model failed ({str(failure)[:300]}); insufficient time for {wait}s retry")
        raise OutOfTime(str(failure)[:300]) from failure
      await self.session.log(f"model retry in {wait}s after: {str(failure)[:240]}")
      await asyncio.sleep(wait)

  async def remedy(self, error: str) -> bool:
    if CONTEXT_FULL.search(error):
      self._strip_images()
      sent, measured = self.max_output, self.learn_context(error)
      if measured and (self.room() or 0) >= MIN_OUTPUT and self.output_limit() < sent:
        return True
      return bool(
          await self.compact(force=True)
          or (not measured and self.output_limit() < sent)
          or self.cut_unread()
      )
    return (
        self.use_responses(error)
        or self.use_max_tokens(error)
        or self.drop_effort(error)
        or self.shrink_output(error)
    )

  def use_responses(self, error: str) -> bool:
    if self.responses or not RESPONSES_ONLY.search(error):
      return False
    self.responses = True
    return True

  def use_max_tokens(self, error: str) -> bool:
    if self.token_limit != "max_completion_tokens" or "max_completion_tokens" not in error or not UNSUPPORTED.search(error):
      return False
    self.token_limit = "max_tokens"
    return True

  def drop_effort(self, error: str) -> bool:
    if not self.effort or not re.search(r"reasoning[._]effort", error):
      return False
    self.effort = {}
    return True

  def shrink_output(self, error: str) -> bool:
    if UNSUPPORTED.search(error):
      return False
    limit = re.search(r"(\d+)\s*\(exclusive\)", error)
    stated = re.search(
        r"at most (\d+)|(\d+), which is the maximum|maximum (?:allowed )?(?:number of )?(?:output|completion) tokens (?:is |of )?(\d+)",
        error,
        re.I,
    )
    if limit:
      new = int(limit.group(1)) - 1
    elif stated:
      new = int(next(g for g in stated.groups() if g))
    elif re.search(r"max_?(completion_)?tokens|maxOutputTokens|output tokens", error, re.I):
      new = self.max_output // 2
    else:
      return False
    if new >= self.max_output or new < MIN_OUTPUT:
      return False
    self.output_ceiling = new
    return True

  def learn_context(self, error: str) -> bool:
    window, prompt = WINDOW_RE.search(error), PROMPT_RE.search(error)
    if window:
      self.context_window = int(next(g for g in window.groups() if g))
    if prompt:
      self.prompt_tokens = int(next(g for g in prompt.groups() if g))
    return bool(prompt and self.context_window)

  def room(self) -> Optional[int]:
    return (self.context_window - self.prompt_tokens - CONTEXT_MARGIN) if self.context_window else None

  def output_limit(self) -> int:
    room = self.room()
    return self.output_ceiling if room is None else max(MIN_OUTPUT, min(self.output_ceiling, room))

  def compact_at(self) -> int:
    if not self.context_window:
      return COMPACT_AT_TOKENS
    room = min(self.output_ceiling, self.context_window // 2)
    return max(self.context_window // 4, min(COMPACT_AT_TOKENS, self.context_window - room - CONTEXT_MARGIN))

  def estimate_prompt_tokens(self) -> int:
    total = 0
    for m in self.messages:
      clean = {k: v for k, v in m.items() if k != "output_items"}
      s = json.dumps(clean)
      total += len(s)
    return total // 4

  async def stream(
      self,
      messages: list[dict[str, Any]],
      tool_choice: str,
      reserve: float,
      head: Optional[str] = None,
  ) -> Reply:
    left = self.session.time_left()
    self.max_output = self.output_limit()
    reply = Reply()
    api = get_client()

    async def read() -> None:
      if self.responses:
        await self.respond(reply, messages, tool_choice)
        return
      kwargs: dict[str, Any] = {
          "model": MODEL,
          "messages": marked(messages),
          "stream": True,
          "stream_options": {"include_usage": True},
          **self.effort,
          self.token_limit: self.max_output,
      }
      if self.tools:
        kwargs["tools"] = self.tools
        kwargs["tool_choice"] = tool_choice
      stream = await api.chat.completions.create(**kwargs)
      async for chunk in stream:
        reply.usage = chunk.usage or reply.usage
        if not chunk.choices:
          continue
        delta = chunk.choices[0].delta
        reply.finish = chunk.choices[0].finish_reason or reply.finish
        reply.text += delta.content or ""
        reply.reasoning += (
            getattr(delta, "reasoning_content", None)
            or getattr(delta, "reasoning", None)
            or ""
        )
        reply.extra = merged(reply.extra, extra_fields(delta, DELTA_FIELDS))
        for part in delta.tool_calls or []:
          reply.add_call(part)

    try:
      timeout = None if left is None else max(1.0, left - reserve)
      await asyncio.wait_for(read(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
      if head is not None and self.update_final:
        self.session.final_message = visible(head + reply.text) or self.session.final_message
      if isinstance(exc, asyncio.CancelledError):
        raise
      raise CutOff() from None
    except openai.APIError as exc:
      said = {
          "message": getattr(exc, "message", None) or str(exc),
          "type": getattr(exc, "type", None),
          "code": getattr(exc, "code", None),
      }
      if isinstance(exc, openai.APIStatusError) or isinstance(stream_error(said), StreamCut):
        raise
      raise StreamBadRequest(said["message"]) from exc

    for n, call in reply.calls.items():
      call["id"] = call["id"] or f"call_{n}_{len(self.messages)}"
      call["name"] = call["name"].split("<|")[0].strip()
    return reply

  async def respond(self, reply: Reply, messages: list[dict[str, Any]], tool_choice: str) -> None:
    effort = self.effort.get("reasoning_effort")
    api = get_client()
    kwargs: dict[str, Any] = {
        "model": MODEL,
        "input": response_input(messages),
        "stream": True,
        "store": False,
        "include": ["reasoning.encrypted_content"],
        "max_output_tokens": self.max_output,
    }
    if self.tools:
      kwargs["tools"] = [{"type": "function", **t["function"], "strict": False} for t in self.tools]
      kwargs["tool_choice"] = tool_choice
    if effort:
      kwargs["reasoning"] = {"effort": effort}
    stream = await api.responses.create(**kwargs)
    async for event in stream:
      kind = getattr(event, "type", "")
      if kind == "response.output_text.delta":
        reply.text += event.delta or ""
      elif kind in ("error", "response.failed"):
        raise stream_error(getattr(getattr(event, "response", None), "error", None) or event)
      elif kind in ("response.completed", "response.incomplete"):
        done = event.response
        items = [i.model_dump(exclude_none=True) for i in done.output or []]
        reply.extra = {"output_items": items}
        reply.text = "".join(
            part.get("text", "")
            for item in items
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        for item in items:
          if item.get("type") == "function_call":
            reply.calls[len(reply.calls)] = {
                "id": item.get("call_id") or "",
                "name": item.get("name") or "",
                "arguments": item.get("arguments") or "",
                "extra": {},
                "function_extra": {},
            }
        reply.usage = chat_usage(done.usage)
        reason = getattr(done.incomplete_details, "reason", None)
        if kind == "response.completed":
          reply.finish = "tool_calls" if reply.calls else "stop"
        else:
          reply.finish = reason if reason == "content_filter" else "length"

  async def record(self, reply: Reply) -> None:
    if reply.usage is None:
      self.prompt_tokens = self.estimate_prompt_tokens()
      return
    self.prompt_tokens = reply.usage.prompt_tokens or 0
    await self.report(reply)

  async def report(self, reply: Reply) -> None:
    usage = reply.usage
    if usage is None:
      return
    cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0
    await self.session.usage(MODEL, usage.prompt_tokens or 0, usage.completion_tokens or 0, cached)

  def _strip_images(self, keep_last_n: int = 1) -> int:
    """Replaces older base64 image blocks in history with text placeholders to bound prompt tokens."""
    img_turns = [
        idx
        for idx, m in enumerate(self.messages)
        if m.get("role") == "user"
        and isinstance(m.get("content"), list)
        and any(isinstance(b, dict) and b.get("type") == "image_url" for b in m["content"])
    ]
    stripped = 0
    for idx in img_turns[:-keep_last_n] if keep_last_n > 0 else img_turns:
      self.messages[idx]["content"] = (
          "[Earlier rendered PDF/image omitted to save context; call inspect_pdf_or_image again if needed]"
      )
      stripped += 1
    return stripped

  def unread(self) -> list[dict[str, Any]]:
    last = max((n for n, m in enumerate(self.messages) if m["role"] == "assistant"), default=0)
    return [m for m in self.messages[last:] if m["role"] == "tool"]

  async def compact(self, force: bool = False) -> bool:
    self._strip_images(keep_last_n=1 if not force else 0)
    unread = {id(m) for m in self.unread()}
    results = [(n, m) for n, m in enumerate(self.messages) if m["role"] == "tool"]
    cuts, size = [], max(self.estimate_prompt_tokens(), self.prompt_tokens if force else 0)
    for n, m in (results if force else results[:-KEEP_RECENT_RESULTS]):
      if force and self.context_window and size <= self.compact_at():
        break
      if isinstance(m.get("content"), str) and len(m["content"]) > 600 and id(m) not in unread:
        size -= (len(m["content"]) - 400) // 4
        m["content"] = m["content"][:400] + "\n[... trimmed to save context; re-run tool if needed ...]"
        cuts.append(n)
    if cuts:
      await self.session.log(f"context: trimmed {len(cuts)} older tool results")
      self.prompt_tokens = self.estimate_prompt_tokens()
      if not force or not self.context_window or self.prompt_tokens <= self.compact_at():
        return True

    cut = len(self.messages) - 6
    while cut > 3 and self.messages[cut]["role"] == "tool":
      cut -= 1
    if cut < 10:
      return bool(cuts)
    try:
      notes = await self.stream(
          self.messages[:cut] + [{"role": "user", "content": SUMMARY_PROMPT}],
          "none",
          self.effective_stop_margin(),
      )
    except (openai.APIError, StreamCut, asyncio.TimeoutError) as exc:
      await self.session.log(f"context: summary failed ({str(exc)[:200]})")
      return bool(cuts)
    await self.report(notes)
    text = visible(notes.text)
    if notes.finish is None or not text:
      return bool(cuts)
    if notes.finish == "length":
      text += "\n[notes truncated at output limit]"
    self.messages = (
        self.messages[:2]
        + [{"role": "user", "content": f"Working notes summarizing earlier turns:\n{text}"}]
        + self.messages[cut:]
    )
    await self.session.log(f"context: summarized {cut - 2} turns")
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True

  def cut_unread(self) -> bool:
    unread = [m for m in self.unread() if isinstance(m.get("content"), str) and len(m["content"]) > 2 * UNREAD_KEEP]
    if not unread:
      return False
    share = None
    if self.context_window:
      rest = self.estimate_prompt_tokens() - sum(len(m["content"]) for m in unread) // 4
      share = (self.compact_at() - rest) * 4 // len(unread)
    for m in unread:
      size = len(m["content"])
      keep = size // 2 if share is None or share >= size - 100 else share
      m["content"] = clip(m["content"], max(UNREAD_KEEP, keep))
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True

  def path(self, p: str) -> str:
    return p if p.startswith("/") else posixpath.join(self.session.workdir, p)

  async def _read_file_bytes(self, container_path: str) -> bytes:
    """Reads bytes via protocol read_file, falling back to base64 exec for >10 MB files."""
    try:
      return await self.session.read_file(container_path)
    except taskbridge.TaskError as exc:
      if "over the 10 MB" not in str(exc):
        raise
      res = await self.session.exec(
          f"base64 -w0 {shlex.quote(container_path)}", timeout_sec=60
      )
      if res.get("exit_code") != 0:
        raise taskbridge.TaskError(f"failed reading {container_path}: {res.get('output')}")
      return base64.b64decode(res.get("output", "").strip())

  async def run_tool(self, name: str, args: dict[str, Any]) -> str:
    await self.session.log(f"{name} {json.dumps(args)[:400]}")
    try:
      if name == "mcp_call":
        name, args = str(args.get("tool", "")), args.get("arguments") or {}
        args = json.loads(args) if isinstance(args, str) else args
        if name not in self.mcp:
          return f"error: no MCP tool named {name!r}; use mcp_find"
      if name in self.mcp:
        server, t = self.mcp[name]
        return clip(await server.call(t["name"], args))
      if name == "mcp_find":
        return self.find_mcp(str(args.get("query", "")))
      if self.read_only and name not in READ_ONLY_NAMES:
        return f"error: verifier mode is read-only ({name} is disabled)"
      handler = {
          "bash": self.bash,
          "read_file": self.read_file,
          "write_file": self.write_file,
          "edit_file": self.edit_file,
          "inspect_pdf_or_image": self.inspect_pdf_or_image,
          "audit_deliverables": self.audit_deliverables,
      }.get(name)
      return clip(await handler(**args)) if handler else f"error: unknown tool {name}"
    except taskbridge.TaskError as exc:
      return f"error: {exc}"
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
      return f"error: {type(exc).__name__}: {exc}"

  async def bash(self, command: str, timeout_sec: int = 120) -> str:
    await self.ensure_verifier_lib()
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - self.effective_stop_margin())))
    result = await self.session.exec(command, taskbridge.positive_int(timeout_sec, 120, cap))
    note = " (timed out)" if result.get("timed_out") else ""
    return f"exit code {result['exit_code']}{note}\n{result['output'] or '(no output)'}"

  async def read_file(self, path: str) -> str:
    data = await self.session.read_file(self.path(path))
    if b"\0" in data[:8192]:
      return f"{path} is binary ({len(data)} bytes); inspect via bash (python3, unzip -l, etc.) or inspect_pdf_or_image"
    return data.decode("utf-8", "replace") or "(empty file)"

  async def write_file(self, path: str, content: str, append: bool = False) -> str:
    if self.read_only:
      return "error: verifier mode is read-only"
    resolved = self.path(path)
    if resolved in ("/tmp/ple_physics_verifier.py", "/tmp/.kavach_verifier_runtime.py"):
      return (
          f"error: {resolved} is the pre-loaded read-only verifier library; "
          "do not overwrite it. Write your own verification scripts under /tmp/my_check.py."
      )
    size = await self.session.write_file(resolved, content, append=bool(append))
    if resolved not in self.touched_files:
      self.touched_files.append(resolved)
    if not resolved.startswith("/tmp/"):
      self.wrote_deliverable = True
    return f"{resolved} now holds {size} bytes"

  async def edit_file(
      self, path: str, old_text: str, new_text: str, replace_all: bool = False
  ) -> str:
    if self.read_only:
      return "error: verifier mode is read-only"
    resolved = self.path(path)
    if resolved in ("/tmp/ple_physics_verifier.py", "/tmp/.kavach_verifier_runtime.py"):
      return (
          f"error: {resolved} is the pre-loaded read-only verifier library; "
          "do not overwrite it. Write your own script under /tmp/my_check.py."
      )
    text = (await self.session.read_file(resolved)).decode("utf-8")
    count = text.count(old_text) if old_text else 0
    if count == 0:
      return f"error: old_text not found in {resolved}"
    if count > 1 and not replace_all:
      return f"error: old_text occurs {count} times in {resolved}; pass replace_all or more context"
    await self.session.write_file(resolved, text.replace(old_text, new_text, -1 if replace_all else 1))
    if resolved not in self.touched_files:
      self.touched_files.append(resolved)
    if not resolved.startswith("/tmp/"):
      self.wrote_deliverable = True
    return f"replaced {count if replace_all else 1} occurrence(s) in {resolved}"

  async def inspect_pdf_or_image(
      self,
      path: str,
      page_number: int = 1,
      crop_box: Optional[list[float]] = None,
      pages: Optional[list[int]] = None,
      dpi: int = 200,
  ) -> str:
    """Renders PDF pages/crops (or images) with in-memory PDF caching and multi-page text extraction."""
    resolved = self.path(path)
    ext = posixpath.splitext(resolved)[1].lower()
    if ext == ".pdf" and resolved in self._pdf_cache:
      raw = self._pdf_cache[resolved]
    else:
      raw = await self._read_file_bytes(resolved)
      if ext == ".pdf":
        self._pdf_cache[resolved] = raw
    out: dict[str, Any] = {"path": resolved, "size_bytes": len(raw)}

    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"):
      is_full_view = (
          not crop_box
          or len(crop_box) != 4
          or (
              float(crop_box[0]) <= 0.01
              and float(crop_box[1]) <= 0.01
              and float(crop_box[2]) >= 0.99
              and float(crop_box[3]) >= 0.99
          )
      )
      img_sha = hashlib.sha256(raw).hexdigest()
      if is_full_view:
        cached = self._seen_full_images.get(resolved)
        if cached is not None and cached[0] == img_sha:
          out["sha256"] = img_sha[:12]
          out["rendered_size_px"] = cached[1]
          out["vision_attached"] = False
          out["deduplicated"] = True
          out["note"] = (
              "Full image already inspected earlier with identical SHA-256; "
              "pass crop_box=[x0, y0, x1, y1] to zoom into a specific ROI instead of re-reading the full sheet."
          )
          return json.dumps(out)
      try:
        from PIL import Image  # type: ignore

        img = Image.open(io.BytesIO(raw)).convert("RGB")
        if crop_box and len(crop_box) == 4:
          x0, y0, x1, y1 = [max(0.0, min(1.0, float(v))) for v in crop_box]
          w, h = img.size
          img = img.crop((int(x0 * w), int(y0 * h), max(int(x0 * w) + 1, int(x1 * w)), max(int(y0 * h) + 1, int(y1 * h))))
        if max(img.size) > 1600:
          img.thumbnail((1600, 1600))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        self._pending_images.append((resolved, b64))
        out["sha256"] = img_sha[:12]
        out["rendered_size_px"] = list(img.size)
        out["vision_attached"] = True
        if is_full_view:
          self._seen_full_images[resolved] = (img_sha, list(img.size))
      except Exception as exc:
        out["vision_error"] = str(exc)
      return json.dumps(out)

    # PDF handling inside /opt/harness/venv
    req_pages = [max(1, int(p)) for p in (pages or [page_number])][:4]
    pno = req_pages[0] - 1
    cbox = (
        [max(0.0, min(1.0, float(v))) for v in crop_box]
        if crop_box and len(crop_box) == 4
        else [0.0, 0.0, 1.0, 1.0]
    )
    is_full_pdf_view = cbox[0] <= 0.01 and cbox[1] <= 0.01 and cbox[2] >= 0.99 and cbox[3] >= 0.99
    pdf_sha = hashlib.sha256(raw).hexdigest()
    render_dpi = max(72, min(300, int(dpi)))
    try:
      import pdfplumber  # type: ignore

      with pdfplumber.open(io.BytesIO(raw)) as pdf:
        out["num_pages"] = len(pdf.pages)
        if 0 <= pno < len(pdf.pages):
          pg = pdf.pages[pno]
          pw, ph = float(pg.width), float(pg.height)
          sub = pg.crop((cbox[0] * pw, cbox[1] * ph, max(cbox[0] * pw + 1, cbox[2] * pw), max(cbox[1] * ph + 1, cbox[3] * ph)))
          out["extracted_text"] = (sub.extract_text() or "")[:15000]
          out["tables"] = (sub.extract_tables() or [])[:12]
        else:
          out["error"] = f"Page {pno + 1} out of range (total {len(pdf.pages)})"
        # Include compact full-document text index on default single-page view to avoid extra turns per page
        if not pages and cbox == [0.0, 0.0, 1.0, 1.0] and len(pdf.pages) > 1:
          other_pages = []
          rem = 12000
          for idx, opg in enumerate(pdf.pages):
            if idx == pno or rem <= 0:
              continue
            txt = (opg.extract_text() or "").strip()
            if txt:
              snippet = f"[Page {idx + 1}] {txt[:min(rem, 3000)]}"
              other_pages.append(snippet)
              rem -= len(snippet)
          if other_pages:
            out["other_pages_text"] = "\n".join(other_pages)
    except Exception as exc:
      out["pdfplumber_note"] = str(exc)

    try:
      import pypdfium2 as pdfium  # type: ignore

      doc = pdfium.PdfDocument(raw)
      out["num_pages"] = len(doc)
      rendered_info = []
      deduped_pages = []
      for rp in req_pages:
        idx = rp - 1
        if not (0 <= idx < len(doc)):
          continue
        page_key = f"{resolved}#p{rp}"
        if is_full_pdf_view:
          cached_pg = self._seen_full_images.get(page_key)
          if cached_pg is not None and cached_pg[0] == f"{pdf_sha}@{render_dpi}":
            deduped_pages.append(rp)
            continue
        page = doc[idx]
        pil_img = page.render(scale=render_dpi / 72.0).to_pil()
        w, h = pil_img.size
        cropped = pil_img.crop((
            int(cbox[0] * w),
            int(cbox[1] * h),
            max(int(cbox[0] * w) + 1, int(cbox[2] * w)),
            max(int(cbox[1] * h) + 1, int(cbox[3] * h)),
        ))
        if max(cropped.size) > 1600:
          cropped.thumbnail((1600, 1600))
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        self._pending_images.append((page_key, b64))
        rendered_info.append({"page": rp, "size_px": list(cropped.size)})
        if is_full_pdf_view:
          self._seen_full_images[page_key] = (f"{pdf_sha}@{render_dpi}", list(cropped.size))
      if rendered_info:
        out["rendered_pages"] = rendered_info
        out["rendered_size_px"] = rendered_info[0]["size_px"]
        out["vision_attached"] = True
      if deduped_pages:
        out["deduplicated_pages"] = deduped_pages
        if not rendered_info:
          out["vision_attached"] = False
          out["deduplicated"] = True
          out["note"] = (
              f"Full PDF page(s) {deduped_pages} already inspected earlier with identical SHA-256 and DPI={render_dpi}; "
              "pass crop_box=[x0, y0, x1, y1] to zoom into a specific ROI instead of re-reading full pages."
          )
    except Exception as exc:
      out["render_note"] = str(exc)

    return json.dumps(out)

  async def audit_deliverables(self, paths: list[str]) -> str:
    """Runs ple_physics_verifier.audit_deliverable_files on resolved container paths."""
    await self.ensure_verifier_lib(force=True)
    resolved = [self.path(p) for p in paths]
    cmd = (
        "python3 -c 'import json, sys; sys.path.insert(0, \"/tmp\"); "
        "import importlib.util; spec = importlib.util.spec_from_file_location(\"kv\", \"/tmp/.kavach_verifier_runtime.py\"); "
        "v = importlib.util.module_from_spec(spec); spec.loader.exec_module(v); "
        f"print(json.dumps(v.audit_deliverable_files({json.dumps(resolved)})))'"
    )
    res = await self.session.exec(cmd, timeout_sec=30)
    if res.get("exit_code") != 0:
      return json.dumps({"all_passed": False, "error": res.get("output", "")})
    return res.get("output", "").strip()


async def _scan_modified_deliverables(
    session: taskbridge.Session,
    tracked_paths: list[str],
    marker_exists: bool,
) -> list[str]:
  """Discovers recently created/modified deliverable files under /app and /filesystem."""
  if not marker_exists:
    return list(tracked_paths)
  cmd = (
      "find /app /filesystem -maxdepth 6 -type f -newer /tmp/.ple_start_marker "
      "-not -path '*/.git/*' -not -path '*/.venv/*' -not -path '*/__pycache__/*' "
      "2>/dev/null | head -n 80"
  )
  try:
    res = await session.exec(cmd, timeout_sec=20)
    found = [ln.strip() for ln in res.get("output", "").splitlines() if ln.strip()]
    return list(dict.fromkeys([*tracked_paths, *found]))
  except Exception:
    return list(tracked_paths)


def _is_read_only_mcp(tool_def_obj: dict[str, Any]) -> bool:
  """Filters direct MCP tools so verifier mode never invokes mutating write/send tools."""
  name = ((tool_def_obj.get("function") or {}).get("name") or "").lower()
  if name == "mcp_find":
    return True
  if name == "mcp_call":
    return False
  action = name.split("__", 1)[-1]
  return action.startswith(("get", "list", "read", "search", "find", "fetch", "show", "view", "query", "inspect", "count", "check", "describe", "lookup"))


def _is_trivial_check(instruction: str, tool_calls: int, deliverables: list[str]) -> bool:
  """Detects minimal smoke/MCP single-file protocol checks that need no multi-round verifier pass."""
  text = instruction.lower()
  if "do not create any other files" in text and "reply with the word done" in text and len(deliverables) <= 1:
    return True
  return False


async def solve(session: taskbridge.Session) -> str:
  """Main taskbridge entry point orchestrating MCP discovery, engineering work, and audit/verification."""
  print(
      f"task: workdir={session.workdir}, model={MODEL}, effort={EFFORT}, "
      f"mcp_servers={len(session.mcp_servers)}",
      file=sys.stderr,
  )
  mcp_registry, mcp_tools, mcp_note = await connect_all_mcp(session)
  all_tools = CORE_TOOLS + mcp_tools
  read_only_mcp = [t for t in mcp_tools if _is_read_only_mcp(t)]
  read_only_tools = [t for t in CORE_TOOLS if t["function"]["name"] in READ_ONLY_NAMES] + read_only_mcp

  # Create a lightweight /tmp timestamp marker only for substantive tasks so smoke checks stay ultra-clean
  has_marker = False
  if "reply with the word done" not in session.instruction.lower() or "do not create any other files" not in session.instruction.lower():
    try:
      await session.exec("touch /tmp/.ple_start_marker", timeout_sec=10)
      has_marker = True
    except Exception:
      has_marker = False

  total_left = session.time_left()
  minutes = int(total_left / 60) if total_left else "unlimited"
  sys_prompt = SYSTEM_PROMPT.format(workdir=session.workdir, mcp=mcp_note, minutes=minutes)

  reserve_for_verify = (
      0.0
      if total_left is None
      else min(600.0, max(0.0, total_left * 0.15))
      if total_left > VERIFIER_MIN_LEFT_SEC
      else 0.0
  )

  solver = Agent(
      session,
      mcp_registry,
      all_tools,
      sys_prompt,
      session.instruction,
      read_only=False,
      reserve_floor=reserve_for_verify,
      update_final=True,
  )
  summary = await solver.run()
  deliverables = await _scan_modified_deliverables(session, solver.touched_files, has_marker)

  if _is_trivial_check(session.instruction, solver.tool_call_count, deliverables):
    return summary or session.final_message

  # Programmatic format audit before independent Critic/Verifier rounds
  audit_report = ""
  for audit_round in range(2):
    left = session.time_left()
    if left is not None and left < VERIFIER_MIN_LEFT_SEC:
      break
    deliverables = await _scan_modified_deliverables(session, deliverables, has_marker)
    if not deliverables:
      break
    audit_report = await solver.audit_deliverables(deliverables)
    try:
      adata = json.loads(audit_report.splitlines()[-1])
    except Exception:
      adata = {"all_passed": True}
    if adata.get("all_passed", True):
      break
    await session.log(f"[harness] Deliverable audit found errors (pass {audit_round + 1}); fixing.")
    solver.reserve_floor = 0.0
    solver.messages.append({
        "role": "user",
        "content": (
            "Automated deliverable format audit failed on disk:\n"
            f"{audit_report}\n\n"
            "Fix every missing, empty, uncached-formula, NaN/error-cell, or invalid deliverable above and re-run `audit_deliverables`."
        ),
    })
    summary = await solver.run() or summary

  for verify_round in range(MAX_VERIFY_ROUNDS):
    left = session.time_left()
    if left is not None and left < VERIFIER_MIN_LEFT_SEC:
      break

    deliverables = await _scan_modified_deliverables(session, deliverables, has_marker)
    if deliverables and not audit_report:
      audit_report = await solver.audit_deliverables(deliverables)

    review_prompt = (
        f"## Original Task Instruction\n{session.instruction}\n\n"
        f"## Created / Modified Deliverables on Disk\n{json.dumps(deliverables, indent=2)}\n\n"
        + (f"## Programmatic Format Audit\n```json\n{audit_report[:8000]}\n```\n\n" if audit_report else "")
        + f"## Engineer's Final Summary\n{summary}"
    )
    verifier_sys = VERIFIER_SYSTEM.format(workdir=session.workdir) + mcp_note
    v_reserve = (
        0.0 if left is None else max(FINISH_MARGIN_SEC, left * 0.25)
    )
    verifier = Agent(
        session,
        mcp_registry,
        read_only_tools,
        verifier_sys,
        review_prompt,
        read_only=True,
        reserve_floor=v_reserve,
        update_final=False,
    )
    verdict = await verifier.run()
    await session.log(f"[verifier round {verify_round + 1}]: {verdict[:1000]}")
    if verdict.strip("*_. \r\n\t").upper() in ("", "PASS"):
      break

    left_now = session.time_left()
    if left_now is not None and left_now < FINISH_MARGIN_SEC + 60:
      break

    solver.reserve_floor = 0.0
    solver.messages.append({
        "role": "user",
        "content": (
            "An independent senior reviewer audited the deliverables on disk and found these gaps:\n"
            f"{verdict}\n\n"
            "Inspect and fix every cited gap cleanly in the workspace files, optimize cost/objective while keeping G=1, verify with code and `audit_deliverables`, "
            "then provide your updated complete final summary."
        ),
    })
    summary = await solver.run() or summary
    audit_report = ""

  # Final post-critic format & inner-ZIP integrity check so late edits never leave uncached/corrupt files
  left_final = session.time_left()
  if left_final is None or left_final > FINISH_MARGIN_SEC + 60:
    deliverables = await _scan_modified_deliverables(session, deliverables, has_marker)
    if deliverables and not audit_report:
      final_audit = await solver.audit_deliverables(deliverables)
      try:
        fdata = json.loads(final_audit.splitlines()[-1])
      except Exception:
        fdata = {"all_passed": True}
      if not fdata.get("all_passed", True):
        await session.log("[harness] Post-critic format audit found errors; fixing.")
        solver.reserve_floor = 0.0
        solver.messages.append({
            "role": "user",
            "content": (
                "Final format audit failed on disk:\n"
                f"{final_audit}\n\n"
                "Fix every format/formula/ZIP issue above and re-run `audit_deliverables` cleanly."
            ),
        })
        summary = await solver.run() or summary

  return summary or session.final_message
