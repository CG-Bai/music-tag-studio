"""MusicTag Studio — Native Windows Desktop Application (pywebview + FastAPI)."""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path


def _bootstrap_desktop_env() -> None:
    appdata = os.getenv("APPDATA")
    if appdata:
        data_dir = Path(appdata) / "MusicTagStudio"
    else:
        data_dir = Path.home() / ".musictagstudio"
    data_dir.mkdir(parents=True, exist_ok=True)

    default_music = Path.home() / "Music"
    if not default_music.is_dir():
        default_music = Path.home()

    os.environ.setdefault("DESKTOP_MODE", "true")
    os.environ.setdefault("AUTH_ENABLED", "false")
    os.environ.setdefault("DATA_DIR", str(data_dir))
    os.environ.setdefault("MUSIC_DIR", str(default_music))


_bootstrap_desktop_env()

import uvicorn  # noqa: E402
import webview  # noqa: E402
from webview.dom import DOMEventHandler  # noqa: E402

from app import config, main as app_main  # noqa: E402


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(port: int, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _get_window_hwnd(window: webview.Window) -> int | None:
    """Resolve the native Win32 HWND of the pywebview window."""
    try:
        native = getattr(window, "native", None)
        if native is not None:
            handle = getattr(native, "Handle", None)
            if handle is not None:
                return int(handle.ToInt64())
    except Exception:
        pass
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, window.title)
        if hwnd:
            return int(hwnd)
    except Exception:
        pass
    return None


def _apply_win32_titlebar_theme(window: webview.Window, dark: bool) -> bool:
    """Sync the native Windows 10/11 title bar color with Dark/Light mode via DWM API."""
    if sys.platform != "win32":
        return False
    hwnd = _get_window_hwnd(window)
    if not hwnd:
        return False

    try:
        dwmapi = ctypes.windll.dwmapi
        use_dark = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE: 20 (Win10 20H1+ / Win11), 19 (older Win10)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(use_dark),
                ctypes.sizeof(use_dark),
            )
        # DWMWA_CAPTION_COLOR (35, Win11+): COLORREF is 0x00BBGGRR
        # Dark matches --canvas (#0b0e14 -> 0x00140E0B), Light matches default white (0x00FFFFFF)
        caption_color = ctypes.c_uint(0x00140E0B if dark else 0x00FFFFFF)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),
            ctypes.byref(caption_color),
            ctypes.sizeof(caption_color),
        )
        # DWMWA_TEXT_COLOR (36, Win11+): ensure crisp title text color
        text_color = ctypes.c_uint(0x00FAF1ED if dark else 0x003B291E)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(36),
            ctypes.byref(text_color),
            ctypes.sizeof(text_color),
        )
        return True
    except Exception:
        return False


class DesktopBridge:
    """Native Windows dialogs, titlebar sync & shell helpers exposed via window.pywebview.api."""

    def __init__(self) -> None:
        self._window: webview.Window | None = None

    def attach(self, window: webview.Window) -> None:
        self._window = window

    def set_titlebar_theme(self, theme: str) -> bool:
        if not self._window:
            return False
        return _apply_win32_titlebar_theme(self._window, theme == "dark")

    def pick_folder(self) -> dict[str, object]:
        if not self._window:
            return {"ok": False, "cancelled": True}
        selected = self._window.create_file_dialog(
            webview.FOLDER_DIALOG,
            directory=str(config.MUSIC_DIR),
        )
        if not selected:
            return {"ok": False, "cancelled": True}
        folder = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        new_dir = config.set_desktop_music_dir(Path(folder))
        return {"ok": True, "path": str(new_dir)}

    def pick_files(self) -> dict[str, object]:
        if not self._window:
            return {"ok": False, "cancelled": True, "paths": []}
        file_types = (
            "Audio Files (*.mp3;*.flac;*.m4a;*.mp4;*.ogg;*.opus;*.wav)",
            "All Files (*.*)",
        )
        selected = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            directory=str(config.MUSIC_DIR),
            allow_multiple=True,
            file_types=file_types,
        )
        if not selected:
            return {"ok": False, "cancelled": True, "paths": []}
        paths = [str(p) for p in selected]
        return {"ok": True, "paths": paths}

    def reveal_in_explorer(self, rel_path: str) -> bool:
        try:
            target = config.resolve_safe_path(rel_path, must_exist=True)
            subprocess.Popen(["explorer", "/select,", str(target)])
            return True
        except Exception:
            return False

    def open_external(self, url: str) -> bool:
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            webbrowser.open(url)
            return True
        return False


def _bind_native_drop(window: webview.Window) -> None:
    """Intercept OS file/folder drops on WebView2 so dropped items open directly in-place."""

    def on_drop(e: dict) -> None:
        files = ((e or {}).get("dataTransfer") or {}).get("files") or []
        full_paths = [
            str(f["pywebviewFullPath"])
            for f in files
            if isinstance(f, dict) and f.get("pywebviewFullPath")
        ]
        if full_paths:
            payload = json.dumps(full_paths, ensure_ascii=False)
            window.evaluate_js(
                f"window.dispatchEvent(new CustomEvent('mts-desktop-files-dropped', {{ detail: {{ paths: {payload} }} }}));"
            )

    try:
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception:
        pass


def main() -> None:
    config.load_desktop_preferences()
    config.ensure_directories()

    port = _find_free_port()
    uv_config = uvicorn.Config(
        app_main.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(uv_config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not _wait_for_server(port):
        print("Failed to start local MusicTag Studio server.", file=sys.stderr)
        sys.exit(1)

    bridge = DesktopBridge()
    window = webview.create_window(
        title="MusicTag Studio",
        url=f"http://127.0.0.1:{port}/",
        width=1420,
        height=880,
        min_size=(960, 620),
        js_api=bridge,
        text_select=True,
    )
    bridge.attach(window)

    def on_loaded() -> None:
        _bind_native_drop(window)
        # Sync native titlebar with saved theme in localStorage (defaults to light on desktop)
        try:
            saved_theme = window.evaluate_js("localStorage.getItem('mts_theme') || 'light'")
            _apply_win32_titlebar_theme(window, saved_theme == "dark")
        except Exception:
            pass

    window.events.loaded += on_loaded

    try:
        webview.start(gui="edgechromium", debug=False)
    finally:
        server.should_exit = True
        server_thread.join(timeout=2.0)


if __name__ == "__main__":
    main()
