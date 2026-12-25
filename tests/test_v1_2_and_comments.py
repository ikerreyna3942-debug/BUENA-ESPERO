"""Pruebas unitarias para el integrador semántico de comentarios, V1 intacta, ventana desktop y Alta de Fotos."""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

if "streamlit" not in sys.modules:
    def _stub_cache_data(*args, **kwargs):
        def _dec(fn):
            fn.clear = lambda: None
            return fn
        return _dec(args[0]) if args and callable(args[0]) else _dec

    _st = types.ModuleType("streamlit")
    _st.cache_data = _stub_cache_data
    _st.session_state = {}
    _st_comp = types.ModuleType("streamlit.components")
    _st_comp_v1 = types.ModuleType("streamlit.components.v1")
    _st_comp_v1.html = lambda *a, **k: None
    _st_comp_v1.iframe = lambda *a, **k: None
    _st.components = _st_comp
    _st_comp.v1 = _st_comp_v1
    sys.modules["streamlit"] = _st
    sys.modules["streamlit.components"] = _st_comp
    sys.modules["streamlit.components.v1"] = _st_comp_v1

from modules.ui_helpers import integrate_user_comment_into_prompt
from services.ai_prompt_service_v9 import ai_prompt_service_v9
from services.comment_integrator import integrate_comment_semantically


class TestCommentIntegratorAndActiveModules(unittest.TestCase):
    def test_comment_integrator_weaves_natively_without_meta_note_wrapper(self) -> None:
        base_res = ai_prompt_service_v9.build_prompts(
            mode="extraer",
            furniture_name="SILLA_LIMA",
            furniture_filenames=["silla_lima.jpg"],
            furniture_bytes_list=[b"IMG"],
        )
        base_prompt = base_res["items"][0]["google_ai_studio"]
        woven = integrate_comment_semantically(
            base_prompt,
            "quitar cojines decorativos y patas negras",
            allow_ai=False,
        )
        self.assertNotIn("DIRECTIVA ACTIVA DEL USUARIO", woven)
        self.assertNotIn("NOTA DEL USUARIO", woven.upper())
        self.assertIn("matte black", woven.lower())
        self.assertIn("remove the specified cushions", woven.lower())
        v9_woven = integrate_user_comment_into_prompt(
            base_prompt + "\n- MANDATORY USER NOTES: quitar cojines",
            user_comment="quitar cojines",
        )
        self.assertNotIn("DIRECTIVA ACTIVA DEL USUARIO", v9_woven)
        self.assertNotIn("MANDATORY USER NOTES", v9_woven)

    def test_v1_and_video360_have_zero_stale_v8_ui_imports(self) -> None:
        for rel in ("modules/prompt_studio_v1.py", "modules/prompt_studio_video_360.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("prompt_studio_v8", src, f"Stale import to deleted prompt_studio_v8 in {rel}")
            self.assertIn("prompt_studio_v9", src, f"{rel} should resolve shared catalog/strip helpers from prompt_studio_v9")

    def test_active_studio_modules_import_cleanly(self) -> None:
        m_v9 = importlib.import_module("modules.prompt_studio_v9")
        m_vid = importlib.import_module("modules.prompt_studio_video_360")
        m_v1 = importlib.import_module("modules.prompt_studio_v1")
        m_alta = importlib.import_module("modules.alta_fotos_hub")
        m_odoo = importlib.import_module("modules.odoo_catalog")

        self.assertTrue(callable(m_v9.render_prompt_studio_v9))
        self.assertTrue(callable(m_vid.render_prompt_studio_video_360))
        self.assertTrue(callable(m_v1.render_prompt_studio))
        self.assertTrue(callable(m_alta.render_alta_fotos_hub))
        self.assertTrue(callable(m_odoo.render_odoo_catalog))

    def test_desktop_window_allows_compact_resizing(self) -> None:
        main_js = (REPO_ROOT / "desktop/main.js").read_text(encoding="utf-8")
        m_w = re.search(r"minWidth\s*:\s*(\d+)", main_js)
        m_h = re.search(r"minHeight\s*:\s*(\d+)", main_js)
        self.assertIsNotNone(m_w)
        self.assertIsNotNone(m_h)
        self.assertLessEqual(int(m_w.group(1)), 420, "La ventana debe poder hacerse chica en ancho")
        self.assertLessEqual(int(m_h.group(1)), 480, "La ventana debe poder hacerse chica en alto")

    def test_comment_integrator_uses_real_gemini_runtime_and_rerun_helper_is_idempotent(self) -> None:
        import services.gemini_runtime as gr
        from modules.ui_helpers import apply_integrated_prompt_fields

        ci_src = (REPO_ROOT / "services" / "comment_integrator.py").read_text(encoding="utf-8")
        self.assertIn("build_genai_client", ci_src)
        self.assertIn("call_gemini_fast", ci_src)
        self.assertTrue(hasattr(gr, "build_genai_client"))
        self.assertTrue(hasattr(gr, "call_gemini_fast"))
        self.assertNotIn("create_genai_client", ci_src)
        self.assertNotIn("generate_content_with_resilience", ci_src)

        item = {
            "google_ai_studio": "GENERATE: Clean photo of chair.\n\nNegative Prompt: shadows",
            "chatgpt_dalle3": "GENERATE: Clean photo of chair.\n\nNegative Prompt: shadows",
        }
        for _ in range(3):
            apply_integrated_prompt_fields(
                item,
                ("google_ai_studio", "chatgpt_dalle3"),
                user_comment="patas negras",
                reference_names=["ref1.png"],
            )
        txt = item["google_ai_studio"]
        self.assertEqual(txt.lower().count("matte black"), 1)
        self.assertEqual(txt.count("SOLO EJEMPLOS VISUALES"), 1)

        apply_integrated_prompt_fields(
            item,
            ("google_ai_studio", "chatgpt_dalle3"),
            user_comment="",
            reference_names=[],
        )
        self.assertEqual(item["google_ai_studio"], "GENERATE: Clean photo of chair.\n\nNegative Prompt: shadows")

    def test_alta_fotos_camera_pull_bridge_drag_guard_release_and_sku_clear(self) -> None:
        import streamlit as st_mod
        from modules.ui_helpers import (
            fetch_alta_fotos_images,
            release_drag_only_uploader_guard,
            stage_photo_for_prompts,
        )

        ui_src = (REPO_ROOT / "modules" / "ui_helpers.py").read_text(encoding="utf-8")
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("__buenaDragOnlyActive", ui_src)
        self.assertIn("release_drag_only_uploader_guard", main_src)
        self.assertTrue(callable(release_drag_only_uploader_guard))

        alta_src = (REPO_ROOT / "modules" / "alta_fotos_hub.py").read_text(encoding="utf-8")
        self.assertIn("camera_input", alta_src)
        self.assertIn("alta_use_cam", alta_src)
        self.assertIn("🤖 Prompts", alta_src)
        self.assertIn("🤖 Usar en Prompts", alta_src)
        self.assertIn("alta_queue_browse", alta_src)
        self.assertIn('scope="app"', alta_src)

        m_v9 = importlib.import_module("modules.prompt_studio_v9")

        orig_ss = getattr(st_mod, "session_state", None)
        fake_ss: dict = {}
        st_mod.session_state = fake_ss
        try:
            fake_ss.update({
                "pagina_mode_active": True,
                "web_mode_active": True,
                "video360_active": True,
                "sidebar_version": "V1",
            })
            stage_photo_for_prompts(
                name="SILLA_CAMARA",
                filename="SILLA_CAMARA.jpg",
                raw_bytes=b"\xff\xd8\xff\xe0FAKEJPG",
                kind="mueble",
                source="Alta de Fotos",
            )
            self.assertEqual(fake_ss.get("_pending_active_app"), "🤖 Prompts + IA")
            self.assertEqual(fake_ss.get("v7_last_photo_stem"), "SILLA_CAMARA")
            self.assertEqual(fake_ss.get("v9_last_photo_stem"), "SILLA_CAMARA")
            self.assertNotIn("v8_last_photo_stem", fake_ss)
            self.assertFalse(fake_ss.get("pagina_mode_active"))
            self.assertFalse(fake_ss.get("web_mode_active"))
            self.assertFalse(fake_ss.get("video360_active"))
            self.assertEqual(fake_ss.get("sidebar_version"), "🍌 V9 · NB3")
            staged = fake_ss.get("_pending_prompt_photo")
            self.assertIsInstance(staged, dict)
            self.assertEqual(m_v9._load_catalog_item_bytes(staged), b"\xff\xd8\xff\xe0FAKEJPG")
        finally:
            if orig_ss is not None:
                st_mod.session_state = orig_ss

        from services.sheets_service import sheets_service

        with mock.patch.object(sheets_service, "resolve_active_staging_folder_id", return_value="STG_1"), mock.patch.object(
            sheets_service,
            "list_shared_staging_files",
            return_value=[
                {"id": "img1", "name": "SOFA_SUBIDO.png", "kind": "image", "thumbnailLink": "https://t/1"},
                {"id": "doc1", "name": "ficha.pdf", "kind": "document"},
            ],
        ):
            imgs = fetch_alta_fotos_images()
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0]["id"], "img1")
        self.assertEqual(imgs[0]["name"], "SOFA_SUBIDO")
        self.assertEqual(imgs[0]["source"], "Alta de Fotos")


if __name__ == "__main__":
    unittest.main()
