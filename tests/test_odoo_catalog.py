import ast
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class _DummyCtx:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _ensure_streamlit_stub():
    if "streamlit" in sys.modules:
        return sys.modules["streamlit"]

    st = types.ModuleType("streamlit")
    st.session_state = {}
    st.secrets = {}
    st.set_page_config = lambda **kw: None
    st.markdown = lambda *a, **kw: None
    st.caption = lambda *a, **kw: None
    st.info = lambda *a, **kw: None
    st.success = lambda *a, **kw: None
    st.warning = lambda *a, **kw: None
    st.error = lambda *a, **kw: None
    st.toast = lambda *a, **kw: None
    st.rerun = lambda *a, **kw: None
    st.spinner = lambda *a, **kw: _DummyCtx()
    st.container = lambda *a, **kw: _DummyCtx()
    st.expander = lambda *a, **kw: _DummyCtx()

    def _columns(spec, **kw):
        n = spec if isinstance(spec, int) else len(spec)
        return [_DummyCtx() for _ in range(n)]

    st.columns = _columns
    st.tabs = lambda labels, **kw: [_DummyCtx() for _ in labels]

    def _selectbox(label, options, index=0, key=None, **kw):
        opts = list(options)
        if key and key in st.session_state and st.session_state[key] in opts:
            return st.session_state[key]
        val = opts[index] if opts else None
        if key is not None:
            st.session_state[key] = val
        return val

    def _text_input(label, value="", key=None, **kw):
        if key and key in st.session_state:
            return st.session_state[key]
        if key is not None:
            st.session_state[key] = value
        return value

    def _checkbox(label, value=False, key=None, **kw):
        if key and key in st.session_state:
            return st.session_state[key]
        if key is not None:
            st.session_state[key] = value
        return value

    st.selectbox = _selectbox
    st.text_input = _text_input
    st.text_area = _text_input
    st.checkbox = _checkbox
    st.button = lambda *a, **kw: False
    st.file_uploader = lambda *a, **kw: None
    st.fragment = lambda *a, **kw: (lambda fn: fn)

    comp_pkg = types.ModuleType("streamlit.components")
    comp_v1 = types.ModuleType("streamlit.components.v1")
    comp_v1.html = lambda *a, **kw: None
    comp_v1.iframe = lambda *a, **kw: None
    comp_pkg.v1 = comp_v1
    st.components = comp_pkg

    sys.modules["streamlit"] = st
    sys.modules["streamlit.components"] = comp_pkg
    sys.modules["streamlit.components.v1"] = comp_v1
    return st


st = _ensure_streamlit_stub()

from services import sheets_service as ss_mod  # noqa: E402
from services.sheets_service import (  # noqa: E402
    BUZON_DRIVE_ID,
    DATOS_GENERAL_ALLOWED_COLS,
    DATOS_GENERAL_LOCKED_COLS,
    FOTOS_FINAL_DRIVE_ID,
    FOTOS_NORM_LOCKED_COLS,
    RENDER_DRIVE_ID,
    SUBIR_DRIVE_ID,
    SheetsService,
    determinar_subcarpeta_destino_mueble,
    extract_document_specs_ia,
    sanitize_sheet_cell,
    validate_https_url,
)
from modules import odoo_catalog as oc_mod  # noqa: E402
from modules.odoo_catalog import (  # noqa: E402
    MODE_CREATE,
    MODE_EDIT,
    _clear_odoo_form,
    _empty_draft,
    _merge_extracted_into_draft,
    _product_missing_measures,
    calc_m3,
    compute_catalog_kpis,
    filter_catalog_products,
    format_medidas_concat,
    render_odoo_catalog,
)


def _make_sample_png(width: int = 80, height: int = 60, color=(40, 110, 180)) -> bytes:
    im = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class _FakeExec:
    def __init__(self, payload=None, error=None):
        self._payload = payload
        self._error = error

    def execute(self):
        if self._error is not None:
            raise self._error
        return self._payload


class _MockSheetsValues:
    def __init__(self, rows=None, batch_calls=None, get_map=None):
        self._rows = rows if rows is not None else []
        self._batch_calls = batch_calls if batch_calls is not None else []
        self._get_map = get_map or {}

    def get(self, spreadsheetId=None, range=None, **kw):
        if range in self._get_map:
            return _FakeExec({"values": self._get_map[range]})
        return _FakeExec({"values": self._rows})

    def batchUpdate(self, spreadsheetId=None, body=None, **kw):
        self._batch_calls.append({"spreadsheetId": spreadsheetId, "body": body})
        return _FakeExec({"totalUpdatedCells": len((body or {}).get("data", []))})


class _MockSheetsService:
    def __init__(self, rows=None, batch_calls=None, get_map=None):
        self._values = _MockSheetsValues(rows=rows, batch_calls=batch_calls, get_map=get_map)

    def spreadsheets(self):
        values_obj = self._values

        class _Sp:
            def values(self_sp):
                return values_obj

        return _Sp()


class _MockDriveFiles:
    def __init__(
        self,
        *,
        trashed_ids=None,
        fail_copy=False,
        fail_create=False,
        created_uploads=None,
        list_queries=None,
        copy_calls=None,
    ):
        self.trashed_ids = set(trashed_ids or [])
        self.fail_copy = fail_copy
        self.fail_create = fail_create
        self.created_uploads = created_uploads if created_uploads is not None else []
        self.list_queries = list_queries if list_queries is not None else []
        self.copy_calls = copy_calls if copy_calls is not None else []
        self._seq = 0

    def get(self, fileId=None, fields=None, **kw):
        return _FakeExec({
            "id": fileId,
            "name": f"folder_{fileId}",
            "trashed": fileId in self.trashed_ids,
        })

    def list(self, q=None, **kw):
        self.list_queries.append(q or "")
        return _FakeExec({"files": []})

    def create(self, body=None, media_body=None, fields=None, **kw):
        if self.fail_create:
            return _FakeExec(error=RuntimeError("Drive create failed: quota exceeded"))
        self._seq += 1
        fid = f"drv_created_{self._seq}"
        payload_bytes = b""
        if media_body is not None:
            if hasattr(media_body, "getvalue"):
                payload_bytes = media_body.getvalue()
            elif hasattr(media_body, "_fd") and hasattr(media_body._fd, "getvalue"):
                payload_bytes = media_body._fd.getvalue()
        self.created_uploads.append({
            "id": fid,
            "body": body,
            "bytes": payload_bytes,
        })
        return _FakeExec({
            "id": fid,
            "name": (body or {}).get("name", ""),
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view?usp=sharing",
        })

    def copy(self, fileId=None, body=None, **kw):
        self.copy_calls.append({"fileId": fileId, "body": body})
        if self.fail_copy:
            return _FakeExec(error=RuntimeError("Drive copy permission denied"))
        self._seq += 1
        fid = f"drv_copied_{self._seq}"
        return _FakeExec({
            "id": fid,
            "name": (body or {}).get("name", ""),
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view?usp=sharing",
        })

    def update(self, fileId=None, **kw):
        return _FakeExec({
            "id": fileId,
            "webViewLink": f"https://drive.google.com/file/d/{fileId}/view?usp=sharing",
        })


class _MockDriveService:
    def __init__(self, files_api: _MockDriveFiles):
        self._files = files_api

    def files(self):
        return self._files

    def permissions(self):
        class _Perms:
            def list(self_p, **kw):
                return _FakeExec({"permissions": [{"type": "anyone", "role": "reader"}]})

            def create(self_p, **kw):
                return _FakeExec({"id": "perm_anyone"})

        return _Perms()


def _new_test_sheets_service(mock_sheets=None, mock_drive=None) -> SheetsService:
    svc = SheetsService()
    svc.service = mock_sheets
    svc.drive_service = mock_drive
    svc._initialized = True
    svc._sheet_name_datos_general = "DATOS GENERAL"
    svc._sheet_name_fotos_norm = "FOTOS NORMALIZADAS"
    svc.ensure_connected = lambda: (svc.service is not None or svc.drive_service is not None)
    return svc


class TestPureCatalogHelpers(unittest.TestCase):
    def test_calc_m3_valid_and_edge_cases(self) -> None:
        self.assertEqual(calc_m3(100, 100, 100), "1.0000")
        self.assertEqual(calc_m3("220,5", "95", "80"), "1.6758")
        self.assertEqual(calc_m3(0, 100, 100), "")
        self.assertEqual(calc_m3(-10, 100, 100), "")
        self.assertEqual(calc_m3("", 100, 100), "")
        self.assertEqual(calc_m3("abc", "90", "80"), "")

    def test_format_medidas_concat(self) -> None:
        self.assertEqual(format_medidas_concat("120", "60", "75", "n/A"), "120X60X75 CM")
        self.assertEqual(format_medidas_concat("120", "60", "75", "110"), "110 CM DIAM")
        self.assertEqual(format_medidas_concat("120", "60", "", "0"), "120X60 CM")
        self.assertEqual(format_medidas_concat("120", "80", "75", "0,0"), "120X80X75 CM")
        self.assertEqual(format_medidas_concat("120", "80", "75", "0,00"), "120X80X75 CM")
        self.assertEqual(format_medidas_concat("120", "80", "75", "0.00"), "120X80X75 CM")
        self.assertEqual(format_medidas_concat("", "", "", "n/A", fallback="90X90 CM"), "90X90 CM")

    def test_empty_diam_decimal_comma_and_accent_insensitive_search(self) -> None:
        self.assertTrue(_product_missing_measures({"sin_empaque": {"frente": "", "diametro": "0,0"}}))
        self.assertTrue(_product_missing_measures({"sin_empaque": {"frente": "", "diametro": "0,00"}}))
        self.assertTrue(_product_missing_measures({"sin_empaque": {"frente": "", "diametro": "0.0"}}))
        self.assertFalse(_product_missing_measures({"sin_empaque": {"frente": "", "diametro": "80,5"}}))

        accented = [
            {
                "fila": 4,
                "sku": "SOF-004",
                "nombre_viejo": "SOFÁ MILÁN GRIS",
                "nombre_nuevo": "SILLÓN ÓVALO",
                "modelo": "MILÁN",
                "proveedor": "DISEÑO MX",
                "tiene_fotos": False,
                "sin_empaque": {"frente": "200", "diametro": "0,0"},
            }
        ]
        self.assertEqual([p["fila"] for p in filter_catalog_products(accented, "Todos", "sofa milan 4")], [4])
        self.assertEqual([p["fila"] for p in filter_catalog_products(accented, "Todos", "sofá milán 4")], [4])
        self.assertEqual([p["fila"] for p in filter_catalog_products(accented, "Todos", "sillon ovalo diseno")], [4])

    def test_compute_kpis_and_filter_all_modes_and_multitoken(self) -> None:
        sample = [
            {
                "fila": 4,
                "sku": "SOF-001",
                "nombre_viejo": "SOFA MILAN GRIS",
                "nombre_nuevo": "SOFA MILAN",
                "modelo": "MILAN",
                "proveedor": "CREATA",
                "tiene_fotos": False,
                "sin_empaque": {"frente": "220", "diametro": "n/A"},
            },
            {
                "fila": 5,
                "sku": "MES-002",
                "nombre_viejo": "MESA CENTRO PAROTA",
                "nombre_nuevo": "MESA PAROTA",
                "modelo": "PAROTA",
                "proveedor": "MADERAS MX",
                "tiene_fotos": True,
                "sin_empaque": {"frente": "", "diametro": "n/A"},
            },
            {
                "fila": 6,
                "sku": "ESP-003",
                "nombre_viejo": "ESPEJO REDONDO ORO",
                "nombre_nuevo": "ESPEJO ORO",
                "modelo": "AURA",
                "proveedor": "DECO",
                "tiene_fotos": False,
                "sin_empaque": {"frente": "", "diametro": "80"},
            },
        ]
        kpis = compute_catalog_kpis(sample)
        self.assertEqual(kpis["total"], 3)
        self.assertEqual(kpis["pendientes"], 2)
        self.assertEqual(kpis["sin_fotos"], 2)
        self.assertEqual(kpis["con_fotos"], 1)
        self.assertEqual(kpis["completos"], 1)
        self.assertEqual(kpis["sin_medidas"], 1)

        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Pendientes")], [4, 6])
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Sin Fotos")], [4, 6])
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Todos")], [4, 5, 6])
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Con Fotos")], [5])
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Sin Medidas")], [5])
        # Multi-token search across proveedor + sku + fila
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Todos", "milan creata 4")], [4])
        self.assertEqual([p["fila"] for p in filter_catalog_products(sample, "Todos", "parota maderas")], [5])
        self.assertEqual(filter_catalog_products(sample, "Todos", "milan deco"), [])


class TestRoutingAndSanitization(unittest.TestCase):
    def test_determinar_subcarpeta_all_9_rules_and_accesorios_spelling(self) -> None:
        cases = [
            (("COMEDORES", "MESA DE COMEDOR", "ROMA"), "FOTOS MUEBLES/FOTOS COMEDORES"),
            (("SALAS", "SOFÁ CAMA", "NUBE"), "FOTOS MUEBLES/FOTOS SOFÁ CAMA Y FUTTONES"),
            (("DECORATIVO", "ESPEJO", "AURA"), "FOTOS ACCESORIOS Y ESPEJOS/ACCESORIOS"),
            (("ACCESORIO", "LÁMPARA", "LUZ"), "FOTOS ACCESORIOS Y ESPEJOS/ACCESORIOS"),
            (("SALAS", "SOFÁ", "MILAN"), "FOTOS MUEBLES/FOTOS SALAS"),
            (("RECÁMARAS", "BURÓ", "LUNA"), "FOTOS MUEBLES/FOTOS RECAMARAS"),
            (("MESAS", "MESA DE CENTRO", "SOL"), "FOTOS MUEBLES/FOTOS MESA DE CENTRO"),
            (("MESAS", "MESA LATERAL", "RIO"), "FOTOS MUEBLES/FOTOS MESA LATERALES"),
            (("ASIENTOS", "SILLÓN OCASIONAL", "VELA"), "FOTOS MUEBLES/FOTOS SILLONES"),
            (("OFICINA", "ESCRITORIO", "WORK"), "FOTOS MUEBLES/FOTOS DE AUXILIARES"),
            (("VARIOS", "PIEZA ESPECIAL", "XYZ"), "OTROS"),
        ]
        for args, expected in cases:
            got = determinar_subcarpeta_destino_mueble(*args)
            self.assertEqual(got, expected, f"Failed routing for {args}")
            self.assertNotIn("ACESSORIOS", got)

    def test_sanitize_sheet_cell(self) -> None:
        self.assertEqual(sanitize_sheet_cell("=SUM(A1:A5)"), "'=SUM(A1:A5)")
        self.assertEqual(sanitize_sheet_cell("+1+1"), "'+1+1")
        self.assertEqual(sanitize_sheet_cell("@SUM(1,2)"), "'@SUM(1,2)")
        self.assertEqual(sanitize_sheet_cell("\t=1"), "'\t=1")
        self.assertEqual(sanitize_sheet_cell("\r+1"), "'\r+1")
        self.assertEqual(sanitize_sheet_cell("-cmd|' /C calc'!A0"), "'-cmd|' /C calc'!A0")
        self.assertEqual(sanitize_sheet_cell('-HYPERLINK("https://evil.test")'), '\'-HYPERLINK("https://evil.test")')
        self.assertEqual(sanitize_sheet_cell("-foo"), "'-foo")
        # Valid negative finite numbers remain unescaped
        self.assertEqual(sanitize_sheet_cell("-5"), "-5")
        self.assertEqual(sanitize_sheet_cell("-12.5"), "-12.5")
        self.assertEqual(sanitize_sheet_cell(42), 42)
        self.assertEqual(sanitize_sheet_cell(3.14), 3.14)
        self.assertEqual(sanitize_sheet_cell(float("nan")), "")
        self.assertEqual(sanitize_sheet_cell(float("inf")), "")
        self.assertEqual(sanitize_sheet_cell(None), "")
        self.assertEqual(sanitize_sheet_cell("SOFA NORTE"), "SOFA NORTE")

    def test_validate_https_url(self) -> None:
        ok, clean, err = validate_https_url("https://drive.google.com/file/d/abc123/view")
        self.assertTrue(ok)
        self.assertEqual(clean, "https://drive.google.com/file/d/abc123/view")
        self.assertEqual(err, "")

        ok_empty, clean_empty, _ = validate_https_url("")
        self.assertTrue(ok_empty)
        self.assertEqual(clean_empty, "")

        for bad in (
            "http://insecure.example.com/a.png",
            "javascript:alert(1)",
            "data:image/png;base64,AAAA",
            "file:///etc/passwd",
            '=HYPERLINK("https://x.test","click")',
            "+https://example.com",
            "https://example.com/has space.png",
            "\thttps://example.com/tab.png",
            "\rhttps://example.com/cr.png",
            "\nhttps://example.com/lf.png",
            "https://example.com/trailing.png\n",
        ):
            is_ok, _, msg = validate_https_url(bad)
            self.assertFalse(is_ok, f"Should reject bad URL: {bad!r}")
            self.assertTrue(bool(msg))


class TestSheetsSafeCrudAndFotosNormalizadas(unittest.TestCase):
    def _extract_col(self, a1_range: str) -> str:
        m = re.search(r"!([A-Z]+)\d+$", a1_range)
        self.assertIsNotNone(m, f"Unexpected A1 range: {a1_range}")
        return m.group(1)

    def _extract_row(self, a1_range: str) -> int:
        m = re.search(r"![A-Z]+(\d+)$", a1_range)
        self.assertIsNotNone(m, f"Unexpected A1 range: {a1_range}")
        return int(m.group(1))

    def test_update_product_row_safe_guards_sanitization_and_unlink(self) -> None:
        batch_calls = []
        svc = _new_test_sheets_service(mock_sheets=_MockSheetsService(batch_calls=batch_calls))

        # Row <= 3, bool, non-int blocked
        for bad_row in (0, 1, 2, 3, -4, True, False, "4"):
            res = svc.update_product_row_safe(bad_row, {"categoria": "SALAS"})
            self.assertFalse(res.get("ok"), f"Row {bad_row!r} must be rejected")
        self.assertEqual(len(batch_calls), 0)

        # Invalid link rejected BEFORE batchUpdate
        bad_url_res = svc.update_product_row_safe(
            5,
            {
                "fotos": {
                    "mueble_nombre": "SOFA_1",
                    "mueble_link": "javascript:alert(1)",
                }
            },
        )
        self.assertFalse(bad_url_res.get("ok"))
        self.assertTrue(bad_url_res.get("invalid_link"))
        self.assertEqual(len(batch_calls), 0)

        # Valid update with formula payloads + explicit clear_mueble & clear_tela
        res_ok = svc.update_product_row_safe(
            6,
            {
                "sku": "=IMPORTXML()",
                "categoria": "+SALAS",
                "modelo": "  milan   plus ",
                "tipo_mueble": "@SOFA",
                "nombre_nuevo": "sofa   milan",
                "bultos": "2   bultos",
                "sin_empaque": {"frente": "200", "fondo": "-5", "alto": "-cmd|calc", "diametro": ""},
                "con_empaque": {"frente": "210", "metro_cubico": "1.5000"},
                "clear_mueble": True,
                "fotos": {
                    "clear_tela": True,
                    "madera_nombre": "parota.jpg",
                    "madera_link": "https://drive.google.com/file/d/mad123/view",
                },
            },
        )
        self.assertTrue(res_ok.get("ok"))
        self.assertEqual(res_ok.get("fila"), 6)
        self.assertEqual(len(batch_calls), 1)
        written = {
            self._extract_col(item["range"]): item["values"][0][0]
            for item in batch_calls[0]["body"]["data"]
        }
        for col in written:
            self.assertIn(col, DATOS_GENERAL_ALLOWED_COLS)
            self.assertNotIn(col, DATOS_GENERAL_LOCKED_COLS)
        for item in batch_calls[0]["body"]["data"]:
            self.assertEqual(self._extract_row(item["range"]), 6)

        self.assertEqual(written["A"], "'=IMPORTXML()")
        self.assertEqual(written["P"], "'+SALAS")
        self.assertEqual(written["X"], "MILAN PLUS")
        self.assertEqual(written["Y"], "'@SOFA")
        self.assertEqual(written["Z"], "SOFA MILAN")
        self.assertEqual(written["AM"], "2 BULTOS")
        self.assertEqual(written["D"], "-5")
        self.assertEqual(written["E"], "'-cmd|calc")
        self.assertEqual(written["F"], "n/A")
        # Unlink cleared BOTH name & link columns
        self.assertEqual(written["AA"], "")
        self.assertEqual(written["AC"], "")
        self.assertEqual(written["AD"], "")
        self.assertEqual(written["AF"], "")
        # Madera written cleanly
        self.assertEqual(written["AG"], "PAROTA")
        self.assertEqual(written["AI"], "https://drive.google.com/file/d/mad123/view")

    def test_append_new_product_row_safe_uniqueness_empty_slot_and_locks(self) -> None:
        batch_calls = []
        existing_ab = [
            ["SKU-100", "SOFA EXISTENTE"],   # Row 4
            ["", ""],                        # Row 5 (first empty gap >= 4!)
            ["SKU-200", "MESA EXISTENTE"],   # Row 6
        ]
        svc = _new_test_sheets_service(
            mock_sheets=_MockSheetsService(
                batch_calls=batch_calls,
                get_map={"'DATOS GENERAL'!A4:B": existing_ab},
            )
        )

        # Empty SKU rejected
        res_empty = svc.append_new_product_row_safe("   ", {})
        self.assertFalse(res_empty.get("ok"))

        # Case-insensitive duplicate SKU rejected
        res_dup = svc.append_new_product_row_safe("sku-100", {"categoria": "SALAS"})
        self.assertFalse(res_dup.get("ok"))
        self.assertTrue(res_dup.get("duplicate_sku"))
        self.assertEqual(len(batch_calls), 0)

        # Invalid URL rejected before write
        res_bad_url = svc.append_new_product_row_safe(
            "SKU-300",
            {"fotos": {"mueble_nombre": "M300", "mueble_link": "http://bad.test/a.jpg"}},
        )
        self.assertFalse(res_bad_url.get("ok"))
        self.assertEqual(len(batch_calls), 0)

        # Valid create lands on first empty row (Row 5 >= 4), defaults diametro='n/A' and bultos='1 BULTO'
        res_new = svc.append_new_product_row_safe(
            "SKU-300",
            {
                "categoria": "COMEDORES",
                "modelo": "  roma ",
                "tipo_mueble": "MESA",
                "nombre_nuevo": "mesa roma",
                "sin_empaque": {"frente": "180", "fondo": "90", "alto": "76"},
            },
        )
        self.assertTrue(res_new.get("ok"))
        self.assertEqual(res_new.get("fila"), 5)
        self.assertEqual(res_new.get("sku"), "SKU-300")
        self.assertEqual(len(batch_calls), 1)
        written = {}
        for item in batch_calls[0]["body"]["data"]:
            self.assertEqual(self._extract_row(item["range"]), 5)
            col = self._extract_col(item["range"])
            self.assertIn(col, DATOS_GENERAL_ALLOWED_COLS)
            self.assertNotIn(col, DATOS_GENERAL_LOCKED_COLS)
            written[col] = item["values"][0][0]
        self.assertEqual(written["A"], "SKU-300")
        self.assertEqual(written["F"], "n/A")
        self.assertEqual(written["AM"], "1 BULTO")
        self.assertEqual(written["X"], "ROMA")

    def test_register_many_in_fotos_normalizadas_sanitizes_and_validates(self) -> None:
        batch_calls = []
        svc = _new_test_sheets_service(
            mock_sheets=_MockSheetsService(rows=[], batch_calls=batch_calls)
        )

        # Bad link rejected before write
        bad = svc.register_many_in_fotos_normalizadas([
            {"tipo": "MUEBLE", "nombre": "SILLON_1", "link": "javascript:void(0)"},
        ])
        self.assertFalse(bad.get("ok"))
        self.assertTrue(bad.get("invalid_link"))
        self.assertEqual(len(batch_calls), 0)

        # Formula-injected name sanitized, locked cols C/G/K/O untouched
        ok = svc.register_many_in_fotos_normalizadas([
            {"tipo": "MUEBLE", "nombre": "=CMD()", "link": "https://drive.google.com/file/d/f1/view"},
            {"tipo": "TELA", "nombre": "BOUCLE", "link": "https://drive.google.com/file/d/f2/view"},
        ])
        self.assertTrue(ok.get("ok"))
        self.assertEqual(ok.get("registered"), 2)
        self.assertEqual(len(batch_calls), 1)
        data = batch_calls[0]["body"]["data"]
        cols_written = {self._extract_col(it["range"]) for it in data}
        self.assertTrue(cols_written.isdisjoint(FOTOS_NORM_LOCKED_COLS))
        for it in data:
            self.assertGreaterEqual(self._extract_row(it["range"]), 4)
        vals = {it["range"]: it["values"][0][0] for it in data}
        self.assertEqual(vals["'FOTOS NORMALIZADAS'!B4"], "'=CMD()")
        self.assertEqual(vals["'FOTOS NORMALIZADAS'!D4"], "https://drive.google.com/file/d/f1/view")

    def test_control_char_urls_rejected_in_sheets_write_paths(self) -> None:
        batch_calls = []
        svc = _new_test_sheets_service(mock_sheets=_MockSheetsService(rows=[], batch_calls=batch_calls))

        for bad_ctrl_url in (
            "\thttps://drive.google.com/file/d/123456789012345678/view",
            "\nhttps://drive.google.com/file/d/123456789012345678/view",
            "\rhttps://drive.google.com/file/d/123456789012345678/view",
        ):
            res_u1 = svc.update_product_row_safe(
                4,
                {"fotos": {"mueble_nombre": "M1", "mueble_link": bad_ctrl_url}},
            )
            self.assertFalse(res_u1.get("ok"), f"Must reject {bad_ctrl_url!r}")
            self.assertTrue(res_u1.get("invalid_link"))

            res_u2 = svc.update_product_row_safe(
                4,
                {"fotos": {"mueble_link": bad_ctrl_url}},
            )
            self.assertFalse(res_u2.get("ok"), f"Must reject link-only {bad_ctrl_url!r}")
            self.assertTrue(res_u2.get("invalid_link"))

            res_fn = svc.register_many_in_fotos_normalizadas([
                {"tipo": "MUEBLE", "nombre": "M1", "link": bad_ctrl_url},
            ])
            self.assertFalse(res_fn.get("ok"), f"Must reject in FOTOS NORMALIZADAS: {bad_ctrl_url!r}")
            self.assertTrue(res_fn.get("invalid_link"))

        self.assertEqual(len(batch_calls), 0)

    def test_local_cache_preserves_photos_and_avoids_clear_key_pollution(self) -> None:
        batch_calls = []
        svc = _new_test_sheets_service(mock_sheets=_MockSheetsService(batch_calls=batch_calls))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_svc_file = tmp_path / "services" / "sheets_service.py"
            fake_svc_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file = tmp_path / "datos_general_cache.json"
            seed = [
                {
                    "fila": 4,
                    "sku": "SOF-100",
                    "categoria": "VIEJA",
                    "tiene_fotos": True,
                    "sin_empaque": {"frente": "200", "diametro": "n/A"},
                    "con_empaque": {},
                    "fotos": {
                        "mueble_nombre": "M1",
                        "mueble_link": "https://drive.google.com/file/d/111111111111111111/view",
                        "tela_nombre": "",
                        "tela_link": "",
                    },
                }
            ]
            cache_file.write_text(json.dumps(seed), encoding="utf-8")

            with mock.patch.object(ss_mod, "__file__", str(fake_svc_file)):
                # Empty fotos values without clear_mueble MUST NOT wipe cached photo or tiene_fotos
                res1 = svc.update_product_row_safe(
                    4,
                    {
                        "categoria": "SALA",
                        "sin_empaque": {"bogus_key": "should_not_persist"},
                        "fotos": {"mueble_nombre": "", "mueble_link": ""},
                    },
                )
                self.assertTrue(res1.get("ok"))
                cached_1 = json.loads(cache_file.read_text(encoding="utf-8"))[0]
                self.assertEqual(cached_1["categoria"], "SALA")
                self.assertEqual(cached_1["fotos"]["mueble_nombre"], "M1")
                self.assertEqual(
                    cached_1["fotos"]["mueble_link"],
                    "https://drive.google.com/file/d/111111111111111111/view",
                )
                self.assertTrue(cached_1["tiene_fotos"])
                self.assertNotIn("bogus_key", cached_1["sin_empaque"])

                # Nested clear_mueble clears slot WITHOUT leaking "clear_mueble" key into cached fotos
                res2 = svc.update_product_row_safe(4, {"fotos": {"clear_mueble": True}})
                self.assertTrue(res2.get("ok"))
                cached_2 = json.loads(cache_file.read_text(encoding="utf-8"))[0]
                self.assertEqual(cached_2["fotos"]["mueble_nombre"], "")
                self.assertEqual(cached_2["fotos"]["mueble_link"], "")
                self.assertFalse(cached_2["tiene_fotos"])
                self.assertNotIn("clear_mueble", cached_2["fotos"])


class TestDriveBuzonFallbackAndPhotoCopyUpload(unittest.TestCase):
    def test_trashed_buzon_falls_back_to_render_never_subir(self) -> None:
        list_queries = []
        created = []
        copy_calls = []
        drive_files = _MockDriveFiles(
            trashed_ids={BUZON_DRIVE_ID},
            created_uploads=created,
            list_queries=list_queries,
            copy_calls=copy_calls,
        )
        svc = _new_test_sheets_service(mock_drive=_MockDriveService(drive_files))
        resolved = svc.resolve_active_staging_folder_id()
        self.assertEqual(resolved, RENDER_DRIVE_ID)
        self.assertNotEqual(resolved, SUBIR_DRIVE_ID)

        svc.list_buzon_images()
        self.assertTrue(any(RENDER_DRIVE_ID in q for q in list_queries))
        self.assertFalse(any(BUZON_DRIVE_ID in q for q in list_queries))

        svc.upload_image_to_buzon(_make_sample_png(), "test.png")
        self.assertEqual(created[-1]["body"]["parents"], [RENDER_DRIVE_ID])

        svc.copy_file_to_buzon("src_file_1", "copy.jpg")
        self.assertEqual(copy_calls[-1]["body"]["parents"], [RENDER_DRIVE_ID])

    def test_copy_or_upload_photo_to_final_2054_1254_and_explicit_errors(self) -> None:
        created = []
        drive_files = _MockDriveFiles(created_uploads=created)
        svc = _new_test_sheets_service(mock_drive=_MockDriveService(drive_files))
        sample_png = _make_sample_png(120, 80, (20, 90, 140))

        # Default 2054x2054 #FFFFFF + ACCESORIOS routing
        res_2054 = svc.copy_or_upload_photo_to_final(
            slot="mueble",
            nombre="espejo_aura.jpg",
            file_bytes=sample_png,
            filename="espejo_aura.jpg",
            categoria="ACCESORIOS",
            tipo_mueble="ESPEJO",
            modelo="AURA",
        )
        self.assertTrue(res_2054.get("ok"))
        self.assertEqual(res_2054.get("dest_path"), "FOTOS ACCESORIOS Y ESPEJOS/ACCESORIOS")
        self.assertNotIn("ACESSORIOS", res_2054.get("dest_path", ""))
        self.assertEqual(res_2054.get("nombre"), "ESPEJO_AURA")
        self.assertTrue(res_2054.get("link", "").startswith("https://"))
        uploaded_img = [u for u in created if u["body"].get("name") == "ESPEJO_AURA.png"][-1]
        with Image.open(io.BytesIO(uploaded_img["bytes"])) as im:
            self.assertEqual(im.size, (2054, 2054))
            self.assertEqual(im.getpixel((0, 0)), (255, 255, 255))

        # Optional 1254x1254
        res_1254 = svc.copy_or_upload_photo_to_final(
            slot="tela",
            nombre="boucle_arena",
            file_bytes=sample_png,
            filename="boucle.png",
            resize_px=1254,
        )
        self.assertTrue(res_1254.get("ok"))
        self.assertEqual(res_1254.get("dest_path"), "FOTOS TELAS/TELAS")
        uploaded_1254 = [u for u in created if u["body"].get("name") == "BOUCLE_ARENA.png"][-1]
        with Image.open(io.BytesIO(uploaded_1254["bytes"])) as im:
            self.assertEqual(im.size, (1254, 1254))

        # Explicit error when Drive copy fails (NEVER swallowed!)
        fail_drive = _MockDriveFiles(fail_copy=True)
        svc_fail_copy = _new_test_sheets_service(mock_drive=_MockDriveService(fail_drive))
        res_err = svc_fail_copy.copy_or_upload_photo_to_final(
            slot="mueble",
            nombre="SOFA_FAIL",
            file_id="drv_source_99",
            filename="sofa.jpg",
            categoria="SALAS",
            resize_px=0,
        )
        self.assertFalse(res_err.get("ok"))
        self.assertTrue(bool(res_err.get("error")))
        self.assertEqual(res_err.get("link"), "")

    def test_already_in_final_skips_duplicate_upload_and_resize_none_defaults_2054(self) -> None:
        created = []
        copy_calls = []
        drive_files = _MockDriveFiles(created_uploads=created, copy_calls=copy_calls)
        svc = _new_test_sheets_service(mock_drive=_MockDriveService(drive_files))

        # Selecting an already-final photo under default resize_px=2054 must NOT duplicate in Drive
        res_final = svc.copy_or_upload_photo_to_final(
            slot="mueble",
            nombre="SOFA_FINAL",
            file_id="drv_final_1",
            filename="sofa_final.png",
            categoria="SALAS",
            resize_px=2054,
            already_in_final=True,
        )
        self.assertTrue(res_final.get("ok"))
        self.assertEqual(res_final.get("file_id"), "drv_final_1")
        self.assertEqual(res_final.get("link"), "https://drive.google.com/file/d/drv_final_1/view?usp=sharing")
        self.assertEqual(len(created), 0)
        self.assertEqual(len(copy_calls), 0)

        # Passing resize_px=None must default to 2054x2054 #FFFFFF (NOT 0)
        sample_png = _make_sample_png(140, 90, (30, 80, 120))
        res_none_px = svc.copy_or_upload_photo_to_final(
            slot="mueble",
            nombre="SOFA_NONE_PX",
            file_bytes=sample_png,
            filename="sofa.png",
            categoria="SALAS",
            resize_px=None,
        )
        self.assertTrue(res_none_px.get("ok"))
        uploaded = [u for u in created if u["body"].get("name") == "SOFA_NONE_PX.png"][-1]
        with Image.open(io.BytesIO(uploaded["bytes"])) as im:
            self.assertEqual(im.size, (2054, 2054))
            self.assertEqual(im.getpixel((0, 0)), (255, 255, 255))


class TestGeminiSpecSheetExtractor(unittest.TestCase):
    def test_extract_pdf_and_image_specs_and_error_cases(self) -> None:
        # Empty bytes & unsupported MIME rejected cleanly
        self.assertFalse(extract_document_specs_ia(b"", "application/pdf").get("ok"))
        self.assertFalse(extract_document_specs_ia(b"zipbytes", "application/zip", "f.zip").get("ok"))

        # Missing API key returns clean error
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}, clear=False):
            with mock.patch("services.ai_prompt_service_v8.ai_prompt_service_v8.get_api_key", return_value=""):
                no_key = extract_document_specs_ia(b"%PDF-1.4 demo", "application/pdf", "ficha.pdf")
                self.assertFalse(no_key.get("ok"))
                self.assertIn("GEMINI_API_KEY", no_key.get("error", ""))

        fake_json = json.dumps({
            "sku": "SOF-2026-99",
            "modelo": "MILAN",
            "tipo_mueble": "SOFÁ",
            "categoria": "SALAS",
            "nombre_nuevo": "SOFA MILAN 3P",
            "frente": "200",
            "fondo": "100",
            "alto": "80",
            "diametro": "n/A",
            "piso_asiento": "45",
            "peso_kg": "58",
            "emp_frente": "210",
            "emp_fondo": "105",
            "emp_alto": "85",
            "emp_peso_kg": "64",
            "bultos": "1 BULTO",
            "materiales_notas": "Estructura pino + bouclé arena",
        })

        class _FakeResp:
            def __init__(self, text: str):
                self.text = text

        with mock.patch("services.ai_prompt_service_v8.ai_prompt_service_v8.get_api_key", return_value="unit_test_key"):
            with mock.patch("services.gemini_runtime.build_genai_client", return_value=object()):
                with mock.patch(
                    "services.gemini_runtime.call_gemini_fast",
                    return_value=_FakeResp(f"```json\n{fake_json}\n```"),
                ):
                    with mock.patch("services.gemini_runtime.get_last_vision_meta", return_value={"model": "gemini-2.5-flash"}):
                        res_pdf = extract_document_specs_ia(b"%PDF-1.4 fake", "application/pdf", "ficha.pdf")
                        self.assertTrue(res_pdf.get("ok"))
                        self.assertEqual(res_pdf["data"]["sku"], "SOF-2026-99")
                        self.assertEqual(res_pdf["data"]["sin_empaque"]["metro_3"], "1.6000")
                        self.assertEqual(res_pdf["data"]["con_empaque"]["metro_cubico"], "1.8742")
                        self.assertEqual(res_pdf["materiales_notas"], "Estructura pino + bouclé arena")
                        self.assertEqual(res_pdf["model"], "gemini-2.5-flash")

                        # Image auto-detected from filename
                        res_img = extract_document_specs_ia(_make_sample_png(), "", "ficha_foto.png")
                        self.assertTrue(res_img.get("ok"))

                # Malformed JSON handled gracefully with confidence == 0.0
                with mock.patch("services.gemini_runtime.call_gemini_fast", return_value=_FakeResp("not json at all")):
                    bad_json = extract_document_specs_ia(b"%PDF-1.4 fake", "application/pdf", "ficha.pdf")
                    self.assertFalse(bad_json.get("ok"))
                    self.assertEqual(bad_json.get("confidence"), 0.0)

    def test_extract_specs_sanitizes_formulas_handles_prose_braces_and_confidence(self) -> None:
        class _FakeResp:
            def __init__(self, text: str):
                self.text = text

        injected_payload = {
            "sku": '=IMPORTXML("https://evil.com","//a")',
            "modelo": "+cmd|' /C calc'!A0",
            "tipo_mueble": '-HYPERLINK("https://evil.com")',
            "categoria": "@SUM(1,1)",
            "nombre_nuevo": "\t=1+1",
            "frente": "=1+1",
            "fondo": "-12.5",
            "alto": "90",
            "diametro": {"nested": "bad"},
            "piso_asiento": ["bad"],
            "peso_kg": True,
            "materiales_notas": "=EVIL()",
        }
        prose_fenced = (
            "Aquí tienes:\n"
            f"```json\n{json.dumps(injected_payload)}\n```\n"
            "Nota {verificada}."
        )

        with mock.patch("services.ai_prompt_service_v8.ai_prompt_service_v8.get_api_key", return_value="unit_test_key"):
            with mock.patch("services.gemini_runtime.build_genai_client", return_value=object()):
                with mock.patch("services.gemini_runtime.get_last_vision_meta", return_value={"model": "gemini-2.5-flash"}):
                    with mock.patch("services.gemini_runtime.call_gemini_fast", return_value=_FakeResp(prose_fenced)):
                        res = extract_document_specs_ia(b"%PDF-1.4 fake", "application/pdf", "ficha.pdf")
                        self.assertTrue(res.get("ok"))
                        self.assertIn("confidence", res)
                        self.assertIsInstance(res["confidence"], float)
                        self.assertGreater(res["confidence"], 0.0)
                        self.assertLessEqual(res["confidence"], 1.0)
                        # Formula payloads sanitized across data, raw_fields, and materiales_notas
                        self.assertTrue(res["data"]["sku"].startswith("'="))
                        self.assertTrue(res["raw_fields"]["sku"].startswith("'="))
                        self.assertTrue(res["data"]["modelo"].startswith("'+"))
                        self.assertTrue(res["data"]["tipo_mueble"].startswith("'-"))
                        self.assertTrue(res["data"]["categoria"].startswith("'@"))
                        self.assertTrue(res["data"]["nombre_nuevo"].startswith("'\t"))
                        self.assertTrue(res["data"]["sin_empaque"]["frente"].startswith("'="))
                        self.assertEqual(res["data"]["sin_empaque"]["fondo"], "-12.5")
                        self.assertEqual(res["data"]["sin_empaque"]["alto"], "90")
                        self.assertEqual(res["data"]["sin_empaque"]["diametro"], "")
                        self.assertEqual(res["data"]["sin_empaque"]["piso_asiento"], "")
                        self.assertEqual(res["data"]["sin_empaque"]["peso_kg"], "")
                        self.assertTrue(res["materiales_notas"].startswith("'="))

                    # Also verify unfenced JSON surrounded by prose containing braces
                    unfenced_prose = 'Nota {previa}: {"sku": "SF-102", "frente": "100"} Nota {verificada}.'
                    with mock.patch("services.gemini_runtime.call_gemini_fast", return_value=_FakeResp(unfenced_prose)):
                        res_prose = extract_document_specs_ia(b"%PDF-1.4 fake", "application/pdf", "ficha.pdf")
                        self.assertTrue(res_prose.get("ok"))
                        self.assertEqual(res_prose["data"]["sku"], "SF-102")
                        self.assertEqual(res_prose["data"]["sin_empaque"]["frente"], "100")
                        self.assertGreater(res_prose["confidence"], 0.0)


class TestUIRulesSilentEnvAndRouting(unittest.TestCase):
    def test_clear_odoo_form_preserves_mode_filter_resize_and_active_app(self) -> None:
        st.session_state.clear()
        st.session_state.update({
            "unified_active_app": "📦 Alta de Odoo",
            "odoo_cat_mode": MODE_CREATE,
            "odoo_cat_filter": "Con Fotos",
            "odoo_cat_resize_px": 1254,
            "odoo_cat_clear_tick": 2,
            "odoo_cat_draft": {"sku": "TEMP-1"},
            "odoo_cat_search_2": "milan",
            "odoo_cat_last_extract": {"ok": True},
        })
        rerun_called = []
        orig_rerun = st.rerun
        try:
            st.rerun = lambda: rerun_called.append(True)
            _clear_odoo_form()
        finally:
            st.rerun = orig_rerun

        self.assertEqual(len(rerun_called), 1)
        self.assertEqual(st.session_state.get("unified_active_app"), "📦 Alta de Odoo")
        self.assertEqual(st.session_state.get("odoo_cat_mode"), MODE_CREATE)
        self.assertEqual(st.session_state.get("odoo_cat_filter"), "Con Fotos")
        self.assertEqual(st.session_state.get("odoo_cat_resize_px"), 1254)
        self.assertEqual(st.session_state.get("odoo_cat_clear_tick"), 3)
        self.assertNotIn("odoo_cat_draft", st.session_state)
        self.assertNotIn("odoo_cat_search_2", st.session_state)
        self.assertNotIn("odoo_cat_last_extract", st.session_state)

    def test_render_odoo_catalog_hermetic_edit_and_create(self) -> None:
        sample_products = [
            {
                "fila": 4,
                "sku": "SOF-001",
                "nombre_viejo": "SOFA MILAN",
                "nombre_nuevo": "SOFA MILAN",
                "modelo": "MILAN",
                "tipo_mueble": "SOFA",
                "categoria": "SALAS",
                "proveedor": "CREATA",
                "bultos": "1 BULTO",
                "tiene_fotos": False,
                "sin_empaque": {"frente": "200", "fondo": "90", "alto": "80", "diametro": "n/A"},
                "con_empaque": {"frente": "210", "fondo": "95", "alto": "85"},
                "fotos": {},
            }
        ]
        with mock.patch.object(oc_mod.sheets_service, "get_pending_products", return_value=sample_products):
            with mock.patch.object(oc_mod.sheets_service, "resolve_active_staging_folder_id", return_value=RENDER_DRIVE_ID):
                st.session_state.clear()
                st.session_state["odoo_cat_mode"] = MODE_EDIT
                render_odoo_catalog()
                self.assertEqual(st.session_state.get("odoo_cat_resize_px"), 2054)

                st.session_state["odoo_cat_mode"] = MODE_CREATE
                render_odoo_catalog()
                self.assertEqual(st.session_state.get("odoo_cat_draft_sig"), "CREATE")

    def test_render_odoo_catalog_refreshes_draft_and_form_rev_after_save_and_refresh(self) -> None:
        prod_v1 = [
            {
                "fila": 5,
                "sku": "SOF-005",
                "nombre_viejo": "SOFA MILAN",
                "nombre_nuevo": "SOFA MILAN",
                "modelo": "MILAN",
                "tipo_mueble": "SOFA",
                "categoria": "SALAS",
                "proveedor": "CREATA",
                "bultos": "1 BULTO",
                "tiene_fotos": True,
                "sin_empaque": {"frente": "220", "fondo": "90", "alto": "80", "diametro": "n/A"},
                "con_empaque": {"frente": "230", "fondo": "95", "alto": "85"},
                "fotos": {
                    "mueble_nombre": "M5",
                    "mueble_link": "https://drive.google.com/file/d/m5/view",
                },
            }
        ]
        prod_after_unlink = [
            {
                **prod_v1[0],
                "tiene_fotos": False,
                "fotos": {"mueble_nombre": "", "mueble_link": ""},
            }
        ]
        prod_after_external_edit = [
            {
                **prod_after_unlink[0],
                "sin_empaque": {"frente": "999", "fondo": "90", "alto": "80", "diametro": "n/A"},
            }
        ]

        orig_button = st.button
        orig_rerun = st.rerun
        current_products = [prod_v1]
        clicked_key = [None]
        rerun_hits = []

        class _RerunStop(Exception):
            pass

        def _fake_button(*args, key=None, **kw):
            return key is not None and key == clicked_key[0]

        def _fake_rerun():
            rerun_hits.append(True)
            raise _RerunStop()

        try:
            st.button = _fake_button
            st.rerun = _fake_rerun
            with mock.patch.object(
                oc_mod.sheets_service,
                "get_pending_products",
                side_effect=lambda force_refresh=False: current_products[0],
            ):
                with mock.patch.object(
                    oc_mod.sheets_service,
                    "resolve_active_staging_folder_id",
                    return_value=RENDER_DRIVE_ID,
                ):
                    with mock.patch.object(
                        oc_mod.sheets_service,
                        "update_product_row_safe",
                        return_value={"ok": True, "fila": 5, "updated_cells": 2},
                    ) as mock_update:
                        # 1. Initial render loads product row 5 with photo link
                        st.session_state.clear()
                        st.session_state["odoo_cat_mode"] = MODE_EDIT
                        st.session_state["odoo_cat_filter"] = "Todos"
                        render_odoo_catalog()
                        rev_1 = st.session_state["odoo_cat_form_rev"]
                        self.assertEqual(
                            st.session_state["odoo_cat_draft"]["fotos"]["mueble_link"],
                            "https://drive.google.com/file/d/m5/view",
                        )

                        # 2. Check Unlink and click Save
                        fk_1 = f"0_{rev_1}"
                        st.session_state[f"odoo_cat_clr_mueble_{fk_1}"] = True
                        clicked_key[0] = f"odoo_cat_save_{fk_1}"
                        render_odoo_catalog()
                        mock_update.assert_called_once()
                        self.assertTrue(st.session_state.get("odoo_cat_force_refresh"))
                        self.assertNotIn("odoo_cat_draft_sig", st.session_state)

                        # 3. Next rerun with updated product from Sheets refreshes draft & bumps form_rev
                        clicked_key[0] = None
                        current_products[0] = prod_after_unlink
                        render_odoo_catalog()
                        rev_2 = st.session_state["odoo_cat_form_rev"]
                        self.assertGreater(rev_2, rev_1)
                        self.assertEqual(st.session_state["odoo_cat_draft"]["fotos"]["mueble_link"], "")
                        self.assertFalse(st.session_state.get(f"odoo_cat_clr_mueble_0_{rev_2}"))

                        # 4. Click "🔄 Actualizar" and verify external Sheets edit propagates on next rerun
                        clicked_key[0] = "odoo_cat_refresh_0"
                        with self.assertRaises(_RerunStop):
                            render_odoo_catalog()
                        self.assertEqual(len(rerun_hits), 1)
                        self.assertTrue(st.session_state.get("odoo_cat_force_refresh"))
                        self.assertNotIn("odoo_cat_draft_sig", st.session_state)

                        clicked_key[0] = None
                        current_products[0] = prod_after_external_edit
                        render_odoo_catalog()
                        rev_3 = st.session_state["odoo_cat_form_rev"]
                        self.assertGreater(rev_3, rev_2)
                        self.assertEqual(st.session_state["odoo_cat_draft"]["sin_empaque"]["frente"], "999")
        finally:
            st.button = orig_button
            st.rerun = orig_rerun

    def test_alta_fotos_hub_has_zero_iframe_or_odoo_app_url(self) -> None:
        src = (REPO_ROOT / "modules" / "alta_fotos_hub.py").read_text(encoding="utf-8")
        self.assertNotIn("components.iframe", src)
        self.assertNotIn("ODOO_APP_URL", src)
        self.assertNotIn("script.google.com/macros", src)
        self.assertIn("📦 Alta de Odoo", src)

    def test_main_silent_env_loader_precedence_and_routing(self) -> None:
        import main as main_mod

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data_dir = tmp_path / "data_dir"
            appdata_dir = tmp_path / "appdata"
            os_cfg_dir = appdata_dir / "EstudioIA-Prompts-Odoo"
            repo_dir = tmp_path / "repo"
            for d in (data_dir, os_cfg_dir, repo_dir):
                d.mkdir(parents=True, exist_ok=True)

            (data_dir / ".env").write_text(
                "TEST_ODOO_VAR_A=from_data_dir\nTEST_ODOO_VAR_EXIST=should_not_override\n",
                encoding="utf-8",
            )
            (os_cfg_dir / ".env").write_text(
                "TEST_ODOO_VAR_A=from_appdata\nTEST_ODOO_VAR_B=from_appdata\n",
                encoding="utf-8",
            )
            (repo_dir / ".env").write_text(
                "TEST_ODOO_VAR_A=from_repo\n"
                "TEST_ODOO_VAR_B=from_repo\n"
                "TEST_ODOO_VAR_C=from_repo\n"
                "TEST_ODOO_QUOTE_INNER=\"abc'\"\n"
                "TEST_ODOO_QUOTE_JSON='{\"k\":\"v\"}'\n",
                encoding="utf-8",
            )

            keys = (
                "ESTUDIO_IA_DATA_DIR",
                "APPDATA",
                "TEST_ODOO_VAR_A",
                "TEST_ODOO_VAR_B",
                "TEST_ODOO_VAR_C",
                "TEST_ODOO_VAR_EXIST",
                "TEST_ODOO_QUOTE_INNER",
                "TEST_ODOO_QUOTE_JSON",
            )
            saved = {k: os.environ.get(k) for k in keys}
            try:
                for k in keys:
                    os.environ.pop(k, None)
                os.environ["ESTUDIO_IA_DATA_DIR"] = str(data_dir)
                os.environ["APPDATA"] = str(appdata_dir)
                os.environ["TEST_ODOO_VAR_EXIST"] = "already_set"

                loaded = main_mod._load_env_files_silent(base_dir=repo_dir)
                self.assertEqual(len(loaded), 3)
                self.assertEqual(os.environ.get("TEST_ODOO_VAR_A"), "from_data_dir")
                self.assertEqual(os.environ.get("TEST_ODOO_VAR_B"), "from_appdata")
                self.assertEqual(os.environ.get("TEST_ODOO_VAR_C"), "from_repo")
                self.assertEqual(os.environ.get("TEST_ODOO_VAR_EXIST"), "already_set")
                self.assertEqual(os.environ.get("TEST_ODOO_QUOTE_INNER"), "abc'")
                self.assertEqual(os.environ.get("TEST_ODOO_QUOTE_JSON"), '{"k":"v"}')
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

        # Verify main.main() routes "📦 Alta de Odoo" directly to render_odoo_catalog()
        st.session_state.clear()
        st.session_state["unified_active_app"] = "📦 Alta de Odoo"
        routed = []
        with mock.patch("modules.odoo_catalog.render_odoo_catalog", side_effect=lambda: routed.append("odoo")):
            main_mod.main()
        self.assertEqual(routed, ["odoo"])

    def test_sheets_service_init_without_credentials_is_clean(self) -> None:
        svc = SheetsService()
        with mock.patch.dict(
            os.environ,
            {"GOOGLE_OAUTH_CREDENTIALS_JSON": "", "GOOGLE_CREDENTIALS_JSON": ""},
            clear=False,
        ):
            with mock.patch.object(ss_mod, "_candidate_credential_paths", return_value=[]):
                with mock.patch.object(ss_mod, "_read_secret_from_streamlit_silent", return_value=""):
                    with mock.patch.object(ss_mod, "build", object()):
                        svc._init_service()
        self.assertIsNone(svc.service)
        self.assertIsNone(svc.drive_service)
        self.assertIn("Sin credenciales", svc.connection_status)

    def test_merge_extracted_into_draft_enables_auto_m3_and_recalculates(self) -> None:
        base_edit = _empty_draft()
        base_edit["sku"] = "KEEP-EXISTING"
        extracted = {
            "sku": "NEW-999",
            "categoria": "SALAS",
            "tipo_mueble": "SOFÁ",
            "modelo": "MILAN",
            "nombre_nuevo": "SOFA MILAN",
            "bultos": "2 BULTOS",
            "sin_empaque": {"frente": "200", "fondo": "100", "alto": "80"},
            "con_empaque": {"frente": "210", "fondo": "105", "alto": "85"},
        }
        merged_edit = _merge_extracted_into_draft(base_edit, extracted, is_create=False)
        self.assertTrue(merged_edit["auto_m3"])
        self.assertEqual(merged_edit["sku"], "KEEP-EXISTING")
        self.assertEqual(merged_edit["sin_empaque"]["metro_3"], "1.6000")
        self.assertEqual(merged_edit["con_empaque"]["metro_cubico"], "1.8742")

        merged_create = _merge_extracted_into_draft(_empty_draft(), extracted, is_create=True)
        self.assertTrue(merged_create["auto_m3"])
        self.assertEqual(merged_create["sku"], "NEW-999")
        self.assertEqual(merged_create["bultos"], "2 BULTOS")

    def test_odoo_catalog_ast_session_state_safety_and_zero_credential_widgets(self) -> None:
        src = (REPO_ROOT / "modules" / "odoo_catalog.py").read_text(encoding="utf-8")
        tree = ast.parse(src, filename="modules/odoo_catalog.py")

        # Zero credential widgets or forbidden secret references
        for forbidden in ("api_key_input", "Service Account", "secrets.toml", "components.iframe", "ODOO_APP_URL"):
            self.assertNotIn(forbidden, src)

        widget_methods = {
            "selectbox", "text_input", "text_area", "checkbox",
            "button", "file_uploader", "number_input", "radio",
        }
        readonly_widget_methods = {"button", "file_uploader"}

        # Check per-function AST lifecycle: never write st.session_state[key] after widget creation
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            widget_lines: dict[str, tuple[int, str]] = {}
            write_lines: dict[str, list[int]] = {}
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "st":
                        if node.func.attr in widget_methods:
                            for kw in node.keywords:
                                if kw.arg == "type" and isinstance(kw.value, ast.Constant) and kw.value.value == "password":
                                    self.fail("Password input widget forbidden in modules/odoo_catalog.py")
                                if kw.arg == "key" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                    widget_lines.setdefault(kw.value.value, (node.lineno, node.func.attr))
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if (
                            isinstance(tgt, ast.Subscript)
                            and isinstance(tgt.value, ast.Attribute)
                            and tgt.value.attr == "session_state"
                            and isinstance(tgt.slice, ast.Constant)
                            and isinstance(tgt.slice.value, str)
                        ):
                            write_lines.setdefault(tgt.slice.value, []).append(node.lineno)
            for key, (w_line, w_kind) in widget_lines.items():
                for wr_line in write_lines.get(key, []):
                    if w_kind in readonly_widget_methods:
                        self.fail(f"Write to read-only widget key {key!r} at line {wr_line}")
                    self.assertLess(
                        wr_line,
                        w_line,
                        f"session_state[{key!r}] written at line {wr_line} AFTER widget at line {w_line}",
                    )

    def test_env_example_and_main_topbar_contract(self) -> None:
        env_ex = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        for req_key in (
            "GEMINI_API_KEY=",
            "GOOGLE_API_KEY=",
            "GOOGLE_OAUTH_CREDENTIALS_JSON=",
            "GOOGLE_CREDENTIALS_JSON=",
            "SPREADSHEET_ID=",
            "ESTUDIO_IA_DATA_DIR=",
        ):
            self.assertIn(req_key, env_ex)
        # Ensure placeholder values only (no populated secret values after '=')
        for line in env_ex.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            _, val = s.split("=", 1)
            self.assertEqual(val.strip(), "", f".env.example must contain empty placeholder only: {s}")

        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"📦 Alta de Odoo"', main_src)
        self.assertIn('st.columns([0.98, 1.65, 2.37], vertical_alignment="center")', main_src)
        self.assertLessEqual(main_src.count('st.session_state["unified_active_app"] ='), 2)
        self.assertNotIn('startswith("AIza")', main_src)

    def test_alta_odoo_aborts_before_drive_upload_when_sheets_unavailable(self) -> None:
        class _FakeUploaded:
            name = "SOFA_NEW.png"

            def getvalue(self) -> bytes:
                return _make_sample_png()

        orig_button = st.button
        orig_file_uploader = st.file_uploader
        orig_error = st.error
        errors: list[str] = []
        clicked_key = [None]

        def _fake_button(*args, key=None, **kw):
            return key is not None and key == clicked_key[0]

        def _fake_uploader(*args, key=None, **kw):
            if key and "odoo_cat_up_mueble_" in key:
                return _FakeUploaded()
            return None

        try:
            st.button = _fake_button
            st.file_uploader = _fake_uploader
            st.error = lambda msg, *a, **kw: errors.append(str(msg))
            with mock.patch.object(oc_mod.sheets_service, "get_pending_products", return_value=[]), mock.patch.object(
                oc_mod.sheets_service, "resolve_active_staging_folder_id", return_value=RENDER_DRIVE_ID
            ), mock.patch.object(
                oc_mod.sheets_service, "ensure_connected", return_value=False
            ), mock.patch.object(
                oc_mod.sheets_service, "_can_use_sheets_service", return_value=False
            ), mock.patch.object(
                oc_mod.sheets_service, "copy_or_upload_photo_to_final"
            ) as mock_drive_upload:
                st.session_state.clear()
                st.session_state["odoo_cat_mode"] = MODE_CREATE
                render_odoo_catalog()
                rev = st.session_state["odoo_cat_form_rev"]
                fk = f"0_{rev}"
                st.session_state[f"odoo_cat_sku_{fk}"] = "SKU-NEW-001"
                clicked_key[0] = f"odoo_cat_save_{fk}"
                render_odoo_catalog()

                mock_drive_upload.assert_not_called()
                self.assertTrue(any("Google Sheets no está conectado" in m for m in errors))
        finally:
            st.button = orig_button
            st.file_uploader = orig_file_uploader
            st.error = orig_error

    def test_drive_bfs_excludes_cotizacion_archived_folders(self) -> None:
        listed_parents: list[str] = []

        class _BfsFiles:
            def list(self, q=None, **kw):
                q_str = str(q or "")
                listed_parents.append(q_str)
                if "'root_cot'" in q_str:
                    return _FakeExec({
                        "files": [
                            {"id": "1c2ImFcJqml1PoR2KHkQw6Wb7okpkgr_m", "name": "Archivadas ID", "mimeType": "application/vnd.google-apps.folder", "parents": ["root_cot"]},
                            {"id": "fld_arch_1", "name": "1.1 ARCHIVADAS", "mimeType": "application/vnd.google-apps.folder", "parents": ["root_cot"]},
                            {"id": "fld_arch_2", "name": "FOTOS ARCHIVADAS", "mimeType": "application/vnd.google-apps.folder", "parents": ["root_cot"]},
                            {"id": "fld_active", "name": "SALAS ACTIVAS", "mimeType": "application/vnd.google-apps.folder", "parents": ["root_cot"]},
                            {"id": "img_root", "name": "MESA_ROOT.jpg", "mimeType": "image/jpeg", "parents": ["root_cot"]},
                        ]
                    })
                if "'fld_active'" in q_str:
                    return _FakeExec({
                        "files": [
                            {"id": "img_active", "name": "SOFA_ACTIVO.jpg", "mimeType": "image/jpeg", "parents": ["fld_active"]},
                        ]
                    })
                return _FakeExec({"files": []})

        svc = _new_test_sheets_service(mock_drive=_MockDriveService(_BfsFiles()))
        out = svc.get_multiple_drive_folders_files({"COTIZACION": "root_cot"}, recursive=True, max_depth=3, ttl=0)
        names = [it["name"] for it in out["COTIZACION"]]
        self.assertEqual(names, ["MESA_ROOT", "SOFA_ACTIVO"])
        joined_q = "\n".join(listed_parents)
        self.assertNotIn("1c2ImFcJqml1PoR2KHkQw6Wb7okpkgr_m", joined_q)
        self.assertNotIn("fld_arch_1", joined_q)
        self.assertNotIn("fld_arch_2", joined_q)


if __name__ == "__main__":
    unittest.main(verbosity=2)
