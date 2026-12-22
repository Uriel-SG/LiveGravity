$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$TargetPs1 = Join-Path $ScriptDir "start.ps1"
$IconPath = Join-Path $ScriptDir "assets\livegravity.ico"

if (-not (Test-Path $IconPath)) {
    Write-Host "Icona non trovata: $IconPath" -ForegroundColor Red
    exit 1
}

$WshShell = New-Object -ComObject WScript.Shell

# Create shortcut inside project folder AND optionally on Desktop
$Shortcuts = @(
    (Join-Path $ScriptDir "LiveGravity.lnk")
)

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if ($DesktopDir -and (Test-Path $DesktopDir)) {
    $Shortcuts += (Join-Path $DesktopDir "LiveGravity.lnk")
}

foreach ($LnkPath in $Shortcuts) {
    $Shortcut = $WshShell.CreateShortcut($LnkPath)
    $Shortcut.TargetPath = "powershell.exe"
    $Shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$TargetPs1`""
    $Shortcut.WorkingDirectory = $ScriptDir
    $Shortcut.IconLocation = "$IconPath,0"
    $Shortcut.Description = "LiveGravity - Gemini Live + Antigravity Desktop Bridge"
    $Shortcut.Save()
    Write-Host "Collegamento creato: $LnkPath"
}
