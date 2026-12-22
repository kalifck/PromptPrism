/**
 * PromptPrism v2 — OpenCode Bare-Runner Shell Guard Plugin (zero dependencies, pure ESM).
 *
 * Installed into `.opencode/plugins/prism-guard.js` via `python prism_init.py --with-hooks`.
 * Intercepts bare test/lint/typecheck runners (`pytest`, `python -m pytest`, `npm test`,
 * `tsc`, `ruff`, `mypy`, `pyright`) before shell execution and redirects to `scripts/bb_test.py`.
 * Also blocks un-ranged `read` of large (>32 KB) .gcode/.stl/.step files when scripts/bb_3d.py exists.
 */

import fs from "node:fs";
import path from "node:path";
import process from "node:process";

const RE_ENV_ASSIGN = /^[A-Za-z_][A-Za-z0-9_]*=.*$/;
const RE_PYTHON_EXE = /^python(?:\d+(?:\.\d+)?)?$/;

const SHELL_TOOL_NAMES = new Set([
  "bash",
  "shell",
  "terminal",
  "powershell",
  "cmd",
  "run_command",
  "run_shell_command",
  "exec",
]);

const BLOCKED_DIRECT_RUNNERS = new Set(["pytest", "ruff", "mypy", "pyright", "tsc"]);
const LARGE_3D_SUFFIXES = new Set([".gcode", ".gco", ".stl", ".step", ".stp"]);
const LARGE_3D_MIN_BYTES = 32768;
const HELP_VERSION_FLAGS = new Set(["--version", "--help", "-h", "-V"]);

const ENV_VALUE_FLAGS = new Set(["-u", "--unset", "-C", "--chdir"]);
const UV_GLOBAL_VALUE_FLAGS = new Set([
  "--directory",
  "--project",
  "--config-file",
  "--cache-dir",
]);
const UV_RUN_VALUE_FLAGS = new Set([
  "--with",
  "-w",
  "--with-editable",
  "--with-requirements",
  "--python",
  "-p",
  "--group",
  "--only-group",
  "--no-group",
  "--extra",
  "--directory",
  "--project",
  "--env-file",
  "--package",
  "--from",
  "-C",
]);
const NPX_VALUE_FLAGS = new Set(["-p", "--package", "-c", "--call"]);
const NPM_VALUE_FLAGS = new Set([
  "--prefix",
  "-C",
  "--workspace",
  "-w",
  "--userconfig",
  "--cache",
]);
const PYTHON_VALUE_FLAGS = new Set(["-W", "-X"]);

const REDIRECT_HINTS = {
  pytest:
    "Blocked bare pytest: use python scripts/bb_test.py [args...] (1-line PASS; recall failures via --show 1).",
  ruff:
    'Blocked bare ruff: use python scripts/bb_test.py --kind lint --cmd "ruff ..." (recall failures via --show 1).',
  mypy:
    'Blocked bare mypy: use python scripts/bb_test.py --kind typecheck --cmd "mypy ..." (recall failures via --show 1).',
  pyright:
    'Blocked bare pyright: use python scripts/bb_test.py --kind typecheck --cmd "pyright ..." (recall failures via --show 1).',
  tsc:
    'Blocked bare tsc: use python scripts/bb_test.py --kind typecheck --cmd "tsc ..." (recall failures via --show 1).',
  "npm test":
    'Blocked bare npm test: use python scripts/bb_test.py --kind test --cmd "npm test" (recall failures via --show 1).',
};

function splitShellSegments(command) {
  const segments = [];
  let buf = "";
  let inSingle = false;
  let inDouble = false;

  for (let i = 0; i < command.length; i += 1) {
    const ch = command[i];
    if (inSingle) {
      buf += ch;
      if (ch === "'") inSingle = false;
      continue;
    }
    if (inDouble) {
      if (ch === "\\" && i + 1 < command.length && (command[i + 1] === '"' || command[i + 1] === "\\")) {
        buf += ch + command[i + 1];
        i += 1;
        continue;
      }
      buf += ch;
      if (ch === '"') inDouble = false;
      continue;
    }
    if (ch === "'") {
      inSingle = true;
      buf += ch;
      continue;
    }
    if (ch === '"') {
      inDouble = true;
      buf += ch;
      continue;
    }
    if ((ch === "&" || ch === "|") && i + 1 < command.length && command[i + 1] === ch) {
      const seg = buf.trim();
      if (seg) segments.push(seg);
      buf = "";
      i += 1;
      continue;
    }
    if (ch === ";" || ch === "|" || ch === "\n" || ch === "\r") {
      const seg = buf.trim();
      if (seg) segments.push(seg);
      buf = "";
      continue;
    }
    buf += ch;
  }

  const tail = buf.trim();
  if (tail) segments.push(tail);
  return segments;
}

function tokenizeSegment(segment) {
  const tokens = [];
  let buf = "";
  let inSingle = false;
  let inDouble = false;
  let hasToken = false;

  for (let i = 0; i < segment.length; i += 1) {
    const ch = segment[i];
    if (inSingle) {
      if (ch === "'") inSingle = false;
      else buf += ch;
      continue;
    }
    if (inDouble) {
      if (ch === "\\" && i + 1 < segment.length && (segment[i + 1] === '"' || segment[i + 1] === "\\")) {
        buf += segment[i + 1];
        i += 1;
        continue;
      }
      if (ch === '"') inDouble = false;
      else buf += ch;
      continue;
    }
    if (ch === " " || ch === "\t") {
      if (hasToken) {
        tokens.push(buf);
        buf = "";
        hasToken = false;
      }
      continue;
    }
    if (ch === "'") {
      inSingle = true;
      hasToken = true;
      continue;
    }
    if (ch === '"') {
      inDouble = true;
      hasToken = true;
      continue;
    }
    buf += ch;
    hasToken = true;
  }

  if (hasToken) tokens.push(buf);
  return tokens;
}

function exeName(token) {
  const parts = token.replaceAll("\\", "/").split("/");
  const base = parts[parts.length - 1].toLowerCase();
  for (const ext of [".exe", ".cmd", ".bat", ".ps1"]) {
    if (base.endsWith(ext)) return base.slice(0, -ext.length);
  }
  return base;
}

function isPythonExe(name) {
  return name === "py" || RE_PYTHON_EXE.test(name);
}

function skipFlags(tokens, start, valueFlags) {
  let i = start;
  while (i < tokens.length) {
    const tok = tokens[i];
    if (tok === "--") return i + 1;
    if (!tok.startsWith("-") || tok === "-") break;
    if (valueFlags.has(tok)) {
      i += 2;
      continue;
    }
    i += 1;
  }
  return i;
}

function detectSegmentBareRunner(segment) {
  let tokens = tokenizeSegment(segment);
  if (tokens.length === 0) return null;

  for (let step = 0; step < 16; step += 1) {
    if (tokens.length === 0) return null;

    const first = tokens[0];
    if (first === "&" && tokens.length > 1) {
      tokens = tokens.slice(1);
      continue;
    }
    if (RE_ENV_ASSIGN.test(first)) {
      tokens = tokens.slice(1);
      continue;
    }

    const name = exeName(first);

    if (name === "env") {
      let idx = skipFlags(tokens, 1, ENV_VALUE_FLAGS);
      while (idx < tokens.length && RE_ENV_ASSIGN.test(tokens[idx])) idx += 1;
      tokens = tokens.slice(idx);
      continue;
    }

    if (name === "uv") {
      let idx = skipFlags(tokens, 1, UV_GLOBAL_VALUE_FLAGS);
      if (idx < tokens.length && tokens[idx] === "run") {
        idx = skipFlags(tokens, idx + 1, UV_RUN_VALUE_FLAGS);
        tokens = tokens.slice(idx);
        continue;
      }
      return null;
    }

    if (name === "npx" || name === "pnpx") {
      const idx = skipFlags(tokens, 1, NPX_VALUE_FLAGS);
      tokens = tokens.slice(idx);
      continue;
    }

    if (isPythonExe(name)) {
      let i = 1;
      let foundModule = false;
      while (i < tokens.length) {
        const tok = tokens[i];
        if (HELP_VERSION_FLAGS.has(tok) || tok === "-c") return null;
        if (tok === "-m") {
          if (i + 1 < tokens.length) {
            tokens = tokens.slice(i + 1);
            foundModule = true;
          } else {
            return null;
          }
          break;
        }
        if (PYTHON_VALUE_FLAGS.has(tok)) {
          i += 2;
          continue;
        }
        if (tok.startsWith("-") && tok !== "-") {
          i += 1;
          continue;
        }
        return null;
      }
      if (foundModule) continue;
      return null;
    }

    break;
  }

  if (tokens.length === 0) return null;

  const cmd = exeName(tokens[0]);
  const args = tokens.slice(1);

  if (cmd === "bb_test.py") return null;
  if (args.some((arg) => HELP_VERSION_FLAGS.has(arg))) return null;
  if (BLOCKED_DIRECT_RUNNERS.has(cmd)) return cmd;

  if (cmd === "npm") {
    const idx = skipFlags(tokens, 1, NPM_VALUE_FLAGS);
    if (idx >= tokens.length) return null;
    const subcmd = tokens[idx].toLowerCase();
    if (subcmd === "test") return "npm test";
    if (subcmd === "run") {
      const nextIdx = skipFlags(tokens, idx + 1, NPM_VALUE_FLAGS);
      if (nextIdx < tokens.length && tokens[nextIdx].toLowerCase() === "test") {
        return "npm test";
      }
    }
  }

  return null;
}

function detectBareRunner(command) {
  if (typeof command !== "string" || !command.trim()) return null;
  for (const segment of splitShellSegments(command)) {
    const blocked = detectSegmentBareRunner(segment);
    if (blocked !== null) return blocked;
  }
  return null;
}

function formatRedirectMessage(tool) {
  return (
    REDIRECT_HINTS[tool] ??
    `Blocked bare ${tool}: use python scripts/bb_test.py --cmd "${tool} ..." instead.`
  );
}

function hasBbTest(roots) {
  const candidates = roots.length > 0 ? roots : [process.cwd()];
  for (const root of candidates) {
    try {
      const candidate = path.join(root, "scripts", "bb_test.py");
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return true;
      }
    } catch {
      // Ignore inaccessible paths.
    }
  }
  return false;
}

function isFile(candidate) {
  try {
    return fs.existsSync(candidate) && fs.statSync(candidate).isFile();
  } catch {
    return false;
  }
}

// Un-ranged read of a large .gcode/.stl/.step artifact -> 1-line redirect message, else null.
function detectLargeRead(args, roots) {
  if (!args || typeof args !== "object") return null;
  if (args.offset != null || args.limit != null) return null;
  const raw = args.filePath ?? args.file_path ?? args.path;
  if (typeof raw !== "string" || !raw.trim()) return null;
  const filePath = raw.trim();
  if (!LARGE_3D_SUFFIXES.has(path.extname(filePath).toLowerCase())) return null;
  const bases = roots.length > 0 ? roots : [process.cwd()];
  if (!bases.some((root) => isFile(path.join(root, "scripts", "bb_3d.py")))) return null;
  const candidates = path.isAbsolute(filePath)
    ? [filePath]
    : bases.map((root) => path.join(root, filePath));
  for (const cand of candidates) {
    if (!isFile(cand)) continue;
    const size = fs.statSync(cand).size;
    if (size <= LARGE_3D_MIN_BYTES) return null;
    const shown = filePath.replaceAll("\\", "/");
    return (
      `Blocked full read of ${path.basename(filePath)} (${Math.floor(size / 1024)} KB): ` +
      `use python scripts/bb_3d.py --summary ${shown} then --slice ... (or Read with offset/limit).`
    );
  }
  return null;
}

export const PrismGuardPlugin = async (ctx = {}) => {
  return {
    "tool.execute.before": async (input, output) => {
      if (process.env.PRISM_BB_ACTIVE === "1") return;

      const toolName = input?.tool;
      const roots = [];
      for (const candidate of [
        output?.args?.workdir,
        output?.args?.cwd,
        input?.cwd,
        input?.directory,
        ctx?.directory,
        ctx?.worktree,
      ]) {
        if (typeof candidate === "string" && candidate.trim()) {
          roots.push(candidate.trim());
        }
      }

      if (typeof toolName === "string" && toolName.trim().toLowerCase() === "read") {
        const readBlock = detectLargeRead(output?.args, roots);
        if (readBlock !== null) throw new Error(readBlock);
        return;
      }

      if (typeof toolName === "string" && toolName.trim()) {
        if (!SHELL_TOOL_NAMES.has(toolName.trim().toLowerCase())) return;
      }

      const command = output?.args?.command ?? output?.args?.cmd;
      if (typeof command !== "string" || !command.trim()) return;

      if (!hasBbTest(roots)) return;

      const blockedTool = detectBareRunner(command);
      if (blockedTool !== null) {
        throw new Error(formatRedirectMessage(blockedTool));
      }
    },
  };
};

export default PrismGuardPlugin;
