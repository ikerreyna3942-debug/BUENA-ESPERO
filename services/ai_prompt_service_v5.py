"""Motor interno de prompts retenido para V6 (prompt_studio_unified / unified_prompt_service).
No eliminar: V6 importa directamente este servicio aunque la UI V5 fue deprecada."""

import os
import io
import re
import json
from pathlib import Path
from typing import Optional, Dict, Any, List
from PIL import Image, ImageOps
try:
    from pydantic import BaseModel, Field
except ImportError:
    class BaseModel:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

        def model_dump(self) -> Dict[str, Any]:
            return dict(self.__dict__)

    def Field(*args, **kwargs):
        return kwargs.get("default", None)

# Modelos Pydantic para Structured Outputs Avanzados
class MaterialAnalysisV5(BaseModel):
    name: str = Field(description="Nombre comercial corto y premium (ej. Heathered Salt-and-Pepper Bouclé)")
    color_description: str = Field(description="Descripción cromática exacta (RGB/Hex conceptual, tono exacto y subtonos)")
    texture_detail: str = Field(description="Estructura micro-textil (ej. dense nubby loops over cool grey under-weave)")
    light_interaction: str = Field(description="Cómo interactúa con la luz (ej. absorbs light, highly reflective, matte satin sheen)")

class FurnitureAnalysisV5(BaseModel):
    furniture_item: str = Field(description="Nombre y estilo arquitectónico (ej. mid-century modern curved modular sofa)")
    camera_angle: str = Field(description="Ángulo de cámara en grados y perspectiva geométrica (ej. 45-degree elevated isometric, strict 0-degree frontal)")
    lighting_direction: str = Field(description="Dirección exacta de la luz y tipo de sombra (ej. Key light from top-left, soft diffuse fill)")
    geometric_structure: str = Field(description="Descripción topológica de la forma, silueta y ensambles 360°")
    wood_and_finish_analysis: str = Field(description="Especie exacta de madera, tonalidad, veta, calidez y acabado superficial (ej. Roble Blanco natural con veta sutil mate, #D2B48C). Si se subieron muestras de madera, basarse prioritariamente en ellas.")
    upholstery_analysis: str = Field(description="Detalle micro-textil y color de tapicería si aplica (ej. lino crudo beige, bouclé, o 'Sin tapicería' si es 100% madera)")
    existing_materials: str = Field(description="Descripción técnica integral consolidada de todos los materiales, madera y tapicería")
    wood_details: Optional[str] = Field(default="", description="Detalle específico de la madera detectada")

class AIPromptServiceV5:
    def __init__(self):
        self.default_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self._clients: Dict[str, Any] = {}
        self._preferred_model: Optional[str] = None

    def get_api_key(self, custom_key: Optional[str] = None) -> str:
        from services.gemini_runtime import is_key_rejected
        from services.ai_prompt_service_v7 import ai_prompt_service_v7

        if custom_key and custom_key.strip():
            return custom_key.strip()
        try:
            import streamlit as st
            if "GEMINI_API_KEY" in st.secrets:
                s_val = st.secrets["GEMINI_API_KEY"].strip()
                if s_val and not is_key_rejected(s_val):
                    return s_val
        except Exception:
            pass
        env_val = os.getenv("GEMINI_API_KEY", self.default_api_key).strip()
        if env_val and not is_key_rejected(env_val):
            return env_val
        return ai_prompt_service_v7._builtin_key

    def get_client(self, api_key: Optional[str] = None):
        """Reutiliza el cliente con timeout explícito y sin reintentos largos."""
        from services.gemini_runtime import build_genai_client

        key = self.get_api_key(api_key)
        if not key:
            return None
        if key in self._clients:
            return self._clients[key]
        try:
            client = build_genai_client(key)
            if client is not None:
                self._clients[key] = client
            return client
        except Exception as e:
            print(f"[AIPromptServiceV5] Error instanciando cliente: {e}")
            return None

    def _call_gemini(self, client, contents, config=None):
        """Llama a Gemini con modelos vigentes (Gemini 3.x Flash), thinking mínimo y fail-fast."""
        from services.gemini_runtime import call_gemini_fast, get_last_vision_meta
        from services.ai_prompt_service_v7 import ai_prompt_service_v7

        active_key = self.get_api_key()
        fb_key = ai_prompt_service_v7._builtin_key if active_key != ai_prompt_service_v7._builtin_key else ""
        res = call_gemini_fast(
            client=client,
            contents=contents,
            config=config,
            api_key=active_key,
            fallback_key=fb_key,
        )
        meta = get_last_vision_meta()
        if meta.get("model"):
            self._preferred_model = meta["model"]
        return res

    def _prepare_image(self, img_bytes: bytes, max_dim: int = 512) -> Image.Image:
        """Optimiza y comprime en memoria imágenes a 512px y JPEG 75 para envío ultra-rápido (<50KB)."""
        with Image.open(io.BytesIO(img_bytes)) as src:
            img = ImageOps.exif_transpose(src)
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                alpha = img.split()[-1] if "A" in img.getbands() else None
                bg.paste(img, mask=alpha)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75, optimize=True)
        buf.seek(0)
        with Image.open(buf) as compressed:
            compressed.load()
            return compressed.copy()

    def analyze_material(self, sample_bytes: bytes, api_key: Optional[str] = None, material_type: str = "auto") -> Dict[str, Any]:
        key = self.get_api_key(api_key)
        mtype = (material_type or "auto").strip().lower()
        is_fabric = any(k in mtype for k in ("fabric", "tela", "textil", "upholstery", "tapiz"))
        is_wood = any(k in mtype for k in ("wood", "madera", "timber"))

        if is_fabric:
            default_material = MaterialAnalysisV5(
                name="Lino / Bouclé Tejido Natural",
                color_description="warm natural sand and oatmeal woven tone with soft neutral undertones",
                texture_detail="fine intertwined upholstery textile weave with subtle tactile threads",
                light_interaction="soft matte textile light absorption without synthetic glare",
            ).model_dump()
            fallback_color = "warm natural neutral upholstery tone with subtle woven depth"
            analysis_instructions = """Analyze this upholstery fabric / textile sample with microscopic precision:
1. Identify the textile weave and material family (e.g. Bouclé, Lino / Linen, Velvet / Terciopelo, Chenille, Microfiber, Leather / Piel).
2. Report the exact color description with organic fabric tone, warmth, and thread undertones (avoid generic hex codes).
3. Report yarn thickness, weave density, nubby/smooth surface structure, and directional fiber flow.
4. Report light interaction and surface sheen (matte textile finish, soft velvet sheen, etc.)."""
        elif is_wood:
            default_material = MaterialAnalysisV5(
                name="Roble Claro Natural / Natural Honey Oak",
                color_description="warm light honey wood tone with soft amber undertones",
                texture_detail="fine continuous horizontal wood grain pores, smooth satin texture",
                light_interaction="matte satin sheen without glare",
            ).model_dump()
            fallback_color = "warm light honey natural oak tone with subtle amber undertones"
            analysis_instructions = """Analyze this timber / wood sample with microscopic precision:
1. Identify the exact timber species (e.g. Roble Claro Natural / Natural Light Oak, Nogal / American Walnut, Encino, Fresno, Teca, Parota, Tzalam).
2. Report the exact color description with organic timber tone, warmth, and amber/golden undertones (avoid generic hex codes).
3. Report wood grain flow, pore openness, and texture.
4. Report light interaction and surface sheen (matte, low lustre satin)."""
        else:
            default_material = MaterialAnalysisV5(
                name="Material Natural de Alta Gama",
                color_description="warm natural neutral tone with balanced organic undertones",
                texture_detail="fine authentic natural surface grain and tactile texture",
                light_interaction="soft satin-matte natural light response without harsh glare",
            ).model_dump()
            fallback_color = "warm natural neutral tone with subtle organic undertones"
            analysis_instructions = f"""Analyze this material sample ({material_type}) with microscopic precision:
1. Identify the exact material (wood species or upholstery textile/leather) clearly and accurately.
2. Report the exact color description with organic tonal nuances and undertones (avoid generic hex codes).
3. Report fine grain, weave, pore structure, and surface texture.
4. Report light interaction and surface sheen (matte, satin, velvet lustre, etc.)."""

        if not key:
            return default_material

        try:
            from google.genai import types

            client = self.get_client(key)
            if not client:
                return default_material
            img = self._prepare_image(sample_bytes, max_dim=512)

            prompt = f"""You are an expert materials engineer, textile/timber specialist, and luxury product photographer.
{analysis_instructions}"""

            res = self._call_gemini(
                client=client,
                contents=[prompt, img],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=MaterialAnalysisV5,
                    temperature=0.1
                )
            )
            data = json.loads(res.text)
            c_desc = data.get("color_description", "")
            if not c_desc or "detected" in c_desc.lower():
                data["color_description"] = fallback_color
            return data
        except Exception as e:
            print(f"[AIPromptServiceV5] Error analyzing material: {e}")
            return default_material

    def analyze_furniture_for_enhancement(
        self, 
        furniture_bytes, 
        reference_bytes: Optional[List[bytes]] = None, 
        wood_bytes: Optional[List[bytes]] = None,
        notas_usuario: str = "",
        api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Analiza conjuntamente en 1 sola llamada rápida la foto del mueble, muestras de madera/color,
        referencias 360° y notas del usuario, evitando OOM y caídas de servidor.
        """
        key = self.get_api_key(api_key)
        if not key:
            notes_clean = notas_usuario.strip() if notas_usuario else ""
            inferred_type = "mid-century modern wooden furniture piece"
            lower_notes = notes_clean.lower()
            if any(w in lower_notes for w in ["espejo", "mirror", "luna"]):
                inferred_type = "minimalist wooden wall mirror with reflective glass and rounded corners"
            elif any(w in lower_notes for w in ["buro", "buró", "noche", "mesita", "velador", "cajon", "cajón"]):
                inferred_type = "mid-century modern wooden nightstand / buró with fluted drawer"
            elif "cama" in lower_notes:
                inferred_type = "minimalist low-profile platform bed frame"
            elif any(w in lower_notes for w in ["sofa", "sofá", "sillon", "sillón", "silla"]):
                inferred_type = "contemporary upholstered wooden seating"
            elif any(w in lower_notes for w in ["mesa", "escritorio"]):
                inferred_type = "architectural wooden table"

            return FurnitureAnalysisV5(
                furniture_item=inferred_type,
                camera_angle="0-degree frontal and 3/4 perspective",
                lighting_direction="soft studio lighting with subtle fill",
                geometric_structure="authentic 3D structural geometry, physical proportions, and base architecture directly from reference photos",
                wood_and_finish_analysis="authentic materials, surface textures, and finishes directly from reference photos",
                upholstery_analysis="as shown in reference photos",
                existing_materials="authentic materials and finishes directly from reference photos"
            ).model_dump()
            
        try:
            from google.genai import types
            
            client = self.get_client(key)
            if not client:
                raise RuntimeError("No se pudo inicializar el cliente de Gemini API")
            
            # 1. Preparar imágenes del mueble (Casilla 1) - max 2 para ligereza
            actual_imgs = []
            if isinstance(furniture_bytes, list):
                for fb in furniture_bytes[:2]:
                    if fb:
                        actual_imgs.append(self._prepare_image(fb, max_dim=512))
            elif furniture_bytes:
                actual_imgs.append(self._prepare_image(furniture_bytes, max_dim=512))

            # 2. Preparar imágenes de muestra de madera / color (Casilla 2) - max 2
            wood_imgs = []
            if wood_bytes and isinstance(wood_bytes, list):
                for wb in wood_bytes[:2]:
                    if wb:
                        wood_imgs.append(self._prepare_image(wb, max_dim=512))
            elif wood_bytes:
                wood_imgs.append(self._prepare_image(wood_bytes, max_dim=512))

            # 3. Preparar imágenes de referencia (Casilla 3) - max 2
            ref_imgs = []
            if reference_bytes and isinstance(reference_bytes, list):
                for rb in reference_bytes[:2]:
                    if rb:
                        ref_imgs.append(self._prepare_image(rb, max_dim=512))
            elif reference_bytes:
                ref_imgs.append(self._prepare_image(reference_bytes, max_dim=512))

            has_wood = bool(wood_imgs)
            if has_wood:
                prompt = """You are an elite furniture materials engineer, 3D architectural visualizer, and commercial product photographer.
Analyze the provided images to create an exhaustive, production-grade technical specification for this furniture piece:

1. WOOD SAMPLE IMAGE(S) PROVIDED (ABSOLUTE PRIORITY & TRUTH FOR TIMBER / COLOR):
   - Analyze the wood / color sample photos first.
   - Identify the exact timber species (e.g. White Oak / Roble Blanco, American Walnut / Nogal, Ash / Fresno, Teak / Teca, Bleached Pine / Pino, etc.).
   - Specify the exact grain direction, pore openness, warmth/undertones, and sheen (matte, satin).
   - This exact wood species and finish MUST be assigned to all wooden surfaces of the furniture across all catalog renders!

2. FURNITURE PHOTO(S) & 360° REFERENCES (GEOMETRY & TOPOLOGY):
   - Identify the furniture item type and design style (e.g. mid-century modern curved wooden armchair).
   - Detail the 3D topology, proportions, joinery, leg construction, and backrest angle across the views.
   - Describe any upholstery, cushions, fabric weave, and color.
   - Identify the observed camera angle and studio lighting."""
            else:
                prompt = """You are an elite furniture materials engineer, 3D architectural visualizer, and commercial product photographer.
Analyze the provided furniture and reference images to create an exhaustive, production-grade technical specification:

1. FURNITURE TOPOLOGY & GEOMETRY:
   - Identify the furniture item type and design style (e.g. mid-century modern, Japandi, contemporary sculptural).
   - Detail the 3D topology, silhouette, joints, leg construction, and proportions across all provided angles.
   - Identify the observed camera angle and studio lighting.

2. MATERIALS & COLOR FIDELITY:
   - Describe the exact wood species, grain flow, stain tone, and surface sheen visible in the photos.
   - Describe any upholstery, cushion fabric, weave texture, and exact color."""

            if notas_usuario and notas_usuario.strip():
                prompt += f"\n\nUSER MANDATORY DIRECTIVES (STRICT OVERRIDE):\n{notas_usuario.strip()}"

            contents = [prompt] + wood_imgs + (actual_imgs or ref_imgs)
            if ref_imgs and actual_imgs:
                contents += ref_imgs[:1]

            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=FurnitureAnalysisV5,
                temperature=0.1
            )

            res = self._call_gemini(client=client, contents=contents, config=config)
            furniture_data = json.loads(res.text)

            if "existing_materials" not in furniture_data or not furniture_data["existing_materials"]:
                w = furniture_data.get("wood_and_finish_analysis", "")
                u = furniture_data.get("upholstery_analysis", "")
                furniture_data["existing_materials"] = f"{w}, {u}".strip(", ")

            furniture_data["has_wood_sample"] = has_wood
            return furniture_data

        except Exception as e:
            print(f"[AIPromptServiceV5] Error analyzing furniture: {e}")
            notes_clean = notas_usuario.strip() if notas_usuario else ""
            inferred_type = "mid-century modern wooden furniture piece"
            lower_notes = notes_clean.lower()
            if any(w in lower_notes for w in ["espejo", "mirror", "luna"]):
                inferred_type = "minimalist wooden wall mirror with reflective glass and rounded corners"
            elif any(w in lower_notes for w in ["buro", "buró", "noche", "mesita", "velador", "cajon", "cajón"]):
                inferred_type = "mid-century modern wooden nightstand / buró with fluted drawer"
            elif "cama" in lower_notes:
                inferred_type = "minimalist low-profile platform bed frame"
            elif any(w in lower_notes for w in ["sofa", "sofá", "sillon", "sillón", "silla"]):
                inferred_type = "contemporary upholstered wooden seating"
            elif any(w in lower_notes for w in ["mesa", "escritorio"]):
                inferred_type = "architectural wooden table"

            return FurnitureAnalysisV5(
                furniture_item=inferred_type,
                camera_angle="0-degree frontal and 3/4 perspective",
                lighting_direction="soft studio lighting with subtle fill",
                geometric_structure="authentic 3D structural geometry, physical proportions, and base architecture directly from reference photos",
                wood_and_finish_analysis="authentic materials, surface textures, and finishes directly from reference photos",
                upholstery_analysis="as shown in reference photos",
                existing_materials="authentic materials and finishes directly from reference photos"
            ).model_dump()

    def _build_photo_hardware_str(self) -> str:
        return "Optics: 100MP medium format RAW, 80mm lens, f/11 aperture, ISO 64, studio strobe lighting with soft diffuse octabox fill. Razor-sharp micro-textures."

    def _build_white_isolation_str(self, is_mirror: bool = False) -> str:
        if is_mirror:
            return "pure seamless solid digital white background (#FFFFFF) with 0% ground shadows, 0% drop shadows, 0% floor reflections, and zero background clutter, pure isolated product cutout"
        return "pure seamless solid digital white background (#FFFFFF) with 0% ground shadows, 0% drop shadows, 0% floor contact shadows, zero floor reflections, and zero background clutter, pure isolated product cutout"

    def _detect_furniture_profile(self, furn_item: str, user_notes: str, geom_struct: str) -> Dict[str, Any]:
        text_to_search = f"{furn_item} {user_notes} {geom_struct}".lower()
        
        # 1. Detección de Categoría Universal de Mueble
        category = "general"
        if any(w in text_to_search for w in ["espejo", "mirror", "luna", "cristal de espejo"]):
            category = "mirror"
        elif any(w in text_to_search for w in ["silla", "chair", "sillon", "sillón", "sofa", "sofá", "banca", "bench", "banqueta", "stool", "butaca", "poltrona"]):
            category = "seating"
        elif any(w in text_to_search for w in ["mesa", "table", "escritorio", "desk", "comedor", "consola", "arrimo", "bureau"]):
            category = "table"
        elif any(w in text_to_search for w in ["cama", "bed", "cabecera", "headboard", "somier"]):
            category = "bed"
        elif any(w in text_to_search for w in ["buro", "buró", "noche", "velador", "cajon", "cajón", "comoda", "cómoda", "credenza", "aparador", "librero", "armario", "closet", "buffet", "gabinete", "nightstand", "dresser"]):
            category = "storage"

        # 2. Extracción de Dimensiones y Proporciones Avanzada
        height_cm = None
        width_cm = None
        depth_cm = None
        diam_cm = None

        m_diam_h = re.search(r'([0-9]+(?:\.[0-9]+)?)\s*(?:cm)?\s*(?:diam|di[aá]metro)\s*[xX*]\s*([0-9]+(?:\.[0-9]+)?)', text_to_search)
        if m_diam_h:
            diam_cm = float(m_diam_h.group(1))
            height_cm = float(m_diam_h.group(2))
        else:
            m_diam = re.search(
                r'([0-9]+(?:\.[0-9]+)?)\s*(?:cm)?\s*(?:diam(?:etro)?|di[aá]metro)(?![a-z])'
                r'|(?:^|[\s,(x*])(?:d\.|diam\.?|di[aá]metro|ø)\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)',
                text_to_search,
            )
            if m_diam:
                diam_cm = float(m_diam.group(1) or m_diam.group(2))

        m_w_bef = re.search(r'(?<![A-Za-z0-9.])([0-9]+(?:\.[0-9]+)?)\s*(?:cm|m)?\s*(?:frente|ancho|largo|width)(?![a-z])', text_to_search)
        if m_w_bef: width_cm = float(m_w_bef.group(1))
        m_d_bef = re.search(r'(?<![A-Za-z0-9.])([0-9]+(?:\.[0-9]+)?)\s*(?:cm|m)?\s*(?:fondo|profundidad|prof|depth)(?![a-z])', text_to_search)
        if m_d_bef: depth_cm = float(m_d_bef.group(1))
        m_h_bef = re.search(r'(?<![A-Za-z0-9.])([0-9]+(?:\.[0-9]+)?)\s*(?:cm|m)?\s*(?:alto|altura|height)(?![a-z])', text_to_search)
        if m_h_bef: height_cm = float(m_h_bef.group(1))

        if not width_cm:
            m_w_aft = re.search(r'(?:frente|ancho|largo|width)[\s:]*([0-9]+(?:\.[0-9]+)?)', text_to_search)
            if m_w_aft: width_cm = float(m_w_aft.group(1))
        if not depth_cm:
            m_d_aft = re.search(r'(?:fondo|profundidad|prof|depth)[\s:]*([0-9]+(?:\.[0-9]+)?)', text_to_search)
            if m_d_aft: depth_cm = float(m_d_aft.group(1))
        if not height_cm:
            m_h_aft = re.search(r'(?:alto|altura|height)[\s:]*([0-9]+(?:\.[0-9]+)?)', text_to_search)
            if m_h_aft: height_cm = float(m_h_aft.group(1))

        if not (width_cm and depth_cm and height_cm) and not diam_cm:
            m_triplet = re.search(r'([0-9]+(?:\.[0-9]+)?)\s*[xX*]\s*([0-9]+(?:\.[0-9]+)?)\s*[xX*]\s*([0-9]+(?:\.[0-9]+)?)', text_to_search)
            if m_triplet:
                width_cm, depth_cm, height_cm = float(m_triplet.group(1)), float(m_triplet.group(2)), float(m_triplet.group(3))

        # Espejos / piezas de pared: el valor mayor es el alto real y el menor el grosor
        if category == "mirror" and width_cm and depth_cm and height_cm:
            real_h = max(depth_cm, height_cm)
            real_t = min(depth_cm, height_cm)
            height_cm, depth_cm = real_h, real_t

        dimensions_rule = ""
        dims = []
        if diam_cm: dims.append(f"Diameter: {int(diam_cm)} cm")
        if width_cm: dims.append(f"Width/Frente: {int(width_cm)} cm")
        if depth_cm: dims.append(f"Depth/Fondo: {int(depth_cm)} cm")
        if height_cm: dims.append(f"Height/Alto: {int(height_cm)} cm")
        if dims:
            dim_str = ", ".join(dims)
            aspect_note = ""
            if category == "mirror":
                aspect_note = f" (Wall-mounted mirror: {int(width_cm or 0)} cm wide x {int(height_cm or 0)} cm tall, only {int(depth_cm or 0)} cm thick; it is a flat vertical wall piece, NOT a table, NOT a credenza)"
            elif height_cm and width_cm:
                ratio = width_cm / height_cm
                if ratio > 2.0:
                    aspect_note = " (Low-profile elongated proportions; wide and low to the ground; NOT a tall credenza, cabinet, or console)"
                elif ratio < 0.8:
                    aspect_note = " (Tall slender vertical silhouette)"
            dimensions_rule = f"• EXACT 1:1 REAL-WORLD SCALE & PROPORTIONS: Reference scale ({dim_str}){aspect_note}. Strictly preserve the frozen physical prototype dimensions, structural joinery, leg architecture, and natural proportions from Image 1 without stretching or distortion."

        # 3. Configuración por Categoría
        if category == "mirror":
            parts_str = "perimeter wood frame, curved corner radii, outer border profile, inner bevel, and structural edge joinery"
            wood_parts_ais = "perimeter wood frame, curved corners, outer borders, inner bevel, and edge joinery"
            mirror_optics = (
                "• REFLECTIVE MIRROR GLASS OPTICS: The central pane must render as authentic high-clarity 4mm silvered reflective glass mirror with real optical physics, displaying a subtle soft diffuse studio highlight gradient across the surface (zero room interior, no windows, no furniture reflection). Include a visible internal perimeter bevel where the glass meets the inner timber rebate, ensuring crisp optical definition and separation between wood and mirror glass."
            )
            geometry_clone = (
                "[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the EXACT silhouette, curved corner radii, slim frame depth, and outer border profile from Image 1. Freeze the exact natural orientation (vertical or horizontal) and aspect ratio shown in Image 1 without rotating or stretching. Do NOT add internal steps, deep shadowbox shelves, display ledges, or inner compartment boxes."
            )
            neg_add = ", two-tone frame, contrasting border, interior shelf, shadowbox, stepped moldings, internal boxes, drawers, circular handles, legs, distorted glass, opaque glass, milky glass, flat grey glass, window reflection, room reflection"
            
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 perspective at a 45-degree angle, slightly elevated 15° to display the slim outer wood frame thickness, corner radius curvature, and soft reflective mirror sheen.",
                "vista_2_lateral": "Strict 90-degree orthogonal lateral side profile view. Full slim vertical silhouette from front edge to back wall-mount edge with zero perspective vanishing points.",
                "vista_3_frente": "Direct 0-degree front elevation view. Camera level with mirror center pointing directly dead-on, showcasing the sleek perimeter wood frame, rounded corners, and authentic reflective mirror glass.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front. Displays upper curved frame joinery, slim top rail, and gentle reflective highlight across the mirror surface.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view (plan view). The camera points vertically straight down directly perpendicular to the top edge of the wooden frame (camera pitch: -90 degrees). Shows ONLY the slim top wooden rail and rich continuous horizontal wood grain patterns. Zero front facade visible, no glass surface visible."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct flat 0-degree front elevation view. Camera level with mirror center pointing directly dead-on, showcasing the sleek perimeter wood frame, rounded corners, and authentic reflective mirror glass.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle. Displays front frame, slim side profile depth, corner radius curvature, and subtle reflective glass sheen.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view. Full slim vertical silhouette from front edge to back wall-mount edge with zero perspective vanishing points.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front. Displays upper curved frame joinery, slim top rail, and gentle reflective highlight across the mirror surface.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view (plan view). The camera points vertically straight down directly perpendicular to the top edge of the wooden frame (camera pitch: -90 degrees). Shows ONLY the slim top wooden rail and rich continuous horizontal wood grain patterns. Zero front facade visible, no glass surface visible."
            }

        elif category == "seating":
            parts_str = "wooden legs, armrests, backrest frame, seat chassis, and structural joinery"
            wood_parts_ais = "wooden legs, armrests, backrest structure, seat base, and joints"
            mirror_optics = ""
            geometry_clone = (
                f"[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the exact chair/sofa silhouette, seat angle, cushion thickness, and leg angles ({geom_struct}) from Image 1. Proportions strictly locked 1:1. Freeze the exact natural orientation from Image 1."
            )
            neg_add = ", drawers, circular handles, contrasting legs, two-tone wood"
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 isometric perspective at a 45-degree angle facing right. Elevated 15° to display depth, armrest curvature, seat planes, and leg construction clearly.",
                "vista_2_lateral": "Strict 90-degree orthogonal lateral side profile view showing backrest incline, seat rake angle, and front-to-back leg stance.",
                "vista_3_frente": "Direct 0-degree front elevation view at eye-level center, showcasing front legs, seat cushion width, and backrest symmetry.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front, emphasizing seat cushion surface, backrest contour, and upper joinery.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking directly down onto the seat cushion plane and top backrest edge."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct 0-degree front elevation view at eye-level center, showcasing front legs, seat cushion width, and backrest symmetry.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle, displaying front, side profile depth, armrest curvature, and leg splay in three-dimensional clarity.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view showing backrest incline, seat rake angle, and front-to-back leg stance.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front, emphasizing seat cushion surface, backrest contour, and upper joinery.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking directly down onto the seat cushion plane and top backrest edge."
            }

        elif category == "table":
            parts_str = "tabletop surface, perimeter edges, under-structure, and legs/pedestal/sculptural base"
            wood_parts_ais = "tabletop surface, perimeter edges, and base / legs"
            mirror_optics = ""
            geometry_clone = (
                f"[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the exact tabletop silhouette, edge profile, and authentic base architecture ({geom_struct}) from Image 1. Proportions strictly locked 1:1. Freeze the exact natural orientation from Image 1."
            )
            neg_add = ", altered tabletop, redesigned base, altered leg architecture, cabinet doors, drawers, unwanted wooden apron"
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 isometric perspective at a 45-degree angle facing right. Elevated 15° to display tabletop surface, edge contour, and full base/leg stance.",
                "vista_2_lateral": "Strict orthogonal 90-degree lateral side profile view showing tabletop end profile, clearance, and side silhouette.",
                "vista_3_frente": "Direct 0-degree front elevation view at eye-level center, showcasing tabletop edge thickness, full architectural silhouette, and authentic base/leg stance directly from Image 1.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the tabletop, emphasizing full surface texture, perimeter contours, and base architecture.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking straight down at the tabletop surface, showcasing authentic surface texture, material pattern, and tabletop perimeter contour."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct 0-degree front elevation view at eye-level center, showcasing tabletop edge thickness, full architectural silhouette, and authentic base/leg architecture directly from Image 1.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle, displaying expansive tabletop surface, side depth, and three-dimensional base/leg architecture.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view showing tabletop end profile, clearance, and side silhouette.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the tabletop, emphasizing tabletop surface texture, perimeter contours, and base architecture.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking straight down at the tabletop surface, showcasing authentic surface texture, material pattern, and tabletop perimeter contour."
            }

        elif category == "bed":
            parts_str = "headboard panel, perimeter bed frame rails, platform base, legs, and joinery"
            wood_parts_ais = "headboard panel, side rails, footboard, platform frame, and legs"
            mirror_optics = ""
            geometry_clone = (
                f"[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the exact bed frame silhouette, headboard height, and platform joinery ({geom_struct}) from Image 1. Proportions strictly locked 1:1. Freeze the exact natural orientation from Image 1."
            )
            neg_add = ", two-tone rails, mismatched headboard, contrasting wood"
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 isometric perspective at a 45-degree angle facing right. Elevated 15° to display headboard depth, full side rail length, mattress platform, and legs.",
                "vista_2_lateral": "Strict orthogonal 90-degree lateral side profile view showing full side rail silhouette, headboard vertical angle, and low-profile platform clearance.",
                "vista_3_frente": "Direct 0-degree front elevation view from the foot of the bed at eye-level, showing platform base, headboard elevation, and side rails.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the bed, displaying headboard face, platform deck, and perimeter joinery.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking straight down at the platform bed frame."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct 0-degree front elevation view from the foot of the bed at eye-level, showing platform base, headboard elevation, and side rails.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle, displaying headboard depth, full side rail length, mattress platform, and legs in three-dimensional clarity.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view showing full side rail silhouette, headboard vertical angle, and low-profile platform clearance.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the bed, displaying headboard face, platform deck, and perimeter joinery.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking straight down at the platform bed frame."
            }

        elif category == "storage":
            parts_str = "front drawer and door faces, circular handles or pull grooves, outer chassis, side panels, top surface, and legs"
            wood_parts_ais = "front drawer faces, circular handles, outer chassis, side panels, top surface, and legs"
            mirror_optics = ""
            geometry_clone = (
                f"[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the exact chassis dimensions, drawer stack heights, circular handle diameter, and leg construction ({geom_struct}) from Image 1. Proportions strictly locked 1:1. Zero distortion, zero leg stretching. Freeze the exact natural orientation from Image 1."
            )
            neg_add = ", two-tone drawers, contrasting dark drawers, walnut drawer faces, wrong wood color, mismatched grain, altered proportions, resized handles"
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 isometric perspective at a 45-degree angle, with the furniture facing toward the right. Elevated 15 degrees to display depth, front-right profile, drawer faces, and leg construction clearly.",
                "vista_2_lateral": "Strict 90-degree orthogonal lateral side profile view. Full silhouette from front edge to back edge with zero perspective vanishing points.",
                "vista_3_frente": "Direct 0-degree front elevation view. Camera level with furniture center pointing directly dead-on, showcasing facade, drawer proportions, circular handles, and bottom symmetry.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60-70 degrees looking down at the front. Emphasizes top surface textures, drawer depth, and upper contours.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view (plan view). The camera points vertically straight down from the ceiling directly perpendicular to the flat top wooden surface (camera pitch: -90 degrees). The rectangular top wooden surface fills the frame, showcasing the rich continuous horizontal wood grain patterns and edge joins. Zero camera tilt: do NOT angle the camera, do NOT show the front facade, and do NOT show the drawer faces. Pure flat overhead view."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct flat 0-degree front elevation view. Camera level with furniture center at eye-line pointing directly dead-on at front facade, displaying drawer faces, circular handles, clean joinery, and lower structure.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle. Displays front facade, side depth, cantilevered architecture, and top surface edge in three-dimensional clarity.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view. Full silhouette from front edge to back edge with zero perspective vanishing points, showcasing vertical silhouette, panel thickness, and structure.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front. The top wooden surface AND front facade with drawers and circular handles are clearly visible with three-dimensional depth and rich wood grain.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view (plan view). The camera points vertically straight down from the ceiling directly perpendicular to the flat top wooden surface (camera pitch: -90 degrees). The rectangular top wooden surface fills the frame, showcasing the rich continuous horizontal wood grain patterns and edge joins. Zero camera tilt: do NOT angle the camera, do NOT show the front facade, and do NOT show the drawer faces. Pure flat overhead view."
            }

        else:
            parts_str = "all exposed wooden surfaces, outer chassis, side panels, structural frame, and joinery"
            wood_parts_ais = "all exposed wooden surfaces, structural chassis, panels, and joinery"
            mirror_optics = ""
            geometry_clone = (
                f"[GEOMETRY & PROTOTYPE FREEZE]: Strictly duplicate the exact 3D geometry, silhouette, joinery, and natural orientation ({geom_struct}) from Image 1. Proportions strictly locked 1:1. Freeze the exact natural orientation from Image 1."
            )
            neg_add = ", two-tone finish, contrasting panels, mismatched grain, altered proportions"
            v11_angles = {
                "vista_1_3_4_derecha": "3/4 isometric perspective at a 45-degree angle facing right. Elevated 15° to display depth, front-right profile, and structural joinery clearly.",
                "vista_2_lateral": "Strict 90-degree orthogonal lateral side profile view. Full silhouette from front edge to back edge with zero perspective vanishing points.",
                "vista_3_frente": "Direct 0-degree front elevation view. Camera level with furniture center pointing directly dead-on, showcasing facade and joinery.",
                "vista_4_picada": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front, emphasizing top surface and front depth.",
                "vista_5_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking directly down onto the top surface, showcasing continuous wood grain patterns."
            }
            v21_angles = {
                "vista_2_1_frontal": "Direct flat 0-degree front elevation view. Camera level with furniture center at eye-line pointing directly dead-on at front facade and joinery.",
                "vista_2_1_perspectiva": "Commercial 3/4 perspective shot at a 45-degree angle, displaying front facade, side depth, and three-dimensional joinery.",
                "vista_2_1_lateral": "Strict orthogonal 90-degree lateral side profile view showing full silhouette from front edge to back edge.",
                "vista_2_1_picada_frontal": "High-angle elevated 3/4 semi-top perspective shot at 60°-70° looking down at the front, displaying top surface and front structure in depth.",
                "vista_2_1_superior_cenital": "Strict 90-degree orthogonal overhead flat top-down view looking straight down at the top surface, showcasing the continuous horizontal wood grain patterns."
            }

        return {
            "category": category,
            "parts_str": parts_str,
            "wood_parts_ais": wood_parts_ais,
            "mirror_optics": mirror_optics,
            "geometry_clone": geometry_clone,
            "dimensions_rule": dimensions_rule,
            "width_cm": width_cm,
            "depth_cm": depth_cm,
            "height_cm": height_cm,
            "diam_cm": diam_cm,
            "neg_add": neg_add,
            "v11_angles": v11_angles,
            "v21_angles": v21_angles
        }

    def generate_vistas_prompts(
        self,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        furniture_filenames: Optional[List[str]] = None,
        wood_filenames: Optional[List[str]] = None,
        reference_filenames: Optional[List[str]] = None,
        tipo_mueble_usuario: str = "",
        medidas_usuario: str = "",
        foto_refs: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Genera el set oficial unificado de 5 vistas canónicas de catálogo comercial en 8K.
        Garantiza 100% consistencia de identidad física (mismo mueble, color, textura y geometría)
        sobre fondo blanco puro #FFFFFF con 0% sombras de piso, optimizado para todos los modelos
        de Gemini / Nano Banana en Google AI Studio y ChatGPT / DALL-E 3.
        """
        ma = furniture_analysis or {}
        fa = fabric_analysis or {}
        wa = wood_analysis or {}

        if tipo_mueble_usuario and tipo_mueble_usuario.strip():
            furn_item = tipo_mueble_usuario.strip()
        else:
            furn_item = ma.get("furniture_item", furniture_name)
            if "directives:" in str(furn_item).lower():
                furn_item = furniture_name
            if not furn_item:
                furn_item = furniture_name

        geom_struct = ma.get("geometric_structure", "authentic 3D structural geometry and proportions from reference photos")
        existing_mats = ma.get("existing_materials", "authentic materials and finishes from reference photos")
        if "original fabric and wood finish" in existing_mats or "original materials" in existing_mats:
            existing_mats = "authentic materials and surface finishes from reference photos"

        # Inyectar Tipo de Mueble y Medidas si no están ya en notas_usuario
        notes_parts = []
        if notas_usuario and notas_usuario.strip():
            notes_parts.append(notas_usuario.strip())
        if tipo_mueble_usuario and tipo_mueble_usuario.strip() and tipo_mueble_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"TARGET ITEM / TIPO DE MUEBLE: {tipo_mueble_usuario.strip()}")
        if medidas_usuario and medidas_usuario.strip() and medidas_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"EXACT 1:1 REAL-WORLD SCALE & DIMENSIONS: {medidas_usuario.strip()}. Maintain strict physical scale, leg-to-body ratios, and structural proportions.")
        if foto_refs and isinstance(foto_refs, dict):
            ref_lines = [f'    {k.capitalize()}: "{v}"' for k, v in foto_refs.items() if v]
            if ref_lines:
                notes_parts.append("IMAGE ASSET FILENAME ANCHORS (Strict Visual Reference):\n" + "\n".join(ref_lines))

        combined_notes = "\n".join(notes_parts)

        # Detección Universal de Perfil de Mueble, Medidas y Óptica
        profile = self._detect_furniture_profile(furn_item, combined_notes, geom_struct)
        is_mirror = (profile["category"] == "mirror")
        hardware_str = self._build_photo_hardware_str()
        white_bg = self._build_white_isolation_str(is_mirror=is_mirror)
        mirror_optics_dalle = f"The central glass pane is an authentic high-clarity 4mm silvered reflective mirror with real optical physics, subtle diffuse studio highlight gradient, and a visible perimeter bevel where it joins the inner timber frame rebate." if is_mirror else ""

        user_notes_clean = combined_notes
        if user_notes_clean:
            user_directives_block = f"""[MANDATORY USER OVERRIDE DIRECTIVES]:
* {user_notes_clean}
* Strictest adherence required: Ensure every specification, dimension, color tone, and material above is natively integrated without exceptions."""
            materials_with_notes = f"{existing_mats} (User note: {user_notes_clean})"
        else:
            user_directives_block = ""
            materials_with_notes = existing_mats

        # Construcción de nombres de archivos para identificación transparente de tokens
        furn_file_str = ", ".join(f"'{fn}'" for fn in furniture_filenames) if furniture_filenames else f"'{furniture_name}'"
        wood_file_str = ", ".join(f"'{fn}'" for fn in wood_filenames) if wood_filenames else ""
        ref_file_str = ", ".join(f"'{fn}'" for fn in reference_filenames) if reference_filenames else ""

        mat_rules = []
        id_blocks = [
            f"- IMAGE 1 (TARGET FURNITURE) [File: {furn_file_str}]: Reference for 3D model, proportions, silhouette, and joinery ('{furn_item}')."
        ]

        has_wood_sample = bool(wa) or ma.get("has_wood_sample", False)

        if has_wood_sample:
            w_name = wa.get("name", "Roble Claro Natural / White Oak Swatch") if wa else "Roble Claro Natural / White Oak Swatch"
            w_color = wa.get("color_description", materials_with_notes) if wa else materials_with_notes
            w_texture = wa.get("texture_detail", "authentic wood grain pores") if wa else "authentic wood grain pores"
            w_light = wa.get("light_interaction", "satin matte sheen") if wa else "satin matte sheen"

            if "fallback" in w_name.lower() or "detected" in str(w_color).lower() or not w_color:
                w_name = "Roble Claro Natural / White Oak Swatch"
                w_color = "warm light honey natural timber tone with subtle amber undertones"
                w_texture = "fine continuous horizontal wood grain pores, smooth satin finish"
                w_light = "matte satin sheen"

            wood_label = f" [File: {wood_file_str}]" if wood_file_str else ""
            id_blocks.append(
                f"- IMAGE 2 (WOOD / FINISH SWATCH) [100% GROUND TRUTH]{wood_label}: Primary source of truth for wood species, continuous grain flow, stain tone, warmth, and surface sheen ('{w_name}': {w_color}, {w_texture}, {w_light})."
            )
            mat_rules.append(f"""CRITICAL MATERIAL & WOOD GRAIN LOCK:
* 100% UNIFORM MONOLITHIC FINISH: All wooden components ({profile['parts_str']}) MUST sample and match the EXACT wood finish from IMAGE 2 ('{w_name}': {w_color}, {w_texture}).
* ZERO TWO-TONE ACCENTS: STRICTLY FORBIDDEN to introduce contrasting shades, dark walnut patches, or two-tone mismatches. All surfaces share identical continuous grain flow, color saturation, and satin matte sheen.
* CONTINUOUS GRAIN FLOW: Natural continuous horizontal wood grain flow across all adjacent wooden surfaces.""")

            ais_image_header = f"""• Image 1 (Attached Photo - Target Furniture): 3D model, joinery, and 1:1 scale of '{furn_item}'.
• Image 2 (Attached Photo - Wood Swatch Ground Truth): Exact wood species, grain, and stain tone ('{w_name}': {w_color}, {w_texture})."""

            mat_directive_label = "1. 100% FROZEN PHYSICAL IDENTITY LOCK (MONOLITHIC WOOD):"
            mat_directive_body = f"Clone 100% monolithic wood species, anatomical grain flow, stain tone, warmth, and surface sheen directly from Image 2 ('{w_name}': {w_color}, {w_texture}) across all wooden surfaces ({profile['wood_parts_ais']}) in every view. Continuous horizontal grain flow. ZERO two-tone contrast; NO dark walnut or mismatched tones. Preserve identical timber tone and saturation across every single turn."

            dalle_wood_summary = f"Image 2: '{w_name}' ({w_color}, {w_texture})"
            dalle_title_suffix = f" in authentic {w_name} finish"

            dalle_mat_section = f"""Material & Wood Fidelity:
Crafted from authentic solid wood with continuous grain flow. Sample and replicate the exact timber stain tone, warm amber undertones, fine open pores, and satin finish from {dalle_wood_summary}. All wooden components ({profile['parts_str']}) share identical monolithic timber color and saturation without any two-tone mismatch, desaturation, or bleaching. {mirror_optics_dalle}"""

        else:
            # CASILLA 1 SOLA: El mueble ya contiene los materiales y acabados correctos en su foto original
            mat_rules.append(f"""CRITICAL MATERIAL & SURFACE FINISH FIDELITY - CASILLA 1 MASTER:
* 100% AUTHENTIC REPLICATION FROM IMAGE 1: Replicate 100% of the authentic materials, surface textures, colors, and finishes directly from Image 1 across all components ({profile['parts_str']}).
* DUAL-TONE & MULTI-MATERIAL PRESERVATION: Strictly preserve all contrasting materials, two-tone finishes, and textures exactly as shown in Image 1 (e.g. natural stone/marble surfaces, mineral veining, matte black sculptural bases, metals, upholstery, or timber). ZERO artificial uniformization.
* ZERO UNWANTED REDESIGN: Strictly forbidden to replace non-wood materials with generic wood, add unwanted doors/aprons, or force uniform monochromatic finish where contrasts exist in the prototype.""")

            ais_image_header = f"""• Image 1 (Attached Photo - Target Furniture & Authentic Materials): 3D model, authentic architecture, and genuine materials/textures of '{furn_item}' ({existing_mats})."""

            mat_directive_label = "1. 100% FROZEN PHYSICAL IDENTITY LOCK (COLOR, TEXTURE & MATERIAL):"
            _is_mirror_item = (profile["category"] == "mirror")
            mat_directive_body = f"Sample and freeze 100% of the authentic materials, exact color palette/saturation, surface textures, and finishes directly from Image 1 across all components ({profile['wood_parts_ais']}). Strictly maintain absolute cross-turn consistency: identical tabletop color/texture (e.g. natural stone, marble veining, or timber), identical base/legs color (e.g. matte black sculptural base, sphere and column architecture), and identical surface sheen. Maintain all natural color contrasts and dual-tones without bleaching, hue shifts, or material substitution. ZERO color changes, ZERO material variation across turns."

            if _is_mirror_item:
                mat_directive_body = f"Sample and freeze 100% of the authentic wood color, grain and satin finish of the frame, and the clear silvered mirror glass, directly from Image 1 ({profile['wood_parts_ais']}). Identical wood tone, identical grain flow and identical glass clarity in every view. ZERO color change, ZERO material substitution."

            dalle_wood_summary = f"Image 1: '{furn_item}', authentic materials and surface finishes ({existing_mats})"
            dalle_title_suffix = f", preserving authentic materials, dual-tone finishes, and structural geometry directly from original reference photo (Image 1)"

            dalle_mat_section = f"""Material & Surface Finish Fidelity:
Crafted from authentic materials matching Image 1 ({dalle_wood_summary}). Replicate genuine tabletop materials (e.g. natural stone, marble surface texture, or lacquer) and base finishes (e.g. matte black sculptural base, metals, or joinery). Preserve all authentic contrasting dual-tones and structural finishes with 0% distortion. {mirror_optics_dalle}"""

        if fa:
            f_name = fa.get("name", "Fabric Sample")
            f_color = fa.get("color_description", "")
            f_texture = fa.get("texture_detail", "")
            f_light = fa.get("light_interaction", "")
            id_blocks.append(
                f"- IMAGE 3 (FABRIC SWATCH REFERENCE): Reference for upholstery textile weave and color ('{f_name}': {f_color}, {f_texture}, {f_light})."
            )
            mat_rules.append(f"""UPHOLSTERY FABRIC LOCK:
* Apply exact upholstery weave and color from FABRIC SWATCH ('{f_name}'). Micro-texture realism, 0% color shift.""")

        if ref_file_str:
            id_blocks.append(
                f"- AUXILIARY REFERENCES [Files: {ref_file_str}]: Auxiliary reference views for rear joints and hidden structural angles."
            )

        # Candado de medidas y proporciones 3D dinámico por categoría
        lock_parts = [profile["geometry_clone"]]
        if profile["dimensions_rule"]:
            lock_parts.append(profile["dimensions_rule"])
        if profile["mirror_optics"]:
            lock_parts.append(profile["mirror_optics"])
        proportions_lock = "\n".join(lock_parts)

        materials_final_block = "\n".join(mat_rules) + "\n" + proportions_lock
        image_id_final_block = "[INPUT IMAGE REFERENCES]:\n" + "\n".join(id_blocks)

        dalle_dimensions = profile["dimensions_rule"].replace("• ", "") if profile["dimensions_rule"] else ""

        v21_a = profile["v21_angles"]
        vistas_specs = [
            {
                "id": "vista_frontal",
                "label": "Vista 1: Frontal Directa (0°)",
                "short_name": "Frontal 0°",
                "icon": "🖼️",
                "angle_desc": v21_a["vista_2_1_frontal"],
                "dalle_angle": f"Direct flat 0-degree frontal view, eye-level lens, centered horizon. {v21_a['vista_2_1_frontal']}"
            },
            {
                "id": "vista_perspectiva_3_4",
                "label": "Vista 2: 3/4 Perspectiva Comercial (45°)",
                "short_name": "3/4 Perspectiva 45°",
                "icon": "📐",
                "angle_desc": v21_a["vista_2_1_perspectiva"],
                "dalle_angle": f"3/4 commercial perspective angle looking at front and side depth at 45 degrees. {v21_a['vista_2_1_perspectiva']}"
            },
            {
                "id": "vista_lateral",
                "label": "Vista 3: Lateral Perfil Estricto (90°)",
                "short_name": "Lateral 90°",
                "icon": "➡️",
                "angle_desc": v21_a["vista_2_1_lateral"],
                "dalle_angle": f"Strict orthogonal 90-degree lateral side profile elevation. {v21_a['vista_2_1_lateral']}"
            },
            {
                "id": "vista_picada_alta",
                "label": "Vista 4: Picada Alta / Semi-Cenital (60°-70°)",
                "short_name": "Picada Alta 65°",
                "icon": "↗️",
                "angle_desc": v21_a["vista_2_1_picada_frontal"],
                "dalle_angle": f"Elevated high-angle shot from above at 65 degrees looking down at the front and top. {v21_a['vista_2_1_picada_frontal']}"
            },
            {
                "id": "vista_superior_cenital",
                "label": "Vista 5: Superior Cenital Plano Directo (90° Desde Arriba)",
                "short_name": "Superior Cenital 90°",
                "icon": "🔝",
                "angle_desc": v21_a["vista_2_1_superior_cenital"],
                "dalle_angle": f"Pure 90-degree orthogonal flat overhead top-down view looking straight down at the top surface. {v21_a['vista_2_1_superior_cenital']}"
            }
        ]

        user_notes_ais = f"\n* DIRECTIVA OBLIGATORIA: {user_notes_clean}" if user_notes_clean else ""

        # Líneas adicionales de perfil para Google AI Studio
        ais_extra_directives = []
        if profile["dimensions_rule"]:
            ais_extra_directives.append(profile["dimensions_rule"])
        if profile["mirror_optics"]:
            ais_extra_directives.append(profile["mirror_optics"])
        ais_extra_block = "\n".join(ais_extra_directives) + "\n" if ais_extra_directives else ""

        # Preparación de medidas exactas para el Dibujo Técnico (Cotas) y Entorno
        w_val = profile.get("width_cm")
        d_val = profile.get("depth_cm")
        h_val = profile.get("height_cm")
        diam_val = profile.get("diam_cm")

        lineas_medidas = []
        if h_val:
            lineas_medidas.append(f"Alto: {int(h_val)}")
        if w_val:
            lineas_medidas.append(f"Ancho: {int(w_val)}")
        if d_val:
            lineas_medidas.append(f"Fondo: {int(d_val)}")
        if diam_val:
            lineas_medidas.append(f"Diámetro: {int(diam_val)}")

        if not lineas_medidas and medidas_usuario:
            lineas_medidas.append(f"Medidas exactas: {medidas_usuario.strip()}")
        elif not lineas_medidas:
            lineas_medidas = ["Alto: [Según diseño]", "Ancho: [Según diseño]", "Fondo: [Según diseño]"]

        medidas_bloque_str = "\n".join(lineas_medidas)
        resumen_medidas_ais = ", ".join(lineas_medidas)

        if profile["category"] == "mirror":
            no_redesign_ais = "Keep the exact organic asymmetric outline of the frame and glass from Image 1. Do NOT make it round, oval or rectangular, do NOT add legs, stands, shelves, doors or drawers."
        else:
            no_redesign_ais = "Do NOT alter leg architecture, do NOT redesign the tabletop or base, do NOT add cabinet doors, drawers, or aprons."

        individual_results = []
        # Vistas 1 a 5: Tomas de Estudio en Fondo Blanco
        for v in vistas_specs:
            prompt_ais = f"""[MODEL: GOOGLE AI STUDIO / GEMINI (NANO BANANA / FLASH / PRO) | COMMERCIAL PHOTOGRAPHY]
TASK: Generate a hyper-realistic commercial catalog photograph of the EXACT physical furniture piece from Image 1 in {v['label']} on pure white background.

{ais_image_header}

DIRECTIVES:
{mat_directive_label} {mat_directive_body}
2. 100% 3D GEOMETRY & SCALE FIDELITY: Strictly preserve the identical 3D model, joinery, and physical architecture ({geom_struct}) from Image 1. Enforce exact 1:1 real-world scale.{user_notes_ais}
{ais_extra_block}3. VIEW: {v['label']} - {v['angle_desc']} (Preserving identical color, texture, and geometry from Image 1).
4. STUDIO & ZERO SHADOWS: Pure seamless solid digital white background (#FFFFFF). STRICTLY ZERO GROUND SHADOWS, 0% drop shadows, 0% floor contact shadows, zero floor reflections. Crisp product cutout on pure white void, 5400K commercial lighting, razor-sharp 8K photo.

Negative Prompt: ground shadows, floor shadows, drop shadows, floor reflection, grey floor, room, interior, CGI, 3D render, cartoon, plastic, color shift, changed material, redesigned base, altered legs, cabinet doors, drawers, unwanted apron, distorted geometry, text, labels, watermark."""

            prompt_dal = f"""A master commercial catalog photograph of the {furn_item} ('{furniture_name}'){dalle_title_suffix}.
Camera Perspective: {v['dalle_angle']}
CRITICAL: Only 1 single furniture object perfectly centered in the frame. Standalone product photograph, no collage, no split view. Maintain 100% identical color, material texture, and geometry from Image 1.

{dalle_mat_section}

Topological Geometry & Proportions:
Strictly preserve the frozen physical prototype proportions, joinery, and natural orientation ({geom_struct}). {dalle_dimensions}
{user_directives_block if user_notes_clean else ""}

Lighting & Commercial Studio Environment:
Set against a pure seamless solid digital white background (#FFFFFF) with 0% ground shadows, 0% drop shadows, 0% floor contact shadows, pure digital cutout. Illuminated by balanced commercial catalog studio strobe lighting (5400K) with soft diffuse fill, edge-to-edge crystalline sharpness.
Negative Prompt: ground shadows, floor shadows, drop shadows, floor reflections, room, two-tone finish, altered legs, text, watermark."""

            individual_results.append({
                "id": v["id"],
                "label": v["label"],
                "short_name": v["short_name"],
                "icon": v["icon"],
                "google_ai_studio": prompt_ais,
                "chatgpt_dalle3": prompt_dal
            })

        # Vista 6: Dibujo Técnico Isométrico con Medidas (Cotas)
        prompt_ais_v6 = f"""[MODEL: GOOGLE AI STUDIO / GEMINI (NANO BANANA / FLASH / PRO) | DIBUJO TÉCNICO ISOMÉTRICO CON COTAS]
TASK: Generate a pure minimalist technical isometric line-art blueprint diagram with dimension arrows and numbers of the EXACT furniture from Image 1.

Imagen cargada (fotos del producto):
• Image 1: {furn_item} ('{furniture_name}')
*Categoría de muebles para interior y exterior
*Son productos autorizados por proveedores

Creaciones de la Imagen:
*Tamaño: 2080x2080 
*Fondo: Blanco puro (#FFFFFF)

Instrucciones para crear del dibujo:
*Imágenes ilustrativas de técnicas isométricas, puramente lineales y minimalistas (sin sombras ni texturas)
*Posición: Centrado y con un espacio a cada lado de 30% 
*Vista: Isométrica
*Perspectiva: la toma debe de ser desde arriba debe de ser 25% hacia arriba
*No generar o crear: No color, sin sombras ni texturas, únicamente trazos lineales negros nítidos (#000000)
*Posición: Centrado y con espacio a cada lado de 30% 

Instrucciones de las medidas:
*Altura: Al costado del mueble (siempre al lado izquierdo)
*Fondo: Al costado (por la parte de abajo izquierda)
*Ancho: Al enfrente del mueble (siempre por la parte de abajo)
*No generes o coloques: No colocar más de 3 medidas (únicamente las solicitadas)

Instrucciones de los números:
*Tamaño: -90% Menor al tamaño total del dibujo
*Posición en las flechas: centrados en las flechas a un costado, arriba o abajo según sea la medida 
*Posición general: que empiece desde la izquierda a derecha (horizontal)
*Color: Negro 1% más negro (#000000)
*Separación: 10 puntos de separación a las flechas
*No generes o coloques: Números en medio de las líneas, Texto, Letras adicionales

Instrucciones de las flechas:
*Tamaño: desde donde inicia hasta donde acaba el dibujo
*Color: Negro (#000000)
*Diseño: de 2 puntas, en el Inicio y final (Flecha) sin líneas intermedias, mismo grosor que el dibujo
*Posición: 5 puntos de separación al dibujo 
*Dirección: Paralelo al dibujo según sea la medida 

Medidas a colocar:  
{medidas_bloque_str}

Negative Prompt: color, shading, gradients, realistic textures, floor shadows, drop shadows, 3D render, photographic room, watermark, extraneous text."""

        prompt_dal_v6 = f"""Technical isometric blueprint diagram of the {furn_item} ('{furniture_name}') from Image 1.
Clean minimalist black-and-white isometric line drawing on a pure solid white background (#FFFFFF) with zero color, zero shading, and zero textures.
Includes technical dimension arrows parallel to the furniture edges with dimension numbers:
{medidas_bloque_str}
Height arrow on the left side, depth arrow on the lower-left, width arrow along the front bottom.
Crisp architectural line art, high resolution, centered composition with 30% margin on all sides.
Negative Prompt: color, photographic, gradients, shadows, 3D render, room background, watermark."""

        individual_results.append({
            "id": "vista_plano_tecnico",
            "label": "Vista 6: 📏 Dibujo Técnico Isométrico con Medidas (Cotas)",
            "short_name": "Plano con Medidas",
            "icon": "📏",
            "google_ai_studio": prompt_ais_v6,
            "chatgpt_dalle3": prompt_dal_v6
        })

        # Vista 7: Fotografía en Entorno Realista (Casa de Cliente - Vista Lejana)
        prompt_ais_v7 = f"""[MODEL: GOOGLE AI STUDIO / GEMINI (NANO BANANA / FLASH / PRO) | FOTOGRAFÍA EN ENTORNO REALISTA - CASA DE CLIENTE]
TASK: Place the authentic furniture piece from Image 1 into a luxury client home interior as a distant wide-angle architectural shot.

• Image 1 (Target Furniture Master Reference): 3D model, authentic architecture, exact colors and genuine materials/textures of '{furn_item}'.

DIRECTIVES FOR CLIENT HOME INTEGRATION:
1. DISTANT WIDE ARCHITECTURAL PERSPECTIVE (VISTA DE LEJOS): A wide-angle architectural interior photograph capturing the luxury residential living space from a distant perspective. The furniture piece is positioned naturally in the room, captured from afar with wide lens perspective, maintaining full room context.
2. 100% TRUE-TO-SCALE REAL-WORLD PROPORTIONS: Place the furniture piece at its EXACT real-world dimensions ({resumen_medidas_ais}). Maintain strict physical scale and height-to-width proportions relative to the room, rug, and surrounding furniture.
3. DELIBERATE CONTRASTING ROOM PALETTE: The surrounding environment (walls, flooring, area rug, and decor) uses a complementary neutral architectural palette that deliberately CONTRASTS with the furniture's colors and finishes to make the product stand out cleanly and prominently. ZERO color blending with the background.
4. LIVED-IN LUXURY CLIENT HOME INTERIOR: Furnished naturally as a sophisticated client's home—grounded upon an organic woven wool area rug, accompanied by elegant designer furniture (curved modern sofa in neutral tones, subtle large-scale textured canvas artwork, architectural archways, and large sheer floor-to-ceiling linen drapes).
5. NATURAL LIGHTING & SEAMLESS GROUNDING: Soft morning daylight streams in naturally through side linen drapes, casting gentle ambient contact shadows under the legs/base to anchor the furniture realistically and organically to the floor/rug.
6. PHOTOREALISM & SHARPNESS: Shot on medium format camera with 35mm wide architectural lens at f/8, ultra-realistic interior design commercial photography, razor-sharp focus on the furniture with natural optical depth of field.

Negative Prompt: cartoon, CGI, 3D render, plastic, oversaturated, distorted scale, giant furniture, miniature furniture, matching wall colors that hide the furniture, clutter, blur, watermark, text."""

        prompt_dal_v7 = f"""A wide architectural interior commercial photograph capturing a luxury high-end client home salon from a distant perspective, featuring the {furn_item} ('{furniture_name}') from Image 1.
Placed in true-to-scale real-world proportions ({resumen_medidas_ais}) atop a soft neutral area rug.
The surrounding room environment deliberately uses soft neutral tones that contrast with the furniture's authentic color and material finish, ensuring the product stands out prominently.
Decorated as a genuine client's home with a distant curved sofa, architectural arched walls, large textured wall canvas, and sheer floor-to-ceiling linen drapes letting in soft natural morning daylight.
Professional wide-angle architectural lens, edge-to-edge sharpness, photorealistic residential interior photography.
Negative Prompt: cartoon, 3D render, CGI, distorted scale, matching colors that blend the furniture into the wall, blur, watermark."""

        individual_results.append({
            "id": "vista_entorno_cliente",
            "label": "Vista 7: 🏡 Entorno Realista en Casa de Cliente (Vista Lejana)",
            "short_name": "Entorno Casa Cliente",
            "icon": "🏡",
            "google_ai_studio": prompt_ais_v7,
            "chatgpt_dalle3": prompt_dal_v7
        })

        # 1 SOLO PROMPT MAESTRO TOKEN-OPTIMIZADO PARA GOOGLE AI STUDIO / GEMINI WEB (Nano Banana / Flash / Pro)
        prompt_maestro_ais = f"""[MODEL: GOOGLE AI STUDIO / GEMINI (NANO BANANA / FLASH / PRO) | 7-PIECE COMPLETE COMMERCIAL CATALOG PACK · PURE WHITE #FFFFFF]
TASK: Generate ALL 7 SEPARATE, STANDALONE high-quality commercial studio photographs (NEVER a collage or grid) for the EXACT physical furniture piece from Image 1 on pure solid white background #FFFFFF (RGB 255,255,255) with 0% shadows.

{ais_image_header}

DIRECTIVES:
{mat_directive_label} {mat_directive_body}
- STRICT IDENTITY LOCK: DO NOT modify the furniture's texture, color, wood grain, finish, or 3D geometry in any view (unless an attached swatch explicitly specifies a material swap) — change ONLY the camera angle cleanly for each of the 7 requested views.
2. 100% 3D GEOMETRY & SCALE FIDELITY: Strictly preserve the identical 3D model, joinery, and physical architecture ({geom_struct}) from Image 1. Enforce exact 1:1 real-world physical scale. {no_redesign_ais}{user_notes_ais}
{ais_extra_block}3. PURE SOLID WHITE BACKGROUND & ZERO SHADOWS (ALL 7 VIEWS): {white_bg.capitalize()}. STRICTLY ZERO GROUND SHADOWS, 0% drop shadows, 0% floor contact shadows, zero floor reflections across ALL 7 views.
4. 8K COMMERCIAL PRODUCT PHOTOGRAPHY & REALISM: Shot on 100MP medium-format camera, 80mm prime lens at f/11 for edge-to-edge crystalline sharpness, balanced 5400K commercial studio lighting with soft fill, ultra-realistic photorealistic textures.

EXECUTION (7 SEPARATE STANDALONE FILES — NO COLLAGE / NO GRID):
CRITICAL ROTATION RULE: Every view MUST show the SAME object from a DIFFERENT camera angle, as if the camera physically orbits the fixed object. NEVER repeat the previous angle and NEVER just re-output Image 1 as-is.
If your platform supports emitting multiple separate standalone images in one response, generate ALL 7 standalone views right now (Vista 1 through Vista 7). Otherwise generate ONLY Vista 1 immediately and conclude with: "📸 Vista 1 generada. Escribe 'foto' para generar la Vista 2 (3/4 Izquierda 45°)." — then emit each next numbered view one per turn when the user replies 'foto':
  1. Vista 1: Frontal Directa 0° ({v21_a['vista_2_1_frontal']}. Preserving 100% identical color, texture, and geometry from Image 1 on solid pure white #FFFFFF with 0% ground shadows.).
  2. Vista 2: 3/4 Izquierda 45° (Commercial 3/4 perspective ~45° FACING TOWARD THE LEFT; {v21_a['vista_2_1_perspectiva']}. Preserving identical color, texture, and geometry on pure white #FFFFFF with 0% ground shadows.).
  3. Vista 3: Lateral Perfil Estricto 90° ({v21_a['vista_2_1_lateral']}. Preserving identical color, texture, and geometry on pure white #FFFFFF with 0% ground shadows.).
  4. Vista 4: Picada Alta / Semi-Cenital 65° ({v21_a['vista_2_1_picada_frontal']}. Preserving identical color, texture, and geometry on pure white #FFFFFF with 0% ground shadows.).
  5. Vista 5: Superior Cenital Plano 90° ({v21_a['vista_2_1_superior_cenital']}. Preserving identical color, texture, and geometry on pure white #FFFFFF with 0% ground shadows.).
  6. Vista 6: Dibujo Técnico Isométrico con Medidas (Plano lineal isométrico minimalista en líneas negras #000000 sobre fondo blanco puro #FFFFFF sin color ni sombras, flechas y cotas exactas: {resumen_medidas_ais}).
  7. Vista 7: 3/4 Posterior / Trasera (Clean rear 3/4 commercial view showing back structure/upholstery and side depth on pure solid white #FFFFFF with 0% ground shadows).

Negative Prompt: collage, grid, multiple views in one image, ground shadows, floor shadows, drop shadows, floor reflection, grey floor, room, interior background, CGI, 3D render, cartoon, plastic, color shift, modified texture, modified color, changed material, redesigned base, altered legs, cabinet doors, drawers, unwanted apron, distorted geometry, text, labels, watermark."""

        # 1 SOLO PROMPT MAESTRO PARA CHATGPT / OPENAI
        prompt_maestro_dal = f"""Commercial catalog complete series: Generate ALL 7 SEPARATE STANDALONE high-quality studio catalog photographs (NEVER combine into a collage, grid, or split canvas) for the {furn_item} ('{furniture_name}'){dalle_title_suffix} on pure solid white #FFFFFF (0% shadows).

If your interface supports emitting multiple separate image files in one turn, generate all 7 standalone images now; otherwise output Image 1 now and each subsequent view one per turn when the user replies 'foto'. DO NOT modify original color, texture, or geometry unless a swatch is attached.

1. FIRST IMAGE (View 1): Direct Front View (0° flat frontal elevation: {v21_a['vista_2_1_frontal']}) on pure white #FFFFFF (0% shadows).
2. SECOND IMAGE (View 2): 3/4 Left Perspective View (45° facing toward the LEFT: {v21_a['vista_2_1_perspectiva']}) on pure white #FFFFFF (0% shadows).
3. THIRD IMAGE (View 3): Strict Lateral Side Profile (90° orthogonal: {v21_a['vista_2_1_lateral']}) on pure white #FFFFFF (0% shadows).
4. FOURTH IMAGE (View 4): Elevated High-Angle Semi-Top View (60°-70°: {v21_a['vista_2_1_picada_frontal']}) on pure white #FFFFFF (0% shadows).
5. FIFTH IMAGE (View 5): Pure 90-Degree Orthogonal Flat Overhead Top-Down View ({v21_a['vista_2_1_superior_cenital']}) on pure white #FFFFFF (0% shadows).
6. SIXTH IMAGE (View 6): Technical Isometric Blueprint Drawing with Dimension Arrows ({resumen_medidas_ais}). Pure minimalist black line art on pure white #FFFFFF with zero color/shading.
7. SEVENTH IMAGE (View 7): Rear 3/4 Catalog View showing back structure/upholstery and side depth cleanly on pure solid white #FFFFFF (0% shadows).

{dalle_mat_section}

Topological Geometry & Proportions:
Strictly duplicate the frozen physical prototype silhouette, joinery, and natural orientation ({geom_struct}). Maintain identical dimensions and architecture. {dalle_dimensions}
{user_directives_block if user_notes_clean else ""}

Lighting & Environment:
Set ALL 7 views against a pure seamless solid digital white background (#FFFFFF, RGB 255,255,255) with 0% ground shadows, 0% drop shadows, 0% floor contact shadows, and 0% reflections. Studio strobe lighting (5400K).
Negative Prompt: collage, grid, ground shadows, floor shadows, drop shadows, floor reflections, room, interior, modified texture, modified color, two-tone finish, altered legs, text, watermark."""

        return {
            "google_ai_studio": prompt_maestro_ais,
            "chatgpt_dalle3": prompt_maestro_dal,
            "midjourney_v6": f"7 commercial luxury catalog shots of {furn_item}, {geom_struct}, pure solid white background #FFFFFF, 0% shadows, {hardware_str} --no ground shadows, floor shadows, collage --ar 1:1 --v 6.1 --style raw",
            "individual_vistas": individual_results
        }

    def generate_vistas_1_1_prompts(self, *args, **kwargs) -> Dict[str, Any]:
        return self.generate_vistas_prompts(*args, **kwargs)

    def generate_vistas_2_1_prompts(self, *args, **kwargs) -> Dict[str, Any]:
        return self.generate_vistas_prompts(*args, **kwargs)
    def generate_material_swap_prompts(
        self,
        mode: str,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        furniture_filenames: Optional[List[str]] = None,
        wood_filenames: Optional[List[str]] = None,
        fabric_filenames: Optional[List[str]] = None,
        reference_filenames: Optional[List[str]] = None,
        tipo_mueble_usuario: str = "",
        medidas_usuario: str = "",
        foto_refs: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Genera prompts individuales para CAMBIO DE MATERIAL (Madera, Tela, o Dual)
        con alta densidad de tokens, compatible con Google AI Studio, ChatGPT (DALL-E 3) y Midjourney.
        """
        ma = furniture_analysis or {}
        fa = fabric_analysis or {}
        wa = wood_analysis or {}

        if tipo_mueble_usuario and tipo_mueble_usuario.strip():
            furn_item = tipo_mueble_usuario.strip()
        else:
            furn_item = ma.get("furniture_item", furniture_name)
            if "directives:" in str(furn_item).lower():
                furn_item = furniture_name
            if not furn_item:
                furn_item = furniture_name
        geom_struct = ma.get("geometric_structure", "original structural geometry")
        existing_mats = ma.get("existing_materials", "original materials")
        camera_angle = ma.get("camera_angle", "0-degree frontal and 3/4 perspective")

        # Inyectar Tipo de Mueble y Medidas si no están ya en notas_usuario
        notes_parts = []
        if notas_usuario and notas_usuario.strip():
            notes_parts.append(notas_usuario.strip())
        if tipo_mueble_usuario and tipo_mueble_usuario.strip() and tipo_mueble_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"TARGET ITEM / TIPO DE MUEBLE: {tipo_mueble_usuario.strip()}")
        if medidas_usuario and medidas_usuario.strip() and medidas_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"EXACT 1:1 REAL-WORLD SCALE & DIMENSIONS: {medidas_usuario.strip()}. Maintain strict physical scale, leg-to-body ratios, and structural proportions.")
        if foto_refs and isinstance(foto_refs, dict):
            ref_lines = [f'    {k.capitalize()}: "{v}"' for k, v in foto_refs.items() if v]
            if ref_lines:
                notes_parts.append("IMAGE ASSET FILENAME ANCHORS (Strict Visual Reference):\n" + "\n".join(ref_lines))

        combined_notes = "\n".join(notes_parts)

        profile = self._detect_furniture_profile(furn_item, combined_notes, geom_struct)
        is_mirror = (profile["category"] == "mirror")
        hardware_str = self._build_photo_hardware_str()
        white_bg = self._build_white_isolation_str(is_mirror=is_mirror)
        mirror_optics_dalle = f"The central glass pane is an authentic high-clarity 4mm silvered reflective mirror with real optical physics, subtle diffuse studio highlight gradient, and a visible perimeter bevel where it joins the inner timber frame rebate." if is_mirror else ""

        user_notes_clean = combined_notes
        if user_notes_clean:
            user_directives_block = f"""[MANDATORY USER OVERRIDE DIRECTIVES]:
* {user_notes_clean}
* Strictest adherence required: Ensure every specification, dimension, color tone, and material above is natively integrated without exceptions."""
            materials_with_notes = f"{existing_mats} (User note: {user_notes_clean})"
        else:
            user_directives_block = ""
            materials_with_notes = existing_mats

        furn_file_str = ", ".join(f"'{fn}'" for fn in furniture_filenames) if furniture_filenames else f"'{furniture_name}'"
        wood_file_str = ", ".join(f"'{fn}'" for fn in wood_filenames) if wood_filenames else ""
        fab_file_str = ", ".join(f"'{fn}'" for fn in fabric_filenames) if fabric_filenames else ""

        w_name = wa.get("name", "Roble Claro Natural / White Oak Swatch") if wa else "Roble Claro Natural / White Oak Swatch"
        w_color = wa.get("color_description", materials_with_notes) if wa else materials_with_notes
        w_texture = wa.get("texture_detail", "authentic wood grain pores") if wa else "authentic wood grain pores"
        w_light = wa.get("light_interaction", "satin matte sheen") if wa else "satin matte sheen"

        if "fallback" in w_name.lower() or "detected" in str(w_color).lower() or not w_color:
            w_name = "Roble Claro Natural / White Oak Swatch"
            w_color = "warm light honey natural timber tone with subtle amber undertones"
            w_texture = "fine continuous horizontal wood grain pores, smooth satin finish"
            w_light = "matte satin sheen"

        f_name = fa.get("name", "Fabric Sample") if fa else "Fabric Sample"
        f_color = fa.get("color_description", "true-to-life textile color") if fa else "true-to-life textile color"
        f_texture = fa.get("texture_detail", "dense textured textile weave") if fa else "dense textured textile weave"
        f_light = fa.get("light_interaction", "matte fabric surface") if fa else "matte fabric surface"

        if mode == "dual":
            wood_label = f" [File: {wood_file_str}]" if wood_file_str else ""
            fab_label = f" [File: {fab_file_str}]" if fab_file_str else ""
            id_block = f"""[INPUT IMAGE REFERENCES]:
- IMAGE 1 (TARGET FURNITURE) [File: {furn_file_str}]: Reference for 3D model, contours, joinery, and proportions ('{furn_item}').
- IMAGE 2 (WOOD SAMPLE){wood_label}: Reference for wood species, continuous grain flow, warmth, and stain tone ('{w_name}': {w_color}, {w_texture}, {w_light}).
- IMAGE 3 (FABRIC SWATCH){fab_label}: Reference for upholstery textile weave, density, and hue ('{f_name}': {f_color}, {f_texture}, {f_light})."""

            prompt_ais = f"""[TASK: COMMERCIAL PRODUCT PHOTOGRAPHY | 8K RAW | STUDIO ISOLATION]
{id_block}

[MANDATORY GENERATION COMMAND]:
Generate and photograph the {furn_item} ('{furniture_name}') isolated as a master e-commerce commercial catalog photograph with strict material replacement:
* UPHOLSTERY FABRIC LOCK: Accurately replace all upholstery fabric with the exact textile weave pattern and chromatic hue from FABRIC SWATCH ('{f_name}': {f_color}, {f_texture}, {f_light}). Scale down weave pattern for macroscopic realism without solid flat washes.
* 100% UNIFORM MONOLITHIC WOOD LOCK: Replace all wooden components ({profile['parts_str']}) using the exact timber species, grain pattern, and stain tone from WOOD SAMPLE ('{w_name}': {w_color}, {w_texture}, {w_light}). Natural continuous grain flow. Zero two-tone mismatch.
* TOPOLOGICAL & GEOMETRIC LOCK: Strictly preserve the exact 3D geometry ({geom_struct}), contours, and proportions from TARGET FURNITURE. Zero distortion.
* EXECUTION DIRECTIVE: Immediately render and output the photographic image. Do not output text-only descriptions or commentary.

{user_directives_block if user_notes_clean else ""}

[ENVIRONMENT & HARDWARE]:
- {white_bg}
- {hardware_str}

Negative Prompt: CGI, 3D render, cartoon, plastic, two-tone finish, wrong wood color, mismatched grain, wrong fabric color, generic fabric, loss of weave, faded texture, altered geometry, perspective distortion, floor shadows, drop shadows, grey backdrop, room, text, labels, watermark{profile['neg_add']}."""

            prompt_dalle = f"""[COMMAND: ULTRA-HD RAW COMMERCIAL PHOTOGRAPHY]
[SHADOWS: 0% ground shadows, 0% drop shadows, pure #FFFFFF digital cutout]
Generate a photorealistic, ultra-high-definition e-commerce catalog image of a {furn_item} ('{furniture_name}').
Crucial Structure: {geom_struct}.
Material Design: The upholstery must be a highly detailed {f_name} ({f_texture}) in {f_color}. The wooden components ({profile['parts_str']}) must be 100% monolithic {w_name} ({w_texture}) with {w_color} and {w_light}. Zero two-tone finish.
{user_directives_block if user_notes_clean else ""}
Environment: {white_bg}
Camera: {hardware_str}
Negative Prompt: CGI, 3D render, shadows, room, two-tone finish, text, watermark{profile['neg_add']}."""

            prompt_mj = f"Commercial product photography, {furn_item} isolated on pure solid white background #FFFFFF, {geom_struct}, upholstered in {f_color} {f_texture}, {w_name} wooden components ({profile['parts_str']}) ({w_color}, {w_texture}). {hardware_str} --no shadows, room, CGI, text --ar 1:1 --v 6.1 --style raw"

        elif mode == "fabric_only":
            fab_label = f" [File: {fab_file_str}]" if fab_file_str else ""
            id_block = f"""[INPUT IMAGE REFERENCES]:
- IMAGE 1 (TARGET FURNITURE) [File: {furn_file_str}]: Reference for 3D model, contours, joinery, and proportions ('{furn_item}').
- IMAGE 2 (FABRIC SWATCH){fab_label}: Reference for upholstery textile weave, yarn density, and hue ('{f_name}': {f_color}, {f_texture}, {f_light})."""

            prompt_ais = f"""[TASK: COMMERCIAL PRODUCT PHOTOGRAPHY | 8K RAW | STUDIO ISOLATION]
{id_block}

[MANDATORY GENERATION COMMAND]:
Generate and photograph the {furn_item} ('{furniture_name}') isolated as a master e-commerce commercial catalog photograph with strict material replacement:
* UPHOLSTERY FABRIC LOCK: Accurately replace all upholstery fabric with the exact textile weave pattern and chromatic hue from FABRIC SWATCH ('{f_name}': {f_color}, {f_texture}, {f_light}). Scale down weave pattern for macroscopic realism without solid flat washes.
* WOOD PRESERVATION LOCK: Strictly preserve the original wooden components from TARGET FURNITURE without altering their original grain or finish.
* TOPOLOGICAL & GEOMETRIC LOCK: Strictly preserve the exact 3D geometry ({geom_struct}), contours, and proportions from TARGET FURNITURE. Zero distortion.
* EXECUTION DIRECTIVE: Immediately render and output the photographic image. Do not output text-only descriptions or commentary.

{user_directives_block if user_notes_clean else ""}

[ENVIRONMENT & HARDWARE]:
- {white_bg}
- {hardware_str}

Negative Prompt: CGI, 3D render, cartoon, plastic, altered wood, wrong fabric color, generic fabric, loss of weave, faded texture, altered geometry, perspective distortion, floor shadows, drop shadows, grey backdrop, room, text, labels, watermark{profile['neg_add']}."""

            prompt_dalle = f"""[COMMAND: ULTRA-HD RAW COMMERCIAL PHOTOGRAPHY]
[SHADOWS: 0% ground shadows, 0% drop shadows, pure #FFFFFF digital cutout]
Generate a photorealistic catalog image of a {furn_item} ('{furniture_name}').
Structure: {geom_struct}. Original wooden parts strictly preserved.
Material: Upholstery meticulously crafted from {f_name} ({f_texture}, {f_color}).
{user_directives_block if user_notes_clean else ""}
Environment: {white_bg}
Camera: {hardware_str}
Negative Prompt: CGI, 3D render, shadows, room, altered wood, text, watermark{profile['neg_add']}."""

            prompt_mj = f"Commercial product photography, {furn_item} isolated on pure solid white background #FFFFFF, {geom_struct}, upholstered in {f_name} ({f_color}, {f_texture}), original wooden parts preserved. {hardware_str} --no shadows, room, CGI, text --ar 1:1 --v 6.1 --style raw"

        else: # wood_only
            wood_label = f" [File: {wood_file_str}]" if wood_file_str else ""
            id_block = f"""[INPUT IMAGE REFERENCES]:
- IMAGE 1 (TARGET FURNITURE) [File: {furn_file_str}]: Reference for 3D model, contours, joinery, and proportions ('{furn_item}').
- IMAGE 2 (WOOD SAMPLE){wood_label}: Reference for wood species, continuous anatomical grain flow, warmth, and stain tone ('{w_name}': {w_color}, {w_texture}, {w_light})."""

            prompt_ais = f"""[TASK: COMMERCIAL PRODUCT PHOTOGRAPHY | 8K RAW | STUDIO ISOLATION]
{id_block}

[MANDATORY GENERATION COMMAND]:
Generate and photograph the {furn_item} ('{furniture_name}') isolated as a master e-commerce commercial catalog photograph with strict material replacement:
* 100% UNIFORM MONOLITHIC WOOD LOCK: Replace all wooden components ({profile['parts_str']}) using the exact timber species, grain pattern, and stain tone from WOOD SAMPLE ('{w_name}': {w_color}, {w_texture}, {w_light}). Natural continuous horizontal grain flow. Zero two-tone mismatch.
* FABRIC PRESERVATION LOCK: Strictly preserve the original upholstery fabric, color, and weave from TARGET FURNITURE without altering cushions or textile parts.
* TOPOLOGICAL & GEOMETRIC LOCK: Strictly preserve the exact 3D geometry ({geom_struct}), contours, and proportions from TARGET FURNITURE. Zero distortion.
* EXECUTION DIRECTIVE: Immediately render and output the photographic image. Do not output text-only descriptions or commentary.

{user_directives_block if user_notes_clean else ""}

[ENVIRONMENT & HARDWARE]:
- {white_bg}
- {hardware_str}

Negative Prompt: CGI, 3D render, cartoon, plastic, two-tone finish, wrong wood color, mismatched grain, altered fabric, changed upholstery, altered geometry, perspective distortion, floor shadows, drop shadows, grey backdrop, room, text, labels, watermark{profile['neg_add']}."""

            prompt_dalle = f"""[COMMAND: ULTRA-HD RAW COMMERCIAL PHOTOGRAPHY]
[SHADOWS: 0% ground shadows, 0% drop shadows, pure #FFFFFF digital cutout]
Generate a photorealistic catalog image of a {furn_item} ('{furniture_name}').
Structure: {geom_struct}. Original upholstery strictly preserved.
Wood Material: Wooden components ({profile['parts_str']}) crafted 100% monolithically from {w_name} ({w_texture}, {w_color}, {w_light}). Zero two-tone finish.
{user_directives_block if user_notes_clean else ""}
Environment: {white_bg}
Camera: {hardware_str}
Negative Prompt: CGI, 3D render, shadows, room, two-tone finish, altered fabric, text, watermark{profile['neg_add']}."""

            prompt_mj = f"Commercial product photography, {furn_item} isolated on pure solid white background #FFFFFF, {geom_struct}, original upholstery preserved, wooden components replaced with {w_name} ({w_color}, {w_texture}, {w_light}). {hardware_str} --no shadows, room, CGI, altered fabric, two-tone finish, text --ar 1:1 --v 6.1 --style raw"

        return {
            "google_ai_studio": prompt_ais,
            "chatgpt_dalle3": prompt_dalle,
            "midjourney_v6": prompt_mj,
            "individual_vistas": []
        }

    def generate_extraction_prompts(
        self,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        tipo_mueble_usuario: str = "",
        medidas_usuario: str = "",
        foto_refs: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Genera prompts para EXTRAER MUEBLE (FONDO BLANCO):
        - Mueble centrado en la foto.
        - Fondo blanco puro seamless (#FFFFFF).
        - CERO sombras (0% ground shadows, 0% drop shadows, sin reflejos).
        - Máxima fidelidad de materiales, colores y geometría.
        """
        ma = furniture_analysis or {}
        if tipo_mueble_usuario and str(tipo_mueble_usuario).strip():
            furn_item = str(tipo_mueble_usuario).strip()
        else:
            furn_item = ma.get("furniture_item") or furniture_name
            if "directives:" in str(furn_item).lower():
                furn_item = furniture_name
        geom_struct = ma.get("geometric_structure", "original structural geometry")
        existing_mats = ma.get("existing_materials", "original materials and colors")
        hardware_str = self._build_photo_hardware_str()
        
        # Inyectar Tipo de Mueble y Medidas si no están ya en notas_usuario
        notes_parts = []
        if notas_usuario and notas_usuario.strip():
            notes_parts.append(notas_usuario.strip())
        if tipo_mueble_usuario and tipo_mueble_usuario.strip() and tipo_mueble_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"TARGET ITEM / TIPO DE MUEBLE: {tipo_mueble_usuario.strip()}")
        if medidas_usuario and medidas_usuario.strip() and medidas_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"EXACT 1:1 REAL-WORLD SCALE & DIMENSIONS: {medidas_usuario.strip()}. Maintain strict physical scale, leg-to-body ratios, and structural proportions.")
        if foto_refs and isinstance(foto_refs, dict):
            ref_lines = [f'    {k.capitalize()}: "{v}"' for k, v in foto_refs.items() if v]
            if ref_lines:
                notes_parts.append("IMAGE ASSET FILENAME ANCHORS (Strict Visual Reference):\n" + "\n".join(ref_lines))

        user_notes_clean = "\n".join(notes_parts)
        if user_notes_clean:
            user_directives_block = f"""
MANDATORY DIRECTIVES APPLIED:
{user_notes_clean}
* Strictly incorporate all user specifications without altering core geometry."""
            materials_with_notes = f"{existing_mats} (User note: {user_notes_clean})"
        else:
            user_directives_block = ""
            materials_with_notes = existing_mats

        has_wood_sample = ma.get("has_wood_sample", False)
        if has_wood_sample:
            preservation_block = f"""PRESERVATION LOCK (WOOD SAMPLE & GEOMETRY FIDELITY):
- WOOD FINISH TRANSFER: Faithfully apply the exact wood species, authentic grain flow, stain tone, warmth, and texture from the wood reference photo ({materials_with_notes}) to all wooden surfaces.
- GEOMETRY & TOPOLOGY: Retain 100% exact structural geometry, leg joinery, cushion contours, armrests, and proportions ({geom_struct}).
- ZERO REDESIGN: Do not modify, reinterpret, or stylize the furniture piece."""
        else:
            preservation_block = f"""PRESERVATION LOCK (CASILLA 1 FIDELITY):
- MATERIALS & TEXTURES: Lock exact wood finish, species, authentic grain flow, stain tone, and fabric weave texture ({materials_with_notes}).
- GEOMETRY & TOPOLOGY: Retain 100% exact structural geometry, leg joinery, cushion contours, armrests, and proportions ({geom_struct}).
- ZERO REDESIGN: Do not modify, reinterpret, or stylize the furniture piece."""

        # Prompt para Google AI Studio / Imagen 3
        prompt_ais = f"""[TASK: ISOLATED PRODUCT PHOTOGRAPHY - PURE WHITE BACKGROUND CUTOUT]
Photograph the {furn_item} ('{furniture_name}') shown in the reference image, isolated as a clean digital commercial catalog cutout.

CRITICAL POSITIONING & ISOLATION:
- SUBJECT POSITION: The furniture piece must be placed dead-center in the composition with balanced margins.
- BACKGROUND: Pure solid seamless white background (#FFFFFF) across the entire frame.
- ZERO SHADOWS MANDATE: 0% ground shadows, 0% drop shadows, 0% contact floor shadows, 0% cast shadows. Zero floor reflections. Clean crisp edges with absolute isolation from any background elements.
- NO PROPS: No walls, no floors, no interior decor, no studio equipment, no backdrop stands.

{preservation_block}

{user_directives_block if user_notes_clean else ""}
CAMERA & HARDWARE:
{hardware_str}

Negative Prompt: ground shadows, floor shadows, drop shadows, cast shadow, ambient occlusion shadow, grey backdrop, gradient background, floor texture, room interior, wall, floorboards, text, labels, watermark, brand logo, border, frame, altered geometry, altered wood color, CGI, 3D render, cartoon, oversmoothed."""

        # Prompt para ChatGPT / DALL-E 3
        prompt_dalle = f"""[COMMAND: COMMERCIAL ISOLATED FURNITURE CUTOUT ON PURE WHITE BACKGROUND]
[SHADOWS: 0% GROUND SHADOWS, 0% DROP SHADOWS, 0% CONTACT SHADOWS, ZERO REFLECTIONS]
[BACKGROUND: Pure solid clean #FFFFFF seamless white background, no floor, no wall]
Photograph the exact {furn_item} ('{furniture_name}') perfectly centered in the frame.
Materials: {materials_with_notes}.
Topological Geometry: {geom_struct}.
Camera: Level commercial eye-line perspective, perfectly balanced centering.
Execution: Clean commercial product cutout. Keep every cushion, leg, wood grain line, and fabric fiber 100% identical to the reference image. Zero floor shadows underneath.
{user_directives_block if user_notes_clean else ""}
Negative Prompt: shadows, drop shadows, floor shadows, grey gradient, studio floor, room scene, 3D render, text, watermark."""

        # Prompt para Midjourney
        prompt_mj = f"Commercial luxury catalog shot of {furn_item}, perfectly centered on pure seamless white background #FFFFFF, 0% floor shadows, zero drop shadows, materials: {materials_with_notes}, {geom_struct}, {hardware_str} --ar 1:1 --v 6.1 --style raw --no shadows, drop shadow, floor, floorboards, grey backdrop"

        return {
            "google_ai_studio": prompt_ais,
            "chatgpt_dalle3": prompt_dalle,
            "midjourney_v6": prompt_mj,
            "individual_vistas": []
        }

    def generate_hd_enhancement_prompts(
        self,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        tipo_mueble_usuario: str = "",
        medidas_usuario: str = "",
        foto_refs: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Genera prompts para MEJORA HD (SIN CAMBIO DE COLOR, TEXTURA O GEOMETRÍA):
        - Remasterización comercial 8K macro.
        - Elimina pixelado, compresión y borrosidad.
        - CANDADO ESTRICTO: 100% fidelidad de color, grano de madera, tela y topología.
        - Enfoque apilado (focus stacking) con nitidez cristalina en cada poro y fibra.
        """
        ma = furniture_analysis or {}
        if tipo_mueble_usuario and str(tipo_mueble_usuario).strip():
            furn_item = str(tipo_mueble_usuario).strip()
        else:
            furn_item = ma.get("furniture_item") or furniture_name
            if "directives:" in str(furn_item).lower():
                furn_item = furniture_name
        geom_struct = ma.get("geometric_structure", "original structural geometry")
        existing_mats = ma.get("existing_materials", "original materials and exact colors")
        hardware_str = self._build_photo_hardware_str()

        # Inyectar Tipo de Mueble y Medidas si no están ya en notas_usuario
        notes_parts = []
        if notas_usuario and notas_usuario.strip():
            notes_parts.append(notas_usuario.strip())
        if tipo_mueble_usuario and tipo_mueble_usuario.strip() and tipo_mueble_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"TARGET ITEM / TIPO DE MUEBLE: {tipo_mueble_usuario.strip()}")
        if medidas_usuario and medidas_usuario.strip() and medidas_usuario.lower() not in (notas_usuario or "").lower():
            notes_parts.append(f"EXACT 1:1 REAL-WORLD SCALE & DIMENSIONS: {medidas_usuario.strip()}. Maintain strict physical scale, leg-to-body ratios, and structural proportions.")
        if foto_refs and isinstance(foto_refs, dict):
            ref_lines = [f'    {k.capitalize()}: "{v}"' for k, v in foto_refs.items() if v]
            if ref_lines:
                notes_parts.append("IMAGE ASSET FILENAME ANCHORS (Strict Visual Reference):\n" + "\n".join(ref_lines))

        user_notes_clean = "\n".join(notes_parts)
        if user_notes_clean:
            user_directives_block = f"""
MANDATORY QUALITY DIRECTIVES:
{user_notes_clean}
* Strictly maintain all specifications above while maximizing photographic sharpness."""
            materials_with_notes = f"{existing_mats} (Note: {user_notes_clean})"
        else:
            user_directives_block = ""
            materials_with_notes = existing_mats

        has_wood_sample = ma.get("has_wood_sample", False)
        wood_hd_directive = f"- TEXTURE & WOOD LOCK: Faithfully remaster and transfer the authentic wood species grain pattern from the wood reference photo ({materials_with_notes})." if has_wood_sample else f"- TEXTURE LOCK: Strictly retain the authentic wood species grain pattern ({materials_with_notes}). Do not replace with generic synthetic wood or fake flat veneer."

        dims_cfg_v5 = (medidas_usuario or "").strip() or "1:1 exact physical proportions from reference"
        cfg_line_v5 = (
            f"CONFIGURATION & DIMENSIONS (follow strictly, NEVER print text/numbers on the image): "
            f"Item={furn_item} ('{furniture_name}') | Exact 1:1 Dimensions={dims_cfg_v5} | "
            f"Setup=8K ultra-HD restoration, 1:1 square catalog format, pure solid white #FFFFFF (RGB 255,255,255), 0% shadows, 0% reflections, f/11 focus stacking, 5400K neutral studio lighting."
        )

        prompt_ais = f"""[TASK: 8K COMMERCIAL RESTORATION · PURE WHITE #FFFFFF · CONFIGURATION & DIMENSIONS LOCK]
Generate a hyper-sharp, razor-focused, master-quality catalog commercial photograph of the {furn_item} ('{furniture_name}') from the reference image on pure solid white background #FFFFFF (RGB 255,255,255) with 0% shadows.

CRITICAL CLARITY DIRECTIVE (ZERO PIXELATION, ZERO BLUR):
- ULTRA-RESOLUTION DETAIL: Completely eliminate all blur, noise, compression artifacts, and pixelation.
- SHARPNESS & TEXTURE ENHANCEMENT: Render every individual wood fiber, finger-joint seam, butcher-block union, pore, satin sheen, and fabric weave thread in ultra-high tactile optical clarity.
- FOCUS STACKING: Deep field-of-depth focus stacking (f/11). From front edge to back contours, every single plane is tack-sharp and crystalline.
- {cfg_line_v5}

STRICT PRESERVATION LOCK (ABSOLUTELY NO GEOMETRY OR COLOR DRIFT):
- COLOR LOCK: Preserve the 100% exact original color hue, warmth, and saturation without cooling, warming, or tint shifts.
{wood_hd_directive}
- GEOMETRY LOCK: Lock the exact physical dimensions, joinery, bevels, cushions, and silhouette ({geom_struct}). Do not redesign, reshape, or reconfigure any element.

{user_directives_block if user_notes_clean else ""}
ENVIRONMENT: Pristine solid pure white catalog studio background (#FFFFFF, RGB 255,255,255) with 0% ground shadows, 0% contact shadows, 0% drop shadows, and 0% floor reflections.
CAMERA & OPTICS:
{hardware_str}

Negative Prompt: shadows, ground shadow, contact shadow, drop shadow, reflections, grey floor, room background, blurry, out of focus, motion blur, soft focus, pixelated, low resolution, jpeg compression artifacts, noise, grain noise, flat wash, oversmoothed, plastic texture, fake wood, cartoon, CGI, 3D render, redesign, changed shape, altered colors, shifted tones, desaturated, discolored, warped lines, watermark, rendered text, labels."""

        prompt_dalle = f"""[COMMAND: ULTRA-HD 8K COMMERCIAL PRODUCT REMASTER · PURE WHITE #FFFFFF]
[ENGINE: Disable CGI, Disable Octane Render, Medium Format Commercial RAW Photography]
[FIDELITY MANDATE: ZERO color drift, ZERO geometry changes, ZERO texture loss]
Create an ultra-sharp, high-definition catalog photograph remaster of the {furn_item} ('{furniture_name}') on pure solid white #FFFFFF (0% shadows).
{cfg_line_v5}
Optical details: Focus stacking, crystal-clear micro-texture showing authentic wood grain seams, pores, and fabric weave threads in razor-sharp focus.
Materials: {materials_with_notes}.
Geometry: {geom_struct}.
Environment: Pure seamless solid white studio background (#FFFFFF, RGB 255,255,255) with 0% shadows and 0% reflections.
{user_directives_block if user_notes_clean else ""}
Negative Prompt: shadows, contact shadow, reflections, room, pixelated, blurry, low-res, compression noise, smoothed texture, plastic, altered color, redesigned geometry, 3d render, cartoon, watermark, text."""

        prompt_mj = f"8k commercial catalog hyper-detailed photograph of {furn_item}, {geom_struct}, authentic wood grain micro-texture, tack-sharp macro focus, zero blur, materials: {materials_with_notes}, pure solid white background #FFFFFF RGB 255 255 255, 0% shadows, {hardware_str} --ar 1:1 --v 6.1 --style raw --no shadow, blur, pixelated, noise, smooth plastic, altered geometry, text"

        return {
            "google_ai_studio": prompt_ais,
            "chatgpt_dalle3": prompt_dalle,
            "midjourney_v6": prompt_mj,
            "individual_vistas": []
        }

    def generate_all_in_one_multi_view_prompt(
        self,
        mode: str,
        furniture_name: str,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        tipo_mueble_usuario: str = "",
        medidas_usuario: str = "",
        foto_refs: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Redirige al generador canónico de Vistas 1.1"""
        return self.generate_vistas_1_1_prompts(
            furniture_name=furniture_name,
            furniture_analysis=furniture_analysis,
            wood_analysis=wood_analysis,
            fabric_analysis=fabric_analysis,
            notas_usuario=notas_usuario,
            tipo_mueble_usuario=tipo_mueble_usuario,
            medidas_usuario=medidas_usuario,
            foto_refs=foto_refs,
            **kwargs
        )

ai_prompt_service_v5 = AIPromptServiceV5()
