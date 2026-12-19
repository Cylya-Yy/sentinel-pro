# Sentinel Pro LAN launcher for Windows PowerShell.
# Run from any directory; this script locates the repository root automatically.
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ProjectRoot

if (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonExe = "py"
    $PythonPrefix = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonExe = "python"
    $PythonPrefix = @()
} else {
    Write-Error "Python 3 was not found. Install Python 3 and ensure 'py' or 'python' is on PATH."
    exit 1
}

$ExistingListener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($ExistingListener) {
    Write-Host "Port 8000 is already in use. Stop the existing Sentinel/Python process first, or choose another port." -ForegroundColor Yellow
    $ExistingListener | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table
    exit 1
}

$ApiToken = (& $PythonExe @PythonPrefix -c "import secrets; print(secrets.token_urlsafe(32))").Trim()
$AdminToken = (& $PythonExe @PythonPrefix -c "import secrets; print(secrets.token_urlsafe(32))").Trim()
if (-not $ApiToken -or -not $AdminToken) {
    Write-Error "Could not generate access tokens."
    exit 1
}

$env:HOST = "0.0.0.0"
$env:PORT = "8000"
$env:SENTINEL_API_TOKEN = $ApiToken
$env:SENTINEL_ADMIN_TOKEN = $AdminToken

Write-Host ""
Write-Host "Sentinel Pro is starting in LAN mode." -ForegroundColor Green
Write-Host "This computer: http://127.0.0.1:8000"
try {
    $LanIPs = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
        Where-Object {
            $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and
            $_.AddressState -eq "Preferred"
        } |
        Select-Object -ExpandProperty IPAddress -Unique)
    foreach ($IP in $LanIPs) {
        Write-Host "Other devices on the same LAN: http://$($IP):8000"
    }
} catch {
    Write-Host "Could not enumerate LAN IP addresses. Run 'ipconfig' to find this computer's IPv4 address." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Paste this API token into the webpage's API access-token field:" -ForegroundColor Cyan
Write-Host $ApiToken
Write-Host ""
Write-Host "Admin token (only needed to save LLM settings):" -ForegroundColor DarkCyan
Write-Host $AdminToken
Write-Host ""
Write-Host "Keep this terminal open while using Sentinel. Do not share either token." -ForegroundColor Yellow
Write-Host "If another device cannot connect, check the Windows Private-network firewall rule for TCP port 8000."
Write-Host ""

& $PythonExe @PythonPrefix "web.py" --host "0.0.0.0" --port 8000
