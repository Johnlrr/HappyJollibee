"""Dynamic trending RSS fetcher and contextual query chaining engine (V2.0).

Combines real-time trending topics with rich static categories (keywords.py) to construct
natural multi-query search chains (e.g. base query -> expanded query -> contextual follow-up).
Maintains query history (data/history.json) to prevent repeating searches within 14 days.
"""
from __future__ import annotations

import json
import random
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from core import DATA, atomic_write, normalize, unique_queries
from keywords import get_all_queries

TRENDING_CACHE_FILE = Path("data/trending_cache.json")
HISTORY_FILE = Path("data/history.json")

# Natural modifier patterns for contextual chaining
CHAIN_EXPANSIONS = [
    "hướng dẫn chi tiết",
    "mới nhất hôm nay",
    "kinh nghiệm thực tế",
    "đầy đủ nhất",
    "cách làm đơn giản",
    "nguyên nhân và cách xử lý",
    "đánh giá chi tiết",
    "tại nhà",
    "chuẩn vị",
    "ở đâu uy tín",
    "bao nhiêu tiền",
    "có tốt không",
]

CHAIN_FOLLOW_UPS = [
    "lưu ý quan trọng",
    "so sánh ưu nhược điểm",
    "những điều cần biết",
    "thắc mắc thường gặp",
    "bảng giá tham khảo",
    "thời gian bao lâu",
]


def fetch_trending_queries(*, force_refresh: bool = False) -> list[str]:
    """Fetch current trending topics from public RSS feeds with caching and static fallback."""
    # 1. Check if cache is fresh (< 6 hours old)
    if not force_refresh and TRENDING_CACHE_FILE.exists():
        try:
            cache_data = json.loads(TRENDING_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(cache_data, dict):
                cached_time = cache_data.get("timestamp", 0)
                cached_items = cache_data.get("queries", [])
                if time.time() - cached_time < 21600 and cached_items:
                    return cached_items
        except Exception:
            pass

    # 2. Fetch from public RSS endpoints
    urls = [
        "https://trends.google.com/trending/rss?geo=VN",
        "https://news.google.com/rss?hl=vi&gl=VN&ceid=VN:vi",
    ]

    collected = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }

    for url in urls:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as response:
                content = response.read()
                root = ET.fromstring(content)
                # Find all <item><title> elements
                for item in root.findall(".//item"):
                    title_elem = item.find("title")
                    if title_elem is not None and title_elem.text:
                        raw_title = title_elem.text.strip()
                        # Clean source suffix like "- VnExpress", "- Tuổi Trẻ", "- Báo Thanh Niên"
                        cleaned = re.sub(r"\s*-\s*[^-]+$", "", raw_title).strip()
                        # Clean special symbols
                        cleaned = re.sub(r"[\"\'\[\]\(\)\:\;\#\$\%\^\&\*]", "", cleaned)
                        words = cleaned.split()
                        # Filter length: between 2 and 7 words
                        if 2 <= len(words) <= 7:
                            collected.append(cleaned)
        except Exception:
            continue

    # Deduplicate
    unique_trending = []
    seen = set()
    for item in collected:
        norm = normalize(item)
        if norm and norm not in seen:
            seen.add(norm)
            unique_trending.append(item)

    # 3. Cache to disk if successful, else fallback
    if unique_trending:
        try:
            TRENDING_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            cache_payload = {
                "timestamp": time.time(),
                "queries": unique_trending,
            }
            atomic_write(TRENDING_CACHE_FILE, json.dumps(cache_payload, ensure_ascii=False, indent=2))
        except Exception:
            pass
        return unique_trending

    if force_refresh:
        raise RuntimeError("Không tải được từ khóa từ các nguồn RSS.")
    return get_all_queries()[:60]


def load_query_history(history_path: Path | str = HISTORY_FILE) -> dict[str, float]:
    """Load query history mapping normalized_query -> timestamp."""
    p = Path(history_path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_query_history(new_queries: list[str], history_path: Path | str = HISTORY_FILE) -> None:
    """Append new queries to history and prune entries older than 14 days."""
    p = Path(history_path)
    history = load_query_history(p)
    now = time.time()
    cutoff = now - (14 * 86400)

    # Prune old queries
    pruned = {k: v for k, v in history.items() if isinstance(v, (int, float)) and v >= cutoff}

    # Add new queries
    for q in new_queries:
        norm = normalize(q)
        if norm:
            pruned[norm] = now

    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(p, json.dumps(pruned, ensure_ascii=False, indent=2))
    except Exception:
        pass


def build_chained_queries(count: int, history_file: Path | str = HISTORY_FILE, enable_trending: bool = True) -> list[str]:
    """Construct a diverse list of search queries combining trending + static,
    organized into natural 2-3 query contextual chains, filtering out queries used in last 14 days.
    """
    history = load_query_history(history_file)
    cutoff = time.time() - (14 * 86400)
    recent_set = {k for k, v in history.items() if isinstance(v, (int, float)) and v >= cutoff}

    # Fetch sources
    if enable_trending:
        trending = [q for q in fetch_trending_queries() if normalize(q) not in recent_set]
        if not trending:
            trending = fetch_trending_queries()
        random.shuffle(trending)
    else:
        trending = []

    try:
        saved_queries = unique_queries((DATA / "queries.txt").read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        saved_queries = []
    static_pool = saved_queries or get_all_queries()
    static = [q for q in static_pool if normalize(q) not in recent_set] or static_pool.copy()
    random.shuffle(static)

    base_seeds = []
    t_idx = 0
    s_idx = 0
    while len(base_seeds) < count:
        if enable_trending and t_idx < len(trending) and (len(base_seeds) % 2 == 0 or s_idx >= len(static)):
            base_seeds.append(trending[t_idx])
            t_idx += 1
        elif s_idx < len(static):
            base_seeds.append(static[s_idx])
            s_idx += 1
        else:
            used = {normalize(query) for query in base_seeds}
            extra = [q for q in get_all_queries() if normalize(q) not in used]
            random.shuffle(extra)
            base_seeds.extend(extra[:count - len(base_seeds)])
            break

    # Build contextual chains
    result: list[str] = []
    seed_idx = 0

    while len(result) < count and seed_idx < len(base_seeds):
        base_query = base_seeds[seed_idx]
        seed_idx += 1
        result.append(base_query)

        # Decide whether to form a chain of 2 or 3 queries (70% probability)
        if len(result) < count and random.random() < 0.70:
            # Chain 2: Add natural modifier
            mod = random.choice(CHAIN_EXPANSIONS)
            chain2 = f"{base_query} {mod}"
            result.append(chain2)

            # Chain 3: Contextual follow up (40% probability if room remains)
            if len(result) < count and random.random() < 0.40:
                follow = random.choice(CHAIN_FOLLOW_UPS)
                chain3 = f"{base_query} {follow}"
                result.append(chain3)

    final_queries = result[:count]
    # Record to history
    save_query_history(final_queries, history_file)
    return final_queries
