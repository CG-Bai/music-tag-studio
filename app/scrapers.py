from __future__ import annotations

import asyncio
import base64
import html
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from . import auth
from .config import REQUEST_TIMEOUT

USER_AGENT = "MusicTagStudio/1.1 (+https://localhost; personal-music-tagger)"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

ALL_SOURCE_KEYS: tuple[str, ...] = (
    "kugou",
    "qq",
    "netease",
    "kuwo",
    "migu",
    "itunes",
    "deezer",
    "lrclib",
    "musicbrainz",
    "spotify",
)

DEFAULT_SOURCES: tuple[str, ...] = (
    "kugou",
    "qq",
    "netease",
    "kuwo",
    "migu",
    "itunes",
    "deezer",
    "lrclib",
)

ALLOWED_COVER_HOST_SUFFIXES = (
    "imge.kugou.com",
    "imgessl.kugou.com",
    "singerimg.kugou.com",
    "y.gtimg.cn",
    "kuwo.cn",
    "migu.cn",
    "mzstatic.com",
    "itunes.apple.com",
    "music.126.net",
    "dzcdn.net",
    "scdn.co",
    "coverartarchive.org",
    "archive.org",
    "musicbrainz.org",
)

_spotify_token_cache: dict[str, Any] = {"token": "", "expires_at": 0.0}


def _clean_year(date_str: str | None) -> str:
    if not date_str:
        return ""
    match = re.search(r"(\d{4})", str(date_str))
    return match.group(1) if match else ""


def _year_from_timestamp(ts: int | float | None) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        sec = ts / 1000.0 if ts > 1e11 else float(ts)
        return str(datetime.fromtimestamp(sec, tz=timezone.utc).year)
    except Exception:
        return ""


def _build_query(title: str, artist: str = "", album: str = "") -> str:
    parts = [p.strip() for p in (artist, title, album) if p and p.strip()]
    return " ".join(parts)


def _score_match(
    cand_title: str,
    cand_artist: str,
    query_title: str,
    query_artist: str,
) -> float:
    score = 0.0
    qt = query_title.strip().lower()
    qa = query_artist.strip().lower()
    ct = (cand_title or "").strip().lower()
    ca = (cand_artist or "").strip().lower()

    if qt and ct:
        if qt == ct:
            score += 50
        elif qt in ct or ct in qt:
            score += 30
    if qa and ca:
        if qa == ca:
            score += 40
        elif qa in ca or ca in qa:
            score += 24
    return score


def _format_lrc_timestamp(sec_val: float) -> str:
    if sec_val < 0:
        sec_val = 0.0
    mins = int(sec_val // 60)
    secs = sec_val - mins * 60
    return f"[{mins:02d}:{secs:05.2f}]"


# ---------------------------------------------------------------------------
# 1. KuGou (酷狗音乐)
# ---------------------------------------------------------------------------


async def _fetch_kugou_album_year(client: httpx.AsyncClient, album_id: str) -> str:
    if not album_id or str(album_id) == "0":
        return ""
    try:
        resp = await client.get(
            "http://mobilecdn.kugou.com/api/v3/album/info",
            params={"albumid": album_id, "plat": 0},
        )
        resp.raise_for_status()
        data = resp.json().get("data") or {}
        return _clean_year(data.get("publishtime"))
    except Exception:
        return ""


async def search_kugou_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "http://mobilecdn.kugou.com/api/v3/search/song",
            params={"format": "json", "keyword": term, "page": 1, "pagesize": limit},
            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36"},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    infos = (payload.get("data") or {}).get("info") or []
    results: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()

    for item in infos:
        file_hash = str(item.get("hash") or "").strip()
        if not file_hash or file_hash in seen_hashes:
            continue
        seen_hashes.add(file_hash)

        song_name = (item.get("songname") or item.get("songname_original") or "").strip()
        singer_name = (item.get("singername") or "").strip()
        album_name = (item.get("album_name") or "").strip()
        album_id = str(item.get("album_id") or "")
        duration = int(item.get("duration") or 0)

        trans = item.get("trans_param") or {}
        raw_cover = str(trans.get("union_cover") or "").strip()
        cover_url = raw_cover.replace("/{size}", "").replace("{size}", "400") if raw_cover else ""
        cover_thumb = raw_cover.replace("{size}", "240") if raw_cover else ""

        results.append(
            {
                "id": f"kugou-{file_hash}",
                "kugou_hash": file_hash,
                "kugou_album_id": album_id,
                "source": "酷狗音乐",
                "title": song_name,
                "artist": singer_name,
                "album": album_name,
                "album_artist": singer_name.split("、")[0].strip() if singer_name else "",
                "track": "",
                "year": "",
                "genre": "",
                "duration": float(duration),
                "cover_url": cover_url,
                "cover_thumb": cover_thumb or cover_url,
                "score": _score_match(song_name, singer_name, title, artist) + 12,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    top_results = results[:limit]

    year_targets = top_results[:4]
    if year_targets:
        years = await asyncio.gather(
            *(_fetch_kugou_album_year(client, r["kugou_album_id"]) for r in year_targets),
            return_exceptions=True,
        )
        for rec, yr in zip(year_targets, years):
            if isinstance(yr, str) and yr:
                rec["year"] = yr

    return top_results


async def _fetch_kugou_lyric_for_song(
    client: httpx.AsyncClient,
    song_meta: dict[str, Any],
) -> dict[str, Any] | None:
    file_hash = song_meta.get("kugou_hash")
    if not file_hash:
        return None
    title = song_meta.get("title") or ""
    artist = song_meta.get("artist") or ""
    duration_ms = int(float(song_meta.get("duration") or 0) * 1000)
    keyword = f"{artist} - {title}".strip(" -")

    try:
        search_resp = await client.get(
            "https://lyrics.kugou.com/search",
            params={
                "ver": 1,
                "man": "yes",
                "client": "pc",
                "keyword": keyword,
                "hash": file_hash,
                "duration": duration_ms if duration_ms > 0 else "",
            },
        )
        search_resp.raise_for_status()
        candidates = search_resp.json().get("candidates") or []
        if not candidates:
            return None

        cand = candidates[0]
        dl_resp = await client.get(
            "https://lyrics.kugou.com/download",
            params={
                "ver": 1,
                "client": "pc",
                "id": cand["id"],
                "accesskey": cand["accesskey"],
                "fmt": "lrc",
                "charset": "utf8",
            },
        )
        dl_resp.raise_for_status()
        encoded = dl_resp.json().get("content") or ""
        if not encoded:
            return None
        lrc = base64.b64decode(encoded).decode("utf-8", errors="ignore")
        lrc = lrc.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not lrc:
            return None
    except Exception:
        return None

    synced = bool(re.search(r"\[\d{2}:\d{2}", lrc))
    return {
        "id": f"kugou-lrc-{file_hash}",
        "source": "酷狗音乐",
        "title": title,
        "artist": artist,
        "album": song_meta.get("album") or "",
        "duration": song_meta.get("duration") or 0,
        "synced": synced,
        "lyrics": lrc,
        "score": float(song_meta.get("score") or 0) + (20 if synced else 2),
    }


# ---------------------------------------------------------------------------
# 2. QQ Music (QQ音乐)
# ---------------------------------------------------------------------------


async def search_qq_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "https://c.y.qq.com/soso/fcgi-bin/client_search_cp",
            params={"w": term, "p": 1, "n": limit, "format": "json"},
            headers={"Referer": "https://y.qq.com/", "User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    songs = ((payload.get("data") or {}).get("song") or {}).get("list") or []
    results: list[dict[str, Any]] = []
    for item in songs:
        songmid = str(item.get("songmid") or "").strip()
        if not songmid:
            continue
        song_name = html.unescape(str(item.get("songname") or "")).strip()
        singers = [
            html.unescape(str(s.get("name") or "")).strip()
            for s in (item.get("singer") or [])
            if s.get("name")
        ]
        artist_str = " / ".join(singers)
        album_name = html.unescape(str(item.get("albumname") or "")).strip()
        albummid = str(item.get("albummid") or "").strip()
        cover_url = (
            f"https://y.gtimg.cn/music/photo_new/T002R800x800M000{albummid}.jpg"
            if albummid
            else ""
        )
        cover_thumb = (
            f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{albummid}.jpg"
            if albummid
            else ""
        )
        year_str = _year_from_timestamp(item.get("pubtime"))
        track_no = item.get("belongCD") or ""
        results.append(
            {
                "id": f"qq-{songmid}",
                "qq_songmid": songmid,
                "source": "QQ音乐",
                "title": song_name,
                "artist": artist_str,
                "album": album_name,
                "album_artist": singers[0] if singers else "",
                "track": str(track_no) if track_no else "",
                "year": year_str,
                "genre": "",
                "duration": float(item.get("interval") or 0),
                "cover_url": cover_url,
                "cover_thumb": cover_thumb or cover_url,
                "score": _score_match(song_name, artist_str, title, artist) + 11,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


async def _fetch_qq_lyric_for_song(
    client: httpx.AsyncClient,
    song_meta: dict[str, Any],
) -> dict[str, Any] | None:
    songmid = song_meta.get("qq_songmid")
    if not songmid:
        return None
    try:
        resp = await client.get(
            "https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg",
            params={"songmid": songmid, "format": "json", "nobase64": 1},
            headers={"Referer": "https://y.qq.com/", "User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return None

    lrc = html.unescape(str(payload.get("lyric") or "")).replace("\r\n", "\n").strip()
    if not lrc or "此歌曲为没有填词的纯音乐" in lrc:
        return None

    synced = bool(re.search(r"\[\d{2}:\d{2}", lrc))
    return {
        "id": f"qq-lrc-{songmid}",
        "source": "QQ音乐",
        "title": song_meta.get("title") or "",
        "artist": song_meta.get("artist") or "",
        "album": song_meta.get("album") or "",
        "duration": song_meta.get("duration") or 0,
        "synced": synced,
        "lyrics": lrc,
        "score": float(song_meta.get("score") or 0) + (19 if synced else 2),
    }


# ---------------------------------------------------------------------------
# 3. NetEase Cloud Music (网易云音乐)
# ---------------------------------------------------------------------------


async def search_netease_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "https://music.163.com/api/cloudsearch/pc",
            params={"s": term, "type": 1, "limit": limit, "offset": 0},
            headers={"Referer": "https://music.163.com/", "User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    songs = (payload.get("result") or {}).get("songs") or []
    results: list[dict[str, Any]] = []
    for song in songs:
        song_id = song.get("id")
        if not song_id:
            continue
        artists = [a.get("name", "") for a in (song.get("ar") or []) if a.get("name")]
        artist_str = " / ".join(artists)
        album_obj = song.get("al") or {}
        pic_url = album_obj.get("picUrl") or ""
        if pic_url.startswith("http://"):
            pic_url = "https://" + pic_url[len("http://") :]
        duration_ms = song.get("dt") or 0
        publish_ms = song.get("publishTime") or album_obj.get("publishTime") or 0
        year_str = _year_from_timestamp(publish_ms)
        track_no = song.get("no")

        results.append(
            {
                "id": f"netease-{song_id}",
                "netease_id": song_id,
                "source": "网易云音乐",
                "title": song.get("name") or "",
                "artist": artist_str,
                "album": album_obj.get("name") or "",
                "album_artist": artists[0] if artists else "",
                "track": str(track_no) if track_no else "",
                "year": year_str,
                "genre": "",
                "duration": round(duration_ms / 1000.0, 2) if duration_ms else 0,
                "cover_url": pic_url,
                "cover_thumb": f"{pic_url}?param=240y240" if pic_url else "",
                "score": _score_match(song.get("name") or "", artist_str, title, artist) + 10,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


async def _fetch_netease_lyric_by_id(
    client: httpx.AsyncClient,
    song_meta: dict[str, Any],
) -> dict[str, Any] | None:
    song_id = song_meta.get("netease_id")
    if not song_id:
        return None
    try:
        resp = await client.get(
            "https://music.163.com/api/song/lyric",
            params={"id": song_id, "lv": 1, "tv": -1},
            headers={"Referer": "https://music.163.com/", "User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return None

    lrc = ((payload.get("lrc") or {}).get("lyric") or "").replace("\r\n", "\n").strip()
    if not lrc:
        return None
    synced = bool(re.search(r"\[\d{2}:\d{2}", lrc))
    return {
        "id": f"netease-lrc-{song_id}",
        "source": "网易云音乐",
        "title": song_meta.get("title") or "",
        "artist": song_meta.get("artist") or "",
        "album": song_meta.get("album") or "",
        "duration": song_meta.get("duration") or 0,
        "synced": synced,
        "lyrics": lrc,
        "score": float(song_meta.get("score") or 0) + (18 if synced else 2),
    }


# ---------------------------------------------------------------------------
# 4. KuWo Music (酷我音乐)
# ---------------------------------------------------------------------------


def _unescape_text(val: Any) -> str:
    text = str(val or "")
    text = re.sub(r"\\[uU]([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    return html.unescape(text).strip()


async def search_kuwo_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "http://search.kuwo.cn/r.s",
            params={
                "all": term,
                "ft": "music",
                "itemset": "web_2013",
                "client": "kt",
                "pn": 0,
                "rn": limit,
                "rformat": "json",
                "encoding": "utf8",
                "vipver": "MUSIC_8.0.3.0_BCS75",
            },
            headers={"User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        raw_text = resp.text.strip()
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            payload = json.loads(raw_text.replace("'", '"'))
    except Exception:
        return []

    abslist = payload.get("abslist") or []
    results: list[dict[str, Any]] = []
    for item in abslist:
        rid = str(item.get("MUSICRID") or "").replace("MUSIC_", "").strip()
        if not rid:
            continue
        song_name = _unescape_text(item.get("SONGNAME"))
        artist_str = _unescape_text(item.get("ARTIST")).replace("&", " / ")
        album_name = _unescape_text(item.get("ALBUM"))
        pic_short = str(item.get("web_albumpic_short") or "").strip()
        cover_url = ""
        cover_thumb = ""
        if pic_short:
            if pic_short.startswith("http"):
                cover_url = pic_short
                cover_thumb = pic_short
            else:
                hd_path = re.sub(r"^\d+/", "500/", pic_short)
                cover_url = f"https://img4.kuwo.cn/star/albumcover/{hd_path}"
                cover_thumb = f"https://img4.kuwo.cn/star/albumcover/{pic_short}"
        duration = 0.0
        try:
            duration = float(item.get("DURATION") or 0)
        except Exception:
            duration = 0.0

        results.append(
            {
                "id": f"kuwo-{rid}",
                "kuwo_rid": rid,
                "source": "酷我音乐",
                "title": song_name,
                "artist": artist_str,
                "album": album_name,
                "album_artist": artist_str.split(" / ")[0] if artist_str else "",
                "track": "",
                "year": _clean_year(item.get("DC_TARGETID") if False else item.get("RELEASEDATE")),
                "genre": "",
                "duration": duration,
                "cover_url": cover_url,
                "cover_thumb": cover_thumb or cover_url,
                "score": _score_match(song_name, artist_str, title, artist) + 9,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


async def _fetch_kuwo_lyric_for_song(
    client: httpx.AsyncClient,
    song_meta: dict[str, Any],
) -> dict[str, Any] | None:
    rid = song_meta.get("kuwo_rid")
    if not rid:
        return None
    try:
        resp = await client.get(
            "https://kuwo.cn/openapi/v1/www/lyric/getlyric",
            params={"musicId": rid},
            headers={"Referer": "https://kuwo.cn/", "User-Agent": BROWSER_UA},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return None

    lrclist = (payload.get("data") or {}).get("lrclist") or []
    if not lrclist:
        return None

    lines: list[str] = []
    for row in lrclist:
        text = str(row.get("lineLyric") or "").strip()
        try:
            t = float(row.get("time") or 0)
            lines.append(f"{_format_lrc_timestamp(t)}{text}")
        except Exception:
            if text:
                lines.append(text)
    lrc = "\n".join(lines).strip()
    if not lrc:
        return None

    return {
        "id": f"kuwo-lrc-{rid}",
        "source": "酷我音乐",
        "title": song_meta.get("title") or "",
        "artist": song_meta.get("artist") or "",
        "album": song_meta.get("album") or "",
        "duration": song_meta.get("duration") or 0,
        "synced": True,
        "lyrics": lrc,
        "score": float(song_meta.get("score") or 0) + 17,
    }


# ---------------------------------------------------------------------------
# 5. MiGu Music (咪咕音乐)
# ---------------------------------------------------------------------------


async def search_migu_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "https://pd.musicapp.migu.cn/MIGUM3.0/v1.0/content/search_all.do",
            params={
                "text": term,
                "pageNo": 1,
                "pageSize": limit,
                "searchSwitch": '{"song":1}',
            },
            headers={
                "Referer": "https://music.migu.cn/",
                "User-Agent": BROWSER_UA,
                "channel": "0146951",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    items = (payload.get("songResultData") or {}).get("result") or []
    results: list[dict[str, Any]] = []
    for item in items:
        cid = str(item.get("contentId") or item.get("id") or "").strip()
        if not cid:
            continue
        song_name = str(item.get("name") or "").strip()
        singers = [str(s.get("name") or "").strip() for s in (item.get("singers") or []) if s.get("name")]
        artist_str = " / ".join(singers)
        albums = item.get("albums") or []
        album_name = str(albums[0].get("name") or "").strip() if albums else ""

        img_items = item.get("imgItems") or []
        cover_url = ""
        cover_thumb = ""
        if img_items:
            # imgSizeType 03 is usually largest, 01/02 smaller
            sorted_imgs = sorted(img_items, key=lambda x: str(x.get("imgSizeType") or ""), reverse=True)
            cover_url = str(sorted_imgs[0].get("img") or "")
            cover_thumb = str(sorted_imgs[-1].get("img") or cover_url)

        results.append(
            {
                "id": f"migu-{cid}",
                "migu_lyric_url": str(item.get("lyricUrl") or ""),
                "source": "咪咕音乐",
                "title": song_name,
                "artist": artist_str,
                "album": album_name,
                "album_artist": singers[0] if singers else "",
                "track": "",
                "year": "",
                "genre": "",
                "duration": 0.0,
                "cover_url": cover_url,
                "cover_thumb": cover_thumb or cover_url,
                "score": _score_match(song_name, artist_str, title, artist) + 9,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


async def _fetch_migu_lyric_for_song(
    client: httpx.AsyncClient,
    song_meta: dict[str, Any],
) -> dict[str, Any] | None:
    lrc_url = str(song_meta.get("migu_lyric_url") or "").strip()
    if not lrc_url or not lrc_url.startswith(("http://", "https://")):
        return None
    try:
        resp = await client.get(lrc_url, headers={"User-Agent": BROWSER_UA})
        resp.raise_for_status()
        lrc = resp.text.replace("\r\n", "\n").replace("\r", "\n").strip()
    except Exception:
        return None

    if not lrc:
        return None
    synced = bool(re.search(r"\[\d{2}:\d{2}", lrc))
    return {
        "id": f"migu-lrc-{song_meta.get('id')}",
        "source": "咪咕音乐",
        "title": song_meta.get("title") or "",
        "artist": song_meta.get("artist") or "",
        "album": song_meta.get("album") or "",
        "duration": song_meta.get("duration") or 0,
        "synced": synced,
        "lyrics": lrc,
        "score": float(song_meta.get("score") or 0) + (16 if synced else 2),
    }


# ---------------------------------------------------------------------------
# 6. iTunes
# ---------------------------------------------------------------------------


async def search_itunes(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for country in ("cn", "us"):
        try:
            resp = await client.get(
                "https://itunes.apple.com/search",
                params={
                    "term": term,
                    "media": "music",
                    "entity": "song",
                    "limit": limit,
                    "country": country,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception:
            continue

        for item in payload.get("results", []):
            track_id = str(item.get("trackId") or "")
            if track_id and track_id in seen_ids:
                continue
            if track_id:
                seen_ids.add(track_id)

            art_small = item.get("artworkUrl100") or item.get("artworkUrl60") or ""
            art_large = re.sub(r"\d+x\d+bb\.", "1000x1000bb.", art_small) if art_small else ""
            track_num = item.get("trackNumber")
            track_cnt = item.get("trackCount")
            track_str = (
                f"{track_num}/{track_cnt}"
                if track_num and track_cnt
                else (str(track_num) if track_num else "")
            )
            duration_ms = item.get("trackTimeMillis") or 0

            results.append(
                {
                    "id": f"itunes-{track_id or len(results)}",
                    "source": f"iTunes ({country.upper()})",
                    "title": item.get("trackName") or "",
                    "artist": item.get("artistName") or "",
                    "album": item.get("collectionName") or "",
                    "album_artist": item.get("collectionArtistName") or item.get("artistName") or "",
                    "track": track_str,
                    "year": _clean_year(item.get("releaseDate")),
                    "genre": item.get("primaryGenreName") or "",
                    "duration": round(duration_ms / 1000.0, 2) if duration_ms else 0,
                    "cover_url": art_large,
                    "cover_thumb": art_small,
                    "score": _score_match(
                        item.get("trackName") or "",
                        item.get("artistName") or "",
                        title,
                        artist,
                    )
                    + (8 if country == "cn" else 4),
                }
            )
        if len(results) >= limit:
            break

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# 7. Deezer
# ---------------------------------------------------------------------------


async def search_deezer_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []

    try:
        resp = await client.get(
            "https://api.deezer.com/search",
            params={"q": term, "limit": limit},
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    results: list[dict[str, Any]] = []
    for item in payload.get("data") or []:
        tid = item.get("id")
        if not tid:
            continue
        track_title = str(item.get("title") or "").strip()
        artist_name = str((item.get("artist") or {}).get("name") or "").strip()
        alb = item.get("album") or {}
        album_name = str(alb.get("title") or "").strip()
        cover_url = str(alb.get("cover_xl") or alb.get("cover_big") or alb.get("cover_medium") or "")
        cover_thumb = str(alb.get("cover_medium") or cover_url)

        results.append(
            {
                "id": f"deezer-{tid}",
                "source": "Deezer",
                "title": track_title,
                "artist": artist_name,
                "album": album_name,
                "album_artist": artist_name,
                "track": "",
                "year": "",
                "genre": "",
                "duration": float(item.get("duration") or 0),
                "cover_url": cover_url,
                "cover_thumb": cover_thumb,
                "score": _score_match(track_title, artist_name, title, artist) + 6,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# 8. Spotify (via Client Credentials configured in Admin Panel or Env)
# ---------------------------------------------------------------------------


async def _get_spotify_token(client: httpx.AsyncClient) -> str | None:
    now = time.time()
    if _spotify_token_cache["token"] and _spotify_token_cache["expires_at"] > now + 30:
        return str(_spotify_token_cache["token"])

    creds = auth.get_spotify_credentials()
    cid = creds.get("client_id") or os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    csec = creds.get("client_secret") or os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    if not cid or not csec:
        return None

    try:
        basic = base64.b64encode(f"{cid}:{csec}".encode("utf-8")).decode("ascii")
        resp = await client.post(
            "https://accounts.spotify.com/api/token",
            data={"grant_type": "client_credentials"},
            headers={"Authorization": f"Basic {basic}"},
        )
        resp.raise_for_status()
        data = resp.json()
        token = data.get("access_token")
        expires_in = int(data.get("expires_in") or 3600)
        if token:
            _spotify_token_cache["token"] = token
            _spotify_token_cache["expires_at"] = now + expires_in
            return str(token)
    except Exception:
        return None
    return None


async def search_spotify_metadata(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    term = _build_query(title, artist, album)
    if not term:
        return []
    token = await _get_spotify_token(client)
    if not token:
        return []

    try:
        resp = await client.get(
            "https://api.spotify.com/v1/search",
            params={"q": term, "type": "track", "limit": limit},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    items = (payload.get("tracks") or {}).get("items") or []
    results: list[dict[str, Any]] = []
    for item in items:
        tid = item.get("id")
        if not tid:
            continue
        track_name = str(item.get("name") or "").strip()
        artists = [str(a.get("name") or "").strip() for a in (item.get("artists") or []) if a.get("name")]
        artist_str = " / ".join(artists)
        alb = item.get("album") or {}
        album_name = str(alb.get("name") or "").strip()
        images = alb.get("images") or []
        cover_url = str(images[0].get("url") or "") if images else ""
        cover_thumb = str(images[-1].get("url") or cover_url) if images else ""
        track_num = item.get("track_number")
        total_tracks = alb.get("total_tracks")
        track_str = f"{track_num}/{total_tracks}" if track_num and total_tracks else (str(track_num) if track_num else "")

        results.append(
            {
                "id": f"spotify-{tid}",
                "source": "Spotify",
                "title": track_name,
                "artist": artist_str,
                "album": album_name,
                "album_artist": artists[0] if artists else "",
                "track": track_str,
                "year": _clean_year(alb.get("release_date")),
                "genre": "",
                "duration": round((item.get("duration_ms") or 0) / 1000.0, 2),
                "cover_url": cover_url,
                "cover_thumb": cover_thumb,
                "score": _score_match(track_name, artist_str, title, artist) + 8,
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# 9. MusicBrainz
# ---------------------------------------------------------------------------


async def search_musicbrainz(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 6,
) -> list[dict[str, Any]]:
    query_parts = []
    if title.strip():
        query_parts.append(f'recording:"{title.strip()}"')
    if artist.strip():
        query_parts.append(f'artist:"{artist.strip()}"')
    if album.strip():
        query_parts.append(f'release:"{album.strip()}"')
    if not query_parts:
        return []

    try:
        resp = await client.get(
            "https://musicbrainz.org/ws/2/recording/",
            params={"query": " AND ".join(query_parts), "fmt": "json", "limit": limit},
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        return []

    results: list[dict[str, Any]] = []
    for rec in payload.get("recordings", []):
        rec_id = rec.get("id") or ""
        rec_title = rec.get("title") or ""
        credits = rec.get("artist-credit") or []
        artist_names = [
            c.get("name") or (c.get("artist") or {}).get("name") or ""
            for c in credits
            if isinstance(c, dict)
        ]
        artist_str = " / ".join([a for a in artist_names if a])
        releases = rec.get("releases") or []
        first_rel = releases[0] if releases else {}
        rel_id = first_rel.get("id") or ""
        album_name = first_rel.get("title") or ""
        year = _clean_year(first_rel.get("date") or rec.get("first-release-date"))
        duration_ms = rec.get("length") or 0
        cover_url = f"https://coverartarchive.org/release/{rel_id}/front-500" if rel_id else ""

        results.append(
            {
                "id": f"mb-{rec_id or len(results)}",
                "source": "MusicBrainz",
                "title": rec_title,
                "artist": artist_str,
                "album": album_name,
                "album_artist": artist_names[0] if artist_names else "",
                "track": "",
                "year": year,
                "genre": "",
                "duration": round(duration_ms / 1000.0, 2) if duration_ms else 0,
                "cover_url": cover_url,
                "cover_thumb": cover_url,
                "score": _score_match(rec_title, artist_str, title, artist),
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# 10. LRCLIB Lyrics
# ---------------------------------------------------------------------------


async def search_lrclib_lyrics(
    client: httpx.AsyncClient,
    title: str,
    artist: str = "",
    album: str = "",
    limit: int = 8,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {}
    if title.strip():
        params["track_name"] = title.strip()
    if artist.strip():
        params["artist_name"] = artist.strip()
    if album.strip():
        params["album_name"] = album.strip()
    if not params:
        return []

    try:
        resp = await client.get(
            "https://lrclib.net/api/search",
            params=params,
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        items = resp.json()
    except Exception:
        return []

    if not isinstance(items, list):
        return []

    results: list[dict[str, Any]] = []
    for item in items[:limit]:
        synced = (item.get("syncedLyrics") or "").strip()
        plain = (item.get("plainLyrics") or "").strip()
        lyrics = synced or plain
        if not lyrics:
            continue
        results.append(
            {
                "id": f"lrclib-{item.get('id', len(results))}",
                "source": "LRCLIB",
                "title": item.get("trackName") or "",
                "artist": item.get("artistName") or "",
                "album": item.get("albumName") or "",
                "duration": item.get("duration") or 0,
                "synced": bool(synced),
                "lyrics": lyrics,
                "score": _score_match(
                    item.get("trackName") or "",
                    item.get("artistName") or "",
                    title,
                    artist,
                )
                + (15 if synced else 0),
            }
        )

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Aggregator & Image Downloader
# ---------------------------------------------------------------------------


async def search_all_sources(
    title: str,
    artist: str = "",
    album: str = "",
    sources: list[str] | None = None,
) -> dict[str, Any]:
    """Run metadata, cover art, and lyrics search concurrently across selected providers."""
    enabled = set(sources if sources is not None else DEFAULT_SOURCES)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(REQUEST_TIMEOUT),
        follow_redirects=True,
    ) as client:
        tasks: dict[str, Any] = {}
        if "kugou" in enabled:
            tasks["kugou"] = search_kugou_metadata(client, title, artist, album)
        if "qq" in enabled:
            tasks["qq"] = search_qq_metadata(client, title, artist, album)
        if "netease" in enabled:
            tasks["netease"] = search_netease_metadata(client, title, artist, album)
        if "kuwo" in enabled:
            tasks["kuwo"] = search_kuwo_metadata(client, title, artist, album)
        if "migu" in enabled:
            tasks["migu"] = search_migu_metadata(client, title, artist, album)
        if "itunes" in enabled:
            tasks["itunes"] = search_itunes(client, title, artist, album)
        if "deezer" in enabled:
            tasks["deezer"] = search_deezer_metadata(client, title, artist, album)
        if "spotify" in enabled:
            tasks["spotify"] = search_spotify_metadata(client, title, artist, album)
        if "musicbrainz" in enabled:
            tasks["musicbrainz"] = search_musicbrainz(client, title, artist, album)
        if "lrclib" in enabled:
            tasks["lrclib"] = search_lrclib_lyrics(client, title, artist, album)

        keys = list(tasks.keys())
        raw_results = await asyncio.gather(*tasks.values(), return_exceptions=True)
        provider_map: dict[str, list[dict[str, Any]]] = {}
        for k, val in zip(keys, raw_results):
            provider_map[k] = val if isinstance(val, list) else []

        metadata: list[dict[str, Any]] = []
        for k in ("kugou", "qq", "netease", "kuwo", "migu", "itunes", "deezer", "spotify", "musicbrainz"):
            metadata.extend(provider_map.get(k, []))
        metadata.sort(key=lambda x: x.get("score", 0), reverse=True)

        # Fetch lyrics from top Chinese platform matches concurrently
        lyrics: list[dict[str, Any]] = list(provider_map.get("lrclib", []))
        lyric_coros: list[Any] = []
        for m in provider_map.get("kugou", [])[:4]:
            lyric_coros.append(_fetch_kugou_lyric_for_song(client, m))
        for m in provider_map.get("qq", [])[:4]:
            lyric_coros.append(_fetch_qq_lyric_for_song(client, m))
        for m in provider_map.get("netease", [])[:4]:
            lyric_coros.append(_fetch_netease_lyric_by_id(client, m))
        for m in provider_map.get("kuwo", [])[:4]:
            lyric_coros.append(_fetch_kuwo_lyric_for_song(client, m))
        for m in provider_map.get("migu", [])[:4]:
            lyric_coros.append(_fetch_migu_lyric_for_song(client, m))

        if lyric_coros:
            fetched_lrcs = await asyncio.gather(*lyric_coros, return_exceptions=True)
            for item in fetched_lrcs:
                if isinstance(item, dict):
                    lyrics.append(item)

        lyrics.sort(key=lambda x: x.get("score", 0), reverse=True)

        # Build fast lookup maps so every combined candidate gets its exact (or best fallback) lyrics
        lrc_by_id: dict[str, dict[str, Any]] = {}
        for lrc in lyrics:
            lid = str(lrc.get("id") or "")
            if lid:
                lrc_by_id[lid] = lrc

        def find_lyrics_for_meta(m: dict[str, Any]) -> dict[str, Any] | None:
            mid = str(m.get("id") or "")
            # Exact platform ID match
            if mid.startswith("kugou-"):
                hit = lrc_by_id.get(f"kugou-lrc-{m.get('kugou_hash', '')}")
                if hit:
                    return hit
            elif mid.startswith("qq-"):
                hit = lrc_by_id.get(f"qq-lrc-{m.get('qq_songmid', '')}")
                if hit:
                    return hit
            elif mid.startswith("netease-"):
                hit = lrc_by_id.get(f"netease-lrc-{m.get('netease_id', '')}")
                if hit:
                    return hit
            elif mid.startswith("kuwo-"):
                hit = lrc_by_id.get(f"kuwo-lrc-{m.get('kuwo_rid', '')}")
                if hit:
                    return hit
            elif mid.startswith("migu-"):
                hit = lrc_by_id.get(f"migu-lrc-{mid}")
                if hit:
                    return hit

            # Title + artist match across fetched lyrics
            mt = str(m.get("title") or "").strip().lower()
            ma = str(m.get("artist") or "").strip().lower()
            best_lrc = None
            best_score = -1.0
            for lrc in lyrics:
                sc = _score_match(
                    str(lrc.get("title") or ""),
                    str(lrc.get("artist") or ""),
                    mt,
                    ma,
                )
                if lrc.get("synced"):
                    sc += 10
                if sc > best_score:
                    best_score = sc
                    best_lrc = lrc
            return best_lrc if best_score >= 30 else (lyrics[0] if lyrics else None)

        combined: list[dict[str, Any]] = []
        for m in metadata:
            matched_lrc = find_lyrics_for_meta(m)
            entry = dict(m)
            if matched_lrc:
                entry["lyrics"] = matched_lrc.get("lyrics") or ""
                entry["lyrics_synced"] = bool(matched_lrc.get("synced"))
                entry["lyrics_source"] = matched_lrc.get("source") or ""
            else:
                entry["lyrics"] = ""
                entry["lyrics_synced"] = False
                entry["lyrics_source"] = ""
            combined.append(entry)

        covers: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for item in metadata:
            url = item.get("cover_url") or ""
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            covers.append(
                {
                    "url": url,
                    "thumb": item.get("cover_thumb") or url,
                    "source": item.get("source") or "",
                    "label": f"{item.get('album') or item.get('title')}",
                    "artist": item.get("artist") or "",
                }
            )

        return {
            "combined": combined,
            "metadata": metadata,
            "covers": covers,
            "lyrics": lyrics,
        }


def is_allowed_cover_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_COVER_HOST_SUFFIXES)


async def download_cover_bytes(url: str) -> bytes:
    """Download cover art bytes from an allowlisted music cover host."""
    if not is_allowed_cover_url(url):
        raise ValueError("不支持的封面图片域名")

    headers = {"User-Agent": BROWSER_UA}
    if "126.net" in url:
        headers["Referer"] = "https://music.163.com/"
    elif "gtimg.cn" in url:
        headers["Referer"] = "https://y.qq.com/"
    elif "kuwo.cn" in url:
        headers["Referer"] = "https://kuwo.cn/"
    elif "migu.cn" in url:
        headers["Referer"] = "https://music.migu.cn/"

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(REQUEST_TIMEOUT),
        follow_redirects=True,
    ) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        content = resp.content
        if len(content) > 15 * 1024 * 1024:
            raise ValueError("封面图片超过 15MB 限制")
        return content
