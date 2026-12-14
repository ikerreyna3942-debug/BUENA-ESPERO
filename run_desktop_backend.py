"""Standalone local backend launcher for Estudio IA — Prompts + Alta de Odoo.

Spawns the Streamlit application on an ephemeral (or configured) localhost port,
silently loads `.env` from `--data-dir` (OS userData) and the repository root
without overriding existing OS environment variables, waits for `/_stcore/health`,
emits a machine-readable JSON readiness event to stdout:
    {"event": "listening", "url": "http://127.0.0.1:<port>", "port": <port>}
and shuts down gracefully on SIGTERM / SIGINT.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import List, Optional


def _resolve_app_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _parse_and_load_env_file(env_path: Path) -> bool:
    if not env_path or not env_path.is_file():
        return False
    try:
        raw_lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return False
    loaded = False
    for line in raw_lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if not key:
            continue
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        if key not in os.environ or not str(os.environ.get(key) or "").strip():
            os.environ[key] = val
            loaded = True
    return loaded


def load_desktop_env(data_dir: Optional[Path], app_root: Path) -> List[str]:
    """Load `.env` silently with precedence: OS env > --data-dir/.env > repo .env."""
    loaded_paths: List[str] = []
    candidates: List[Path] = []
    if data_dir:
        os.environ.setdefault("ESTUDIO_IA_DATA_DIR", str(data_dir))
        candidates.append(data_dir / ".env")
    candidates.append(app_root / ".env")
    for p in candidates:
        if _parse_and_load_env_file(p):
            loaded_paths.append(str(p))
    return loaded_paths


def find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return int(s.getsockname()[1])


def wait_for_health(url: str, timeout: float = 25.0, proc: Optional[subprocess.Popen] = None) -> bool:
    health_url = f"{url.rstrip('/')}/_stcore/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.12)
    return False


def emit_event(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _build_streamlit_args(main_script: Path, host: str, port: int) -> List[str]:
    return [
        "run",
        str(main_script),
        "--server.address",
        host,
        "--server.port",
        str(port),
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
        "--global.developmentMode",
        "false",
        "--server.fileWatcherType",
        "none",
        "--server.enableCORS",
        "false",
        "--server.enableXsrfProtection",
        "false",
        "--server.enableWebsocketCompression",
        "false",
        "--server.maxUploadSize",
        "200",
        "--server.maxMessageSize",
        "200",
    ]


def _run_frozen_inprocess(main_script: Path, host: str, port: int) -> int:
    """Run Streamlit inside the frozen PyInstaller binary while emitting readiness JSON."""
    url = f"http://{host}:{port}"

    def _poll_and_announce() -> None:
        if wait_for_health(url, timeout=30.0):
            emit_event({"event": "listening", "url": url, "port": port, "host": host})

    watcher = threading.Thread(target=_poll_and_announce, daemon=True)
    watcher.start()

    from streamlit.web import cli as stcli

    sys.argv = ["streamlit", *_build_streamlit_args(main_script, host, port)]
    try:
        stcli.main()
    except SystemExit as exc:
        return int(exc.code or 0) if isinstance(exc.code, int) else 0
    return 0


def _run_managed_subprocess(main_script: Path, host: str, port: int, app_root: Path) -> int:
    """Spawn `python -m streamlit run main.py` as a managed child process with clean SIGTERM shutdown."""
    url = f"http://{host}:{port}"
    cmd = [sys.executable, "-m", "streamlit", *_build_streamlit_args(main_script, host, port)]
    child_env = os.environ.copy()
    child_env["PYTHONUNBUFFERED"] = "1"
    child_env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"

    proc = subprocess.Popen(
        cmd,
        cwd=str(app_root),
        env=child_env,
        stdout=subprocess.DEVNULL,
        stderr=sys.stderr,
    )

    stop_requested = threading.Event()

    def _terminate_child(*_args) -> None:
        stop_requested.set()
        if proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    signal.signal(signal.SIGTERM, _terminate_child)
    signal.signal(signal.SIGINT, _terminate_child)

    ready = wait_for_health(url, timeout=25.0, proc=proc)
    if not ready:
        if proc.poll() is None:
            _terminate_child()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        emit_event({"event": "error", "error": "Backend health check failed", "port": port})
        return 1

    emit_event({"event": "listening", "url": url, "port": port, "host": host})

    try:
        while proc.poll() is None:
            if stop_requested.is_set():
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3.0)
                return 0
            time.sleep(0.1)
    except KeyboardInterrupt:
        _terminate_child()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        return 0

    return 0 if stop_requested.is_set() else int(proc.returncode or 0)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Estudio IA Standalone Desktop Backend")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 for ephemeral free port)")
    parser.add_argument("--data-dir", default="", help="OS userData directory containing optional .env")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    app_root = _resolve_app_root()
    data_dir = Path(args.data_dir).expanduser().resolve() if str(args.data_dir or "").strip() else None
    if data_dir:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    load_desktop_env(data_dir, app_root)

    host = str(args.host or "127.0.0.1").strip() or "127.0.0.1"
    port = int(args.port) if int(args.port or 0) > 0 else find_free_port(host)
    main_script = app_root / "main.py"
    if not main_script.is_file():
        emit_event({"event": "error", "error": f"main.py not found at {main_script}"})
        return 1

    if getattr(sys, "frozen", False):
        return _run_frozen_inprocess(main_script, host, port)
    return _run_managed_subprocess(main_script, host, port, app_root)


if __name__ == "__main__":
    raise SystemExit(main())
