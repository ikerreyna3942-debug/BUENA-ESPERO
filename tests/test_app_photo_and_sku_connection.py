"""Tests for:
1) SKU dimensions & MCP connection across ALL versions (ATXMESBLO170 zero-error lookup
   with read-only DATOS GENERAL GViz CSV + 24/7 CDN fallback + Cloud MCP photo merge).
2) New `app` button / preset across ALL versions (V9, V8, V7, V1, Página, Web, Video 360°).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services.app_photo_preset import (
    APP_PHOTO_BUTTON_LABEL,
    APP_PHOTO_MARKER_EN,
    APP_PHOTO_MARKER_ES,
    append_app_photo_directive,
)
from services.sheets_service import SheetsService
from services.ai_prompt_service_v7 import ai_prompt_service_v7
from services.ai_prompt_service_v8 import ai_prompt_service_v8
from services.ai_prompt_service_v9 import AIPromptServiceV9
from services.web_prompt_service import web_prompt_service
from services.web_marca_prompt_service import web_marca_prompt_service
from services.video_prompt_service import video_prompt_service


class _FakeResp:
    def __init__(self, body: str, status: int = 200) -> None:
        self.status = status
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


def _make_sample_gviz_csv() -> str:
    # Header row matching live DATOS GENERAL GViz CSV (col O inserted -> CATEGORIA=16, TIPO DE MUEBLE=25)
    hdr = [""] * 27
    hdr[0] = "SKU"
    hdr[1] = "NOMBRE VIEJO"
    hdr[2] = "SIN EMPAQUE FRENTE"
    hdr[3] = "FONDO"
    hdr[4] = "ALTO"
    hdr[5] = "DIAMETRO"
    hdr[6] = "PISO-ASIENTO"
    hdr[16] = "CATEGORIA"
    hdr[24] = "MODELO"
    hdr[25] = "TIPO DE MUEBLE"
    hdr[26] = "NOMBRE NUEVO"

    row = [""] * 27
    row[0] = "ATXMESBLO170"
    row[1] = "MESA BLONDY CRISTAL ENCINO LACA BELLOTA"
    row[2] = "170"
    row[3] = "110"
    row[4] = "76"
    row[5] = "n/A"
    row[16] = "MESA COMEDOR CRISTAL"
    row[24] = "BLONDY"
    row[25] = "MESA DE COMEDOR"
    row[26] = "MESA DE COMEDOR BLONDY 170X110X76 CM"
    return ",".join(hdr) + "\n" + ",".join(row) + "\n"


class TestSkuConnectionAndAppPhotoPreset(unittest.TestCase):
    def _isolated_sheets(self, tmp_dir: str) -> SheetsService:
        svc = SheetsService()
        svc._sku_disk_cache_path = Path(tmp_dir) / "sku_cache.json"
        svc._sku_dims_ro_disk_path = Path(tmp_dir) / "sku_dims_ro.json"
        svc._sku_catalog_cache = None
        svc._sku_dims_ro_cache = None
        svc._sku_catalog_last_sync = 0.0
        svc._sku_sync_attempted_at = 0.0
        svc._sku_dims_ro_last_sync = 0.0
        svc._sku_dims_ro_attempted_at = 0.0
        return svc

    def test_atxmesblo170_resolves_without_mcp_key_via_readonly_gviz(self) -> None:
        gviz_csv = _make_sample_gviz_csv()

        def _fake_open(req, timeout=15.0, context=None):
            if "gviz/tq" in req.full_url:
                return _FakeResp(gviz_csv, 200)
            return _FakeResp("{}", 404)

        with tempfile.TemporaryDirectory() as td:
            svc = self._isolated_sheets(td)
            clean_env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("FOTOS_MCP_API_KEY", "MCP_API_KEY")
            }
            clean_env["SHEETS_DB_ENABLED"] = "0"
            with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
                "urllib.request.urlopen", side_effect=_fake_open
            ):
                info = svc.get_furniture_by_sku("ATXMESBLO170")

            self.assertIsNotNone(info)
            assert info is not None
            self.assertEqual(info["sku"], "ATXMESBLO170")
            self.assertEqual(info["tipo_mueble"], "MESA DE COMEDOR")
            self.assertEqual(info["col_aa"], "MESA DE COMEDOR BLONDY 170X110X76 CM")
            self.assertEqual(info["medidas"], "170 cm frente x 110 cm fondo x 76 cm alto")
            self.assertEqual(info["frente"], "170")
            self.assertEqual(info["fondo"], "110")
            self.assertEqual(info["alto"], "76")
            self.assertTrue(bool(svc._sku_catalog_cache))

            from modules.sku_banner import build_sku_col_aa_concat
            self.assertEqual(
                build_sku_col_aa_concat("atxmesblo170", info),
                "ATXMESBLO170 MESA DE COMEDOR BLONDY 170X110X76 CM",
            )
            banner_src = (REPO_ROOT / "modules" / "sku_banner.py").read_text(encoding="utf-8")
            self.assertIn("field_sku_col_aa_", banner_src)
            self.assertIn('"sku_col_aa"', banner_src)

    def test_atxmesblo170_merges_mcp_photo_with_readonly_dimensions(self) -> None:
        mcp_csv = (
            "SKU,URL_FOTO,URL_DRIVE\n"
            "ATXMESBLO170,https://fotos-anipa.kevin-reyna.workers.dev/media/atxmesblo170?w=900,"
            "https://drive.google.com/file/d/1AtxMesBlo170DriveId99999/view\n"
        )
        gviz_csv = _make_sample_gviz_csv()

        def _fake_open(req, timeout=15.0, context=None):
            if "/api/v1/catalog/sheet-feed.csv" in req.full_url:
                return _FakeResp(mcp_csv, 200)
            if "gviz/tq" in req.full_url:
                return _FakeResp(gviz_csv, 200)
            return _FakeResp("{}", 404)

        with tempfile.TemporaryDirectory() as td:
            svc = self._isolated_sheets(td)
            with mock.patch.dict(
                os.environ,
                {
                    "FOTOS_MCP_URL": "https://fotos-anipa.kevin-reyna.workers.dev",
                    "FOTOS_MCP_API_KEY": "synthetic_mcp_key_123",
                    "SHEETS_DB_ENABLED": "0",
                },
                clear=False,
            ), mock.patch("urllib.request.urlopen", side_effect=_fake_open):
                info = svc.get_furniture_by_sku("ATXMESBLO170")

            self.assertIsNotNone(info)
            assert info is not None
            self.assertEqual(info["sku"], "ATXMESBLO170")
            self.assertIn("fotos-anipa.kevin-reyna.workers.dev", info["url_foto"])
            self.assertEqual(info["tipo_mueble"], "MESA DE COMEDOR")
            self.assertEqual(info["medidas"], "170 cm frente x 110 cm fondo x 76 cm alto")

    def test_readonly_fallback_to_cdn_when_gviz_unreachable(self) -> None:
        cdn_json = json.dumps(
            {
                "ATXMESBLO170": {
                    "sku": "ATXMESBLO170",
                    "nombre": "MESA BLONDY CRISTAL ENCINO LACA BELLOTA",
                    "tipo_mueble": "MESA DE COMEDOR",
                    "medidas": "170 cm frente x 110 cm fondo x 76 cm alto",
                    "frente": "170",
                    "fondo": "110",
                    "alto": "76",
                    "diametro": "",
                }
            }
        )

        def _fake_open(req, timeout=15.0, context=None):
            if "gviz/tq" in req.full_url:
                raise OSError("network timeout")
            if "sku_dimensions.json" in req.full_url:
                return _FakeResp(cdn_json, 200)
            return _FakeResp("{}", 404)

        with tempfile.TemporaryDirectory() as td:
            svc = self._isolated_sheets(td)
            clean_env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("FOTOS_MCP_API_KEY", "MCP_API_KEY", "RENDER")
            }
            clean_env["SHEETS_DB_ENABLED"] = "0"
            with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
                "urllib.request.urlopen", side_effect=_fake_open
            ):
                info = svc.get_furniture_by_sku("ATXMESBLO170")

            self.assertIsNotNone(info)
            assert info is not None
            self.assertEqual(info["medidas"], "170 cm frente x 110 cm fondo x 76 cm alto")

    def test_app_button_present_across_all_ui_versions(self) -> None:
        self.assertEqual(APP_PHOTO_BUTTON_LABEL, "app")
        ui_contracts = [
            ("modules/prompt_studio_v9.py", "v9_keep_app_photo", "app_photo_mode=bool(app_photo_enabled)"),
            ("modules/prompt_studio_v1.py", "v1_keep_app_photo", "APP_PHOTO_DIRECTIVE_EN"),
            ("modules/prompt_studio_web.py", "web_keep_app_photo", "app_photo_mode=bool(app_photo_web)"),
            ("modules/prompt_studio_web_marca.py", "wm_keep_app_photo", "app_photo_mode=bool(app_photo_wm)"),
            ("modules/prompt_studio_video_360.py", "video360_keep_app_photo", "app_photo_mode=bool(app_photo_vid)"),
        ]
        for rel, state_key, wire_expr in ui_contracts:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("APP_PHOTO_BUTTON_LABEL", src, f"Missing app button label in {rel}")
            self.assertIn(state_key, src, f"Missing {state_key} in {rel}")
            self.assertIn(wire_expr, src, f"Missing {wire_expr} in {rel}")

    def test_app_photo_preset_injects_creata_app_specs_across_all_engines(self) -> None:
        # Idempotency check
        once = append_app_photo_directive("BASE PROMPT", lang="en")
        twice = append_app_photo_directive(once, lang="en")
        self.assertEqual(once, twice)
        self.assertIn("#FFFFFF", once)
        self.assertIn("10–12%", once)
        self.assertIn("2054x2054", once)
        self.assertIn("0% shadows", once.lower())
        self.assertIn("zero contact shadow", once.lower())

        # V9 build_prompts + build_34_derecha_2054_prompts
        v9 = AIPromptServiceV9()
        r_v9_ext = v9.build_prompts(
            mode="extraer",
            furniture_name="ATXMESBLO170",
            furniture_filenames=["atx.jpg"],
            furniture_bytes_list=[b"IMG"],
            medidas_texto="170 cm frente x 110 cm fondo x 76 cm alto",
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_v9_ext["master_ais"])
        self.assertIn("📱 app", r_v9_ext["items"][0]["label"])

        r_v9_34 = v9.build_34_derecha_2054_prompts(
            furniture_name="ATXMESBLO170",
            furniture_filenames=["atx.jpg"],
            furniture_bytes_list=[b"IMG"],
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_v9_34["master_ais"])
        self.assertIn("📱 app", r_v9_34["items"][0]["label"])

        # V8 & V7 engines
        r_v8 = ai_prompt_service_v8.build_prompts(
            mode="extraer",
            furniture_name="ATXMESBLO170",
            furniture_filenames=["atx.jpg"],
            furniture_bytes_list=[b"IMG"],
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_v8["items"][0]["google_ai_studio"])
        self.assertIn("📱 app", r_v8["items"][0]["label"])

        r_v7 = ai_prompt_service_v7.build_prompts(
            mode="extraer",
            furniture_name="ATXMESBLO170",
            furniture_filenames=["atx.jpg"],
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_v7["items"][0]["google_ai_studio"])
        self.assertIn("📱 app", r_v7["items"][0]["label"])

        # Página (WebPromptService)
        fake_ana = [{
            "index": 1,
            "filename": "atx.jpg",
            "detected_view": "frontal",
            "view_label_en": "Front view",
            "view_label_es": "Frontal",
            "furniture_type": "MESA DE COMEDOR",
            "geometry_summary": "Glass top oak dining table",
            "texture_and_material": "Oak & glass",
            "exact_colors": "Warm walnut",
            "used_ai": False,
        }]
        r_pag = web_prompt_service.build_web_pack(
            [("atx.jpg", b"IMG")],
            sku_code="ATXMESBLO170",
            tipo_mueble="MESA DE COMEDOR",
            medidas_texto="170 cm frente x 110 cm fondo x 76 cm alto",
            api_key="",
            precomputed_analyses=fake_ana,
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_pag["master_prompt"])

        # Web por marca (WebMarcaPromptService)
        r_wm = web_marca_prompt_service.build_brand_web_prompts(
            [("atx.jpg", b"IMG")],
            brand_label="Artex",
            sku_code="ATXMESBLO170",
            tipo_mueble="MESA DE COMEDOR",
            medidas_texto="170 cm frente x 110 cm fondo x 76 cm alto",
            api_key="",
            precomputed_analyses=fake_ana,
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_ES, r_wm["portada_prompt"])
        self.assertIn(APP_PHOTO_MARKER_EN, r_wm["english_prompt"])

        # Video 360° (VideoPromptService)
        r_vid = video_prompt_service.build_video_360_prompts(
            [("atx.jpg", b"IMG")],
            sku_code="ATXMESBLO170",
            tipo_mueble="MESA DE COMEDOR",
            medidas_texto="170 cm frente x 110 cm fondo x 76 cm alto",
            api_key="",
            precomputed_analyses=fake_ana,
            app_photo_mode=True,
        )
        self.assertIn(APP_PHOTO_MARKER_EN, r_vid["video_prompt"])
        self.assertIn(APP_PHOTO_MARKER_ES, r_vid["gem_instructions"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
