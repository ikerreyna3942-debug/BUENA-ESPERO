"""Pruebas unitarias y de contrato para el generador de prompts Video 360°."""

from __future__ import annotations

import io
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from services.video_prompt_service import VideoPromptService

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_png(color: tuple[int, int, int], size: tuple[int, int] = (240, 200)) -> bytes:
    im = Image.new("RGB", size, (255, 255, 255))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((30, 30, size[0] - 30, size[1] - 30), radius=16, fill=color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class TestVideo360PromptService(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = VideoPromptService()
        self.photos_order_a = [
            ("sofa_trasera.png", _make_png((145, 130, 118))),
            ("detalle_tela_lino.png", _make_png((160, 148, 136))),
            ("sofa_lateral_izq.png", _make_png((142, 128, 115))),
            ("sofa_frontal.png", _make_png((148, 133, 120))),
        ]
        self.photos_order_b = list(reversed(self.photos_order_a))

    def test_analyzes_all_photos_order_independently(self) -> None:
        res_a = self.svc.build_video_360_prompts(
            self.photos_order_a,
            tipo_mueble="Sofá 3 plazas",
            api_key="",
        )
        res_b = self.svc.build_video_360_prompts(
            self.photos_order_b,
            tipo_mueble="Sofá 3 plazas",
            api_key="",
        )
        self.assertEqual(res_a["photo_count"], 4)
        self.assertEqual(res_b["photo_count"], 4)

        roles_a = {a["detected_view"] for a in res_a["photo_analyses"]}
        roles_b = {a["detected_view"] for a in res_b["photo_analyses"]}
        self.assertEqual(roles_a, roles_b)
        self.assertIn("frontal", roles_a)
        self.assertIn("posterior_trasera", roles_a)
        self.assertIn("lateral_izquierdo", roles_a)
        self.assertIn("detalle_textura", roles_a)

        prompt_a = res_a["video_prompt"]
        prompt_b = res_b["video_prompt"]
        for fname in ("sofa_trasera.png", "detalle_tela_lino.png", "sofa_lateral_izq.png", "sofa_frontal.png"):
            self.assertIn(fname, prompt_a)
            self.assertIn(fname, prompt_b)
        self.assertIn("ORDER DOES NOT MATTER", prompt_a)
        self.assertIn("NEVER assume the first image is the front view", prompt_a)

    def test_white_base_white_background_360_geometry_and_texture_locks(self) -> None:
        res = self.svc.build_video_360_prompts(
            self.photos_order_a,
            tipo_mueble="Sillón",
            api_key="",
        )
        vp = res["video_prompt"]
        gem = res["gem_instructions"]
        self.assertIn("360°", vp)
        self.assertIn("white circular studio turntable base", vp.lower())
        self.assertIn("#FFFFFF", vp)
        self.assertIn("RGB 255,255,255", vp)
        self.assertIn("STRICT GEOMETRY PRESERVATION", vp)
        self.assertIn("STRICT TEXTURE & COLOR PRESERVATION", vp)
        self.assertIn("BASE BLANCA + FONDO BLANCO PURO", gem)
        self.assertIn("INDEPENDIENTE DEL ORDEN", gem)

    def test_sku_and_measurements_strictly_optional(self) -> None:
        # Sin SKU ni medidas -> NO debe incluir bloque de dimensiones ni inventar medidas
        res_no_dims = self.svc.build_video_360_prompts(
            self.photos_order_a[:2],
            sku_code="",
            tipo_mueble="",
            medidas_texto="",
            api_key="",
        )
        self.assertFalse(res_no_dims["has_measurements"])
        self.assertNotIn("EXACT PHYSICAL DIMENSIONS", res_no_dims["video_prompt"])
        self.assertNotIn("Real physical dimensions:", res_no_dims["video_prompt"])

        # Con SKU y medidas -> SÍ incluye medidas exactas y SKU
        res_with_dims = self.svc.build_video_360_prompts(
            self.photos_order_a[:2],
            sku_code="CR-SOF-220",
            tipo_mueble="Sofá Modular",
            medidas_texto="220x95x82 cm",
            api_key="",
        )
        self.assertTrue(res_with_dims["has_measurements"])
        self.assertIn("EXACT PHYSICAL DIMENSIONS", res_with_dims["video_prompt"])
        self.assertIn("CR-SOF-220", res_with_dims["video_prompt"])
        self.assertIn("220x95x82 cm", res_with_dims["video_prompt"])

    def test_main_wiring_packaging_and_zero_credentials(self) -> None:
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"🎬 Video 360°"', main_src)
        self.assertIn('key="btn_video_360_mode"', main_src)
        self.assertIn("from modules.prompt_studio_video_360 import render_prompt_studio_video_360", main_src)

        spec_src = (REPO_ROOT / "packaging" / "estudio_ia_backend.spec").read_text(encoding="utf-8")
        self.assertIn('"modules.prompt_studio_video_360"', spec_src)
        self.assertIn('"services.video_prompt_service"', spec_src)

        ui_src = (REPO_ROOT / "modules" / "prompt_studio_video_360.py").read_text(encoding="utf-8")
        self.assertIn('render_sku_autofill_bar("video360", inline_header=True)', ui_src)
        self.assertIn("release_drag_only_uploader_guard()", ui_src)
        self.assertNotIn("inject_drag_only_uploader_guard", ui_src)
        self.assertIn("if use_drive:", ui_src)
        self.assertNotIn('res["copy_photos"] =', ui_src)
        for forbidden in ("GEMINI_API_KEY", "secrets.toml", "api_key_input", "password"):
            self.assertNotIn(forbidden, ui_src)

    def test_six_photos_use_single_batch_vision_call(self) -> None:
        six_photos = [
            (f"Generated_Image_{i}.png", _make_png((130 + i * 5, 120 + i * 4, 110 + i * 3)))
            for i in range(1, 7)
        ]
        batch_calls = []

        def _fake_batch(batch_items, *, tipo_mueble="", api_key=""):
            batch_calls.append(len(batch_items))
            return {idx: fb for idx, _fn, _jpg, fb in batch_items}

        orig = self.svc._analyze_batch_vision
        self.svc._analyze_batch_vision = _fake_batch  # type: ignore[method-assign]
        try:
            analyses = self.svc.analyze_all_photos_parallel(
                six_photos,
                tipo_mueble="Sofá",
                api_key="AIzaFakeTestKey1234567890",
            )
        finally:
            self.svc._analyze_batch_vision = orig  # type: ignore[method-assign]

        self.assertEqual(len(analyses), 6)
        self.assertEqual(batch_calls, [6], f"Expected 1 single batch call for 6 photos, got {batch_calls}")


if __name__ == "__main__":
    unittest.main()
