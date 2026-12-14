@echo off
setlocal
cd /d "%~dp0"
echo === Metronomo: generando Metronomo.exe ===
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo No encontre Python. Instalalo desde https://www.python.org/downloads/
  echo y marca la casilla "Add python.exe to PATH" durante la instalacion.
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe (
  echo [1/4] Creando entorno virtual...
  %PY% -m venv .venv || goto error
)
call .venv\Scripts\activate.bat || goto error

echo [2/4] Instalando dependencias: numpy, sounddevice, pyinstaller...
python -m pip install --upgrade pip -q
python -m pip install -q numpy sounddevice pyinstaller || goto error

echo [3/4] Corriendo pruebas de tiempo...
python pruebas\test_metronomo.py || goto error

echo [4/4] Empaquetando con PyInstaller...
pyinstaller --noconfirm --clean --onefile --windowed --name Metronomo ^
  --icon icono.ico --add-data "icono.ico;." ^
  --hidden-import sounddevice --exclude-module jnius ^
  app_metronomo.py || goto error

echo.
echo Listo: %CD%\dist\Metronomo.exe
explorer dist
pause
exit /b 0

:error
echo.
echo Algo fallo. Revisa el mensaje de arriba.
pause
exit /b 1
