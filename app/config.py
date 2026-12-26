from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".opus", ".wav"}
)

APP_VERSION: str = os.getenv("APP_VERSION", "1.2.0").strip()
GITHUB_REPO: str = os.getenv("GITHUB_REPO", "CG-Bai/music-tag-studio").strip()
GITHUB_REPO_URL: str = f"https://github.com/{GITHUB_REPO}"

DESKTOP_MODE: bool = os.getenv("DESKTOP_MODE", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

MUSIC_DIR: Path = Path(os.getenv("MUSIC_DIR", "/music")).resolve()
DATA_DIR: Path = Path(os.getenv("DATA_DIR", "/data")).resolve()
TEMP_UPLOAD_DIR: Path = Path(
    os.getenv("TEMP_UPLOAD_DIR", str(Path(tempfile.gettempdir()) / "mts_temp"))
).resolve()
TEMP_PREFIX = "__temp__/"
LOCAL_PREFIX = "__local__/"

# Registered absolute folders & loose files opened via native desktop picker / drag-and-drop
_desktop_folders: list[Path] = []
_desktop_opened_files: list[Path] = []

AUTH_ENABLED: bool = os.getenv(
    "AUTH_ENABLED", "false" if DESKTOP_MODE else "true"
).strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
APP_USERNAME: str = os.getenv("APP_USERNAME", "").strip()
APP_PASSWORD: str = os.getenv("APP_PASSWORD", "")
SESSION_SECRET: str = os.getenv("SESSION_SECRET", "").strip()
REQUEST_TIMEOUT: float = float(os.getenv("REQUEST_TIMEOUT", "12"))


def _desktop_state_file() -> Path:
    return DATA_DIR / "desktop.json"


def ensure_directories() -> None:
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def load_desktop_preferences() -> None:
    global MUSIC_DIR
    if not DESKTOP_MODE:
        return
    cfg_file = _desktop_state_file()
    if not cfg_file.is_file():
        return
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        saved_dir = data.get("music_dir")
        if saved_dir and Path(saved_dir).is_dir():
            MUSIC_DIR = Path(saved_dir).resolve()
    except Exception:
        pass


def set_desktop_music_dir(folder: Path) -> Path:
    global MUSIC_DIR
    if not DESKTOP_MODE:
        raise PermissionError("仅桌面版支持切换本地根目录")
    resolved = folder.resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"文件夹不存在: {folder}")
    MUSIC_DIR = resolved
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _desktop_state_file().write_text(
            json.dumps({"music_dir": str(MUSIC_DIR)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
    return MUSIC_DIR


def register_desktop_folders(paths: list[str]) -> list[Path]:
    if not DESKTOP_MODE:
        raise PermissionError("仅桌面版支持导入本地文件夹")
    existing_map = {str(p.resolve()).lower(): p for p in _desktop_folders}
    added: list[Path] = []
    for raw in paths:
        if not raw:
            continue
        p = Path(raw).resolve()
        if not p.is_dir():
            continue
        key = str(p).lower()
        if key not in existing_map:
            _desktop_folders.append(p)
            existing_map[key] = p
        added.append(existing_map[key])
    return added


def get_desktop_folders() -> list[Path]:
    return [p for p in _desktop_folders if p.is_dir()]


def find_desktop_root_for(target: Path) -> Path | None:
    """Return the registered desktop root folder that contains (or equals) target."""
    resolved = target.resolve()
    best: Path | None = None
    for root in get_desktop_folders():
        root_res = root.resolve()
        try:
            resolved.relative_to(root_res)
            if best is None or len(str(root_res)) > len(str(best)):
                best = root_res
        except ValueError:
            continue
    return best


def remove_desktop_folder(rel_path: str) -> None:
    if not is_local_rel_path(rel_path):
        return
    raw = rel_path[len(LOCAL_PREFIX) :]
    target_key = str(Path(raw).resolve()).lower()
    _desktop_folders[:] = [
        p for p in _desktop_folders if str(p.resolve()).lower() != target_key
    ]


def register_desktop_files(paths: list[str]) -> list[Path]:
    if not DESKTOP_MODE:
        raise PermissionError("仅桌面版支持直接打开任意本地文件")
    existing_map = {str(p).lower(): p for p in _desktop_opened_files}
    added: list[Path] = []
    for raw in paths:
        if not raw:
            continue
        p = Path(raw).resolve()
        if not is_audio_file(p):
            continue
        key = str(p).lower()
        if key not in existing_map:
            _desktop_opened_files.insert(0, p)
            existing_map[key] = p
        added.append(p)
    return added


def get_desktop_opened_files() -> list[Path]:
    return [p for p in _desktop_opened_files if p.is_file()]


def remove_desktop_opened_file(rel_path: str) -> None:
    if not is_local_rel_path(rel_path):
        return
    raw = rel_path[len(LOCAL_PREFIX) :]
    target_key = str(Path(raw).resolve()).lower()
    _desktop_opened_files[:] = [
        p for p in _desktop_opened_files if str(p.resolve()).lower() != target_key
    ]


def clear_desktop_opened_files() -> None:
    _desktop_opened_files.clear()


def clear_desktop_workspace() -> None:
    _desktop_folders.clear()
    _desktop_opened_files.clear()


def is_temp_rel_path(rel_path: str) -> bool:
    cleaned = (rel_path or "").replace("\\", "/").lstrip("/")
    return cleaned == "__temp__" or cleaned.startswith(TEMP_PREFIX)


def is_local_rel_path(rel_path: str) -> bool:
    cleaned = (rel_path or "").replace("\\", "/").lstrip("/")
    return cleaned.startswith(LOCAL_PREFIX)


def resolve_safe_path(rel_path: str = "", *, must_exist: bool = True) -> Path:
    """Resolve a user-supplied relative path safely inside MUSIC_DIR, TEMP_UPLOAD_DIR, or registered desktop files."""
    cleaned = (rel_path or "").replace("\\", "/").lstrip("/")

    if is_local_rel_path(cleaned):
        if not DESKTOP_MODE:
            raise PermissionError("路径越界：服务端模式禁止直接访问任意本地路径")
        raw_abs = cleaned[len(LOCAL_PREFIX) :]
        target = Path(raw_abs).resolve()
        allowed_file_keys = {str(p.resolve()).lower() for p in _desktop_opened_files}
        if str(target).lower() not in allowed_file_keys and find_desktop_root_for(target) is None:
            raise PermissionError("该本地路径未通过文件/文件夹选择器导入")
    elif is_temp_rel_path(cleaned):
        sub = cleaned[len(TEMP_PREFIX) :] if cleaned.startswith(TEMP_PREFIX) else ""
        root = TEMP_UPLOAD_DIR.resolve()
        root.mkdir(parents=True, exist_ok=True)
        target = (root / sub).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise PermissionError("路径越界：不允许访问临时目录以外的文件") from exc
    else:
        root = MUSIC_DIR.resolve()
        target = (root / cleaned).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise PermissionError("路径越界：只允许访问已挂载的音乐目录内部文件") from exc

    if must_exist and not target.exists():
        raise FileNotFoundError(f"路径不存在: {cleaned or '/'}")
    return target


def to_rel_path(path: Path) -> str:
    """Convert an absolute path inside MUSIC_DIR, TEMP_UPLOAD_DIR, or desktop local files to API path."""
    resolved = path.resolve()
    temp_root = TEMP_UPLOAD_DIR.resolve()
    try:
        rel_tmp = resolved.relative_to(temp_root)
        return TEMP_PREFIX.rstrip("/") if str(rel_tmp) == "." else f"{TEMP_PREFIX}{rel_tmp.as_posix()}"
    except ValueError:
        pass

    if DESKTOP_MODE:
        return f"{LOCAL_PREFIX}{resolved.as_posix()}"

    root = MUSIC_DIR.resolve()
    try:
        rel = resolved.relative_to(root)
        return "" if str(rel) == "." else rel.as_posix()
    except ValueError:
        raise


def is_audio_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
