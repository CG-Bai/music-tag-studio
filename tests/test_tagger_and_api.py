from __future__ import annotations

import base64
import io
import os
import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image


def _make_wav(path: Path) -> None:
    """Create a valid 0.1s mono PCM WAV file."""
    sample_rate = 8000
    num_samples = 800
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_samples)


def _make_minimal_mp3(path: Path) -> None:
    """Create a minimal valid MPEG1 Layer3 128kbps 44.1kHz silent frame MP3."""
    # Frame header: 0xFF 0xFB 0x90 0x00 -> MPEG1, Layer III, 128kbps, 44100Hz, stereo, 417 bytes
    frame = b"\xff\xfb\x90\x00" + (b"\x00" * 413)
    path.write_bytes(frame * 4)


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(50, 120, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def run_tests(tmp_root: Path) -> None:
    music_dir = tmp_root / "music"
    data_dir = tmp_root / "data"
    temp_dir = tmp_root / "temp"
    music_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    os.environ["MUSIC_DIR"] = str(music_dir)
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["TEMP_UPLOAD_DIR"] = str(temp_dir)
    os.environ["AUTH_ENABLED"] = "true"
    os.environ.pop("APP_USERNAME", None)
    os.environ.pop("APP_PASSWORD", None)
    os.environ.pop("SESSION_SECRET", None)

    from app import main  # noqa: WPS433

    # Create test files in root & subfolder
    album_dir = music_dir / "Jay Chou"
    album_dir.mkdir(exist_ok=True)
    mp3_path = album_dir / "周杰伦 - 晴天.mp3"
    wav_path = music_dir / "01 - Sample Track.wav"
    _make_minimal_mp3(mp3_path)
    _make_wav(wav_path)

    client = TestClient(main.app)

    # 1. Health check works without auth and reports needs_setup=True
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["needs_setup"] is True, r.text

    # 2. Protected route blocks unauthenticated requests
    r = client.get("/api/fs/list")
    assert r.status_code == 401, r.text

    # 3. First-time browser setup registration works & locks out duplicate setup
    r = client.get("/api/auth/status")
    assert r.status_code == 200 and r.json()["needs_setup"] is True

    r = client.post("/api/auth/setup", json={"username": "myadmin", "password": "mypassword123"})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    assert (data_dir / "auth.json").is_file()

    # Second setup attempt must be rejected with 403
    r = client.post("/api/auth/setup", json={"username": "hacker", "password": "password999"})
    assert r.status_code == 403, r.text

    # Logout & login with registered credentials
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"username": "myadmin", "password": "wrong"})
    assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "myadmin", "password": "mypassword123"})
    assert r.status_code == 200 and r.json()["ok"] is True

    # Change password works
    r = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "mypassword123",
            "new_password": "newpassword456",
            "new_username": "myadmin",
        },
    )
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"username": "myadmin", "password": "newpassword456"})
    assert r.status_code == 200 and r.json()["ok"] is True

    # 4. Path traversal is blocked
    r = client.get("/api/fs/list", params={"path": "../../Windows"})
    assert r.status_code == 403, f"Expected 403, got {r.status_code}"

    # 5. Directory listing returns both folders and individual files
    r = client.get("/api/fs/list")
    assert r.status_code == 200
    body = r.json()
    assert any(f["name"] == "Jay Chou" for f in body["folders"])
    assert any(f["name"] == "01 - Sample Track.wav" for f in body["files"])

    # 6. Single-file load (without loading whole folder)
    r = client.post("/api/tracks/load", json={"paths": ["Jay Chou/周杰伦 - 晴天.mp3"]})
    assert r.status_code == 200
    tracks = r.json()["tracks"]
    assert len(tracks) == 1
    assert tracks[0]["filename_hint"]["artist"] == "周杰伦"
    assert tracks[0]["filename_hint"]["title"] == "晴天"
    assert tracks[0]["has_cover"] is False

    # 7. Save metadata, embedded cover (base64), embedded lyrics, and export .lrc
    png_b64 = "data:image/png;base64," + base64.b64encode(_make_png_bytes()).decode("ascii")
    lrc_text = "[00:00.00]故事的小黄花\n[00:05.00]从出生那年就飘着"
    r = client.post(
        "/api/tracks/save",
        json={
            "path": "Jay Chou/周杰伦 - 晴天.mp3",
            "title": "晴天",
            "artist": "周杰伦",
            "album": "叶惠美",
            "album_artist": "周杰伦",
            "track": "3/11",
            "year": "2003",
            "genre": "Pop",
            "lyrics": lrc_text,
            "cover_base64": png_b64,
            "export_lrc": True,
        },
    )
    assert r.status_code == 200, r.text
    saved = r.json()["track"]
    assert saved["title"] == "晴天"
    assert saved["artist"] == "周杰伦"
    assert saved["album"] == "叶惠美"
    assert saved["year"] == "2003"
    assert saved["has_cover"] is True
    assert saved["has_lrc_file"] is True
    assert "[00:00.00]故事的小黄花" in saved["lyrics"]

    # Verify external .lrc written
    lrc_file = mp3_path.with_suffix(".lrc")
    assert lrc_file.is_file()
    assert "故事的小黄花" in lrc_file.read_text(encoding="utf-8")

    # Verify cover endpoint returns embedded image
    r = client.get("/api/tracks/cover", params={"path": "Jay Chou/周杰伦 - 晴天.mp3"})
    assert r.status_code == 200 and len(r.content) > 100

    # Verify WAV tagging works too
    r = client.post(
        "/api/tracks/save",
        json={
            "path": "01 - Sample Track.wav",
            "title": "Sample Track",
            "artist": "Demo Artist",
            "cover_base64": png_b64,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["track"]["title"] == "Sample Track"
    assert r.json()["track"]["has_cover"] is True

    # 8. Upload single local audio file -> goes to ephemeral __temp__/ (NO _uploads in music_dir!)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(struct.pack("<h", 0) * 400)
    r = client.post(
        "/api/fs/upload",
        files={"files": ("Uploader - Single Song.wav", buf.getvalue(), "audio/wav")},
    )
    assert r.status_code == 200, r.text
    uploaded = r.json()["tracks"]
    assert len(uploaded) == 1
    assert uploaded[0]["path"].startswith("__temp__/")
    assert not (music_dir / "_uploads").exists(), "_uploads must not be created in music_dir!"

    # Temp list & export work seamlessly
    r = client.get("/api/temp/list")
    assert r.status_code == 200 and r.json()["total"] == 1
    r = client.post(
        "/api/tracks/export",
        json={"path": uploaded[0]["path"], "title": "Temp Exported", "artist": "WinUser"},
    )
    assert r.status_code == 200 and len(r.content) > 500
    r = client.delete("/api/temp/clear")
    assert r.status_code == 200 and r.json()["removed"] >= 1

    # 9. Recursive folder scan finds the 2 server files (music_dir stayed clean!)
    r = client.get("/api/fs/scan-folder", params={"path": "", "recursive": "true"})
    assert r.status_code == 200
    assert r.json()["total"] == 2

    # 9b. Directory list with_meta=true returns folder counts and track cover/meta info
    r = client.get("/api/fs/list", params={"path": "Jay Chou", "with_meta": "true"})
    assert r.status_code == 200
    files_meta = r.json()["files"]
    assert len(files_meta) == 1 and files_meta[0]["has_cover"] is True and files_meta[0]["title"] == "晴天"

    # 9c. Admin profile update & operation history DB recorded saves & uploads
    r = client.put(
        "/api/admin/profile",
        json={"nickname": "音乐管家", "email": "me@example.com", "bio": "我的私人音乐库"},
    )
    assert r.status_code == 200 and r.json()["nickname"] == "音乐管家"

    r = client.get("/api/admin/history")
    assert r.status_code == 200
    hist = r.json()
    assert hist["stats"]["saved"] >= 2
    assert hist["stats"]["uploaded"] >= 1
    assert len(hist["items"]) >= 3

    # 9d. Export modified track downloads modified copy WITHOUT changing server file
    r = client.post(
        "/api/tracks/export",
        json={
            "path": "Jay Chou/周杰伦 - 晴天.mp3",
            "title": "晴天 (仅本地下载测试版)",
            "artist": "周杰伦",
        },
    )
    assert r.status_code == 200 and len(r.content) > 1000, r.status_code
    # Confirm server original title is STILL "晴天" (untouched!)
    r_check = client.get("/api/tracks/meta", params={"path": "Jay Chou/周杰伦 - 晴天.mp3"})
    assert r_check.status_code == 200 and r_check.json()["title"] == "晴天"

    # 9e. Batch commit writes ONLY confirmed items and logs history
    r = client.post(
        "/api/tracks/batch-commit",
        json={
            "items": [
                {
                    "path": "01 - Sample Track.wav",
                    "title": "Batch Confirmed Title",
                    "artist": "Batch Artist",
                    "album": "Batch Album",
                    "year": "2025",
                    "source": "酷狗音乐",
                    "export_lrc": False,
                }
            ]
        },
    )
    assert r.status_code == 200 and r.json()["succeeded"] == 1, r.text
    assert r.json()["results"][0]["track"]["title"] == "Batch Confirmed Title"

    # 9f. Semver comparison & update-check response schema
    assert main._is_newer_version("1.2.0", "1.1.0") is True
    assert main._is_newer_version("v2.0.0", "1.9.9") is True
    assert main._is_newer_version("1.1.0", "1.1.0") is False
    assert main._is_newer_version("1.0.9", "1.1.0") is False

    # 10. Static index, standalone /admin, folder deep-link /001, and voice.svg favicon served
    r = client.get("/")
    assert r.status_code == 200 and "MusicTag Studio" in r.text
    r = client.get("/001")
    assert r.status_code == 200 and "MusicTag Studio" in r.text
    r = client.get("/admin")
    assert r.status_code == 200 and "admin.js" in r.text
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and "<svg" in r.text

    print("ALL TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        run_tests(Path(td))
