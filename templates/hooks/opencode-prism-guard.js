/**
 * PromptPrism v2.2 — OpenCode Thin Guard Shim (pure ESM, zero dependencies).
 *
 * Installed into `.opencode/plugins/prism-guard.js` via `python prism_init.py --with-hooks`.
 * Single source of truth: fast-filters irrelevant tool calls in JS, then delegates all
 * shell-runner and large-3D-read policy checks to `.agents/hooks/prism_guard.py`.
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const PLUGIN_DIR = path.dirname(fileURLToPath(import.meta.url));

const SHELL_TOOLS = new Set([
  "bash",
  "shell",
  "terminal",
  "powershell",
  "cmd",
  "run_command",
  "run_shell_command",
  "exec",
]);
const LARGE_3D_EXTS = new Set([".gcode", ".gco", ".stl", ".step", ".stp"]);
const PY_CANDIDATES = process.platform === "win32" ? ["python", "python3"] : ["python3", "python"];

function isFile(p) {
  try {
    return fs.existsSync(p) && fs.statSync(p).isFile();
  } catch {
    return false;
  }
}

function collectRoots(args, ctx) {
  const roots = [];
  for (const cand of [args?.workdir, args?.cwd, ctx?.directory, ctx?.worktree]) {
    if (typeof cand === "string" && cand.trim() && !roots.includes(cand)) {
      roots.push(cand);
    }
  }
  return roots.length > 0 ? roots : [process.cwd()];
}

function findGuardScript(roots) {
  for (const root of roots) {
    const p = path.join(root, ".agents", "hooks", "prism_guard.py");
    if (isFile(p)) return p;
  }
  const sibling = path.join(PLUGIN_DIR, "prism_guard.py");
  return isFile(sibling) ? sibling : null;
}

function runGuard(guardScript, payload) {
  const stdin = JSON.stringify(payload);
  for (const py of PY_CANDIDATES) {
    const res = spawnSync(py, [guardScript, "--harness", "claude"], {
      input: stdin,
      encoding: "utf8",
      timeout: 5000,
      windowsHide: true,
    });
    if (res.error && res.error.code === "ENOENT") continue;
    if (res.status === 2) {
      const msg = (res.stderr || "").trim();
      if (msg) return msg;
    }
    return null;
  }
  return null;
}

export const PrismGuardPlugin = async (ctx = {}) => {
  return {
    "tool.execute.before": async (input, output) => {
      if (process.env.PRISM_BB_ACTIVE === "1") return;

      const tool = typeof input?.tool === "string" ? input.tool.trim().toLowerCase() : "";
      const args = output?.args;
      if (!args || typeof args !== "object") return;

      const roots = collectRoots(args, ctx);
      const guardScript = findGuardScript(roots);
      if (!guardScript) return;

      if (tool === "read") {
        if (args.offset != null || args.limit != null) return;
        const rawPath = args.filePath ?? args.file_path ?? args.path;
        if (typeof rawPath !== "string" || !rawPath.trim()) return;
        if (!LARGE_3D_EXTS.has(path.extname(rawPath.trim()).toLowerCase())) return;
        if (!roots.some((r) => isFile(path.join(r, "scripts", "bb_3d.py")))) return;
        const block = runGuard(guardScript, {
          tool_name: "Read",
          tool_input: { file_path: rawPath.trim() },
          cwd: roots[0],
          workspace_roots: roots,
        });
        if (block) throw new Error(block);
        return;
      }

      if (tool && !SHELL_TOOLS.has(tool)) return;
      const command = args.command ?? args.cmd;
      if (typeof command !== "string" || !command.trim()) return;
      if (!roots.some((r) => isFile(path.join(r, "scripts", "bb_test.py")))) return;

      const block = runGuard(guardScript, {
        tool_name: "Bash",
        tool_input: { command },
        cwd: roots[0],
        workspace_roots: roots,
      });
      if (block) throw new Error(block);
    },
  };
};

export default PrismGuardPlugin;
