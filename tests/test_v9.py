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


if __name__ == "__main__":
    unittest.main()
