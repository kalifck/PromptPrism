"""Self-tests for plugins/prism-telemetry-ui (MCP App stdio server, HTML CSP, visibility)."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = REPO_ROOT / "plugins" / "prism-telemetry-ui"
SERVER_PY = PLUGIN_DIR / "server.py"
DASHBOARD_HTML = PLUGIN_DIR / "ui" / "dashboard.html"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import prism_gain  # noqa: E402

ALLOWED_PLUGIN_FIELDS = frozenset(
    {
        "name",
        "displayName",
        "description",
        "version",
        "logo",
        "suggestedPrompts",
        "author",
        "homepage",
        "repository",
        "disabled",
    }
)


def _rpc_session(server_path: Path, workspace: Path, requests: list[dict]) -> list[dict]:
    payload = "\n".join(json.dumps(req) for req in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, str(server_path), "--workspace-root", str(workspace)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines]


def test_plugin_manifest_and_mcp_config_schema() -> None:
    manifest = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "prism-telemetry-ui"
    assert set(manifest.keys()).issubset(ALLOWED_PLUGIN_FIELDS)
    assert len(manifest.get("suggestedPrompts", [])) == 3

    mcp_cfg = json.loads((PLUGIN_DIR / "mcp_config.json").read_text(encoding="utf-8"))
    servers = mcp_cfg["mcpServers"]
    assert "prism-telemetry" in servers
    args = servers["prism-telemetry"]["args"]
    assert "${PLUGIN_ROOT}/server.py" in args


def test_bundled_dashboard_html_is_self_contained_and_csp_clean() -> None:
    assert DASHBOARD_HTML.is_file()
    raw = DASHBOARD_HTML.read_bytes()
    assert 10_000 < len(raw) < 10 * 1024 * 1024
    html = raw.decode("utf-8")

    # Zero external script/stylesheet references (passes default CSP: default-src 'none')
    assert not re.search(r'<script[^>]+src=["\']https?://', html, re.IGNORECASE)
    assert not re.search(r'<link[^>]+href=["\']https?://', html, re.IGNORECASE)
    # No browser storage (isolated opaque iframe)
    assert "localStorage" not in html
    assert "sessionStorage" not in html
    assert "indexedDB" not in html

    # Dark/light Antigravity host style variables & official MCP Apps SDK handshake
    assert "--color-background-primary" in html
    assert "--color-text-primary" in html
    assert 'data-theme="dark"' in html
    assert "ui/initialize" in html

    # Required dashboard controls & KPI sections
    for el_id in ("arcEffective", "arcHard", "daysSelect", "rootsInput", "refreshBtn", "copyMdBtn"):
        assert f'id="{el_id}"' in html

    # Verify the inlined ES module parses cleanly with zero syntax corruption (e.g. $` expansion)
    m = re.search(r'<script type="module">(.*?)</script>', html, re.S)
    assert m is not None
    assert "<!DOCTYPE html>" not in m.group(1)
    node_bin = shutil.which("node")
    if node_bin:
        chk = subprocess.run(
            [node_bin, "--input-type=module", "--check"],
            input=m.group(1),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        assert chk.returncode == 0, chk.stderr


def test_mcp_stdio_protocol_entrypoints_visibility_and_cli_fallbacks(tmp_path: Path) -> None:
    ws_a = tmp_path / "ws_a"
    ws_b = tmp_path / "ws_b"
    ws_a.mkdir()
    ws_b.mkdir()

    # Populate telemetry in two workspaces
    prism_gain.log_event(
        ws_a,
        tool="bb_test",
        target="tests/test_a.py",
        raw_bytes=8000,
        emitted_bytes=80,
        exit_code=0,
        elapsed_ms=25,
    )
    prism_gain.log_event(
        ws_b,
        tool="bb_test",
        target="tests/test_b.py",
        raw_bytes=12000,
        emitted_bytes=120,
        exit_code=1,
        elapsed_ms=40,
        first_fail_id="tests/test_b.py::test_fail",
    )

    responses = _rpc_session(
        SERVER_PY,
        ws_a,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "ui://prism-telemetry/dashboard.html"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
            # Entrypoint launch contract: called with {}
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "open_prism_telemetry", "arguments": {}}},
            # App-only helper with --days and --roots multi-workspace filter
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "fetch_prism_telemetry",
                    "arguments": {"days": 0, "window": 500000, "roots": [str(ws_a), str(ws_b)]},
                },
            },
            # App-only markdown exporter
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "export_prism_markdown", "arguments": {"days": 7}},
            },
        ],
    )

    by_id = {r["id"]: r["result"] for r in responses}
    assert len(responses) == 7  # Notification emitted no response

    # 1. Initialize capabilities
    assert by_id[1]["serverInfo"]["name"] == "prism-telemetry-ui"
    assert "tools" in by_id[1]["capabilities"]
    assert "resources" in by_id[1]["capabilities"]

    # 2. UI resource MIME & HTML
    res_list = by_id[2]["resources"]
    assert res_list[0]["uri"] == "ui://prism-telemetry/dashboard.html"
    assert res_list[0]["mimeType"] == "text/html;profile=mcp-app"
    read_item = by_id[3]["contents"][0]
    assert read_item["mimeType"] == "text/html;profile=mcp-app"
    assert "<!DOCTYPE html>" in read_item["text"]

    # 3. Tools metadata: aux_pane + global entrypoints AND _meta.ui.visibility: ["app"] on helpers
    tools = {t["name"]: t for t in by_id[4]["tools"]}
    open_meta = tools["open_prism_telemetry"]["_meta"]
    assert open_meta["ui"]["resourceUri"] == "ui://prism-telemetry/dashboard.html"
    ep_types = {e["type"] for e in open_meta["com.google.antigravity/ui"]["entrypoints"]}
    assert ep_types == {"aux_pane", "global"}

    assert tools["fetch_prism_telemetry"]["_meta"]["ui"]["visibility"] == ["app"]
    assert tools["export_prism_markdown"]["_meta"]["ui"]["visibility"] == ["app"]

    # 4. open_prism_telemetry({}) returns both CLI plain-text fallback AND structuredContent
    open_res = by_id[5]
    assert not open_res.get("isError")
    cli_text = open_res["content"][0]["text"]
    assert "Hard Measured Runway" in cli_text
    assert "Est. Effective Runway" in cli_text
    assert "Stdout Compression" in cli_text
    assert open_res["structuredContent"]["metrics"]["stdout"]["raw_tokens"] == 2000

    # 5. fetch_prism_telemetry multi-workspace rollup + CLI fallback
    fetch_res = by_id[6]
    assert not fetch_res.get("isError")
    assert fetch_res["structuredContent"]["metrics"]["workspaces_count"] == 2
    assert fetch_res["structuredContent"]["metrics"]["stdout"]["raw_tokens"] == 5000
    assert "2 workspace(s)" in fetch_res["content"][0]["text"]

    # 6. export_prism_markdown returns aggregate-only Markdown + Shields.io badges
    md_res = by_id[7]
    assert not md_res.get("isError")
    assert "img.shields.io/badge/Stdout%20Compression-" in md_res["structuredContent"]["markdown"]
    assert md_res["content"][0]["text"] == md_res["structuredContent"]["markdown"]
