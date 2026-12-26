"""Analizador e integrador semántico de comentarios del usuario en prompts (V1.2, V6, V7, V8 — nunca V1).

Analiza lo que el usuario escribe en Notas/Comentarios y lo fusiona DIRECTAMENTE
dentro de las instrucciones activas del prompt (resolviendo contradicciones con
las reglas base), en lugar de pegarlo al final como una nota aparte.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from typing import Dict, List, Optional, Tuple

_REWRITE_CACHE: Dict[str, str] = {}
_CACHE_LOCK = threading.Lock()
_MAX_CACHE_ENTRIES = 128

_META_LABEL_LINE_RE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?(?:"
    r"DIRECTIVA ACTIVA DEL USUARIO(?:\s*\([^)]*\))?|"
    r"MANDATORY USER (?:NOTES|DIRECTIVES)(?:\s*\([^)]*\))?|"
    r"USER SPECIAL DIRECTIVES|"
    r"NOTA(?:S)? DEL USUARIO|"
    r"COMENTARIO(?:S)? DEL USUARIO|"
    r"NOTES"
    r")\s*:\s*.*$"
)

_PINK_REQUEST_RE = re.compile(
    r"\b(?:rosa|rosado|rosada|pink|magenta|fucsia|coral|salmon|salm[oó]n|palo\s+de\s+rosa)\b",
    re.IGNORECASE,
)

_SHADOW_OR_BG_OVERRIDE_RE = re.compile(
    r"\b(?:"
    r"con\s+sombras?|mantener\s+sombras?|dejar\s+sombras?|sombra\s+suave|soft\s+shadow|keep\s+shadow|"
    r"mantener\s+(?:el\s+)?fondo|conservar\s+(?:el\s+)?fondo|keep\s+(?:the\s+)?background|"
    r"fondo\s+(?:gris|negro|oscuro|beige|crema|color|azul|verde|cafe|caf[eé]|madera)|"
    r"gray\s+background|grey\s+background|dark\s+background|colored\s+background"
    r")\b",
    re.IGNORECASE,
)

_GEOMETRY_EDIT_RE = re.compile(
    r"\b(?:"
    r"quitar|elimina(?:r)?|borra(?:r)?|agrega(?:r)?|a[ñn]ad(?:e|ir)|pon(?:er)?|cambia(?:r)?|"
    r"haz(?:lo|la)?|hacer|modifica(?:r)?|ajusta(?:r)?|gira(?:r)?|voltea(?:r)?|rotar|"
    r"sin\s+coj[ií]n(?:es)?|m[aá]s\s+(?:ancho|angosto|alto|bajo|largo|corto|grueso|delgado)|"
    r"patas?|brazos?|descansabrazos?|respaldo|asiento|coj[ií]n(?:es)?|costura|botones?|capitonado|"
    r"remove|add|change|replace|make\s+it|without\s+cushions?|legs?|armrests?|backrest"
    r")\b",
    re.IGNORECASE,
)

_COLOR_OR_TEXTURE_EDIT_RE = re.compile(
    r"\b(?:"
    r"m[aá]s\s+(?:claro|clara|oscuro|oscura|calido|c[aá]lido|fr[ií]o|saturado|suave|mate|brillante)|"
    r"tono|color|tinte|oscurece(?:r)?|aclara(?:r)?|textura|tela|madera|tapiz|terciopelo|lino|boucl[eé]|piel|"
    r"negro|blanco|gris|beige|caf[eé]|azul|verde|rojo|amarillo|dorado|plateado|nogal|parota|roble|"
    r"lighter|darker|warmer|cooler|matte|glossy|color\s+to|change\s+color"
    r")\b",
    re.IGNORECASE,
)

_SPANISH_TO_EXECUTION_HINTS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsin\s+coj[ií]n(?:es)?(?:\s+decorativos?)?\b", re.IGNORECASE), "remove all loose/decorative cushions completely"),
    (re.compile(r"\bquitar?\s+(?:los\s+|las\s+|el\s+|la\s+)?coj[ií]n(?:es)?\b", re.IGNORECASE), "remove the specified cushions cleanly and show the continuous upholstered surface underneath"),
    (re.compile(r"\bpatas?\s+(?:en\s+|de\s+)?negro|patas?\s+negras?\b", re.IGNORECASE), "render the legs in matte black finish"),
    (re.compile(r"\bpatas?\s+(?:en\s+|de\s+)?dorad[oa]s?\b", re.IGNORECASE), "render the legs in brushed satin gold metal finish"),
    (re.compile(r"\bpatas?\s+(?:en\s+|de\s+)?madera\s+oscura\b", re.IGNORECASE), "render the legs in dark walnut wood finish"),
    (re.compile(r"\bpatas?\s+(?:en\s+|de\s+)?madera\s+clara\b", re.IGNORECASE), "render the legs in natural light oak/ash wood finish"),
    (re.compile(r"\bm[aá]s\s+claro|m[aá]s\s+clara\b", re.IGNORECASE), "render the requested surface noticeably lighter in value while keeping natural weave detail"),
    (re.compile(r"\bm[aá]s\s+oscuro|m[aá]s\s+oscura\b", re.IGNORECASE), "render the requested surface noticeably deeper/darker in value while keeping natural weave detail"),
    (re.compile(r"\bsin\s+brillos?|quitar?\s+brillos?\b", re.IGNORECASE), "completely remove all specular sheen and light glare from the surface for a clean matte finish"),
    (re.compile(r"\bsin\s+arrugas?|quitar?\s+arrugas?|m[aá]s\s+tensa\b", re.IGNORECASE), "pull the upholstery taut and smooth out excess fabric wrinkles cleanly"),
    (re.compile(r"\bvoltea(?:r)?|hacia\s+la\s+izquierda\b", re.IGNORECASE), "orient the furniture facing toward the left side of the frame"),
    (re.compile(r"\bhacia\s+la\s+derecha\b", re.IGNORECASE), "orient the furniture facing toward the right side of the frame"),
)


def comment_requests_pink(user_comment: str) -> bool:
    """Detecta si el usuario pidió explícitamente un tono rosa/magenta en su comentario."""
    return bool(_PINK_REQUEST_RE.search(str(user_comment or "")))


def _strip_existing_meta_note_lines(prompt_text: str, comment_clean: str) -> str:
    """Elimina líneas meta previas del tipo 'MANDATORY USER NOTES:' o 'DIRECTIVA ACTIVA DEL USUARIO:'."""
    if not prompt_text or not comment_clean:
        return prompt_text
    c_low = comment_clean.lower()
    cleaned_lines: List[str] = []
    for line in prompt_text.splitlines():
        if _META_LABEL_LINE_RE.match(line) and (c_low in line.lower() or len(c_low) > 20 and c_low[:20] in line.lower()):
            continue
        cleaned_lines.append(line)
    out = "\n".join(cleaned_lines)
    # También limpiar el fragmento inline estilo DALLE: "Mandatory user directives: <comment>."
    out = re.sub(
        r"\s*Mandatory user directives:\s*" + re.escape(comment_clean) + r"\.?",
        "",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _relax_contradictions(prompt_text: str, user_comment: str) -> str:
    """Ajusta cláusulas contradictorias en el prompt base cuando el comentario pide cambiarlas explícitamente."""
    out = prompt_text
    if comment_requests_pink(user_comment):
        # Mantener fondo blanco neutro sin cast rosa, pero permitir que el mueble/tela sea rosa si el usuario lo pidió
        out = re.sub(
            r"\b(?:pink filter|pink tint|pink cast|rosy hue|warm rosy color shift),?\s*",
            "",
            out,
            flags=re.IGNORECASE,
        )
        out = re.sub(
            r"NEVER apply any pink, magenta, warm-rosy, or tinted color filter/cast anywhere on the furniture or white background\.",
            "Keep the white background strictly neutral #FFFFFF (0% color cast) while applying the exact requested pink/rose tone ONLY to the specified furniture area.",
            out,
            flags=re.IGNORECASE,
        )

    if _SHADOW_OR_BG_OVERRIDE_RE.search(user_comment):
        # Evitar contradicción dura cuando el usuario explícitamente pide conservar fondo o añadir sombra
        out = re.sub(
            r"0% ground/floor shadow, 0% contact shadow, 0% drop shadow,?",
            "apply only the specific shadow/background treatment requested in the execution requirements,",
            out,
            flags=re.IGNORECASE,
        )

    if _GEOMETRY_EDIT_RE.search(user_comment):
        out = re.sub(
            r"Do NOT modify the furniture in any way\.",
            "Preserve all unmodified parts of the furniture identically to the source photo while executing the specific modification described below.",
            out,
            flags=re.IGNORECASE,
        )

    if _COLOR_OR_TEXTURE_EDIT_RE.search(user_comment):
        out = re.sub(
            r"Do NOT modify the color or texture\.",
            "Preserve all unmodified surfaces identically while applying the specific color/material adjustment described below.",
            out,
            flags=re.IGNORECASE,
        )

    return out


def _build_native_instruction_sentence(user_comment: str) -> str:
    """Convierte el comentario del usuario en una instrucción visual directa (sin etiquetas de 'nota del usuario')."""
    clean = re.sub(r"\s+", " ", str(user_comment or "").strip()).rstrip(".")
    if not clean:
        return ""
    matched_hints: List[str] = []
    for pat, english_exec in _SPANISH_TO_EXECUTION_HINTS:
        if pat.search(clean) and english_exec not in matched_hints:
            matched_hints.append(english_exec)
    if matched_hints:
        hints_str = "; ".join(matched_hints)
        return (
            f"Specifically execute this visual requirement directly in the rendered image: "
            f"{hints_str} ({clean}). Apply this change seamlessly and photorealistically across the affected area, "
            f"overriding any generic preservation rule for that specific element while keeping all other parts faithful to the source."
        )
    return (
        f"Specifically execute this visual requirement directly in the rendered image: {clean}. "
        f"Render this adjustment seamlessly and photorealistically, overriding any generic preservation rule "
        f"for the affected part while keeping every untouched part of the furniture faithful to the source."
    )


def _weave_deterministically(prompt_text: str, user_comment: str) -> str:
    """Integra la instrucción directamente dentro del cuerpo activo del prompt (antes de Negative Prompt / Exclude)."""
    base = _strip_existing_meta_note_lines(prompt_text, user_comment)
    base = _relax_contradictions(base, user_comment)
    sentence = _build_native_instruction_sentence(user_comment)
    if not sentence:
        return base

    # 1. Si existe una sección GENERATE: / TASK: / CRITICAL CONSTRAINT:, inyectar directamente ahí
    m_gen = re.search(r"(?m)^(GENERATE:|TASK:|EXECUTION:)\s*(.+)$", base)
    if m_gen:
        insert_pos = m_gen.end()
        return base[:insert_pos] + " " + sentence + base[insert_pos:]

    # 2. Si existe Negative Prompt: o Exclude:, insertar justo ANTES como parte del cuerpo activo
    m_neg = re.search(r"(?im)\n+(Negative Prompt:|Exclude:|Avoid:)", base)
    if m_neg:
        idx = m_neg.start()
        return base[:idx].rstrip() + f"\n\nSPECIFIC VISUAL EXECUTION: {sentence}" + base[idx:]

    # 3. Si es prompt de una línea estilo Midjourney (--ar / --v / --no), insertar antes de los flags
    m_mj = re.search(r"\s--(?:ar|v|style|no|iw|stylize)\b", base)
    if m_mj:
        idx = m_mj.start()
        return base[:idx].rstrip(", ") + f", {user_comment.strip()}" + base[idx:]

    return base + f"\n\nSPECIFIC VISUAL EXECUTION: {sentence}"


def _try_gemini_rewrite(prompt_text: str, user_comment: str) -> Optional[str]:
    """Reescribe el prompt con Gemini para integrar el comentario de forma 100% natural si hay API key."""
    api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        return None
    try:
        from services.gemini_runtime import build_genai_client, call_gemini_fast
    except Exception:
        return None

    client = build_genai_client(api_key, timeout_ms=10_000)
    if client is None:
        return None

    system_prompt = (
        "You are an expert commercial furniture photography prompt engineer.\n"
        "Rewrite the base image-generation prompt below so that the requested visual change is WOVEN NATURALLY AND DIRECTLY "
        "into the active prompt instructions.\n"
        "STRICT RULES:\n"
        "1. NEVER add meta-labels like 'User note:', 'User directive:', 'Nota del usuario:', 'DIRECTIVA ACTIVA DEL USUARIO:', "
        "'Mandatory user notes:', or 'The user asked to...'. Write the change directly as a native visual instruction of the prompt.\n"
        "2. If any sentence in the base prompt contradicts the requested change (for example, changing legs, removing a cushion, "
        "changing a color, keeping shadows, etc.), EDIT or REMOVE the contradicting phrase in the base prompt so there is ZERO contradiction.\n"
        "3. Preserve ALL non-conflicting technical rules verbatim: exact resolution (2048 x 2048 px or 2054 x 2054 px), pure white #FFFFFF, "
        "zero shadows, removal of set lighting/glare on the furniture, zero pink/magenta color cast, Image references (Image 1, Image 2...), "
        "and the Negative Prompt / Exclude section.\n"
        "4. Output ONLY the final rewritten prompt text with no markdown fences and no explanation."
    )
    user_payload = (
        f"BASE PROMPT:\n{prompt_text}\n\n"
        f"CHANGE TO INTEGRATE DIRECTLY INTO THE PROMPT:\n{user_comment}"
    )

    try:
        res = call_gemini_fast(
            client,
            [system_prompt, user_payload],
            api_key=api_key,
            max_wall_seconds=10.0,
            timeout_ms=10_000,
        )
        text = ""
        if isinstance(res, dict):
            text = str(res.get("text") or "").strip()
        elif hasattr(res, "text"):
            text = str(getattr(res, "text") or "").strip()
        if not text or len(text) < max(60, int(len(prompt_text) * 0.45)):
            return None
        # Limpiar posibles bloques markdown ```
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
        # Verificar que no haya colado etiquetas meta de nota del usuario ni borrado bloques críticos V9
        if re.search(r"(?i)\b(?:nota del usuario|directiva activa del usuario|user note|mandatory user notes)\s*:", text):
            return None
        for required_marker in ("[GEMINI NANO BANANA 3", "IMAGES:", "CREATA APP CATALOG PHOTO STANDARD"):
            if required_marker in prompt_text and required_marker not in text:
                return None
        return text
    except Exception:
        return None


def integrate_comment_semantically(
    prompt_text: str,
    user_comment: str = "",
    *,
    allow_ai: bool = True,
) -> str:
    """Analiza el comentario del usuario e integra la acción directamente dentro del prompt (sin notas aparte)."""
    base = str(prompt_text or "").strip()
    comment_clean = str(user_comment or "").strip()
    if not base or not comment_clean:
        return base

    cache_key = hashlib.sha256(
        f"{int(allow_ai)}||{base}||{comment_clean}".encode("utf-8", errors="ignore")
    ).hexdigest()
    with _CACHE_LOCK:
        cached = _REWRITE_CACHE.get(cache_key)
        if cached is not None:
            return cached

    cleaned_base = _strip_existing_meta_note_lines(base, comment_clean)
    result: Optional[str] = None
    if allow_ai:
        result = _try_gemini_rewrite(cleaned_base, comment_clean)
    if not result:
        result = _weave_deterministically(cleaned_base, comment_clean)

    with _CACHE_LOCK:
        if len(_REWRITE_CACHE) >= _MAX_CACHE_ENTRIES:
            _REWRITE_CACHE.clear()
        _REWRITE_CACHE[cache_key] = result
    return result
