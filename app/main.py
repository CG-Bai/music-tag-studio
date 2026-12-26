from __future__ import annotations

import base64
import mimetypes
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import auth, config, history
from .scrapers import download_cover_bytes, is_allowed_cover_url, search_all_sources
from .tagger import read_audio_cover, read_audio_metadata, write_audio_metadata

SESSION_COOKIE = "mts_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 14  # 14 days

app = FastAPI(
    title="MusicTag Studio Web",
    version=config.APP_VERSION,
    description="Dockerized music metadata, cover art & lyrics scraper for 1Panel / NAS",
)

def _resolve_static_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "app" / "static"
        if candidate.is_dir():
            return candidate
    return Path(__file__).parent / "static"


STATIC_DIR = _resolve_static_dir()


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(auth.get_session_secret(), salt="mts-auth")


def _set_session_cookie(response: Response, username: str) -> None:
    token = _serializer().dumps({"u": username})
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )


def _verify_session(request: Request) -> bool:
    if not config.AUTH_ENABLED:
        return True
    if auth.needs_setup():
        return False
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return False
    expected_user = auth.get_active_username()
    if not expected_user:
        return False
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE)
        return isinstance(data, dict) and data.get("u") == expected_user
    except (BadSignature, SignatureExpired):
        return False


def require_auth(request: Request) -> None:
    if not _verify_session(request):
        raise HTTPException(status_code=401, detail="请先登录")


@app.on_event("startup")
def on_startup() -> None:
    config.load_desktop_preferences()
    config.ensure_directories()
    history.init_db()


# ---------------------------------------------------------------------------
# Health & Auth
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": config.APP_VERSION,
        "desktop_mode": config.DESKTOP_MODE,
        "music_dir": str(config.MUSIC_DIR),
        "auth_enabled": config.AUTH_ENABLED,
        "needs_setup": auth.needs_setup(),
    }


_update_cache: dict[str, Any] = {"ts": 0.0, "data": None}
UPDATE_CACHE_TTL = 1800  # 30 minutes


def _parse_semver(ver: str) -> tuple[int, ...]:
    cleaned = re.sub(r"^[vV]", "", str(ver or "").strip())
    nums = re.findall(r"\d+", cleaned)
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def _is_newer_version(latest: str, current: str) -> bool:
    a = _parse_semver(latest)
    b = _parse_semver(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


@app.get("/api/system/update-check")
async def check_system_update(force: bool = Query(default=False)) -> dict[str, Any]:
    now = time.time()
    if (
        not force
        and _update_cache["data"] is not None
        and (now - float(_update_cache["ts"])) < UPDATE_CACHE_TTL
    ):
        return _update_cache["data"]

    result: dict[str, Any] = {
        "current_version": config.APP_VERSION,
        "latest_version": config.APP_VERSION,
        "has_update": False,
        "release_name": "",
        "release_notes": "",
        "release_url": f"{config.GITHUB_REPO_URL}/releases",
        "repo_url": config.GITHUB_REPO_URL,
        "published_at": "",
        "checked": False,
    }

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"MusicTagStudio/{config.APP_VERSION}",
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0), follow_redirects=True) as client:
            resp = await client.get(
                f"https://api.github.com/repos/{config.GITHUB_REPO}/releases/latest",
                headers=headers,
            )
            if resp.status_code == 200:
                rel = resp.json()
                tag = str(rel.get("tag_name") or "").strip()
                latest_clean = tag.lstrip("vV")
                if latest_clean:
                    result.update(
                        {
                            "latest_version": latest_clean,
                            "has_update": _is_newer_version(latest_clean, config.APP_VERSION),
                            "release_name": str(rel.get("name") or tag),
                            "release_notes": str(rel.get("body") or "").strip(),
                            "release_url": str(rel.get("html_url") or result["release_url"]),
                            "published_at": str(rel.get("published_at") or ""),
                            "checked": True,
                        }
                    )
            else:
                # Fallback to latest git tag if no formal GitHub Release has been published yet
                t_resp = await client.get(
                    f"https://api.github.com/repos/{config.GITHUB_REPO}/tags",
                    params={"per_page": 5},
                    headers=headers,
                )
                if t_resp.status_code == 200:
                    tags = t_resp.json()
                    if isinstance(tags, list) and tags:
                        best_tag = max(
                            (str(item.get("name") or "") for item in tags if item.get("name")),
                            key=_parse_semver,
                            default="",
                        )
                        latest_clean = best_tag.lstrip("vV")
                        if latest_clean:
                            result.update(
                                {
                                    "latest_version": latest_clean,
                                    "has_update": _is_newer_version(latest_clean, config.APP_VERSION),
                                    "release_name": best_tag,
                                    "release_url": f"{config.GITHUB_REPO_URL}/releases/tag/{best_tag}",
                                    "checked": True,
                                }
                            )
                    else:
                        result["checked"] = True
    except Exception:
        pass

    _update_cache["ts"] = now
    _update_cache["data"] = result
    return result


class LoginRequest(BaseModel):
    username: str
    password: str


class SetupRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    new_username: str | None = None


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    authed = _verify_session(request)
    profile = auth.get_profile() if authed else {}
    return {
        "desktop_mode": config.DESKTOP_MODE,
        "music_dir": str(config.MUSIC_DIR),
        "auth_enabled": config.AUTH_ENABLED,
        "needs_setup": auth.needs_setup(),
        "authenticated": authed,
        "username": auth.get_active_username() if authed else None,
        "nickname": profile.get("nickname", ""),
        "spotify_configured": profile.get("spotify_configured", False),
    }


@app.post("/api/auth/setup")
def auth_setup(payload: SetupRequest, response: Response) -> dict[str, Any]:
    if not config.AUTH_ENABLED:
        return {"ok": True, "username": payload.username}
    try:
        username = auth.setup_admin(payload.username, payload.password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _set_session_cookie(response, username)
    return {"ok": True, "username": username}


@app.post("/api/auth/login")
def auth_login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    if not config.AUTH_ENABLED:
        return {"ok": True, "username": "local"}
    if auth.needs_setup():
        raise HTTPException(status_code=400, detail="请先完成首次管理员账号注册")

    ok, username = auth.verify_credentials(payload.username, payload.password)
    if not ok or not username:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    _set_session_cookie(response, username)
    return {"ok": True, "username": username}


@app.post("/api/auth/change-password", dependencies=[Depends(require_auth)])
def auth_change_password(payload: ChangePasswordRequest, response: Response) -> dict[str, Any]:
    if not config.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="未开启登录鉴权")
    try:
        username = auth.change_password(
            payload.current_password,
            payload.new_password,
            payload.new_username,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _set_session_cookie(response, username)
    return {"ok": True, "username": username}


@app.post("/api/auth/logout")
def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Admin Panel: Profile, Scraper Settings & Operation History
# ---------------------------------------------------------------------------


class UpdateProfileRequest(BaseModel):
    nickname: str | None = None
    email: str | None = None
    bio: str | None = None
    spotify_client_id: str | None = None
    spotify_client_secret: str | None = None


@app.get("/api/admin/profile", dependencies=[Depends(require_auth)])
def admin_get_profile() -> dict[str, Any]:
    return auth.get_profile()


@app.put("/api/admin/profile", dependencies=[Depends(require_auth)])
def admin_update_profile(payload: UpdateProfileRequest) -> dict[str, Any]:
    return auth.update_profile(
        nickname=payload.nickname,
        email=payload.email,
        bio=payload.bio,
        spotify_client_id=payload.spotify_client_id,
        spotify_client_secret=payload.spotify_client_secret,
    )


@app.get("/api/admin/history", dependencies=[Depends(require_auth)])
def admin_get_history(
    action: str = Query(default=""),
    status: str = Query(default=""),
    keyword: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return history.query_history(
        action=action,
        status=status,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )


@app.delete("/api/admin/history", dependencies=[Depends(require_auth)])
def admin_clear_history() -> dict[str, Any]:
    deleted = history.clear_history()
    return {"ok": True, "deleted": deleted}


# ---------------------------------------------------------------------------
# File System Browsing & Upload
# ---------------------------------------------------------------------------


def _count_direct_items(folder: Path) -> int:
    count = 0
    try:
        for child in folder.iterdir():
            if child.name.startswith("."):
                continue
            if child.is_dir() or config.is_audio_file(child):
                count += 1
    except OSError:
        pass
    return count


def _build_desktop_breadcrumbs(target: Path) -> tuple[str | None, list[dict[str, str]]]:
    root = config.find_desktop_root_for(target)
    if root is None:
        return "", [{"label": target.name or str(target), "path": config.to_rel_path(target)}]
    target_res = target.resolve()
    rel = target_res.relative_to(root)
    crumbs = [{"label": root.name or str(root), "path": config.to_rel_path(root)}]
    if str(rel) == ".":
        return "", crumbs
    acc = root
    for part in rel.parts:
        acc = acc / part
        crumbs.append({"label": part, "path": config.to_rel_path(acc)})
    parent_rel = "" if target_res == root else config.to_rel_path(target_res.parent)
    return parent_rel, crumbs


@app.get("/api/fs/list", dependencies=[Depends(require_auth)])
def list_directory(
    path: str = Query(default=""),
    with_meta: bool = Query(default=False),
) -> dict[str, Any]:
    if config.DESKTOP_MODE and not (path or "").strip():
        # Virtual workspace root: show all imported folders + loose opened files
        imported_dirs = config.get_desktop_folders()
        name_counts: dict[str, int] = {}
        for d in imported_dirs:
            k = (d.name or str(d)).lower()
            name_counts[k] = name_counts.get(k, 0) + 1

        folders: list[dict[str, Any]] = []
        for d in imported_dirs:
            base_name = d.name or str(d)
            label = (
                f"{base_name} ({d.parent.name or str(d.parent)})"
                if name_counts.get(base_name.lower(), 0) > 1
                else base_name
            )
            folders.append(
                {
                    "name": label,
                    "path": config.to_rel_path(d),
                    "display_path": str(d),
                    "item_count": _count_direct_items(d),
                    "removable": True,
                }
            )

        files: list[dict[str, Any]] = []
        for entry in config.get_desktop_opened_files():
            if with_meta:
                try:
                    meta = read_audio_metadata(entry)
                    meta["name"] = entry.name
                    meta["display_path"] = str(entry)
                    meta["removable"] = True
                    files.append(meta)
                    continue
                except Exception:
                    pass
            stat = entry.stat()
            files.append(
                {
                    "name": entry.name,
                    "filename": entry.name,
                    "path": config.to_rel_path(entry),
                    "display_path": str(entry),
                    "size": stat.st_size,
                    "format": entry.suffix.lstrip(".").upper(),
                    "mtime": int(stat.st_mtime),
                    "has_cover": False,
                    "lyrics": "",
                    "title": "",
                    "artist": "",
                    "album": "",
                    "removable": True,
                }
            )

        return {
            "path": "",
            "parent": None,
            "breadcrumbs": [],
            "folders": folders,
            "files": files,
        }

    try:
        target = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not target.is_dir():
        raise HTTPException(status_code=400, detail="目标路径不是文件夹")

    folders = []
    files = []

    try:
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"无权限读取目录: {exc}") from exc

    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            folders.append(
                {
                    "name": entry.name,
                    "path": config.to_rel_path(entry),
                    "display_path": str(entry) if config.DESKTOP_MODE else "",
                    "item_count": _count_direct_items(entry),
                }
            )
        elif config.is_audio_file(entry):
            if with_meta:
                try:
                    meta = read_audio_metadata(entry)
                    meta["name"] = entry.name
                    if config.DESKTOP_MODE:
                        meta["display_path"] = str(entry)
                    files.append(meta)
                    continue
                except Exception:
                    pass
            stat = entry.stat()
            files.append(
                {
                    "name": entry.name,
                    "filename": entry.name,
                    "path": config.to_rel_path(entry),
                    "display_path": str(entry) if config.DESKTOP_MODE else "",
                    "size": stat.st_size,
                    "format": entry.suffix.lstrip(".").upper(),
                    "mtime": int(stat.st_mtime),
                    "has_cover": False,
                    "lyrics": "",
                    "title": "",
                    "artist": "",
                    "album": "",
                }
            )

    rel_cur = config.to_rel_path(target)
    if config.DESKTOP_MODE:
        parent_rel, breadcrumbs = _build_desktop_breadcrumbs(target)
        return {
            "path": rel_cur,
            "parent": parent_rel,
            "breadcrumbs": breadcrumbs,
            "folders": folders,
            "files": files,
        }

    parent_rel = ""
    if rel_cur:
        parent_path = target.parent
        try:
            parent_rel = config.to_rel_path(parent_path)
        except ValueError:
            parent_rel = ""

    return {
        "path": rel_cur,
        "parent": parent_rel if rel_cur else None,
        "folders": folders,
        "files": files,
    }


@app.get("/api/fs/scan-folder", dependencies=[Depends(require_auth)])
def scan_folder(
    path: str = Query(default=""),
    recursive: bool = Query(default=True),
) -> dict[str, Any]:
    if config.DESKTOP_MODE and not (path or "").strip():
        seen: set[str] = set()
        audio_paths: list[Path] = []
        for folder in config.get_desktop_folders():
            iterator = folder.rglob("*") if recursive else folder.iterdir()
            for p in sorted(iterator, key=lambda x: x.as_posix().lower()):
                if config.is_audio_file(p) and not p.name.startswith("."):
                    k = str(p.resolve()).lower()
                    if k not in seen:
                        seen.add(k)
                        audio_paths.append(p)
        for p in config.get_desktop_opened_files():
            k = str(p.resolve()).lower()
            if k not in seen:
                seen.add(k)
                audio_paths.append(p)
        tracks: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for p in audio_paths:
            try:
                meta = read_audio_metadata(p)
                meta["display_path"] = str(p.resolve())
                tracks.append(meta)
            except Exception as exc:
                errors.append({"path": config.to_rel_path(p), "error": str(exc)})
        return {"tracks": tracks, "errors": errors, "total": len(tracks)}

    try:
        target = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not target.is_dir():
        raise HTTPException(status_code=400, detail="目标路径不是文件夹")

    iterator = target.rglob("*") if recursive else target.iterdir()
    audio_paths = sorted(
        (p for p in iterator if config.is_audio_file(p) and not p.name.startswith(".")),
        key=lambda p: p.as_posix().lower(),
    )

    tracks = []
    errors = []
    for p in audio_paths:
        try:
            meta = read_audio_metadata(p)
            if config.DESKTOP_MODE:
                meta["display_path"] = str(p.resolve())
            tracks.append(meta)
        except Exception as exc:
            errors.append({"path": config.to_rel_path(p), "error": str(exc)})

    return {"tracks": tracks, "errors": errors, "total": len(tracks)}


@app.post("/api/fs/upload", dependencies=[Depends(require_auth)])
async def upload_audio_files(
    files: list[UploadFile] = File(...),
    target_dir: str = Form(default=""),
    temp_only: bool = Form(default=True),
) -> dict[str, Any]:
    """Upload local audio files. Defaults to ephemeral /tmp staging so /music is never polluted."""
    if temp_only:
        config.ensure_directories()
        dest_dir = config.TEMP_UPLOAD_DIR.resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
    else:
        dest_rel = target_dir.strip()
        try:
            dest_dir = config.resolve_safe_path(dest_rel, must_exist=False)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        dest_dir.mkdir(parents=True, exist_ok=True)

    uploaded: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for up in files:
        raw_name = Path(up.filename or "untitled").name
        ext = Path(raw_name).suffix.lower()
        if ext not in config.SUPPORTED_EXTENSIONS:
            skipped.append({"filename": raw_name, "reason": f"不支持的格式 {ext or '(无后缀)'}"})
            continue

        dest_path = dest_dir / raw_name
        if dest_path.exists():
            stem = dest_path.stem
            idx = 1
            while (dest_dir / f"{stem}_{idx}{ext}").exists():
                idx += 1
            dest_path = dest_dir / f"{stem}_{idx}{ext}"

        content = await up.read()
        dest_path.write_bytes(content)
        try:
            meta = read_audio_metadata(dest_path)
            meta["is_temp"] = temp_only
            uploaded.append(meta)
            history.record_event(
                action="upload",
                status="success",
                track_path=meta["path"],
                track_title=meta.get("title") or meta["filename"],
                track_artist=meta.get("artist") or "",
                detail="导入到本机暂存区（未写入服务器音乐目录）" if temp_only else f"上传至 /music/{meta['path']}",
            )
        except Exception as exc:
            dest_path.unlink(missing_ok=True)
            skipped.append({"filename": raw_name, "reason": f"文件解析失败: {exc}"})

    return {"tracks": uploaded, "skipped": skipped, "temp_only": temp_only}


@app.get("/api/temp/list", dependencies=[Depends(require_auth)])
def list_temp_tracks() -> dict[str, Any]:
    config.ensure_directories()
    root = config.TEMP_UPLOAD_DIR.resolve()
    tracks: list[dict[str, Any]] = []
    if root.is_dir():
        for entry in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if config.is_audio_file(entry):
                try:
                    meta = read_audio_metadata(entry)
                    meta["name"] = entry.name
                    meta["is_temp"] = True
                    tracks.append(meta)
                except Exception:
                    pass
    return {"tracks": tracks, "total": len(tracks)}


@app.delete("/api/temp/item", dependencies=[Depends(require_auth)])
def delete_temp_track(path: str = Query(...)) -> dict[str, Any]:
    if not config.is_temp_rel_path(path):
        raise HTTPException(status_code=403, detail="只能删除本机暂存区的临时文件")
    try:
        p = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError:
        return {"ok": True}
    if p.is_file():
        p.unlink(missing_ok=True)
        p.with_suffix(".lrc").unlink(missing_ok=True)
    return {"ok": True}


@app.delete("/api/temp/clear", dependencies=[Depends(require_auth)])
def clear_temp_tracks() -> dict[str, Any]:
    config.ensure_directories()
    root = config.TEMP_UPLOAD_DIR.resolve()
    removed = 0
    if root.is_dir():
        for entry in root.iterdir():
            if entry.is_file():
                entry.unlink(missing_ok=True)
                removed += 1
    return {"ok": True, "removed": removed}


# ---------------------------------------------------------------------------
# Windows Desktop Native Direct-File Endpoints (DESKTOP_MODE=true only)
# ---------------------------------------------------------------------------


class DesktopSetFolderRequest(BaseModel):
    path: str


class DesktopOpenFilesRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)


@app.post("/api/desktop/set-folder", dependencies=[Depends(require_auth)])
def desktop_set_folder(payload: DesktopSetFolderRequest) -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")
    try:
        new_dir = config.set_desktop_music_dir(Path(payload.path))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"ok": True, "music_dir": str(new_dir)}


@app.post("/api/desktop/open-files", dependencies=[Depends(require_auth)])
def desktop_open_files(payload: DesktopOpenFilesRequest) -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")

    dir_inputs: list[str] = []
    file_inputs: list[str] = []
    for raw in payload.paths:
        if not raw:
            continue
        p = Path(raw)
        if p.is_dir():
            dir_inputs.append(str(p))
        elif config.is_audio_file(p):
            file_inputs.append(str(p))

    added_folders = config.register_desktop_folders(dir_inputs)
    if added_folders:
        # Remember the last picked folder as default directory for next OS dialog
        try:
            config.set_desktop_music_dir(added_folders[-1])
        except Exception:
            pass
    added_files = config.register_desktop_files(file_inputs)

    total_folders = len(config.get_desktop_folders())
    total_files = len(config.get_desktop_opened_files())

    # If the user imported a single folder and has only 1 folder + 0 loose files total,
    # open directly into it; if multiple folders (or mixed folders + files), show the
    # Workspace Root so each folder is displayed cleanly as its own folder entry!
    open_dir = ""
    if len(added_folders) == 1 and not added_files and total_folders == 1 and total_files == 0:
        open_dir = config.to_rel_path(added_folders[0])

    first_track_path = config.to_rel_path(added_files[0]) if added_files else None

    return {
        "added_folders": len(added_folders),
        "added_files": len(added_files),
        "total_folders": total_folders,
        "total_files": total_files,
        "open_dir": open_dir,
        "first_track_path": first_track_path,
    }


@app.delete("/api/desktop/workspace-item", dependencies=[Depends(require_auth)])
def desktop_remove_workspace_item(path: str = Query(...)) -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")
    config.remove_desktop_folder(path)
    config.remove_desktop_opened_file(path)
    return {
        "ok": True,
        "total_folders": len(config.get_desktop_folders()),
        "total_files": len(config.get_desktop_opened_files()),
    }


@app.delete("/api/desktop/workspace", dependencies=[Depends(require_auth)])
def desktop_clear_workspace() -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")
    config.clear_desktop_workspace()
    return {"ok": True}


@app.get("/api/desktop/opened-files", dependencies=[Depends(require_auth)])
def desktop_list_opened_files() -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        return {"tracks": [], "total": 0}
    tracks: list[dict[str, Any]] = []
    for p in config.get_desktop_opened_files():
        try:
            meta = read_audio_metadata(p)
            meta["path"] = f"{config.LOCAL_PREFIX}{p.resolve().as_posix()}"
            meta["name"] = p.name
            meta["display_path"] = str(p.resolve())
            meta["is_local_direct"] = True
            tracks.append(meta)
        except Exception:
            pass
    return {"tracks": tracks, "total": len(tracks)}


@app.delete("/api/desktop/opened-file", dependencies=[Depends(require_auth)])
def desktop_remove_opened_file(path: str = Query(...)) -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")
    config.remove_desktop_opened_file(path)
    return {"ok": True}


@app.delete("/api/desktop/opened-files", dependencies=[Depends(require_auth)])
def desktop_clear_opened_files() -> dict[str, Any]:
    if not config.DESKTOP_MODE:
        raise HTTPException(status_code=403, detail="仅桌面版可用")
    config.clear_desktop_opened_files()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Track Metadata, Cover, Stream, Download, Save
# ---------------------------------------------------------------------------


class LoadTracksRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)


@app.post("/api/tracks/load", dependencies=[Depends(require_auth)])
def load_tracks(payload: LoadTracksRequest) -> dict[str, Any]:
    tracks: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for rel in payload.paths:
        try:
            p = config.resolve_safe_path(rel, must_exist=True)
            if not config.is_audio_file(p):
                errors.append({"path": rel, "error": "不是支持的音频文件"})
                continue
            tracks.append(read_audio_metadata(p))
        except Exception as exc:
            errors.append({"path": rel, "error": str(exc)})
    return {"tracks": tracks, "errors": errors}


@app.get("/api/tracks/meta", dependencies=[Depends(require_auth)])
def get_track_meta(path: str = Query(...)) -> dict[str, Any]:
    try:
        p = config.resolve_safe_path(path, must_exist=True)
        if not config.is_audio_file(p):
            raise HTTPException(status_code=400, detail="不是支持的音频文件")
        return read_audio_metadata(p)
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"读取音频标签失败: {exc}") from exc


@app.get("/api/tracks/cover", dependencies=[Depends(require_auth)])
def get_track_cover(path: str = Query(...)) -> Response:
    try:
        p = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    cover_bytes, mime = read_audio_cover(p)
    if not cover_bytes:
        raise HTTPException(status_code=404, detail="该音频没有内嵌封面")
    return Response(
        content=cover_bytes,
        media_type=mime or "image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/tracks/stream", dependencies=[Depends(require_auth)])
def stream_track(path: str = Query(...)) -> FileResponse:
    try:
        p = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not config.is_audio_file(p):
        raise HTTPException(status_code=400, detail="不是支持的音频文件")
    mime, _ = mimetypes.guess_type(p.name)
    return FileResponse(p, media_type=mime or "application/octet-stream")


@app.get("/api/tracks/download", dependencies=[Depends(require_auth)])
def download_track(path: str = Query(...)) -> FileResponse:
    try:
        p = config.resolve_safe_path(path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not config.is_audio_file(p):
        raise HTTPException(status_code=400, detail="不是支持的音频文件")
    return FileResponse(p, filename=p.name, media_type="application/octet-stream")


class SaveTrackRequest(BaseModel):
    path: str
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    track: str | None = None
    year: str | None = None
    genre: str | None = None
    lyrics: str | None = None
    cover_url: str | None = None
    cover_base64: str | None = None
    clear_cover: bool = False
    export_lrc: bool = False


@app.post("/api/tracks/save", dependencies=[Depends(require_auth)])
async def save_track(payload: SaveTrackRequest) -> dict[str, Any]:
    try:
        p = config.resolve_safe_path(payload.path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not config.is_audio_file(p):
        raise HTTPException(status_code=400, detail="不是支持的音频文件")

    cover_bytes: bytes | None = None
    if payload.cover_base64:
        try:
            raw_b64 = payload.cover_base64
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            cover_bytes = base64.b64decode(raw_b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"封面图片解码失败: {exc}") from exc
    elif payload.cover_url:
        try:
            cover_bytes = await download_cover_bytes(payload.cover_url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"下载远程封面失败: {exc}") from exc

    try:
        updated = write_audio_metadata(
            p,
            payload.model_dump(
                include={
                    "title",
                    "artist",
                    "album",
                    "album_artist",
                    "track",
                    "year",
                    "genre",
                    "lyrics",
                }
            ),
            cover_bytes=cover_bytes,
            clear_cover=payload.clear_cover,
            export_lrc=payload.export_lrc,
        )
    except Exception as exc:
        history.record_event(
            action="save",
            status="failed",
            track_path=payload.path,
            track_title=payload.title or "",
            track_artist=payload.artist or "",
            detail=f"保存失败: {exc}",
        )
        raise HTTPException(status_code=500, detail=f"写入标签失败: {exc}") from exc

    details: list[str] = ["已写入标签"]
    if cover_bytes:
        details.append("更新封面")
    elif payload.clear_cover:
        details.append("清除封面")
    if payload.lyrics and payload.lyrics.strip():
        details.append("写入内嵌歌词")
    if payload.export_lrc:
        details.append("导出同名.lrc")
    history.record_event(
        action="save",
        status="success",
        track_path=updated["path"],
        track_title=updated.get("title") or updated["filename"],
        track_artist=updated.get("artist") or "",
        detail=" / ".join(details),
    )

    return {"ok": True, "track": updated}


@app.post("/api/tracks/export", dependencies=[Depends(require_auth)])
async def export_modified_track(payload: SaveTrackRequest) -> FileResponse:
    """Apply edits to a temporary copy and download directly without modifying the server file."""
    try:
        src_path = config.resolve_safe_path(payload.path, must_exist=True)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not config.is_audio_file(src_path):
        raise HTTPException(status_code=400, detail="不是支持的音频文件")

    cover_bytes: bytes | None = None
    if payload.cover_base64:
        try:
            raw_b64 = payload.cover_base64
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            cover_bytes = base64.b64decode(raw_b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"封面图片解码失败: {exc}") from exc
    elif payload.cover_url:
        try:
            cover_bytes = await download_cover_bytes(payload.cover_url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"下载远程封面失败: {exc}") from exc

    tmp_dir = Path(tempfile.mkdtemp(prefix="mts_export_"))
    tmp_file = tmp_dir / src_path.name
    try:
        shutil.copy2(src_path, tmp_file)
        write_audio_metadata(
            tmp_file,
            payload.model_dump(
                include={
                    "title",
                    "artist",
                    "album",
                    "album_artist",
                    "track",
                    "year",
                    "genre",
                    "lyrics",
                }
            ),
            cover_bytes=cover_bytes,
            clear_cover=payload.clear_cover,
            export_lrc=False,
            return_meta=False,
        )
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"生成导出文件失败: {exc}") from exc

    history.record_event(
        action="export",
        status="success",
        track_path=payload.path,
        track_title=payload.title or src_path.name,
        track_artist=payload.artist or "",
        detail="导出修改版到本地下载（未改动服务器原文件）",
    )

    encoded_name = quote(src_path.name)
    return FileResponse(
        path=tmp_file,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
            "Cache-Control": "no-store",
        },
        background=BackgroundTask(shutil.rmtree, tmp_dir, True),
    )


# ---------------------------------------------------------------------------
# Online Scraping & Batch Auto-Scrape
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    title: str = ""
    artist: str = ""
    album: str = ""
    sources: list[str] | None = None


@app.post("/api/search", dependencies=[Depends(require_auth)])
async def search_online(payload: SearchRequest) -> dict[str, Any]:
    if not (payload.title.strip() or payload.artist.strip() or payload.album.strip()):
        raise HTTPException(status_code=400, detail="请至少输入歌名、歌手或专辑名")
    return await search_all_sources(
        title=payload.title,
        artist=payload.artist,
        album=payload.album,
        sources=payload.sources,
    )


@app.get("/api/proxy/image", dependencies=[Depends(require_auth)])
async def proxy_image(url: str = Query(...)) -> Response:
    if not is_allowed_cover_url(url):
        raise HTTPException(status_code=400, detail="不支持的图片来源域名")
    try:
        data = await download_cover_bytes(url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取图片失败: {exc}") from exc

    if data[:8].startswith(b"\x89PNG"):
        media_type = "image/png"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media_type = "image/webp"
    else:
        media_type = "image/jpeg"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


class AutoScrapeRequest(BaseModel):
    paths: list[str]
    overwrite_existing: bool = False
    scrape_cover: bool = True
    scrape_lyrics: bool = True
    export_lrc: bool = False
    sources: list[str] | None = None


class BatchCommitItem(BaseModel):
    path: str
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    track: str | None = None
    year: str | None = None
    genre: str | None = None
    lyrics: str | None = None
    cover_url: str | None = None
    source: str = ""
    export_lrc: bool = False


class BatchCommitRequest(BaseModel):
    items: list[BatchCommitItem] = Field(default_factory=list)


@app.post("/api/tracks/batch-preview", dependencies=[Depends(require_auth)])
async def batch_preview_tracks(payload: AutoScrapeRequest) -> dict[str, Any]:
    """Search online metadata/cover/lyrics for tracks WITHOUT writing to disk."""
    results: list[dict[str, Any]] = []
    for rel in payload.paths:
        try:
            p = config.resolve_safe_path(rel, must_exist=True)
            if not config.is_audio_file(p):
                results.append({"path": rel, "ok": False, "message": "非支持的音频格式"})
                continue

            cur = read_audio_metadata(p)
            hint = cur.get("filename_hint") or {}
            q_title = cur.get("title") or hint.get("title") or Path(p.name).stem
            q_artist = cur.get("artist") or hint.get("artist") or ""
            q_album = cur.get("album") or ""

            found = await search_all_sources(
                title=q_title,
                artist=q_artist,
                album=q_album,
                sources=payload.sources,
            )

            combined_cands = (found.get("combined") or [])[:12]
            cover_cands = (found.get("covers") or [])[:16]
            lyric_cands = (found.get("lyrics") or [])[:12]

            best_meta = combined_cands[0] if combined_cands else (found["metadata"][0] if found["metadata"] else None)
            best_lrc = found["lyrics"][0] if found["lyrics"] else None

            if not best_meta and not best_lrc:
                results.append(
                    {
                        "path": rel,
                        "filename": cur["filename"],
                        "ok": False,
                        "message": "未搜索到匹配结果",
                        "current": {
                            "title": cur.get("title", ""),
                            "artist": cur.get("artist", ""),
                            "album": cur.get("album", ""),
                            "album_artist": cur.get("album_artist", ""),
                            "track": cur.get("track", ""),
                            "year": cur.get("year", ""),
                            "genre": cur.get("genre", ""),
                            "has_cover": cur.get("has_cover", False),
                            "has_lyrics": bool(cur.get("lyrics")),
                            "lyrics": cur.get("lyrics", ""),
                            "mtime": cur.get("mtime", 0),
                        },
                        "candidates": {"combined": [], "covers": [], "lyrics": []},
                    }
                )
                continue

            proposed: dict[str, Any] = {}
            changed_fields: list[str] = []
            if best_meta:
                for field in ("title", "artist", "album", "album_artist", "track", "year", "genre"):
                    candidate_val = str(best_meta.get(field) or "").strip()
                    if candidate_val and (payload.overwrite_existing or not cur.get(field)):
                        proposed[field] = candidate_val
                        if candidate_val != str(cur.get(field) or "").strip():
                            changed_fields.append(field)

            preferred_lrc = (best_meta.get("lyrics") if best_meta else "") or (best_lrc["lyrics"] if best_lrc else "")
            if payload.scrape_lyrics and preferred_lrc:
                if payload.overwrite_existing or not cur.get("lyrics"):
                    proposed["lyrics"] = preferred_lrc
                    changed_fields.append("lyrics")

            cover_url = ""
            cover_thumb = ""
            if payload.scrape_cover and (payload.overwrite_existing or not cur.get("has_cover")):
                if best_meta and best_meta.get("cover_url"):
                    cover_url = best_meta["cover_url"]
                    cover_thumb = best_meta.get("cover_thumb") or cover_url
                elif cover_cands:
                    cover_url = cover_cands[0]["url"]
                    cover_thumb = cover_cands[0].get("thumb") or cover_url
                if cover_url:
                    proposed["cover_url"] = cover_url
                    changed_fields.append("cover")

            src_label = (
                best_meta["source"]
                if best_meta
                else (best_lrc["source"] if best_lrc else "")
            )
            results.append(
                {
                    "path": rel,
                    "filename": cur["filename"],
                    "ok": True,
                    "source": src_label,
                    "selected_cand_idx": 0 if combined_cands else -1,
                    "message": (
                        f"匹配成功 ({src_label})"
                        if changed_fields
                        else f"已完整无需补全 ({src_label})"
                    ),
                    "has_changes": bool(changed_fields),
                    "changed_fields": changed_fields,
                    "current": {
                        "title": cur.get("title", ""),
                        "artist": cur.get("artist", ""),
                        "album": cur.get("album", ""),
                        "album_artist": cur.get("album_artist", ""),
                        "track": cur.get("track", ""),
                        "year": cur.get("year", ""),
                        "genre": cur.get("genre", ""),
                        "has_cover": cur.get("has_cover", False),
                        "has_lyrics": bool(cur.get("lyrics")),
                        "lyrics": cur.get("lyrics", ""),
                        "mtime": cur.get("mtime", 0),
                    },
                    "proposed": proposed,
                    "cover_thumb": cover_thumb,
                    "candidates": {
                        "combined": combined_cands,
                        "covers": cover_cands,
                        "lyrics": lyric_cands,
                    },
                }
            )
        except Exception as exc:
            results.append({"path": rel, "ok": False, "message": str(exc)})

    return {"results": results}


@app.post("/api/tracks/batch-commit", dependencies=[Depends(require_auth)])
async def batch_commit_tracks(payload: BatchCommitRequest) -> dict[str, Any]:
    """Write user-reviewed and confirmed batch scrape items to server audio files."""
    results: list[dict[str, Any]] = []
    for item in payload.items:
        try:
            p = config.resolve_safe_path(item.path, must_exist=True)
            if not config.is_audio_file(p):
                results.append({"path": item.path, "ok": False, "message": "非支持的音频格式"})
                continue

            cover_bytes: bytes | None = None
            if item.cover_url:
                try:
                    cover_bytes = await download_cover_bytes(item.cover_url)
                except Exception:
                    cover_bytes = None

            patch = item.model_dump(
                include={
                    "title",
                    "artist",
                    "album",
                    "album_artist",
                    "track",
                    "year",
                    "genre",
                    "lyrics",
                },
                exclude_none=True,
            )
            updated = write_audio_metadata(
                p,
                patch,
                cover_bytes=cover_bytes,
                export_lrc=item.export_lrc,
            )
            msg = f"批量确认保存 ({item.source or '元数据'})"
            history.record_event(
                action="auto_scrape",
                status="success",
                track_path=updated["path"],
                track_title=updated.get("title") or updated["filename"],
                track_artist=updated.get("artist") or "",
                source=item.source or "",
                detail=msg,
            )
            results.append({"path": item.path, "ok": True, "message": msg, "track": updated})
        except Exception as exc:
            history.record_event(
                action="auto_scrape",
                status="failed",
                track_path=item.path,
                track_title=item.title or "",
                track_artist=item.artist or "",
                source=item.source or "",
                detail=str(exc),
            )
            results.append({"path": item.path, "ok": False, "message": str(exc)})

    succeeded = sum(1 for r in results if r["ok"])
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "results": results,
    }


@app.post("/api/tracks/auto-scrape", dependencies=[Depends(require_auth)])
async def auto_scrape_tracks(payload: AutoScrapeRequest) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for rel in payload.paths:
        try:
            p = config.resolve_safe_path(rel, must_exist=True)
            if not config.is_audio_file(p):
                results.append({"path": rel, "ok": False, "message": "非支持的音频格式"})
                continue

            cur = read_audio_metadata(p)
            hint = cur.get("filename_hint") or {}
            q_title = cur.get("title") or hint.get("title") or Path(p.name).stem
            q_artist = cur.get("artist") or hint.get("artist") or ""
            q_album = cur.get("album") or ""

            found = await search_all_sources(
                title=q_title,
                artist=q_artist,
                album=q_album,
                sources=payload.sources,
            )

            best_meta = found["metadata"][0] if found["metadata"] else None
            best_lrc = found["lyrics"][0] if found["lyrics"] else None

            if not best_meta and not best_lrc:
                history.record_event(
                    action="auto_scrape",
                    status="failed",
                    track_path=rel,
                    track_title=q_title,
                    track_artist=q_artist,
                    detail="未搜索到匹配结果",
                )
                results.append({"path": rel, "ok": False, "message": "未搜索到匹配结果"})
                continue

            patch: dict[str, Any] = {}
            if best_meta:
                for field in ("title", "artist", "album", "album_artist", "track", "year", "genre"):
                    candidate_val = str(best_meta.get(field) or "").strip()
                    if candidate_val and (payload.overwrite_existing or not cur.get(field)):
                        patch[field] = candidate_val

            if payload.scrape_lyrics and best_lrc:
                if payload.overwrite_existing or not cur.get("lyrics"):
                    patch["lyrics"] = best_lrc["lyrics"]

            cover_bytes: bytes | None = None
            if payload.scrape_cover and (payload.overwrite_existing or not cur.get("has_cover")):
                for cover in found["covers"][:3]:
                    try:
                        cover_bytes = await download_cover_bytes(cover["url"])
                        break
                    except Exception:
                        continue

            updated = write_audio_metadata(
                p,
                patch,
                cover_bytes=cover_bytes,
                export_lrc=payload.export_lrc,
            )
            src_label = best_meta["source"] if best_meta else (best_lrc["source"] if best_lrc else "")
            msg = f"已更新 ({src_label or '元数据'})"
            history.record_event(
                action="auto_scrape",
                status="success",
                track_path=updated["path"],
                track_title=updated.get("title") or updated["filename"],
                track_artist=updated.get("artist") or "",
                source=src_label,
                detail=msg,
            )
            results.append(
                {
                    "path": rel,
                    "ok": True,
                    "message": msg,
                    "track": updated,
                }
            )
        except Exception as exc:
            history.record_event(
                action="auto_scrape",
                status="failed",
                track_path=rel,
                detail=str(exc),
            )
            results.append({"path": rel, "ok": False, "message": str(exc)})

    succeeded = sum(1 for r in results if r["ok"])
    return {
        "total": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Static Frontend, Standalone Admin Route & Directory Path SPA Fallback
# ---------------------------------------------------------------------------

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def serve_favicon() -> Response:
    svg_file = STATIC_DIR / "voice.svg"
    if svg_file.is_file():
        return FileResponse(svg_file, media_type="image/svg+xml")
    raise HTTPException(status_code=404)


def _serve_html_page(file_path: Path) -> Response:
    if config.DESKTOP_MODE:
        html = file_path.read_text(encoding="utf-8")
        html = html.replace('data-theme="dark"', 'data-theme="light" data-desktop="true"', 1)
        return HTMLResponse(content=html)
    return FileResponse(file_path)


@app.get("/admin", include_in_schema=False)
@app.get("/admin/", include_in_schema=False)
def serve_admin() -> Response:
    admin_file = STATIC_DIR / "admin.html"
    if not admin_file.is_file():
        return JSONResponse({"detail": "Admin assets missing"}, status_code=500)
    return _serve_html_page(admin_file)


@app.get("/", include_in_schema=False)
def serve_index() -> Response:
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        return JSONResponse({"detail": "Frontend assets missing"}, status_code=500)
    return _serve_html_page(index_file)


@app.get("/{full_path:path}", include_in_schema=False)
def serve_directory_spa(full_path: str) -> Response:
    """Serve index.html for browser folder paths like /001 or /001/Album so refresh & Back/Forward work."""
    cleaned = full_path.lstrip("/")
    if cleaned.startswith(("api/", "static/")) or cleaned in ("api", "static"):
        raise HTTPException(status_code=404, detail="Not Found")
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        return JSONResponse({"detail": "Frontend assets missing"}, status_code=500)
    return _serve_html_page(index_file)
