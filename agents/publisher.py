"""Agent 4 - Publisher.

Uploads finished Shorts to YouTube and keeps the daily quota safe.

* Uses ``google-api-python-client`` + ``google.oauth2.credentials.Credentials``
  refreshed from ``YT_CLIENT_ID``, ``YT_CLIENT_SECRET`` and
  ``YT_REFRESH_TOKEN``.
* Uploads continuously until YouTube returns a quota or upload-limit error;
  extra MP4s move to ``overflow_videos/`` (up to 30 buffered) so they
  auto-upload first thing tomorrow.
* Logs every topic to ``data/history.json``.
* Deletes temporary audio and clip files.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents import researcher, status

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "output"
OVERFLOW_DIR = ROOT / "overflow_videos"
UPLOADED_DIR = OUTPUT_DIR / "uploaded"

OVERFLOW_BUFFER_LIMIT = 30
CATEGORY_ID = "22"  # People & Blogs
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

STATE: dict[str, Any] = {"fatal": False, "reason": ""}


def log(message: str) -> None:
    print(f"[publisher] {message}", flush=True)


class PublishError(RuntimeError):
    """Base error for publishing."""


class CredentialsMissing(PublishError):
    pass


class QuotaExceeded(PublishError):
    pass


def _ensure_dirs() -> None:
    for path in (OUTPUT_DIR, OVERFLOW_DIR, UPLOADED_DIR):
        path.mkdir(parents=True, exist_ok=True)


def _sidecar(video: Path) -> Path:
    return video.with_suffix(".json")


def _load_meta(video: Path) -> dict[str, Any]:
    path = _sidecar(video)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            log(f"could not read metadata for {video.name}")
    return {"key": video.stem, "topic": "", "title": video.stem,
            "tags": [], "description": ""}


def _unique_destination(folder: Path, name: str) -> Path:
    target = folder / name
    counter = 1
    while target.exists():
        target = folder / f"{Path(name).stem}_{counter}.mp4"
        counter += 1
    return target


def overflow_today() -> int:
    """Count overflow videos created today (UTC)."""
    if not OVERFLOW_DIR.exists():
        return 0
    today = datetime.now(timezone.utc).date()
    count = 0
    for path in OVERFLOW_DIR.glob("*.mp4"):
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date() == today:
                count += 1
        except OSError:
            continue
    return count


def _move_to_overflow(video: Path) -> Path:
    _ensure_dirs()
    # Keep at most OVERFLOW_BUFFER_LIMIT videos buffered for tomorrow.
    buffered = sorted(OVERFLOW_DIR.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    while len(buffered) >= OVERFLOW_BUFFER_LIMIT:
        oldest = buffered.pop(0)
        try:
            oldest.unlink()
            side = _sidecar(oldest)
            if side.exists():
                side.unlink()
            log(f"overflow buffer full; dropped {oldest.name}")
        except OSError:
            break
    target = _unique_destination(OVERFLOW_DIR, video.name)
    shutil.move(str(video), str(target))
    sidecar = _sidecar(video)
    if sidecar.exists():
        shutil.move(str(sidecar), str(OVERFLOW_DIR / f"{target.stem}.json"))
    log(f"moved {video.name} to overflow_videos/")
    return target


def _credentials() -> Any:
    missing = [name for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
               if not os.environ.get(name, "").strip()]
    if missing:
        raise CredentialsMissing("missing YouTube secrets: " + ", ".join(missing))

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"].strip(),
        token_uri=TOKEN_URI,
        client_id=os.environ["YT_CLIENT_ID"].strip(),
        client_secret=os.environ["YT_CLIENT_SECRET"].strip(),
        scopes=SCOPES,
    )
    try:
        creds.refresh(Request())
    except Exception as exc:  # noqa: BLE001 - bad secrets must not crash the loop
        raise CredentialsMissing(f"YouTube token refresh failed: {exc}") from exc
    if not creds.valid:
        raise CredentialsMissing("YouTube credentials could not be refreshed")
    return creds


def _is_quota_error(error: Exception) -> bool:
    text = str(getattr(error, "content", b"") or "") + " " + str(error)
    markers = ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded")
    return any(marker in text for marker in markers)


def _upload(video: Path, meta: dict[str, Any]) -> str:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    title = str(meta.get("title") or video.stem)
    if not title.rstrip().endswith("#Shorts"):
        title = f"{title} #Shorts"
    description = str(meta.get("description") or "") or "Follow for daily facts.\n\n#Shorts"
    if "#Shorts" not in description:
        description = f"{description}\n\n#Shorts"
    tags = [str(tag) for tag in (meta.get("tags") or [])][:5]

    youtube = build("youtube", "v3", credentials=_credentials(), cache_discovery=False)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags,
            "categoryId": CATEGORY_ID,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
            "license": "youtube",
            "embeddable": True,
        },
    }
    media = MediaFileUpload(str(video), mimetype="video/mp4",
                            chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media, notifySubscribers=False)

    response = None
    attempt = 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as exc:
            if _is_quota_error(exc):
                raise QuotaExceeded(str(exc)) from exc
            attempt += 1
            if attempt >= 3 or int(getattr(exc.resp, "status", 500)) < 500:
                raise
            wait = 2 ** attempt
            log(f"upload retry {attempt}/3 in {wait}s: {exc}")
            time.sleep(wait)
    video_id = str(response.get("id", ""))
    log(f"uploaded {video.name} -> https://youtube.com/shorts/{video_id}")
    return video_id


def cleanup_temp_files() -> None:
    """Delete temp audio, clips, caption frames and partial files."""
    if not OUTPUT_DIR.exists():
        return
    removed = 0
    for folder in OUTPUT_DIR.glob("tmp_*"):
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
            removed += 1
    for pattern in ("*.mp3", "*.wav", "*.m4a", "*.part", "*.temp"):
        for path in OUTPUT_DIR.glob(pattern):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    if removed:
        log(f"cleaned {removed} temporary file(s)")


def _upload_one(video: Path, meta: dict[str, Any], stats: dict[str, int],
                 dry_run: bool) -> None:
    """Upload a single video, handling quota and credentials."""
    key = str(meta.get("key") or video.stem)

    if dry_run:
        researcher.update_topic(key, status="dry_run", video=video.name,
                                logged_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        stats["skipped"] += 1
        log(f"dry run: not uploading {video.name}")
        return

    if STATE["fatal"]:
        target = _move_to_overflow(video)
        researcher.update_topic(key, status="overflow", video=target.name,
                                error=STATE["reason"])
        status.mark_video(key=key, video_status="overflow")
        stats["overflow"] += 1
        return

    try:
        video_id = _upload(video, meta)
    except CredentialsMissing as exc:
        STATE["fatal"] = True
        STATE["reason"] = str(exc)
        log(f"publishing disabled: {exc}")
        target = _move_to_overflow(video)
        researcher.update_topic(key, status="overflow", video=target.name,
                                error=str(exc))
        status.mark_video(key=key, video_status="overflow")
        stats["overflow"] += 1
        return
    except QuotaExceeded as exc:
        STATE["fatal"] = True
        STATE["reason"] = "YouTube daily quota reached"
        log(f"quota reached, parking remaining videos: {exc}")
        target = _move_to_overflow(video)
        researcher.update_topic(key, status="overflow", video=target.name,
                                error="quotaExceeded")
        status.mark_video(key=key, video_status="overflow")
        stats["overflow"] += 1
        return
    except Exception as exc:  # noqa: BLE001 - upload must never kill the loop
        log(f"upload failed for {video.name}: {exc}")
        target = _move_to_overflow(video)
        researcher.update_topic(key, status="failed", video=target.name,
                                error=str(exc)[:500])
        status.mark_video(key=key, video_status="failed")
        stats["failed"] += 1
        return

    researcher.add_upload(1)
    researcher.update_topic(key, status="uploaded", video=video.name,
                            youtube_id=video_id,
                            uploaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    status.mark_video(key=key, video_status="uploaded",
                      youtube_url=f"https://youtube.com/shorts/{video_id}")
    stats["uploaded"] += 1
    _ensure_dirs()
    try:
        shutil.move(str(video), str(_unique_destination(UPLOADED_DIR, video.name)))
    except OSError as exc:
        log(f"could not archive {video.name}: {exc}")


def publish_pending(dry_run: bool = False) -> dict[str, int]:
    """Upload every pending MP4, including leftovers from yesterday. Returns counters."""
    _ensure_dirs()
    status.write(current_agent="Publisher")
    stats = {"uploaded": 0, "overflow": 0, "failed": 0, "skipped": 0}

    # 1. Drain leftover overflow videos from a previous run first.
    overflow_videos = sorted(OVERFLOW_DIR.glob("*.mp4"),
                             key=lambda p: p.stat().st_mtime)
    if overflow_videos:
        log(f"draining {len(overflow_videos)} leftover overflow video(s) first")
    for video in overflow_videos:
        if STATE["fatal"]:
            break
        _upload_one(video, _load_meta(video), stats, dry_run)

    # 2. Upload newly produced videos.
    videos = sorted(OUTPUT_DIR.glob("short_*.mp4"))
    if not videos:
        cleanup_temp_files()
        log(f"publish cycle: {stats}")
        return stats

    history = researcher.load_history()
    uploads = researcher.uploads_today(history)
    log(f"{len(videos)} pending video(s), {uploads} uploads already today")

    for video in videos:
        _upload_one(video, _load_meta(video), stats, dry_run)

    cleanup_temp_files()
    log(f"publish cycle: {stats}")
    return stats


if __name__ == "__main__":
    print(json.dumps(publish_pending(), indent=2))
