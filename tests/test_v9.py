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
        self.assertLess(len(p_mat), 1600)
        self.assertIn("GEMINI NANO BANANA 3", p_mat)
        self.assertIn("97%", p_mat)
        self.assertIn("casco", p_mat.lower())
        self.assertIn("#FFFFFF", p_mat)
        self.assertIn("0%", p_mat)
        self.assertNotIn("LIENZO_ESCALA", p_mat)
        self.assertNotIn("196", p_mat)

        res_34 = svc.build_34_izquierda_2054_prompts(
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
        self.assertLess(len(p_34), 2400)
        self.assertIn("FACING TOWARD THE LEFT", p_34)
        self.assertIn("MAIN PROMPT CONTEXT", p_34)
        self.assertIn("Keep matte parota legs", p_34)
        self.assertIn("2054x2054", p_34)
        self.assertIn("0% ground/contact/drop shadows", p_34)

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
            max_len = 3800 if m == "catalogo" else 2500
            for it in r["items"]:
                self.assertLess(len(it["google_ai_studio"]), max_len, f"Prompt too long for mode={m}")
                self.assertIn("GEMINI NANO BANANA 3", it["google_ai_studio"])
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
                self.assertIn("foto", p_cat.lower())
                self.assertIn("NO COLLAGE", p_cat)

        r_cat_orig = svc.build_prompts(
            mode="catalogo",
            furniture_name="SOFA MILAN",
            furniture_filenames=["sofa_milan.jpg"],
            furniture_bytes_list=[raw_furn],
            medidas_texto="220 x 95 x 82 cm",
        )
        self.assertEqual(len(r_cat_orig["items"]), 1)
        self.assertIn("DO NOT modify the furniture's texture", r_cat_orig["items"][0]["google_ai_studio"])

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
