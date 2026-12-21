#!/usr/bin/env python3
"""PromptPrism v2 — Local Optional MCP App Stdio Server (stdlib only).

Serves the `prism-telemetry-ui` Antigravity MCP App backed by `scripts/prism_gain.py --json`:
- Resource `ui://prism-telemetry/dashboard.html` (`text/html;profile=mcp-app`)
- Tool `open_prism_telemetry` (`aux_pane` side-panel + `global` full-page entrypoints;
  returns both structured JSON for the UI and a clean plain-text fallback for CLI clients)
- App-only UI helpers (`_meta.ui.visibility: ["app"]`) hidden from the coding model's tool
  schema in the Antigravity App:
  * `fetch_prism_telemetry`: live `--days` / `--window` / `--roots` query & refresh
  * `export_prism_markdown`: aggregate-only `prism_gain.py --markdown` export

Zero external Python dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

SERVER_NAME = "prism-telemetry-ui"
SERVER_VERSION = "2.0.0"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
APP_URI = "ui://prism-telemetry/dashboard.html"
APP_MIME = "text/html;profile=mcp-app"
DEFAULT_DAYS = 7
DEFAULT_WINDOW = 500_000


def _plugin_dir() -> Path:
    return Path(__file__).resolve().parent


def _resolve_workspace_root(explicit_root: str | None) -> Path:
    """Resolve the active workspace root without breaking global or workspace installs."""
    candidates: list[Path] = []
    if explicit_root:
        candidates.append(Path(explicit_root).expanduser().resolve())
    env_root = os.environ.get("PRISM_WORKSPACE_ROOT")
    if env_root:
        candidates.append(Path(env_root).expanduser().resolve())
    candidates.append(Path.cwd().resolve())

    # Prefer the first candidate that looks like an initialized PromptPrism workspace.
    for cand in candidates:
        if (cand / "scripts" / "prism_gain.py").is_file() or (
            cand / ".blackbox" / "prism_metrics.db"
        ).is_file():
            return cand
    return candidates[0]


def _resolve_prism_gain(workspace_root: Path) -> Path | None:
    """Locate `scripts/prism_gain.py` in the workspace or adjacent PromptPrism kit root."""
    candidates = [
        workspace_root / "scripts" / "prism_gain.py",
        _plugin_dir().parent.parent / "scripts" / "prism_gain.py",
        Path.cwd().resolve() / "scripts" / "prism_gain.py",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _load_dashboard_html() -> str:
    override = os.environ.get("PRISM_TELEMETRY_HTML")
    if override:
        p = Path(override).expanduser()
        if p.is_file():
            return p.read_text(encoding="utf-8")
    html_path = _plugin_dir() / "ui" / "dashboard.html"
    return html_path.read_text(encoding="utf-8")


def _coerce_int(value: Any, default: int, *, minimum: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, parsed)


def _coerce_roots(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [s.strip() for s in value.replace("\n", ",").split(",") if s.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _format_plain_summary(metrics: dict[str, Any]) -> str:
    """Build a compact plain-text fallback summary for Antigravity CLI / text-only callers."""
    s = metrics["stdout"]
    a = metrics["ast_offload"]
    r = metrics["recall_health"]
    q = metrics["quality_guardrail"]
    w = metrics["runway"]

    def pct(v: Any) -> str:
        return "N/A" if v is None else f"{float(v):.1f}%"

    def runway_fmt(v: Any) -> str:
        num = float(v or 0.0)
        return f"{num / 100.0:.1f}x window" if abs(num) > 100.0 else f"{num:.2f}%"

    avg_emitted = s.get("avg_emitted_tokens_per_run")
    if avg_emitted is None:
        avg_str = "N/A"
    else:
        avg_f = float(avg_emitted)
        avg_str = (
            f"~{int(round(avg_f)):,}"
            if (avg_f >= 10.0 or avg_f.is_integer())
            else f"~{avg_f:.1f}"
        )
    eff_lbl = f"{avg_str} tok/run emitted · {pct(s.get('compression_pct'))} CLI noise blocked"

    groups = s.get("kind_groups") or {}
    t_grp = groups.get("test") or {}
    c_grp = groups.get("check_build_diff") or {}
    t_runs = int(t_grp.get("runs", 0))
    c_runs = int(c_grp.get("runs", 0))
    t_saved = int(t_grp.get("net_saved_tokens", 0))
    c_saved = int(c_grp.get("net_saved_tokens", 0))
    kind_line = (
        f"test: {t_runs} run{'s' if t_runs != 1 else ''} ({t_saved:,} tok, {pct(t_grp.get('compression_pct'))}) | "
        f"check/build/diff: {c_runs} run{'s' if c_runs != 1 else ''} ({c_saved:,} tok, {pct(c_grp.get('compression_pct'))})"
    )

    span = "all-time" if metrics["days"] <= 0 else f"last {metrics['days']}d"
    ev_lbl = "event" if metrics["total_events"] == 1 else "events"
    dedup_val = a.get("files_deduped", a.get("dedup_skipped", 0))
    return "\n".join(
        [
            f"PromptPrism Context ROI ({span} | {metrics['total_events']} {ev_lbl} | {metrics['workspaces_count']} workspace(s))",
            f"- Hard Measured Runway ({w['window_tokens']:,}): {w['hard_measured_tokens']:,} tok ({runway_fmt(w['hard_measured_pct'])}) | {eff_lbl}",
            f"  Breakdown: {kind_line}",
            f"- Est. Effective Runway ({w['window_tokens']:,}): {w['estimated_effective_tokens']:,} tok ({runway_fmt(w['estimated_effective_pct'])})",
            f"- Stdout Compression: {pct(s['compression_pct'])} ({s['raw_tokens']:,} raw -> {s['emitted_tokens']:,} emitted; net {s['net_saved_tokens']:,} saved)",
            f"- AST Offload Dividend: {a['net_offload_tokens']:,} net tok ({a['corpus_tokens']:,} corpus off-context; {a['calls']} calls, {dedup_val} file-hits deduped)",
            f"- Recall Health: deep_recall {pct(r['deep_recall_rate_pct'])} ({r['deep_recalls']}/{r['recalls']} recalls across {r['bb_fail_runs']} fails)",
            f"- Quality Guardrail: pass {pct(q['pass_rate_pct'])} ({q['pass_runs']}/{q['total_runs']}) | 1-shot recovery {pct(q['one_shot_recovery_pct'])} ({q['one_shot_recoveries']}/{q['resolved_episodes']}; open: {q['open_episodes']})",
        ]
    )


def _run_prism_gain(
    workspace_root: Path,
    *,
    days: int,
    window: int,
    roots: list[str],
    output_flag: str,
) -> tuple[str | None, str | None]:
    """Execute `prism_gain.py` cleanly via subprocess (shell=False). Returns (stdout, error)."""
    script = _resolve_prism_gain(workspace_root)
    if script is None:
        return (
            None,
            "scripts/prism_gain.py not found in workspace. Run `python prism_init.py --target <workspace>` first.",
        )

    cmd = [
        sys.executable,
        str(script),
        "--days",
        str(days),
        "--window",
        str(window),
    ]
    if roots:
        cmd.append("--roots")
        cmd.extend(roots)
    else:
        cmd.extend(["--root", str(workspace_root)])
    cmd.append(output_flag)

    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            shell=False,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return (None, "prism_gain.py timed out after 10s.")
    except OSError as exc:
        return (None, f"Failed to execute prism_gain.py: {exc}")

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return (None, f"prism_gain.py error: {err}")
    return (proc.stdout, None)


def _tool_definitions() -> list[dict[str, Any]]:
    query_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "days": {
                "type": "integer",
                "minimum": 0,
                "description": "Lookback window in days (default: 7; 0 = all-time).",
            },
            "window": {
                "type": "integer",
                "minimum": 1,
                "description": "Reference context window in tokens (default: 500000).",
            },
            "roots": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional list of workspace root directories for multi-workspace rollup.",
            },
        },
        "additionalProperties": False,
    }

    return [
        {
            "name": "open_prism_telemetry",
            "title": "Prism Telemetry",
            "description": (
                "Open the PromptPrism v2 Context ROI & Recall Telemetry dashboard "
                "(side pane or full-page global view) and return a compact plain-text summary."
            ),
            "inputSchema": query_schema,
            "_meta": {
                "ui": {
                    "resourceUri": APP_URI,
                },
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {"type": "aux_pane", "title": "Prism Telemetry"},
                        {"type": "global", "title": "Prism Telemetry"},
                    ]
                },
            },
        },
        {
            "name": "fetch_prism_telemetry",
            "title": "Fetch Prism Telemetry",
            "description": (
                "UI helper: query scripts/prism_gain.py --json with --days, --window, and --roots filters."
            ),
            "inputSchema": query_schema,
            "_meta": {
                "ui": {
                    "visibility": ["app"],
                }
            },
        },
        {
            "name": "export_prism_markdown",
            "title": "Export Prism Telemetry Markdown",
            "description": (
                "UI helper: generate aggregate-only Markdown benchmark table and Shields.io badges."
            ),
            "inputSchema": query_schema,
            "_meta": {
                "ui": {
                    "visibility": ["app"],
                }
            },
        },
    ]


class PrismTelemetryServer:
    """Minimal pure-stdlib JSON-RPC 2.0 MCP stdio server for prism-telemetry-ui."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root

    def _query_telemetry(self, arguments: dict[str, Any]) -> dict[str, Any]:
        days = _coerce_int(arguments.get("days"), DEFAULT_DAYS, minimum=0)
        window = _coerce_int(arguments.get("window"), DEFAULT_WINDOW, minimum=1)
        roots = _coerce_roots(arguments.get("roots"))

        raw_json, err = _run_prism_gain(
            self.workspace_root,
            days=days,
            window=window,
            roots=roots,
            output_flag="--json",
        )
        if err is not None or raw_json is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": err or "Unknown telemetry error."}],
            }

        try:
            metrics = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"Invalid JSON from prism_gain.py: {exc}"}],
            }

        summary = _format_plain_summary(metrics)
        active_roots = roots if roots else [str(self.workspace_root)]
        scope_label = (
            f"Multi-workspace rollup ({len(active_roots)} roots)"
            if roots
            else "Workspace ledger: .blackbox/prism_metrics.db"
        )
        return {
            "content": [{"type": "text", "text": summary}],
            "structuredContent": {
                "metrics": metrics,
                "default_root": str(self.workspace_root),
                "active_roots": active_roots,
                "custom_roots": bool(roots),
                "scope_label": scope_label,
            },
        }

    def _export_markdown(self, arguments: dict[str, Any]) -> dict[str, Any]:
        days = _coerce_int(arguments.get("days"), DEFAULT_DAYS, minimum=0)
        window = _coerce_int(arguments.get("window"), DEFAULT_WINDOW, minimum=1)
        roots = _coerce_roots(arguments.get("roots"))

        md_out, err = _run_prism_gain(
            self.workspace_root,
            days=days,
            window=window,
            roots=roots,
            output_flag="--markdown",
        )
        if err is not None or md_out is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": err or "Failed to generate Markdown."}],
            }
        md_clean = md_out.strip()
        return {
            "content": [{"type": "text", "text": md_clean}],
            "structuredContent": {"markdown": md_clean},
        }

    def handle_request(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications (no id) produce no JSON-RPC response.
        if req_id is None:
            return None

        def ok(result: dict[str, Any]) -> dict[str, Any]:
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        def fail(code: int, message: str) -> dict[str, Any]:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": code, "message": message},
            }

        if method == "initialize":
            proto = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
            return ok(
                {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                }
            )

        if method == "ping":
            return ok({})

        if method == "tools/list":
            return ok({"tools": _tool_definitions()})

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return fail(-32602, "Tool arguments must be a JSON object.")
            if tool_name in ("open_prism_telemetry", "fetch_prism_telemetry"):
                return ok(self._query_telemetry(arguments))
            if tool_name == "export_prism_markdown":
                return ok(self._export_markdown(arguments))
            return fail(-32601, f"Unknown tool: {tool_name}")

        if method == "resources/list":
            return ok(
                {
                    "resources": [
                        {
                            "uri": APP_URI,
                            "name": "PromptPrism Telemetry Dashboard",
                            "description": "Self-contained dark/light MCP App UI for PromptPrism Context ROI telemetry.",
                            "mimeType": APP_MIME,
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                }
            )

        if method == "resources/templates/list":
            return ok({"resourceTemplates": []})

        if method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != APP_URI:
                return fail(-32602, f"Unknown resource URI: {uri}")
            try:
                html = _load_dashboard_html()
            except OSError as exc:
                return fail(-32603, f"Failed to read dashboard HTML: {exc}")
            return ok(
                {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": APP_MIME,
                            "text": html,
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                }
            )

        if method == "prompts/list":
            return ok({"prompts": []})

        return fail(-32601, f"Method not found: {method}")

    def serve_stdio(self) -> int:
        stdin = sys.stdin
        stdout = sys.stdout
        for raw_line in stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                stdout.write(json.dumps(err_resp, separators=(",", ":")) + "\n")
                stdout.flush()
                continue

            if not isinstance(msg, dict):
                continue
            resp = self.handle_request(msg)
            if resp is not None:
                stdout.write(json.dumps(resp, separators=(",", ":")) + "\n")
                stdout.flush()
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="server.py",
        description="PromptPrism Telemetry UI local MCP App stdio server.",
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="Default workspace directory containing .blackbox/prism_metrics.db.",
    )
    args = parser.parse_args(argv)
    ws_root = _resolve_workspace_root(args.workspace_root)
    server = PrismTelemetryServer(workspace_root=ws_root)
    return server.serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
