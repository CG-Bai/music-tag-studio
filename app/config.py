from __future__ import annotations

import os
import tempfile
from pathlib import Path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".opus", ".wav"}
)

APP_VERSION: str = os.getenv("APP_VERSION", "1.1.0").strip()
GITHUB_REPO: str = os.getenv("GITHUB_REPO", "CG-Bai/music-tag-studio").strip()
GITHUB_REPO_URL: str = f"https://github.com/{GITHUB_REPO}"

MUSIC_DIR: Path = Path(os.getenv("MUSIC_DIR", "/music")).resolve()
DATA_DIR: Path = Path(os.getenv("DATA_DIR", "/data")).resolve()
TEMP_UPLOAD_DIR: Path = Path(
    os.getenv("TEMP_UPLOAD_DIR", str(Path(tempfile.gettempdir()) / "mts_temp"))
).resolve()
TEMP_PREFIX = "__temp__/"

AUTH_ENABLED: bool = os.getenv("AUTH_ENABLED", "true").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
# Optional env overrides; leave empty to register an admin account in the browser on first visit
APP_USERNAME: str = os.getenv("APP_USERNAME", "").strip()
APP_PASSWORD: str = os.getenv("APP_PASSWORD", "")
SESSION_SECRET: str = os.getenv("SESSION_SECRET", "").strip()
REQUEST_TIMEOUT: float = float(os.getenv("REQUEST_TIMEOUT", "12"))


def ensure_directories() -> None:
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def is_temp_rel_path(rel_path: str) -> bool:
    cleaned = (rel_path or "").replace("\\", "/").lstrip("/")
    return cleaned == "__temp__" or cleaned.startswith(TEMP_PREFIX)


def resolve_safe_path(rel_path: str = "", *, must_exist: bool = True) -> Path:
    """Resolve a user-supplied relative path safely inside MUSIC_DIR or TEMP_UPLOAD_DIR."""
    cleaned = (rel_path or "").replace("\\", "/").lstrip("/")
    if is_temp_rel_path(cleaned):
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
    """Convert an absolute path inside MUSIC_DIR or TEMP_UPLOAD_DIR to POSIX relative path."""
    resolved = path.resolve()
    temp_root = TEMP_UPLOAD_DIR.resolve()
    try:
        rel_tmp = resolved.relative_to(temp_root)
        return TEMP_PREFIX.rstrip("/") if str(rel_tmp) == "." else f"{TEMP_PREFIX}{rel_tmp.as_posix()}"
    except ValueError:
        pass

    root = MUSIC_DIR.resolve()
    rel = resolved.relative_to(root)
    return "" if str(rel) == "." else rel.as_posix()


def is_audio_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
