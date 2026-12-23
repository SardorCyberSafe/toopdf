# Toopdf CLI o'rnatuvchi — Windows (PowerShell) uchun.
# Ishlatish:  powershell -ExecutionPolicy Bypass -File install.ps1
$ErrorActionPreference = "Stop"

Write-Host "==> Toopdf CLI o'rnatilmoqda..." -ForegroundColor Cyan

# 1) Python topish (3.10+)
$py = $null
foreach ($c in @("python", "py", "python3")) {
    $found = Get-Command $c -ErrorAction SilentlyContinue
    if ($found) {
        $ver = & $found.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($ver) {
            $major, $minor = $ver.Split(".") | ForEach-Object { [int]$_ }
            if ($major -gt 3 -or ($major -eq 3 -and $minor -ge 10)) { $py = $found.Source; break }
        }
    }
}
if (-not $py) {
    Write-Error "Python 3.10+ topilmadi. https://www.python.org/downloads/ dan o'rnating ('Add to PATH' belgilang)."
    exit 1
}

# 2) Virtualenv ichiga o'rnatish
$venvDir = Join-Path $env:USERPROFILE ".toopdf\venv"
New-Item -ItemType Directory -Force -Path (Split-Path $venvDir) | Out-Null
Write-Host "==> Virtual muhit: $venvDir" -ForegroundColor Cyan
& $py -m venv $venvDir

$pipExe = Join-Path $venvDir "Scripts\pip.exe"
& $pipExe install --upgrade pip --quiet
if (Test-Path (Join-Path $PSScriptRoot "src")) {
    & $pipExe install -e $PSScriptRoot --quiet
} else {
    & $pipExe install toopdf --quiet
}

# 3) PATH'ga qo'shish
$binDir = Join-Path $env:USERPROFILE ".toopdf\bin"
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
Copy-Item (Join-Path $venvDir "Scripts\toopdf.exe") $binDir -Force

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*$binDir*") {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$binDir", "User")
    Write-Host "==> PATH yangilandi. Terminalni qayta oching." -ForegroundColor Yellow
}

& (Join-Path $binDir "toopdf.exe") --version
Write-Host "`n✅ Tayyor! Buyruq:  toopdf --help" -ForegroundColor Green
