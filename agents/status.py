"""Live status file for the GitHub Pages dashboard.

Every agent calls ``write`` / ``record_video`` when its state changes. The
result is written to ``docs/status.json``, which ``docs/index.html`` fetches
every 30 seconds.

While the factory runs in GitHub Actions the module also commits and pushes
``docs/status.json`` and the idea queue after every 2 videos, so the public
page updates during the run. A failed push never stops the factory: it is
logged once and then disabled for the rest of the run.

Push controls
-------------
* ``GITHUB_ACTIONS``   set by GitHub, enables pushing automatically.
* ``STATUS_GIT_PUSH``  set to ``1`` to enable pushing on another machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATUS_PATH = ROOT / "docs" / "status.json"
QUEUE_PATH = ROOT / "data" / "idea_queue.json"
QUEUE_MIRROR_PATH = ROOT / "docs" / "idea_queue.json"
HISTORY_PATH = ROOT / "data" / "history.json"
OVERFLOW_DIR = ROOT / "overflow_videos"

PUSH_EVERY = 2
MAX_RECENT_VIDEOS = 25
AGENTS = ("Researcher", "Writer", "Producer", "Publisher")

DEFAULTS: dict[str, Any] = {
    "state": "Idle",
    "current_agent": "Researcher",
    "current_topic": "",
    "videos_created_today": 0,
    "youtube_uploads_today": 0,
    "overflow_count": 0,
    "last_updated": "",
    "recent_videos": [],
}

_push_disabled = False
_pull_disabled = False
_videos_since_push = 0


def log(message: str) -> None:
    print(f"[status] {message}", flush=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _empty() -> dict[str, Any]:
    data = json.loads(json.dumps(DEFAULTS))
    data["last_updated"] = _now()
    data["day"] = today_utc()
    return data


def load() -> dict[str, Any]:
    """Read the status file. A missing or broken file gives a clean state."""
    try:
        raw = STATUS_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("status file is not an object")
    except (FileNotFoundError, ValueError, OSError):
        return _empty()

    for key, value in DEFAULTS.items():
        data.setdefault(key, value)
    if not isinstance(data.get("recent_videos"), list):
        data["recent_videos"] = []
    if not isinstance(data.get("current_agent"), str):
        data["current_agent"] = "Researcher"
    return data


def _save(data: dict[str, Any]) -> dict[str, Any]:
    data["last_updated"] = _now()
    data["day"] = today_utc()
    data["recent_videos"] = data["recent_videos"][:MAX_RECENT_VIDEOS]
    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(STATUS_PATH.parent),
                                    prefix=".status-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, STATUS_PATH)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
    return data


def _reset_daily_counters(data: dict[str, Any]) -> None:
    if data.get("day") != today_utc():
        data["videos_created_today"] = 0
        data["day"] = today_utc()


def _uploads_today() -> int:
    try:
        history = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return int(history.get("uploads", {}).get(today_utc(), 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def _overflow_today() -> int:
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


def write(**fields: Any) -> dict[str, Any]:
    """Merge fields into the status file and save it."""
    data = load()
    _reset_daily_counters(data)
    for key, value in fields.items():
        if value is None:
            continue
        if key == "current_agent":
            value = str(value) if value in AGENTS else data.get("current_agent", "Researcher")
        data[key] = value
    data["youtube_uploads_today"] = _uploads_today()
    data["overflow_count"] = _overflow_today()
    return _save(data)


def record_video(title: str, video_status: str, youtube_url: str = "",
                 key: str = "") -> dict[str, Any]:
    """Add a new short to ``recent_videos`` and bump the daily counter."""
    data = load()
    _reset_daily_counters(data)
    entry = {
        "title": str(title or "Untitled short"),
        "timestamp": _now(),
        "status": str(video_status or "created"),
        "youtube_url": str(youtube_url or ""),
        "key": str(key or ""),
    }
    data["recent_videos"] = [entry] + data["recent_videos"]
    data["videos_created_today"] = int(data.get("videos_created_today") or 0) + 1
    data["youtube_uploads_today"] = _uploads_today()
    data["overflow_count"] = _overflow_today()
    _save(data)
    _after_video()
    return entry


def mark_video(key: str = "", title: str = "", video_status: str = "",
               youtube_url: str = "") -> bool:
    """Update the newest matching entry, for example when an upload finishes."""
    data = load()
    _reset_daily_counters(data)
    entry = None
    for item in data["recent_videos"]:
        if key and item.get("key") == key:
            entry = item
            break
    if entry is None:
        for item in data["recent_videos"]:
            if title and item.get("title") == title:
                entry = item
                break
    if entry is None:
        return False
    if video_status:
        entry["status"] = video_status
    if youtube_url:
        entry["youtube_url"] = youtube_url
    data["youtube_uploads_today"] = _uploads_today()
    data["overflow_count"] = _overflow_today()
    _save(data)
    return True


def _read_list(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item).strip() for item in data if str(item).strip()]


def read_queue() -> list[str]:
    """Read the custom idea queue (the data/ file is the source of truth)."""
    return _read_list(QUEUE_PATH)


def save_queue(items: list[str]) -> None:
    """Save the queue and the docs/ mirror that the dashboard reads."""
    clean = [str(item).strip() for item in items if str(item).strip()]
    for path in (QUEUE_PATH, QUEUE_MIRROR_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".queue-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(clean, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp_path, path)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


def pop_idea() -> str:
    """Remove and return the oldest custom idea, or an empty string."""
    items = read_queue()
    while items:
        idea = str(items.pop(0)).strip()
        save_queue(items)
        if idea:
            log(f"custom idea taken from the queue: {idea[:70]}")
            return idea
    return ""


def pull(branch: str | None = None) -> bool:
    """Pull the latest queue and status from origin before a cycle."""
    global _pull_disabled
    if _pull_disabled or not _push_allowed():
        return False
    branch = branch or os.environ.get("GITHUB_REF_NAME") or "main"
    try:
        result = _git(["pull", "--rebase", "--autostash", "origin", branch])
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "git pull failed").strip())
        return True
    except Exception as exc:  # noqa: BLE001 - a pull must never stop the factory
        log(f"status pull disabled: {exc}")
        _pull_disabled = True
        return False


def _after_video() -> None:
    global _videos_since_push
    _videos_since_push += 1
    if _videos_since_push >= PUSH_EVERY:
        if push(message=f"chore: update live status ({_videos_since_push} videos)"):
            _videos_since_push = 0


def _push_allowed() -> bool:
    if _push_disabled:
        return False
    return bool(os.environ.get("GITHUB_ACTIONS") or os.environ.get("STATUS_GIT_PUSH"))


def _git(args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=check,
    )


def push(message: str = "chore: update live status", force: bool = False) -> bool:
    """Commit and push docs/status.json and the queue. Returns True on success."""
    global _push_disabled
    if not force and not _push_allowed():
        return False
    if _push_disabled:
        return False

    branch = os.environ.get("GITHUB_REF_NAME") or "main"
    try:
        _git(["add", "docs/status.json", "docs/idea_queue.json", "data/idea_queue.json"])
        staged = _git(["diff", "--cached", "--quiet"])
        if staged.returncode == 0:
            return False
        _git(["-c", "user.name=github-actions[bot]",
              "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
              "commit", "-m", f"{message} [skip ci]"])
        for _ in range(3):
            _git(["pull", "--rebase", "--autostash", "origin", branch])
            pushed = _git(["push", "origin", f"HEAD:{branch}"])
            if pushed.returncode == 0:
                log(f"pushed docs/status.json to {branch}")
                return True
        raise RuntimeError((pushed.stderr or pushed.stdout or "git push failed").strip())
    except Exception as exc:  # noqa: BLE001 - a push must never stop the factory
        log(f"status push disabled: {exc}")
        _push_disabled = True
        return False


if __name__ == "__main__":
    print(json.dumps(load(), indent=2))
