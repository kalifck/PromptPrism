<#
.SYNOPSIS
    PromptPrism 1-Command Installer for Windows PowerShell (5.1+ and 7+).
    Works both from a local clone AND remotely via:
      & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.ps1))) -All -InitDna
.EXAMPLE
    .\scripts\install.ps1 -Target C:\path\to\your-repo -All -InitDna
    .\scripts\install.ps1 -OpenCodeGlobal
#>
[CmdletBinding()]
param(
    [string]$Target = ".",
    [string]$Ref = "main",
    [switch]$Antigravity,
    [switch]$Claude,
    [switch]$OpenCode,
    [switch]$OpenCodeGlobal,
    [switch]$Cursor,
    [switch]$All,
    [switch]$InitDna
)

$ErrorActionPreference = "Stop"
$RawBase = "https://raw.githubusercontent.com/kalifck/PromptPrism/$Ref"

$LocalMode = $false
$RepoRoot = ""
if ($PSScriptRoot) {
    $Candidate = Split-Path -Parent $PSScriptRoot
    if (Test-Path (Join-Path $Candidate "agents\opencode\prism.md")) {
        $LocalMode = $true
        $RepoRoot = $Candidate
    }
}

if (-not ($Antigravity -or $Claude -or $OpenCode -or $OpenCodeGlobal -or $Cursor -or $All -or $InitDna)) {
    Write-Host "PromptPrism Installer - select one or more flags:" -ForegroundColor Cyan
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

function Install-PrismFile {
    param([string]$SrcRel, [string]$DstAbs, [switch]$NoOverwrite)
    if ($NoOverwrite -and (Test-Path $DstAbs)) {
        Write-Host "[SKIP] Already exists (preserved): $DstAbs" -ForegroundColor Yellow
        return
    }
    $parent = Split-Path -Parent $DstAbs
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    if ($LocalMode) {
        $src = Join-Path $RepoRoot $SrcRel
        if (-not (Test-Path $src)) { throw "Missing source file: $src" }
        Copy-Item -Path $src -Destination $DstAbs -Force
    } else {
        $relUrl = $SrcRel -replace '\\', '/'
        $uri = "$RawBase/$relUrl"
        Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $DstAbs
    }
    Write-Host "[OK]   Installed: $DstAbs" -ForegroundColor Green
}

# Every prompt below tells the agent to run these tools, so they always come along.
if ($All -or $Antigravity -or $Claude -or $OpenCode -or $Cursor) {
    foreach ($tool in "repo_graph", "bb_test", "prism_gain", "prism_diff", "prism_gate", "prism_packet") {
        Install-PrismFile "scripts\$tool.py" (Join-Path $DestRoot "scripts\$tool.py") -NoOverwrite
    }
}

if ($All -or $Antigravity) {
    Install-PrismFile "agents\antigravity\plugin.json" (Join-Path $DestRoot ".agents\plugins\prompt-prism\plugin.json")
    Install-PrismFile "agents\antigravity\hooks.json" (Join-Path $DestRoot ".agents\plugins\prompt-prism\hooks.json")
    Install-PrismFile "templates\hooks\prism_guard.py" (Join-Path $DestRoot ".agents\plugins\prompt-prism\hooks\prism_guard.py")
    Install-PrismFile "agents\antigravity\rules\context-hygiene.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\rules\context-hygiene.md")
    Install-PrismFile "agents\antigravity\agents\arch-watchdog.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\agents\arch-watchdog.md")
    Install-PrismFile "agents\antigravity\agents\diff-falsifier.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\agents\diff-falsifier.md")
    Install-PrismFile "agents\antigravity\skills\baton\SKILL.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\skills\baton\SKILL.md")
    Install-PrismFile "agents\antigravity\skills\baton\resources\BATON.template.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\skills\baton\resources\BATON.template.md")
    Install-PrismFile "agents\antigravity\skills\prism-loop\SKILL.md" (Join-Path $DestRoot ".agents\plugins\prompt-prism\skills\prism-loop\SKILL.md")
}

if ($All -or $Claude) {
    Install-PrismFile "agents\claude-code\prompt-prism.md" (Join-Path $DestRoot ".claude\agents\prompt-prism.md")
}

if ($All -or $OpenCode) {
    Install-PrismFile "agents\opencode\prism.md" (Join-Path $DestRoot ".opencode\agents\prism.md")
    Install-PrismFile "agents\opencode\scout-medic.md" (Join-Path $DestRoot ".opencode\agents\scout-medic.md")
}

if ($OpenCodeGlobal) {
    Install-PrismFile "agents\opencode\prism.md" (Join-Path $HOME ".config\opencode\agents\prism.md")
    Install-PrismFile "agents\opencode\scout-medic.md" (Join-Path $HOME ".config\opencode\agents\scout-medic.md")
    Install-PrismFile "agents\antigravity\skills\baton\SKILL.md" (Join-Path $HOME ".config\opencode\skills\baton\SKILL.md")
}

if ($Cursor) {
    Install-PrismFile "agents\cursor-codex\prompt-prism.mdc" (Join-Path $DestRoot ".cursor\rules\prompt-prism.mdc")
}

if ($InitDna) {
    Install-PrismFile "templates\founder_dna.example.md" (Join-Path $DestRoot ".agents\founder_dna.md") -NoOverwrite
}

Write-Host "`nPromptPrism ready! See https://github.com/kalifck/PromptPrism/blob/main/docs/PROTOCOL.md" -ForegroundColor Cyan
