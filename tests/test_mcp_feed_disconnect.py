"""Stdlib-only unit tests verifying complete disconnection from Base de Datos Generales
and direct catalog feeding + refresh notification via Cloud MCP (fotos-anipa-mcp).
"""

from __future__ import annotations

import ast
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

import services.sheets_service as ss_mod
from services.sheets_service import (
    DEFAULT_FOTOS_MCP_BASE_URL,
    LEGACY_BASE_DATOS_GENERALES_ID,
    SheetsService,
)


class _FakeHttpResponse:
    def __init__(self, body: bytes | str, status: int = 200) -> None:
        self.status = status
        self._body = body.encode("utf-8") if isinstance(body, str) else bytes(body)

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestMcpFeedAndLegacySheetDisconnect(unittest.TestCase):
    def _new_isolated_service(self, tmp_dir: str) -> SheetsService:
        svc = SheetsService()
        svc._sku_disk_cache_path = Path(tmp_dir) / "test_sku_cache.json"
        svc._sku_catalog_cache = None
        svc._sku_catalog_last_sync = 0.0
        svc._sku_sync_attempted_at = 0.0
        svc._fn_catalog = None
        svc._fn_catalogs_by_type = None
        svc._drive_link_cache.clear()
        return svc

    def test_legacy_base_de_datos_generales_id_is_rejected_in_runtime_init_service(self) -> None:
        self.assertEqual(
            LEGACY_BASE_DATOS_GENERALES_ID,
            "1ZCLZppO5AH06Wp2gVuxMoaeX3oJwVHgTjRZ7hlqb6eg",
        )
        blocked_variants = (
            "1ZCLZppO5AH06Wp2gVuxMoaeX3oJwVHgTjRZ7hlqb6eg",
            f"https://docs.google.com/spreadsheets/d/{LEGACY_BASE_DATOS_GENERALES_ID}/edit#gid=0",
        )

        class _FakeSaCreds:
            valid = True
            token = "synthetic_token"

        class _FakeSaModule:
            class Credentials:
                @staticmethod
                def from_service_account_info(info, scopes=None):
                    return _FakeSaCreds()

        fake_sa_json = json.dumps(
            {
                "type": "service_account",
                "client_email": "bot@test-project.iam.gserviceaccount.com",
                "private_key": "synthetic_key_material",
            }
        )

        for legacy_val in blocked_variants:
            built_services: list[str] = []
            svc = SheetsService()
            svc.spreadsheet_id = LEGACY_BASE_DATOS_GENERALES_ID

            def _fake_build_client(service_name: str, version: str, creds):
                built_services.append(f"{service_name}:{version}")
                return object()

            with mock.patch.dict(
                os.environ,
                {
                    "SHEETS_DB_ENABLED": "1",
                    "SPREADSHEET_ID": legacy_val,
                    "GOOGLE_OAUTH_CREDENTIALS_JSON": "",
                    "GOOGLE_CREDENTIALS_JSON": fake_sa_json,
                },
                clear=False,
            ), mock.patch.object(ss_mod, "build", object()), mock.patch.object(
                ss_mod, "service_account", _FakeSaModule
            ), mock.patch.object(
                ss_mod, "_candidate_credential_paths", return_value=[]
            ), mock.patch.object(
                ss_mod, "_read_secret_from_streamlit_silent", return_value=""
            ), mock.patch.object(
                svc, "_build_client", side_effect=_fake_build_client
            ):
                svc._init_service()

            self.assertEqual(svc.spreadsheet_id, "")
            self.assertIsNone(svc.service)
            self.assertIsNotNone(svc.drive_service)
            self.assertEqual(built_services, ["drive:v3"])
            self.assertFalse(svc._can_use_sheets_service())

            # Even if mutated post-init, runtime Sheets access to the legacy ID stays blocked
            svc.spreadsheet_id = LEGACY_BASE_DATOS_GENERALES_ID
            svc.service = object()
            svc._service_from_google_sdk = True
            self.assertFalse(svc._can_use_sheets_service())

    def test_injected_mock_sheets_service_remains_supported_for_unit_tests(self) -> None:
        svc = SheetsService()
        fake_mock_sheets = object()
        svc.service = fake_mock_sheets
        svc._initialized = True
        self.assertTrue(svc._has_injected_mock_sheets_service())
        self.assertTrue(svc._can_use_sheets_service())

        with mock.patch.dict(
            os.environ,
            {
                "SHEETS_DB_ENABLED": "1",
                "SPREADSHEET_ID": LEGACY_BASE_DATOS_GENERALES_ID,
            },
            clear=False,
        ):
            svc._init_service()

        self.assertIs(svc.service, fake_mock_sheets)
        self.assertEqual(svc.spreadsheet_id, "")

    def test_default_mcp_url_and_secret_resolution(self) -> None:
        self.assertEqual(
            DEFAULT_FOTOS_MCP_BASE_URL,
            "https://web-production-16e99775.up.railway.app",
        )
        svc = SheetsService()
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("FOTOS_MCP_BASE_URL", "MCP_BASE_URL", "FOTOS_MCP_API_KEY", "MCP_API_KEY")
        }
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch.object(
            ss_mod, "_read_secret_from_streamlit_silent", return_value=""
        ):
            self.assertEqual(svc._get_mcp_base_url(), "https://web-production-16e99775.up.railway.app")
            self.assertEqual(svc._get_mcp_api_key(), "")
            self.assertFalse(svc._is_mcp_configured())

        def _fake_secrets(key: str) -> str:
            return {
                "MCP_BASE_URL": "https://custom-mcp.up.railway.app/",
                "MCP_API_KEY": "secret_from_streamlit_01",
            }.get(key, "")

        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch.object(
            ss_mod, "_read_secret_from_streamlit_silent", side_effect=_fake_secrets
        ):
            self.assertEqual(svc._get_mcp_base_url(), "https://custom-mcp.up.railway.app")
            self.assertEqual(svc._get_mcp_api_key(), "secret_from_streamlit_01")
            self.assertTrue(svc._is_mcp_configured())

    def test_fetch_sku_catalog_from_mcp_parses_sheet_feed_csv_and_populates_cache(self) -> None:
        csv_body = (
            "\ufeffSKU,URL_FOTO,URL_DRIVE\n"
            "SOFA-001,https://web-production-16e99775.up.railway.app/media/sofa001?w=900,"
            "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view\n"
            "MESA-202,https://lh3.googleusercontent.com/d/1ZyXwVuTsRqPoNmLkJiHgFeDcBa=w900,"
            "https://drive.google.com/file/d/1ZyXwVuTsRqPoNmLkJiHgFeDcBa/view\n"
        )
        captured_requests = []

        def _fake_urlopen(req, timeout=15.0, context=None):
            captured_requests.append(req)
            return _FakeHttpResponse(csv_body, status=200)

        with tempfile.TemporaryDirectory() as tmp_dir:
            svc = self._new_isolated_service(tmp_dir)
            with mock.patch.dict(
                os.environ,
                {
                    "FOTOS_MCP_BASE_URL": DEFAULT_FOTOS_MCP_BASE_URL,
                    "FOTOS_MCP_API_KEY": "mcp_test_key_feed_99",
                    "SHEETS_DB_ENABLED": "0",
                    "SPREADSHEET_ID": LEGACY_BASE_DATOS_GENERALES_ID,
                },
                clear=False,
            ), mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                parsed = svc._fetch_sku_catalog_from_mcp()

            self.assertEqual(len(captured_requests), 1)
            req = captured_requests[0]
            self.assertEqual(
                req.full_url,
                "https://web-production-16e99775.up.railway.app/api/v1/catalog/sheet-feed.csv?w=900",
            )
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.get_header("X-api-key"), "mcp_test_key_feed_99")

            self.assertIsNotNone(parsed)
            self.assertIs(svc._sku_catalog_cache, parsed)
            assert svc._sku_catalog_cache is not None
            self.assertIn("SOFA-001", svc._sku_catalog_cache)
            self.assertIn("MESA-202", svc._sku_catalog_cache)

            sofa = svc._sku_catalog_cache["SOFA-001"]
            self.assertEqual(sofa["sku"], "SOFA-001")
            self.assertEqual(
                sofa["url_foto"],
                "https://web-production-16e99775.up.railway.app/media/sofa001?w=900",
            )
            self.assertEqual(
                sofa["url_drive"],
                "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view",
            )
            self.assertEqual(sofa["drive_id"], "1AbCdEfGhIjKlMnOpQrStUvWxYz")

    def test_load_sku_catalog_cache_and_get_sku_info_feed_from_mcp_with_single_sku_fallback(self) -> None:
        csv_body = (
            "SKU,URL_FOTO,URL_DRIVE\n"
            "SILLA-10,https://web-production-16e99775.up.railway.app/media/silla10?w=900,"
            "https://drive.google.com/file/d/1SillaTenDriveFileId12345/view\n"
        )
        single_sku_json = json.dumps(
            {
                "ok": True,
                "sku": "BANCA-77",
                "nombre": "BANCA ROBLE",
                "tipo_mueble": "BANCA",
                "medidas": "140 cm frente x 45 cm fondo x 46 cm alto",
                "url_foto": "https://web-production-16e99775.up.railway.app/media/banca77?w=900",
                "url_drive": "https://drive.google.com/file/d/1Banca77DriveFileId67890/view",
            }
        )
        seen_urls: list[tuple[str, str, str]] = []

        def _fake_urlopen(req, timeout=15.0, context=None):
            seen_urls.append((req.get_method(), req.full_url, req.get_header("X-api-key") or ""))
            if "/api/v1/catalog/sheet-feed.csv" in req.full_url:
                return _FakeHttpResponse(csv_body, status=200)
            if "/api/v1/catalog/sku/BANCA-77" in req.full_url:
                return _FakeHttpResponse(single_sku_json, status=200)
            return _FakeHttpResponse('{"found": false}', status=404)

        with tempfile.TemporaryDirectory() as tmp_dir:
            svc = self._new_isolated_service(tmp_dir)
            with mock.patch.dict(
                os.environ,
                {
                    "MCP_BASE_URL": DEFAULT_FOTOS_MCP_BASE_URL,
                    "MCP_API_KEY": "mcp_live_lookup_key",
                    "SHEETS_DB_ENABLED": "0",
                },
                clear=False,
            ), mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                silla = svc.get_sku_info("silla-10")
                self.assertIsNotNone(silla)
                assert silla is not None
                self.assertEqual(silla["sku"], "SILLA-10")
                self.assertEqual(
                    svc.buscar_link_drive_inteligente("SILLA-10", tipo="MUEBLE"),
                    "https://drive.google.com/file/d/1SillaTenDriveFileId12345/view",
                )

                banca = svc.get_furniture_by_sku("banca-77")
                self.assertIsNotNone(banca)
                assert banca is not None
                self.assertEqual(banca["sku"], "BANCA-77")
                self.assertEqual(banca["tipo_mueble"], "BANCA")
                self.assertEqual(
                    banca["url_drive"],
                    "https://drive.google.com/file/d/1Banca77DriveFileId67890/view",
                )

            self.assertEqual(len(seen_urls), 2)
            self.assertIn("/api/v1/catalog/sheet-feed.csv?w=900", seen_urls[0][1])
            self.assertEqual(seen_urls[0][2], "mcp_live_lookup_key")
            self.assertIn("/api/v1/catalog/sku/BANCA-77", seen_urls[1][1])
            self.assertEqual(seen_urls[1][2], "mcp_live_lookup_key")

    def test_notify_mcp_catalog_refresh_posts_with_x_api_key_and_clears_cache(self) -> None:
        captured = []

        def _fake_urlopen(req, timeout=12.0, context=None):
            captured.append(req)
            return _FakeHttpResponse('{"ok": true, "status": "refreshed"}', status=200)

        with tempfile.TemporaryDirectory() as tmp_dir:
            svc = self._new_isolated_service(tmp_dir)
            svc._sku_catalog_cache = {"OLD-SKU": {"sku": "OLD-SKU"}}
            svc._sku_catalog_last_sync = 12345.0

            with mock.patch.dict(
                os.environ,
                {
                    "FOTOS_MCP_BASE_URL": "https://web-production-16e99775.up.railway.app/",
                    "FOTOS_MCP_API_KEY": "mcp_refresh_token_123",
                },
                clear=False,
            ), mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                result = svc.notify_mcp_catalog_refresh()

            self.assertTrue(result.get("ok"))
            self.assertEqual(len(captured), 1)
            req = captured[0]
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(
                req.full_url,
                "https://web-production-16e99775.up.railway.app/api/v1/catalog/refresh",
            )
            self.assertEqual(req.get_header("X-api-key"), "mcp_refresh_token_123")
            self.assertIsNone(svc._sku_catalog_cache)
            self.assertEqual(svc._sku_catalog_last_sync, 0.0)

    def test_alta_fotos_hub_and_config_files_have_zero_legacy_sheet_or_credential_widgets(self) -> None:
        alta_src = (REPO_ROOT / "modules" / "alta_fotos_hub.py").read_text(encoding="utf-8")
        self.assertIn("sheets_service.notify_mcp_catalog_refresh()", alta_src)
        self.assertNotIn("register_in_fotos_normalizadas", alta_src)
        self.assertNotIn(LEGACY_BASE_DATOS_GENERALES_ID, alta_src)

        tree = ast.parse(alta_src, filename="modules/alta_fotos_hub.py")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("text_input", "text_area", "file_uploader"):
                    call_src = ast.unparse(node).lower()
                    for bad in ("api_key", "mcp_api", "oauth", "credentials", "token", "secret", "password"):
                        self.assertNotIn(bad, call_src)

        for rel in ("main.py", "render.yaml", "STREAMLIT_CLOUD_DEPLOY.md", ".env.example"):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn(LEGACY_BASE_DATOS_GENERALES_ID, content, f"Legacy spreadsheet ID leaked in {rel}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
