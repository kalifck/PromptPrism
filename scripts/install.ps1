<#
.SYNOPSIS
    PromptPrism 1-Command Installer for Windows PowerShell (5.1+ and 7+).
.EXAMPLE
    .\scripts\install.ps1 -Target C:\path\to\your-repo -All -InitDna
    .\scripts\install.ps1 -OpenCodeGlobal
#>
[CmdletBinding()]
param(
    [string]$Target = ".",
    [switch]$Antigravity,
    [switch]$Claude,
    [switch]$OpenCode,
    [switch]$OpenCodeGlobal,
    [switch]$Cursor,
    [switch]$All,
    [switch]$InitDna
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

if (-not ($Antigravity -or $Claude -or $OpenCode -or $OpenCodeGlobal -or $Cursor -or $All -or $InitDna)) {
    Write-Host "PromptPrism Installer — select one or more flags:" -ForegroundColor Cyan
    Write-Host "  -All              Install Antigravity + Claude Code + OpenCode into -Target"
    Write-Host "  -Antigravity      Install .agents/plugins/prompt-prism/ into -Target"
    Write-Host "  -Claude           Install .claude/agents/prompt-prism.md into -Target"
    Write-Host "  -OpenCode         Install .opencode/agents/prism.md into -Target"
    Write-Host "  -OpenCodeGlobal   Install ~/.config/opencode/agents/prism.md (global @prism)"
    Write-Host "  -Cursor           Install .cursor/rules/prompt-prism.mdc into -Target"
    Write-Host "  -InitDna          Scaffold .agents/founder_dna.md if not present"
    Write-Host "  -Target <dir>     Target repository directory (default: current directory)"
    exit 0
}

$TargetAbs = (Resolve-Path -Path $Target -ErrorAction SilentlyContinue)
if (-not $TargetAbs) {
    New-Item -ItemType Directory -Path $Target -Force | Out-Null
    $TargetAbs = Resolve-Path -Path $Target
}
$DestRoot = $TargetAbs.Path

function Copy-PrismFile {
    param([string]$SrcRel, [string]$DstAbs, [switch]$NoOverwrite)
    $src = Join-Path $RepoRoot $SrcRel
    if (-not (Test-Path $src)) { throw "Missing source file: $src" }
    if ($NoOverwrite -and (Test-Path $DstAbs)) {
        Write-Host "[SKIP] Already exists (preserved): $DstAbs" -ForegroundColor Yellow
        return
    }
    $parent = Split-Path -Parent $DstAbs
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    Copy-Item -Path $src -Destination $DstAbs -Force
    Write-Host "[OK]   Installed: $DstAbs" -ForegroundColor Green
}

if ($All -or $Antigravity) {
    Copy-PrismFile "agents\antigravity\plugin.json" (Join-Path $DestRoot ".agents\plugins\prompt-prism\plugin.json")
    Copy-PrismFile "agents\antigravity\agents\prompt-prism.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\agents\prompt-prism.md")
}

if ($All -or $Claude) {
    Copy-PrismFile "agents\claude-code\prompt-prism.md" (Join-Path $DestRoot ".claude\agents\prompt-prism.md")
}

if ($All -or $OpenCode) {
    Copy-PrismFile "agents\opencode\prism.md" (Join-Path $DestRoot ".opencode\agents\prism.md")
}

if ($OpenCodeGlobal) {
    $globalDst = Join-Path $HOME ".config\opencode\agents\prism.md"
    Copy-PrismFile "agents\opencode\prism.md" $globalDst
}

if ($Cursor) {
    Copy-PrismFile "agents\cursor-codex\prompt-prism.mdc" (Join-Path $DestRoot ".cursor\rules\prompt-prism.mdc")
}

if ($InitDna) {
    Copy-PrismFile "templates\founder_dna.example.md" (Join-Path $DestRoot ".agents\founder_dna.md") -NoOverwrite
}

Write-Host "`nPromptPrism ready! Read docs/PROTOCOL.md for the 3-Gate Auto-Bypass workflow." -ForegroundColor Cyan
