@echo off
rem ============================================================
rem  Radar Macro: recalcula SOLO la pestana Grids, la abre y la sube.
rem  Uso:  generar_grids.bat           (a mano: genera siempre)
rem        generar_grids.bat auto      (tarea programada: solo dias habiles
rem                                     desde las 11:35 y si falta el de hoy)
rem ============================================================
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs

if not exist ".venv\Scripts\activate.bat" (
  echo No existe .venv. Crealo con:  python -m venv .venv  y  .venv\Scripts\pip install -r requirements.txt
  exit /b 1
)
call ".venv\Scripts\activate.bat"

rem --- (tarea programada) primero traer lo que ya publico la nube, para no repetirlo ---
if /i "%~1"=="auto" call :traer_de_github

set "EXTRA=--solo grids"
if /i "%~1"=="auto" set "EXTRA=--solo grids --si-falta"

echo Recalculando los grids (tarda 1-3 minutos). Detalle en logs\grids.log
echo [%date% %time%] Generando %EXTRA% >> logs\grids.log
python main.py %EXTRA% >> logs\grids.log 2>&1
set "RC=%ERRORLEVEL%"
if "%RC%"=="3" (
  echo [%date% %time%] Nada que hacer hoy. >> logs\grids.log
  exit /b 0
)
if not "%RC%"=="0" (
  echo [%date% %time%] ERROR: main.py termino con codigo %RC%. Ver logs\grids.log >> logs\grids.log
  echo ERROR al generar los grids. Mira logs\grids.log
  exit /b %RC%
)

start "" "%~dp0docs\index.html"

rem --- Subir docs\ a GitHub (git del PATH o el que trae GitHub Desktop) ---
set "GIT=git"
where git >nul 2>&1
if errorlevel 1 (
  set "GIT="
  for /d %%D in ("%LOCALAPPDATA%\GitHubDesktop\app-*") do if exist "%%D\resources\app\git\cmd\git.exe" set "GIT=%%D\resources\app\git\cmd\git.exe"
)
if not defined GIT (
  echo [%date% %time%] No encontre git: el informe no se subio a GitHub. >> logs\grids.log
  exit /b 0
)
rem --- Solo se publica desde main, y solo docs\ ---
set "RAMA="
for /f "delims=" %%B in ('call "%GIT%" branch --show-current') do set "RAMA=%%B"
if /i not "%RAMA%"=="main" (
  echo [%date% %time%] AVISO: la carpeta esta en la rama "%RAMA%", no en main: no se publico en GitHub. >> logs\grids.log
  exit /b 0
)
"%GIT%" add docs >> logs\grids.log 2>&1
"%GIT%" diff --cached --quiet -- docs
if errorlevel 1 (
  "%GIT%" commit -q -m "Grids %date%" -- docs >> logs\grids.log 2>&1
  "%GIT%" pull -q --rebase --autostash -X theirs origin main >> logs\grids.log 2>&1
  "%GIT%" push -q origin main >> logs\grids.log 2>&1
  if errorlevel 1 (
    echo [%date% %time%] ERROR al subir a GitHub. >> logs\grids.log
  ) else (
    echo [%date% %time%] Grids subidos a GitHub. >> logs\grids.log
  )
)
exit /b 0

:traer_de_github
set "G=git"
where git >nul 2>&1
if errorlevel 1 (
  set "G="
  for /d %%D in ("%LOCALAPPDATA%\GitHubDesktop\app-*") do if exist "%%D\resources\app\git\cmd\git.exe" set "G=%%D\resources\app\git\cmd\git.exe"
)
if not defined G exit /b 0
"%G%" pull -q --rebase --autostash -X theirs origin main >nul 2>&1
exit /b 0
