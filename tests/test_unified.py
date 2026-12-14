"""Pruebas del Estudio V6. Ejecutar:  python tests/test_unified.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import unified_prompt_service as ups  # noqa: E402

FAILS = []


def check(name, cond):
    print(("[PASS] " if cond else "[FAIL] ") + name)
    if not cond:
        FAILS.append(name)


def build(mode, tipo, medidas, **kw):
    return ups.build_prompts(
        mode=mode,
        furniture_name="PRUEBA",
        tipo_mueble=tipo,
        medidas_texto=medidas,
        furniture_filenames=["foto.jpg"],
        **kw,
    )


# --- parseo de medidas
d = ups.parse_dimensions("MESA DE CENTRO", "138 cm frente x 70 cm fondo x 38 cm alto")
check("mesa: 138/70/38", (d["width_cm"], d["depth_cm"], d["height_cm"]) == (138, 70, 38))
d = ups.parse_dimensions("MESA LATERAL", "46 cm diam x 44 cm alto")
check("mesa redonda: diam 46 alto 44", (d["diam_cm"], d["height_cm"]) == (46, 44))
d_sheet = ups.parse_dimensions("MESA AUXILIAR", "D. 46 cm x 44 cm alto")
check("mesa redonda Sheets D. 46: diam 46 alto 44", (d_sheet["diam_cm"], d_sheet["height_cm"]) == (46, 44))
d = ups.parse_dimensions("ESPEJO", "80 cm frente x 120 cm fondo x 4 cm alto")
check("espejo: alto 120, grosor 4", (d["height_cm"], d["depth_cm"]) == (120, 4))
d = ups.parse_dimensions("MESA", "authentic 3D geometry 138 cm frente")
check("'3D' no se lee como medida", d["depth_cm"] is None)
check("compose", ups.compose_dimensions_text(80, 4, 120, 0) == "80 cm frente x 4 cm fondo x 120 cm alto")
check("compose decimales", ups.compose_dimensions_text(80.5, 0, 45, 0) == "80.5 cm frente x 45 cm alto")
r_round = build("catalogo", "MESA AUXILIAR", "D. 46 cm x 44 cm alto")
check("catalogo mesa redonda incluye diam 46", "46" in r_round["items"][0]["google_ai_studio"])

# --- catalogo (1 solo prompt maestro para las 7 vistas en fondo blanco #FFFFFF)
r = build("catalogo", "MESA DE CENTRO", "138 cm frente x 70 cm fondo x 38 cm alto")
check("catalogo: 1 solo prompt maestro", len(r["items"]) == 1 and r["items"][0]["id"] == "catalogo_7_vistas")
check("catalogo: maestro AIS", "CRITICAL ROTATION RULE" in r["master_ais"])
check("catalogo: todas las 7 vistas en 1 prompt", "Vista 1" in r["master_ais"] and "Vista 7" in r["master_ais"])
check("catalogo: plano con medidas en prompt maestro", "Alto: 38" in r["master_ais"])
check("catalogo: sin modificar textura/color/geometria", "DO NOT modify the furniture's texture" in r["master_ais"])
check("catalogo: checklist en item", bool(r["items"][0]["checklist"]))
check("catalogo (mesa): sigue hablando de tabletop", "tabletop" in r["master_ais"])

# --- espejo
r = build("catalogo", "ESPEJO", "80 cm frente x 4 cm fondo x 120 cm alto")
t = r["master_ais"]
check("espejo: escala 80x120x4", "Width/Frente: 80 cm" in t and "Height/Alto: 120 cm" in t and "Depth/Fondo: 4 cm" in t)
check("espejo: sin patas/credenza", "NOT a tall credenza" not in t and "tabletop color" not in t)
check("espejo: contorno organico", "organic asymmetric" in t)

# --- otros modos
r = build("vista_suelta", "MESA", "100 cm frente x 50 cm fondo x 45 cm alto", vista_id="vista_lateral")
check("vista suelta: 1 item lateral", len(r["items"]) == 1 and r["items"][0]["id"] == "vista_lateral")
r = build("entorno", "MESA", "100 cm frente x 50 cm fondo x 45 cm alto")
check("entorno: 1 item", len(r["items"]) == 1 and r["items"][0]["id"] == "vista_entorno_cliente")
check("entorno: escala y contraste", "CONTRAST" in r["items"][0]["google_ai_studio"] and "Alto: 45" in r["items"][0]["google_ai_studio"])
r = build("plano", "MESA", "100 cm frente x 50 cm fondo x 45 cm alto")
check("plano: 1 item", len(r["items"]) == 1 and r["items"][0]["id"] == "vista_plano_tecnico")
for m in ("extraer", "hd"):
    r = build(m, "MESA", "100 cm frente x 50 cm fondo x 45 cm alto")
    check(f"{m}: prompt no vacio", len(r["items"]) == 1 and len(r["items"][0]["google_ai_studio"]) > 100)
    if m == "hd":
        p_hd = r["items"][0]["google_ai_studio"]
        check("hd: fondo blanco + configuracion + medidas", "#FFFFFF" in p_hd and "CONFIGURATION & DIMENSIONS" in p_hd and "100 cm frente" in p_hd)
for mm in ("wood_only", "fabric_only", "dual"):
    r = build("material", "SILLA", "50 cm frente x 50 cm fondo x 90 cm alto", material_mode=mm)
    check(f"material {mm}: prompt no vacio", len(r["items"][0]["google_ai_studio"]) > 100)

# --- advertencias
check("warn: sin medidas", len(ups.sanity_warnings("table", 0, 0, 0, 0)) == 1)
check("warn: espejo alto raro", len(ups.sanity_warnings("mirror", 80, 120, 4, 0)) >= 1)

# --- nombres de fotos copiadas en V6
r_names_v6 = ups.build_prompts(
    mode="catalogo",
    furniture_name="SILLON_V6",
    tipo_mueble="SILLON",
    medidas_texto="85 cm frente x 85 cm fondo x 78 cm alto",
    furniture_filenames=["SILLON_V6_ORIG.jpg"],
    wood_filenames=["PAROTA_V6.jpg"],
)
check("v6 catalogo incluye nombres de fotos en prompt", "SILLON_V6_ORIG.jpg" in r_names_v6["master_ais"] and "PAROTA_V6.jpg" in r_names_v6["master_ais"])

print(f"\n{'OK' if not FAILS else 'FALLARON: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
