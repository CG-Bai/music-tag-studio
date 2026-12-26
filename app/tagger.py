from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any

from mutagen import File as MutagenFile
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, USLT
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE
from PIL import Image

from .config import to_rel_path


def _first_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        if not value:
            return ""
        item = value[0]
        if isinstance(item, tuple):
            return str(item[0]) if item and item[0] else ""
        return str(item).strip()
    return str(value).strip()


def _parse_track_int(track_str: str) -> int | None:
    match = re.match(r"^\s*(\d+)", str(track_str or ""))
    if not match:
        return None
    val = int(match.group(1))
    return val if val > 0 else None


def _normalize_image(image_bytes: bytes, max_size: int = 1200) -> tuple[bytes, str, int, int]:
    """Validate and optionally resize cover art bytes; return (bytes, mime, width, height)."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        fmt = (img.format or "JPEG").upper()
        width, height = img.size
        if max(width, height) > max_size:
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            width, height = img.size

        output = io.BytesIO()
        if fmt == "PNG" and img.mode in ("RGBA", "LA", "P"):
            img.save(output, format="PNG", optimize=True)
            return output.getvalue(), "image/png", width, height

        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(output, format="JPEG", quality=90, optimize=True)
        return output.getvalue(), "image/jpeg", width, height


def parse_filename_hint(filename: str) -> dict[str, str]:
    """Best-effort guess of artist & title from filename such as 'Artist - Title.flac'."""
    stem = Path(filename).stem
    # Strip leading track number like '01. ' or '01 - '
    stem_clean = re.sub(r"^\d{1,3}[\s._-]+", "", stem).strip()
    for sep in (" - ", " – ", " — ", "-"):
        if sep in stem_clean:
            parts = [p.strip() for p in stem_clean.split(sep, 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                return {"artist": parts[0], "title": parts[1]}
    return {"artist": "", "title": stem_clean or stem}


def _extract_id3_fields(tags: ID3 | None) -> tuple[dict[str, str], bytes | None, str]:
    meta = {
        "title": "",
        "artist": "",
        "album": "",
        "album_artist": "",
        "track": "",
        "year": "",
        "genre": "",
        "lyrics": "",
    }
    cover_bytes: bytes | None = None
    cover_mime = ""
    if not tags:
        return meta, cover_bytes, cover_mime

    def get_text(frame_id: str) -> str:
        frame = tags.get(frame_id)
        if not frame or not getattr(frame, "text", None):
            return ""
        return str(frame.text[0]).strip()

    meta["title"] = get_text("TIT2")
    meta["artist"] = get_text("TPE1")
    meta["album"] = get_text("TALB")
    meta["album_artist"] = get_text("TPE2")
    meta["track"] = get_text("TRCK")
    meta["year"] = get_text("TDRC") or get_text("TYER")
    meta["genre"] = get_text("TCON")

    uslt_frames = tags.getall("USLT")
    if uslt_frames:
        meta["lyrics"] = str(uslt_frames[0].text or "").strip()

    apic_frames = tags.getall("APIC")
    if apic_frames:
        cover_bytes = bytes(apic_frames[0].data)
        cover_mime = apic_frames[0].mime or "image/jpeg"

    return meta, cover_bytes, cover_mime


def read_audio_cover(path: Path) -> tuple[bytes | None, str]:
    """Read raw embedded cover art bytes and MIME type from an audio file."""
    ext = path.suffix.lower()
    if ext == ".flac":
        audio = FLAC(path)
        if audio.pictures:
            pic = audio.pictures[0]
            return bytes(pic.data), pic.mime or "image/jpeg"
        return None, ""

    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            return None, ""
        apics = tags.getall("APIC")
        if apics:
            return bytes(apics[0].data), apics[0].mime or "image/jpeg"
        return None, ""

    if ext == ".wav":
        audio = WAVE(path)
        if audio.tags:
            apics = audio.tags.getall("APIC")
            if apics:
                return bytes(apics[0].data), apics[0].mime or "image/jpeg"
        return None, ""

    if ext in (".m4a", ".mp4"):
        audio = MP4(path)
        covr = audio.tags.get("covr") if audio.tags else None
        if covr:
            first = covr[0]
            mime = (
                "image/png"
                if getattr(first, "imageformat", None) == MP4Cover.FORMAT_PNG
                else "image/jpeg"
            )
            return bytes(first), mime
        return None, ""

    if ext in (".ogg", ".opus"):
        audio = OggOpus(path) if ext == ".opus" else OggVorbis(path)
        pics = audio.get("metadata_block_picture") if audio else None
        if pics:
            try:
                pic = Picture(base64.b64decode(pics[0]))
                return bytes(pic.data), pic.mime or "image/jpeg"
            except Exception:
                return None, ""
        return None, ""

    return None, ""


def read_audio_metadata(path: Path) -> dict[str, Any]:
    """Read structured metadata, technical info, and cover/lrc status from an audio file."""
    ext = path.suffix.lower()
    stat = path.stat()
    meta: dict[str, str] = {
        "title": "",
        "artist": "",
        "album": "",
        "album_artist": "",
        "track": "",
        "year": "",
        "genre": "",
        "lyrics": "",
    }
    duration = 0.0
    bitrate = 0
    sample_rate = 0
    has_cover = False

    if ext == ".flac":
        audio = FLAC(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
        sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
        meta["title"] = _first_str(audio.get("title"))
        meta["artist"] = _first_str(audio.get("artist"))
        meta["album"] = _first_str(audio.get("album"))
        meta["album_artist"] = _first_str(audio.get("albumartist") or audio.get("album_artist"))
        meta["track"] = _first_str(audio.get("tracknumber"))
        meta["year"] = _first_str(audio.get("date") or audio.get("year"))
        meta["genre"] = _first_str(audio.get("genre"))
        meta["lyrics"] = _first_str(audio.get("lyrics") or audio.get("unsyncedlyrics"))
        has_cover = bool(audio.pictures)

    elif ext == ".mp3":
        audio = MP3(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
        sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = None
        parsed, cover_bytes, _ = _extract_id3_fields(tags)
        meta.update(parsed)
        has_cover = cover_bytes is not None

    elif ext == ".wav":
        audio = WAVE(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
        sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
        parsed, cover_bytes, _ = _extract_id3_fields(audio.tags)
        meta.update(parsed)
        has_cover = cover_bytes is not None

    elif ext in (".m4a", ".mp4"):
        audio = MP4(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
        sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
        tags = audio.tags or {}
        meta["title"] = _first_str(tags.get("\xa9nam"))
        meta["artist"] = _first_str(tags.get("\xa9ART"))
        meta["album"] = _first_str(tags.get("\xa9alb"))
        meta["album_artist"] = _first_str(tags.get("aART"))
        trkn = tags.get("trkn")
        if trkn and isinstance(trkn[0], tuple):
            num, total = trkn[0]
            meta["track"] = f"{num}/{total}" if total else (str(num) if num else "")
        meta["year"] = _first_str(tags.get("\xa9day"))
        meta["genre"] = _first_str(tags.get("\xa9gen"))
        meta["lyrics"] = _first_str(tags.get("\xa9lyr"))
        has_cover = bool(tags.get("covr"))

    elif ext in (".ogg", ".opus"):
        audio = OggOpus(path) if ext == ".opus" else OggVorbis(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        bitrate = int(getattr(audio.info, "bitrate", 0) or 0)
        sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
        meta["title"] = _first_str(audio.get("title"))
        meta["artist"] = _first_str(audio.get("artist"))
        meta["album"] = _first_str(audio.get("album"))
        meta["album_artist"] = _first_str(audio.get("albumartist"))
        meta["track"] = _first_str(audio.get("tracknumber"))
        meta["year"] = _first_str(audio.get("date") or audio.get("year"))
        meta["genre"] = _first_str(audio.get("genre"))
        meta["lyrics"] = _first_str(audio.get("lyrics") or audio.get("unsyncedlyrics"))
        has_cover = bool(audio.get("metadata_block_picture"))

    else:
        generic = MutagenFile(path, easy=True)
        if generic:
            duration = float(getattr(generic.info, "length", 0.0) or 0.0)
            meta["title"] = _first_str(generic.get("title"))
            meta["artist"] = _first_str(generic.get("artist"))
            meta["album"] = _first_str(generic.get("album"))

    lrc_path = path.with_suffix(".lrc")
    has_lrc_file = lrc_path.is_file()
    if not meta["lyrics"] and has_lrc_file:
        try:
            meta["lyrics"] = lrc_path.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            pass

    return {
        "path": to_rel_path(path),
        "filename": path.name,
        "format": ext.lstrip(".").upper(),
        "size": stat.st_size,
        "mtime": int(stat.st_mtime),
        "duration": round(duration, 2),
        "bitrate": bitrate,
        "sample_rate": sample_rate,
        "has_cover": has_cover,
        "has_lrc_file": has_lrc_file,
        "filename_hint": parse_filename_hint(path.name),
        **meta,
    }


def _write_id3_tags(
    tags: ID3,
    data: dict[str, Any],
    cover_bytes: bytes | None,
    clear_cover: bool,
) -> None:
    def set_text(frame_id: str, frame_cls: Any, value: str | None) -> None:
        if value is None:
            return
        tags.delall(frame_id)
        cleaned = value.strip()
        if cleaned:
            tags.add(frame_cls(encoding=3, text=cleaned))

    set_text("TIT2", TIT2, data.get("title"))
    set_text("TPE1", TPE1, data.get("artist"))
    set_text("TALB", TALB, data.get("album"))
    set_text("TPE2", TPE2, data.get("album_artist"))
    set_text("TRCK", TRCK, data.get("track"))
    if data.get("year") is not None:
        tags.delall("TYER")
        set_text("TDRC", TDRC, data.get("year"))
    set_text("TCON", TCON, data.get("genre"))

    if data.get("lyrics") is not None:
        tags.delall("USLT")
        lyrics_text = str(data.get("lyrics") or "").strip()
        if lyrics_text:
            tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics_text))

    if clear_cover:
        tags.delall("APIC")
    elif cover_bytes:
        norm_bytes, mime, _, _ = _normalize_image(cover_bytes)
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=norm_bytes))


def write_audio_metadata(
    path: Path,
    data: dict[str, Any],
    *,
    cover_bytes: bytes | None = None,
    clear_cover: bool = False,
    export_lrc: bool = False,
    return_meta: bool = True,
) -> dict[str, Any] | None:
    """Write metadata, embedded cover, and embedded/external lyrics back to an audio file."""
    ext = path.suffix.lower()

    if ext == ".flac":
        audio = FLAC(path)
        field_map = {
            "title": "title",
            "artist": "artist",
            "album": "album",
            "album_artist": "albumartist",
            "track": "tracknumber",
            "year": "date",
            "genre": "genre",
            "lyrics": "lyrics",
        }
        for key, tag_name in field_map.items():
            if data.get(key) is not None:
                val = str(data[key]).strip()
                if val:
                    audio[tag_name] = [val]
                elif tag_name in audio:
                    del audio[tag_name]

        if clear_cover:
            audio.clear_pictures()
        elif cover_bytes:
            norm_bytes, mime, width, height = _normalize_image(cover_bytes)
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.width = width
            pic.height = height
            pic.depth = 24
            pic.data = norm_bytes
            audio.clear_pictures()
            audio.add_picture(pic)
        audio.save()

    elif ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        _write_id3_tags(tags, data, cover_bytes, clear_cover)
        tags.save(path, v2_version=3)

    elif ext == ".wav":
        audio = WAVE(path)
        if audio.tags is None:
            audio.add_tags()
        _write_id3_tags(audio.tags, data, cover_bytes, clear_cover)
        audio.save()

    elif ext in (".m4a", ".mp4"):
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        mp4_map = {
            "title": "\xa9nam",
            "artist": "\xa9ART",
            "album": "\xa9alb",
            "album_artist": "aART",
            "year": "\xa9day",
            "genre": "\xa9gen",
            "lyrics": "\xa9lyr",
        }
        for key, atom in mp4_map.items():
            if data.get(key) is not None:
                val = str(data[key]).strip()
                if val:
                    audio.tags[atom] = [val]
                elif atom in audio.tags:
                    del audio.tags[atom]

        if data.get("track") is not None:
            track_str = str(data["track"]).strip()
            if not track_str:
                audio.tags.pop("trkn", None)
            else:
                parts = track_str.split("/")
                num = _parse_track_int(parts[0]) or 0
                total = _parse_track_int(parts[1]) if len(parts) > 1 else 0
                if num > 0:
                    audio.tags["trkn"] = [(num, total or 0)]

        if clear_cover:
            audio.tags.pop("covr", None)
        elif cover_bytes:
            norm_bytes, mime, _, _ = _normalize_image(cover_bytes)
            img_fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio.tags["covr"] = [MP4Cover(norm_bytes, imageformat=img_fmt)]
        audio.save()

    elif ext in (".ogg", ".opus"):
        audio = OggOpus(path) if ext == ".opus" else OggVorbis(path)
        field_map = {
            "title": "title",
            "artist": "artist",
            "album": "album",
            "album_artist": "albumartist",
            "track": "tracknumber",
            "year": "date",
            "genre": "genre",
            "lyrics": "lyrics",
        }
        for key, tag_name in field_map.items():
            if data.get(key) is not None:
                val = str(data[key]).strip()
                if val:
                    audio[tag_name] = [val]
                elif tag_name in audio:
                    del audio[tag_name]

        if clear_cover:
            audio.pop("metadata_block_picture", None)
        elif cover_bytes:
            norm_bytes, mime, width, height = _normalize_image(cover_bytes)
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.width = width
            pic.height = height
            pic.depth = 24
            pic.data = norm_bytes
            encoded = base64.b64encode(pic.write()).decode("ascii")
            audio["metadata_block_picture"] = [encoded]
        audio.save()

    else:
        raise ValueError(f"暂不支持写入该音频格式: {ext}")

    if export_lrc and data.get("lyrics") is not None:
        lyrics_text = str(data.get("lyrics") or "").strip()
        if lyrics_text:
            path.with_suffix(".lrc").write_text(lyrics_text + "\n", encoding="utf-8")

    return read_audio_metadata(path) if return_meta else None
