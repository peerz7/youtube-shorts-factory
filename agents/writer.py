"""Agent 2 - Writer.

Turns a researched topic into a punchy 35-second vertical Short script.

Output contract
---------------
* ``hook``       : the first 3 seconds, one short sentence.
* ``script``     : the full voiceover, about 95-105 words (35 seconds).
* ``title``      : an SEO title that ends with ``#Shorts``.
* ``tags``       : exactly 5 short trending tags.
* ``description``: ready for the YouTube upload payload.
"""

from __future__ import annotations

import json
import re
from typing import Any

CATEGORY_TAGS = {
    "mind-blowing facts": ["didyouknow", "facts", "mindblown", "science", "amazingfacts"],
    "psychology secrets": ["psychology", "humanbehavior", "mindset", "brainfacts", "psychologyfacts"],
    "tech and AI breakthroughs": ["ai", "technology", "technews", "futuretech", "artificialintelligence"],
    "life hacks": ["lifehacks", "productivity", "selfimprovement", "habits", "tips"],
}

BRIDGES = [
    "That one detail is easy to check.",
    "It sounds small, but it changes the outcome.",
    "Most people never connect these two things.",
    "And this happens more often than you think.",
]


def log(message: str) -> None:
    print(f"[writer] {message}", flush=True)


def _tidy_sentence(text: str) -> str:
    text = " ".join(str(text).split())
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text))


def _clean_tag(tag: str) -> str:
    tag = re.sub(r"[^A-Za-z0-9 ]+", "", str(tag)).strip().lower()
    return tag[:24]


def build_tags(info: dict[str, Any]) -> list[str]:
    """Return exactly 5 unique, lowercase tags.

    The first two come from live trending keywords when available, then the
    category's popular tags, then the topic's own keywords.
    """
    category_tags = CATEGORY_TAGS.get(info.get("category", ""),
                                      ["didyouknow", "facts", "shorts", "viral", "trending"])
    pool: list[str] = []
    pool.extend(info.get("trending_tags") or [])
    pool.extend(category_tags)
    pool.extend(info.get("keywords") or [])
    for word in re.findall(r"[A-Za-z]{4,}", info.get("subject", "")):
        pool.append(word)
    pool.append("shorts")

    tags: list[str] = []
    for raw in pool:
        tag = _clean_tag(raw)
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) == 5:
            break
    while len(tags) < 5:
        tags.append(f"fact{len(tags) + 1}")
    return tags[:5]


def build_title(info: dict[str, Any]) -> str:
    """SEO title: clear subject plus curiosity, always ending in #Shorts."""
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
        base = base[:limit].rsplit(" ", 1)[0].rstrip(" ,.-")
    title = f"{base}{ending} #Shorts"
    if not title.endswith("#Shorts"):
        title = f"{title} #Shorts"
    return title[:100]


def write_script(info: dict[str, Any]) -> dict[str, Any]:
    """Build the full script package from a topic dict."""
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
        # Keep the call to action last: insert the extra line before the payoff.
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
    tags = build_tags(info)
    title = build_title(info)
    description = (
        f"{hook}\n\n"
        f"{script}\n\n"
        f"Follow for one new fact every day.\n\n"
        f"#Shorts " + " ".join(f"#{tag.replace(' ', '')}" for tag in tags)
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
    log(f"script ready: {result['word_count']} words, "
        f"~{result['estimated_seconds']}s, title={title!r}")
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
    }
    print(json.dumps(write_script(sample), indent=2))
