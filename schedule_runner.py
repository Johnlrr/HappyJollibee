"""Dispatch due account schedules one at a time."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from cli_runner import ProcessLock, load_settings
from core import DATA, ROOT, RUNNER_BUSY_EXIT, atomic_write, is_runner_active

STATE_FILE = DATA / "schedule_state.json"
RUN_TIMEOUT = 2 * 60 * 60
CLOCK_PATTERN = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def parse_times(text: str) -> list[str]:
    times = [value.strip() for value in text.split(",") if value.strip()]
    if any(not CLOCK_PATTERN.fullmatch(value) for value in times):
        raise ValueError("Giờ chạy phải có dạng HH:MM, phân cách bằng dấu phẩy.")
    return sorted(set(times))


def read_schedules(settings: dict) -> dict:
    schedules = settings.get("account_schedules")
    if isinstance(schedules, dict):
        return {name: row for name, row in schedules.items() if isinstance(row, dict)}

    name = settings.get("selected_account")
    previous = settings.get("schedule_times")
    if name and isinstance(previous, str):
        with suppress(ValueError):
            times = parse_times(previous)
            if times:
                return {name: {"enabled": True, "times": times}}
    return {}


def load_schedule_state(path: Path = STATE_FILE) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict):
        return {}
    return {name: entry for name, entry in state.items() if isinstance(entry, dict)}


def schedule_slots(row: dict, now: datetime) -> list[datetime]:
    times = row.get("times", [])
    if not row.get("enabled") or not isinstance(times, list):
        return []
    return sorted(
        now.replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0)
        for clock in set(value for value in times if isinstance(value, str))
        if CLOCK_PATTERN.fullmatch(clock)
    )


def pending_slot(row: dict, entry: dict, now: datetime) -> datetime | None:
    after = max(row.get("enabled_from") or "", entry.get("last_slot") or "")
    return next(
        (slot for slot in reversed(schedule_slots(row, now)) if slot <= now and slot.isoformat() > after),
        None,
    )


def next_slot(row: dict, now: datetime) -> datetime | None:
    slots = schedule_slots(row, now)
    if slots:
        return next((slot for slot in slots if slot > now), slots[0] + timedelta(days=1))
    return None


def stop_process(process: subprocess.Popen) -> None:
    if os.name == "nt":
        if process.poll() is not None:
            return
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        if process.poll() is None:
            process.kill()
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=8)
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=10)


def run_account(name: str, log_file) -> int | None:
    command = [sys.executable, "-u", str(ROOT / "cli_runner.py"), f"--profile={name}", "--scheduled"]
    if sys.platform.startswith("linux"):
        if xvfb := shutil.which("xvfb-run"):
            command = [xvfb, "-a", "--server-args=-screen 0 1920x1080x24", *command]
        elif not os.environ.get("DISPLAY"):
            command.append("--headless")
    process = subprocess.Popen(
        command, cwd=ROOT, stdout=log_file, stderr=subprocess.STDOUT,
        start_new_session=os.name != "nt",
    )
    try:
        return process.wait(timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        stop_process(process)
        return None
    except BaseException:
        stop_process(process)
        raise


def dispatch(now: datetime) -> None:
    state = load_schedule_state(STATE_FILE)
    recovered = False
    for entry in state.values():
        if entry.get("result") == "running":
            entry.update(result="interrupted", finished_at=now.isoformat(timespec="seconds"))
            recovered = True
    settings = load_settings()
    schedules = read_schedules(settings)
    accounts = settings.get("accounts") or list(schedules)
    jobs = []
    for name in dict.fromkeys(accounts):
        if slot := pending_slot(schedules.get(name, {}), state.get(name, {}), now):
            jobs.append((slot, name))
    if recovered:
        atomic_write(STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2))
    if not jobs:
        return

    log_path = ROOT / "logs" / "runner.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", buffering=1) as log_file:
        for slot, name in sorted(jobs):
            latest = read_schedules(load_settings()).get(name, {})
            if slot not in schedule_slots(latest, slot) or slot.isoformat() <= (latest.get("enabled_from") or ""):
                continue
            if is_runner_active(name):
                continue
            entry = state.setdefault(name, {})
            previous_slot = entry.get("last_slot")
            entry.update(last_slot=slot.isoformat(), result="running", started_at=datetime.now().isoformat(timespec="seconds"))
            atomic_write(STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2))
            print(f"[{datetime.now():%F %T}] [LỊCH] Bắt đầu phiên cho '{name}' (mốc {slot:%H:%M}).", file=log_file)
            try:
                code = run_account(name, log_file)
            except (OSError, subprocess.SubprocessError) as exc:
                result, detail = "failed", type(exc).__name__
            else:
                if code == RUNNER_BUSY_EXIT:
                    entry["last_slot"] = previous_slot
                    result, detail = "waiting", "Hồ sơ đang được dùng, sẽ thử lại"
                elif code is None:
                    result, detail = "timeout", "Hết thời gian chạy"
                else:
                    result = "ok" if code == 0 else "failed"
                    detail = f"Mã thoát {code}"
            entry.update(result=result, finished_at=datetime.now().isoformat(timespec="seconds"))
            atomic_write(STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2))
            print(f"[{datetime.now():%F %T}] [LỊCH] Kết thúc phiên cho '{name}'. {detail}.", file=log_file)


def main() -> None:
    lock = ProcessLock(str(DATA / "scheduler.lock"))
    if not lock.acquire():
        return
    try:
        dispatch(datetime.now())
    finally:
        lock.release()


if __name__ == "__main__":
    main()
