# lean-setup.ps1
Write-Host "Initializing BoringStuff with uv..." -ForegroundColor Cyan

$ErrorActionPreference = "Stop"
$repoPath = $PSScriptRoot
$configDest = Join-Path $HOME ".boring-stuff"

# 1. Sync Dependencies
Write-Host "Installing dependencies..." -ForegroundColor Yellow
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is not installed. Install it (winget install astral-sh.uv), open a new terminal and run this again." -ForegroundColor Red
    exit 1
}
Push-Location -LiteralPath $repoPath
try {
    # uv reports its progress on stderr. With redirected output, Windows
    # PowerShell 5.1 makes an error of each line, and "Stop" would end here.
    $ErrorActionPreference = "Continue"
    uv sync
    if ($LASTEXITCODE -ne 0) {
        Write-Host "uv sync failed (exit code $LASTEXITCODE). Setup stopped." -ForegroundColor Red
        exit $LASTEXITCODE
    }
    # uv sync has just removed the addons (boring-addon) from .venv: put them
    # back. One that fails is no reason to stop the setup.
    if (Get-ChildItem -LiteralPath (Join-Path $repoPath "addons") -Directory -ErrorAction SilentlyContinue) {
        Write-Host "Installing addons..." -ForegroundColor Yellow
        uv run --no-sync boring-addon sync
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Not every addon could be installed (see above) - going on without it." -ForegroundColor Yellow
            $global:LASTEXITCODE = 0
        }
    }
}
finally {
    $ErrorActionPreference = "Stop"
    Pop-Location
}

# `uv sync` also installs this project's own commands into .venv\Scripts
# ([tool.uv] package = true in pyproject.toml) - no separate install step.

# 2. Initialize Config Folder (The only manual part left)
Write-Host "Creating configuration in $configDest..." -ForegroundColor Yellow
if (-not (Test-Path -LiteralPath $configDest)) {
    New-Item -ItemType Directory -Path $configDest -Force | Out-Null
}

$configFile = Join-Path $repoPath "BoringStuff.yml"
$configDestFile = Join-Path $configDest "BoringStuff.yml"
if ((Test-Path -LiteralPath $configFile) -and (-not (Test-Path -LiteralPath $configDestFile))) {
    Copy-Item -LiteralPath $configFile -Destination $configDestFile
    Write-Host "Configuration ready!"
}

# 3. Add 'boring' shortcut to activate this venv (PowerShell profile only -
# a .bat file can't do this, since activation has to happen in your current
# shell process rather than a child one)
Write-Host "Adding 'boring' activation shortcut to your PowerShell profile..." -ForegroundColor Yellow
$profileDir = Split-Path $PROFILE
if (-not (Test-Path -LiteralPath $profileDir)) {
    New-Item -ItemType Directory -Path $profileDir -Force | Out-Null
}

# Keep the profile's BOM and encoding. Refuse to rewrite undecodable text.
# A new or empty profile gets a BOM: without it, Windows PowerShell 5.1
# misreads a path with letters like ľ.
$profileContent = ""
$profileReadable = $true
$encoding = [Text.Encoding]::UTF8
if ((Test-Path -LiteralPath $PROFILE) -and (Get-Item -LiteralPath $PROFILE -Force).Length -gt 0) {
    $reader = [IO.StreamReader]::new($PROFILE, [Text.UTF8Encoding]::new($false, $true))
    try {
        $profileContent = $reader.ReadToEnd()
        $encoding = $reader.CurrentEncoding
    }
    catch [Text.DecoderFallbackException] {
        $profileReadable = $false
    }
    finally {
        $reader.Dispose()
    }
}

$marker = "# BoringStuff: activate shortcut"
$header = @(
    $marker
    'function boring {'
    '    param([Parameter(ValueFromRemainingArguments = $true)] $IgnoredArgs)'
)
$activateScript = Join-Path $repoPath ".venv\Scripts\Activate.ps1"
$target = "'" + $activateScript.Replace("'", "''") + "'"
if (-not $profileReadable) {
    Write-Warning "$PROFILE is not saved as UTF-8, so the 'boring' shortcut was not added or checked. Save the file as UTF-8 with BOM and run setup again."
}
elseif (-not $profileContent.Contains($marker)) {
    $snippet = ($header + "    & $target" + '}') -join [Environment]::NewLine
    [IO.File]::AppendAllText($PROFILE, "`n$snippet`n", $encoding)
    Write-Host "Added 'boring' command - run it (or 'boring 1', same thing) to activate this venv in any new terminal."
}
else {
    # Replace only the path in a generated function (older versions used double quotes).
    $prefix = ($header | ForEach-Object { [regex]::Escape($_) }) -join '\r?\n'
    $quotedPath = @'
"[^"\r\n]+"|'(?:[^'\r\n]|'')+'
'@
    $pattern = '(?m)^' + $prefix + '\r?\n    & (?<path>' + $quotedPath + ')\r?\n\}\r?$'
    $old = [regex]::Match($profileContent, $pattern).Groups['path']
    if ($old.Value -cnotmatch '[\\/]\.venv[\\/]Scripts[\\/]Activate\.ps1["'']$') {
        Write-Warning "The 'boring' shortcut looks customized. Check its path in $PROFILE."
    }
    elseif ($old.Value -cne $target) {
        $updated = $profileContent.Remove($old.Index, $old.Length).Insert($old.Index, $target)
        [IO.File]::WriteAllText($PROFILE, $updated, $encoding)
        Write-Host "Updated 'boring' to activate this venv in new terminals."
    }
}

Write-Host "`nSetup complete! Run your scripts using 'uv run <script_name>', or run 'boring' to activate the venv directly." -ForegroundColor Green
