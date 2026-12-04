@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Compilando Estudio IA - Prompts + Alta de Odoo (.exe)
echo ========================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3 no encontrado en PATH.
    pause
    exit /b 1
)

where npm >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Node.js / npm no encontrado en PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
)
call ".venv\Scripts\activate.bat"
pip install --upgrade pip
pip install -r requirements.txt pyinstaller

echo [1/2] Empaquetando motor Python/Streamlit con PyInstaller...
pyinstaller --clean --noconfirm packaging\estudio_ia_backend.spec
if errorlevel 1 (
    echo [ERROR] Fallo PyInstaller.
    pause
    exit /b 1
)

echo [2/2] Generando instalador NSIS y ejecutable portable con Electron Builder...
pushd desktop
call npm install
call npm run build:win
set "BUILD_RC=%ERRORLEVEL%"
popd

if not "%BUILD_RC%"=="0" (
    echo [ERROR] Fallo Electron Builder.
    pause
    exit /b %BUILD_RC%
)

echo.
echo [OK] Compilacion finalizada. Revisa la carpeta desktop\dist\
pause
endlocal
