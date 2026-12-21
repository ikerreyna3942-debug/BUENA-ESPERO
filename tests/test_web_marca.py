"""Pruebas unitarias y de contrato para el botón 🌐 Web (Prompts Maestros Web por Marca CREATA — Shopify Broadcast - IT)."""

from __future__ import annotations

import io
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from services.web_marca_prompt_service import (
    CREATA_BRAND_CATALOG,
    WebMarcaPromptService,
    detect_brand_entry,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_png(color: tuple[int, int, int], size: tuple[int, int] = (240, 200)) -> bytes:
    im = Image.new("RGB", size, (255, 255, 255))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((30, 30, size[0] - 30, size[1] - 30), radius=16, fill=color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class TestWebMarcaPromptServiceAndUI(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = WebMarcaPromptService()
        self.photos = [
            ("buro_frontal.png", _make_png((140, 102, 70))),
            ("buro_lateral.png", _make_png((136, 98, 66))),
        ]

    def test_brand_catalog_maps_all_major_brands_correctly(self) -> None:
        self.assertGreaterEqual(len(CREATA_BRAND_CATALOG), 20)
        # Maderas mexicanas -> Prompt 2 + Prompt 7
        barsa = detect_brand_entry("Barsa")
        self.assertEqual(barsa["default_portada"], "prompt_2")
        self.assertEqual(barsa["default_ambiente"], "prompt_7")
        # Tapicería -> Prompt 3 + Prompt 7
        armony = detect_brand_entry("Armony")
        self.assertEqual(armony["default_portada"], "prompt_3")
        # Exterior -> Prompt 5 + Prompt 8 (Terraza Riviera Maya)
        hangkai = detect_brand_entry("Hangkai (Exterior)")
        self.assertEqual(hangkai["default_portada"], "prompt_5")
        self.assertEqual(hangkai["default_ambiente"], "prompt_8")
        # Cristal/Mármol/Metal -> Prompt 6 + Prompt 7
        revica = detect_brand_entry("Revica")
        self.assertEqual(revica["default_portada"], "prompt_6")
        # Auto-detección por SKU
        auto_sk = detect_brand_entry("Auto / Genérico (Creata Living #F2EFEA)", sku_code="SKAPIBELHUM")
        self.assertEqual(auto_sk["brand"], "Skanor")

    def test_generates_creata_living_portada_ambiente_english_and_combo(self) -> None:
        res = self.svc.build_brand_web_prompts(
            self.photos,
            brand_label="Skanor / Skanor Industrias",
            portada_mode="auto",
            size_label="2048×2048 px (1:1 Shopify HD)",
            sku_code="SKAPIBELHUM",
            tipo_mueble="Sillón Belluchi",
            medidas_texto="73 cm frente x 79 cm fondo x 80 cm alto",
            api_key="",
        )
        self.assertEqual(res["brand_name"], "Skanor")
        self.assertEqual(res["bg_hex"], "#F2EFEA")
        self.assertEqual(res["size_px"], "2048x2048")
        self.assertEqual(res["portada_mode"], "prompt_1")
        self.assertEqual(res["ambiente_mode"], "prompt_7")

        # Foto 1 Portada: #F2EFEA + Broadcast encuadre + SKU/medidas
        p1 = res["portada_prompt"]
        self.assertIn("#F2EFEA", p1)
        self.assertIn("RGB 242, 239, 234", p1)
        self.assertIn("2048x2048", p1)
        self.assertIn("Skanor", p1)
        self.assertIn("73 cm frente x 79 cm fondo x 80 cm alto", p1)

        # Foto 2 Ambiente Interior (Prompt 7) — nunca muestra de tela
        p2 = res["ambiente_prompt"]
        self.assertIn("NUNCA generes acercamiento de muestra de tela", p2)
        self.assertIn("lente 50mm", p2)

        # English max fidelity version
        en = res["english_prompt"]
        self.assertIn("#F2EFEA", en)
        self.assertIn("RGB 242, 239, 234", en)
        self.assertIn("20% OFF", en)

        # Combo 1 + 2 + 3 (todas las fotos de golpe con anti-deriva)
        cb = res["combo_prompt"]
        self.assertIn("TODAS LAS FOTOS DE GOLPE (3 IMÁGENES INDEPENDIENTES", cb)
        self.assertIn("FOTO 1 · PORTADA", cb)
        self.assertIn("FOTO 2 · AMBIENTE HOVER", cb)
        self.assertIn("FOTO 3 · ISOMÉTRICO CON MEDIDAS", cb)
        self.assertIn("0% DERIVA", cb)
        self.assertIn("Ancho: 73", cb)
        self.assertIn("Fondo: 79", cb)
        self.assertIn("Altura: 80", cb)

        # Isométrico (PROMPT ISOMÉTRICO 1 con medidas exactas de SKAPIBELHUM desde DATOS GENERAL)
        iso = res["isometric_prompt"]
        self.assertIn("*Tamaño: 2080x2080", iso)
        self.assertIn("*Fondo: Blanco", iso)
        self.assertIn("25% hacia arriba", iso)
        self.assertIn("Ancho: 73", iso)
        self.assertIn("Fondo: 79", iso)
        self.assertIn("Altura: 80", iso)

    def test_creata_muebles_line_uses_pure_white_zero_shadows(self) -> None:
        res = self.svc.build_brand_web_prompts(
            self.photos[:1],
            brand_label="Barsa",
            store_line="creata_muebles",
            tipo_mueble="Portofino silla",
            medidas_texto="59 cm frente x 53 cm fondo x 90 cm alto",
            api_key="",
        )
        self.assertEqual(res["store_line"], "creata_muebles")
        self.assertEqual(res["store_line_name"], "CREATA Muebles")
        self.assertEqual(res["bg_hex"], "#FFFFFF")
        self.assertIn("#FFFFFF", res["portada_prompt"])
        self.assertIn("0% sombras", res["portada_prompt"])
        self.assertIn("STRICTLY 0% shadows", res["english_prompt"])
        self.assertIn("CREATA MUEBLES WEB SHOPIFY", res["combo_prompt"])
        self.assertIn("FOTO 3 · ISOMÉTRICO CON MEDIDAS", res["combo_prompt"])
        self.assertIn("Ancho: 59", res["combo_prompt"])

    def test_outdoor_brand_uses_prompt_5_and_prompt_8_terraza(self) -> None:
        res = self.svc.build_brand_web_prompts(
            self.photos[:1],
            brand_label="Hangkai (Exterior)",
            size_label="1080×1080 px (1:1 Web)",
            tipo_mueble="Sala de terraza teca",
            api_key="",
        )
        self.assertEqual(res["portada_mode"], "prompt_5")
        self.assertEqual(res["ambiente_mode"], "prompt_8")
        self.assertEqual(res["size_px"], "1080x1080")
        self.assertIn("#F2EFEA", res["portada_prompt"])
        self.assertIn("Riviera Maya / Tulum", res["ambiente_prompt"])
        self.assertIn("chukum", res["ambiente_prompt"])

    def test_casa_creata_and_artificial_plant_background_rules(self) -> None:
        res_cc = self.svc.build_brand_web_prompts(
            self.photos[:1],
            brand_label="Artex",
            portada_mode="prompt_4",
            tipo_mueble="Credenza encino",
            api_key="",
        )
        self.assertEqual(res_cc["bg_hex"], "#D8D6D2")
        self.assertIn("#D8D6D2", res_cc["portada_prompt"])
        self.assertIn("#D8D6D2", res_cc["english_prompt"])

        res_plant = self.svc.build_brand_web_prompts(
            self.photos[:1],
            brand_label="CREATA / CREATA muebles (Accesorios)",
            portada_mode="auto",
            tipo_mueble="Planta artificial olivo",
            api_key="",
        )
        self.assertEqual(res_plant["portada_mode"], "prompt_6_plant")
        self.assertEqual(res_plant["bg_hex"], "#FFFFFF")
        self.assertIn("#FFFFFF", res_plant["portada_prompt"])

    def test_optional_fabric_and_wood_swap_supported(self) -> None:
        res = self.svc.build_brand_web_prompts(
            self.photos[:1],
            brand_label="Armony",
            tipo_mueble="Sofá modular",
            fabric_label="Bouclé Ivory",
            fabric_filename="boucle_ivory.jpg",
            fabric_bytes=_make_png((235, 230, 220)),
            wood_label="Parota Natural",
            wood_filename="parota.jpg",
            wood_bytes=_make_png((125, 88, 56)),
            api_key="",
        )
        self.assertTrue(res["has_fabric_change"])
        self.assertTrue(res["has_wood_change"])
        self.assertIn("TODO EL CASCO TAPIZADO", res["portada_prompt"])
        self.assertIn("CAMBIO DE MADERA ACTIVO", res["portada_prompt"])
        self.assertIn("OPTIONAL FABRIC REPLACEMENT ACTIVE", res["english_prompt"])

    def test_main_wiring_packaging_and_zero_credentials(self) -> None:
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"📄 Página"', main_src)
        self.assertIn('"🌐 Web"', main_src)
        self.assertIn('key="btn_pagina_mode"', main_src)
        self.assertIn('key="btn_web_mode"', main_src)
        self.assertIn("from modules.prompt_studio_web_marca import render_prompt_studio_web_marca", main_src)

        spec_src = (REPO_ROOT / "packaging" / "estudio_ia_backend.spec").read_text(encoding="utf-8")
        self.assertIn('"modules.prompt_studio_web_marca"', spec_src)
        self.assertIn('"services.web_marca_prompt_service"', spec_src)

        ui_src = (REPO_ROOT / "modules" / "prompt_studio_web_marca.py").read_text(encoding="utf-8")
        self.assertIn('render_sku_autofill_bar("web_marca", inline_header=True)', ui_src)
        self.assertIn("release_drag_only_uploader_guard()", ui_src)
        self.assertNotIn("inject_drag_only_uploader_guard", ui_src)
        self.assertIn("if use_drive:", ui_src)
        for forbidden in ("GEMINI_API_KEY", "secrets.toml", "api_key_input", "password"):
            self.assertNotIn(forbidden, ui_src)

    def test_safe_static_sku_bridge_export_and_remote_fallback(self) -> None:
        import json
        import os
        import tempfile
        from unittest import mock
        from services.sheets_service import SAFE_SKU_EXPORT_FIELDS, SheetsService

        cfg = (REPO_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("enableStaticServing = true", cfg)
        gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("static/sku_dimensions.json", gitignore)

        svc = object.__new__(SheetsService)
        svc.service = None
        svc._sku_catalog_cache = {}
        svc._sku_catalog_last_sync = 0.0
        svc._sku_catalog_lock = __import__("threading").Lock()

        sample_live = {
            "WH1945": {
                "sku": "WH1945",
                "nombre": "CUADRO TRIPTICO PRIMITIVO 80X80 C/U",
                "tipo_mueble": "CUADRO",
                "medidas": "80 cm frente x 80 cm fondo",
                "frente": "80",
                "fondo": "80",
                "alto": "",
                "diametro": "n/A",
                "precio_publico": "99999",
                "costo": "12345",
                "foto_privada": "https://drive.google.com/secret",
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "sku_dimensions.json"
            self.assertTrue(svc.export_safe_sku_dimensions_static(sample_live, target_path=out_file))
            exported = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertIn("WH1945", exported)
            self.assertEqual(set(exported["WH1945"].keys()), set(SAFE_SKU_EXPORT_FIELDS))
            self.assertNotIn("precio_publico", exported["WH1945"])
            self.assertNotIn("costo", exported["WH1945"])
            self.assertNotIn("foto_privada", exported["WH1945"])
            self.assertEqual(exported["WH1945"]["tipo_mueble"], "CUADRO")
            self.assertEqual(exported["WH1945"]["medidas"], "80 cm frente x 80 cm fondo")

            payload_bytes = out_file.read_bytes()

            class _FakeResp:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return payload_bytes

            clean_env = {k: v for k, v in os.environ.items() if k not in ("RENDER", "DISABLE_REMOTE_SKU_BRIDGE")}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
                    fetched = svc._fetch_sku_catalog_from_remote_bridge()
                    self.assertIsNotNone(fetched)
                    assert fetched is not None
                    self.assertEqual(fetched["WH1945"]["tipo_mueble"], "CUADRO")
                    self.assertEqual(fetched["WH1945"]["frente"], "80")
                    self.assertEqual(fetched["WH1945"]["fondo"], "80")

            with mock.patch.dict(os.environ, {"RENDER": "true"}, clear=False):
                self.assertIsNone(svc._fetch_sku_catalog_from_remote_bridge())
            with mock.patch.dict(os.environ, {"DISABLE_REMOTE_SKU_BRIDGE": "1"}, clear=False):
                self.assertIsNone(svc._fetch_sku_catalog_from_remote_bridge())

            # Simula Render devolviendo 404 (dormido) -> respaldo automático al CDN 24/7
            import urllib.error

            called_urls = []

            def _render_404_then_cdn(req, *a, **kw):
                u = req.full_url if hasattr(req, "full_url") else str(req)
                called_urls.append(u)
                if "onrender.com" in u:
                    raise urllib.error.HTTPError(u, 404, "Not Found", {}, None)
                return _FakeResp()

            with mock.patch.dict(os.environ, clean_env, clear=True):
                with mock.patch("urllib.request.urlopen", side_effect=_render_404_then_cdn):
                    fetched_cdn = svc._fetch_sku_catalog_from_remote_bridge()
                    self.assertIsNotNone(fetched_cdn)
                    assert fetched_cdn is not None
                    self.assertIn("WH1945", fetched_cdn)
                    self.assertEqual(len(called_urls), 2)
                    self.assertIn("onrender.com", called_urls[0])
                    self.assertIn("raw.githubusercontent.com", called_urls[1])

    def test_v9_prompts_always_include_sku_medidas_in_7_vistas_and_extraer(self) -> None:
        from services.ai_prompt_service_v9 import ai_prompt_service_v9

        meds = "52 cm frente x 54 cm fondo x 94 cm alto"
        photo = _make_png((200, 195, 185))
        for mode_id in ("catalogo", "extraer", "hd", "plano"):
            res = ai_prompt_service_v9.build_prompts(
                mode=mode_id,
                furniture_name="CHASILLIOLIRM",
                tipo_mueble="SILLA",
                medidas_texto=meds,
                furniture_filenames=["CHASILLIOLIRM.png"],
                furniture_bytes_list=[photo],
            )
            prompt_txt = res["master_ais"]
            self.assertIn(meds, prompt_txt, f"Mode {mode_id} missing medidas_texto")


if __name__ == "__main__":
    unittest.main()
