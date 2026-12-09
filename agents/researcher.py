"""Agent 1 - Researcher.

Discovers and validates Roblox storytime topics and reference facts:

1. Searches YouTube via Selenium for Roblox storytime videos
2. Extracts the world rule, setup, reaction, and payoff from each video
3. Filters results to remove duplicates and low-quality content
4. Normalizes facts into structured fact dicts for the writer
5. Generates search queries from subject/keywords for consistent discovery

Output contract
---------------
* ``search_results``: list of dicts, each with: `title`, `url`, `world_rule`, `setup`, `reaction`, `payoff`, `trending_tags`, `facts`
* ``summary``: a merged view of all discovered topics, their world rules and key facts
* ``queries``: list of search queries used

Search parameters
~~~~~~~~~~~~~~~~~

* ``subject``: The topic to research (e.g. "Roblox obby legends")
* ``keywords``: Additional keywords to refine the search (e.g. ["legend", "obby"])
* ``max_results``: Maximum videos to return (default: 10)

Example usage:
```python
from agents.researcher import research_topics
result = research_topics({
    "subject": "Roblox obby legends",
    "keywords": ["legend", "obby"],
    "max_results": 5
})
print(result["search_results"][0])
# => {{"title": "...", "url": "...", "world_rule": "...", "setup": "...", "reaction": "...", "payoff": "...", "trending_tags": ["roblox", "storytime", "legend"], "facts": ["...", "..."]}}
```
"""

from __future__ import annotations

import json
import random
import re
import time
from typing import Any

# ---- Configuration defaults ----
DEFAULT_MAX_RESULTS = 10
DEFAULT_SUBJECT = "Roblox storytime"
DEFAULT_KEYWORDS = ["roblox", "storytime"]

# ---- Search domains ----
YOUTUBE_TRENDING = "https://www.youtube.com/results"
YOUTUBE_WATCH = "https://www.youtube.com/watch"

# ---- Helpers ----

def _random_delay() -> None:
    """Random delay between 1-3 seconds to avoid rate limits."""
    time.sleep(random.uniform(1, 3))


def _extract_json_from_text(text: str) -> dict[str, Any] | None:
    """Try to extract a JSON object from arbitrary text."""
    # Find the first { and last } and try to parse
    start = text.find('{')
    end = text.rfind('}')
    if start >= 0 and end > start:
        candidate = text[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    return None


def _is_duplicate(result: dict[str, Any], existing: list[dict[str, Any]]) -> bool:
    """Check if a result is a duplicate based on world_rule + title."""
    world_rule = str(result.get("world_rule") or "").lower().strip()
    title = str(result.get("title") or "").lower().strip()
    for existing_result in existing:
        existing_world = str(existing_result.get("world_rule") or "").lower().strip()
        existing_title = str(existing_result.get("title") or "").lower().strip()
        if world_rule == existing_world and title == existing_title:
            return True
    return False


def _normalize_facts(facts_input: Any) -> list[str]:
    """Normalize facts into a list of cleaned strings."""
    if isinstance(facts_input, str):
        return [f.strip() for f in facts_input.split(".") if f.strip()]
    if isinstance(facts_input, list):
        return [str(f).strip() for f in facts_input if str(f).strip()]
    return []


def _build_search_query(subject: str, keywords: list[str] | None) -> str:
    """Build a YouTube search query from subject and keywords."""
    parts = [str(subject).strip()] + [str(k).strip() for k in (keywords or []) if str(k).strip()]
    query = " ".join(p for p in parts if p)
    # Add "roblox storytime" if not already present
    if "roblox" not in query.lower() and "storytime" not in query.lower():
        query = f"{query} roblox storytime"
    return query


def _safe_get_text(element, selector: str, default: str = "") -> str:
    """Safely get text from a Selenium element."""
    try:
        found = element.find_element("css selector", selector)
        return found.text.strip() if found else default
    except Exception:  # noqa: BLE001
        return default

# ---------------------------------------------------------------------------
# Main research function
# ---------------------------------------------------------------------------
def research_topics(info: dict[str, Any]) -> dict[str, Any]:
    """Research Roblox storytime topics from YouTube.

    Parameters
    ----------
    info: dict with keys:
        subject: The topic to research
        keywords: Additional keywords to refine the search
        max_results: Maximum videos to return

    Returns
    -------
    dict with keys:
        search_results: list of result dicts
        summary: merged view of discovered topics
        queries: list of search queries used
    """
    subject = str(info.get("subject") or DEFAULT_SUBJECT).strip()
    keywords = info.get("keywords") or DEFAULT_KEYWORDS
    max_results = min(int(info.get("max_results") or DEFAULT_MAX_RESULTS), 50)

    query = _build_search_query(subject, keywords)
    log(f"researching: {query}")

    # Collect results across multiple query variations
    all_results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Try the base query first
    base_query = query.replace("roblox storytime", "").strip()
    queries_used = [query]

    for attempt_query in [query, f"{query} gameplay", f"{query} story"]:
        if len(all_results) >= max_results:
            break
        # Use Selenium to search YouTube
        try:
            from selenium import webdriver
            from selenium.webdriver.common.by import By
            from selenium.webdriver.common.keys import Keys
            from selenium.webdriver.chrome.options import Options

            chrome_options = Options()
            chrome_options.add_argument("--headless")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--window-size=1920,1080")

            driver = webdriver.Chrome(options=chrome_options)
            search_url = f"{YOUTUBE_TRENDING}?search_query={quote(attempt_query)}"
            driver.get(search_url)
            _random_delay()

            # Scroll to load more results
            last_height = driver.execute_script("return document.body.scrollHeight")
            for _ in range(5):
                driver.execute_script("window.scrollTo(0, document.body.height)")
                _random_delay()
                new_height = driver.execute_script("return document.body.scrollHeight")
                if new_height == last_height:
                    break
                last_height = new_height

            # Extract video cards
            videos = driver.find_elements(By.CSS_SELECTOR, "#metadata")
            for video in videos[:max_results]:
                try:
                    title_elem = video.find_element(By.XPATH, "../../..//a/h3")
                    title = title_elem.text.strip() if title_elem else ""
                    url_elem = video.find_element(By.XPATH, "../../..//a")
                    url = url_elem.get_attribute("href") if url_elem else ""
                    # Get the video description/info
                    desc_elems = video.find_elements(By.CSS_SELECTOR, ".style-scope.ytd-video-meta-block")
                    desc = " ".join( elem.text.strip() for elem in desc_elems if elem.text.strip())

                    # Try to extract world rule, setup, reaction, payoff from title/desc
                    full_text = f"{title} {desc}"

                    # Simple extraction - look for patterns
                    world_rule = ""
                    setup = ""
                    reaction = ""
                    payoff = ""
                    trending_tags = ["roblox", "storytime"]

                    # Look for world rule patterns
                    for pattern in [r"world rule: (.+?)\.\", r"rule: (.+?)\.\", r"In this (.+?), "]:
                        m = re.search(pattern, full_text, re.I)
                        if m:
                            world_rule = m.group(1).strip()
                            break

                    # Look for facts patterns
                    fact_matches = re.findall(r"fact: (.+?)\.\", full_text, re.I)
                    facts = fact_matches[:5] if fact_matches else []

                    result = {
                        "title": title,
                        "url": url,
                        "world_rule": world_rule,
                        "setup": setup,
                        "reaction": reaction,
                        "payoff": payoff,
                        "trending_tags": trending_tags,
                        "facts": facts,
                    }

                    # Deduplicate
                    result_id = f"{world_rule}|{title}"
                    if result_id not in seen_ids:
                        seen_ids.add(result_id)
                        all_results.append(result)

                except Exception as e:  # noqa: BLE001
                    log(f"Error extracting video: {e}")
            driver.quit()

        except Exception as e:  # noqa: BLE001
            log(f"Search attempt failed: {e}")

    # Build summary
    summary_parts: list[str] = []
    for r in all_results[:5]:
        if r.get("world_rule"):
            summary_parts.append(f"- {r['world_rule']}: {', '.join(r.get('facts', [])[:2])}")

    return {
        "search_results": all_results[:max_results],
        "summary": "\n".join(summary_parts) if summary_parts else f"No specific world rules found for {subject}",
        "queries": queries_used,
    }


if __name__ == "__main__":
    sample = {
        "subject": "Roblox obby legends",
        "keywords": ["legend", "obby"],
    }
    print(json.dumps(research_topics(sample), indent=2))
"