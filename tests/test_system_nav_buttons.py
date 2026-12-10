"""Cross-platform tests for phone/device system navigation buttons (Web, PWA, Android APK, Desktop Electron)."""

from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestSystemNavigationButtons(unittest.TestCase):
    def test_web_and_pwa_back_navigation_in_main_py(self) -> None:
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("__buenaHandleNativeBack", main_src)
        self.assertIn("__buenaSetSafeAreaInsets", main_src)
        self.assertIn("Presiona Atrás otra vez para salir", main_src)
        self.assertIn('addEventListener("popstate"', main_src)
        self.assertIn("BrowserBack", main_src)
        self.assertIn("--buena-safe-bottom", main_src)

    def test_electron_desktop_back_navigation(self) -> None:
        electron_src = (REPO_ROOT / "desktop" / "main.js").read_text(encoding="utf-8")
        self.assertIn("'app-command'", electron_src)
        self.assertIn("browser-backward", electron_src)
        self.assertIn("'swipe'", electron_src)
        self.assertIn("before-input-event", electron_src)
        self.assertIn("__buenaHandleNativeBack", electron_src)

    def test_android_apk_workflow_generates_valid_back_and_insets_main_activity(self) -> None:
        wf_src = (REPO_ROOT / ".github" / "workflows" / "build-android.yml").read_text(encoding="utf-8")
        m = re.search(r"python3 -c '\n(.*?)\n          '", wf_src, re.S)
        self.assertIsNotNone(m, "Could not locate python3 -c block in build-android.yml")
        py_block = m.group(1)
        self.assertNotIn("'", py_block, "Single quotes inside python3 -c '...' break bash parsing")

        lines = [ln[10:] if ln.startswith("          ") else ln for ln in py_block.splitlines()]
        py_code = "\n".join(lines)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "android/app/src/main").mkdir(parents=True)
            java_dir = root / "android/app/src/main/java/com/anipa/estudioia/prompts"
            java_dir.mkdir(parents=True)
            (root / "android/app/src/main/AndroidManifest.xml").write_text(
                '<manifest><uses-permission android:name="android.permission.INTERNET" /></manifest>',
                encoding="utf-8",
            )
            ma = java_dir / "MainActivity.java"
            ma.write_text(
                "package com.anipa.estudioia.prompts;\nimport com.getcapacitor.BridgeActivity;\n"
                "public class MainActivity extends BridgeActivity {}\n",
                encoding="utf-8",
            )
            res = subprocess.run(["python3", "-c", py_code], cwd=tmp, capture_output=True, text=True, timeout=15)
            self.assertEqual(res.returncode, 0, res.stderr)

            generated = ma.read_text(encoding="utf-8")
            self.assertEqual(generated.count("{"), generated.count("}"))
            self.assertIn("OnBackPressedCallback", generated)
            self.assertIn("ViewCompat.setOnApplyWindowInsetsListener", generated)
            self.assertIn("WindowInsetsCompat.Type.systemBars()", generated)
            self.assertIn("setNavigationBarContrastEnforced(true)", generated)
            self.assertIn("public void onResume()", generated)
            self.assertIn("__buenaHandleNativeBack", generated)


if __name__ == "__main__":
    unittest.main()
