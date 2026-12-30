# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Estudio IA — Prompts + Alta de Odoo backend."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent

datas = [
    (str(REPO_ROOT / "main.py"), "."),
    (str(REPO_ROOT / "modules"), "modules"),
    (str(REPO_ROOT / "services"), "services"),
    (str(REPO_ROOT / "muestras_madera"), "muestras_madera"),
]

if (REPO_ROOT / ".streamlit").is_dir():
    datas.append((str(REPO_ROOT / ".streamlit"), ".streamlit"))

if (REPO_ROOT / ".env.example").is_file():
    datas.append((str(REPO_ROOT / ".env.example"), "."))

datas += collect_data_files("streamlit")
for data_pkg in ("googleapiclient", "httplib2", "certifi", "google.genai"):
    try:
        datas += collect_data_files(data_pkg)
    except Exception:
        pass

for pkg in (
    "streamlit",
    "altair",
    "pillow",
    "google-genai",
    "google-api-python-client",
    "google-auth",
    "google-auth-httplib2",
    "google-auth-oauthlib",
    "httplib2",
    "certifi",
):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

hiddenimports = [
    "streamlit",
    "streamlit.web.cli",
    "streamlit.runtime.scriptrunner.magic_funcs",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageOps",
    "numpy",
    "pillow_heif",
    "httplib2",
    "certifi",
    "requests",
    "urllib3",
    "google.genai",
    "google_auth_httplib2",
    "googleapiclient",
    "googleapiclient.discovery",
    "googleapiclient.discovery_cache",
    "googleapiclient.discovery_cache.documents",
    "googleapiclient.errors",
    "googleapiclient.http",
    "google.auth",
    "google.auth.transport.requests",
    "google.auth.transport.httplib2",
    "google.oauth2",
    "google.oauth2.service_account",
    "google.oauth2.credentials",
    "rsa",
    "pyasn1",
    "pyasn1_modules",
    "cachetools",
    "modules.odoo_catalog",
    "modules.alta_fotos_hub",
    "modules.prompt_studio_v9",
    "modules.prompt_studio_video_360",
    "modules.prompt_studio_web",
    "modules.prompt_studio_web_marca",
    "modules.prompt_studio_v1",
    "modules.ui_helpers",
    "modules.sku_banner",
    "services.sheets_service",
    "services.comment_integrator",
    "services.gemini_runtime",
    "services.swatch_fidelity",
    "services.fabric_scale_sheet_v9",
    "services.fabric_composer_v8",
    "services.ai_prompt_service_v9",
    "services.video_prompt_service",
    "services.web_prompt_service",
    "services.web_marca_prompt_service",
    "services.turntable_v9",
    "services.ai_prompt_service_v8",
    "services.ai_prompt_service_v7",
    "services.ai_prompt_service_v1",
]

for pkg in ("modules", "services", "googleapiclient", "google.auth", "google.oauth2", "httplib2"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

block_cipher = None

a = Analysis(
    [str(REPO_ROOT / "run_desktop_backend.py")],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib.tests", "pytest"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="estudio_ia_backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="estudio_ia_backend",
)
