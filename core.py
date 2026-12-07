"""Per-run query planning and local configuration helpers."""
from __future__ import annotations

import json
import os
import random
import re
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

PROJECT_NAME = "HappyJollibee"
RUNNER_BUSY_EXIT = 75
DEFAULT_QUERY_COUNT = 30
DEFAULT_DESKTOP_COUNT = 30
DEFAULT_MOBILE_COUNT = 20
DEFAULT_TOTAL_COUNT = DEFAULT_DESKTOP_COUNT + DEFAULT_MOBILE_COUNT

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PROFILES_DIR = DATA / "profiles"


def get_account_profile_path(account_name: str) -> Path:
    """Generate safe directory path for account browser profile."""
    safe = re.sub(r"[^\w\-]", "_", account_name.strip())
    if not safe:
        safe = "default_account"
    return PROFILES_DIR / safe


def atomic_write(path: Path, text: str) -> None:
    """Do not truncate the last good file when a disk write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def normalize(query: str) -> str:
    return unicodedata.normalize("NFKC", " ".join(query.split())).casefold()


def unique_queries(text: str) -> list[str]:
    result, seen = [], set()
    for line in text.splitlines():
        query = " ".join(line.split())
        key = normalize(query)
        if key and key not in seen:
            seen.add(key)
            result.append(query)
    return result


def search_url(query: str) -> str:
    return "https://www.bing.com/search?" + urlencode({"q": query})


def plan_queries(text: str, count: int) -> list[str]:
    pool = unique_queries(text)
    if not 1 <= count <= 1000:
        raise ValueError("Số truy vấn lần chạy phải từ 1 đến 1000.")
    if count > len(pool):
        raise ValueError(f"Pool có {len(pool)} từ khóa khác nhau. Cần thêm {count - len(pool)} từ khóa để chạy {count} truy vấn.")
    return random.sample(pool, count)


def load_daily_state(account_name: str = "Account 1", state_file: Path | str = Path("data/daily_state.json")) -> dict:
    """Load daily execution state, resetting if date has changed."""
    p = Path(state_file)
    today = datetime.now().strftime("%Y-%m-%d")
    default_state = {
        "date": today,
        "account_name": account_name,
        "pc_points": 0,
        "pc_target": 90,
        "mobile_points": 0,
        "mobile_target": 60,
        "daily_set_done": False,
        "cooldown_count": 0,
        "sessions_completed_today": 0,
        "last_run_timestamp": None,
        "total_points": 0,
    }
    if not p.exists():
        return default_state

    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if data.get("date") != today:
                default_state["account_name"] = data.get("account_name", account_name)
                return default_state
            return data
    except Exception:
        pass
    return default_state


def save_daily_state(state: dict, state_file: Path | str = Path("data/daily_state.json")) -> None:
    """Save daily execution state atomically."""
    p = Path(state_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(p, json.dumps(state, ensure_ascii=False, indent=2))


def send_telegram_report(bot_token: str, chat_id: str, message: str) -> tuple[bool, str]:
    """Send alert/status message via Telegram Bot API with detailed error feedback."""
    if not bot_token or not bot_token.strip():
        return False, "Chưa cấu hình Telegram Bot Token."
    if not chat_id or not chat_id.strip():
        return False, "Chưa cấu hình Telegram Chat ID."

    url = f"https://api.telegram.org/bot{bot_token.strip()}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id.strip(),
        "text": message,
        "parse_mode": "HTML",
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                return True, "Gửi tin nhắn thành công (HTTP 200 OK)."
            return False, f"Telegram API trả về mã HTTP {resp.status}."
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
            data = json.loads(body)
            desc = data.get("description", str(exc))
            return False, f"Lỗi Telegram ({exc.code}): {desc}"
        except Exception:
            return False, f"Lỗi HTTP ({exc.code}): {exc.reason}"
    except urllib.error.URLError as exc:
        return False, f"Lỗi kết nối mạng: {exc.reason}"
    except Exception as exc:
        return False, f"Lỗi không xác định: {exc}"


def runner_lock_path(account_name: str) -> Path:
    safe = re.sub(r"[^\w\-]", "_", account_name.strip())
    if os.name == "nt":
        return DATA / f"runner_{safe}.lock"
    return Path(f"/tmp/happyjollibee_runner_{safe}.lock")


def is_runner_active(account_name: str) -> bool:
    """Check if a background runner is currently running for this account profile."""
    safe = re.sub(r"[^\w\-]", "_", account_name.strip())
    local_lock = DATA / f"runner_{safe}.lock"
    for path in dict.fromkeys((runner_lock_path(account_name), local_lock)):
        if path.exists():
            try:
                fp = open(path, "r+")
                if os.name == "nt":
                    import msvcrt
                    try:
                        msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
                        msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
                        fp.close()
                    except OSError:
                        fp.close()
                        return True
                else:
                    import fcntl
                    try:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                        fp.close()
                    except OSError:
                        fp.close()
                        return True
            except Exception:
                pass
    return False


def is_profile_authenticated(account_name: str) -> bool:
    """Heuristic check for saved session cookies for given account profile."""
    safe = re.sub(r"[^\w\-]", "_", account_name.strip())
    state_file = DATA / f"daily_state_{safe}.json"
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "auth_valid" in data:
                return bool(data["auth_valid"])
        except Exception:
            pass

    profile_path = get_account_profile_path(account_name)
    candidates = [
        profile_path / "Default" / "Network" / "Cookies",
        profile_path / "Default" / "Cookies",
        profile_path / "Network" / "Cookies",
    ]
    for c in candidates:
        if c.exists() and c.stat().st_size > 15000:
            return True
    return False

