"""Autonomous YouTube Shorts factory.

Runs the four agents in a loop for 290 minutes (4 h 50 min), then exits
cleanly. The GitHub workflow gives the job a strict 300-minute timeout, so the
loop always finishes before GitHub kills it.

Usage:
    python orchestrator.py                 # full 290-minute run
    python orchestrator.py --minutes 5     # short run
    python orchestrator.py --dry-run       # render only, no YouTube upload
    python orchestrator.py --once          # one video and exit
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from agents import producer, publisher, researcher, status, writer

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MINUTES = 290
SAFETY_MARGIN_SECONDS = 20


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
    print(f"[orchestrator {stamp}] {message}", flush=True)


def _wait_until(deadline: float, cap: float = 60.0) -> None:
    remaining = deadline - time.monotonic()
    if remaining > 0:
        time.sleep(min(cap, remaining))


def run(minutes: int = DEFAULT_MINUTES, max_videos: int = 0,
        max_overflow: int = 30, dry_run: bool = False, once: bool = False) -> dict:
    started = time.monotonic()
    deadline = started + max(1, minutes) * 60 - SAFETY_MARGIN_SECONDS
    if once:
        max_videos = 1

    stats = {"produced": 0, "uploaded": 0, "overflow": 0, "failed": 0,
             "cycles": 0, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    log(f"factory start: {minutes} min, max_videos={max_videos or 'unlimited'}, "
        f"dry_run={dry_run}")
    status.write(state="Running", current_agent="Researcher",
                 current_topic="Looking for a fresh topic")
    # Drain any leftovers from yesterday before making new videos.
    try:
        publisher.publish_pending(dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        log(f"initial overflow drain failed: {exc}")
    status.push("chore: factory started")

    consecutive_failures = 0
    while time.monotonic() < deadline:
        if max_videos and stats["produced"] >= max_videos:
            break

        if publisher.overflow_today() >= max_overflow:
            log(f"overflow buffer full ({max_overflow} videos); waiting for the deadline")
            _wait_until(deadline)
            break

        stats["cycles"] += 1
        try:
            status.pull()
            status.write(state="Running", current_agent="Researcher")
            topic = researcher.get_fresh_topic()
            status.write(current_agent="Writer", current_topic=topic.get("subject", ""))
            script = writer.write_script(topic)
            status.write(current_agent="Producer", current_topic=topic.get("subject", ""))
            meta = producer.produce(script)
            stats["produced"] += 1
            consecutive_failures = 0

            title = str(meta.get("title") or script.get("title") or "Untitled short")
            status.record_video(title, "created", key=str(meta.get("key") or ""))
            status.write(current_agent="Publisher", current_topic=topic.get("subject", ""))

            result = publisher.publish_pending(dry_run=dry_run)
            stats["uploaded"] += result.get("uploaded", 0)
            stats["overflow"] += result.get("overflow", 0)
            stats["failed"] += result.get("failed", 0)

            log(f"cycle {stats['cycles']} done: produced={stats['produced']} "
                f"uploaded={stats['uploaded']} overflow={stats['overflow']} "
                f"elapsed={int(time.monotonic() - started)}s")
        except Exception as exc:  # noqa: BLE001 - keep the factory alive
            consecutive_failures += 1
            log(f"cycle {stats['cycles']} failed: {exc}")
            traceback.print_exc()
            if consecutive_failures >= 5 and stats["produced"] == 0:
                log("5 failures with no output; stopping so the workflow can report the problem")
                break
            sleep_for = min(30, 5 * consecutive_failures)
            log(f"retrying in {sleep_for}s")
            time.sleep(sleep_for)

    try:
        result = publisher.publish_pending(dry_run=dry_run)
        stats["uploaded"] += result.get("uploaded", 0)
        stats["overflow"] += result.get("overflow", 0)
        stats["failed"] += result.get("failed", 0)
    except Exception as exc:  # noqa: BLE001
        log(f"final publish pass failed: {exc}")

    status.write(state="Idle", current_agent="Publisher",
                 current_topic="Waiting for the next factory run")
    status.push("chore: factory finished", force=True)

    stats["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stats["elapsed_seconds"] = int(time.monotonic() - started)
    log("factory finished: " + json.dumps(stats))
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autonomous YouTube Shorts factory")
    parser.add_argument("--minutes", type=int, default=DEFAULT_MINUTES,
                        help="run time in minutes (default 290)")
    parser.add_argument("--max-videos", type=int, default=0,
                        help="stop after N videos (0 = unlimited)")
    parser.add_argument("--max-overflow", type=int, default=30,
                        help="idle when this many videos sit in overflow_videos/ (default 20)")
    parser.add_argument("--dry-run", action="store_true",
                        help="render videos but do not upload")
    parser.add_argument("--once", action="store_true", help="produce one video and exit")
    parser.add_argument("--max-overflow", type=int, default=30,
                        help="idle when this many videos sit in overflow_videos/ (default 20)")
    args = parser.parse_args(argv)

    try:
        run(minutes=args.minutes, max_videos=args.max_videos,
            max_overflow=args.max_overflow, dry_run=args.dry_run, once=args.once)
    except KeyboardInterrupt:
        log("stopped by user")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
