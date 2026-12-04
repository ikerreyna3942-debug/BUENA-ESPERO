@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Estudio IA - Prompts + Alta de Odoo (Programa Local)
echo ========================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3 no encontrado en PATH. Instala Python 3.11+ y reintenta.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual local (.venv)...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip >nul 2>nul
pip install -r requirements.txt

where npm >nul 2>nul
if not errorlevel 1 (
    if exist "desktop\package.json" (
        pushd desktop
        if not exist "node_modules" (
            echo Instalando shell de escritorio Electron...
            call npm install
        )
        set "ESTUDIO_IA_PYTHON=%~dp0.venv\Scripts\python.exe"
        call npm start
        popd
        exit /b %ERRORLEVEL%
    )
)

echo Iniciando en navegador local...
python run_desktop_backend.py --host 127.0.0.1 --port 8501
endlocal
