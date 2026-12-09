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

ROBLOX_TAGS = ["roblox", "robloxshorts", "gaming", "shorts"]
ROBLOX_RESERVED = {"roblox", "robloxshorts", "gaming", "shorts", "viral", "trending"}
ROBLOX_OPENERS = [
    "And this is where it gets wild:",
    "Watch what happens next:",
    "Most players never notice this:",
    "Then the game flips it on you:",
]
ROBLOX_LABEL = re.compile(
    r"^(the setup is simple|the extra twist|bonus twist|the twist|here is why)[:\s-]+",
    re.I,
)
ROBLOX_SYNONYMS = {
    "secret": "hidden trick", "secrets": "hidden tricks",
    "glitch": "bug", "glitches": "bugs", "players": "gamers",
    "really": "actually", "very": "super", "easy": "simple",
    "best": "top", "you can": "you can still", "roblox": "the game",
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


def _rephrase(sentence: str) -> str:
    """Rewrite one source line in fresh words, so nothing is copied."""
    text = " ".join(str(sentence).split()).strip().rstrip(" .!?")
    text = ROBLOX_LABEL.sub("", text).strip()
    if not text:
        return ""
    for word, swap in ROBLOX_SYNONYMS.items():
        text = re.sub(rf"\b{re.escape(word)}\b", swap, text, flags=re.I)
    text = text[:1].upper() + text[1:]
    return text.rstrip(" .") + "."


def _roblox_specific_tag(info: dict[str, Any]) -> str:
    for word in info.get("keywords") or []:
        tag = _clean_tag(word)
        if tag and tag not in ROBLOX_RESERVED and len(tag) >= 3:
            return tag
    words = [_clean_tag(w) for w in re.findall(r"[A-Za-z]{4,}", info.get("subject", ""))]
    for word in words:
        if word and word not in ROBLOX_RESERVED:
            return word
    return "obby"


def roblox_tags(info: dict[str, Any]) -> list[str]:
    """The four fixed Roblox tags plus one tag from the topic."""
    tags = list(ROBLOX_TAGS)
    extra = _roblox_specific_tag(info)
    if extra and extra not in tags:
        tags.append(extra)
    else:
        tags.append("robloxfacts")
    return tags[:5]


def _short_premise(text: str) -> str:
    """Trim a long video title down to a clean premise."""
    premise = " ".join(str(text or "").split()).strip(" .")
    premise = re.sub(r"\s*\([^)]*$", "", premise).strip()  # unclosed bracket
    premise = re.sub(r"\s*[|\u2013-]\s*(roblox|#shorts.*)$", "", premise, flags=re.I)
    words = premise.split()
    if len(words) > 12:
        premise = " ".join(words[:12])
    return premise.rstrip(" ,.-") or "a Roblox secret"


def roblox_title(info: dict[str, Any]) -> str:
    """A punchy, clickable Roblox title that ends with #Shorts."""
    subject = _short_premise(info.get("subject", "This Roblox secret"))
    endings = ["Roblox Secret Nobody Told You", "You Missed This in Roblox",
               "Roblox Players Never See This Coming",
               "This Roblox Trick Changes Everything"]
    seed = sum(ord(ch) for ch in info.get("key", subject))
    ending = endings[seed % len(endings)]
    while len(subject) > 58:
        subject = subject.rsplit(" ", 1)[0].rstrip(" ,.-")
    title = f"{subject} - {ending} #Shorts"
    if len(title) > 100:
        title = f"{subject[:55].rstrip()} - {ending[:25].rstrip()} #Shorts"
    return title[:100]


def _write_roblox_script(info: dict[str, Any]) -> dict[str, Any]:
    """Rewrite a viral Roblox premise into a new 35-second script.

    Facts from the source video are rephrased. When no transcript is available,
    the script builds around the premise and the viral pattern itself, so it
    still reads like a real Roblox story and never invents fake game facts.
    """
    premise = _short_premise(info.get("subject") or "a Roblox secret")
    premise_lower = premise[0].lower() + premise[1:]
    facts = [_rephrase(f) for f in info.get("facts", []) if str(f).strip()]
    facts = [f for f in facts if f]
    bonus = _rephrase(info.get("bonus_fact") or "")

    seed = sum(ord(ch) for ch in info.get("key", premise))
    hook = _tidy_sentence(info.get("hook") or
                          "This Roblox detail is hiding in plain sight.")
    setup = _tidy_sentence(info.get("setup") or "The detail is easy to miss.")
    reaction = _tidy_sentence(info.get("reaction") or
                              "That one move changes the whole run.")
    payoff = "Follow for one more Roblox secret tomorrow."

    openers = ROBLOX_OPENERS[seed % len(ROBLOX_OPENERS):] + \
        ROBLOX_OPENERS[:seed % len(ROBLOX_OPENERS)]

    if facts:
        body = [hook, setup]
        for index, fact in enumerate(facts[:3]):
            body.append(f"{openers[index % len(openers)]} {fact}")
        body.append(reaction)
        if bonus:
            body.append(f"Bonus twist: {bonus}")
        body.append(payoff)
    else:
        body = [
            hook,
            f"Everyone is copying {premise_lower} right now.",
            "But almost nobody explains why it works.",
            "The pattern is simple: it gives you a result you can see in seconds.",
            "That instant payoff is the hook, and it keeps viewers watching.",
            "Most players copy the trend, but they miss the timing.",
            "And timing is the part that actually goes viral.",
            f"Change the order of your first two moves and the {premise_lower} "
            f"result flips completely.",
            payoff,
        ]

    script = " ".join(body)
    # Aim for 35 seconds at about 165 words per minute (95-105 words).
    while _word_count(script) > 112 and len(body) > 5:
        removable = [i for i, line in enumerate(body)
                     if line not in (hook, setup, payoff)]
        if not removable:
            break
        body.pop(removable[-2] if len(removable) > 1 else removable[0])
        script = " ".join(body)
    if _word_count(script) < 92:
        filler = "Save this before the next update changes it."
        if filler not in script:
            body.insert(max(1, len(body) - 1), filler)
            script = " ".join(body)
    script = " ".join(script.split())

    tags = roblox_tags(info)
    title = roblox_title(info)
    hashtags = " ".join(f"#{tag}" for tag in tags)
    description = (
        f"{hook}\n\n{script}\n\n"
        f"Roblox secrets, facts and glitches, remade every day.\n\n"
        f"{hashtags}"
    )
    result = {
        "key": info.get("key", ""),
        "topic": premise,
        "category": info.get("category", "roblox viral"),
        "hook": hook,
        "script": script,
        "title": title,
        "tags": tags,
        "description": description,
        "word_count": _word_count(script),
        "estimated_seconds": round(_word_count(script) / 165 * 60, 1),
    }
    log(f"roblox script ready: {result['word_count']} words, "
        f"~{result['estimated_seconds']}s, title={title!r}")
    return result


def write_script(info: dict[str, Any]) -> dict[str, Any]:
    """Build the full script package from a topic dict."""
    if info.get("roblox_idea"):
        return _write_roblox_script(info)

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
    scripts = [script]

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
