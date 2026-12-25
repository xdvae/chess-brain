# Lets your phone open the chess page from anywhere, through your own private Tailscale network.
# Nothing is put on the public internet. Run this once.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "Asking Windows for permission..."
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -NoExit -File `"$($MyInvocation.MyCommand.Path)`""
    exit 0
}
$exe = "$env:ProgramFiles\Tailscale\tailscale.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Installing Tailscale..."
    winget install --id Tailscale.Tailscale -e --accept-source-agreements --accept-package-agreements
}
if (-not (Test-Path $exe)) {
    Write-Host "Tailscale did not install. Get it from https://tailscale.com/download and run this again."
    exit 1
}
Write-Host "`nA browser page may open. Sign in there, and use the same account on your phone.`n"
# unattended: stays connected when the desktop is closed or nobody is signed in to Windows
& $exe up
if ($LASTEXITCODE -ne 0) { Write-Host "Could not connect Tailscale. Try running this again."; exit 1 }
& $exe set --unattended=true
if ($LASTEXITCODE -ne 0) { Write-Host "Right-click the Tailscale icon, Preferences, and tick Run unattended." }
Write-Host "`nIf a link shows up below, open it and allow Serve.`n"
& $exe serve --bg 8000
& $exe serve status
Write-Host "`nOn your phone: install the Tailscale app, sign in with the same account, then open the https address above."
