# ============================================================
#  Radar Macro - instalador para otra PC (Windows 10/11)
#  Uso:   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
#         ... -ConTareas      tambien crea las tareas de las 7:00 y 11:35
#         ... -Carpeta D:\radar   (por defecto C:\Users\TU_USUARIO\noticias)
#  Se puede volver a correr: no repite lo que ya esta hecho.
# ============================================================
param([string]$Carpeta = "$env:USERPROFILE\noticias", [switch]$ConTareas)
$ErrorActionPreference = "Stop"
$Repo = "https://github.com/alexnayther/radar-macro.git"

function Show-Paso($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Update-Path {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") +
    ";$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:USERPROFILE\.local\bin"
}
function Install-Paquete($id) {
  winget install --id $id --exact --source winget --silent --accept-package-agreements --accept-source-agreements
  Update-Path
}
function Assert-Ok($msg) { if ($LASTEXITCODE -ne 0) { throw "$msg (codigo $LASTEXITCODE)" } }

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "Falta winget: instala 'Instalador de aplicacion' desde Microsoft Store." }
Update-Path

Show-Paso "1/6 Git"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Install-Paquete "Git.Git" }
git --version; Assert-Ok "Git no quedo instalado"

Show-Paso "2/6 Python 3.12"
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
if (-not (Test-Path $py)) { $py = "$env:ProgramFiles\Python312\python.exe" }
if (-not (Test-Path $py)) {
  Install-Paquete "Python.Python.3.12"
  $py = @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "$env:ProgramFiles\Python312\python.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $py) { throw "Python no quedo instalado" }
& $py --version

Show-Paso "3/6 Claude Code (se abre el navegador: entra con tu misma cuenta)"
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Install-Paquete "Anthropic.ClaudeCode" }
claude --version; Assert-Ok "Claude Code no quedo instalado"
claude auth status | Out-Null
if ($LASTEXITCODE -ne 0) { claude auth login; Assert-Ok "No se completo el inicio de sesion de Claude" }

Show-Paso "4/6 Proyecto (se abre el navegador: entra con alexnayther)"
if (-not (Test-Path "$Carpeta\.git")) {
  if ((Test-Path $Carpeta) -and (Get-ChildItem $Carpeta -Force)) { throw "$Carpeta ya existe y no esta vacia. Elegi otra con -Carpeta." }
  git clone $Repo $Carpeta; Assert-Ok "No se pudo clonar el repo"
}
Set-Location $Carpeta
if (-not (git config user.name)) { git config user.name "alexnayther" }
if (-not (git config user.email)) { git config user.email "alexnayther@users.noreply.github.com" }

Show-Paso "5/6 Entorno .venv y librerias"
if (-not (Test-Path ".venv\Scripts\python.exe")) { & $py -m venv .venv; Assert-Ok "No se pudo crear .venv" }
& .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt; Assert-Ok "Fallo la instalacion de librerias"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

Show-Paso "6/6 Prueba de Claude"
$env:PYTHONUTF8 = "1"
& .\.venv\Scripts\python.exe -c "from src.llm import preguntar; print(preguntar('Responde en una palabra.', 'Deci: listo'))"
Assert-Ok "Claude no respondio. Corre 'claude' una vez, inicia sesion y volve a ejecutar este instalador"

if ($ConTareas) {
  Show-Paso "Tareas programadas"
  $u = "$env:USERDOMAIN\$env:USERNAME"
  $dias = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
  $lista = @(
    @{ n = "Radar Macro - informe diario"; b = "generar_informe.bat"; h = "07:00"; d = "PT2M" },
    @{ n = "Radar Macro - grids"; b = "generar_grids.bat"; h = "11:35"; d = "PT4M" })
  foreach ($x in $lista) {
    $a = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$Carpeta\$($x.b)`" auto" -WorkingDirectory $Carpeta
    $t1 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $dias -At $x.h
    $t2 = New-ScheduledTaskTrigger -AtLogOn -User $u; $t2.Delay = $x.d
    $c = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
    $q = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $x.n -Action $a -Trigger $t1, $t2 -Settings $c -Principal $q -Force | Out-Null
    Write-Host "$($x.n): proxima $((Get-ScheduledTaskInfo -TaskName $x.n).NextRunTime)"
  }
}
Write-Host "`nLISTO. Proyecto en $Carpeta" -ForegroundColor Green
Write-Host "Informe completo: doble clic en generar_informe.bat  |  Solo grids: generar_grids.bat"
