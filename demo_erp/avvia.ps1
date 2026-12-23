param(
    [ValidateSet("web", "desktop", "prove", "controlla", "azzera")] [string]$Comando = "prove",
    [string]$Numero = ""
)
$Radice = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Radice ".venv\Scripts\python.exe"
Push-Location $Radice
try {
    if ($Comando -eq "web") { Start-Process "http://127.0.0.1:8790" }
    if ($Numero) { & $Python -m demo_erp $Comando $Numero } else { & $Python -m demo_erp $Comando }
}
finally { Pop-Location }
