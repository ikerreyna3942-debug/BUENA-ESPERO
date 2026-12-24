import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
import streamlit as st
import streamlit.components.v1 as components

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

_SECRET_ENV_KEYS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_OAUTH_CREDENTIALS_JSON",
    "GOOGLE_CREDENTIALS_JSON",
    "SPREADSHEET_ID",
    "FOTOS_MCP_URL",
    "FOTOS_MCP_BASE_URL",
    "MCP_BASE_URL",
    "FOTOS_MCP_API_KEY",
    "MCP_API_KEY",
)


def _sync_streamlit_secrets_to_env(secrets_obj=None) -> None:
    """Puentea st.secrets (Streamlit Community Cloud) a os.environ sin sobrescribir variables ya activas."""
    try:
        sec = st.secrets if secrets_obj is None else secrets_obj
        if sec is None:
            return
        for key in _SECRET_ENV_KEYS:
            if os.environ.get(key, "").strip():
                continue
            try:
                if key not in sec:
                    continue
                raw_val = sec[key]
            except Exception:
                continue
            if isinstance(raw_val, Mapping):
                val_str = json.dumps(dict(raw_val), separators=(",", ":"))
            else:
                val_str = str(raw_val or "").strip()
            if val_str:
                os.environ[key] = val_str
    except Exception:
        pass


def _get_os_app_data_dirs() -> list[Path]:
    """Devuelve directorios de datos de usuario del SO para carga silenciosa de .env/credenciales."""
    dirs: list[Path] = []
    appdata = os.environ.get("APPDATA", "").strip()
    if os.name == "nt" or appdata:
        if appdata:
            dirs.append(Path(appdata) / "estudio-ia-prompts-odoo")
            dirs.append(Path(appdata) / "EstudioIA-Prompts-Odoo")
    if sys.platform == "darwin":
        dirs.append(Path.home() / "Library" / "Application Support" / "estudio-ia-prompts-odoo")
        dirs.append(Path.home() / "Library" / "Application Support" / "EstudioIA-Prompts-Odoo")
    if not (os.name == "nt" and appdata):
        dirs.append(Path.home() / ".config" / "estudio-ia-prompts-odoo")
    return dirs


def _load_env_files_silent(base_dir=None) -> list[Path]:
    """Carga archivos .env en orden de precedencia sin sobrescribir variables ya activas en os.environ."""
    candidates: list[Path] = []
    custom_data_dir = os.environ.get("ESTUDIO_IA_DATA_DIR", "").strip()
    if custom_data_dir:
        candidates.append(Path(custom_data_dir) / ".env")
    for app_dir in _get_os_app_data_dirs():
        candidates.append(app_dir / ".env")
    root_dir = Path(base_dir) if base_dir is not None else BASE_DIR
    candidates.append(root_dir / ".env")

    loaded: list[Path] = []
    seen: set[str] = set()
    for env_path in candidates:
        try:
            key_path = str(env_path.resolve())
        except Exception:
            key_path = str(env_path)
        if key_path in seen:
            continue
        seen.add(key_path)
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                env_key = k.strip()
                env_val = v.strip()
                if len(env_val) >= 2 and env_val[0] == env_val[-1] and env_val[0] in ('"', "'"):
                    env_val = env_val[1:-1]
                if not env_key or not env_val:
                    continue
                if not os.environ.get(env_key, "").strip():
                    os.environ[env_key] = env_val
            loaded.append(env_path)
        except Exception:
            pass
    return loaded


_load_env_files_silent()
_sync_streamlit_secrets_to_env()

_SKU_BRIDGE_WARM_TS = 0.0


def _ensure_sku_bridge_warm_async() -> None:
    """En servidor nube (Render), mantiene actualizado static/sku_dimensions.json en segundo plano."""
    global _SKU_BRIDGE_WARM_TS
    if os.environ.get("SHEETS_DB_ENABLED", "0").strip().lower() not in ("1", "true", "yes", "on"):
        return
    if not (
        os.environ.get("RENDER")
        or os.environ.get("GOOGLE_CREDENTIALS_JSON")
        or os.environ.get("GOOGLE_OAUTH_CREDENTIALS_JSON")
    ):
        return
    import threading
    import time

    now = time.time()
    static_file = BASE_DIR / "static" / "sku_dimensions.json"
    if static_file.is_file() and (now - _SKU_BRIDGE_WARM_TS) < 300:
        return
    _SKU_BRIDGE_WARM_TS = now

    def _worker() -> None:
        try:
            from services.sheets_service import sheets_service

            sheets_service.export_safe_sku_dimensions_static()
        except Exception:
            pass

    threading.Thread(target=_worker, name="sku-bridge-warm", daemon=True).start()


_ensure_sku_bridge_warm_async()

try:
    st.set_page_config(
        page_title="Estudio IA",
        page_icon="🤖",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
except Exception:
    pass


def get_zoom_lock_html() -> str:
    """Devuelve script compacto para bloquear pinch/wheel/keyboard zoom, inyectar metaetiquetas Apple PWA y cuidar el teclado virtual iOS."""
    return """
    <script>
    (function() {
        var win = window;
        try {
            if (window.parent && window.parent.document) {
                win = window.parent;
            }
        } catch (e) {
            win = window;
        }
        try {
            if (win.__buenaZoomLockInstalled) return;
            win.__buenaZoomLockInstalled = true;
            var doc = win.document;
            if (doc && doc.head) {
                var vpContent = "width=device-width, initial-scale=1.0, maximum-scale=1.0, minimum-scale=1.0, user-scalable=no, viewport-fit=cover";
                var meta = doc.querySelector('meta[name="viewport"]');
                if (!meta) {
                    meta = doc.createElement("meta");
                    meta.setAttribute("name", "viewport");
                    doc.head.appendChild(meta);
                }
                meta.setAttribute("content", vpContent);

                var appleMetas = [
                    ["mobile-web-app-capable", "yes"],
                    ["apple-mobile-web-app-capable", "yes"],
                    ["apple-mobile-web-app-status-bar-style", "black-translucent"],
                    ["apple-mobile-web-app-title", "Estudio IA"],
                    ["theme-color", "#1E293B"]
                ];
                for (var mIdx = 0; mIdx < appleMetas.length; mIdx++) {
                    var mName = appleMetas[mIdx][0];
                    var mVal = appleMetas[mIdx][1];
                    var mEl = doc.querySelector('meta[name="' + mName + '"]');
                    if (!mEl) {
                        mEl = doc.createElement("meta");
                        mEl.setAttribute("name", mName);
                        doc.head.appendChild(mEl);
                    }
                    mEl.setAttribute("content", mVal);
                }
            }
            var prevent = function(ev) {
                if (ev && typeof ev.preventDefault === "function") ev.preventDefault();
            };
            win.addEventListener("gesturestart", prevent, { passive: false });
            win.addEventListener("gesturechange", prevent, { passive: false });
            win.addEventListener("gestureend", prevent, { passive: false });
            doc.addEventListener("touchstart", function(ev) {
                if (ev.touches && ev.touches.length > 1) prevent(ev);
            }, { passive: false });
            doc.addEventListener("touchmove", function(ev) {
                if (ev.touches && ev.touches.length > 1) prevent(ev);
            }, { passive: false });
            win.addEventListener("wheel", function(ev) {
                if (ev.ctrlKey || ev.metaKey) prevent(ev);
            }, { passive: false });
            win.addEventListener("keydown", function(ev) {
                if (ev.ctrlKey || ev.metaKey) {
                    var k = ev.key || "";
                    var c = ev.code || "";
                    if (
                        k === "+" || k === "=" || k === "-" || k === "_" || k === "0" ||
                        c === "NumpadAdd" || c === "NumpadSubtract" || c === "Numpad0"
                    ) {
                        prevent(ev);
                    }
                }
            }, { passive: false });

            // Control de teclado virtual en iPhone/iPad (visualViewport) para mantener visible el campo activo
            var syncKb = function() {
                try {
                    var vv = win.visualViewport;
                    if (!vv || !doc || !doc.documentElement) return;
                    var raw = (win.innerHeight || 0) - vv.height - (vv.offsetTop || 0);
                    var inset = raw > 90 ? Math.round(raw) : 0;
                    doc.documentElement.style.setProperty("--buena-kb-inset", inset + "px");
                    var act = doc.activeElement;
                    if (inset > 0 && act && /^(INPUT|TEXTAREA|SELECT)$/.test(act.tagName || "") && typeof act.scrollIntoView === "function") {
                        var r = act.getBoundingClientRect();
                        if (r.bottom > vv.offsetTop + vv.height - 14) {
                            act.scrollIntoView({ block: "center", behavior: "smooth" });
                        }
                    }
                } catch (ek) {}
            };
            if (win.visualViewport && typeof win.visualViewport.addEventListener === "function") {
                win.visualViewport.addEventListener("resize", syncKb, { passive: true });
                win.visualViewport.addEventListener("scroll", syncKb, { passive: true });
            }
            doc.addEventListener("focusin", function() { setTimeout(syncKb, 180); }, true);
            doc.addEventListener("focusout", function() { setTimeout(syncKb, 120); }, true);

            // Soporte universal de botones del sistema (Android 3 botones / gestos, iOS, PWA, Navegador, Escritorio)
            win.__buenaSetSafeAreaInsets = function(top, right, bottom, left) {
                try {
                    if (!doc || !doc.documentElement) return false;
                    var px = function(v) { var n = Number(v); return (isFinite(n) && n > 0 ? Math.round(n) : 0) + "px"; };
                    doc.documentElement.style.setProperty("--buena-safe-top", px(top));
                    doc.documentElement.style.setProperty("--buena-safe-right", px(right));
                    doc.documentElement.style.setProperty("--buena-safe-bottom", px(bottom));
                    doc.documentElement.style.setProperty("--buena-safe-left", px(left));
                    return true;
                } catch (eSafe) { return false; }
            };

            if (!win.__buenaBackNavInstalled) {
                win.__buenaBackNavInstalled = true;
                var EXIT_GUARD_MS = 2500;
                var EXIT_MSG = "Presiona Atrás otra vez para salir";
                var backDepth = 0;
                var lastPushAt = 0;
                var exitArmedUntil = 0;
                var exitTimer = null;
                var toastTimer = null;
                var isHandlingPop = false;
                var sid = "buena_" + Date.now() + "_" + Math.random().toString(36).slice(2, 7);

                var ensureToast = function() {
                    if (!doc || !doc.body) return null;
                    if (!doc.getElementById("buena-back-toast-style") && doc.head) {
                        var stEl = doc.createElement("style");
                        stEl.id = "buena-back-toast-style";
                        stEl.textContent = ".buena-back-toast{position:fixed;left:50%;bottom:calc(18px + max(env(safe-area-inset-bottom,0px),var(--buena-safe-bottom,0px)) + var(--buena-kb-inset,0px));transform:translateX(-50%) translateY(10px);z-index:2147483000;max-width:min(calc(100vw - 32px),360px);padding:10px 16px;border-radius:999px;background:rgba(15,23,42,0.95);color:#F8FAFC;border:1px solid rgba(56,189,248,0.55);font:700 13px/1.3 -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;box-shadow:0 10px 28px rgba(0,0,0,0.45);pointer-events:none;text-align:center;opacity:0;transition:opacity 0.18s ease,transform 0.18s ease;}.buena-back-toast.is-visible{opacity:1;transform:translateX(-50%) translateY(0);}.buena-back-toast.hidden{display:none!important;}";
                        doc.head.appendChild(stEl);
                    }
                    var el = doc.getElementById("buenaBackNavToast");
                    if (!el) {
                        el = doc.createElement("div");
                        el.id = "buenaBackNavToast";
                        el.className = "buena-back-toast hidden";
                        el.setAttribute("role", "status");
                        el.setAttribute("aria-live", "polite");
                        doc.body.appendChild(el);
                    }
                    return el;
                };

                var hideToast = function() {
                    if (toastTimer) { clearTimeout(toastTimer); toastTimer = null; }
                    var el = doc && doc.getElementById("buenaBackNavToast");
                    if (el) { el.classList.remove("is-visible"); el.classList.add("hidden"); }
                };

                var showToast = function(msg, ms) {
                    var el = ensureToast();
                    if (!el || !msg) return;
                    if (toastTimer) { clearTimeout(toastTimer); toastTimer = null; }
                    el.textContent = String(msg);
                    el.classList.remove("hidden");
                    el.classList.add("is-visible");
                    toastTimer = setTimeout(hideToast, ms || 1900);
                };

                var clearExitGuard = function(alsoHide) {
                    exitArmedUntil = 0;
                    if (exitTimer) { clearTimeout(exitTimer); exitTimer = null; }
                    if (alsoHide) hideToast();
                };

                var isVisibleEl = function(el) {
                    if (!el) return false;
                    try {
                        var rect = el.getBoundingClientRect();
                        return rect && rect.width > 0 && rect.height > 0;
                    } catch (e) { return false; }
                };

                var tryUnwindUiLayer = function() {
                    try {
                        // 1. Imagen o elemento en pantalla completa de Streamlit
                        var fsExit = doc.querySelector('button[title*="Exit fullscreen" i], button[aria-label*="Exit fullscreen" i], button[title*="Salir de pantalla completa" i]');
                        if (fsExit && isVisibleEl(fsExit)) {
                            fsExit.click();
                            return true;
                        }
                        if (doc.fullscreenElement && typeof doc.exitFullscreen === "function") {
                            doc.exitFullscreen().catch(function() {});
                            return true;
                        }
                        // 2. Modal / diálogo abierto
                        var dialogs = doc.querySelectorAll('div[role="dialog"]');
                        for (var i = dialogs.length - 1; i >= 0; i--) {
                            var dlg = dialogs[i];
                            if (!isVisibleEl(dlg)) continue;
                            var closeBtn = dlg.querySelector('button[aria-label="Close"], button[aria-label="Cerrar"], button[data-testid="stBaseButton-headerNoPadding"]');
                            if (closeBtn) { closeBtn.click(); return true; }
                            dlg.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
                            return true;
                        }
                        // 3. Menú desplegable / popover abierto
                        var popovers = doc.querySelectorAll('div[data-baseweb="popover"], ul[role="listbox"]');
                        for (var p = popovers.length - 1; p >= 0; p--) {
                            if (!isVisibleEl(popovers[p])) continue;
                            doc.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
                            if (doc.body && typeof doc.body.click === "function") doc.body.click();
                            return true;
                        }
                        // 4. Campo enfocado con teclado virtual abierto
                        var act = doc.activeElement;
                        if (act && /^(INPUT|TEXTAREA|SELECT)$/.test(act.tagName || "") && typeof act.blur === "function") {
                            var vv = win.visualViewport;
                            var kbOpen = vv && ((win.innerHeight || 0) - vv.height > 90);
                            if (kbOpen) {
                                act.blur();
                                return true;
                            }
                        }
                    } catch (eUnwind) {}
                    return false;
                };

                var pushGuardState = function() {
                    try {
                        if (!win.history || typeof win.history.pushState !== "function") return;
                        if (backDepth >= 1) return;
                        var nowTs = Date.now();
                        if (nowTs - lastPushAt < 80) return;
                        lastPushAt = nowTs;
                        backDepth = 1;
                        var sameUrl = (win.location.pathname || "") + (win.location.search || "") + (win.location.hash || "");
                        win.history.pushState({ __buenaBackNav: true, sid: sid, depth: 1 }, "", sameUrl);
                    } catch (ePush) {}
                };

                var hasUserActivation = function() {
                    try {
                        var ua = win.navigator && win.navigator.userActivation;
                        if (ua && typeof ua.isActive === "boolean") return ua.isActive;
                    } catch (eUa) {}
                    return true;
                };

                var androidCw = null;
                var isAndroidWebCw = function() {
                    if (isEmbeddedIframe) return false;
                    if (typeof win.CloseWatcher !== "function") return false;
                    try {
                        if (win.Capacitor && typeof win.Capacitor.isNativePlatform === "function" && win.Capacitor.isNativePlatform()) return false;
                    } catch (eCap) {}
                    var ua = String((win.navigator && win.navigator.userAgent) || "");
                    if (/android/i.test(ua)) return true;
                    if (/iphone|ipad|ipod/i.test(ua)) return false;
                    try {
                        var isCoarse = Boolean(win.matchMedia && win.matchMedia("(pointer: coarse)").matches);
                        if (isCoarse && /linux/i.test(ua)) return true;
                    } catch (eMm) {}
                    return false;
                };

                var ensureAndroidCw = function() {
                    if (!isAndroidWebCw() || androidCw) return;
                    if (exitArmedUntil > 0 && Date.now() <= exitArmedUntil) return;
                    try {
                        var w = new win.CloseWatcher();
                        w.onclose = function() {
                            if (androidCw === w) androidCw = null;
                            var act = win.__buenaHandleNativeBack("android_back");
                            if (act === "handled") {
                                setTimeout(ensureAndroidCw, 0);
                            } else if (act === "armed" && backDepth > 0 && win.history && typeof win.history.go === "function") {
                                var d = -backDepth;
                                backDepth = 0;
                                isHandlingPop = true;
                                try { win.history.go(d); } catch (eG) {}
                                setTimeout(function() { isHandlingPop = false; }, 60);
                            }
                        };
                        androidCw = w;
                    } catch (eCw) {}
                };

                var armOnGesture = function() {
                    if (isHandlingPop) return;
                    if (exitArmedUntil > 0) clearExitGuard(true);
                    if (backDepth < 1 && hasUserActivation()) pushGuardState();
                    ensureAndroidCw();
                };

                var isEmbeddedIframe = false;
                try {
                    isEmbeddedIframe = Boolean(win.parent && win.parent !== win);
                } catch (eEmb) {
                    isEmbeddedIframe = true;
                }

                win.__buenaHandleNativeBack = function(source) {
                    var src = String(source || "android_back");
                    var allowExit = (src === "android_back" || src === "native_back");
                    if (tryUnwindUiLayer()) {
                        clearExitGuard(false);
                        return "handled";
                    }
                    if (!allowExit) {
                        return "root";
                    }
                    var nowTs = Date.now();
                    if (exitArmedUntil > 0 && nowTs <= exitArmedUntil) {
                        clearExitGuard(true);
                        return "exit";
                    }
                    clearExitGuard(false);
                    exitArmedUntil = nowTs + EXIT_GUARD_MS;
                    showToast(EXIT_MSG, EXIT_GUARD_MS);
                    exitTimer = setTimeout(function() {
                        exitTimer = null;
                        exitArmedUntil = 0;
                        hideToast();
                        ensureAndroidCw();
                    }, EXIT_GUARD_MS);
                    return "armed";
                };

                if (!isEmbeddedIframe) {
                    try {
                        var initUrl = (win.location.pathname || "") + (win.location.search || "") + (win.location.hash || "");
                        win.history.replaceState({ __buenaBackNav: true, sid: sid, depth: 0 }, "", initUrl);
                    } catch (eRep) {}

                    ensureAndroidCw();

                    win.addEventListener("popstate", function(ev) {
                        if (isHandlingPop) return;
                        isHandlingPop = true;
                        try {
                            var st = ev && ev.state;
                            var incoming = (st && st.__buenaBackNav && st.sid === sid && typeof st.depth === "number") ? st.depth : 0;
                            if (incoming > backDepth) {
                                clearExitGuard(true);
                                backDepth = incoming;
                                return;
                            }
                            backDepth = incoming;
                            if (tryUnwindUiLayer()) {
                                clearExitGuard(false);
                                if (backDepth === 0) pushGuardState();
                                return;
                            }
                            var nowTs = Date.now();
                            if (exitArmedUntil > 0 && nowTs <= exitArmedUntil) {
                                clearExitGuard(true);
                                if (win.history && typeof win.history.back === "function") {
                                    win.history.back();
                                }
                                return;
                            }
                            clearExitGuard(false);
                            exitArmedUntil = nowTs + EXIT_GUARD_MS;
                            showToast(EXIT_MSG, EXIT_GUARD_MS);
                            exitTimer = setTimeout(function() {
                                exitTimer = null;
                                exitArmedUntil = 0;
                                hideToast();
                                ensureAndroidCw();
                            }, EXIT_GUARD_MS);
                            if (backDepth === 0) pushGuardState();
                        } finally {
                            isHandlingPop = false;
                        }
                    });

                    doc.addEventListener("click", armOnGesture, true);
                    doc.addEventListener("keydown", function(ev) {
                        if (!ev) return;
                        var k = String(ev.key || "");
                        var isMac = /mac/i.test((win.navigator && win.navigator.platform) || "") && !/iphone|ipad/i.test((win.navigator && win.navigator.userAgent) || "");
                        var isBackKey = (k === "BrowserBack" || k === "GoBack")
                            || (!isMac && ev.altKey && !ev.ctrlKey && !ev.metaKey && k === "ArrowLeft")
                            || (isMac && ev.metaKey && !ev.ctrlKey && !ev.altKey && k === "[");
                        if (isBackKey) {
                            ev.preventDefault();
                            win.__buenaHandleNativeBack("shortcut");
                            return;
                        }
                        if (k !== "Escape") armOnGesture();
                    }, true);
                }
            }
        } catch (err) {}
    })();
    </script>
    """


def main():
    st.markdown(
        """
        <style>
        html, body, .stApp {
            min-height: 100vh;
            min-height: 100dvh;
            touch-action: pan-x pan-y !important;
            -webkit-text-size-adjust: 100% !important;
            text-size-adjust: 100% !important;
        }
        button, a, [role="button"], .stButton > button, .stDownloadButton > button {
            touch-action: manipulation !important;
            -webkit-tap-highlight-color: transparent !important;
        }
        input, textarea, select, [contenteditable="true"] {
            user-select: text !important;
            -webkit-user-select: text !important;
        }
        section[data-testid="stSidebar"],
        div[data-testid="collapsedControl"],
        button[kind="header"],
        header[data-testid="stHeader"] {
            display: none !important;
        }
        iframe[height="0"] {
            display: block !important;
            height: 0 !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            border: 0 !important;
        }
        .block-container {
            max-width: 100% !important;
            padding: calc(0.35rem + max(env(safe-area-inset-top, 0px), var(--buena-safe-top, 0px))) calc(0.55rem + max(env(safe-area-inset-right, 0px), var(--buena-safe-right, 0px))) calc(0.5rem + max(env(safe-area-inset-bottom, 0px), var(--buena-safe-bottom, 0px)) + var(--buena-kb-inset, 0px)) calc(0.55rem + max(env(safe-area-inset-left, 0px), var(--buena-safe-left, 0px))) !important;
        }
        .top-nav-links {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: flex-end;
            gap: 3px;
        }
        .top-nav-links a {
            background: #1E293B;
            border: 1px solid #334155;
            color: #CBD5E1 !important;
            text-decoration: none !important;
            font-size: 10px;
            font-weight: 600;
            padding: 2px 6px;
            border-radius: 999px;
            white-space: nowrap;
            line-height: 1.25;
        }
        .top-nav-links a.folder-pill {
            border-color: #0284C7;
            color: #7DD3FC !important;
        }
        .top-nav-links a:hover {
            border-color: #38BDF8;
            color: #FFFFFF !important;
        }
        /* Botones consistentes y sin recortes en todas las versiones (V1–V7) */
        .stButton > button,
        .stDownloadButton > button,
        div[data-testid="stPopover"] button {
            white-space: normal !important;
            word-break: normal !important;
            overflow-wrap: break-word !important;
            height: auto !important;
            min-height: 36px !important;
            line-height: 1.25 !important;
            padding: 6px 10px !important;
            border-radius: 7px !important;
            font-size: 12.5px !important;
            font-weight: 600 !important;
            max-width: 100% !important;
            box-sizing: border-box !important;
        }
        .stButton > button p,
        .stDownloadButton > button p,
        div[data-testid="stPopover"] button p {
            white-space: normal !important;
            overflow: visible !important;
            text-overflow: unset !important;
            line-height: 1.25 !important;
            margin: 0 !important;
        }
        section[data-testid="stFileUploaderDropzone"] {
            box-sizing: border-box !important;
            max-width: 100% !important;
        }
        section[data-testid="stFileUploaderDropzone"] > span {
            max-width: 100% !important;
            min-width: 0 !important;
        }
        section[data-testid="stFileUploaderDropzone"] button {
            max-width: 100% !important;
            min-width: 0 !important;
            box-sizing: border-box !important;
            overflow: hidden !important;
        }
        /* Evitar auto-zoom de iOS Safari / iPadOS al enfocar campos en dispositivos táctiles */
        @media (pointer: coarse), (hover: none) and (max-width: 1024px) {
            input,
            textarea,
            select,
            div[data-baseweb="input"] input,
            div[data-baseweb="textarea"] textarea,
            div[data-baseweb="select"] input {
                font-size: 16px !important;
                font-size: max(16px, 1rem) !important;
            }
            div[data-baseweb="select"] > div,
            div[data-baseweb="input"] > div {
                min-height: 36px !important;
                height: auto !important;
            }
        }
        @media (max-width: 640px) {
            .block-container {
                padding: calc(0.3rem + env(safe-area-inset-top, 0px)) calc(0.32rem + env(safe-area-inset-right, 0px)) calc(0.45rem + env(safe-area-inset-bottom, 0px) + var(--buena-kb-inset, 0px)) calc(0.32rem + env(safe-area-inset-left, 0px)) !important;
            }
            .top-nav-links {
                justify-content: flex-start !important;
                flex-wrap: nowrap !important;
                overflow-x: auto !important;
                -webkit-overflow-scrolling: touch;
                scrollbar-width: none;
                padding-bottom: 1px;
            }
            .top-nav-links::-webkit-scrollbar {
                display: none;
            }
            .top-nav-links a {
                font-size: 9.5px;
                padding: 2px 6px;
                flex-shrink: 0;
            }
            .stButton > button,
            .stDownloadButton > button,
            div[data-testid="stPopover"] button {
                font-size: 11.5px !important;
                min-height: 36px !important;
                padding: 5px 6px !important;
            }
            /* Paneles principales a 100% en celular sin romper filas internas compactas */
            div[data-testid="stHorizontalBlock"] {
                flex-wrap: wrap !important;
                gap: 4px !important;
                max-width: 100% !important;
            }
            div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
                min-width: 100% !important;
                max-width: 100% !important;
                flex: 1 1 100% !important;
                box-sizing: border-box !important;
            }
            /* Encabezado superior: App + Versión/Video 360° lado a lado en 1 fila, links debajo en 1 tira deslizable */
            div[data-testid="stHorizontalBlock"]:has(.top-nav-links) > div[data-testid="stColumn"]:nth-child(1) {
                min-width: 0 !important;
                flex: 1 1 40% !important;
            }
            div[data-testid="stHorizontalBlock"]:has(.top-nav-links) > div[data-testid="stColumn"]:nth-child(2) {
                min-width: 0 !important;
                flex: 1.4 1 56% !important;
            }
            div[data-testid="stHorizontalBlock"]:has(.top-nav-links) > div[data-testid="stColumn"]:nth-child(3) {
                min-width: 100% !important;
                flex: 1 1 100% !important;
            }
            /* Controles internos dentro de tarjetas/columnas: 2 columnas fluidas sin desbordar */
            div[data-testid="stColumn"] div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"],
            div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
                min-width: 0 !important;
                flex: 1 1 calc(50% - 4px) !important;
            }
            /* Fila de 3 botones / 3 controles compactos (ej. 🚀 Modo · ↙️ 3/4 Izquierda · 🗑️ Borrar): 1 sola línea */
            div[data-testid="stColumn"] div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(3):last-child),
            div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(3):last-child) {
                flex-wrap: nowrap !important;
            }
            div[data-testid="stColumn"] div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(3):last-child) > div[data-testid="stColumn"],
            div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"]:nth-child(3):last-child) > div[data-testid="stColumn"] {
                min-width: 0 !important;
                flex: 1 1 0% !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    components.html(get_zoom_lock_html(), height=0)

    def _on_version_change() -> None:
        st.session_state["video360_active"] = False
        st.session_state["pagina_mode_active"] = False
        st.session_state["web_mode_active"] = False

    def _toggle_video360_mode() -> None:
        new_val = not bool(st.session_state.get("video360_active", False))
        st.session_state["video360_active"] = new_val
        if new_val:
            st.session_state["pagina_mode_active"] = False
            st.session_state["web_mode_active"] = False

    def _toggle_pagina_mode() -> None:
        new_val = not bool(st.session_state.get("pagina_mode_active", False))
        st.session_state["pagina_mode_active"] = new_val
        if new_val:
            st.session_state["video360_active"] = False
            st.session_state["web_mode_active"] = False

    def _toggle_web_mode() -> None:
        new_val = not bool(st.session_state.get("web_mode_active", False))
        st.session_state["web_mode_active"] = new_val
        if new_val:
            st.session_state["video360_active"] = False
            st.session_state["pagina_mode_active"] = False

    _APP_OPTIONS = ("🤖 Prompts + IA", "📦 Alta de Odoo", "🚀 Alta de Fotos")
    pending_app = st.session_state.pop("_pending_active_app", None)
    if pending_app in _APP_OPTIONS:
        st.session_state["unified_active_app"] = pending_app
    if st.session_state.get("unified_active_app") not in _APP_OPTIONS:
        st.session_state["unified_active_app"] = "🤖 Prompts + IA"

    c_app, c_ver, c_links = st.columns([0.98, 1.65, 2.37], vertical_alignment="center")
    with c_app:
        active_app = st.selectbox(
            "App:",
            list(_APP_OPTIONS),
            key="unified_active_app",
            label_visibility="collapsed",
        )
    with c_ver:
        if active_app == "🤖 Prompts + IA":
            _valid_versions = ["🍌 V9 · NB3", "V1"]
            if st.session_state.get("sidebar_version") not in _valid_versions:
                st.session_state["sidebar_version"] = "🍌 V9 · NB3"
            c_v_sel, c_v_vid, c_v_pag, c_v_web = st.columns([0.92, 0.86, 0.72, 0.64], gap="small", vertical_alignment="center")
            with c_v_sel:
                ver_raw = st.selectbox(
                    "Versión:",
                    _valid_versions,
                    index=0,
                    key="sidebar_version",
                    on_change=_on_version_change,
                    label_visibility="collapsed",
                )
            with c_v_vid:
                is_vid_active = bool(st.session_state.get("video360_active", False))
                st.button(
                    "🎬 Video 360°",
                    type="primary" if is_vid_active else "secondary",
                    use_container_width=True,
                    key="btn_video_360_mode",
                    on_click=_toggle_video360_mode,
                )
            with c_v_pag:
                is_pag_active = bool(st.session_state.get("pagina_mode_active", False))
                st.button(
                    "📄 Página",
                    type="primary" if is_pag_active else "secondary",
                    use_container_width=True,
                    key="btn_pagina_mode",
                    on_click=_toggle_pagina_mode,
                )
            with c_v_web:
                is_web_active = bool(st.session_state.get("web_mode_active", False))
                st.button(
                    "🌐 Web",
                    type="primary" if is_web_active else "secondary",
                    use_container_width=True,
                    key="btn_web_mode",
                    on_click=_toggle_web_mode,
                )
            version = "V9" if "V9" in ver_raw else "V1"
        else:
            version = "V9"
            if st.button("← Prompts", use_container_width=True, key="btn_back_prompts"):
                st.session_state["v9_render_tick"] = int(st.session_state.get("v9_render_tick", 0)) + 1
                st.session_state["_pending_active_app"] = "🤖 Prompts + IA"
                st.rerun()
    with c_links:
        st.markdown(
            """
            <div class="top-nav-links">
                <a class="folder-pill" href="https://drive.google.com/drive/folders/1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX" target="_blank">📁 RENDER</a>
                <a class="folder-pill" href="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/" target="_blank">⚡ AI Studio</a>
                <a href="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app" target="_blank">♊ Gemini</a>
                <a href="https://chatgpt.com/" target="_blank">🤖 ChatGPT</a>
            </div>
            """,
            unsafe_allow_html=True,
        )

    from services.observability import set_run_context

    if active_app == "📦 Alta de Odoo":
        set_run_context("odoo_catalog")
        from modules.ui_helpers import release_drag_only_uploader_guard
        release_drag_only_uploader_guard()
        from modules.odoo_catalog import render_odoo_catalog
        render_odoo_catalog()
        return

    if active_app == "🚀 Alta de Fotos":
        set_run_context("alta_fotos")
        from modules.ui_helpers import release_drag_only_uploader_guard
        release_drag_only_uploader_guard()
        from modules.alta_fotos_hub import render_alta_fotos_hub
        render_alta_fotos_hub()
        return

    if st.session_state.get("pagina_mode_active", False):
        set_run_context("studio_pagina")
        from modules.ui_helpers import release_drag_only_uploader_guard
        release_drag_only_uploader_guard()
        from modules.prompt_studio_web import render_prompt_studio_web
        render_prompt_studio_web()
        return

    if st.session_state.get("web_mode_active", False):
        set_run_context("studio_web_marca")
        from modules.ui_helpers import release_drag_only_uploader_guard
        release_drag_only_uploader_guard()
        from modules.prompt_studio_web_marca import render_prompt_studio_web_marca
        render_prompt_studio_web_marca()
        return

    if st.session_state.get("video360_active", False):
        set_run_context("studio_video_360")
        from modules.ui_helpers import release_drag_only_uploader_guard
        release_drag_only_uploader_guard()
        from modules.prompt_studio_video_360 import render_prompt_studio_video_360
        render_prompt_studio_video_360()
        return

    if version == "V9":
        set_run_context("studio_v9")
        from modules.prompt_studio_v9 import render_prompt_studio_v9
        render_prompt_studio_v9()
    else:
        set_run_context("studio_v1")
        from modules.prompt_studio_v1 import render_prompt_studio
        render_prompt_studio()


if __name__ == "__main__":
    main()
