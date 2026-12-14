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

    def test_34_izquierda_2048_has_all_mandatory_rules(self) -> None:
        res = ai_prompt_service_v1_2.build_34_izquierda_2048_prompts(
            furniture_name="SOFA_CAPRI",
            active_mode="hd",
            medidas_texto="210x90x80 cm",
            main_prompt_context="Restore crisp weave on pure white",
        )
        self.assertEqual(res["target_px"], 2048)
        prompt = res["items"][0]["google_ai_studio"]
        self.assertIn("FACING TOWARD THE LEFT", prompt)
        self.assertIn("MAIN PROMPT CONTEXT", prompt)
        self.assertIn("Restore crisp weave", prompt)
        self.assertIn("2048 x 2048", prompt)
        self.assertIn("#FFFFFF", prompt)
        self.assertIn("ZERO PINK FILTER", prompt)
        self.assertIn("DO NOT modify the fabric color, fabric texture, or geometry", prompt)

        res_7 = ai_prompt_service_v1_2.generate_mode_prompts(
            mode="vistas_360",
            furniture_name="SOFA_CAPRI",
            medidas_texto="210x90x80 cm",
        )
        self.assertEqual(len(res_7["items"]), 1)
        p7 = res_7["items"][0]["google_ai_studio"]
        self.assertIn("Vista 1", p7)
        self.assertIn("Vista 7", p7)
        self.assertIn("#FFFFFF", p7)
        self.assertIn("DO NOT modify the fabric color, fabric texture, or geometry", p7)

        res_hd = ai_prompt_service_v1_2.generate_mode_prompts(
            mode="hd",
            furniture_name="SOFA_CAPRI",
            medidas_texto="210x90x80 cm",
            notas_usuario="patas nogal",
        )
        p_hd = res_hd["items"][0]["google_ai_studio"]
        self.assertIn("#FFFFFF", p_hd)
        self.assertIn("CONFIGURATION & DIMENSIONS", p_hd)
        self.assertIn("210x90x80 cm", p_hd)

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

    def test_slow_internet_caches_and_fast_vision_compression(self) -> None:
        import tempfile
        import time
        from services.ai_prompt_service_v1_2 import AIPromptServiceV1_2, _prepare_fast_vision_bytes
        from services.sheets_service import SheetsService

        # 1) Compresión rápida para subida visual (foto grande -> JPEG ligero < 120 KB)
        big_buf = io.BytesIO()
        img = Image.new("RGB", (2200, 2200), (140, 120, 100))
        img.save(big_buf, format="PNG")
        raw_png = big_buf.getvalue()
        # Si el PNG sólido es pequeño, crear ruido ligero para superar 95 KB
        if len(raw_png) <= 95_000:
            import random
            rng = random.Random(42)
            px = bytes(rng.getrandbits(8) for _ in range(1200 * 1200 * 3))
            img = Image.frombytes("RGB", (1200, 1200), px)
            big_buf = io.BytesIO()
            img.save(big_buf, format="PNG")
            raw_png = big_buf.getvalue()
        fast = _prepare_fast_vision_bytes(raw_png, max_side=768, quality=80)
        self.assertLess(len(fast), len(raw_png), "La copia para análisis visual debe pesar mucho menos")

        # 2) Caché SHA-256 en AIPromptServiceV1_2 evita re-analizar la misma imagen
        with tempfile.TemporaryDirectory() as td:
            svc_v12 = AIPromptServiceV1_2()
            svc_v12._vision_cache_path = Path(td) / "v12_vision.json"
            svc_v12._vision_cache.clear()
            calls = {"n": 0}

            def fake_analyze(b: bytes, lbl: str):
                calls["n"] += 1
                return {"furniture_item": lbl, "camera_angle": "3/4"}

            r1 = svc_v12._get_cached_or_analyze("furn", b"fake-img-bytes-123", "SOFA_TEST", fake_analyze, {})
            r2 = svc_v12._get_cached_or_analyze("furn", b"fake-img-bytes-123", "SOFA_TEST", fake_analyze, {})
            self.assertEqual(r1["furniture_item"], "SOFA_TEST")
            self.assertEqual(r2["furniture_item"], "SOFA_TEST")
            self.assertEqual(calls["n"], 1, "El segundo análisis de la misma foto debe salir de caché al instante")

            # 3) Caché en disco de fotos de Drive en SheetsService
            ss = SheetsService.__new__(SheetsService)
            ss._drive_file_bytes_cache = {}
            ss._drive_img_disk_cache_dir = Path(td) / "drive_imgs"
            payload = b"JFIF_FAKE_IMAGE_DATA_" * 10
            ss._write_drive_img_disk_cache("drv_fast_001", payload)
            ss.ensure_connected = lambda: False
            ss.drive_service = None
            got = ss.get_drive_file_bytes("drv_fast_001")
            self.assertEqual(got, payload, "La foto debe cargarse desde disco sin conexión a internet")

            # 4) Stale-while-revalidate en get_multiple_drive_folders_files devuelve caché vencido (<24h) al instante
            import threading
            ss._drive_folder_tree_cache = {
                "FID_TEST:1:4": (time.time() - 3600.0, [{"id": "f1", "name": "SILLA_1"}])
            }
            ss._bg_refresh_lock = threading.Lock()
            ss._bg_refresh_inflight = set()
            bg_called = {"n": 0}
            ss._schedule_bg_drive_refresh = lambda stale, recursive, max_depth: bg_called.__setitem__("n", len(stale))
            out = ss.get_multiple_drive_folders_files({"RENDER": "FID_TEST"}, recursive=True, max_depth=4, ttl=1800, stale_ok=True)
            self.assertEqual(len(out["RENDER"]), 1, "Debe devolver caché al instante en lugar de bloquear")
            self.assertEqual(bg_called["n"], 1, "Debe programar refresco en segundo plano")

    def test_v12_vision_methods_delegate_to_real_v1_methods_without_attribute_error(self) -> None:
        from unittest import mock
        from services.ai_prompt_service_v1 import ai_prompt_service as v1_svc
        from services.ai_prompt_service_v1_2 import AIPromptServiceV1_2

        svc = AIPromptServiceV1_2()
        svc._vision_cache.clear()
        with mock.patch.object(
            v1_svc, "analyze_furniture_for_enhancement", return_value={"furniture_item": "SOFA_REAL"}
        ) as m_furn, mock.patch.object(
            v1_svc,
            "analyze_material",
            side_effect=lambda b, material_type="auto": {"name": f"MAT_{material_type}"},
        ) as m_mat:
            fa = svc.analyze_furniture_image(b"img_furn_bytes_01", "SOFA_REAL")
            ta = svc.analyze_fabric_swatch(b"img_fab_bytes_01", "BOUCLE")
            wa = svc.analyze_wood_swatch(b"img_wood_bytes_01", "PAROTA")

        self.assertEqual(fa.get("furniture_item"), "SOFA_REAL")
        self.assertEqual(ta.get("name"), "MAT_fabric swatch")
        self.assertEqual(wa.get("name"), "MAT_wood swatch")
        self.assertEqual(m_furn.call_count, 1)
        self.assertEqual(m_mat.call_count, 2)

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
        # Ejecutar 3 reruns seguidos con el mismo comentario no debe duplicar ni crecer el texto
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

        # Limpiar comentario/referencias debe restaurar el prompt base exacto
        apply_integrated_prompt_fields(
            item,
            ("google_ai_studio", "chatgpt_dalle3"),
            user_comment="",
            reference_names=[],
        )
        self.assertEqual(item["google_ai_studio"], "GENERATE: Clean photo of chair.\n\nNegative Prompt: shadows")

    def test_alta_fotos_camera_pull_bridge_drag_guard_release_and_sku_clear(self) -> None:
        import importlib
        from unittest import mock
        import streamlit as st_mod
        from modules.ui_helpers import (
            fetch_alta_fotos_images,
            release_drag_only_uploader_guard,
            stage_photo_for_prompts,
        )

        # 1) Drag-only guard scoped via __buenaDragOnlyActive y liberado en main.py para Alta de Fotos / Alta de Odoo
        ui_src = (REPO_ROOT / "modules" / "ui_helpers.py").read_text(encoding="utf-8")
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("__buenaDragOnlyActive", ui_src)
        self.assertIn("release_drag_only_uploader_guard", main_src)
        self.assertTrue(callable(release_drag_only_uploader_guard))

        # 2) Alta de Fotos tiene cámara, selector de carpetas subidas, botón Usar en Prompts y popover de descarga/copia bajo demanda
        alta_src = (REPO_ROOT / "modules" / "alta_fotos_hub.py").read_text(encoding="utf-8")
        self.assertIn("camera_input", alta_src)
        self.assertIn("alta_use_cam", alta_src)
        self.assertIn("🤖 Prompts", alta_src)
        self.assertIn("🤖 Usar en Prompts", alta_src)
        self.assertIn("alta_queue_browse", alta_src)
        self.assertIn("scope=\"app\"", alta_src)

        # 3) Puente stage_photo_for_prompts + carga en memoria desde V8 y V7
        m_v8 = importlib.import_module("modules.prompt_studio_v8")
        m_v7 = importlib.import_module("modules.prompt_studio_v7")
        m_v12 = importlib.import_module("modules.prompt_studio_v1_2")
        m_v6 = importlib.import_module("modules.prompt_studio_unified")

        orig_ss = getattr(st_mod, "session_state", None)
        fake_ss: dict = {}
        st_mod.session_state = fake_ss
        try:
            stage_photo_for_prompts(
                name="SILLA_CAMARA",
                filename="SILLA_CAMARA.jpg",
                raw_bytes=b"\xff\xd8\xff\xe0FAKEJPG",
                kind="mueble",
                source="Alta de Fotos",
            )
            self.assertEqual(fake_ss.get("_pending_active_app"), "🤖 Prompts + IA")
            self.assertEqual(fake_ss.get("v7_last_photo_stem"), "SILLA_CAMARA")
            staged = fake_ss.get("_pending_prompt_photo")
            self.assertIsInstance(staged, dict)
            self.assertEqual(m_v8._load_catalog_item_bytes(staged), b"\xff\xd8\xff\xe0FAKEJPG")
            self.assertEqual(m_v7._load_catalog_item_bytes(staged), b"\xff\xd8\xff\xe0FAKEJPG")

            # 4) _clear_v12_form y _clear_v6_form limpian sku_loaded_data_* y sku_last_searched_* preservando modos
            fake_ss.update({
                "v12_keep_mode": "🧵 Solo Tela",
                "sku_loaded_data_v12": {"sku": "A1"},
                "sku_last_searched_v12": "A1",
                "uni_keep_mode": "📦 Catálogo Completo (7 Vistas)",
                "sku_loaded_data_uni": {"sku": "B2"},
                "sku_last_searched_uni": "B2",
            })
            m_v12._clear_v12_form()
            m_v6._clear_v6_form()
            self.assertEqual(fake_ss.get("v12_keep_mode"), "🧵 Solo Tela")
            self.assertNotIn("sku_loaded_data_v12", fake_ss)
            self.assertNotIn("sku_last_searched_v12", fake_ss)
            self.assertEqual(fake_ss.get("uni_keep_mode"), "📦 Catálogo Completo (7 Vistas)")
            self.assertNotIn("sku_loaded_data_uni", fake_ss)
            self.assertNotIn("sku_last_searched_uni", fake_ss)
        finally:
            if orig_ss is not None:
                st_mod.session_state = orig_ss

        # 5) fetch_alta_fotos_images filtra solo imágenes y normaliza metadatos para los popovers de V8/V1.2/V7/V6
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
