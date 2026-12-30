"""Pruebas de V9 (Gemini Nano Banana 3). Sin red ni API keys."""
import sys
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from services.ai_prompt_service_v9 import (  # noqa: E402
    DEFAULT_V9_IMAGE_MODELS,
    NANO_BANANA_3_MODEL,
    AIPromptServiceV9,
    build_nb3_directives,
)


class _Cfg:
    def __init__(self, **kw):
        self.kw = kw


class _FakeTypes:
    GenerateContentConfig = _Cfg
    ImageConfig = _Cfg
    ThinkingConfig = _Cfg


class TestV9(unittest.TestCase):
    def test_nb3_first_in_chain(self):
        self.assertEqual(DEFAULT_V9_IMAGE_MODELS[0], NANO_BANANA_3_MODEL)
        svc = AIPromptServiceV9()
        self.assertEqual(svc._image_model_chain("gemini-2.5-flash-image")[0], NANO_BANANA_3_MODEL)
        chain = svc._image_model_chain(NANO_BANANA_3_MODEL)
        self.assertEqual(len(chain), len(set(chain)))
        self.assertGreater(len(chain), 1)

    def test_config_nb3_vs_fallback(self):
        svc = AIPromptServiceV9()
        cfg = svc._image_generation_config(_FakeTypes, NANO_BANANA_3_MODEL).kw
        self.assertEqual(cfg["image_config"].kw["image_size"], "2K")
        self.assertEqual(cfg["image_config"].kw["background"], "opaque")
        self.assertIn("thinking_config", cfg)
        old = svc._image_generation_config(_FakeTypes, "gemini-2.5-flash-image").kw
        self.assertNotIn("image_config", old)

    def test_inject_idempotent(self):
        svc = AIPromptServiceV9()
        res = {"items": [{"google_ai_studio": "PROMPT"}], "master_ais": "x"}
        svc._inject_nb3(res)
        svc._inject_nb3(res)
        txt = res["items"][0]["google_ai_studio"]
        self.assertEqual(txt.count("GEMINI NANO BANANA 3"), 1)
        self.assertTrue(txt.endswith("PROMPT"))
        self.assertIn("#FFFFFF", build_nb3_directives())

    def test_wiring(self):
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("render_prompt_studio_v9", main_src)
        v9_src = (REPO_ROOT / "modules" / "prompt_studio_v9.py").read_text(encoding="utf-8")
        self.assertIn("ai_prompt_service_v9", v9_src)
        self.assertNotIn("ai_prompt_service_v8 =", v9_src)

    def test_v1_style_fabric_pack_no_mosaic(self):
        svc = AIPromptServiceV9()
        raw_furn = b"FURN_BYTES_123"
        raw_fab = b"RAW_FABRIC_SWATCH_ORIGINAL"
        self.assertEqual(svc.build_calibrated_swatch_preview_bytes(raw_fab), raw_fab)
        pack = svc.build_v8_reference_pack(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SOFA MILAN",
            furniture_filenames=["sofa_milan.jpg"],
            furniture_bytes_list=[raw_furn],
            fabric_label="Lino Arena",
            fabric_filename="lino_arena.jpg",
            fabric_bytes=raw_fab,
        )
        self.assertEqual(len(pack), 2)
        self.assertEqual(pack[0]["bytes"], raw_furn)
        self.assertEqual(pack[1]["bytes"], raw_fab)
        self.assertEqual(pack[1]["role"], "fabric_swatch")
        self.assertNotIn("LIENZO_ESCALA", pack[1]["filename"])

    def test_concise_nb3_prompts_all_modes(self):
        svc = AIPromptServiceV9()
        raw_furn = b"FURN"
        raw_fab = b"FAB"
        raw_wood = b"WOOD"

        res_mat = svc.build_prompts(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SOFA MILAN",
            furniture_filenames=["sofa_milan.jpg"],
            furniture_bytes_list=[raw_furn],
            fabric_label="Lino Arena",
            fabric_filename="lino_arena.jpg",
            fabric_bytes=raw_fab,
            fabric_analysis={"name": "Lino Arena", "color_description": "beige arena", "texture_detail": "woven linen"},
        )
        p_mat = res_mat["items"][0]["google_ai_studio"]
        self.assertLess(len(p_mat), 2300)
        self.assertIn("GEMINI NANO BANANA 3", p_mat)
        self.assertIn("97%", p_mat)
        self.assertIn("casco", p_mat.lower())
        self.assertIn("#FFFFFF", p_mat)
        self.assertIn("~90%", p_mat)
        self.assertIn("0° roll", p_mat)
        self.assertIn("0% ground/contact/drop shadows", p_mat)
        self.assertNotIn("~74%", p_mat)
        self.assertNotIn("LIENZO_ESCALA", p_mat)
        self.assertNotIn("196", p_mat)

        res_34 = svc.build_34_derecha_2054_prompts(
            furniture_name="SOFA MILAN",
            furniture_filenames=["sofa_milan.jpg"],
            furniture_bytes_list=[raw_furn],
            fabric_label="Lino Arena",
            fabric_filename="lino_arena.jpg",
            fabric_bytes=raw_fab,
            wood_label="Parota",
            wood_filename="parota.jpg",
            active_mode="material",
            material_mode="dual",
            main_prompt_context="Keep matte parota legs and beige bouclé cushions",
        )
        p_34 = res_34["items"][0]["google_ai_studio"]
        self.assertLess(len(p_34), 2950)
        self.assertIn("FACING TOWARD THE RIGHT", p_34)
        self.assertIn("LEFT side of the IMAGE", p_34)
        self.assertIn("MAIN PROMPT CONTEXT", p_34)
        self.assertIn("Keep matte parota legs", p_34)
        self.assertIn("0° roll", p_34)
        self.assertIn("2054x2054", p_34)
        self.assertIn("~90%", p_34)
        self.assertIn("0% ground/contact/drop shadows", p_34)
        self.assertNotIn("~74%", p_34)

        for m in ("extraer", "hd", "entorno", "plano", "catalogo"):
            r = svc.build_prompts(
                mode=m,
                furniture_name="SOFA MILAN",
                furniture_filenames=["sofa_milan.jpg"],
                furniture_bytes_list=[raw_furn],
                fabric_label="Lino Arena",
                fabric_filename="lino_arena.jpg",
                fabric_bytes=raw_fab,
                wood_label="Parota",
                wood_filename="parota.jpg",
                medidas_texto="220 x 95 x 82 cm",
                notas_usuario="cojines sueltos",
            )
            self.assertEqual(len(r["items"]), 1, f"mode={m} should return 1 prompt item")
            max_len = 4200 if m == "catalogo" else 2800
            for it in r["items"]:
                self.assertLess(len(it["google_ai_studio"]), max_len, f"Prompt too long for mode={m}")
                self.assertIn("GEMINI NANO BANANA 3", it["google_ai_studio"])
                self.assertNotIn("~74%", it["google_ai_studio"])
            if m == "hd":
                p_hd = r["items"][0]["google_ai_studio"]
                self.assertIn("#FFFFFF", p_hd)
                self.assertIn("220 x 95 x 82 cm", p_hd)
                self.assertIn("CONFIGURATION & SPECS", p_hd)
                self.assertIn("cojines sueltos", p_hd)
            elif m == "catalogo":
                p_cat = r["items"][0]["google_ai_studio"]
                self.assertIn("#FFFFFF", p_cat)
                self.assertIn("Vista 1", p_cat)
                self.assertIn("Vista 7", p_cat)
                self.assertIn("3/4 Derecha", p_cat)
                self.assertIn("NO COLLAGE", p_cat)

        r_vt = svc.build_prompts(
            mode="vistas_tela",
            furniture_name="SOFA MILAN",
            fabric_label="Lino Arena",
            fabric_filename="lino_arena.jpg",
            fabric_bytes=raw_fab,
            batch_ref_filename="lino_arena.jpg",
            batch_ref_bytes=raw_fab,
            batch_views=[("vista_1.jpg", raw_furn), ("vista_2.jpg", raw_furn)],
        )
        self.assertEqual(len(r_vt["items"]), 2)
        self.assertIn("97%", r_vt["items"][0]["google_ai_studio"])
        self.assertIn("~90%", r_vt["items"][0]["google_ai_studio"])

    def test_extraer_fondo_blanco_default_vs_rotate_34_right(self):
        svc = AIPromptServiceV9()
        raw_furn = b"FURN"

        res_keep = svc.build_prompts(
            mode="extraer",
            furniture_name="SILLA LUCCELIA",
            furniture_filenames=["silla.jpg"],
            furniture_bytes_list=[raw_furn],
            rotate_to_34_right=False,
        )
        p_keep = res_keep["items"][0]["google_ai_studio"]
        self.assertIn("exact original camera angle", p_keep)
        self.assertIn("0° roll", p_keep)
        self.assertIn("~90%", p_keep)
        self.assertIn("0% ground/contact/drop shadows", p_keep)
        self.assertIn("crisp commercial sharpness", p_keep)
        self.assertIn("SETTINGS: 4K", p_keep)
        self.assertIn("8K ultra-HD medium-format studio optics", p_keep)
        self.assertIn("5400K", p_keep)
        self.assertIn("0% brightness/hue drift", p_keep)
        self.assertIn("plastic smoothing", p_keep)
        self.assertIn("white cutout halos", p_keep)
        self.assertIn("open spaces between legs", p_keep)

        res_rot = svc.build_prompts(
            mode="extraer",
            furniture_name="SILLA LUCCELIA",
            furniture_filenames=["silla.jpg"],
            furniture_bytes_list=[raw_furn],
            rotate_to_34_right=True,
        )
        p_rot = res_rot["items"][0]["google_ai_studio"]
        self.assertIn("FACING TOWARD THE RIGHT", p_rot)
        self.assertIn("LEFT side of the IMAGE", p_rot)
        self.assertIn("0° roll", p_rot)
        self.assertIn("~90%", p_rot)
        self.assertIn("SETTINGS: 4K", p_rot)
        self.assertIn("8K ultra-HD medium-format studio optics", p_rot)
        self.assertIn("3/4 Derecha", res_rot["items"][0]["label"])

    def test_format_image_2054_white_v2_auto_frame_90_white_safety_16bit_and_speed(self):
        import io
        import time
        from PIL import Image, ImageDraw

        svc = AIPromptServiceV9()

        def _enc(im, fmt="PNG"):
            b = io.BytesIO()
            im.save(b, format=fmt)
            return b.getvalue()

        # 1) 74% input -> auto-framed to 90% ±1%, legs at >= 4.5% margin, pure #FFFFFF border, < 0.5s
        im74 = Image.new("RGB", (1200, 1200), (252, 252, 252))
        dr = ImageDraw.Draw(im74)
        # Furniture body occupying ~74% (888x660) with thin legs at bottom
        dr.rectangle([156, 270, 1044, 830], fill=(120, 95, 70))
        dr.rectangle([170, 830, 200, 930], fill=(80, 55, 35))
        dr.rectangle([1000, 830, 1030, 930], fill=(80, 55, 35))
        raw74 = _enc(im74)

        t0 = time.perf_counter()
        fmt74 = svc.format_image_2054_white(raw74, target_px=2054, pure_white_border=True)
        elapsed = time.perf_counter() - t0
        self.assertEqual((fmt74["width"], fmt74["height"]), (2054, 2054))
        self.assertTrue(fmt74["reframed"])
        self.assertAlmostEqual(fmt74["fill_ratio"], 0.90, delta=0.015)
        self.assertLess(elapsed, 0.5, f"format_image_2054_white took {elapsed:.3f}s (> 0.5s)")

        with Image.open(io.BytesIO(fmt74["png"])) as out74:
            self.assertEqual(out74.getpixel((0, 0)), (255, 255, 255))
            self.assertEqual(out74.getpixel((2053, 2053)), (255, 255, 255))
            inv_bb = Image.eval(out74, lambda p: 255 - p).getbbox()
            self.assertIsNotNone(inv_bb)
            x0, y0, x1, y1 = inv_bb
            # Margins at least ~4.5% on left/right (largest dimension) and never cropped
            self.assertGreaterEqual(x0 / 2054.0, 0.045)
            self.assertGreaterEqual((2054 - x1) / 2054.0, 0.045)
            self.assertGreaterEqual(y0 / 2054.0, 0.045)
            self.assertGreaterEqual((2054 - y1) / 2054.0, 0.045)

        # 2) White/ivory sofa (RGB 238,236,232) on near-white (250,250,250) -> zero erosion, still reframed to 90%
        im_white = Image.new("RGB", (1000, 1000), (250, 250, 250))
        ImageDraw.Draw(im_white).rectangle([200, 300, 800, 700], fill=(238, 236, 232))
        fmt_w = svc.format_image_2054_white(_enc(im_white), target_px=2054, pure_white_border=True)
        self.assertTrue(fmt_w["reframed"])
        self.assertAlmostEqual(fmt_w["fill_ratio"], 0.90, delta=0.015)
        with Image.open(io.BytesIO(fmt_w["png"])) as out_w:
            self.assertEqual(out_w.getpixel((1027, 1027)), (238, 236, 232))
            self.assertEqual(out_w.getpixel((5, 5)), (255, 255, 255))

        # 3) Non-square input (1600x900) -> 2054x2054 reframed cleanly
        im_rect = Image.new("RGB", (1600, 900), (255, 255, 255))
        ImageDraw.Draw(im_rect).rectangle([250, 150, 1350, 750], fill=(90, 110, 130))
        fmt_r = svc.format_image_2054_white(_enc(im_rect), target_px=2054, pure_white_border=True)
        self.assertEqual((fmt_r["width"], fmt_r["height"]), (2054, 2054))
        self.assertTrue(fmt_r["reframed"])
        self.assertAlmostEqual(fmt_r["fill_ratio"], 0.90, delta=0.015)

        # 4) 16-bit grayscale (I;16) -> decodes cleanly without crash
        im16 = Image.new("I;16", (400, 400), 65000)
        ImageDraw.Draw(im16).rectangle([80, 100, 320, 300], fill=25000)
        fmt16 = svc.format_image_2054_white(_enc(im16), target_px=2054, pure_white_border=True)
        self.assertEqual((fmt16["width"], fmt16["height"]), (2054, 2054))
        self.assertTrue(fmt16["reframed"])

        # 5) pure_white_border=False (room/entorno) -> does NOT auto-reframe or bleach walls
        im_room = Image.new("RGB", (800, 600), (248, 248, 248))
        fmt_room = svc.format_image_2054_white(_enc(im_room), target_px=2054, pure_white_border=False)
        self.assertFalse(fmt_room["reframed"])

    def test_consolidated_v9_v1_menu_and_alta_fotos_hub_wiring(self):
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('["🍌 V9 · NB3", "V1"]', main_src)
        self.assertNotIn("render_prompt_studio_v8", main_src)
        self.assertNotIn("render_prompt_studio_v7", main_src)
        self.assertNotIn("render_prompt_studio_v1_2", main_src)
        self.assertNotIn("render_prompt_studio_unified", main_src)

        hub_src = (REPO_ROOT / "modules" / "alta_fotos_hub.py").read_text(encoding="utf-8")
        self.assertIn("ai_prompt_service_v9.format_image_2054_white", hub_src)
        self.assertNotIn("ai_prompt_service_v7", hub_src)
        self.assertIn("invalidate_v9_catalog_caches", hub_src)
        self.assertIn("ThreadPoolExecutor", hub_src)

        v9_ui_src = (REPO_ROOT / "modules" / "prompt_studio_v9.py").read_text(encoding="utf-8")
        self.assertIn("v9_keep_extraer_34", v9_ui_src)
        self.assertIn("rotate_to_34_right=bool(extraer_rotate_34)", v9_ui_src)

    def test_analyze_all_parallel_no_missing_attrs(self):
        import io
        from PIL import Image
        from services.ai_prompt_service_v9 import AIPromptServiceV9

        svc = AIPromptServiceV9()
        self.assertFalse(getattr(svc, "_use_v8_fabric_conditioning_canvas", True))

        def _mk_png(rgb):
            b = io.BytesIO()
            Image.new("RGB", (64, 64), rgb).save(b, format="PNG")
            return b.getvalue()

        raw_furn = _mk_png((170, 120, 75))
        raw_wood = _mk_png((110, 75, 45))
        raw_fab = _mk_png((200, 195, 185))

        # Must run cleanly without AttributeError even without an API key (Fondo Blanco + full parallel)
        f_ana, w_ana, t_ana = svc.analyze_all_parallel(
            furniture_bytes=[raw_furn],
            wood_bytes=raw_wood,
            wood_name="parota.jpg",
            fabric_bytes=raw_fab,
            fabric_name="lino_arena.jpg",
            notas_ia="Tipo de mueble: Buro\nMedidas exactas: 60x45x55",
            api_key="",
            custom_notes="",
        )
        self.assertIsInstance(f_ana, dict)
        self.assertIsInstance(w_ana, dict)
        self.assertIsInstance(t_ana, dict)
        self.assertTrue(t_ana.get("name"))

        # End-to-end Fondo Blanco (extraer) flow matching UI button click
        f_only, w_none, t_none = svc.analyze_all_parallel(
            furniture_bytes=[raw_furn],
            wood_bytes=None,
            fabric_bytes=None,
            notas_ia="",
            api_key="",
        )
        self.assertIsInstance(f_only, dict)
        self.assertIsNone(w_none)
        self.assertIsNone(t_none)
        res = svc.build_prompts(
            mode="extraer",
            furniture_name="SK8222PORBPNP PAROTA",
            furniture_analysis=f_only,
            furniture_filenames=["SK8222PORBPNP PAROTA.jpg"],
            furniture_bytes_list=[raw_furn],
        )
        self.assertEqual(len(res["items"]), 1)
        self.assertIn("#FFFFFF", res["items"][0]["google_ai_studio"])


if __name__ == "__main__":
    unittest.main()


class TestTurntable(unittest.TestCase):
    def _png(self, color):
        import io
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (2054, 2054), color).save(b, format="PNG")
        return b.getvalue()

    def test_angles_and_prompt(self):
        from services.turntable_v9 import build_turntable_prompt, frame_angles
        self.assertEqual(frame_angles(12), [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330])
        p = build_turntable_prompt(90, 3, 12, "SOFA", "sofá", "nota")
        self.assertIn("90°", p)
        self.assertIn("#FFFFFF", p)
        self.assertIn("0% shadows", p)

    def test_generate_with_fake_service(self):
        import io
        import zipfile
        from PIL import Image
        from services.turntable_v9 import generate_turntable

        calls = []

        class Fake:
            def generate_catalog_photo(self, **kw):
                calls.append(kw)
                return {"png": outer._png((len(calls) * 15, 100, 50))}, None

        outer = self
        res, err = generate_turntable(Fake(), b"x", "SOFA", frames=12)
        self.assertIsNone(err)
        self.assertEqual(len(calls), 12)
        self.assertIsNone(calls[0]["anchor_bytes"])
        self.assertTrue(all(c["anchor_bytes"] for c in calls[1:]))
        self.assertTrue(all(c["preferred_image_model"] == "gemini-nano-banana-3" for c in calls))
        self.assertEqual(Image.open(io.BytesIO(res["strip_png"])).size, (512 * 12, 512))
        self.assertEqual(getattr(Image.open(io.BytesIO(res["gif"])), "n_frames", 0), 12)
        names = zipfile.ZipFile(io.BytesIO(res["zip"])).namelist()
        self.assertEqual(len(names), 14)

    def test_failure_reported(self):
        from services.turntable_v9 import generate_turntable

        class Bad:
            def generate_catalog_photo(self, **kw):
                return None, "boom"

        res, err = generate_turntable(Bad(), b"x", "SOFA")
        self.assertIsNone(res)
        self.assertEqual(err, "boom")


class TestSwatchFidelityV9(unittest.TestCase):
    @staticmethod
    def _make_striped_png(c1=(239, 236, 230), c2=(58, 56, 54), vertical=True) -> bytes:
        import io
        import numpy as np
        from PIL import Image

        arr = np.zeros((160, 160, 3), dtype=np.uint8)
        for i in range(160):
            col = c1 if ((i // 12) % 2 == 0) else c2
            if vertical:
                arr[:, i, :] = col
            else:
                arr[i, :, :] = col
        buf = io.BytesIO()
        Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _make_checker_png(c1=(180, 90, 60), c2=(240, 234, 224)) -> bytes:
        import io
        import numpy as np
        from PIL import Image

        arr = np.zeros((160, 160, 3), dtype=np.uint8)
        for y in range(160):
            for x in range(160):
                arr[y, x, :] = c1 if (((x // 16) + (y // 16)) % 2 == 0) else c2
        buf = io.BytesIO()
        Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _make_solid_png(color=(210, 198, 184)) -> bytes:
        import io
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (120, 120), color).save(buf, format="PNG")
        return buf.getvalue()

    def test_exact_pixel_analyzer_preserves_hex_stripes_figures_and_wood_grain(self):
        from services.swatch_fidelity import analyze_swatch_exact

        # 1. Tela rayada vertical -> detecta líneas/rayas y ambos tonos HEX exactos sin boost
        fab_striped = analyze_swatch_exact(self._make_striped_png(vertical=True), material_type="fabric", sample_name="Lino Rayas")
        self.assertEqual(fab_striped["pattern_kind"], "stripes_vertical")
        self.assertTrue(fab_striped["has_visible_pattern"])
        self.assertIn("#EFECE6", fab_striped["palette_hex"])
        self.assertIn("#3A3836", fab_striped["palette_hex"])

        # 2. Tela figuras geométricas / cuadros -> detecta geometric_figures y ambos colores HEX
        fab_geom = analyze_swatch_exact(self._make_checker_png(), material_type="fabric", sample_name="Jacquard Terracota")
        self.assertEqual(fab_geom["pattern_kind"], "geometric_figures")
        self.assertTrue(fab_geom["has_visible_pattern"])
        self.assertIn("#B45A3C", fab_geom["palette_hex"])
        self.assertIn("#F0EAE0", fab_geom["palette_hex"])

        # 3. Tela micro-tejido liso -> color HEX exacto y micro_weave (usa 97%)
        fab_solid = analyze_swatch_exact(self._make_solid_png((210, 198, 184)), material_type="fabric", sample_name="Beige Arena")
        self.assertEqual(fab_solid["pattern_kind"], "micro_weave")
        self.assertFalse(fab_solid["has_visible_pattern"])
        self.assertEqual(fab_solid["mean_hex"], "#D2C6B8")

        # 4. Madera con vetas oscuras -> detecta líneas/vetas y ambos HEX exactos
        wood_grain = analyze_swatch_exact(
            self._make_striped_png(c1=(139, 94, 60), c2=(62, 37, 20), vertical=True),
            material_type="wood",
            sample_name="Parota Natural",
        )
        self.assertEqual(wood_grain["pattern_kind"], "wood_linear_grain")
        self.assertTrue(wood_grain["has_visible_pattern"])
        self.assertIn("#8B5E3C", wood_grain["palette_hex"])
        self.assertIn("#3E2514", wood_grain["palette_hex"])

    def test_v9_pagina_and_web_prompts_include_exact_hex_and_preserve_stripes_and_wood_grain(self):
        svc = AIPromptServiceV9()
        furn = self._make_solid_png((180, 180, 180))
        striped_fab = self._make_striped_png(vertical=True)
        wood_sample = self._make_striped_png(c1=(139, 94, 60), c2=(62, 37, 20), vertical=True)

        # V9 material dual: conserva líneas/rayas SIN aplastar con 97%, e incluye HEX exactos de tela y madera
        pack = svc.build_v8_reference_pack(
            mode="material",
            material_mode="dual",
            furniture_name="SILLON",
            furniture_filenames=["sillon.png"],
            furniture_bytes_list=[furn],
            fabric_label="Rayas Crema",
            fabric_filename="rayas.png",
            fabric_bytes=striped_fab,
            wood_label="Nogal Veteado",
            wood_filename="nogal.png",
            wood_bytes=wood_sample,
        )
        res = svc.build_prompts(
            mode="material",
            material_mode="dual",
            furniture_name="SILLON",
            fabric_label="Rayas Crema",
            wood_label="Nogal Veteado",
            precomputed_pack=pack,
        )
        p_v9 = res["master_ais"]
        self.assertIn("#EFECE6", p_v9)
        self.assertIn("#3A3836", p_v9)
        self.assertIn("VERTICAL STRIPES", p_v9)
        self.assertIn("DO NOT crush or erase the lines/stripes/figures", p_v9)
        self.assertIn("#8B5E3C", p_v9)
        self.assertIn("#3E2514", p_v9)
        self.assertIn("GRAIN LINES, FIGURES & TEXTURE", p_v9)

        # Página y Web también inyectan colores HEX reales, líneas y vetas
        from services.web_prompt_service import web_prompt_service
        from services.web_marca_prompt_service import web_marca_prompt_service

        r_pag = web_prompt_service.build_web_pack(
            [("sillon.png", furn)],
            fabric_label="Rayas Crema",
            fabric_filename="rayas.png",
            fabric_bytes=striped_fab,
            wood_label="Nogal Veteado",
            wood_filename="nogal.png",
            wood_bytes=wood_sample,
            api_key="",
        )
        self.assertIn("#EFECE6", r_pag["master_prompt"])
        self.assertIn("#8B5E3C", r_pag["master_prompt"])
        self.assertIn("VERTICAL STRIPES", r_pag["master_prompt"])

        r_web = web_marca_prompt_service.build_brand_web_prompts(
            [("sillon.png", furn)],
            brand_label="Skanor",
            fabric_label="Rayas Crema",
            fabric_filename="rayas.png",
            fabric_bytes=striped_fab,
            wood_label="Nogal Veteado",
            wood_filename="nogal.png",
            wood_bytes=wood_sample,
            api_key="",
        )
        self.assertIn("#EFECE6", r_web["portada_prompt"])
        self.assertIn("#8B5E3C", r_web["portada_prompt"])
        self.assertIn("LÍNEAS Y FIGURAS VISIBLES OBLIGATORIAS", r_web["portada_prompt"])
        self.assertIn("VETAS, LÍNEAS Y FIGURAS OBLIGATORIAS", r_web["portada_prompt"])

    def test_v9_buttons_selectors_giro_fallback_and_v1_grade_locks(self):
        from services.comment_integrator import integrate_comment_semantically

        svc = AIPromptServiceV9()
        furn = self._make_solid_png((175, 140, 110))
        fab = self._make_solid_png((210, 198, 184))
        wood = self._make_solid_png((115, 78, 45))

        # 1) Material fabric_only: full casco breakdown + wood/metal legs untouched + no OUTPUT FILE NAME leak
        r_fab = svc.build_prompts(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SOFA_V1_REF",
            furniture_filenames=["sofa.png"],
            furniture_bytes_list=[furn],
            fabric_label="Beige Arena",
            fabric_filename="beige.png",
            fabric_bytes=fab,
        )
        p_fab = r_fab["items"][0]["google_ai_studio"]
        self.assertIn("EL CASCO COMPLETO", p_fab)
        self.assertIn("backrest", p_fab.lower())
        self.assertIn("armrests", p_fab.lower())
        self.assertIn("untouched", p_fab.lower())
        self.assertNotIn("OUTPUT FILE NAME:", p_fab)

        # 2) Material wood_only: explicitly locks upholstery untouched
        r_wood = svc.build_prompts(
            mode="material",
            material_mode="wood_only",
            furniture_name="SOFA_V1_REF",
            furniture_filenames=["sofa.png"],
            furniture_bytes_list=[furn],
            wood_label="Parota",
            wood_filename="parota.png",
            wood_bytes=wood,
        )
        p_wood = r_wood["items"][0]["google_ai_studio"]
        self.assertIn("upholstery", p_wood.lower())
        self.assertIn("untouched", p_wood.lower())

        # 3) Giro 360° prompt fallback pack works with fabric, wood, measures & app preset
        r_giro = svc.build_turntable_prompt_pack(
            furniture_name="SOFA_V1_REF",
            furniture_filenames=["sofa.png"],
            furniture_bytes_list=[furn],
            fabric_label="Beige Arena",
            fabric_filename="beige.png",
            fabric_bytes=fab,
            wood_label="Parota",
            wood_filename="parota.png",
            wood_bytes=wood,
            tipo_mueble="SOFA",
            medidas_texto="220x95x82",
            notas_usuario="patas negras",
            frames=12,
            app_photo_mode=True,
        )
        self.assertEqual(r_giro["mode"], "giro_360")
        self.assertEqual(len(r_giro["items"]), 1)
        p_giro = r_giro["items"][0]["google_ai_studio"]
        self.assertIn("360°", p_giro)
        self.assertIn("330°", p_giro)
        self.assertIn("CREATA APP CATALOG PHOTO STANDARD", p_giro)

        # 4) NOTES: stripped cleanly without duplication when weaving user comment
        r_note = svc.build_prompts(
            mode="extraer",
            furniture_name="SILLA",
            furniture_filenames=["silla.png"],
            furniture_bytes_list=[furn],
            notas_usuario="patas negras",
        )
        woven = integrate_comment_semantically(r_note["items"][0]["google_ai_studio"], "patas negras", allow_ai=False)
        self.assertNotIn("\nNOTES:", woven)
        self.assertIn("matte black", woven.lower())

        # 5) V9 UI contracts: dropdown override callback, Entorno/HD/Giro material selectors, popover click exemption, parent focus
        v9_src = (REPO_ROOT / "modules" / "prompt_studio_v9.py").read_text(encoding="utf-8")
        ui_src = (REPO_ROOT / "modules" / "ui_helpers.py").read_text(encoding="utf-8")
        self.assertIn("_on_main_sb_change_v9", v9_src)
        self.assertIn('mode in ("catalogo", "vista_suelta", "entorno", "hd", GIRO_MODE_ID)', v9_src)
        self.assertIn("build_turntable_prompt_pack", v9_src)
        self.assertIn('prev_main.get("furniture_name") == name', v9_src)
        self.assertIn("allow_ai=False", v9_src)
        self.assertIn('t.closest(\'[data-testid="stPopoverBody"]\')', ui_src)
        self.assertIn("window.parent.focus()", ui_src)
        self.assertIn("targetWin.focus()", v9_src)

    def test_folded_monochrome_plain_weave_never_hallucinates_relief(self):
        import io
        import numpy as np
        from PIL import Image, ImageDraw
        from services.swatch_fidelity import analyze_swatch_exact, format_fabric_fidelity_en, format_fabric_fidelity_es

        # Simula muestra neutra de lino fino (tipo DISTRACTION_NATURAL.jpg) con doblez triangular superior sombreado
        rng = np.random.default_rng(7)
        arr = np.full((320, 320, 3), [180, 177, 175], dtype=np.int16)
        # Micro-trama monocromática regular (alto contraste de luz/sombra en escala de grises, pero 0 croma distinto)
        yy, xx = np.mgrid[0:320, 0:320]
        weave = (((xx % 4 < 2) ^ (yy % 4 < 2)).astype(np.int16) * 2 - 1) * 22
        arr += weave[:, :, None] + rng.integers(-3, 4, size=(320, 320, 1))
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(im)
        # Solapa triangular doblada arriba con sombra rasante y brillo quemado
        draw.polygon([(0, 0), (260, 0), (140, 155)], fill=(235, 229, 218))
        draw.line([(0, 0), (140, 155), (260, 0)], fill=(110, 105, 98), width=5)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        swatch_bytes = buf.getvalue()

        res = analyze_swatch_exact(swatch_bytes, material_type="fabric", sample_name="DISTRACTION NATURAL")
        self.assertEqual(res["pattern_kind"], "micro_weave")
        self.assertFalse(res["has_visible_pattern"])
        self.assertEqual(len(res["palette_hex"]), 1)

        en = format_fabric_fidelity_en('Image 2 "DISTRACTION_NATURAL.jpg"', res, "DISTRACTION NATURAL")
        es = format_fabric_fidelity_es("DISTRACTION_NATURAL.jpg", res, "DISTRACTION NATURAL")
        self.assertIn("~97%", en)
        self.assertIn("~97%", es)
        self.assertNotIn("3D RELIEF FIGURES", en)
        self.assertNotIn("LINES/FIGURES:", en)
        self.assertIn("no invented relief/squiggles", en)
        self.assertIn("Ignore folded corners, triangular flaps", en)
        self.assertIn("Ignora dobleces, esquinas dobladas", es)

    def test_material_slot_guard_and_no_swatch_lock(self):
        import io
        from PIL import Image
        from services.swatch_fidelity import validate_material_slot
        from services.web_marca_prompt_service import web_marca_prompt_service
        from services.web_prompt_service import web_prompt_service

        def _mk_png(rgb):
            buf = io.BytesIO()
            Image.new("RGB", (120, 120), rgb).save(buf, format="PNG")
            return buf.getvalue()

        furn = _mk_png((200, 195, 190))
        swatch = _mk_png((115, 82, 54))
        fake_catalog = {
            "GMMBANGIOPER": {"sku": "GMMBANGIOPER", "tipo_mueble": "BANCA", "nombre": "BANCA GIORGIO BLANCO PERLA"},
            "TELALINO": {"sku": "TELALINO", "tipo_mueble": "TELA", "nombre": "TELA LINO NATURAL"},
        }
        lookup = lambda k: fake_catalog.get(k)

        # 1) Furniture SKU in Madera / Tela slots is blocked
        err_w = validate_material_slot(swatch, "GMMBANGIOPER.jpg", "wood", ["otra.jpg"], [furn], sku_lookup_fn=lookup)
        self.assertIsNotNone(err_w)
        self.assertIn("GMMBANGIOPER", err_w)
        self.assertIn("BANCA", err_w)
        err_f = validate_material_slot(swatch, "GMMBANGIOPER_frontal.png", "fabric", ["otra.jpg"], [furn], sku_lookup_fn=lookup)
        self.assertIsNotNone(err_f)
        self.assertIn("GMMBANGIOPER", err_f)

        # 2) Exact duplicate bytes or same filename as Mueble is blocked
        err_dup_b = validate_material_slot(furn, "muestra_x.jpg", "wood", ["banca.jpg"], [furn], sku_lookup_fn=lookup)
        self.assertIsNotNone(err_dup_b)
        self.assertIn("idéntica", err_dup_b)
        err_dup_n = validate_material_slot(swatch, "BANCA_GIORGIO.jpg", "fabric", ["BANCA_GIORGIO.png"], [furn], sku_lookup_fn=lookup)
        self.assertIsNotNone(err_dup_n)
        self.assertIn("ya está cargado", err_dup_n)

        # 3) Real swatch names and swatch catalog entries pass
        self.assertIsNone(validate_material_slot(swatch, "NOGAL.jpg", "wood", ["silla.jpg"], [furn], sku_lookup_fn=lookup))
        self.assertIsNone(validate_material_slot(swatch, "TELALINO.jpg", "fabric", ["silla.jpg"], [furn], sku_lookup_fn=lookup))

        # 4) V9 explicit NO wood/fabric swatch lock (none / fabric-only / wood-only)
        svc = AIPromptServiceV9()
        r_none = svc.build_prompts(mode="extraer", furniture_name="BANCA", furniture_filenames=["GMMBANGIOPER.jpg"], furniture_bytes_list=[furn])
        self.assertIn("NO wood/fabric swatch attached", r_none["items"][0]["google_ai_studio"])

        r_fab_only = svc.build_prompts(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SILLA",
            furniture_filenames=["silla.png"],
            furniture_bytes_list=[furn],
            fabric_label="LINO",
            fabric_filename="lino.png",
            fabric_bytes=swatch,
        )
        p_fab = r_fab_only["items"][0]["google_ai_studio"]
        self.assertIn("NO wood swatch attached", p_fab)
        self.assertNotIn("NO fabric swatch attached", p_fab)

        r_wood_only = svc.build_prompts(
            mode="material",
            material_mode="wood_only",
            furniture_name="SILLA",
            furniture_filenames=["silla.png"],
            furniture_bytes_list=[furn],
            wood_label="NOGAL",
            wood_filename="nogal.png",
            wood_bytes=swatch,
        )
        p_wood = r_wood_only["items"][0]["google_ai_studio"]
        self.assertIn("NO fabric swatch attached", p_wood)
        self.assertNotIn("NO wood swatch attached", p_wood)

        # 5) Página & Web include explicit NO wood/fabric swatch lock when empty
        pw = web_prompt_service.build_web_pack([("GMMBANGIOPER.jpg", furn)], sku_code="GMMBANGIOPER")
        pw_txt = str(pw.get("master_prompt") or "")
        self.assertIn("NO fabric swatch attached", pw_txt)
        self.assertIn("NO wood swatch attached", pw_txt)

        pwm = web_marca_prompt_service.build_brand_web_prompts(
            [("GMMBANGIOPER.jpg", furn)],
            brand_label="Keu",
            sku_code="GMMBANGIOPER",
        )
        pwm_txt = str(pwm.get("english_prompt") or "")
        self.assertIn("NO fabric swatch attached", pwm_txt)
        self.assertIn("NO wood swatch attached", pwm_txt)
        pwm_es = str(pwm.get("portada_prompt") or "")
        self.assertIn("Sin muestra de tela adjunta", pwm_es)
        self.assertIn("Sin muestra de madera adjunta", pwm_es)

        # 6) Guard is wired into V9, Página, and Web studio modules
        for rel in ("modules/prompt_studio_v9.py", "modules/prompt_studio_web.py", "modules/prompt_studio_web_marca.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("validate_material_slot", src, f"Missing guard in {rel}")

    def test_v9_and_v7_fabric_photorealism_v1_plus(self):
        from services.ai_prompt_service_v7 import ai_prompt_service_v7
        from services.swatch_fidelity import format_fabric_fidelity_en

        fa = {
            "name": "Lino Arena",
            "palette_summary": "#D2C6B8 (light warm beige, uniform)",
            "vision_color_description": "beige arena cálido con vetas sutiles marfil",
            "texture_detail": "fine woven linen",
            "has_visible_pattern": False,
            "pattern_kind": "micro_weave",
        }
        en = format_fabric_fidelity_en('Image 2 "lino.jpg"', fa, "Lino Arena")
        self.assertIn("beige arena cálido con vetas sutiles marfil", en)
        self.assertIn("DSLR REALISM", en)
        self.assertIn("CGI", en)
        self.assertIn("97%", en)

        svc = AIPromptServiceV9()
        furn = self._make_solid_png((175, 140, 110))
        fab = self._make_solid_png((210, 198, 184))
        r_v9 = svc.build_prompts(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SOFA_REAL",
            furniture_filenames=["sofa.png"],
            furniture_bytes_list=[furn],
            fabric_label="Lino Arena",
            fabric_filename="lino.png",
            fabric_bytes=fab,
            fabric_analysis=fa,
        )
        p_v9 = r_v9["items"][0]["google_ai_studio"]
        self.assertLess(len(p_v9), 2300)
        self.assertIn("DSLR REALISM", p_v9)
        self.assertIn("CGI", p_v9)

        r_v7 = ai_prompt_service_v7.build_prompts(
            mode="material",
            material_mode="fabric_only",
            furniture_name="SOFA_REAL",
            furniture_filenames=["sofa.png"],
            fabric_label="Lino Arena",
            fabric_filename="lino.png",
            fabric_analysis=fa,
        )
        p_v7 = r_v7["items"][0]["google_ai_studio"]
        self.assertIn("PHOTOREALISTIC DSLR TAILORING", p_v7)
        self.assertIn("NEVER CGI", p_v7)



