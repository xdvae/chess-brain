# Server mode: closes everything that is not needed, keeps the laptop awake, and runs the chess brain.
# When the brain is stopped (Ctrl+C), the laptop goes back to normal by itself.
param([switch]$Auto, [switch]$Restore, [switch]$KeepDesktop, [switch]$CloseClaude, [switch]$DryRun)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$run = Join-Path $here "run"
$planFile = Join-Path $run "old_power_plan.txt"
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "chess-brain-server.cmd"
$guid = "[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
New-Item -ItemType Directory -Force $run | Out-Null

# Never touched, even if they have a window
$keep = "powershell", "pwsh", "cmd", "conhost", "OpenConsole", "WindowsTerminal", "python", "py", "explorer",
        "TextInputHost", "ApplicationFrameHost", "SystemSettings", "ShellExperienceHost", "StartMenuExperienceHost",
        "SearchHost", "LockApp", "NitroSense", "tailscale-ipn", "tailscaled"
if (-not $CloseClaude) { $keep += "claude" }
# These like to stay alive in the background after their window is closed. Safe to end.
$leftovers = "chrome", "msedge", "brave", "Discord", "Spotify", "steam", "steamwebhelper", "WhatsApp", "WhatsApp.Root",
             "Voicemod", "HYP", "EpicGamesLauncher", "Teams", "ms-teams", "OneDrive", "RobloxPlayerBeta"

function Say($text) { Write-Host $text }

function Close-Apps {
    $open = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -and $keep -notcontains $_.ProcessName }
    if ($open) {
        Say "`nThese will be closed:"
        $open | ForEach-Object { Say ("  " + $_.ProcessName + "  -  " + $_.MainWindowTitle) }
    }
    if (-not $Auto) {
        Say "`nSAVE YOUR WORK FIRST."
        Read-Host "Press Enter to go on, or close this window to cancel" | Out-Null
    }
    if ($DryRun) { return }
    $open | ForEach-Object { try { $_.CloseMainWindow() | Out-Null } catch { } }
    Start-Sleep -Seconds 8
    # Anything that still has a window is probably asking about unsaved work, so it is left alone
    $still = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -and $keep -notcontains $_.ProcessName }
    $still | ForEach-Object { Say ("Left open, it may have unsaved work: " + $_.ProcessName) }
    $busy = @($still | ForEach-Object { $_.ProcessName })
    Get-Process | Where-Object { $leftovers -contains $_.ProcessName -and $busy -notcontains $_.ProcessName } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

function Set-ServerPower {
    # A copy of the current power plan, so your own one stays exactly as it was
    if (Test-Path $planFile) { return }
    $old = [regex]::Match((powercfg /getactivescheme | Out-String), $guid).Value
    if (-not $old) { Say "Could not read the power plan. Set sleep to Never yourself."; return }
    $new = [regex]::Match((powercfg /duplicatescheme $old | Out-String), $guid).Value
    if (-not $new) { Say "Could not copy the power plan. Set sleep to Never yourself."; return }
    Set-Content -Path $planFile -Value "$old $new" -Encoding ASCII
    powercfg /changename $new "Chess server" | Out-Null
    foreach ($kind in "/setacvalueindex", "/setdcvalueindex") {
        powercfg $kind $new SUB_SLEEP STANDBYIDLE 0          # never sleep
        powercfg $kind $new SUB_SLEEP HIBERNATEIDLE 0        # never hibernate just from waiting
        powercfg $kind $new SUB_BUTTONS LIDACTION 0          # closing the lid does nothing
        powercfg $kind $new SUB_VIDEO VIDEOIDLE 60           # screen off after a minute
    }
    powercfg /setactive $new
}

function Restore-All {
    if (Test-Path $planFile) {
        $old, $new = (Get-Content $planFile -TotalCount 1).Trim() -split " "
        powercfg /setactive $old
        powercfg /delete $new | Out-Null
        Remove-Item $planFile
    }
    Remove-Item $startup -ErrorAction SilentlyContinue
    if (-not (Get-Process explorer -ErrorAction SilentlyContinue)) { Start-Process explorer.exe }
    Say "Back to normal."
}

function Test-Running {
    try { $c = New-Object Net.Sockets.TcpClient; $c.Connect("127.0.0.1", 8000); $c.Close(); return $true } catch { return $false }
}

if ($Restore) { Restore-All; exit 0 }

Say "SERVER MODE"
if (Test-Running) {
    Say "The chess brain is already running in another window."
    Say "Press Ctrl+C there, wait until it has saved, then start this again."
    exit 1
}
Close-Apps
if ($DryRun) { Say "Dry run, nothing was changed."; exit 0 }
Set-ServerPower
# After a full restart of the laptop, carry on as soon as you have signed in to Windows
Set-Content -Path $startup -Value "@start `"Chess server`" cmd /c `"`"$here\server-mode.bat`" -Auto`"" -Encoding ASCII
if (-not $KeepDesktop) {
    Say "`nThe desktop and taskbar go away now. This window stays."
    Say "To get them back: press Ctrl+C here. Or Ctrl+Shift+Esc, Run new task, explorer"
    Start-Sleep -Seconds 4
    taskkill /f /im explorer.exe | Out-Null
}
try {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 "$here\start.py" --no-browser }
    else { python "$here\start.py" --no-browser }
}
finally { Restore-All }
