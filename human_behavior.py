"""Human-fidelity behavioral simulation engine for HappyJollibee.

Provides biological-grade mouse movements (Cubic Bezier + Fitts's Law + Overshoot),
natural typing with typos and Backspace, inertial wheel scrolling, and organic SERP
interaction (dwell time, browsing results, returning to search).
"""
from __future__ import annotations

import math
import random
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

# Current mouse position tracking per page (page id -> (x, y))
_MOUSE_POSITIONS: dict[int, tuple[float, float]] = {}


def _get_current_pos(page: Page) -> tuple[float, float]:
    page_id = id(page)
    if page_id in _MOUSE_POSITIONS:
        return _MOUSE_POSITIONS[page_id]
    # Default to center of typical viewport
    vp = page.viewport_size or {"width": 1280, "height": 720}
    pos = (vp["width"] / 2.0, vp["height"] / 2.0)
    _MOUSE_POSITIONS[page_id] = pos
    return pos


def _set_current_pos(page: Page, x: float, y: float) -> None:
    _MOUSE_POSITIONS[id(page)] = (x, y)


def bezier_mouse_move(
    page: Page,
    target_x: float,
    target_y: float,
    steps: int | None = None,
    cancel=None,
) -> None:
    """Move mouse along a natural Cubic Bezier trajectory with non-linear velocity,

    overshoot simulation and human micro-jitter.
    """
    if cancel is not None and cancel.is_set():
        return

    x0, y0 = _get_current_pos(page)
    dx = target_x - x0
    dy = target_y - y0
    distance = math.hypot(dx, dy)

    if distance < 5:
        page.mouse.move(target_x, target_y)
        _set_current_pos(page, target_x, target_y)
        return

    # Calculate steps proportional to Fitts's Law
    if steps is None:
        steps = max(25, min(65, int(15 + 10 * math.log2(distance / 25.0 + 1))))

    # Normal vector perpendicular to trajectory
    nx = -dy / distance
    ny = dx / distance

    # Deviation for 2 control points (+- 15% to +- 35% of distance)
    dev1 = random.uniform(0.15, 0.35) * distance * random.choice([-1.0, 1.0])
    dev2 = random.uniform(0.15, 0.35) * distance * random.choice([-1.0, 1.0])

    p1_x = x0 + 0.33 * dx + dev1 * nx
    p1_y = y0 + 0.33 * dy + dev1 * ny

    p2_x = x0 + 0.67 * dx + dev2 * nx
    p2_y = y0 + 0.67 * dy + dev2 * ny

    # Overshoot check (25% chance when distance > 300px)
    do_overshoot = distance > 300 and random.random() < 0.25
    dest_x = target_x
    dest_y = target_y

    if do_overshoot:
        over_dist = random.uniform(4.0, 12.0)
        dest_x = target_x + (dx / distance) * over_dist
        dest_y = target_y + (dy / distance) * over_dist

    # Interpolate along Cubic Bezier with Ease-In-Out S-curve
    for i in range(1, steps + 1):
        if cancel is not None and cancel.is_set():
            return

        t = i / float(steps)
        # S-curve ease-in-out: s(t) = t^2 * (3 - 2t)
        s = t * t * (3.0 - 2.0 * t)

        bx = (
            (1.0 - s) ** 3 * x0
            + 3.0 * (1.0 - s) ** 2 * s * p1_x
            + 3.0 * (1.0 - s) * s**2 * p2_x
            + s**3 * dest_x
        )
        by = (
            (1.0 - s) ** 3 * y0
            + 3.0 * (1.0 - s) ** 2 * s * p1_y
            + 3.0 * (1.0 - s) * s**2 * p2_y
            + s**3 * dest_y
        )

        # Micro-jitter noise (+- 1.2px)
        jitter_x = random.uniform(-1.2, 1.2)
        jitter_y = random.uniform(-1.2, 1.2)

        page.mouse.move(bx + jitter_x, by + jitter_y)
        time.sleep(random.uniform(0.004, 0.012))

    # Correct from overshoot if needed
    if do_overshoot:
        corr_steps = random.randint(4, 7)
        for j in range(1, corr_steps + 1):
            ct = j / float(corr_steps)
            cx = dest_x + (target_x - dest_x) * ct + random.uniform(-0.8, 0.8)
            cy = dest_y + (target_y - dest_y) * ct + random.uniform(-0.8, 0.8)
            page.mouse.move(cx, cy)
            time.sleep(random.uniform(0.008, 0.018))

    page.mouse.move(target_x, target_y)
    _set_current_pos(page, target_x, target_y)


def human_click(page: Page, locator: Locator | str, cancel=None) -> None:
    """Move naturally to element via Bezier trajectory, pause, and click with human hold time."""
    if cancel is not None and cancel.is_set():
        return

    loc = page.locator(locator) if isinstance(locator, str) else locator
    try:
        loc.first.wait_for(state="visible", timeout=8000)
        # Ensure element is scrolled into visible viewport first
        loc.first.scroll_into_view_if_needed(timeout=4000)
        time.sleep(random.uniform(0.12, 0.28))
        box = loc.first.bounding_box()
    except Exception:
        box = None

    if box is None:
        # Fallback to standard click if bounding box unavailable
        loc.first.click(timeout=8000)
        return

    # Check if bounding box is inside visible viewport
    vp = page.viewport_size or {"width": 1280, "height": 720}
    if box["y"] < 0 or box["y"] >= vp["height"] or box["x"] < 0 or box["x"] >= vp["width"]:
        loc.first.click(timeout=8000)
        return

    # Random coordinate in safe inner zone [25% .. 75%]
    target_x = box["x"] + box["width"] * random.uniform(0.25, 0.75)
    target_y = box["y"] + box["height"] * random.uniform(0.25, 0.75)

    bezier_mouse_move(page, target_x, target_y, cancel=cancel)

    # Hover dwell (60ms - 180ms)
    time.sleep(random.uniform(0.06, 0.18))
    if cancel is not None and cancel.is_set():
        return

    # Mouse down, hold 45ms - 110ms, mouse up
    page.mouse.down()
    time.sleep(random.uniform(0.045, 0.110))
    page.mouse.up()


def human_type(page: Page, locator: Locator | str, text: str, cancel=None) -> None:
    """Type text with realistic per-character delays, space pauses, and 3.5% typo-correction rate."""
    if cancel is not None and cancel.is_set():
        return

    loc = page.locator(locator) if isinstance(locator, str) else locator
    human_click(page, loc, cancel=cancel)
    loc.first.fill("")

    typo_chars = "asdfghjklqwertyuiopzxcvbnm"

    for character in text:
        if cancel is not None and cancel.is_set():
            return

        # 3.5% chance to make a typo on alphabetic characters
        if character.isalpha() and random.random() < 0.035:
            typo_char = random.choice(typo_chars)
            loc.first.press_sequentially(typo_char, delay=random.randint(40, 75))
            # Human realization delay: 180ms - 320ms
            time.sleep(random.uniform(0.18, 0.32))
            if cancel is not None and cancel.is_set():
                return
            loc.first.press("Backspace")
            # Brief recovery pause: 100ms - 200ms
            time.sleep(random.uniform(0.10, 0.20))

        # Space has longer pause (70-130ms), standard chars (35-60ms)
        char_delay = random.randint(70, 130) if character == " " else random.randint(35, 60)
        loc.first.press_sequentially(character, delay=char_delay)

    # Dwell pause after finishing query (350ms - 700ms) before pressing Enter
    time.sleep(random.uniform(0.35, 0.70))


def inertial_scroll(
    page: Page,
    total_px: int = 500,
    direction: str = "down",
    cancel=None,
) -> None:
    """Simulate human wheel flick with exponentially decaying impulse bursts and reading pauses."""
    if cancel is not None and cancel.is_set():
        return

    sign = 1 if direction == "down" else -1
    # Generate 4-7 impulse bursts whose sum approximately equals total_px
    impulses = [120, 95, 70, 45, 25, 12, 6]
    scale = total_px / sum(impulses)

    for imp in impulses:
        if cancel is not None and cancel.is_set():
            return
        delta_y = int(imp * scale * sign)
        page.mouse.wheel(0, delta_y)
        time.sleep(random.uniform(0.018, 0.038))

    # Reading pause after impulse (1.2s - 2.8s)
    time.sleep(random.uniform(1.2, 2.8))

    # 20% chance to back-scroll slightly (review previous snippet)
    if random.random() < 0.20 and direction == "down":
        if cancel is not None and cancel.is_set():
            return
        back_px = random.randint(120, 260)
        back_impulses = [70, 45, 20, 8]
        b_scale = back_px / sum(back_impulses)
        for b_imp in back_impulses:
            page.mouse.wheel(0, int(-b_imp * b_scale))
            time.sleep(random.uniform(0.015, 0.030))
        time.sleep(random.uniform(0.6, 1.2))


def engage_serp_results(
    page: Page,
    cancel=None,
    force_click: bool = False,
    probability: float = 0.25,
    logger=None,
) -> bool:
    """Simulate authentic post-search engagement on Bing results page.

    - Quick scan: 1 - 2 scroll bursts (2.0s - 4.5s) skimming SERP.
    - Deep engagement: Click organic result (rank 1 to 3), dwell and browse target site for 5-10s,
      then close the tab or navigate back to search.
    """
    if cancel is not None and cancel.is_set():
        return False

    # Initial glance at first results (1.0s - 2.0s)
    time.sleep(random.uniform(1.0, 2.0))

    # Decide if this search gets deep organic click-through
    do_deep_click = force_click or (random.random() < probability)

    if not do_deep_click:
        # Quick browse: 1 - 2 scroll bursts
        num_bursts = random.randint(1, 2)
        for _ in range(num_bursts):
            if cancel is not None and cancel.is_set():
                return False
            inertial_scroll(page, total_px=random.randint(250, 480), direction="down", cancel=cancel)
            if random.random() < 0.35:
                time.sleep(random.uniform(0.5, 1.2))
                inertial_scroll(page, total_px=random.randint(150, 280), direction="up", cancel=cancel)
        return False

    # Deep engagement: find organic search result links (rank 1 to 3)
    try:
        candidates = page.locator("#b_results > li.b_algo h2 a, .b_algo h2 a, #b_results .b_algo a[href^='http']:not([href*='bing.com']):not([href*='microsoft.com'])")
        count = candidates.count()

        if count == 0:
            candidates = page.locator("#b_results h2 a, li.b_algo h2 a")
            count = candidates.count()

        if count == 0:
            inertial_scroll(page, total_px=random.randint(300, 500), direction="down", cancel=cancel)
            return False

        # Pick one among top 1 to 3 results as requested
        max_rank = min(3, count)
        chosen_rank = random.randint(0, max_rank - 1)
        target_link = candidates.nth(chosen_rank)

        try:
            raw_title = target_link.inner_text().strip().replace("\n", " ")
            link_title = raw_title[:60] + "..." if len(raw_title) > 60 else raw_title
        except Exception:
            link_title = f"Kết quả #{chosen_rank + 1}"

        if logger:
            logger(f"[Hành vi] Nhấp vào kết quả #{chosen_rank + 1}: \"{link_title}\"", "INFO")

        # Scroll target into view
        try:
            target_link.scroll_into_view_if_needed(timeout=3000)
            time.sleep(random.uniform(0.4, 0.9))
        except Exception:
            pass

        context = page.context
        new_page = None
        prev_pages_count = len(context.pages)

        # Attempt click and track potential new tab
        try:
            with context.expect_page(timeout=4000) as new_page_info:
                human_click(page, target_link, cancel=cancel)
            new_page = new_page_info.value
        except Exception:
            if len(context.pages) > prev_pages_count:
                new_page = context.pages[-1]

        # Case 1: Opened in a new tab
        if new_page is not None and not new_page.is_closed():
            try:
                new_page.bring_to_front()
                try:
                    new_page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:
                    pass

                dwell_sec = random.uniform(5.0, 10.0)
                if logger:
                    logger(f"[Hành vi] Đang xem trang web trong {int(dwell_sec)}s (cuộn đọc bài viết)...", "INFO")

                start_dwell = time.time()
                while time.time() - start_dwell < dwell_sec:
                    if cancel is not None and cancel.is_set():
                        break
                    inertial_scroll(new_page, total_px=random.randint(260, 480), direction="down", cancel=cancel)
                    time.sleep(random.uniform(1.2, 2.4))

                if logger:
                    logger("[Hành vi] Đã xem xong bài viết. Đóng tab và quay lại tìm kiếm.", "INFO")

                new_page.close()
                # Ensure no stray tabs remain open
                for extra_p in list(context.pages):
                    if extra_p != page and not extra_p.is_closed():
                        try:
                            extra_p.close()
                        except Exception:
                            pass
                page.bring_to_front()
                time.sleep(random.uniform(1.0, 2.0))
                return True
            except Exception:
                try:
                    if not new_page.is_closed():
                        new_page.close()
                except Exception:
                    pass
                page.bring_to_front()

        # Case 2: Navigated in current tab
        elif "bing.com/search" not in page.url.lower():
            try:
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:
                    pass

                dwell_sec = random.uniform(5.0, 10.0)
                if logger:
                    logger(f"[Hành vi] Đang xem trang web trong {int(dwell_sec)}s (cuộn đọc bài viết)...", "INFO")

                start_dwell = time.time()
                while time.time() - start_dwell < dwell_sec:
                    if cancel is not None and cancel.is_set():
                        break
                    inertial_scroll(page, total_px=random.randint(260, 480), direction="down", cancel=cancel)
                    time.sleep(random.uniform(1.2, 2.4))

                if logger:
                    logger("[Hành vi] Đã xem xong bài viết. Bấm Back quay lại tìm kiếm.", "INFO")

                page.go_back(wait_until="domcontentloaded", timeout=8000)
                time.sleep(random.uniform(1.0, 2.0))
                return True
            except Exception:
                if "bing.com" not in page.url.lower():
                    page.goto("https://www.bing.com/", wait_until="domcontentloaded", timeout=15000)

        else:
            # Fallback scroll if link didn't navigate
            inertial_scroll(page, total_px=random.randint(300, 480), direction="down", cancel=cancel)

    except Exception:
        try:
            inertial_scroll(page, total_px=350, direction="down", cancel=cancel)
        except Exception:
            pass

    return False
