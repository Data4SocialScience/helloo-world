# Windows local rehearsal only. Run from an installed worktree.
param([switch]$Check)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path "$PSScriptRoot/../../..").Path
$cluster = "E:/parvarish-local-db/db.ps1"
$python = "$repo/backend/.venv/Scripts/python.exe"
if (!(Test-Path $python)) { throw "Install the locked backend dependencies before practice." }
$ports = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
if ($ports -contains 55445 -or $ports -contains 8105 -or $ports -contains 4189) {
    throw "A practice port is in use. Close the earlier run before starting another."
}
Set-Location "$repo/web"
Write-Host "Preparing synthetic staff practice..."
npm.cmd run build -- --outDir node_modules/.staff-practice
if ($LASTEXITCODE) { throw "Web build failed." }
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $cluster start -Port 55445 -Repo $repo
if ($LASTEXITCODE) { throw "Practice database startup failed." }
$server = $null
try {
    $env:PYTHONPATH = "$repo/backend"
    $server = Start-Process -FilePath $python -WorkingDirectory "$repo/backend" -WindowStyle Hidden -PassThru -ArgumentList @('../web/browser-tests/staff/practice_api.py')
    $deadline = (Get-Date).AddSeconds(60)
    do {
        if ($server.HasExited -or (Get-Date) -gt $deadline) { throw "Practice API did not start." }
        try {
            $ready = Invoke-RestMethod -Uri "http://127.0.0.1:8105/api/admin/session" -Headers @{Authorization="Bearer practice-author"} -TimeoutSec 3
        } catch { Start-Sleep -Milliseconds 300 }
    } until ($ready.staff_id)
    Write-Host "Two practice windows. Switch with Alt+Tab. Close either browser window to finish and erase practice data."
    if ($Check) { node browser-tests/staff/real.ts --check }
    else { node browser-tests/staff/real.ts }
    if ($LASTEXITCODE) { throw "Staff rehearsal failed." }
} finally {
    if ($server -and !$server.HasExited) {
        # The virtual environment's launcher owns a separate Python child.
        taskkill.exe /PID $server.Id /T /F | Out-Null
    }
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File $cluster stop -Port 55445
}
