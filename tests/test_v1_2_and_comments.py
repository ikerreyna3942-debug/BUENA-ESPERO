"""Pruebas unitarias para Estudio IA V1.2 (2048×2048) y el integrador semántico de comentarios."""

from __future__ import annotations

import io
import subprocess
import sys
import types
import unittest
from pathlib import Path

from PIL import Image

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
from services.ai_prompt_service_v1_2 import V1_2_MODES, V1_2_TARGET_PX, ai_prompt_service_v1_2
from services.comment_integrator import integrate_comment_semantically

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV1_2AndCommentIntegrator(unittest.TestCase):
    def test_extraer_mueble_mode_exists_and_is_first(self) -> None:
        self.assertIn("extraer", V1_2_MODES)
        self.assertIn("Extraer Mueble", V1_2_MODES["extraer"])
        self.assertEqual(list(V1_2_MODES.keys())[0], "extraer")

    def test_all_studio_modes_enforce_2048_white_no_shadows_no_set_light_and_no_pink(self) -> None:
        studio_modes = ("extraer", "solo_tela", "solo_madera", "tela_madera", "hd", "vistas_360")
        for mode in studio_modes:
            res = ai_prompt_service_v1_2.generate_mode_prompts(
                mode=mode,
                furniture_name="SILLA_VIENA",
                fabric_name="LINO_NATURAL" if mode in ("solo_tela", "tela_madera") else "",
                wood_name="PAROTA_BARSA" if mode in ("solo_madera", "tela_madera") else "",
                fabric_filename="LINO_NATURAL.jpg" if mode in ("solo_tela", "tela_madera") else "",
                wood_filename="PAROTA_BARSA.jpg" if mode in ("solo_madera", "tela_madera") else "",
            )
            self.assertEqual(res["target_px"], 2048)
            self.assertGreaterEqual(len(res["items"]), 1)
            for it in res["items"]:
                prompt = it["google_ai_studio"]
                self.assertIn("2048 x 2048", prompt, f"Modo {mode} sin 2048 x 2048")
                self.assertIn("#FFFFFF", prompt, f"Modo {mode} sin #FFFFFF")
                self.assertIn("shadows already cast ON the furniture", prompt, f"Modo {mode} sin limpieza de sombras sobre el mueble")
                self.assertIn("harsh set/studio lighting", prompt, f"Modo {mode} sin limpieza de luces del set")
                self.assertIn("ZERO PINK FILTER", prompt, f"Modo {mode} sin bloqueo de filtro rosa")
                self.assertIn("pink filter", prompt.lower(), f"Modo {mode} sin negativo pink filter")

    def test_entorno_keeps_interior_and_no_white_bg_but_keeps_2048_and_no_pink(self) -> None:
        res = ai_prompt_service_v1_2.generate_mode_prompts(
            mode="entorno",
            furniture_name="SOFA_MILAN",
            lugar_casa="Sala moderna luminosa",
        )
        prompt = res["items"][0]["google_ai_studio"]
        self.assertIn("2048 x 2048", prompt)
        self.assertIn("ZERO PINK FILTER", prompt)
        self.assertIn("DO NOT modify the fabric color, fabric texture, or geometry", prompt)
        self.assertNotIn("OUTPUT FORMAT & PURE WHITE #FFFFFF", prompt)

    def test_non_material_modes_explicitly_lock_fabric_color_texture_and_geometry(self) -> None:
        for mode in ("extraer", "hd", "vistas_360", "entorno", "solo_madera"):
            res = ai_prompt_service_v1_2.generate_mode_prompts(
                mode=mode,
                furniture_name="SILLON_ROMA",
                wood_name="NOGAL_YOI" if mode == "solo_madera" else "",
                wood_filename="NOGAL_YOI.jpg" if mode == "solo_madera" else "",
            )
            for it in res["items"]:
                self.assertIn(
                    "DO NOT modify the fabric color, fabric texture, or geometry",
                    it["google_ai_studio"],
                    f"Modo {mode} debe bloquear explícitamente color/textura/geometría de tela",
                )

    def test_34_derecha_2048_has_all_mandatory_rules(self) -> None:
        res = ai_prompt_service_v1_2.build_34_derecha_2048_prompts(furniture_name="SOFA_CAPRI")
        self.assertEqual(res["target_px"], 2048)
        prompt = res["items"][0]["google_ai_studio"]
        self.assertIn("FACING TOWARD THE RIGHT", prompt)
        self.assertIn("2048 x 2048", prompt)
        self.assertIn("#FFFFFF", prompt)
        self.assertIn("ZERO PINK FILTER", prompt)
        self.assertIn("DO NOT modify the fabric color, fabric texture, or geometry", prompt)

    def test_format_image_2048_white_outputs_exact_2048_square(self) -> None:
        buf = io.BytesIO()
        Image.new("RGB", (600, 400), (140, 110, 90)).save(buf, format="PNG")
        out_bytes = ai_prompt_service_v1_2.format_image_2048_white(buf.getvalue(), target_px=V1_2_TARGET_PX)
        with Image.open(io.BytesIO(out_bytes)) as img:
            self.assertEqual(img.size, (2048, 2048))
            self.assertEqual(img.getpixel((0, 0))[:3], (255, 255, 255))

    def test_comment_integrator_weaves_natively_without_meta_note_wrapper(self) -> None:
        base_res = ai_prompt_service_v1_2.generate_mode_prompts(
            mode="extraer",
            furniture_name="SILLA_LIMA",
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
        # También verificar integrate_user_comment_into_prompt (usado por V6/V7/V8)
        v8_woven = integrate_user_comment_into_prompt(
            base_prompt + "\n- MANDATORY USER NOTES: quitar cojines",
            user_comment="quitar cojines",
        )
        self.assertNotIn("DIRECTIVA ACTIVA DEL USUARIO", v8_woven)
        self.assertNotIn("MANDATORY USER NOTES", v8_woven)

    def test_comment_requesting_pink_relaxes_pink_ban_on_furniture_only(self) -> None:
        res = ai_prompt_service_v1_2.generate_mode_prompts(
            mode="extraer",
            furniture_name="SILLA_VIENA",
            notas_usuario="hacer la tela en tono rosa palo suave",
        )
        prompt = res["items"][0]["google_ai_studio"]
        self.assertNotIn("pink filter", prompt.lower())
        self.assertIn("#FFFFFF", prompt)

    def test_v1_files_remain_100_percent_untouched(self) -> None:
        proc = subprocess.run(
            ["git", "diff", "--name-only", "modules/prompt_studio_v1.py", "services/ai_prompt_service_v1.py"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "", "V1 no debe modificarse")

    def test_all_studio_modules_import_cleanly_with_v8_ui_parity(self) -> None:
        import importlib

        m_v8 = importlib.import_module("modules.prompt_studio_v8")
        m_v12 = importlib.import_module("modules.prompt_studio_v1_2")
        m_v7 = importlib.import_module("modules.prompt_studio_v7")
        m_v6 = importlib.import_module("modules.prompt_studio_unified")
        m_v1 = importlib.import_module("modules.prompt_studio_v1")

        self.assertTrue(callable(m_v8.render_prompt_studio_v8))
        self.assertTrue(callable(m_v12.render_prompt_studio_v1_2))
        self.assertTrue(callable(m_v7.render_prompt_studio_v7))
        self.assertTrue(callable(m_v6.render_prompt_studio_unified))
        self.assertTrue(callable(m_v1.render_prompt_studio))

        # V1.2, V7, V6 comparten la tira limpia V8 de 76x76 px y los helpers reales de V8
        v12_src = (REPO_ROOT / "modules/prompt_studio_v1_2.py").read_text(encoding="utf-8")
        v6_src = (REPO_ROOT / "modules/prompt_studio_unified.py").read_text(encoding="utf-8")
        v7_src = (REPO_ROOT / "modules/prompt_studio_v7.py").read_text(encoding="utf-8")
        for label, src in (("V1.2", v12_src), ("V6", v6_src), ("V7", v7_src)):
            self.assertIn("render_v8_photos_strip_76", src, f"{label} debe usar tira limpia V8 76x76")
            self.assertNotIn("_load_item_bytes_v8", src, f"{label} no debe referenciar símbolo inexistente")
            self.assertNotIn("render_prompt_copy_card", src, f"{label} no debe referenciar símbolo inexistente")
            self.assertNotIn("invalidate_drive_folder_cache", src, f"{label} debe usar _invalidate_drive_catalog_caches")

    def test_desktop_window_allows_compact_resizing(self) -> None:
        import re

        main_js = (REPO_ROOT / "desktop/main.js").read_text(encoding="utf-8")
        m_w = re.search(r"minWidth\s*:\s*(\d+)", main_js)
        m_h = re.search(r"minHeight\s*:\s*(\d+)", main_js)
        self.assertIsNotNone(m_w)
        self.assertIsNotNone(m_h)
        self.assertLessEqual(int(m_w.group(1)), 420, "La ventana debe poder hacerse chica en ancho")
        self.assertLessEqual(int(m_h.group(1)), 480, "La ventana debe poder hacerse chica en alto")

    def test_v12_and_v6_popover_callbacks_reset_before_widget_instantiation(self) -> None:
        import importlib
        import streamlit as st_mod

        m_v12 = importlib.import_module("modules.prompt_studio_v1_2")
        m_v6 = importlib.import_module("modules.prompt_studio_unified")

        st_mod.session_state.clear()
        st_mod.session_state["v8_render_tick"] = 0
        st_mod.session_state["v12_pop_cat_0"] = "🔄 Actualizar Drive"
        m_v12._on_pop_cat_change_v12(0)
        self.assertEqual(st_mod.session_state["v12_pop_cat_0"], "🛋️ Muebles")
        self.assertEqual(st_mod.session_state["v8_render_tick"], 1)

        st_mod.session_state["v12_pop_pick_0"] = "SILLA_VIENA"
        m_v12._on_pop_pick_change_v12(0, "mueble")
        self.assertEqual(st_mod.session_state["v12_apply_pick_mueble_0"], "SILLA_VIENA")
        self.assertEqual(st_mod.session_state["v12_pop_pick_0"], m_v12._V12_POP_PICK_PLACEHOLDER)

        st_mod.session_state["uni_pop_cat_0"] = "🔄 Actualizar Drive"
        m_v6._on_pop_cat_change_v6(0)
        self.assertEqual(st_mod.session_state["uni_pop_cat_0"], "🛋️ Muebles")
        self.assertEqual(st_mod.session_state["v8_render_tick"], 2)

        st_mod.session_state["uni_pop_pick_0"] = "LINO_ARENA"
        m_v6._on_pop_pick_change_v6(0, "fabric")
        self.assertEqual(st_mod.session_state["uni_apply_pick_fabric_0"], "LINO_ARENA")
        self.assertEqual(st_mod.session_state["uni_pop_pick_0"], m_v6._V6_POP_PICK_PLACEHOLDER)

        v12_src = (REPO_ROOT / "modules/prompt_studio_v1_2.py").read_text(encoding="utf-8")
        v6_src = (REPO_ROOT / "modules/prompt_studio_unified.py").read_text(encoding="utf-8")
        self.assertIn("on_change=_on_pop_cat_change_v12", v12_src)
        self.assertIn("on_change=_on_pop_pick_change_v12", v12_src)
        self.assertIn("on_change=_on_pop_cat_change_v6", v6_src)
        self.assertIn("on_change=_on_pop_pick_change_v6", v6_src)


if __name__ == "__main__":
    unittest.main()
