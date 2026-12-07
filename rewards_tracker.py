"""Real-time Microsoft Rewards points inspection and Daily Set completion engine (V2.0).

Enables closed-loop feedback by inspecting actual earned points, tracking daily sets,
and detecting cooldown states without relying on blind query counting.
"""
from __future__ import annotations

import json
import re
import time
from contextlib import suppress
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

from human_behavior import human_click, inertial_scroll


def is_logged_in_page(page: Page) -> bool:
    """Check if current page indicates an active authenticated Microsoft account."""
    url = page.url.lower()
    if "login.live.com" in url or "signup" in url:
        return False

    try:
        # Check flyout panel state
        if "panelflyout" in url:
            vm = page.evaluate("() => window.flyoutViewModel || null")
            if vm and isinstance(vm, dict) and vm.get("userInfo"):
                return True

        # If redirected to Rewards landing/about page with sign-in prompt
        if "rewards.bing.com/about" in url:
            sign_in_link = page.locator("a:has-text('Sign in'), a:has-text('Đăng nhập'), button:has-text('Sign in')")
            if sign_in_link.count() > 0 and sign_in_link.first.is_visible():
                return False

        # If on rewards.bing.com/dashboard and available points or streak is shown, user is logged in
        if "rewards.bing.com/dashboard" in url:
            pts_exist = page.locator(":text-matches('Available points|Điểm khả dụng|Daily streak|Chuỗi hàng ngày', 'i')")
            if pts_exist.count() > 0:
                return True

        # If on bing.com, check user display name or avatar container vs sign-in button
        if "bing.com" in url:
            user_id = page.locator("#id_n, #id_a, #b_id_rh, .id_rh")
            if user_id.count() > 0 and user_id.first.is_visible() and user_id.first.inner_text().strip():
                return True

            sign_in_btn = page.locator("#id_s:has-text('Sign in'), #id_s:has-text('Đăng nhập')")
            if sign_in_btn.count() > 0 and sign_in_btn.first.is_visible():
                return False
    except Exception:
        pass

    return True


def fetch_rewards_status(page: Page, cancel=None) -> dict:
    """Inspect actual points, PC/Mobile progress, and Daily Set status via authoritative flyout panel with dashboard fallback."""
    if cancel is not None and cancel.is_set():
        return {
            "logged_in": False,
            "total_points": 0,
            "pc_progress": 0,
            "pc_max": 90,
            "mobile_progress": 0,
            "mobile_max": 60,
            "daily_set_done": False,
            "daily_set_incomplete_count": None,
            "daily_set_pending_urls": None,
        }

    status = {
        "logged_in": True,
        "total_points": 0,
        "pc_progress": 0,
        "pc_max": 90,
        "mobile_progress": 0,
        "mobile_max": 60,
        "daily_set_done": False,
        "daily_set_incomplete_count": None,
        "daily_set_pending_urls": None,
    }

    # =========================================================================
    # 1. PRIMARY SOURCE OF TRUTH: Bing Rewards Panel Flyout API
    # Host: https://www.bing.com/rewards/panelflyout
    # Contains the exact breakdown: ENStar_searchsrhptsexp2_global_level2_PC (90)
    # and ENStar_searchsrhptsexp2_global_mobile (60)
    # =========================================================================
    try:
        page.goto("https://www.bing.com/rewards/panelflyout", wait_until="domcontentloaded", timeout=20000)
        time.sleep(1.5)

        if "login.live.com" in page.url.lower():
            status["logged_in"] = False
            return status

        vm = None
        try:
            vm = page.evaluate("() => window.flyoutViewModel || null")
        except Exception:
            pass

        if vm and isinstance(vm, dict) and vm.get("userInfo"):
            user_info = vm["userInfo"]
            status["logged_in"] = True
            try:
                status["total_points"] = int(user_info.get("balance", 0))
            except (ValueError, TypeError):
                pass

            today_str = date.today().strftime("%Y%m%d")
            daily_offers = []
            found_pc = False
            found_mob = False

            for promo in user_info.get("promotions", []):
                name = promo.get("name", "")
                name_lower = name.lower()
                attrs = promo.get("attributes", {})
                title = str(attrs.get("title", "")).lower()

                # PC Search breakdown
                if ("level2_pc" in name_lower or ("pc" in name_lower and "search" in name_lower) or title == "pc search") and not found_pc:
                    try:
                        status["pc_progress"] = int(attrs.get("progress", status["pc_progress"]))
                        status["pc_max"] = int(attrs.get("max", status["pc_max"]))
                        found_pc = True
                    except (ValueError, TypeError):
                        pass

                # Mobile Search breakdown
                elif (("mobile" in name_lower and "search" in name_lower) or title == "mobile search") and not found_mob:
                    try:
                        status["mobile_progress"] = int(attrs.get("progress", status["mobile_progress"]))
                        status["mobile_max"] = int(attrs.get("max", status["mobile_max"]))
                        found_mob = True
                    except (ValueError, TypeError):
                        pass

                # Today's Daily Set tiles
                if f"dailyset_{today_str}" in name_lower:
                    daily_offers.append((str(attrs.get("complete", "")).lower(), attrs.get("destination")))

            if daily_offers and all(flag in ("true", "false") for flag, _ in daily_offers):
                pending = [destination for flag, destination in daily_offers if flag == "false"]
                status["daily_set_incomplete_count"] = len(pending)
                status["daily_set_done"] = not pending
                status["daily_set_pending_urls"] = [url for url in pending if isinstance(url, str) and url]

            if found_pc or found_mob or status["total_points"] > 0:
                return status
    except Exception:
        pass

    # =========================================================================
    # 2. FALLBACK: rewards.bing.com/dashboard (Text Regex Parsing)
    # =========================================================================
    try:
        if "rewards.bing.com/dashboard" not in page.url:
            page.goto("https://rewards.bing.com/dashboard", wait_until="domcontentloaded", timeout=25000)
            time.sleep(2.5)

        if "rewards.bing.com/about" in page.url:
            page.goto("https://rewards.bing.com/pointsbreakdown", wait_until="domcontentloaded", timeout=20000)
            time.sleep(2.5)

        if not is_logged_in_page(page):
            status["logged_in"] = False
            return status

        page_text = page.inner_text("body", timeout=5000)

        # Total points
        pts_match = re.search(
            r"(?:Available\s+points|Điểm\s+khả\s+dụng|Điểm\s+có\s+sẵn|Tổng\s+số\s+điểm)[^\d\n\r]{0,30}[\n\r\s]*(\d{1,3}(?:[,\.]\d{3})*|\d+)",
            page_text,
            re.IGNORECASE,
        )
        if not pts_match:
            pts_match = re.search(
                r"(\d{1,3}(?:[,\.]\d{3})*|\d+)\s*(?:points|điểm|khả dụng|pts)",
                page_text,
                re.IGNORECASE,
            )
        if pts_match:
            raw_pts = pts_match.group(1).replace(",", "").replace(".", "")
            try:
                status["total_points"] = int(raw_pts)
            except ValueError:
                pass

        # Try opening breakdown modal if present
        try:
            breakdown_link = page.locator("#pointBreakdown, a:has-text('Points breakdown'), a:has-text('Bảng phân tích điểm')").first
            if breakdown_link.count() > 0 and breakdown_link.is_visible():
                human_click(page, breakdown_link, cancel=cancel)
                time.sleep(1.5)
                page_text = page.inner_text("body", timeout=5000)
        except Exception:
            pass

        pc_matches = re.findall(
            r"(?:PC|Desktop|máy\s+tính)[^\n\r\d]{0,40}?(\d+)\s*/\s*(\d+)",
            page_text,
            re.IGNORECASE,
        )
        if pc_matches:
            try:
                status["pc_progress"] = int(pc_matches[0][0])
                status["pc_max"] = int(pc_matches[0][1])
            except (ValueError, IndexError):
                pass

        mob_matches = re.findall(
            r"(?:Mobile|di\s+động|điện\s+thoại)[^\n\r\d]{0,40}?(\d+)\s*/\s*(\d+)",
            page_text,
            re.IGNORECASE,
        )
        if mob_matches:
            try:
                status["mobile_progress"] = int(mob_matches[0][0])
                status["mobile_max"] = int(mob_matches[0][1])
            except (ValueError, IndexError):
                pass

    except Exception:
        pass

    return status


def _daily_activity_links(page: Page, pending_urls: list[str] | None, cancel=None) -> list[Locator]:
    section = page.locator("#dailyset")
    if section.count():
        if not pending_urls:
            return []

        toggle = section.locator("button[aria-controls][aria-expanded='false']").first
        if toggle.is_visible():
            human_click(page, toggle, cancel=cancel)
            if cancel is not None and cancel.is_set():
                return []

        links = section.locator("a[href]")
        links.first.wait_for(state="attached", timeout=8000)
        hrefs = links.evaluate_all(
            """(links, pending) => {
                const destinations = new Set();
                for (const url of pending) {
                    try {
                        destinations.add(new URL(url, document.baseURI).href);
                    } catch {
                        // A malformed destination cannot match a dashboard link.
                    }
                }
                return [...new Set(links.filter(link => destinations.has(link.href))
                    .map(link => link.getAttribute('href')))];
            }""",
            pending_urls,
        )
        return [section.locator(f"a[href={json.dumps(href, ensure_ascii=False)}]").first for href in hrefs]

    legacy_links = []
    for card in page.locator("mee-card, .daily-set-card").all():
        card_html = card.inner_html()
        has_points = re.search(r"\+\s*\d+|\b\d+\s*(?:points?\b|điểm\b)", card.inner_text(), re.I)
        is_checked = any(marker in card_html.lower() for marker in (
            "f-checkmark", "mee-icon-checkmark", "completed", "hoàn thành",
        ))
        if has_points and not is_checked:
            legacy_links.append(card.locator("a").first)
    return legacy_links


def complete_daily_set(page: Page, cancel=None, logger=None, *, pending_urls: list[str] | None = None) -> int:
    """Attempt unfinished activity tiles and return the number opened and processed."""
    if cancel is not None and cancel.is_set():
        return 0

    from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

    attempted_count = 0

    try:
        if "rewards.bing.com/dashboard" not in page.url:
            page.goto("https://rewards.bing.com/dashboard", wait_until="domcontentloaded", timeout=25000)
        page.locator("#dailyset, mee-card, .daily-set-card").first.wait_for(state="attached", timeout=10000)
        links = _daily_activity_links(page, pending_urls, cancel=cancel)
        if logger is not None:
            logger(f"Daily Set: tìm thấy {len(links)} thẻ chưa hoàn thành có thể mở trên dashboard.")

        for i, link in enumerate(links, 1):
            if cancel is not None and cancel.is_set():
                break

            activity_page = None
            try:
                if not link.is_visible():
                    continue

                dashboard_url = page.url
                try:
                    with page.expect_popup(timeout=8000) as popup_info:
                        human_click(page, link, cancel=cancel)
                        if cancel is not None and cancel.is_set():
                            raise InterruptedError("cancelled")
                    activity_page = popup_info.value
                except InterruptedError:
                    break
                except PlaywrightTimeoutError:
                    if page.url == dashboard_url:
                        raise
                    activity_page = page

                activity_page.wait_for_load_state("domcontentloaded", timeout=12000)

                # Solve activity based on page type
                _solve_activity_page(activity_page, cancel=cancel)
                attempted_count += 1

            except Exception as exc:
                if logger is not None:
                    logger(f"Daily Set: không xử lý được thẻ {i} ({type(exc).__name__}).", "WARN")
            finally:
                if activity_page is page:
                    page.go_back(wait_until="domcontentloaded", timeout=25000)
                elif activity_page is not None:
                    with suppress(PlaywrightError):
                        activity_page.close()
            if activity_page is not None:
                time.sleep(2.0)

    except Exception as exc:
        if logger is not None:
            logger(f"Daily Set: lỗi khi quét dashboard ({type(exc).__name__}).", "WARN")

    return attempted_count


def _solve_activity_page(page: Page, cancel=None) -> None:
    """Identify and solve specific activity types: Poll, Quiz, or Link Exploration."""
    if cancel is not None and cancel.is_set():
        return

    time.sleep(2.0)

    try:
        # 1. Type: Daily Poll (has 2 poll choices)
        poll_choices = page.locator(".btOption, #btoption0, #btoption1, .bt_choice, [id*='btoption']")
        if poll_choices.count() > 0:
            import random
            choice_idx = random.randint(0, poll_choices.count() - 1)
            human_click(page, poll_choices.nth(choice_idx), cancel=cancel)
            time.sleep(3.0)
            return

        # 2. Type: Quiz / This or That / Supersonic (multiple rounds of questions)
        quiz_options = page.locator(".rqOption, [id*='rqOption'], .bt_answer, [class*='optionText']")
        if quiz_options.count() > 0:
            for _ in range(10):  # Maximum 10 rounds to avoid infinite loop
                if cancel is not None and cancel.is_set():
                    return

                opts = page.locator(".rqOption, [id*='rqOption'], .bt_answer")
                if opts.count() == 0:
                    break

                # Pick an answer
                try:
                    target_opt = opts.first
                    if target_opt.is_visible():
                        human_click(page, target_opt, cancel=cancel)
                        time.sleep(2.5)
                    else:
                        break
                except Exception:
                    break
            return

        # 3. Type: Informational link / Explore article
        # Dwell and scroll 5-8 seconds naturally
        inertial_scroll(page, total_px=400, direction="down", cancel=cancel)
        time.sleep(3.0)

    except Exception:
        pass
