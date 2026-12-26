from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path
from typing import Any

from . import config

PBKDF2_ITERATIONS = 260_000


def _auth_file() -> Path:
    return config.DATA_DIR / "auth.json"


def _hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return dk.hex(), salt.hex()


def _verify_password(password: str, stored_hash: str, salt_hex: str) -> bool:
    calc_hash, _ = _hash_password(password, salt_hex)
    return hmac.compare_digest(calc_hash, stored_hash)


def _read_store() -> dict[str, Any]:
    path = _auth_file()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_store(data: dict[str, Any]) -> None:
    config.ensure_directories()
    path = _auth_file()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_session_secret() -> str:
    if config.SESSION_SECRET:
        return config.SESSION_SECRET
    store = _read_store()
    secret = store.get("session_secret")
    if isinstance(secret, str) and len(secret) >= 32:
        return secret
    secret = secrets.token_hex(32)
    store["session_secret"] = secret
    _write_store(store)
    return secret


def has_env_credentials() -> bool:
    return bool(config.APP_USERNAME and config.APP_PASSWORD)


def has_stored_account() -> bool:
    store = _read_store()
    return bool(store.get("username") and store.get("password_hash") and store.get("salt"))


def needs_setup() -> bool:
    if not config.AUTH_ENABLED:
        return False
    return not has_stored_account() and not has_env_credentials()


def get_active_username() -> str | None:
    store = _read_store()
    if store.get("username"):
        return str(store["username"])
    if has_env_credentials():
        return config.APP_USERNAME
    return None


def setup_admin(username: str, password: str) -> str:
    if not needs_setup():
        raise PermissionError("管理员账号已初始化，禁止重复注册")

    clean_user = username.strip()
    if len(clean_user) < 2 or len(clean_user) > 32:
        raise ValueError("用户名长度需为 2～32 个字符")
    if len(password) < 6:
        raise ValueError("密码长度至少为 6 位")

    pw_hash, salt = _hash_password(password)
    store = _read_store()
    store.update(
        {
            "username": clean_user,
            "password_hash": pw_hash,
            "salt": salt,
            "session_secret": store.get("session_secret") or secrets.token_hex(32),
        }
    )
    _write_store(store)
    return clean_user


def verify_credentials(username: str, password: str) -> tuple[bool, str | None]:
    clean_user = username.strip()
    store = _read_store()
    if store.get("username") and store.get("password_hash") and store.get("salt"):
        ok_u = hmac.compare_digest(clean_user, str(store["username"]))
        ok_p = _verify_password(password, str(store["password_hash"]), str(store["salt"]))
        return (ok_u and ok_p), (str(store["username"]) if (ok_u and ok_p) else None)

    if has_env_credentials():
        ok_u = hmac.compare_digest(clean_user, config.APP_USERNAME)
        ok_p = hmac.compare_digest(password, config.APP_PASSWORD)
        return (ok_u and ok_p), (config.APP_USERNAME if (ok_u and ok_p) else None)

    return False, None


def change_password(current_password: str, new_password: str, new_username: str | None = None) -> str:
    cur_user = get_active_username()
    if not cur_user:
        raise PermissionError("尚未初始化管理员账号")
    ok, _ = verify_credentials(cur_user, current_password)
    if not ok:
        raise PermissionError("当前密码不正确")

    target_user = (new_username or cur_user).strip()
    if len(target_user) < 2 or len(target_user) > 32:
        raise ValueError("用户名长度需为 2～32 个字符")
    if len(new_password) < 6:
        raise ValueError("新密码长度至少为 6 位")

    pw_hash, salt = _hash_password(new_password)
    store = _read_store()
    store.update(
        {
            "username": target_user,
            "password_hash": pw_hash,
            "salt": salt,
            "session_secret": store.get("session_secret") or secrets.token_hex(32),
        }
    )
    _write_store(store)
    return target_user


def get_profile() -> dict[str, Any]:
    store = _read_store()
    profile = store.get("profile") if isinstance(store.get("profile"), dict) else {}
    spotify = store.get("spotify") if isinstance(store.get("spotify"), dict) else {}
    return {
        "username": get_active_username() or "",
        "nickname": str(profile.get("nickname") or ""),
        "email": str(profile.get("email") or ""),
        "bio": str(profile.get("bio") or ""),
        "spotify_client_id": str(spotify.get("client_id") or ""),
        "spotify_configured": bool(
            (spotify.get("client_id") and spotify.get("client_secret"))
            or (
                __import__("os").getenv("SPOTIFY_CLIENT_ID")
                and __import__("os").getenv("SPOTIFY_CLIENT_SECRET")
            )
        ),
    }


def update_profile(
    *,
    nickname: str | None = None,
    email: str | None = None,
    bio: str | None = None,
    spotify_client_id: str | None = None,
    spotify_client_secret: str | None = None,
) -> dict[str, Any]:
    store = _read_store()
    profile = store.get("profile") if isinstance(store.get("profile"), dict) else {}
    if nickname is not None:
        profile["nickname"] = nickname.strip()[:40]
    if email is not None:
        profile["email"] = email.strip()[:120]
    if bio is not None:
        profile["bio"] = bio.strip()[:300]
    store["profile"] = profile

    if spotify_client_id is not None or spotify_client_secret is not None:
        spotify = store.get("spotify") if isinstance(store.get("spotify"), dict) else {}
        if spotify_client_id is not None:
            spotify["client_id"] = spotify_client_id.strip()
        if spotify_client_secret is not None and spotify_client_secret.strip():
            spotify["client_secret"] = spotify_client_secret.strip()
        elif spotify_client_id == "":
            spotify["client_secret"] = ""
        store["spotify"] = spotify

    _write_store(store)
    return get_profile()


def get_spotify_credentials() -> dict[str, str]:
    store = _read_store()
    spotify = store.get("spotify") if isinstance(store.get("spotify"), dict) else {}
    return {
        "client_id": str(spotify.get("client_id") or "").strip(),
        "client_secret": str(spotify.get("client_secret") or "").strip(),
    }
