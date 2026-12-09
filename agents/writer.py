"""Agent 2 - Writer.

Turns a researched Roblox storytime topic into a 75-110 second (190-260 word)
vertical Short script with a world-rule hook, escalating stakes, and a
shocking twist.

Output contract
---------------
* ``hook``             : the first 3 seconds, one sentence introducing the
  world rule or mystery.
* ``script``           : the full voiceover, 190-260 words (75-110 seconds).
* ``title``            : an SEO title ending with ``#shorts``.
* ``tags``             : exactly 5 trending Roblox / storytime tags.
* ``description``      : ready for the YouTube upload payload.
"""

from __future__ import annotations

import json
import re
from typing import Any

# ---- Roblox storytime specific constants ----
STORYTIME_TAGS = ["roblox", "storytime", "gaming", "shorts", "mystery"]
STORYTIME_RESERVED = {"roblox", "storytime", "gaming", "shorts", "viral", "trending"}
STORYTIME_OPENERS = [
    "In this town, ",
    "The rule in this town is, ",
    "Nobody talks about the time when, ",
    "If you ever go to this town, ",
]
STORYTYIME_OPENERS = STORYTIME_OPENERS  # backwards-compatible alias
STORYTIME_ENDINGS = [
    " - The Truth Comes Out",
    " - You Never Knew",
    " - The Rule Flips",
    " - The Shadow Grows",
]
STORYTYIME_ENDINGS = STORYTIME_ENDINGS  # backwards-compatible alias
STORYTIME_TWISTS = [
    "And then the truth came out, and nobody in town could pretend it never happened.",
]
# Varied escalation sentences used to reach the 190-260 word target without
# repeating one phrase. Each is a complete sentence.
STORYTIME_FILLER = [
    "Every morning on the walk to school, the main character counted the signs and pretended not to notice.",
    "At first it was easy to laugh off, a weird coincidence that meant nothing at all.",
    "But coincidences have a way of repeating when nobody else is paying attention.",
    "The main character started keeping a small notebook and wrote down every single strange moment.",
    "Some nights the town felt normal, and that almost made it worse, because normal never lasted.",
    "Friends started asking questions, and the main character had no answers that sounded honest.",
    "It was embarrassing to admit, even to family, that something at home felt quietly wrong.",
    "Each new clue pointed somewhere familiar, and that was the part that hurt the most.",
    "Looking back, the warning signs had been there for years, hiding behind ordinary days.",
    "The town kept its secrets the way it kept its weather, quietly and without warning.",
    "Nobody wanted to be the first to say the strange part out loud.",
    "So the main character waited, watched, and hoped the pattern would finally break on its own.",
]

# Legacy fallback for non-storytime Roblox ideas
BRIDGES = [
    "That one detail is easy to check.",
    "It sounds small, but it changes the outcome.",
    "Most people never connect these two things.",
    "And this happens more often than you think.",
]


def log(message: str) -> None:
    print(f"[writer] {message}", flush=True)


def _tidy_sentence(text: str) -> str:
    """Normalise whitespace and ensure trailing punctuation."""
    text = " ".join(str(text).split())
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'-]+", text))


def _clean_tag(tag: str) -> str:
    tag = re.sub(r"[^A-Za-z0-9 ]+", "", str(tag)).strip().lower()
    return tag[:24]


def _pick_opener(world_rule: str) -> str:
    """Start immediately with the world rule, without duplicating it.

    If the rule already begins with an opener (the common case: the viral
    title already says "In this town, ..."), use the rule as-is.
    """
    rule = " ".join(str(world_rule).split()).rstrip(" .:!?;")
    low = rule.lower()
    for opener in STORYTIME_OPENERS:
        if low.startswith(opener.strip().lower()):
            return f"{rule}:"
    return f"{STORYTIME_OPENERS[0]}{rule}:"


def _pick_ending() -> str:
    """Return the twist sentence that closes the storytime script."""
    return STORYTIME_TWISTS[0]


def _pick_tags(info: dict[str, Any]) -> list[str]:
    """Return exactly 5 unique, lowercase storytime tags."""
    pool: list[str] = []
    pool.extend(info.get("trending_tags") or [])
    pool.extend(STORYTIME_TAGS)
    for word in re.findall(r"[A-Za-z]{3,}", info.get("subject", "")):
        pool.append(word.lower())
    tags: list[str] = []
    for raw in pool:
        tag = _clean_tag(raw)
        if tag and tag not in tags and len(tag) >= 3:
            tags.append(tag)
        if len(tags) == 5:
            break
    while len(tags) < 5:
        tags.append(f"story{len(tags) + 1}")
    return tags[:5]


def _pick_title(subject: str) -> str:
    """Clickable title ending with #shorts."""
    endings = STORYTIME_ENDINGS
    seed = sum(ord(ch) for ch in subject)
    ending = endings[seed % len(endings)].strip(".")
    trimmed = subject[:60].rsplit(" ", 1)[0].rstrip(" ,.-")
    base = trimmed or subject[:60].rstrip(" ,.-") or "the town rule"
    title = f"{base}{ending} #shorts"
    if not title.lower().endswith("#shorts"):
        title = f"{title} #shorts"
    return title[:95]


def _ensure_original(info: dict[str, Any], script: str) -> str:
    """Remove any reference fact quoted word-for-word (case-insensitive).

    Only the matched sentence is removed; the rest of the script is left
    intact so the grammar cannot be mangled by word-level deletion.
    """
    for ref in info.get("facts") or []:
        ref_clean = " ".join(str(ref).split())
        if len(ref_clean) >= 12:
            cleaned = re.sub(re.escape(ref_clean), "", script, flags=re.I)
            script = " ".join(cleaned.split()) if cleaned.strip() else script
    return script


def write_roblox_storytime_script(info: dict[str, Any]) -> dict[str, Any]:
    """Write a 75-110 second Roblox storytime script.

    Formula:
    1. Immediate World-Rule Hook (first 3s): start with a strange rule or mystery.
    2. Escalating Stakes: show the main character growing up and noticing something
       suspicious or embarrassing about someone close.
    3. Heartwarming / Shocking Twist: reveal the hidden truth that flips the story.
    4. Originality: never copy names or exact sentences from the reference.
    """
    world_rule = str(info.get("world_rule") or "").strip()
    if not world_rule:
        # derive from subject if possible
        world_rule = str(info.get("subject") or "the town rule").strip()[:40]

    hook = _pick_opener(world_rule)
    setup = _tidy_sentence(
        info.get("setup") or "The main character notices something strange about their best friend."
    )
    reaction = _tidy_sentence(
        info.get("reaction") or "The hidden truth changes everything."
    )
    payoff = _pick_ending()

    # Build body: hook + escalating stakes + twist
    if setup.lower().startswith("the main character"):
        grown_up = _tidy_sentence(f"As they grew up, {setup[0].lower()}{setup[1:]}")
    else:
        grown_up = setup
    body: list[str] = [
        hook,
        grown_up,
        _tidy_sentence("The thing they saw was embarrassing and hard to explain."),
        _tidy_sentence("They kept it to themselves, afraid no one would believe them."),
        reaction,
    ]
    # Strip any reference fact quoted verbatim before padding, so the
    # word-count target below is measured on the final text.
    core = _ensure_original(info, " ".join(body))
    parts = [core] if core else body
    filler_index = 0
    script = " ".join(parts + [payoff])
    while _word_count(script) < 205:
        parts.append(STORYTIME_FILLER[filler_index % len(STORYTIME_FILLER)])
        filler_index += 1
        script = " ".join(parts + [payoff])
    while _word_count(script) > 260 and len(parts) > 1:
        parts.pop(1)
        script = " ".join(parts + [payoff])

    tags = _pick_tags(info)
    title = _pick_title(info.get("subject", "the town rule"))
    hashtags = " ".join(f"#{tag}" for tag in tags)
    description = (
        f"{hook}\n\n{script}\n\n{hashtags}\n\nMore Roblox storytime every day!"
    )
    result = {
        "key": info.get("key", ""),
        "topic": world_rule,
        "category": info.get("category", "roblox storytime"),
        "hook": hook,
        "script": script,
        "title": title,
        "tags": tags,
        "description": description,
        "word_count": _word_count(script),
        "estimated_seconds": round(_word_count(script) / 165 * 60, 1),
    }
    log(f"storytime script ready: {result['word_count']} words, ~{result['estimated_seconds']}s, title={title!r}")
    return result


def write_script(info: dict[str, Any]) -> dict[str, Any]:
    """Build the full script package from a topic dict.

    Dispatches to storytime writer if roblox_storytime is set,
    otherwise falls back to legacy Roblox idea writer.
    """
    if info.get("roblox_storytime"):
        return write_roblox_storytime_script(info)

    # fallback to the legacy writer for non-storytime topics
    if info.get("roblox_idea"):
        premise = " ".join(str(info.get("subject", "a Roblox detail")).split())[:40]
        hook = "This Roblox detail is hiding in plain sight."
        setup = "The detail is easy to miss."
        reaction = "That one move changes the whole run."
        payoff = "Follow for one more Roblox secret tomorrow."
        script = f"{hook} {setup} {reaction} {payoff}"
        return {
            "key": info.get("key", ""),
            "topic": premise,
            "category": info.get("category", "roblox"),
            "hook": hook,
            "script": script,
            "title": f"{premise} #Shorts",
            "tags": ["roblox", "shorts", "gaming"],
            "description": f"{hook}\n\n{script}\n\n#Shorts",
            "word_count": _word_count(script),
            "estimated_seconds": round(_word_count(script) / 165 * 60, 1),
        }

    # general fact topic fallback
    facts = [_tidy_sentence(f) for f in info.get("facts", []) if str(f).strip()]
    if not facts:
        facts = [f"{info.get('subject', 'This')} is stranger than it looks."]

    hook = _tidy_sentence(info.get("hook") or f"You need to hear this about {info.get('subject', 'this')}.")
    setup = _tidy_sentence(info.get("setup") or "Here is what is really going on.")
    reaction = _tidy_sentence(info.get("reaction") or "That one detail changes everything.")
    why = _tidy_sentence(info.get("why") or "It matters more than most people realize.")
    payoff = _tidy_sentence(info.get("payoff") or "Follow for one more fact tomorrow.")

    bridge = BRIDGES[sum(ord(c) for c in info.get("key", "x")) % len(BRIDGES)]

    parts = [hook, setup, facts[0], reaction]
    if len(facts) > 1:
        parts.append(facts[1])
    if len(facts) > 2:
        parts.append(facts[2])
    parts.extend([why, bridge, payoff])

    script = " ".join(p for p in parts if p)
    # Aim for 35 seconds at ~165 words per minute (about 95 words).
    if _word_count(script) < 88:
        extra = "And once you see it, you cannot unsee it."
        if script.endswith(payoff):
            script = f"{script[:-len(payoff)].rstrip()} {extra} {payoff}"
        else:
            script = f"{script} {extra}"
    if _word_count(script) > 112:
        script = " ".join([hook, setup] + facts + [why, payoff])

    # Keep it under 60 seconds even if the voice speaks slowly.
    if _word_count(script) > 150:
        script = " ".join([hook] + facts + [payoff])

    script = " ".join(script.split())

    # Build tags and title using the original helpers (imported from the
    # top-level writer module in the package; here we inline them minimally).
    tags: list[str] = []
    # pull 5 tags from trending + subject keywords
    pool: list[str] = []
    pool.extend(info.get("trending_tags") or [])
    pool.extend(STORYTIME_TAGS)
    for word in re.findall(r"[A-Za-z]{3,}", info.get("subject", "")):
        pool.append(word.lower())
    for raw in pool:
        tag = _clean_tag(raw)
        if tag and tag not in tags and len(tag) >= 3:
            tags.append(tag)
        if len(tags) == 5:
            break
    counter = len(tags) + 1
    while len(tags) < 5:
        candidate = f"fact{counter}"
        counter += 1
        if candidate not in tags:
            tags.append(candidate)

    # title: SEO subject plus curiosity, always ending in #Shorts
    subject = str(info.get("subject", "A fact you never knew")).strip().rstrip(".")
    endings = [" (You Won't Forget This)", " - The Truth Is Wild",
               " (Most People Get This Wrong)", " - What Science Says"]
    seed = sum(ord(ch) for ch in info.get("key", subject))
    ending = endings[seed % len(endings)]
    limit = 100 - len(" #Shorts")
    base = subject
    if len(base) + len(ending) > limit and len(base) > 55:
        ending = ""
    if len(base) + len(ending) > limit:
        base = base[:limit].rsplit(" ", 1)[0].rstrip(" ,.-\"")
    title = f"{base}{ending} #Shorts"
    if not title.endswith("#Shorts"):
        title = f"{title} #Shorts"
    title = title[:100]

    hashtags = " ".join(f"#{tag.replace(' ', '')}" for tag in tags)
    description = (
        f"{hook}\n\n{script}\n\nFollow for one new fact every day.\n\n#Shorts " + hashtags
    )

    result = {
        "key": info.get("key", ""),
        "topic": info.get("subject", ""),
        "category": info.get("category", ""),
        "hook": hook,
        "script": script,
        "title": title,
        "tags": tags,
        "description": description,
        "word_count": _word_count(script),
        "estimated_seconds": round(_word_count(script) / 165 * 60, 1),
    }
    log(f"script ready: {result['word_count']} words, ~{result['estimated_seconds']}s, title={title!r}")
    return result


if __name__ == "__main__":
    sample = {
        "key": "demo|truth|v0",
        "subject": "Your brain uses 20 percent of your body's energy",
        "category": "mind-blowing facts",
        "keywords": ["brain", "energy"],
        "facts": ["It is only about 2 percent of your body weight.",
                  "That tiny organ burns roughly 320 calories every day.",
                  "Hard focus can drain your fuel faster than exercise."],
        "why": "That is why skipping meals makes your thinking slow and fuzzy.",
        "hook": "Nobody tells you this about your brain's energy use.",
        "setup": "Here is the part that gets left out.",
        "reaction": "Most people learn this far too late.",
        "payoff": "Now you know the truth. Follow for one more fact tomorrow.",
        "trending_tags": ["health"],
        "world_rule": "In this town, every time you tell a lie your shadow grows darker",
    }
    print(json.dumps(write_script(sample), indent=2))
