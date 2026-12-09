"""Agent 3 - Producer.

Builds a finished 1080x1920 YouTube Short MP4:

1. Edge TTS voiceover (``en-US-AndrewNeural``).
2. Vertical HD background clips from the Pixabay Video API
   (``PIXABAY_API_KEY``), with automatic fallback to
   ``image.pollinations.ai`` vertical images and a slow zoom.
3. Bold, centered, white captions with a black outline, burned in with
   moviepy + ffmpeg.
4. ``output/short_{timestamp}.mp4`` plus a small JSON sidecar with metadata
   for the publisher.

If every network source fails, the producer draws a gradient background with
Pillow, so rendering never fails for lack of a download.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import textwrap
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "output"
FONT_CANDIDATES = [
    ROOT / "fonts" / "DejaVuSans-Bold.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
]

W, H, FPS = 1080, 1920, 30
VOICE = "en-US-AndrewNeural"
TTS_RATE = "+5%"
MAX_RENDER_SECONDS = 118.0  # allow up to ~110s stories plus headroom
POLLINATIONS = "https://image.pollinations.ai/prompt/"
ROBLOX_PARKOUR_QUERY = "roblox parkour obby background"


def log(message: str) -> None:
    print(f"[producer] {message}", flush=True)


# --------------------------------------------------------------------------
# ffmpeg resolution (works with a system ffmpeg or the imageio-ffmpeg binary)
# --------------------------------------------------------------------------
def _resolve_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg

            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("ffmpeg is not installed and imageio-ffmpeg failed") from exc
    os.environ.setdefault("FFMPEG_BINARY", exe)
    os.environ.setdefault("IMAGEIO_FFMPEG_EXE", exe)
    return exe


FFMPEG = _resolve_ffmpeg()


def _run_ffmpeg(args: list[str], timeout: int = 900) -> None:
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args]
    log("ffmpeg " + " ".join(args[:4]) + " ...")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {proc.stderr.strip()[-1500:]}")


# --------------------------------------------------------------------------
# Voiceover
# --------------------------------------------------------------------------
async def _tts_async(text: str, destination: Path) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, VOICE, rate=TTS_RATE)
    await communicate.save(str(destination))


def make_voiceover(text: str, destination: Path, attempts: int = 3) -> Path:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            asyncio.run(_tts_async(text, destination))
            if destination.exists() and destination.stat().st_size > 1024:
                log(f"voiceover saved ({destination.stat().st_size // 1024} KB)")
                return destination
            last_error = RuntimeError("edge-tts produced an empty file")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            log(f"TTS attempt {attempt}/{attempts} failed: {exc}")
        import time

        time.sleep(2 * attempt)
    raise RuntimeError(f"edge-tts failed after {attempts} attempts: {last_error}")



def audio_duration(path: Path) -> float:
    from moviepy import AudioFileClip

    clip = AudioFileClip(str(path))
    try:
        return float(clip.duration or 0.0)
    finally:
        clip.close()


# --------------------------------------------------------------------------
# Background sources
# --------------------------------------------------------------------------
def _download(url: str, destination: Path, timeout: int = 60, max_bytes: int = 60_000_000) -> Path:
    with requests.get(url, stream=True, timeout=timeout,
                      headers={"User-Agent": "ShortsFactory/1.0"}) as resp:
        resp.raise_for_status()
        written = 0
        with destination.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                written += len(chunk)
                if written > max_bytes:
                    raise RuntimeError("download exceeded size limit")
                fh.write(chunk)
    if written < 10_000:
        raise RuntimeError(f"download too small ({written} bytes)")
    return destination


def _pixabay_clips(info: dict[str, Any], tmp_dir: Path, limit: int = 3,
                   query: str | None = None,
                   prefix: str = "pixabay") -> list[Path]:
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        log("PIXABAY_API_KEY not set; using pollinations images")
        return []
    if query is None:
        if info.get("roblox_idea") or "roblox" in str(info.get("category", "")).lower():
            query = info.get("visual_query") or "roblox neon 3d gaming"
        else:
            query = " ".join((info.get("keywords") or [])[:2]) or "nature"
    params = {
        "key": api_key,
        "q": query,
        "video_type": "film",
        "orientation": "vertical",
        "safesearch": "true",
        "per_page": 30,
        "order": "popular",
    }
    try:
        resp = requests.get("https://pixabay.com/api/videos/", params=params,
                            timeout=25, headers={"User-Agent": "ShortsFactory/1.0"})
        if resp.status_code == 429:
            log("Pixabay rate limit reached; falling back to images")
            return []
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
    except Exception as exc:  # noqa: BLE001
        log(f"Pixabay request failed: {exc}; falling back to images")
        return []

    urls: list[str] = []
    for hit in hits:
        videos = hit.get("videos") or {}
        for size in ("large", "medium", "small", "tiny"):
            variant = videos.get(size) or {}
            url = variant.get("url")
            if url:
                urls.append(url)
                break
        if len(urls) >= limit * 2:
            break

    clips: list[Path] = []
    for index, url in enumerate(urls):
        if len(clips) >= limit:
            break
        target = tmp_dir / f"{prefix}_{index}.mp4"
        try:
            _download(url, target, timeout=90)
            clips.append(target)
        except Exception as exc:  # noqa: BLE001
            log(f"clip download failed ({url[:60]}...): {exc}")
    if clips:
        log(f"downloaded {len(clips)} Pixabay vertical clips for {query!r}")
    else:
        log("no usable Pixabay clips; falling back to images")
    return clips


def _pixabay_clips_parkour(info: dict[str, Any], tmp_dir: Path, limit: int = 2) -> list[Path]:
    """Optional: grab 1-2 short parkour/obby clips from Pixabay if key is set."""
    return _pixabay_clips(info, tmp_dir, limit=limit,
                          query=ROBLOX_PARKOUR_QUERY, prefix="pixabay_parkour")


def _pollinations_prompts_6_8(info: dict[str, Any], count: int = 7) -> list:
    """Generate 6-8 pollinations prompts for vertical 3D blocky Roblox scenes."""
    subject = str(info.get("subject") or "a Roblox storytime").strip()
    keywords = ", ".join(info.get("keywords") or [])
    theme = ", ".join(p for p in (subject, keywords) if p)
    if not theme:
        theme = "a Roblox storytime"

    base = ("vibrant 3D blocky avatar adventure scene, neon lighting, "
            "digital art, vertical 9:16, smooth slow-zoom")
    scenes = [
        "bright blocky game world, glowing neon signs, playful 3D characters",
        "3D avatar on a tall obstacle course, purple and cyan neon sky",
        "bold low-poly game landscape, glowing coins and portals, 3D render",
        "floating island with Roblox-style trees, misty morning, vertical",
        "dark alley with neon signs, rainy atmosphere, 3D blocky style",
        "sunset over blocky city, long shadows, 9:16 composition",
        "mysterious cave with glowing runes, vertical 9:16",
    ]
    return [f"{base}, {scenes[i % len(scenes)]}, no text, no watermark"
            for i in range(count)]


def _pollinations_images_6_8(info: dict[str, Any], tmp_dir: Path, count: int = 7) -> list:
    """Generate 6-8 pollinations images for vertical 3D blocky Roblox scenes."""
    images: list[Path] = []

    def fetch(prompt: str, index: int) -> Path:
        seed = random.randint(1, 9_999_999)
        url = (f"{POLLINATIONS}{quote(prompt)}?width={W}&height={H}"
               f"&nologo=true&seed={seed}&model=flux")
        target = tmp_dir / f"pollinations_{index}.jpg"
        _download(url, target, timeout=120, max_bytes=20_000_000)
        # Drop the bottom strip: some responses add a small service watermark.
        try:
            from PIL import Image

            with Image.open(target) as img:
                img.crop((0, 0, img.width, int(img.height * 0.94))).save(target, quality=95)
        except Exception:  # noqa: BLE001 - never fail the render over a crop
            pass
        return target

    prompts = _pollinations_prompts_6_8(info, count)
    with ThreadPoolExecutor(max_workers=min(4, count)) as pool:
        futures = [pool.submit(fetch, prompt, i) for i, prompt in enumerate(prompts)]
        for i, future in enumerate(futures):
            try:
                images.append(future.result())
            except Exception as exc:  # noqa: BLE001
                log(f"pollinations image {i} failed: {exc}")
    if images:
        log(f"generated {len(images)} vertical fallback images")
    return images


def _synthetic_image(subject: str, destination: Path) -> Path:
    """Last-resort background so a render never depends on the network."""
    from PIL import Image, ImageDraw, ImageFilter

    random.seed(subject or "shorts")
    base = Image.new("RGB", (W, H), (12, 16, 32))
    draw = ImageDraw.Draw(base)
    palette = [(18, 32, 64), (40, 18, 70), (8, 48, 54), (62, 26, 40)]
    for _ in range(26):
        radius = random.randint(120, 520)
        cx, cy = random.randint(-100, W + 100), random.randint(-100, H + 100)
        color = random.choice(palette)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=color)
    base = base.filter(ImageFilter.GaussianBlur(radius=70))
    base.save(destination, quality=92)
    return destination


# --------------------------------------------------------------------------
# Background render
# --------------------------------------------------------------------------
def _normalize_video(source: Path, destination: Path, seconds: float) -> None:
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
          f"crop={W}:{H},fps={FPS},format=yuv420p")
    _run_ffmpeg(["-stream_loop", "-1", "-i", str(source), "-t", f"{seconds:.3f}",
                 "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "24", str(destination)])


def _zoom_image(source: Path, destination: Path, seconds: float, zoom_in: bool = True) -> None:
    frames = max(2, int(round(seconds * FPS)))
    if zoom_in:
        zoom = f"min(1+0.10*on/{frames},1.10)"
    else:
        zoom = f"max(1.10-0.10*on/{frames},1.00)"
    scaled_w, scaled_h = int(W * 1.25), int(H * 1.25)
    vf = (
        f"scale={scaled_w}:{scaled_h}:force_original_aspect_ratio=increase,"
        f"crop={scaled_w}:{scaled_h},"
        f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={W}x{H}:fps={FPS},format=yuv420p"
    )
    _run_ffmpeg(["-i", str(source), "-vf", vf, "-frames:v", str(frames),
                 "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                 str(destination)])


def build_background(info: dict[str, Any], tmp_dir: Path, duration: float) -> Path:
    # Try parkour clips first if Pixabay key is set
    parkour_clips = _pixabay_clips_parkour(info, tmp_dir)
    if parkour_clips:
        # use parkour clips normalized to segment length
        segments: list[Path] = []
        segment_seconds = duration / len(parkour_clips) + 0.5
        for index, path in enumerate(parkour_clips):
            target = tmp_dir / f"segment_{index}.mp4"
            try:
                _normalize_video(path, target, segment_seconds)
                segments.append(target)
            except Exception as exc:
                log(f"parkour segment {index} normalize failed: {exc}")
        if segments:
            list_file = tmp_dir / "concat.txt"
            list_file.write_text("".join(f"file '{segment.as_posix()}'\n" for segment in segments),
                                 encoding="utf-8")
            concat_path = tmp_dir / "background_concat.mp4"
            _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy",
                         str(concat_path)])
            final_bg = tmp_dir / "background.mp4"
            _run_ffmpeg(["-stream_loop", "-1", "-i", str(concat_path), "-t", f"{duration + 0.5:.3f}",
                         "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                         str(final_bg)])
            return final_bg

    # fall back to pollinations 6-8 images with slow-zoom
    images = _pollinations_images_6_8(info, tmp_dir)
    backgrounds: list[Path] = []
    if images:
        backgrounds = [("image", path) for path in images[:7]]

    # segment length used when background images are the source
    segments: list[Path] = []
    # segment length used when background images are the source
    if backgrounds:
        segment_seconds = duration / len(backgrounds) + 1.25
        for index, (kind, path) in enumerate(backgrounds):
            target = tmp_dir / f"segment_{index}.mp4"
            try:
                _zoom_image(path, target, segment_seconds, zoom_in=(index % 2 == 0))
                segments.append(target)
            except Exception as exc:
                log(f"background segment {index} failed: {exc}")

    if not segments:
        fallback = _synthetic_image(str(info.get("subject", "")), tmp_dir / "synthetic.jpg")
        target = tmp_dir / "segment_0.mp4"
        _zoom_image(fallback, target, duration + 1.0)
        segments = [target]

    if not segments:
        fallback = _synthetic_image(str(info.get("subject", "")), tmp_dir / "synthetic.jpg")
        target = tmp_dir / "segment_0.mp4"
        _zoom_image(fallback, target, duration + 1.0)
        segments = [target]

    list_file = tmp_dir / "concat.txt"
    list_file.write_text("".join(f"file '{segment.as_posix()}'\n" for segment in segments),
                         encoding="utf-8")
    concat_path = tmp_dir / "background_concat.mp4"
    _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy",
                 str(concat_path)])

    if len(segments) == 1 and segments[0].stat().st_size > 0:
        from moviepy import VideoFileClip
        try:
            if VideoFileClip(str(segments[0])).duration >= duration:
                return segments[0]
        except Exception:
            pass

    final_bg = tmp_dir / "background.mp4"
    _run_ffmpeg(["-stream_loop", "-1", "-i", str(concat_path), "-t", f"{duration + 0.5:.3f}",
                 "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                 str(final_bg)])
    return final_bg


# --------------------------------------------------------------------------
# Captions
# --------------------------------------------------------------------------
def _font_path() -> str:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            return str(candidate)
    return ""


def _wrap(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _fit_caption(text: str, max_width: int = 920, max_lines: int = 4,
                 start_size: int = 100) -> tuple[Any, list[str], Any]:
    from PIL import Image, ImageDraw, ImageFont

    draw = ImageDraw.Draw(Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    font_path = _font_path()
    for size in range(start_size, 44, -6):
        font = (ImageFont.truetype(font_path, size) if font_path
                else ImageFont.load_default(size=size))
        lines = _wrap(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines, draw
    font = (ImageFont.truetype(font_path, 48) if font_path
            else ImageFont.load_default(size=48))
    return font, _wrap(draw, text, font, max_width), draw


def render_caption_png(text: str, destination: Path, large: bool = False) -> Path:
    from PIL import Image, ImageDraw

    text = re.sub(r"\s+", " ", text).strip().upper()
    font, lines, _ = _fit_caption(
        text,
        max_width=960 if large else 900,
        max_lines=5 if large else 4,
        start_size=112 if large else 96,
    )
    size = getattr(font, "size", 80) or 80
    line_height = int(size * 1.18)
    block_height = line_height * len(lines)
    center_y = int(H * 0.56) if not large else int(H * 0.52)
    top = center_y - block_height // 2

    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    stroke = max(8, size // 8)
    for index, line in enumerate(lines):
        y = top + index * line_height + line_height // 2
        draw.text((W // 2, y), line, font=font, anchor="mm", fill=(255, 255, 255, 255),
                  stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    image.save(destination, "PNG")
    return destination


def caption_timeline(script: str, hook: str, duration: float) -> list[dict[str, Any]]:
    """Split the voiceover into short captions with proportional timings."""
    words = script.split()
    if not words:
        return [{"text": hook, "start": 0.0, "end": duration, "large": True}]

    total_chars = sum(len(word) + 1 for word in words)
    cursor_chars = 0
    entries: list[dict[str, Any]] = []

    hook_words = hook.split()
    if hook_words and words[:len(hook_words)] == hook_words:
        hook_chars = sum(len(word) + 1 for word in hook_words)
        hook_end = duration * hook_chars / total_chars
        entries.append({"text": hook, "start": 0.0,
                        "end": max(1.8, hook_end), "large": True})
        cursor_chars = hook_chars
        body_words = words[len(hook_words):]
    else:
        body_words = words

    chunk: list[str] = []
    chunk_chars = 0
    for word in body_words:
        chunk.append(word)
        chunk_chars += len(word) + 1
        clean = word.rstrip("\"'").strip()
        if len(chunk) >= 4 or (len(chunk) >= 2 and any(clean.endswith(p) for p in ".!?,:;")):
            start = duration * cursor_chars / total_chars
            end = duration * (cursor_chars + chunk_chars) / total_chars
            entries.append({"text": " ".join(chunk), "start": start,
                            "end": end, "large": False})
            cursor_chars += chunk_chars
            chunk = []
            chunk_chars = 0
    if chunk:
        start = duration * cursor_chars / total_chars
        entries.append({"text": " ".join(chunk), "start": start,
                        "end": duration, "large": False})

    for entry in entries:
        entry["start"] = max(0.0, float(entry["start"]))
        entry["end"] = max(entry["start"] + 0.35, min(duration, float(entry["end"])))
    return entries


# --------------------------------------------------------------------------
# Render
# --------------------------------------------------------------------------
def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def produce(script: dict[str, Any], output_dir: Path | None = None) -> dict[str, Any]:
    """Render one Short and return its metadata."""
    output_dir = output_dir or OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = _timestamp()
    tmp_dir = output_dir / f"tmp_{stamp}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    text = str(script.get("script") or "").strip()
    hook = str(script.get("hook") or text.split(".")[0]).strip()
    if not text:
        raise ValueError("script text is empty")

    audio_path = tmp_dir / "voiceover.mp3"
    make_voiceover(text, audio_path)
    duration = audio_duration(audio_path)
    if duration <= 0:
        raise RuntimeError("voiceover has zero duration")

    # Safety: keep the Short comfortably under 60 seconds.
    if duration > MAX_RENDER_SECONDS:
        from moviepy import AudioFileClip

        speed = duration / (MAX_RENDER_SECONDS - 2)
        clip = AudioFileClip(str(audio_path)).with_speed_scaled(speed)
        adjusted = tmp_dir / "voiceover_fast.mp3"
        clip.write_audiofile(str(adjusted), logger=None)
        clip.close()
        audio_path = adjusted
        duration = audio_duration(audio_path)
    log(f"voiceover duration: {duration:.2f}s")

    background = build_background(script, tmp_dir, duration)

    captions = caption_timeline(text, hook, duration)
    caption_files: list[tuple[Path, dict[str, Any]]] = []
    for index, entry in enumerate(captions):
        png = tmp_dir / f"caption_{index:03d}.png"
        render_caption_png(entry["text"], png, large=bool(entry["large"]))
        caption_files.append((png, entry))

    path = output_dir / f"short_{stamp}.mp4"
    counter = 1
    while path.exists():
        path = output_dir / f"short_{stamp}_{counter}.mp4"
        counter += 1

    from moviepy import AudioFileClip, CompositeVideoClip, ImageClip, VideoFileClip

    audio = AudioFileClip(str(audio_path))
    background_clip = VideoFileClip(str(background), audio=False).with_duration(duration)
    overlays = [
        ImageClip(str(png)).with_start(entry["start"])
        .with_duration(max(0.35, entry["end"] - entry["start"]))
        .with_position((0, 0))
        for png, entry in caption_files
    ]

    final = CompositeVideoClip([background_clip, *overlays], size=(W, H))
    final = final.with_duration(duration).with_audio(audio)

    log(f"rendering {path.name} with {len(overlays)} caption overlays ...")
    final.write_videofile(
        str(path),
        fps=FPS,
        codec="libx264",
        audio_codec="aac",
        audio_bitrate="128k",
        preset="veryfast",
        threads=4,
        logger=None,
        ffmpeg_params=["-crf", "25", "-pix_fmt", "yuv420p",
                       "-movflags", "+faststart", "-profile:v", "high"],
    )
    final.close()
    background_clip.close()
    audio.close()

    meta = {
        "key": script.get("key", ""),
        "topic": script.get("topic", ""),
        "title": script.get("title", ""),
        "hook": hook,
        "script": text,
        "category": script.get("category", ""),
        "tags": script.get("tags", []),
        "description": script.get("description", ""),
        "video": path.name,
        "duration": round(duration, 2),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    (output_dir / f"{path.stem}.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    shutil.rmtree(tmp_dir, ignore_errors=True)
    size_mb = path.stat().st_size / (1024 * 1024)
    log(f"rendered {path.name} ({size_mb:.1f} MB, {duration:.1f}s)")
    return meta


if __name__ == "__main__":
    demo = {
        "key": "demo|truth|v0",
        "topic": "Your brain uses 20 percent of your body's energy",
        "category": "mind-blowing facts",
        "keywords": ["brain", "energy"],
        "hook": "Nobody tells you this about your brain's energy use.",
        "script": (
            "Nobody tells you this about your brain's energy use. "
            "Here is the part that gets left out. It is only about 2 percent "
            "of your body weight. That tiny organ burns roughly 320 calories "
            "every day. Hard focus can drain your fuel faster than exercise. "
            "That is why skipping meals makes your thinking slow and fuzzy. "
            "That one detail is easy to check. Follow for one more fact tomorrow."
        ),
        "title": "Your Brain Uses 20 Percent of Your Body's Energy #Shorts",
        "tags": ["didyouknow", "facts", "brain", "science", "mindblown"],
        "description": "Follow for one new fact every day.\n\n#Shorts",
    }
    print(json.dumps(produce(demo), indent=2))
"