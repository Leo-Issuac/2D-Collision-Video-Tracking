param([switch]$TrackerOnly, [switch]$MultiDisc)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ((Test-Path '.venv/tcl8.6/init.tcl') -and (Test-Path '.venv/tk8.6/tk.tcl')) {
    $env:TCL_LIBRARY = '.venv/tcl8.6'
    $env:TK_LIBRARY = '.venv/tk8.6'
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Run setup.ps1 first.' -ForegroundColor Red
    exit 1
}
$script = if ($TrackerOnly) { 'multidisc_tracker.py' } else { 'multidisc_launcher.py' }
& $python -B -X faulthandler (Join-Path $PSScriptRoot $script)
exit $LASTEXITCODE
