"""Agent 1 - Researcher.

Finds a fresh, high-retention viral topic for a YouTube Short.

Sources
-------
* ``data/idea_queue.json``: custom ideas from the dashboard. These always win.
* YouTube Shorts search for viral Roblox videos (no API key, no quota).
  See ``get_viral_roblox_topic`` for the search and detail chain.
* Google Trends daily RSS feed (live trending searches).
* Reddit r/todayilearned (live viral "did you know" facts).

Both live sources need network access and can fail. When they fail, the agent
uses its curated topic catalog and still returns a fresh topic. Live signals
bias the category choice and add trending tags.

No topic is ever repeated: every pick is written to data/history.json and the
unique key (subject + angle + variant) is checked before it is returned.
"""

from __future__ import annotations

import json
import os
import random
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from agents import roblox, status

ROBLOX_CATEGORY = roblox.ROBLOX_CATEGORY

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
HISTORY_PATH = DATA_DIR / "history.json"
USER_AGENT = "Mozilla/5.0 (compatible; ShortsFactory/1.0; +https://github.com)"
HTTP_TIMEOUT = 12

CATEGORIES = [
    "mind-blowing facts",
    "psychology secrets",
    "tech and AI breakthroughs",
    "life hacks",
]

STORYTIME_QUERIES = [
    "Roblox storytime #shorts",
    "in this town Roblox #shorts",
    "Roblox sad story #shorts",
    "Roblox twist story #shorts",
]

# Curated, checkable facts. Each entry has 3 facts and one "why it matters" line.
CATALOG: list[dict[str, Any]] = [
    # ---------------- mind-blowing facts ----------------
    {"subject": "Your brain uses 20 percent of your body's energy",
     "category": "mind-blowing facts", "keywords": ["brain", "energy", "science"],
     "facts": ["It is only about 2 percent of your body weight.",
               "That tiny organ burns roughly 320 calories every day.",
               "Hard focus can drain your fuel faster than exercise."],
     "why": "That is why skipping meals makes your thinking slow and fuzzy."},
    {"subject": "Honey never spoils",
     "category": "mind-blowing facts", "keywords": ["honey", "food", "history"],
     "facts": ["Archaeologists found 3,000-year-old honey that was still edible.",
               "Low water and high acidity stop bacteria from growing.",
               "A sealed jar can stay safe for decades."],
     "why": "It is one of the few foods that outlives the people who made it."},
    {"subject": "A day on Venus is longer than its year",
     "category": "mind-blowing facts", "keywords": ["venus", "space", "planets"],
     "facts": ["Venus spins once every 243 Earth days.",
               "It orbits the Sun in only 225 days.",
               "Its clouds are made of acid, not water."],
     "why": "On Venus, a birthday happens before the day is over."},
    {"subject": "Octopuses have three hearts",
     "category": "mind-blowing facts", "keywords": ["octopus", "ocean", "animals"],
     "facts": ["Two hearts pump blood to the gills.",
               "The third heart serves the rest of the body.",
               "That main heart stops when the octopus swims, so it prefers to crawl."],
     "why": "Swimming literally tires them out, and crawling keeps them alive."},
    {"subject": "Bananas are berries but strawberries are not",
     "category": "mind-blowing facts", "keywords": ["fruit", "botany", "food"],
     "facts": ["A berry must grow from one flower with one ovary.",
               "Bananas follow that rule, and strawberries do not.",
               "Kitchens and botanists use completely different definitions."],
     "why": "Half of the fruit names you know are scientifically wrong."},
    {"subject": "Your body builds millions of new cells every second",
     "category": "mind-blowing facts", "keywords": ["cells", "body", "biology"],
     "facts": ["Your stomach lining replaces itself every few days.",
               "Red blood cells live for about 120 days.",
               "Old cells are shut down in a controlled way, not just dropped."],
     "why": "You are not the same body you had a few years ago."},
    {"subject": "Sound cannot travel through space",
     "category": "mind-blowing facts", "keywords": ["space", "sound", "physics"],
     "facts": ["Space is almost a perfect vacuum.",
               "Sound needs particles to carry its vibrations.",
               "Astronauts talk by radio because shouting does nothing."],
     "why": "Every explosion you hear in a space movie is a lie."},
    {"subject": "Earth's atmosphere holds more water than all its rivers",
     "category": "mind-blowing facts", "keywords": ["water", "earth", "weather"],
     "facts": ["The atmosphere carries about 12,900 cubic kilometers of water.",
               "All the rivers on Earth hold far less than that.",
               "That water falls as rain and returns again and again."],
     "why": "The sky is a bigger reservoir than every river combined."},
    # ---------------- psychology secrets ----------------
    {"subject": "Your brain finishes sentences before you hear them",
     "category": "psychology secrets", "keywords": ["brain", "language", "psychology"],
     "facts": ["It predicts the next word from context and tone.",
               "That prediction saves a huge amount of energy.",
               "A surprise word forces your brain to stop and reset."],
     "why": "That is why a misheard sentence feels like a small jolt."},
    {"subject": "You remember the end of an experience more than the middle",
     "category": "psychology secrets", "keywords": ["memory", "psychology", "mind"],
     "facts": ["Researchers call it the peak-end rule.",
               "A strong ending can rescue a boring event.",
               "Doctors use this to change how patients recall pain."],
     "why": "How something ends can matter more than how good it was."},
    {"subject": "Silence makes people reveal more",
     "category": "psychology secrets", "keywords": ["silence", "communication", "psychology"],
     "facts": ["A pause feels uncomfortable to most people.",
               "They fill it with extra detail and honest answers.",
               "Skilled negotiators use silence on purpose."],
     "why": "The person who can sit in silence often learns the most."},
    {"subject": "Your confidence grows faster than your skill",
     "category": "psychology secrets", "keywords": ["confidence", "learning", "psychology"],
     "facts": ["This is the Dunning-Kruger effect.",
               "Beginners often rate themselves far too high.",
               "Real feedback is what closes the gap."],
     "why": "Feeling certain is not the same as being correct."},
    {"subject": "You make better choices with fewer options",
     "category": "psychology secrets", "keywords": ["choices", "decisions", "psychology"],
     "facts": ["Too many options cause analysis paralysis.",
               "Choice overload lowers satisfaction, even after you pick.",
               "Three strong options usually beat thirty weak ones."],
     "why": "More choice feels like freedom but often brings regret."},
    {"subject": "Naming an emotion reduces its power",
     "category": "psychology secrets", "keywords": ["emotions", "mindfulness", "brain"],
     "facts": ["Psychologists call it affect labeling.",
               "Words turn a vague feeling into a concrete object.",
               "Brain scans show a calmer response after you name it."],
     "why": "Saying 'I am anxious' can lower the anxiety in seconds."},
    {"subject": "You are more creative when you are slightly bored",
     "category": "psychology secrets", "keywords": ["creativity", "boredom", "brain"],
     "facts": ["Boredom lets your mind wander freely.",
               "Wandering connects ideas that seemed unrelated.",
               "Constant scrolling blocks that process completely."],
     "why": "Your best idea may arrive in the most boring minute."},
    {"subject": "People like you more when you ask them for help",
     "category": "psychology secrets", "keywords": ["help", "relationships", "psychology"],
     "facts": ["It is called the Franklin effect.",
               "A small favor creates a real bond.",
               "The helper justifies the effort by liking you more."],
     "why": "Asking for a small favor can build trust faster than giving one."},
    # ---------------- tech and AI ----------------
    {"subject": "AI can now predict protein shapes in minutes",
     "category": "tech and AI breakthroughs", "keywords": ["ai", "protein", "science"],
     "facts": ["AlphaFold solved a problem that stood for 50 years.",
               "It predicts 3D shapes from a simple amino acid list.",
               "Researchers use it to design new medicines."],
     "why": "Work that took a lifetime now takes a coffee break."},
    {"subject": "AI can clone a voice from three seconds of audio",
     "category": "tech and AI breakthroughs", "keywords": ["ai", "voice", "scams"],
     "facts": ["Modern models learn tone and rhythm almost instantly.",
               "Scammers use this to fake emergency calls.",
               "Voice verification alone is becoming weaker."],
     "why": "A familiar voice on the phone is no longer proof of identity."},
    {"subject": "Your phone's AI reads more than you think",
     "category": "tech and AI breakthroughs", "keywords": ["ai", "privacy", "phones"],
     "facts": ["It reads text inside your photos.",
               "It groups faces, places and events without asking.",
               "You can limit most of this inside your settings."],
     "why": "Convenience always has a privacy price, and you can lower it."},
    {"subject": "Quantum computers could break today's encryption",
     "category": "tech and AI breakthroughs", "keywords": ["quantum", "security", "encryption"],
     "facts": ["Shor's algorithm can factor huge numbers fast.",
               "That defeats the public keys that protect the internet.",
               "New post-quantum standards already exist."],
     "why": "Your private data could be harvested now and opened later."},
    {"subject": "AI writes code faster than most humans can review it",
     "category": "tech and AI breakthroughs", "keywords": ["ai", "code", "software"],
     "facts": ["Models produce working code in seconds.",
               "Human review is now the slowest step.",
               "Teams rely on automated tests to keep up."],
     "why": "The bottleneck moved from writing code to trusting it."},
    {"subject": "Robots learn new tasks by watching videos",
     "category": "tech and AI breakthroughs", "keywords": ["robots", "ai", "learning"],
     "facts": ["Imitation learning copies human motion from clips.",
               "One good demo can teach a simple task.",
               "Real-world errors still break most robots."],
     "why": "A robot can now learn your job by watching you do it once."},
    {"subject": "AI image detectors keep losing the race",
     "category": "tech and AI breakthroughs", "keywords": ["ai", "images", "deepfakes"],
     "facts": ["Image generators improve with every release.",
               "Detectors are always one step behind.",
               "Invisible watermarks are the newest defense."],
     "why": "Soon the only proof of a real photo may be its hidden signature."},
    {"subject": "Your smart speaker records more than your commands",
     "category": "tech and AI breakthroughs", "keywords": ["privacy", "tech", "smart-home"],
     "facts": ["Devices keep a short audio buffer at all times.",
               "Accidental triggers get stored in your account.",
               "You can review and delete that history today."],
     "why": "It listens for one word, but it keeps more than that."},
    # ---------------- life hacks ----------------
    {"subject": "The two-minute rule beats motivation",
     "category": "life hacks", "keywords": ["habits", "productivity", "focus"],
     "facts": ["If a task takes under two minutes, do it now.",
               "Small wins build the momentum to start bigger work.",
               "Big tasks shrink once you actually begin."],
     "why": "You do not need motivation when the first step is tiny."},
    {"subject": "Cold water on your face resets stress",
     "category": "life hacks", "keywords": ["stress", "health", "breathing"],
     "facts": ["It triggers the mammalian dive reflex.",
               "Your heart rate drops within seconds.",
               "The calm is brief, but it is real."],
     "why": "A ten-second splash can stop a panic spiral."},
    {"subject": "Writing tomorrow's task list before bed helps you sleep",
     "category": "life hacks", "keywords": ["sleep", "productivity", "habits"],
     "facts": ["A written list offloads open loops from your mind.",
               "Your brain stops rehearsing them at night.",
               "People fall asleep faster after a five-minute list."],
     "why": "A pen and paper can do what a phone keeps you awake for."},
    {"subject": "Put your phone across the room to wake up",
     "category": "life hacks", "keywords": ["sleep", "habits", "morning"],
     "facts": ["You must stand up to stop the alarm.",
               "Movement breaks the heaviness of sleep inertia.",
               "It also cuts late-night scrolling."],
     "why": "Two meters of distance can fix your whole morning."},
    {"subject": "Active recall beats rereading",
     "category": "life hacks", "keywords": ["learning", "memory", "study"],
     "facts": ["Testing yourself forces your brain to retrieve the answer.",
               "Errors show exactly where the gaps are.",
               "Spaced repeats lock the memory in for months."],
     "why": "One quiz is worth more than five calm rereads."},
    {"subject": "The 20-20-20 rule stops screen strain",
     "category": "life hacks", "keywords": ["eyes", "health", "screens"],
     "facts": ["Every 20 minutes, look 20 feet away for 20 seconds.",
               "This relaxes the muscles that focus your eyes.",
               "Dry eyes and headaches drop within a week."],
     "why": "Short breaks now prevent long-term eye pain later."},
    {"subject": "Meal prep works better with one base ingredient",
     "category": "life hacks", "keywords": ["food", "habits", "cooking"],
     "facts": ["Cook one protein and one grain in a big batch.",
               "Change the sauce and spice each day.",
               "You get variety with half the work."],
     "why": "Structure beats willpower when you are hungry and tired."},
    {"subject": "Keep a done list, not only a to-do list",
     "category": "life hacks", "keywords": ["productivity", "mindset", "motivation"],
     "facts": ["A done list shows visible progress.",
               "Progress protects motivation better than pressure.",
               "Review it before you plan tomorrow."],
     "why": "Seeing your wins changes how hard the next task feels."},
]

ANGLES: list[dict[str, str]] = [
    {"key": "truth",
     "hook": "Nobody tells you this: {subject_lower}.",
     "setup": "Here is the part that gets left out.",
     "reaction": "Most people learn this far too late.",
     "payoff": "Now you know why this matters. Follow for one more fact tomorrow."},
    {"key": "warning",
     "hook": "Most people get this wrong: {subject_lower}.",
     "setup": "The science says something very different.",
     "reaction": "That one detail changes everything.",
     "payoff": "Send this to someone who still has it wrong. Follow for a new fact daily."},
    {"key": "curiosity",
     "hook": "Your brain will break on this: {subject_lower}.",
     "setup": "It sounds fake until you check the research.",
     "reaction": "It gets stranger the closer you look.",
     "payoff": "Your brain will keep this one for years. Follow for more."},
    {"key": "question",
     "hook": "Here is something almost nobody questions: {subject_lower}.",
     "setup": "Most people never stop to check it.",
     "reaction": "The real answer is much more useful.",
     "payoff": "Now you can question it too. Follow for one fact every day."},
    {"key": "discovery",
     "hook": "Scientists just confirmed something wild: {subject_lower}.",
     "setup": "The details are stranger than the headline.",
     "reaction": "And the test results are very clear.",
     "payoff": "Save this video before you forget it. Follow for daily facts."},
    {"key": "countdown",
     "hook": "Three seconds. Here is a truth that changes everything: {subject_lower}.",
     "setup": "Ready? Here is the first detail.",
     "reaction": "Stay with me, because this next part is wild.",
     "payoff": "You just learned something most people never will. Follow for more."},
]

CATEGORY_TAGS = {
    "mind-blowing facts": ["didyouknow", "facts", "mindblown", "science", "amazingfacts"],
    "psychology secrets": ["psychology", "humanbehavior", "mindset", "brainfacts", "psychologyfacts"],
    "tech and AI breakthroughs": ["ai", "technology", "technews", "futuretech", "artificialintelligence"],
    "life hacks": ["lifehacks", "productivity", "selfimprovement", "habits", "tips"],
}

_TREND_CACHE: dict[str, Any] = {"ts": 0.0, "keywords": [], "titles": []}
_TREND_TTL = 1800


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80]


def log(message: str) -> None:
    print(f"[researcher] {message}", flush=True)


def load_history() -> dict[str, Any]:
    """Load history from disk. A missing or broken file gives a clean state."""
    default = {"version": 1, "topics": [], "uploads": {}}
    try:
        with HISTORY_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return default
        data.setdefault("version", 1)
        data.setdefault("topics", [])
        data.setdefault("uploads", {})
        if not isinstance(data["topics"], list):
            data["topics"] = []
        if not isinstance(data["uploads"], dict):
            data["uploads"] = {}
        return data
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def save_history(history: dict[str, Any]) -> None:
    """Write history atomically so a crash never leaves a broken JSON file."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(DATA_DIR), prefix=".history-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(history, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, HISTORY_PATH)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def used_keys(history: dict[str, Any] | None = None) -> set[str]:
    history = history or load_history()
    return {str(entry.get("key")) for entry in history["topics"] if entry.get("key")}


def uploads_today(history: dict[str, Any] | None = None) -> int:
    history = history or load_history()
    try:
        return int(history["uploads"].get(today_utc(), 0))
    except (TypeError, ValueError):
        return 0


def add_upload(count: int = 1) -> None:
    history = load_history()
    day = today_utc()
    try:
        current = int(history["uploads"].get(day, 0))
    except (TypeError, ValueError):
        current = 0
    history["uploads"][day] = current + count
    save_history(history)


def record_selection(topic: dict[str, Any]) -> dict[str, Any]:
    """Save a pick immediately so the same topic can never be picked twice."""
    history = load_history()
    entry = {
        "key": topic["key"],
        "topic": topic["subject"],
        "angle": topic.get("angle", ""),
        "category": topic.get("category", ""),
        "date": today_utc(),
        "selected_at": _now_iso(),
        "status": "selected",
    }
    inspiration = topic.get("inspiration") or {}
    if inspiration.get("video_id"):
        entry["inspiration_id"] = inspiration["video_id"]
        entry["inspiration_url"] = inspiration.get("url", "")
        entry["inspiration_views"] = inspiration.get("views", 0)
    history["topics"].append(entry)
    save_history(history)
    return entry


def update_topic(key: str, **fields: Any) -> None:
    """Update the newest history entry for a topic key."""
    history = load_history()
    for entry in reversed(history["topics"]):
        if entry.get("key") == key:
            entry.update(fields)
            save_history(history)
            return
    history["topics"].append({"key": key, "date": today_utc(), **fields})
    save_history(history)


def _fetch_google_trends(session: requests.Session) -> list[str]:
    url = "https://trends.google.com/trending/rss?geo=US"
    resp = session.get(url, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    titles: list[str] = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if title:
            titles.append(title)
    return titles[:15]


def _fetch_reddit_til(session: requests.Session) -> list[str]:
    url = "https://www.reddit.com/r/todayilearned/top.json"
    resp = session.get(url, params={"t": "day", "limit": 25, "raw_json": 1},
                      headers={"User-Agent": USER_AGENT}, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    children = resp.json().get("data", {}).get("children", [])
    titles: list[str] = []
    for child in children:
        title = str(child.get("data", {}).get("title", "")).strip()
        title = re.sub(r"^TIL (that )?", "", title, flags=re.IGNORECASE).strip()
        if title:
            titles.append(title)
    return titles[:15]


def fetch_trending_signals(max_age: float = _TREND_TTL) -> dict[str, Any]:
    """Fetch live trending signals. Failures are normal and never fatal."""
    cached_at = float(_TREND_CACHE.get("ts") or 0)
    if cached_at and (datetime.now(timezone.utc).timestamp() - cached_at) < max_age:
        return _TREND_CACHE

    titles: list[str] = []
    sources: list[str] = []
    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*"})
        for name, fetcher in (("google-trends", _fetch_google_trends),
                              ("reddit-todayilearned", _fetch_reddit_til)):
            try:
                found = fetcher(session)
                if found:
                    titles.extend(found)
                    sources.append(name)
            except Exception as exc:  # noqa: BLE001 - live source, best effort
                log(f"live source {name} unavailable: {exc}")

    stop = {"the", "and", "for", "with", "that", "this", "from", "your", "you",
            "are", "was", "has", "have", "how", "why", "what", "his", "her", "its",
            "not", "but", "all", "can", "will", "just", "new", "now", "one"}
    keywords: list[str] = []
    for title in titles:
        for word in re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", title):
            low = word.lower().strip("-")
            if low not in stop and low not in keywords:
                keywords.append(low)
    keywords = keywords[:40]
    _TREND_CACHE.update({"ts": datetime.now(timezone.utc).timestamp(),
                         "keywords": keywords, "titles": titles[:30],
                         "sources": sources})
    log(f"trending signals: {len(titles)} live headlines from {sources or 'none'}")
    return _TREND_CACHE


def _make_topic(entry: dict[str, Any], angle: dict[str, str],
                variant: int = 0) -> dict[str, Any]:
    subject = entry["subject"].strip().rstrip(".")
    subject_lower = subject[0].lower() + subject[1:] if subject else subject
    category = entry["category"]
    fmt = {"subject": subject, "subject_lower": subject_lower, "category": category}
    hook = angle["hook"].format(**fmt)
    if variant:
        hook = f"Part {variant}. {hook}"
    key = f"{_slug(subject)}|{angle['key']}|v{variant}"
    return {
        "key": key,
        "subject": subject,
        "angle": angle["key"],
        "category": category,
        "keywords": list(entry["keywords"]),
        "facts": list(entry["facts"]),
        "why": entry["why"],
        "hook": hook,
        "setup": angle["setup"].format(**fmt),
        "reaction": angle["reaction"].format(**fmt),
        "payoff": angle["payoff"].format(**fmt),
    }


IDEA_CATEGORY_HINTS = (
    ("tech and AI breakthroughs", ("ai", "robot", "tech", "quantum", "code",
                                   "phone", "computer", "internet", "software")),
    ("psychology secrets", ("brain", "psych", "mind", "memory", "emotion",
                            "habit", "stress", "confidence", "fear")),
    ("life hacks", ("hack", "productiv", "sleep", "food", "study", "work",
                    "money", "routine", "morning", "health")),
)


def _hint_matches(low: str, word: str) -> bool:
    """Match a category hint. Short words like 'ai' need word boundaries."""
    if len(word) <= 3:
        return re.search(rf"\b{re.escape(word)}\b", low) is not None
    return word in low


def _idea_topic(idea: str, used: set[str]) -> dict[str, Any]:
    """Turn a custom idea from the dashboard into a normal topic dict."""
    subject = " ".join(idea.split()).strip().rstrip(".")[:110]
    low = subject.lower()
    category = "mind-blowing facts"
    for name, words in IDEA_CATEGORY_HINTS:
        if any(_hint_matches(low, word) for word in words):
            category = name
            break

    keywords = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", subject)][:4] or ["facts"]
    subject_lower = subject[0].lower() + subject[1:] if subject else subject
    base = f"custom|{_slug(subject)}"
    key = f"{base}|v0"
    variant = 0
    while key in used and variant < 20:
        variant += 1
        key = f"{base}|v{variant}"

    return {
        "key": key,
        "subject": subject,
        "angle": "custom",
        "category": category,
        "keywords": keywords,
        "facts": [f"{subject}.",
                  "The small details decide the result.",
                  "Once you see it, it is hard to ignore."],
        "why": "It gives you a new way to look at something you see every day.",
        "hook": f"Nobody tells you this: {subject_lower}.",
        "setup": "Here is the part that gets left out.",
        "reaction": "Most people learn this far too late.",
        "payoff": "Follow for one more idea like this tomorrow.",
        "custom_idea": True,
    }


def get_viral_roblox_topic(history: dict[str, Any] | None = None,
                           second_pass: bool = False) -> dict[str, Any] | None:
    """Find a viral Roblox Short and turn its concept into a fresh topic.

    Videos and topics already adapted are skipped, so the same inspiration
    video is never used twice. Returns None when the hunt finds nothing.
    """
    history = history or load_history()
    used_ids = {str(e.get("inspiration_id")) for e in history["topics"]
                if e.get("inspiration_id")}
    used_topics = {_slug(str(e.get("topic", ""))) for e in history["topics"]}

    try:
        rows = roblox.candidates()
    except Exception as exc:  # noqa: BLE001 - a blocked search never stops the run
        log(f"Roblox hunt failed: {exc}")
        return None

    for row in rows:
        premise = roblox._clean_title(row["title"])
        if row["video_id"] in used_ids or _slug(premise) in used_topics:
            continue
        details = roblox.details(row["video_id"])
        topic = roblox._topic(row, details)
        if second_pass:
            topic["key"] = f"{topic['key']}|v1"
        if topic["key"] in used_keys(history):
            continue
        log(f"Roblox inspiration: {row['title'][:60]} "
            f"({row.get('views_text') or row.get('views')} from {row.get('query')})")
        return topic
    log("no unused viral Roblox Short found; using the topic catalog")
    return None


def _ytdlp_search_storytime(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Search YouTube with yt-dlp for storytime Shorts."""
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
        log(f"yt-dlp storytime search failed for {query!r}: {str(exc).splitlines()[0][:110]}")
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
    log(f"yt-dlp storytime search returned {len(rows)} result(s) for {query!r}")
    return rows


def _storytime_candidates(history: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Collect storytime Shorts from every query, skip used video IDs."""
    history = history or load_history()
    used_ids = {str(e.get("inspiration_id")) for e in history["topics"]
                if e.get("inspiration_id")}
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for query in STORYTIME_QUERIES:
        found = _ytdlp_search_storytime(query)
        if not found:
            # Fall back to the plain YouTube page search when yt-dlp is blocked.
            try:
                session = roblox._session()
                found = []
                for sp in (roblox.SHORTS_FILTER, roblox.SHORTS_VIEW_FILTER):
                    try:
                        found += roblox.search_shorts(session, query, sp)
                    except Exception as exc:  # noqa: BLE001 - best effort
                        log(f"YouTube page search failed for {query!r}: {exc}")
            except Exception as exc:  # noqa: BLE001 - best effort
                log(f"YouTube page search setup failed for {query!r}: {exc}")
                found = []
        for row in found:
            if row["video_id"] in used_ids or row["video_id"] in seen:
                continue
            if row["views"] < 1000:
                continue
            seen.add(row["video_id"])
            rows.append(row)
    return rows


def get_storytime_topic(history: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Find a viral Roblox storytime Short and turn its concept into a fresh topic.

    Uses STORYTIME_QUERIES sorted by view count. Skips any video ID already
    in data/history.json. Returns None when the hunt finds nothing.
    """
    try:
        rows = _storytime_candidates(history)
    except Exception as exc:  # noqa: BLE001 - a blocked search never stops the run
        log(f"Storytime hunt failed: {exc}")
        return None

    # Sort by view count, highest first
    rows.sort(key=lambda r: r.get("views", 0), reverse=True)
    for row in rows:
        details = roblox.details(row["video_id"])
        topic = roblox._topic(row, details)
        if topic["key"] in used_keys(history):
            continue
        log(f"Storytime inspiration: {row['title'][:60]} "
            f"({row.get('views_text') or row.get('views')} from {row.get('query')})")
        transcript = (details.get("transcript") or "").strip()
        rule = topic.get("world_rule") or topic.get("subject") or ""
        topic.update({
            "roblox_storytime": True,
            "world_rule": rule,
            "transcript": transcript[:4000],
            "category": "roblox storytime",
        })
        return topic
    log("no unused storytime Short found; using the topic catalog")
    return None


def get_fresh_topic() -> dict[str, Any]:
    """Return a never-used topic and write it to history.

    A custom idea from data/idea_queue.json always wins. The oldest idea is
    removed from the queue and saved again, so it is never used twice.
    """
    history = load_history()
    used = used_keys(history)

    idea = status.pop_idea()
    if idea:
        chosen = _idea_topic(idea, used)
        trends = fetch_trending_signals()
        chosen["trending_tags"] = []
        chosen["trending_headlines"] = trends.get("titles", [])[:3]
        chosen["date"] = today_utc()
        record_selection(chosen)
        status.write(current_agent="Researcher", current_topic=chosen["subject"])
        log(f"custom topic: {chosen['subject']} (category={chosen['category']})")
        return chosen

    storytime = get_storytime_topic(history)
    if storytime:
        record_selection(storytime)
        status.write(current_agent="Researcher",
                     current_topic=storytime["subject"])
        log(f"roblox storytime topic: {storytime['subject']} "
            f"(from {storytime['inspiration']['url']})")
        return storytime

    viral = get_viral_roblox_topic(history)
    if viral:
        record_selection(viral)
        status.write(current_agent="Researcher", current_topic=viral["subject"])
        log(f"roblox remix topic: {viral['subject']} "
            f"(from {viral['inspiration']['url']})")
        return viral

    recent_categories = [e.get("category") for e in history["topics"][-6:]]

    candidates = [_make_topic(entry, angle)
                  for entry in CATALOG for angle in ANGLES]
    random.shuffle(candidates)
    # Prefer categories that were not used in the last few picks.
    candidates.sort(key=lambda c: recent_categories.count(c["category"]))

    chosen = next((c for c in candidates if c["key"] not in used), None)

    if chosen is None:
        log("catalog angles exhausted, switching to variant topics")
        for variant in range(2, 40):
            for entry in CATALOG:
                for angle in ANGLES:
                    candidate = _make_topic(entry, angle, variant=variant)
                    if candidate["key"] not in used:
                        chosen = candidate
                        break
                if chosen:
                    break
            if chosen:
                break

    if chosen is None:
        raise RuntimeError("no unused topic left in the catalog")

    trends = fetch_trending_signals()
    subject_words = set(re.findall(r"[a-z0-9]+", chosen["subject"].lower()))
    topic_words = set(chosen.get("keywords") or []) | subject_words
    # Only use live trend words that are already a real topic keyword.
    related = [k for k in trends.get("keywords", [])
               if len(k) >= 4 and k in topic_words]
    chosen["trending_tags"] = related[:2]
    chosen["trending_headlines"] = trends.get("titles", [])[:3]
    chosen["date"] = today_utc()

    record_selection(chosen)
    log(f"fresh topic: {chosen['subject']} (angle={chosen['angle']}, "
        f"category={chosen['category']})")
    return chosen


if __name__ == "__main__":
    print(json.dumps(get_fresh_topic(), indent=2))"}