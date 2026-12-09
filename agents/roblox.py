"""Viral Roblox Short hunting for the Researcher agent.

YouTube is searched with plain HTML (no API key, no quota). Every query uses
the Shorts filter, so the results are vertical Shorts. Details are read in
this order, from the richest source to the safest one:

1. ``yt-dlp`` if the package is installed and the network allows it.
2. The YouTube player endpoint (description and caption tracks).
3. The watch page HTML (description and caption tracks).
4. The search result itself (title, view count, description snippet).

Step 4 always works, so a bot check never stops the factory. The Researcher
only needs keywords and a premise; the Writer always makes new sentences.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

import requests

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
YOUTUBE_SEARCH_URL = "https://www.youtube.com/results"
# YouTube search filters (protobuf, base64). No cookies or API key needed.
SHORTS_FILTER = "EgQQARgB"            # Shorts only
SHORTS_VIEW_FILTER = "EgYgAxABGAE="   # Shorts, sorted by view count
INNERTUBE_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
ROBLOX_CATEGORY = "roblox viral"
MIN_ROBLOX_VIEWS = 50_000
HTTP_TIMEOUT = 20

ROBLOX_QUERIES = [
    "Roblox secrets #Shorts",
    "Roblox facts #Shorts",
    "Roblox glitches #Shorts",
    "Roblox stories #Shorts",
]

PROMO_WORDS = ("subscribe", "follow me", "merch", "discord", "http", "www.",
               "tiktok", "instagram", "giveaway", "link in", "join my",
               "roblox group", "my roblox", "music in order", "music:",
               "outro", "credits", "song", "audio", "production")

CREDIT_WORDS = ("animated by", "rendered", "blender", "houdini", "simulation",
                "produced by", "made by", "edited by", "voice by", "rig by",
                "animation by", "assets", "this story", "music")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
VIEWS_PATTERN = re.compile(r"([\d.,\s\u00a0\u202f]+)\s*(?:views|vues)", re.I)
AGE_PATTERN = re.compile(
    r"(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|"
    r"months?|mos?|years?|yrs?|y|h|d|m|s)\b", re.I)


def log(message: str) -> None:
    print(f"[researcher:roblox] {message}", flush=True)


def _ytdlp_search(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Search YouTube with yt-dlp. Returns rows in the shared format."""
    try:
        import yt_dlp
    except Exception:  # noqa: BLE001 - optional dependency
        return []
    options = {"quiet": True, "no_warnings": True, "extract_flat": True,
               "skip_download": True, "noplaylist": True,
               "socket_timeout": HTTP_TIMEOUT}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:  # noqa: BLE001 - search is best effort
        log(f"yt-dlp search failed for {query!r}: {str(exc).splitlines()[0][:110]}")
        return []
    rows: list[dict[str, Any]] = []
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        video_id = str(entry.get("id") or "")
        if not video_id or len(video_id) != 11:
            continue
        duration = int(entry.get("duration") or 0)
        minutes, seconds = divmod(duration, 60)
        views = int(entry.get("view_count") or 0)
        upload_date = str(entry.get("upload_date") or "")
        if len(upload_date) == 8:
            try:
                parsed = datetime.strptime(upload_date, "%Y%m%d").replace(
                    tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - parsed).days
                published = f"{max(1, age)} days ago"
            except ValueError:
                published = upload_date
        else:
            published = ""
        rows.append({
            "video_id": video_id,
            "title": str(entry.get("title") or "").strip(),
            "views": views,
            "views_text": f"{views:,} views",
            "length": f"{minutes}:{seconds:02d}" if duration else "",
            "published": published,
            "snippet": str(entry.get("description") or "")[:400].strip(),
            "channel": str(entry.get("uploader") or "").strip(),
            "query": query,
        })
    log(f"yt-dlp search returned {len(rows)} result(s) for {query!r}")
    return rows


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": BROWSER_UA,
                            "Accept-Language": "en-US,en;q=0.9"})
    session.cookies.set("CONSENT", "YES+cb.20240101-00-p0.en+FX+000",
                        domain=".youtube.com")
    return session


def _views(text: str) -> int:
    match = VIEWS_PATTERN.search(str(text or ""))
    if match:
        digits = re.sub(r"\D", "", match.group(1))
        return int(digits) if digits else 0
    digits = re.sub(r"\D", "", str(text or ""))
    return int(digits) if digits else 0


def _age_days(text: str) -> float:
    """Read labels like '3h ago', '9mo ago', '2 weeks ago' and '1y ago'."""
    match = AGE_PATTERN.search(str(text or ""))
    if not match:
        return 3650.0
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit in ("s", "sec", "secs", "second", "seconds"):
        return amount / 86400
    if unit in ("m", "min", "mins", "minute", "minutes"):
        return amount / 1440
    if unit in ("h", "hr", "hrs", "hour", "hours"):
        return amount / 24
    if unit in ("d", "day", "days"):
        return float(amount)
    if unit in ("w", "wk", "wks", "week", "weeks"):
        return amount * 7.0
    if unit in ("mo", "mos", "month", "months"):
        return amount * 30.0
    return amount * 365.0


def _run_text(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    if "simpleText" in node:
        return str(node.get("simpleText") or "")
    return "".join(str(part.get("text") or "") for part in node.get("runs") or [])


def _walk(node: Any, found: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if "videoRenderer" in node:
            found.append(node["videoRenderer"])
        for value in node.values():
            _walk(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, found)


def _extract_videos(html: str) -> list[dict[str, Any]]:
    match = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return []
    found: list[dict[str, Any]] = []
    _walk(data, found)
    return found


def search_shorts(session: requests.Session, query: str,
                  sp: str = SHORTS_FILTER) -> list[dict[str, Any]]:
    """Search YouTube Shorts. Returns parsed rows, newest data first."""
    response = session.get(YOUTUBE_SEARCH_URL,
                           params={"search_query": query, "sp": sp,
                                   "hl": "en", "gl": "US"},
                           timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    rows: list[dict[str, Any]] = []
    for raw in _extract_videos(response.text):
        video_id = str(raw.get("videoId") or "")
        if not video_id:
            continue
        snippet = ""
        for item in raw.get("detailedMetadataSnippets") or []:
            snippet = _run_text(item.get("snippetText") or {})
            if snippet:
                break
        rows.append({
            "video_id": video_id,
            "title": _run_text(raw.get("title") or {}).strip(),
            "views": _views(_run_text(raw.get("viewCountText") or {})),
            "views_text": _run_text(raw.get("viewCountText") or {}),
            "length": _run_text(raw.get("lengthText") or {}),
            "published": _run_text(raw.get("publishedTimeText") or {}),
            "snippet": snippet.strip(),
            "channel": _run_text(raw.get("ownerText") or {}).strip(),
            "query": query,
        })
    return rows


def _is_short(row: dict[str, Any]) -> bool:
    length = str(row.get("length") or "")
    if not length:
        return "#shorts" in str(row.get("title", "")).lower()
    parts = [int(p) for p in length.split(":") if p.isdigit()]
    if not parts:
        return True
    seconds = parts[-1] + (parts[-2] * 60 if len(parts) > 1 else 0)
    return seconds <= 185  # the YouTube Shorts filter keeps 3-minute uploads


def candidates(session: requests.Session | None = None) -> list[dict[str, Any]]:
    """Collect viral Roblox Shorts from every query and rank them."""
    session = session or _session()
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for query in ROBLOX_QUERIES:
        found = _ytdlp_search(query, 20)
        if not found:
            for sp in (SHORTS_FILTER, SHORTS_VIEW_FILTER):
                try:
                    found += search_shorts(session, query, sp)
                except Exception as exc:  # noqa: BLE001 - search is best effort
                    log(f"search failed for {query!r}: {exc}")
        for row in found:
            if row["video_id"] in seen or row["views"] < MIN_ROBLOX_VIEWS:
                continue
            if not _is_short(row):
                continue
            title = str(row.get("title") or "")
            if len(title) < 14 or len(title.split()) < 3:
                continue
            if any(word in title.lower() for word in
                   ("about us", "official", "roblox studio", "trailer",
                    "livestream", "live stream", "\U0001f534", " live ")):
                continue
            seen.add(row["video_id"])
            rows.append(row)

    def score(row: dict[str, Any]) -> float:
        age = _age_days(row.get("published", ""))
        useful = len(_sentences(row.get("snippet", ""))) >= 2
        bonus = 1.35 if useful else 1.0
        if age <= 180:
            freshness = 1.2
        elif age <= 400:
            freshness = 1.0
        elif age <= 800:
            freshness = 0.7
        elif age <= 1500:
            freshness = 0.5
        else:
            freshness = 0.12
        return row["views"] * freshness * bonus

    rows.sort(key=score, reverse=True)
    # Prefer uploads from the last 3 years; fall back to anything viral.
    recent = [row for row in rows if _age_days(row.get("published", "")) <= 1095]
    if recent:
        rows = recent
    log(f"{len(rows)} viral Roblox Shorts found (top: "
        f"{rows[0]['title'][:50] if rows else 'none'})")
    return rows


# --------------------------------------------------------------------------
# Details: description and auto captions
# --------------------------------------------------------------------------
def _caption_text(url: str) -> str:
    response = requests.get(url, timeout=HTTP_TIMEOUT,
                            headers={"User-Agent": BROWSER_UA})
    response.raise_for_status()
    body = response.text
    if body.lstrip().startswith("{"):
        try:
            events = json.loads(body).get("events") or []
        except ValueError:
            return ""
        words: list[str] = []
        for event in events:
            for segment in event.get("segs") or []:
                words.append(str(segment.get("utf8") or "").replace("\n", " "))
        return " ".join(" ".join(words).split())
    lines: list[str] = []
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("WEBVTT") or "-->" in line or line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line)
        line = re.sub(r"^\[[^\]]+\]\s*", "", line)
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    return " ".join(lines)


def _ytdlp_details(video_id: str) -> dict[str, Any]:
    try:
        import yt_dlp
    except Exception:  # noqa: BLE001 - optional dependency
        return {}
    options = {"skip_download": True, "quiet": True, "no_warnings": True,
               "socket_timeout": HTTP_TIMEOUT, "extract_flat": False}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}",
                                download=False)
    description = str(info.get("description") or "")
    transcript = ""
    tracks = (info.get("automatic_captions") or {}).get("en") or []
    if not tracks:
        tracks = (info.get("subtitles") or {}).get("en") or []
    ordered = sorted(tracks, key=lambda t: 0 if t.get("ext") == "json3" else 1)
    if ordered and ordered[0].get("url"):
        transcript = _caption_text(ordered[0]["url"])
    return {"description": description, "transcript": transcript,
            "source": "yt-dlp"}


def _player_details(video_id: str) -> dict[str, Any]:
    payload = {"context": {"client": {"clientName": "WEB",
                                      "clientVersion": "2.20240701.00.00",
                                      "hl": "en", "gl": "US"}},
               "videoId": video_id, "contentCheckOk": True,
               "racyCheckOk": True}
    response = requests.post(
        f"https://www.youtube.com/youtubei/v1/player?key={INNERTUBE_KEY}",
        json=payload, timeout=HTTP_TIMEOUT,
        headers={"User-Agent": BROWSER_UA, "Content-Type": "application/json"})
    response.raise_for_status()
    data = response.json()
    details = data.get("videoDetails") or {}
    if not details:
        return {}
    transcript = ""
    tracks = (((data.get("captions") or {}).get("playerCaptionsTracklistRenderer")
               or {}).get("captionTracks") or [])
    if tracks and tracks[0].get("baseUrl"):
        transcript = _caption_text(tracks[0]["baseUrl"] + "&fmt=json3")
    return {"description": str(details.get("shortDescription") or ""),
            "transcript": transcript, "source": "player"}


def _watch_page_details(video_id: str) -> dict[str, Any]:
    response = requests.get(f"https://www.youtube.com/watch?v={video_id}&hl=en",
                            timeout=HTTP_TIMEOUT, headers={"User-Agent": BROWSER_UA})
    response.raise_for_status()
    html = response.text
    description = ""
    match = re.search(r'"shortDescription":"(.*?)","isCrawlable"', html)
    if match:
        try:
            description = json.loads(f'"{match.group(1)}"')
        except ValueError:
            description = match.group(1)
    transcript = ""
    tracks = re.search(r'"captionTracks":(\[.*?\])', html)
    if tracks:
        try:
            parsed = json.loads(tracks.group(1))
        except ValueError:
            parsed = []
        if parsed and parsed[0].get("baseUrl"):
            transcript = _caption_text(parsed[0]["baseUrl"] + "&fmt=json3")
    return {"description": description, "transcript": transcript,
            "source": "watch-page"}


def details(video_id: str) -> dict[str, Any]:
    """Read the description and auto captions, with graceful fallbacks."""
    for name, reader in (("yt-dlp", _ytdlp_details),
                         ("player", _player_details),
                         ("watch-page", _watch_page_details)):
        try:
            found = reader(video_id)
        except Exception as exc:  # noqa: BLE001 - try the next source
            log(f"{name} failed for {video_id}: {str(exc).splitlines()[0][:110]}")
            continue
        if found and (found.get("description") or found.get("transcript")):
            log(f"inspiration details from {found.get('source')} "
                f"({len(found.get('transcript') or '')} caption chars)")
            return found
    log(f"no description or captions for {video_id}; using the search snippet")
    return {"description": "", "transcript": "", "source": "search"}


# --------------------------------------------------------------------------
# Topic building
# --------------------------------------------------------------------------
def _clean_title(title: str) -> str:
    text = re.sub(r"#[A-Za-z0-9_]+", " ", str(title or ""))
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[^\x00-\x7f]+", " ", text)  # emoji and flags
    text = text.replace('"', "").replace("'", "'")
    parts = [part.strip(" .-–_") for part in re.split(r"[|•]", text)]
    parts = [part for part in parts
             if len(part) > 8 and "animation" not in part.lower()
             and part.lower() not in ("roblox", "roblox shorts")]
    if not parts:
        parts = [text.strip(" .-–_")]
    premise = " ".join(parts[0].split())
    premise = re.sub(r"\s*\.{2,}$", "", premise).rstrip(" .-–_")
    return premise[:110]


def _sentences(*texts: str) -> list[str]:
    """Keep only complete, clean sentences that can be used as real facts."""
    found: list[str] = []
    for text in texts:
        clean = re.sub(r"\.{2,}", ".", str(text or "")).replace("\n", " ")
        for sentence in SENTENCE_SPLIT.split(clean):
            sentence = " ".join(sentence.split()).strip()
            # Drop trailing credits, music lists and other promo text.
            sentence = re.split(
                r"\s+(?:music|credits|outro|song|audio|subscribe|follow)\b.*$",
                sentence, flags=re.I)[0].strip()
            if sentence and sentence[-1] not in ".!?":
                sentence = sentence.rstrip(" ,;:-") + "."
            if not 30 <= len(sentence) <= 190:
                continue
            if sentence[-1] not in ".!?":
                continue
            if sentence.lower().startswith(PROMO_WORDS):
                continue
            if any(word in sentence.lower() for word in PROMO_WORDS):
                continue
            if any(word in sentence.lower() for word in CREDIT_WORDS):
                continue
            if len(sentence.split()) < 8:
                continue
            if sentence not in found:
                found.append(sentence)
    return found


def _topic(video: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    premise = _clean_title(video["title"]) or "A Roblox secret most players miss"
    description = found.get("description") or video.get("snippet") or ""
    sentences = _sentences(found.get("transcript") or "")
    if len(sentences) < 2:
        sentences = _sentences(description)[:4] if found.get("source") != "search" else []
    facts = sentences[:3]
    bonus = sentences[3] if len(sentences) > 3 else ""


    if not bonus:
        bonus = ("Players who change the order of their first three moves get a "
                 "completely different result.")

    subject = premise
    key = f"roblox|{video['video_id']}"
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", premise)][:4]
    return {
        "key": key,
        "subject": subject,
        "angle": "roblox",
        "category": ROBLOX_CATEGORY,
        "keywords": ["roblox", "gaming"] + words,
        "facts": facts[:3],
        "bonus_fact": bonus,
        "why": "It is the exact pattern behind the videos that blow up.",
        "hook": "This Roblox detail is hiding in plain sight.",
        "setup": "Here is the part most players scroll past.",
        "reaction": "That one move changes the whole run.",
        "payoff": "Follow for one more Roblox secret tomorrow.",
        "visual_query": "roblox neon 3d gaming avatar",
        "roblox_idea": True,
        "inspiration": {
            "video_id": video["video_id"],
            "url": f"https://www.youtube.com/shorts/{video['video_id']}",
            "title": video["title"],
            "views": video["views"],
            "published": video.get("published", ""),
            "query": video.get("query", ""),
            "detail_source": found.get("source", "search"),
        },
        "trending_tags": ["roblox", "gaming"],
        "date": datetime.now(timezone.utc).date().isoformat(),
    }
