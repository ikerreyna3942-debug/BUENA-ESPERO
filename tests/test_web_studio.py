"""Pruebas unitarias y de contrato para el botón 🌐 Web (`creatamuebles.com`, 1080×1080 px, 10 entregables)."""

from __future__ import annotations

import io
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from services.web_prompt_service import WEB_TARGET_PX, WebPromptService

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_png(color: tuple[int, int, int], size: tuple[int, int] = (240, 200)) -> bytes:
    im = Image.new("RGB", size, (255, 255, 255))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((30, 30, size[0] - 30, size[1] - 30), radius=16, fill=color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class TestWebPromptServiceAndUI(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = WebPromptService()
        self.photos = [
            ("portofino_frontal.png", _make_png((150, 110, 80))),
            ("portofino_trasera.png", _make_png((145, 106, 76))),
            ("portofino_lateral.png", _make_png((148, 108, 78))),
        ]

    def test_generates_all_8_web_photos_in_exact_order_at_1080x1080_with_anti_drift(self) -> None:
        res = self.svc.build_web_pack(
            self.photos,
            sku_code="BARSILPORPAGC",
            tipo_mueble="Portofino silla parota gloss cotton",
            medidas_texto="59x53x90 cm",
            api_key="",
        )
        self.assertEqual(WEB_TARGET_PX, 1080)
        self.assertEqual(len(res["items"]), 9)  # 8 photos + 1 web description
        self.assertEqual(
            [it["id"] for it in res["items"]],
            [
                "frontal",
                "lateral",
                "tres_cuartos_derecha",
                "tres_cuartos_posterior_derecha",
                "trasera",
                "superior",
                "isometrico",
                "ambiente_web",
                "descripcion_web",
            ],
        )

        by_num = {it["num"]: it["prompt"] for it in res["items"]}

        # 1–6: fondo blanco puro #FFFFFF, 1080x1080, sin modificar textura/color/geometría
        for n in range(1, 7):
            self.assertIn("1080 x 1080 px", by_num[n])
            self.assertIn("#FFFFFF", by_num[n])
            self.assertIn("STRICT ORIGINAL PRESERVATION", by_num[n])

        # Orden exacto: 1 frontal, 2 lateral, 3 3/4 derecha, 4 posterior 3/4 derecha, 5 trasera, 6 arriba
        self.assertIn("STRAIGHT-ON FRONT VIEW", by_num[1])
        self.assertIn("TRUE SIDE PROFILE VIEW", by_num[2])
        self.assertIn("FACING RIGHT", by_num[3])
        self.assertIn("viewer's right", by_num[3])
        self.assertIn("REAR 3/4 VIEW FACING TOWARD THE RIGHT", by_num[4])
        self.assertIn("REAR / BACK VIEW", by_num[5])
        self.assertIn("TOP-DOWN / OVERHEAD VIEW", by_num[6])

        # 7: Isométrico exacto (PROMPT ISOMÉTRICO 1: 2080x2080, 25% arriba, 30% lados, flechas 2 puntas, medidas dinámicas)
        self.assertIn("*Tamaño: 2080x2080", by_num[7])
        self.assertIn("*Fondo: Blanco", by_num[7])
        self.assertIn("25% hacia arriba", by_num[7])
        self.assertIn("espacio a cada lado de 30%", by_num[7])
        self.assertIn("No colocar más de 3 medidas", by_num[7])
        self.assertIn("Ancho: 59", by_num[7])
        self.assertIn("Fondo: 53", by_num[7])
        self.assertIn("Altura: 90", by_num[7])
        self.assertEqual(by_num[7], res["isometric_prompt"])

        # 8: Ambiente estilo creatamuebles.com a 1080x1080
        self.assertIn("EDITORIAL LIFESTYLE AMBIENT", by_num[8])
        self.assertIn("1080 x 1080 px", by_num[8])

        # Prompt maestro compacto anti-alucinación: las 8 fotos en orden exacto + re-anclaje en fotos 4–8
        mp = res["master_prompt"]
        self.assertIn("ALL 8 PHOTOS IN ONE SHOT", mp)
        self.assertIn("ANTI-HALLUCINATION & ZERO-DRIFT PROTOCOL", mp)
        self.assertIn("1080 x 1080 px", mp)
        positions = [
            mp.index("PHOTO 1 — FRONTAL"),
            mp.index("PHOTO 2 — LATERAL"),
            mp.index("PHOTO 3 — POSICIÓN 3/4 MIRANDO A LA DERECHA"),
            mp.index("PHOTO 4 — POSICIÓN POSTERIOR 3/4 MIRANDO A LA DERECHA"),
            mp.index("PHOTO 5 — TRASERA"),
            mp.index("PHOTO 6 — DESDE ARRIBA"),
            mp.index("PHOTO 7 — ISOMÉTRICO"),
            mp.index("PHOTO 8 — AMBIENTE"),
        ]
        self.assertEqual(positions, sorted(positions))
        # Compacto (sin repetir common_header 8 veces)
        self.assertLess(len(mp), 7000)

        # Descripción web estilo CREATA con SKU y medidas
        desc = res["description_web"]
        self.assertIn("Portofino silla parota gloss cotton", desc)
        self.assertIn("59x53x90 cm", desc)
        self.assertIn("BARSILPORPAGC", desc)

    def test_optional_fabric_and_wood_changes_override_original_lock(self) -> None:
        res = self.svc.build_web_pack(
            self.photos[:2],
            tipo_mueble="Portofino silla",
            fabric_label="Gloss Sand",
            fabric_filename="gloss_sand.jpg",
            fabric_bytes=_make_png((210, 200, 185)),
            wood_label="Rosa Morada Natural",
            wood_filename="rosa_morada.jpg",
            wood_bytes=_make_png((130, 92, 62)),
            api_key="",
        )
        self.assertTrue(res["has_fabric_change"])
        self.assertTrue(res["has_wood_change"])
        p1 = res["items"][0]["prompt"]
        self.assertIn("OPTIONAL FABRIC REPLACEMENT ACTIVE", p1)
        self.assertIn("EL CASCO COMPLETO", p1)
        self.assertIn("OPTIONAL WOOD REPLACEMENT ACTIVE", p1)
        self.assertNotIn("STRICT ORIGINAL PRESERVATION", p1)
        self.assertIn("Gloss Sand", res["description_web"])
        self.assertIn("Rosa Morada Natural", res["description_web"])

    def test_sku_and_measurements_omitted_when_not_provided(self) -> None:
        res = self.svc.build_web_pack(
            self.photos[:1],
            sku_code="",
            tipo_mueble="Silla comedor",
            medidas_texto="",
            api_key="",
        )
        self.assertFalse(res["has_measurements"])
        self.assertNotIn("SKU:", res["description_web"])
        self.assertNotIn("Medidas:", res["description_web"])
        self.assertIn("Sin medidas capturadas", res["items"][6]["prompt"])

    def test_main_wiring_packaging_and_zero_credentials(self) -> None:
        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"📄 Página"', main_src)
        self.assertIn('key="btn_pagina_mode"', main_src)
        self.assertIn("from modules.prompt_studio_web import render_prompt_studio_web", main_src)

        spec_src = (REPO_ROOT / "packaging" / "estudio_ia_backend.spec").read_text(encoding="utf-8")
        self.assertIn('"modules.prompt_studio_web"', spec_src)
        self.assertIn('"services.web_prompt_service"', spec_src)

        ui_src = (REPO_ROOT / "modules" / "prompt_studio_web.py").read_text(encoding="utf-8")
        self.assertIn('render_sku_autofill_bar("web", inline_header=True)', ui_src)
        self.assertIn("release_drag_only_uploader_guard()", ui_src)
        self.assertNotIn("inject_drag_only_uploader_guard", ui_src)
        self.assertIn("if use_drive:", ui_src)
        for forbidden in ("GEMINI_API_KEY", "secrets.toml", "api_key_input", "password"):
            self.assertNotIn(forbidden, ui_src)


if __name__ == "__main__":
    unittest.main()
