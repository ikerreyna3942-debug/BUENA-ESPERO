"""Unit tests for standalone desktop packaging (M3) and resilient photo rendering."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

if "streamlit" not in sys.modules:
    try:
        import streamlit  # noqa: F401
    except ImportError:
        _st = types.ModuleType("streamlit")
        _st_comp = types.ModuleType("streamlit.components")
        _st_v1 = types.ModuleType("streamlit.components.v1")
        _st_v1.html = lambda *a, **kw: None
        _st.components = _st_comp
        _st_comp.v1 = _st_v1
        sys.modules["streamlit"] = _st
        sys.modules["streamlit.components"] = _st_comp
        sys.modules["streamlit.components.v1"] = _st_v1

import run_desktop_backend
from modules.ui_helpers import build_resilient_photo_img_html
from services.sheets_service import sheets_service


class TestDesktopPackagingAndPhotos(unittest.TestCase):
    def test_desktop_files_exist_and_configure_win_and_mac(self) -> None:
        for rel in (
            "run_desktop_backend.py",
            "packaging/estudio_ia_backend.spec",
            "desktop/package.json",
            "desktop/main.js",
            "desktop/preload.js",
            "desktop/splash.html",
            "iniciar_programa.bat",
            "compilar_windows.bat",
            "iniciar_programa.sh",
            ".github/workflows/build-desktop.yml",
        ):
            self.assertTrue((REPO_ROOT / rel).is_file(), f"Missing {rel}")

        pkg = json.loads((REPO_ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg.get("main"), "main.js")
        win_txt = json.dumps(pkg.get("build", {}).get("win", {})).lower()
        mac_txt = json.dumps(pkg.get("build", {}).get("mac", {})).lower()
        self.assertIn("nsis", win_txt)
        self.assertIn("dmg", mac_txt)

    def test_bash_launcher_syntax(self) -> None:
        res = subprocess.run(
            ["/bin/bash", "-n", str(REPO_ROOT / "iniciar_programa.sh")],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_load_desktop_env_respects_os_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "userdata"
            repo_dir = Path(tmp) / "repo"
            data_dir.mkdir()
            repo_dir.mkdir()
            (data_dir / ".env").write_text("M3_TEST_KEY=from_userdata\nM3_PRESET=override_attempt\n", encoding="utf-8")
            (repo_dir / ".env").write_text("M3_TEST_KEY=from_repo\nM3_REPO_ONLY=yes\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"M3_PRESET": "from_os"}, clear=False):
                os.environ.pop("M3_TEST_KEY", None)
                os.environ.pop("M3_REPO_ONLY", None)
                run_desktop_backend.load_desktop_env(data_dir, repo_dir)
                self.assertEqual(os.environ.get("M3_PRESET"), "from_os")
                self.assertEqual(os.environ.get("M3_TEST_KEY"), "from_userdata")
                self.assertEqual(os.environ.get("M3_REPO_ONLY"), "yes")

    def test_extract_drive_file_id_from_url_formats(self) -> None:
        fid = "1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX"
        self.assertEqual(
            sheets_service.extract_drive_file_id_from_url(f"https://drive.google.com/file/d/{fid}/view"),
            fid,
        )
        self.assertEqual(
            sheets_service.extract_drive_file_id_from_url(f"https://lh3.googleusercontent.com/d/{fid}=w800"),
            fid,
        )
        self.assertEqual(
            sheets_service.extract_drive_file_id_from_url(f"https://drive.google.com/uc?export=view&id={fid}"),
            fid,
        )
        self.assertEqual(sheets_service.extract_drive_file_id_from_url(fid), fid)

    def test_build_resilient_photo_img_html_always_renders_for_drive_or_data_uri(self) -> None:
        html_uri = build_resilient_photo_img_html(data_uri="data:image/jpeg;base64,AAAA", alt="Sofa")
        self.assertIn("data:image/jpeg;base64,AAAA", html_uri)
        html_drive = build_resilient_photo_img_html(drive_id="1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX", alt="Silla")
        self.assertIn("lh3.googleusercontent.com/d/1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX", html_drive)
        self.assertIn('referrerpolicy="no-referrer"', html_drive)
        self.assertIn("drive.google.com/thumbnail?id=", html_drive)
        self.assertIn("drive.google.com/uc?export=view&id=", html_drive)

    def test_apple_ios_pwa_and_touch_ergonomics(self) -> None:
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("apple-mobile-web-app-capable", main_src)
        self.assertIn("apple-mobile-web-app-status-bar-style", main_src)
        self.assertIn("--buena-kb-inset", main_src)
        self.assertIn("visualViewport", main_src)
        self.assertIn("100dvh", main_src)
        self.assertIn("safe-area-inset-top", main_src)
        self.assertIn("max(16px, 1rem)", main_src)
        self.assertIn("touch-action: manipulation", main_src)
        self.assertIn("user-select: text", main_src)

        ui_src = (REPO_ROOT / "modules" / "ui_helpers.py").read_text(encoding="utf-8")
        self.assertIn("(hover: hover) and (pointer: fine)", ui_src)
        self.assertIn("(pointer: coarse)", ui_src)
        self.assertIn("setSelectionRange", ui_src)

        mobile_html = (REPO_ROOT / "android-app" / "www" / "index.html").read_text(encoding="utf-8")
        self.assertIn("100dvh", mobile_html)
        self.assertIn("apple-mobile-web-app-capable", mobile_html)
        self.assertIn("safe-area-inset-top", mobile_html)

    def test_desktop_upload_flags_config_and_drag_drop_guard(self) -> None:
        args = run_desktop_backend._build_streamlit_args(REPO_ROOT / "main.py", "127.0.0.1", 8501)
        joined = " ".join(args)
        self.assertIn("--server.enableCORS false", joined)
        self.assertIn("--server.enableXsrfProtection false", joined)
        self.assertIn("--server.enableWebsocketCompression false", joined)
        self.assertIn("--server.maxUploadSize 200", joined)
        self.assertIn("--server.maxMessageSize 200", joined)

        spec_src = (REPO_ROOT / "packaging" / "estudio_ia_backend.spec").read_text(encoding="utf-8")
        self.assertIn('".streamlit"', spec_src)

        electron_main = (REPO_ROOT / "desktop" / "main.js").read_text(encoding="utf-8")
        self.assertIn("will-navigate", electron_main)

        nsh = (REPO_ROOT / "desktop" / "installer.nsh").read_text(encoding="utf-8")
        self.assertIn("Estudio IA Prompts Odoo.exe", nsh)
        self.assertIn("estudio_ia_backend.exe", nsh)

    def test_desktop_auto_updater_contract(self) -> None:
        pkg = json.loads((REPO_ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))
        self.assertIn("electron-updater", pkg.get("dependencies", {}))
        publish = pkg.get("build", {}).get("publish", [])
        self.assertTrue(publish and publish[0].get("provider") == "generic")
        self.assertIn("estudio-ia-windows-latest", publish[0].get("url", ""))
        self.assertEqual(
            pkg.get("build", {}).get("nsis", {}).get("artifactName"),
            "Estudio-IA-Prompts-Odoo-Setup.${ext}",
        )

        main_js = (REPO_ROOT / "desktop" / "main.js").read_text(encoding="utf-8")
        self.assertIn("require('electron-updater')", main_js)
        self.assertIn("autoUpdater.autoDownload = true", main_js)
        self.assertIn("autoUpdater.autoInstallOnAppQuit = true", main_js)
        self.assertIn("PORTABLE_EXECUTABLE_DIR", main_js)
        self.assertIn("stopBackend();", main_js)
        self.assertIn("autoUpdater.quitAndInstall", main_js)
        self.assertIn("defaultId: 0", main_js)
        self.assertIn("cancelId: 0", main_js)
        self.assertIn("UPDATE_CHECK_INTERVAL_MS_FAST", main_js)

        wf = (REPO_ROOT / ".github" / "workflows" / "build-desktop.yml").read_text(encoding="utf-8")
        self.assertIn('npm version "1.4.${{ github.run_number }}"', wf)
        self.assertIn("desktop/dist/latest.yml", wf)
        self.assertIn("Estudio-IA-Prompts-Odoo-Setup.exe.blockmap", wf)


if __name__ == "__main__":
    unittest.main()

