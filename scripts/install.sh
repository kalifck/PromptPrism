#!/usr/bin/env bash
set -euo pipefail

# PromptPrism 1-Command Installer for macOS / Linux / WSL
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TARGET="."
DO_AGY=0
DO_CLAUDE=0
DO_OPENCODE=0
DO_OPENCODE_GLOBAL=0
DO_CURSOR=0
DO_INIT_DNA=0
ANY_FLAG=0

usage() {
  cat <<'EOF'
PromptPrism Installer — select one or more flags:
  --all              Install Antigravity + Claude Code + OpenCode into --target
  --antigravity      Install .agents/plugins/prompt-prism/ into --target
  --claude           Install .claude/agents/prompt-prism.md into --target
  --opencode         Install .opencode/agents/prism.md into --target
  --opencode-global  Install ~/.config/opencode/agents/prism.md (global @prism)
  --cursor           Install .cursor/rules/prompt-prism.mdc into --target
  --init-dna         Scaffold .agents/founder_dna.md if not present
  --target <dir>     Target repository directory (default: current directory)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --all) DO_AGY=1; DO_CLAUDE=1; DO_OPENCODE=1; ANY_FLAG=1; shift ;;
    --antigravity) DO_AGY=1; ANY_FLAG=1; shift ;;
    --claude) DO_CLAUDE=1; ANY_FLAG=1; shift ;;
    --opencode) DO_OPENCODE=1; ANY_FLAG=1; shift ;;
    --opencode-global) DO_OPENCODE_GLOBAL=1; ANY_FLAG=1; shift ;;
    --cursor) DO_CURSOR=1; ANY_FLAG=1; shift ;;
    --init-dna) DO_INIT_DNA=1; ANY_FLAG=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown flag: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ "$ANY_FLAG" -eq 0 ]]; then
  usage
  exit 0
fi

mkdir -p "$TARGET"
DEST_ROOT="$(cd "$TARGET" && pwd)"

copy_file() {
  local src="${REPO_ROOT}/$1"
  local dst="$2"
  local no_overwrite="${3:-0}"
  if [[ "$no_overwrite" -eq 1 && -f "$dst" ]]; then
    echo "[SKIP] Already exists (preserved): $dst"
    return
  fi
  mkdir -p "$(dirname "$dst")"
  cp "$src" "$dst"
  echo "[OK]   Installed: $dst"
}

if [[ "$DO_AGY" -eq 1 ]]; then
  copy_file "agents/antigravity/plugin.json" "${DEST_ROOT}/.agents/plugins/prompt-prism/plugin.json"
  copy_file "agents/antigravity/agents/prompt-prism.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/agents/prompt-prism.md"
fi

if [[ "$DO_CLAUDE" -eq 1 ]]; then
  copy_file "agents/claude-code/prompt-prism.md" "${DEST_ROOT}/.claude/agents/prompt-prism.md"
fi

if [[ "$DO_OPENCODE" -eq 1 ]]; then
  copy_file "agents/opencode/prism.md" "${DEST_ROOT}/.opencode/agents/prism.md"
fi

if [[ "$DO_OPENCODE_GLOBAL" -eq 1 ]]; then
  copy_file "agents/opencode/prism.md" "${HOME}/.config/opencode/agents/prism.md"
fi

if [[ "$DO_CURSOR" -eq 1 ]]; then
  copy_file "agents/cursor-codex/prompt-prism.mdc" "${DEST_ROOT}/.cursor/rules/prompt-prism.mdc"
fi

if [[ "$DO_INIT_DNA" -eq 1 ]]; then
  copy_file "templates/founder_dna.example.md" "${DEST_ROOT}/.agents/founder_dna.md" 1
fi

echo ""
echo "PromptPrism ready! Read docs/PROTOCOL.md for the 3-Gate Auto-Bypass workflow."
