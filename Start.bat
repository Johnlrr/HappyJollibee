<# :
@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& ([ScriptBlock]::Create((Get-Content -Raw -LiteralPath '%~f0')))" %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%
#>
param([switch]$CheckOnly)

# Use an explicit interpreter; the active Conda environment may be broken.
$projectDirectory = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$candidates = [System.Collections.Generic.List[string]]::new()
if ($env:HAPPYJOLLIBEE_PYTHON) { $candidates.Add($env:HAPPYJOLLIBEE_PYTHON) }
$candidates.Add((Join-Path $projectDirectory '.venv\Scripts\python.exe'))
if ($env:ProgramFiles) {
    $candidates.Add((Join-Path $env:ProgramFiles 'Python312\python.exe'))
}
foreach ($parentDirectory in @($env:ProgramFiles, (Join-Path $env:LOCALAPPDATA 'Programs\Python'))) {
    if ($parentDirectory -and (Test-Path -LiteralPath $parentDirectory)) {
        foreach ($directory in (Get-ChildItem -LiteralPath $parentDirectory -Directory -Filter 'Python*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
            $candidates.Add((Join-Path $directory.FullName 'python.exe'))
        }
    }
}
foreach ($command in (Get-Command python.exe -All -ErrorAction SilentlyContinue)) {
    $candidates.Add($command.Source)
}

$seen = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
$working = [System.Collections.Generic.List[string]]::new()
$selectedPython = $null
$dependenciesReady = $false
foreach ($candidate in $candidates) {
    if (-not $seen.Add($candidate) -or -not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
    # -E ignores PYTHONHOME/PYTHONPATH inherited from other Python installations.
    & $candidate -E -c 'import sys, tkinter, pyexpat, ssl, ctypes; assert sys.version_info >= (3, 10)' *> $null
    if ($LASTEXITCODE -ne 0) { continue }
    $working.Add($candidate)
    & $candidate -E -c 'from playwright.sync_api import sync_playwright; import customtkinter' *> $null
    if ($LASTEXITCODE -eq 0) {
        $selectedPython = $candidate
        $dependenciesReady = $true
        break
    }
}

if (-not $selectedPython -and $working.Count -gt 0) { $selectedPython = $working[0] }
if (-not $selectedPython) {
    Write-Host 'No working Python 3.10+ with Tkinter was found.' -ForegroundColor Red
    Write-Host 'Install standard Python for Windows with Tcl/Tk, then run Start.bat again.'
    Write-Host 'You can set HAPPYJOLLIBEE_PYTHON to the full path of a working python.exe.'
    exit 1
}
Write-Host "Using Python: $selectedPython"
if ($CheckOnly) {
    if ($dependenciesReady) { Write-Host 'Python, Tkinter, pyexpat and Playwright: OK'; exit 0 }
    Write-Host 'Python is working; Playwright needs installation on the next normal launch.'
    exit 2
}

if (-not $dependenciesReady) {
    & $selectedPython -E -m pip --version *> $null
    if ($LASTEXITCODE -ne 0) {
        & $selectedPython -E -m ensurepip --upgrade
        if ($LASTEXITCODE -ne 0) { Write-Host 'Cannot prepare pip for the selected Python.'; exit 1 }
    }
    Write-Host 'Installing required packages for the selected Python...'
    & $selectedPython -E -m pip install -r (Join-Path $projectDirectory 'requirements.txt')
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Package installation failed for: $selectedPython" -ForegroundColor Red
        exit 1
    }
}
Write-Host 'Starting HappyJollibee...'
& $selectedPython -E (Join-Path $projectDirectory 'app.py')
exit $LASTEXITCODE
