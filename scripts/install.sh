#!/usr/bin/env bash
set -euo pipefail

# PromptPrism 1-Command Installer for macOS / Linux / WSL
# Works both from a local clone AND remotely via:
#   curl -fsSL https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.sh | bash -s -- --all --init-dna

PRISM_REF="${PRISM_REF:-main}"
PRISM_RAW_BASE="https://raw.githubusercontent.com/kalifck/PromptPrism/${PRISM_REF}"

LOCAL_MODE=0
REPO_ROOT=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  CANDIDATE_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
  if [[ -f "${CANDIDATE_ROOT}/agents/opencode/prism.md" ]]; then
    LOCAL_MODE=1
    REPO_ROOT="$CANDIDATE_ROOT"
  fi
fi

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
  (every harness flag below also installs the Python tools into scripts/, never overwriting)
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

install_file() {
  local rel="$1"
  local dst="$2"
  local no_overwrite="${3:-0}"
  if [[ "$no_overwrite" -eq 1 && -f "$dst" ]]; then
    echo "[SKIP] Already exists (preserved): $dst"
    return
  fi
  mkdir -p "$(dirname "$dst")"
  if [[ "$LOCAL_MODE" -eq 1 ]]; then
    cp "${REPO_ROOT}/${rel}" "$dst"
  else
    curl -fsSL "${PRISM_RAW_BASE}/${rel}" -o "$dst"
  fi
  echo "[OK]   Installed: $dst"
}

# Every prompt below tells the agent to run these tools, so they always come along.
if [[ "$DO_AGY" -eq 1 || "$DO_CLAUDE" -eq 1 || "$DO_OPENCODE" -eq 1 || "$DO_CURSOR" -eq 1 ]]; then
  for tool in repo_graph bb_test prism_gain prism_diff prism_gate prism_packet; do
    install_file "scripts/${tool}.py" "${DEST_ROOT}/scripts/${tool}.py" 1
  done
fi

if [[ "$DO_AGY" -eq 1 ]]; then
  install_file "agents/antigravity/plugin.json" "${DEST_ROOT}/.agents/plugins/prompt-prism/plugin.json"
  install_file "agents/antigravity/hooks.json" "${DEST_ROOT}/.agents/plugins/prompt-prism/hooks.json"
  install_file "templates/hooks/prism_guard.py" "${DEST_ROOT}/.agents/plugins/prompt-prism/hooks/prism_guard.py"
  install_file "agents/antigravity/rules/context-hygiene.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/rules/context-hygiene.md"
  install_file "agents/antigravity/agents/arch-watchdog.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/agents/arch-watchdog.md"
  install_file "agents/antigravity/agents/diff-falsifier.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/agents/diff-falsifier.md"
  install_file "agents/antigravity/skills/baton/SKILL.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/skills/baton/SKILL.md"
  install_file "agents/antigravity/skills/baton/resources/BATON.template.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/skills/baton/resources/BATON.template.md"
  install_file "agents/antigravity/skills/prism-loop/SKILL.md" "${DEST_ROOT}/.agents/plugins/prompt-prism/skills/prism-loop/SKILL.md"
fi

if [[ "$DO_CLAUDE" -eq 1 ]]; then
  install_file "agents/claude-code/prompt-prism.md" "${DEST_ROOT}/.claude/agents/prompt-prism.md"
fi

if [[ "$DO_OPENCODE" -eq 1 ]]; then
  install_file "agents/opencode/prism.md" "${DEST_ROOT}/.opencode/agents/prism.md"
  install_file "agents/opencode/scout-medic.md" "${DEST_ROOT}/.opencode/agents/scout-medic.md"
fi

if [[ "$DO_OPENCODE_GLOBAL" -eq 1 ]]; then
  install_file "agents/opencode/prism.md" "${HOME}/.config/opencode/agents/prism.md"
  install_file "agents/opencode/scout-medic.md" "${HOME}/.config/opencode/agents/scout-medic.md"
  install_file "agents/antigravity/skills/baton/SKILL.md" "${HOME}/.config/opencode/skills/baton/SKILL.md"
fi

if [[ "$DO_CURSOR" -eq 1 ]]; then
  install_file "agents/cursor-codex/prompt-prism.mdc" "${DEST_ROOT}/.cursor/rules/prompt-prism.mdc"
fi

if [[ "$DO_INIT_DNA" -eq 1 ]]; then
  install_file "templates/founder_dna.example.md" "${DEST_ROOT}/.agents/founder_dna.md" 1
fi

echo ""
echo "PromptPrism ready! See https://github.com/kalifck/PromptPrism/blob/main/docs/PROTOCOL.md"
