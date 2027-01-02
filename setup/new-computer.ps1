# new-computer.ps1 - set up Boring Stuff on a new computer from a git clone
# (issue #110). Safe to run again: every step skips or refreshes what is
# already there.
#
#   .\setup\new-computer.ps1 -DryRun                   show what it would do
#   .\setup\new-computer.ps1                           programs, setup.ps1, taskbar, Explorer menu
#   .\setup\new-computer.ps1 -RestoreFrom OLD-PC       ... and the settings of OLD-PC (config-backup)
#   .\setup\new-computer.ps1 -Integrations taskbar,explorer-menu,hotkeys,vocab,leadsAT,leadsSK,leadsESA,batch
#   .\setup\new-computer.ps1 -SkipPrograms             without winget
#   .\setup\new-computer.ps1 -Addons https://github.com/me/my-scripts.git    ... and addons (boring-addon)
#
# Windows blocks scripts until you allow them, so on a new computer start it
# with the policy lifted for this one run (nothing is changed for good):
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\new-computer.ps1 -DryRun
#
# Steps, in order:
#   1. winget import setup\winget-packages.json - the programs the commands
#      use. Installed ones are left alone (--no-upgrade). winget asks you
#      to accept the package agreements.
#   2. setup.ps1 - uv sync, ~\.boring-stuff, the 'boring' profile function.
#   3. boring-addon add <address> for each of -Addons. It asks before
#      installing one. -Integrations can then name their targets too.
#   4. config-backup --restore --from <computer>, with -RestoreFrom. It
#      asks for cloud.folder if not set, and before overwriting a file.
#   5. The Windows integration: boring-setup <target> for each of
#      -Integrations ("batch" is batch-schedule). Restored settings come
#      first, so hotkeys, vocab and the leads commands use them.

[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$SkipPrograms,
    [string]$RestoreFrom = "",
    [string[]]$Integrations = @("taskbar", "explorer-menu"),
    [string[]]$Addons = @()
)

# A comma list arrives as one string through powershell -File: split it here.
$known = @("taskbar", "explorer-menu", "hotkeys", "vocab", "leadsAT", "leadsSK", "leadsESA", "batch")
$Integrations = @($Integrations | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$unknown = @($Integrations | Where-Object { $known -notcontains $_ })
$Addons = @($Addons | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
# An addon can bring targets of its own: boring-setup checks those names.
$hasAddons = $Addons.Count -gt 0 -or (Get-ChildItem -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) "addons") -Directory -ErrorAction SilentlyContinue)
if ($unknown.Count -gt 0 -and -not $hasAddons) {
    Write-Host "Unknown -Integrations: $($unknown -join ', '). Use any of: $($known -join ', ')." -ForegroundColor Red
    exit 2
}

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$packages = Join-Path $PSScriptRoot "winget-packages.json"
$failed = @()

function Invoke-Step {
    param([string]$Title, [string]$Shown, [scriptblock]$Action, [switch]$Optional)
    Write-Host "`n== $Title" -ForegroundColor Cyan
    Write-Host "   $Shown"
    if ($DryRun) {
        return
    }
    & $Action
    if ($LASTEXITCODE -ne 0) {
        if (-not $Optional) {
            Write-Host "Stopped: '$Shown' failed (exit code $LASTEXITCODE). Fix it and run this script again." -ForegroundColor Red
            exit 1
        }
        Write-Host "   Failed (exit code $LASTEXITCODE) - going on." -ForegroundColor Yellow
        $script:failed += $Title
    }
}

function Update-PathFromRegistry {
    # Programs winget just installed are on PATH only for new terminals.
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

if ($DryRun) {
    Write-Host "Dry run - nothing is installed or changed." -ForegroundColor Yellow
}
Push-Location $repo
try {
    if (-not $SkipPrograms) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host "winget not found. Install 'App Installer' from the Microsoft Store, or run with -SkipPrograms." -ForegroundColor Red
            exit 1
        }
        Invoke-Step -Optional "Programs (winget)" "winget import -i `"$packages`" --no-upgrade --ignore-unavailable" {
            winget import -i $packages --no-upgrade --ignore-unavailable
        }
        if (-not $DryRun) {
            Update-PathFromRegistry
        }
    }

    if (-not $DryRun -and -not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "uv not found. Install it (winget install astral-sh.uv), open a new terminal and run this again." -ForegroundColor Red
        exit 1
    }

    Invoke-Step "Boring Stuff (setup.ps1)" ".\setup.ps1" {
        & (Join-Path $repo "setup.ps1")
        if ($null -eq $LASTEXITCODE) { $global:LASTEXITCODE = 0 }
    }

    foreach ($addon in $Addons) {
        Invoke-Step -Optional "Addon" "uv run boring-addon add $addon" { uv run boring-addon add $addon }
    }

    if ($RestoreFrom) {
        Invoke-Step "Settings from $RestoreFrom" "uv run config-backup --restore --from $RestoreFrom" {
            uv run config-backup --restore --from $RestoreFrom
        }
    }

    foreach ($target in $Integrations) {
        if ($target -eq "batch") {
            Invoke-Step -Optional "Daily batch run" "uv run batch-schedule" { uv run batch-schedule }
        }
        else {
            Invoke-Step -Optional "Windows integration: $target" "uv run boring-setup $target" { uv run boring-setup $target }
        }
    }
}
finally {
    Pop-Location
}

if ($DryRun) {
    Write-Host "`nDry run done. Run it again without -DryRun to do it." -ForegroundColor Green
}
elseif ($failed.Count -gt 0) {
    Write-Host "`nDone, but these steps failed: $($failed -join ', '). Run this script again after fixing them." -ForegroundColor Yellow
    exit 1
}
else {
    Write-Host "`nNew computer set up. Open a new terminal so PATH and the 'boring' function are current." -ForegroundColor Green
}
