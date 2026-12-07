"""HappyJollibee V2.0 headless CLI runner.

Operates as a self-healing background automation runner suitable for headless cron/systemd
deployment on dual-node setups (1 account per machine).
Features:
- Exclusive process locking (flock / msvcrt) to prevent profile corruption.
- Adaptive Start Jitter to randomize daily start timing.
- Closed-loop rewards tracker with automatic Cooldown detection (16-21 min sleep).
- Automatic Daily Set and Bonus activity tile completion.
- Dynamic contextual query chaining (50% trending RSS + 50% static).
- Biological human-fidelity behavioral simulation (Bezier mouse, inertial scroll, typos, SERP dwell).
- Telegram Bot status reporting and Auth Wall alerts.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from browser_session import EdgeSession
from core import (
    DATA,
    PROJECT_NAME,
    atomic_write,
    get_account_profile_path,
    load_daily_state,
    save_daily_state,
    send_telegram_report,
)
from query_provider import build_chained_queries
from rewards_tracker import complete_daily_set, fetch_rewards_status


class ProcessLock:
    """Exclusive filesystem lock using fcntl (Linux/Unix) or msvcrt (Windows)."""

    def __init__(self, lockfile: str = "/tmp/happyjollibee_runner.lock"):
        self.lockfile_path = lockfile
        self.fp = None

    def acquire(self) -> bool:
        try:
            # Fallback to local data dir if /tmp is not writable
            try:
                self.fp = open(self.lockfile_path, "w")
            except (OSError, PermissionError):
                self.lockfile_path = str(DATA / "runner.lock")
                DATA.mkdir(parents=True, exist_ok=True)
                self.fp = open(self.lockfile_path, "w")

            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (IOError, OSError):
            return False

    def release(self):
        try:
            if self.fp:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fp, fcntl.LOCK_UN)
                self.fp.close()
        except Exception:
            pass


def load_settings() -> dict:
    cfg = DATA / "settings.json"
    if cfg.exists():
        try:
            return json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def log(msg: str, level: str = "INFO"):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] [{level}] {msg}", flush=True)


def parse_args():
    settings = load_settings()
    default_profile = settings.get("selected_account", "Account 1")
    default_pc = settings.get("desktop_count", 15)
    default_mob = settings.get("mobile_count", 10)
    default_jitter = settings.get("jitter", 300)
    default_skip_daily = not settings.get("auto_daily_set", True)

    parser = argparse.ArgumentParser(
        description=f"{PROJECT_NAME} V2.0 CLI runner"
    )
    parser.add_argument("--profile", type=str, default=default_profile, help="Target account profile name")
    parser.add_argument("--max-pc", type=int, default=default_pc, help="Max PC search queries to run in this session")
    parser.add_argument("--max-mobile", type=int, default=default_mob, help="Max Mobile search queries to run in this session")
    parser.add_argument("--jitter", type=int, default=default_jitter, help="Max random start delay in seconds (Start Jitter)")
    parser.add_argument("--headless", action="store_true", help="Launch in headless mode (default: False for stealth)")
    parser.add_argument("--skip-daily-set", action="store_true", default=default_skip_daily, help="Skip automatic Daily Set tasks")
    parser.add_argument("--no-combo", dest="combo", action="store_false", help="Run PC only (disable Mobile combo)")
    parser.add_argument("--test-telegram", action="store_true", help="Send a test message via Telegram Bot and exit")
    parser.set_defaults(combo=True)
    return parser.parse_args()


def main():
    args = parse_args()
    settings = load_settings()
    tg_token = settings.get("telegram_bot_token", "").strip()
    tg_chat_id = settings.get("telegram_chat_id", "").strip()

    if getattr(args, "test_telegram", False):
        print("=== KIỂM TRA KẾT NỐI TELEGRAM BOT ===")
        print(f"Token: {tg_token[:10]}...{tg_token[-5:]}" if len(tg_token) > 15 else f"Token: '{tg_token}'")
        print(f"Chat ID: '{tg_chat_id}'")
        test_msg = f"🤖 <b>[{PROJECT_NAME}]</b> Kiểm tra kết nối Telegram CLI thành công!\n⏱️ Thời gian: {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        ok, detail = send_telegram_report(tg_token, tg_chat_id, test_msg)
        if ok:
            print(f"[OK] THÀNH CÔNG: {detail}")
        else:
            print(f"[FAIL] THẤT BẠI: {detail}")
            print("\n[INFO] Gợi ý xử lý:")
            print("- Nếu lỗi 'chat not found': Bạn cần mở ứng dụng Telegram, tìm đến bot của bạn và bấm 'START'.")
            print("- Nếu lỗi 'Unauthorized': Token của bot không chính xác, hãy lấy lại từ @BotFather.")
            print("- Hãy đảm bảo Chat ID là số ID của bạn (lấy từ @userinfobot).")
        sys.exit(0 if ok else 1)

    def notify_tg(message: str):
        if tg_token and tg_chat_id:
            try:
                ok, detail = send_telegram_report(tg_token, tg_chat_id, message)
                if not ok:
                    log(f"[Telegram] Không gửi được: {detail}", "WARN")
            except Exception as e:
                log(f"[Telegram] Lỗi: {e}", "WARN")

    profile_name = args.profile.strip()

    # 1. Acquire Process Lock
    lock_name = f"/tmp/happyjollibee_runner_{profile_name.replace(' ', '_')}.lock"
    lock = ProcessLock(lockfile=lock_name)
    if not lock.acquire():
        log(f"Một tiến trình runner cho '{profile_name}' đang chạy. Hủy bỏ phiên này để bảo vệ dữ liệu hồ sơ.", "WARN")
        sys.exit(0)

    try:
        # 2. Start Jitter (Random delay before touching Bing servers)
        if args.jitter > 0:
            jitter_sec = random.randint(min(30, args.jitter), args.jitter)
            log(f"Kích hoạt Start Jitter: Tạm nghỉ {jitter_sec}s trước khi mở trình duyệt...", "INFO")
            time.sleep(jitter_sec)

        # 3. Check Daily State
        profile_name = args.profile.strip()
        state_file = DATA / f"daily_state_{profile_name.replace(' ', '_')}.json"
        daily_state = load_daily_state(account_name=profile_name, state_file=state_file)

        # Check if already completed today
        pc_pts = daily_state.get("pc_points", 0)
        pc_tgt = daily_state.get("pc_target", 90)
        mob_pts = daily_state.get("mobile_points", 0)
        mob_tgt = daily_state.get("mobile_target", 60)
        daily_set_done = (
            daily_state.get("daily_set_done") is True
            and daily_state.get("daily_set_incomplete_count") == 0
        )

        if pc_pts >= pc_tgt and (not args.combo or mob_pts >= mob_tgt) and (args.skip_daily_set or daily_set_done):
            log(f"Chỉ tiêu hôm nay ({daily_state['date']}) cho '{profile_name}' đã hoàn thành 100%! Thoát êm.", "SUCCESS")
            sys.exit(0)

        log(f"=== BẮT ĐẦU PHIÊN CHẠY V2.0: [{profile_name}] ===", "INFO")
        log(f"Trạng thái đầu ngày: PC {pc_pts}/{pc_tgt} | Mobile {mob_pts}/{mob_tgt} | Daily Set: {daily_set_done}", "INFO")

        profile_path = get_account_profile_path(profile_name)
        session = EdgeSession(profile_path, headless=args.headless)

        # Handle termination signals cleanly
        def sig_handler(sig, frame):
            log("Nhận tín hiệu dừng (SIGINT/SIGTERM). Đang tắt trình duyệt an toàn...", "WARN")
            try:
                session.shutdown()
            finally:
                lock.release()
                sys.exit(0)

        signal.signal(signal.SIGINT, sig_handler)
        signal.signal(signal.SIGTERM, sig_handler)

        serp_click_prob = float(settings.get("serp_click_probability", 0.35))
        enable_rss = bool(settings.get("enable_trending_rss", True))

        try:
            # 4. Prepare Desktop Browser
            log("Khởi động phiên Desktop...", "INFO")
            try:
                session.prepare(device_type="desktop", profile=profile_path)
            except Exception as e:
                if "Opening in existing browser session" in str(e) or "Singleton" in str(e):
                    log(f"Hồ sơ '{profile_name}' đang được mở bởi một cửa sổ Edge hoặc GUI khác. Bỏ qua phiên này để tránh xung đột.", "WARN")
                    sys.exit(0)
                raise

            # 5. Auth Wall Detection
            if not session.is_logged_in():
                daily_state["auth_valid"] = False
                save_daily_state(daily_state, state_file=state_file)
                err_msg = f"⚠️ [{PROJECT_NAME}] Tài khoản '<b>{profile_name}</b>' chưa đăng nhập hoặc bị văng session! Vui lòng mở GUI app.py đăng nhập lại."
                log(f"Lỗi xác thực: {profile_name} chưa đăng nhập!", "ERROR")
                notify_tg(err_msg)
                session.shutdown()
                sys.exit(1)
            else:
                daily_state["auth_valid"] = True
                save_daily_state(daily_state, state_file=state_file)

            # 6. Read Rewards status and verify Daily Set after any attempt.
            current_status = fetch_rewards_status(session.page)
            if not args.skip_daily_set and not daily_set_done:
                log("Đang kiểm tra và thực hiện Daily Set / Hoạt động thưởng...", "INFO")
                if current_status["logged_in"] and not current_status["daily_set_done"]:
                    attempted = complete_daily_set(
                        session.page, logger=log, pending_urls=current_status["daily_set_pending_urls"],
                    )
                    log(f"Daily Set: đã mở và xử lý {attempted} hoạt động.", "INFO")
                    current_status = fetch_rewards_status(session.page)

                remaining = current_status["daily_set_incomplete_count"] if current_status["logged_in"] else None
                daily_state["daily_set_incomplete_count"] = remaining
                daily_state["daily_set_done"] = remaining == 0
                save_daily_state(daily_state, state_file=state_file)
                if remaining is None:
                    log("Daily Set: Rewards chưa trả về trạng thái xác nhận. Sẽ kiểm tra lại ở phiên sau.", "WARN")
                elif remaining:
                    log(f"Daily Set: Rewards còn ghi nhận {remaining} nhiệm vụ chưa hoàn thành.", "WARN")
                else:
                    log("Daily Set: Rewards đã xác nhận hoàn thành.", "SUCCESS")

            # 7. Initialize points from the latest Rewards status.
            if current_status["logged_in"]:
                pc_pts = current_status.get("pc_progress", pc_pts)
                pc_tgt = current_status.get("pc_max", pc_tgt)
                mob_pts = current_status.get("mobile_progress", mob_pts)
                mob_tgt = current_status.get("mobile_max", mob_tgt)
                total_pts = current_status.get("total_points", daily_state.get("total_points", 0))
                daily_state["pc_points"] = pc_pts
                daily_state["pc_target"] = pc_tgt
                daily_state["mobile_points"] = mob_pts
                daily_state["mobile_target"] = mob_tgt
                daily_state["total_points"] = total_pts
                save_daily_state(daily_state, state_file=state_file)

                log(f"Trạng thái tài khoản: Tổng điểm khả dụng: {total_pts:,} | PC: {pc_pts}/{pc_tgt} | Mobile: {mob_pts}/{mob_tgt}", "INFO")
            else:
                total_pts = daily_state.get("total_points", 0)

            # 8. Closed-Loop PC Search Execution (Batches of K=3)
            consecutive_cooldowns = 0
            k_batch = 3
            needed_pc_searches = max(0, math.ceil((pc_tgt - pc_pts) / 3))
            pc_budget = min(args.max_pc, needed_pc_searches if needed_pc_searches > 0 else args.max_pc)

            log(f"Kế hoạch PC: Thực hiện tối đa {pc_budget} truy vấn (Thiếu ~{needed_pc_searches} truy vấn để đạt trần {pc_tgt} điểm)", "INFO")

            pc_done = 0
            while pc_done < pc_budget and pc_pts < pc_tgt:
                batch_size = min(k_batch, pc_budget - pc_done)
                queries = build_chained_queries(batch_size, enable_trending=enable_rss)
                pts_before_batch = pc_pts
                total_before_batch = total_pts

                for q in queries:
                    log(f"[Desktop] ({pc_done + 1}/{pc_budget}) Tìm kiếm: \"{q}\"", "INFO")
                    from threading import Event
                    dummy_cancel = Event()
                    session.search(q, cancel=dummy_cancel, device_type="desktop", profile=profile_path, serp_click_prob=serp_click_prob, logger=log)
                    pc_done += 1
                    # Natural interval between queries
                    time.sleep(random.uniform(4.0, 8.0))

                # Inspect points after batch
                time.sleep(2.0)
                status_after = fetch_rewards_status(session.page)
                pts_after = status_after.get("pc_progress", pc_pts)
                total_after = status_after.get("total_points", total_pts)

                points_increased = (pts_after > pts_before_batch) or (total_after > total_before_batch)

                if points_increased:
                    # Points increased! Reset cooldown tracker
                    consecutive_cooldowns = 0
                    daily_state["in_cooldown"] = False
                    daily_state["cooldown_until"] = 0
                    if pts_after > pts_before_batch:
                        log(f"-> Điểm PC đã tăng: {pts_before_batch} -> {pts_after}/{pc_tgt}", "SUCCESS")
                        pc_pts = pts_after
                    elif total_after > total_before_batch:
                        diff = total_after - total_before_batch
                        log(f"-> Tổng điểm tài khoản đã tăng: {total_before_batch:,} -> {total_after:,} (+{diff} điểm)", "SUCCESS")
                        pc_pts = min(pc_tgt, pc_pts + diff)

                    total_pts = total_after
                    daily_state["pc_points"] = pc_pts
                    daily_state["total_points"] = total_pts
                    save_daily_state(daily_state, state_file=state_file)
                else:
                    if pc_pts >= pc_tgt:
                        log("Đã đạt trần điểm PC tối đa. Dừng chuỗi tìm kiếm PC.", "SUCCESS")
                        break

                    # Points did not increase: Cooldown detected!
                    consecutive_cooldowns += 1
                    daily_state["cooldown_count"] = daily_state.get("cooldown_count", 0) + 1

                    cooldown_range = settings.get("cooldown_sleep_range", [960, 1260])
                    sleep_time = random.randint(cooldown_range[0], cooldown_range[1])
                    daily_state["in_cooldown"] = True
                    daily_state["cooldown_until"] = time.time() + sleep_time
                    save_daily_state(daily_state, state_file=state_file)

                    msg_cool = f"[COOLDOWN_DETECTED] Điểm không tăng sau {batch_size} lượt tìm kiếm. Nghỉ {sleep_time // 60} phút..."
                    log(msg_cool, "WARN")
                    notify_tg(f"⏳ [{PROJECT_NAME}] Phát hiện Cooldown trên '<b>{profile_name}</b>'. Đang nghỉ {sleep_time // 60} phút...")

                    # Close browser to free RAM during cooldown sleep
                    session.close()

                    if consecutive_cooldowns >= 3:
                        log("Dính Cooldown 3 lần liên tiếp. Tạm dừng phiên PC hiện tại.", "WARN")
                        break

                    time.sleep(sleep_time)
                    daily_state["in_cooldown"] = False
                    daily_state["cooldown_until"] = 0
                    save_daily_state(daily_state, state_file=state_file)
                    # Reopen browser session after cooldown
                    session.prepare(device_type="desktop", profile=profile_path)

            # 9. Closed-Loop Mobile Search Execution (Batches of K=3)
            if args.combo and mob_pts < mob_tgt:
                log("Đóng phiên PC, tạm dừng 30s-60s để đảm bảo tính nhất quán phần cứng trước khi mở Mobile...", "INFO")
                session.close()
                time.sleep(random.uniform(30.0, 60.0))

                log("Khởi động phiên Mobile (Android Emulation)...", "INFO")
                session.prepare(device_type="android", profile=profile_path)

                needed_mob_searches = max(0, math.ceil((mob_tgt - mob_pts) / 3))
                mob_budget = min(args.max_mobile, needed_mob_searches if needed_mob_searches > 0 else args.max_mobile)
                log(f"Kế hoạch Mobile: Thực hiện tối đa {mob_budget} truy vấn (Thiếu ~{needed_mob_searches} truy vấn để đạt trần {mob_tgt} điểm)", "INFO")

                mob_done = 0
                consecutive_cooldowns = 0

                while mob_done < mob_budget and mob_pts < mob_tgt:
                    batch_size = min(k_batch, mob_budget - mob_done)
                    queries = build_chained_queries(batch_size, enable_trending=enable_rss)
                    pts_before_batch = mob_pts
                    total_before_batch = total_pts

                    for q in queries:
                        log(f"[Mobile] ({mob_done + 1}/{mob_budget}) Tìm kiếm: \"{q}\"", "INFO")
                        from threading import Event
                        dummy_cancel = Event()
                        session.search(q, cancel=dummy_cancel, device_type="android", profile=profile_path, serp_click_prob=serp_click_prob, logger=log)
                        mob_done += 1
                        time.sleep(random.uniform(4.0, 8.0))

                    time.sleep(2.0)
                    status_after = fetch_rewards_status(session.page)
                    pts_after = status_after.get("mobile_progress", mob_pts)
                    total_after = status_after.get("total_points", total_pts)

                    points_increased = (pts_after > pts_before_batch) or (total_after > total_before_batch)

                    if points_increased:
                        consecutive_cooldowns = 0
                        daily_state["in_cooldown"] = False
                        daily_state["cooldown_until"] = 0
                        if pts_after > pts_before_batch:
                            log(f"-> Điểm Mobile đã tăng: {pts_before_batch} -> {pts_after}/{mob_tgt}", "SUCCESS")
                            mob_pts = pts_after
                        elif total_after > total_before_batch:
                            diff = total_after - total_before_batch
                            log(f"-> Tổng điểm tài khoản đã tăng: {total_before_batch:,} -> {total_after:,} (+{diff} điểm)", "SUCCESS")
                            mob_pts = min(mob_tgt, mob_pts + diff)

                        total_pts = total_after
                        daily_state["mobile_points"] = mob_pts
                        daily_state["total_points"] = total_pts
                        save_daily_state(daily_state, state_file=state_file)
                    else:
                        if mob_pts >= mob_tgt:
                            log("Đã đạt trần điểm Mobile tối đa. Dừng chuỗi tìm kiếm Mobile.", "SUCCESS")
                            break

                        consecutive_cooldowns += 1
                        daily_state["cooldown_count"] = daily_state.get("cooldown_count", 0) + 1

                        cooldown_range = settings.get("cooldown_sleep_range", [960, 1260])
                        sleep_time = random.randint(cooldown_range[0], cooldown_range[1])
                        daily_state["in_cooldown"] = True
                        daily_state["cooldown_until"] = time.time() + sleep_time
                        save_daily_state(daily_state, state_file=state_file)

                        log(f"[COOLDOWN_DETECTED] Điểm Mobile không tăng. Nghỉ {sleep_time // 60} phút...", "WARN")
                        session.close()

                        if consecutive_cooldowns >= 3:
                            log("Dính Cooldown Mobile 3 lần liên tiếp. Tạm dừng phiên Mobile.", "WARN")
                            break

                        time.sleep(sleep_time)
                        daily_state["in_cooldown"] = False
                        daily_state["cooldown_until"] = 0
                        save_daily_state(daily_state, state_file=state_file)
                        session.prepare(device_type="android", profile=profile_path)

            # 10. Final Status Inspection & Daily State Finalization
            log("Thu thập trạng thái tổng kết cuối phiên...", "INFO")
            final_status = fetch_rewards_status(session.page) if session.page is not None else None
            if final_status and final_status["logged_in"]:
                pc_pts = final_status.get("pc_progress", pc_pts)
                pc_tgt = final_status.get("pc_max", pc_tgt)
                mob_pts = final_status.get("mobile_progress", mob_pts)
                mob_tgt = final_status.get("mobile_max", mob_tgt)
                total_pts = final_status.get("total_points", total_pts)
            session.shutdown()

            daily_state["pc_points"] = pc_pts
            daily_state["pc_target"] = pc_tgt
            daily_state["mobile_points"] = mob_pts
            daily_state["mobile_target"] = mob_tgt
            daily_state["total_points"] = total_pts
            daily_state["sessions_completed_today"] = daily_state.get("sessions_completed_today", 0) + 1
            daily_state["last_run_timestamp"] = datetime.now().isoformat()
            save_daily_state(daily_state, state_file=state_file)

            summary_msg = (
                f"🎉 <b>[{PROJECT_NAME}] Hoàn thành phiên chạy</b>\n"
                f"👤 Tài khoản: <code>{profile_name}</code>\n"
                f"💻 Desktop: {daily_state['pc_points']}/{daily_state['pc_target']}\n"
                f"📱 Mobile: {daily_state['mobile_points']}/{daily_state['mobile_target']}\n"
                f"🌟 Tổng điểm khả dụng: {daily_state['total_points']:,}\n"
                f"⏱️ Hoàn tất lúc: {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
            )
            log("=== KẾT THÚC PHIÊN CHẠY THÀNH CÔNG ===", "SUCCESS")
            log(f"Tổng kết: PC {daily_state['pc_points']}/{daily_state['pc_target']} | Mobile {daily_state['mobile_points']}/{daily_state['mobile_target']} | Điểm: {daily_state['total_points']}", "SUCCESS")
            notify_tg(summary_msg)

        finally:
            session.shutdown()

    finally:
        lock.release()


if __name__ == "__main__":
    main()
