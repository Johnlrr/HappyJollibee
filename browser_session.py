"""Universal browser session supporting Desktop, Android, and iOS emulation with multi-account persistent profiles."""
from __future__ import annotations

import random
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from urllib.parse import parse_qs, urlparse

from core import normalize
from human_behavior import engage_serp_results, human_click, human_type, inertial_scroll

TYPING_BROWSER = "Edge (gõ + Enter)"

# User-Agents tailored for Microsoft Rewards recognition
EDGE_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36 EdgA/124.0.0.0"
)
EDGE_IOS_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1 Edg/124.0.0.0"
)


def is_search_result(url: str, query: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    values = parse_qs(parsed.query).get("q", [])
    return (
        parsed.scheme in ("https", "http")
        and (host == "bing.com" or host.endswith(".bing.com"))
        and parsed.path.lower().rstrip("/") == "/search"
        and len(values) >= 1
        and normalize(values[0]) == normalize(query)
    )


class SearchCancelled(Exception):
    pass


class EdgeSession:
    def __init__(self, profile: Path, *, headless: bool = False):
        self.profile = Path(profile)
        self.headless = headless
        self.device_type = None
        self.playwright = None
        self.context = None
        self.page = None
        self.submitted = False
        self.searches_since_click = 0
        self.next_click_interval = random.randint(3, 6)

    def _get_device_options(self, device_type: str) -> dict:
        device_type = (device_type or "desktop").lower()
        if device_type == "android":
            cfg = dict(self.playwright.devices.get("Pixel 7", {
                "viewport": {"width": 393, "height": 851},
                "device_scale_factor": 2.75,
                "is_mobile": True,
                "has_touch": True,
            }))
            cfg["user_agent"] = EDGE_ANDROID_UA
            cfg.pop("default_browser_type", None)
            return cfg
        elif device_type == "ios":
            iphone = (
                self.playwright.devices.get("iPhone 15 Pro")
                or self.playwright.devices.get("iPhone 14")
                or {
                    "viewport": {"width": 393, "height": 852},
                    "device_scale_factor": 3,
                    "is_mobile": True,
                    "has_touch": True,
                }
            )
            cfg = dict(iphone)
            cfg["user_agent"] = EDGE_IOS_UA
            cfg.pop("default_browser_type", None)
            return cfg
        else:
            return {
                "no_viewport": True,
                "is_mobile": False,
                "has_touch": False,
            }

    def _launch_persistent_context(self, options: dict):
        stealth_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--no-default-browser-check",
            "--disable-notifications",
        ]
        base_opts = dict(options)
        existing_args = base_opts.pop("args", [])
        combined_args = list(set(stealth_args + existing_args))

        merged_opts = {
            "args": combined_args,
            "ignore_default_args": ["--enable-automation"],
            **base_opts,
        }

        attempts = [
            {"channel": "msedge", **merged_opts},
            {"channel": "chrome", **merged_opts},
            {**merged_opts},
        ]
        last_error = None
        for kwargs in attempts:
            try:
                context = self.playwright.chromium.launch_persistent_context(
                    str(self.profile),
                    headless=self.headless,
                    timeout=20000,
                    **kwargs,
                )
                try:
                    context.add_init_script("""
                        Object.defineProperty(navigator, 'webdriver', {
                            get: () => undefined
                        });
                    """)
                    if options.get("is_mobile", False):
                        is_ios = "iphone" in str(options.get("user_agent", "")).lower()
                        platform = "iPhone" if is_ios else "Linux armv8l"
                        webgl_vendor = "Apple Inc." if is_ios else "Qualcomm"
                        webgl_renderer = "Apple GPU" if is_ios else "Adreno (TM) 730"
                        context.add_init_script(f"""
                            Object.defineProperty(navigator, 'maxTouchPoints', {{ get: () => 5 }});
                            Object.defineProperty(navigator, 'platform', {{ get: () => '{platform}' }});
                            const getParameter = WebGLRenderingContext.prototype.getParameter;
                            WebGLRenderingContext.prototype.getParameter = function(parameter) {{
                                if (parameter === 37445) return '{webgl_vendor}';
                                if (parameter === 37446) return '{webgl_renderer}';
                                return getParameter.apply(this, arguments);
                            }};
                        """)
                except Exception:
                    pass
                return context
            except Exception as exc:
                last_error = exc
                continue
        raise last_error or RuntimeError("Không thể khởi động trình duyệt.")

    def prepare(self, device_type: str = "desktop", profile: Path | None = None):
        device_type = (device_type or "desktop").lower()

        # Switch profile if requested
        if profile is not None and Path(profile) != self.profile:
            self.close()
            self.profile = Path(profile)

        # Switch context if device type changed
        if self.context is not None and self.device_type != device_type:
            self.close()

        if self.context is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError as exc:
                raise RuntimeError("Cần cài thư viện: python -m pip install -r requirements.txt") from exc
            if self.playwright is None:
                self.playwright = sync_playwright().start()

            opts = self._get_device_options(device_type)
            try:
                self.profile.mkdir(parents=True, exist_ok=True)
                self.context = self._launch_persistent_context(opts)
                self.device_type = device_type
                self.context.set_default_timeout(10000)
                self.context.on("close", self._context_closed)
            except Exception:
                self.close()
                raise

        if self.page is None or self.page.is_closed():
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()

        # 1. Warm-up Microsoft Rewards dashboard to ensure MSA SSO session cookies are active
        try:
            self.page.goto("https://rewards.bing.com/dashboard", wait_until="domcontentloaded", timeout=20000)
            self.page.wait_for_timeout(1000)
        except Exception:
            pass

        # 2. Navigate to Bing Search and ensure authentication
        self.page.goto("https://www.bing.com/", wait_until="domcontentloaded", timeout=20000)
        self.page.wait_for_timeout(1000)

        # If Bing shows "Sign in" button while cookies exist, click it to complete SSO linking
        try:
            id_s = self.page.locator("#id_s:has-text('Sign in'), #id_s:has-text('Đăng nhập')")
            id_n = self.page.locator("#id_n, #id_a")
            has_name = id_n.count() > 0 and id_n.first.is_visible() and bool(id_n.first.inner_text().strip())
            if not has_name and id_s.count() > 0 and id_s.first.is_visible():
                id_s.first.click(timeout=3000)
                self.page.wait_for_timeout(2000)
        except Exception:
            pass

        self.page.bring_to_front()

    def _context_closed(self, *_):
        self.context = self.page = None
        self.device_type = None

    def search(self, query: str, cancel: Event, device_type: str = "desktop", profile: Path | None = None, serp_click_prob: float = 0.35, logger=None):
        self.submitted = False

        def check_cancelled():
            if cancel.is_set():
                raise SearchCancelled("Đã dừng trước khi gửi truy vấn.")

        check_cancelled()
        self.prepare(device_type=device_type, profile=profile)
        check_cancelled()

        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError

        locator_str = 'textarea[name="q"]:visible, input[name="q"]:visible, #sb_form_q:visible, input[type="search"]:visible'
        
        # Remove any blocking popups/banners before interaction
        try:
            self.page.evaluate('''() => {
                document.querySelectorAll(".bnp_overlay_wrapper, #bnp_container, .bnp_container, #b_cookie_banner, #b_notificationContainer").forEach(e => e.remove());
            }''')
        except Exception:
            pass

        field = self.page.locator(locator_str).first
        try:
            field.wait_for(state="visible", timeout=15000)
        except PlaywrightTimeoutError:
            self.page.goto("https://www.bing.com/", wait_until="domcontentloaded", timeout=20000)
            try:
                self.page.evaluate('''() => {
                    document.querySelectorAll(".bnp_overlay_wrapper, #bnp_container, .bnp_container, #b_cookie_banner, #b_notificationContainer").forEach(e => e.remove());
                }''')
            except Exception:
                pass
            field = self.page.locator(locator_str).first
            field.wait_for(state="visible", timeout=15000)

        check_cancelled()
        try:
            field.click(force=True, timeout=5000)
        except Exception:
            try:
                field.click(timeout=5000)
            except Exception:
                pass
        field.fill("")
        for character in query:
            check_cancelled()
            # Mô phỏng gõ nhầm tự nhiên (~3% xác suất): gõ 1 ký tự sai, dừng 180-320ms, bấm Backspace sửa
            if character.isalpha() and random.random() < 0.03:
                typo_char = random.choice("asdfghjklqwertyuiopzxcvbnm")
                field.press_sequentially(typo_char, delay=random.randint(40, 75))
                self.page.wait_for_timeout(random.randint(180, 320))
                check_cancelled()
                field.press("Backspace")
                self.page.wait_for_timeout(random.randint(100, 200))
                check_cancelled()

            # Random tốc độ gõ 35-60ms mỗi ký tự (dấu cách nghỉ thêm 70-130ms như người thật)
            if character == " ":
                char_delay = random.randint(70, 130)
            else:
                char_delay = random.randint(35, 60)
            field.press_sequentially(character, delay=char_delay)
        check_cancelled()

        # Dừng nhẹ 350-700ms trước khi ấn Enter như người thật kiểm tra lại từ khóa
        self.page.wait_for_timeout(random.randint(350, 700))
        check_cancelled()

        self.submitted = True

        # Nhấn Enter để gửi tìm kiếm
        try:
            try:
                field.press("Enter", timeout=10000)
            except PlaywrightError as exc:
                # Nếu trang chuyển hướng ngay làm hủy context của field, đó là do trang bắt đầu tải
                if "context was destroyed" not in str(exc).lower():
                    raise

            # Chờ URL chuyển sang trang kết quả tìm kiếm tương ứng
            self.page.wait_for_url(
                lambda url: is_search_result(url, query),
                wait_until="domcontentloaded",
                timeout=12000,
            )
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            # Nếu gặp lỗi context destroyed trong lúc đợi navigation, chờ thêm để trang mới ổn định
            if "context was destroyed" in str(exc).lower():
                try:
                    self.page.wait_for_url(
                        lambda url: is_search_result(url, query),
                        wait_until="domcontentloaded",
                        timeout=8000,
                    )
                except Exception:
                    pass

            # Chỉ khi đã chờ mà URL vẫn chưa chuyển sang trang kết quả, mới dùng dự phòng (click nút / submit form)
            if not is_search_result(self.page.url, query):
                try:
                    search_btn = self.page.locator('#search_icon, button[type="submit"]:visible, label#search_icon:visible').first
                    if search_btn.count() > 0 and search_btn.is_visible():
                        search_btn.click(timeout=3000)
                    else:
                        form = self.page.locator("#sb_form").first
                        if form.count() > 0 and form.is_visible():
                            form.evaluate("f => f.requestSubmit ? f.requestSubmit() : f.submit()")
                except Exception:
                    pass

                try:
                    self.page.wait_for_url(
                        lambda url: is_search_result(url, query),
                        wait_until="domcontentloaded",
                        timeout=10000,
                    )
                except Exception:
                    pass

        if not is_search_result(self.page.url, query):
            raise RuntimeError(
                f"Đã gửi tìm kiếm cho '{query}' nhưng chưa xác nhận được trang kết quả sau 15 giây. "
                "Hãy kiểm tra kết nối mạng hoặc yêu cầu xác minh CAPTCHA trên Bing."
            )

        # Mô phỏng hành vi người thật: Dừng đọc kết quả (Dwell Time) & Tương tác SERP tự nhiên
        check_cancelled()
        self.searches_since_click += 1
        should_click = False
        if self.searches_since_click >= self.next_click_interval:
            should_click = True
            self.searches_since_click = 0
            self.next_click_interval = random.randint(3, 6)

        try:
            engage_serp_results(
                self.page,
                cancel=cancel,
                force_click=should_click,
                probability=serp_click_prob,
                logger=logger,
            )
        except Exception:
            pass

    def is_logged_in(self) -> bool:
        """Check if currently active browser session is authenticated on Microsoft Rewards."""
        if self.page is None or self.page.is_closed():
            return False
        from rewards_tracker import is_logged_in_page
        return is_logged_in_page(self.page)

    def close(self):
        try:
            if self.context is not None:
                self.context.close()
        finally:
            self.context = self.page = None
            self.device_type = None

    def shutdown(self):
        try:
            self.close()
        finally:
            if self.playwright is not None:
                self.playwright.stop()
                self.playwright = None


class BrowserWorker:
    """Keep every Playwright operation on the same thread; Tk polls results."""

    def __init__(self, profile: Path):
        self.commands = Queue()
        self.results = Queue()
        self.profile = Path(profile)
        self.thread = Thread(target=self._run, name="bing-browser", daemon=True)
        self.thread.start()

    def submit(self, kind, *, query=None, cancel=None, device_type="desktop", profile=None, serp_click_prob=0.35):
        self.commands.put((kind, query, cancel, device_type, profile, serp_click_prob))

    def _run(self):
        session = EdgeSession(self.profile)
        while True:
            item = self.commands.get()
            kind = item[0]
            query = item[1] if len(item) > 1 else None
            cancel = item[2] if len(item) > 2 else None
            device_type = item[3] if len(item) > 3 and item[3] else "desktop"
            profile = item[4] if len(item) > 4 else None
            serp_click_prob = item[5] if len(item) > 5 and item[5] is not None else 0.35

            error = None
            session.submitted = False
            try:
                if kind == "close":
                    session.close()
                elif kind == "shutdown":
                    session.shutdown()
                elif kind == "prepare":
                    session.prepare(device_type=device_type, profile=profile)
                elif kind == "search":
                    session.search(query, cancel, device_type=device_type, profile=profile, serp_click_prob=serp_click_prob)
            except Exception as exc:
                error = str(exc)
                try:
                    session.close()
                except Exception:
                    pass

            is_auth = False
            try:
                if session.page and not session.page.is_closed():
                    is_auth = session.is_logged_in()
            except Exception:
                pass

            self.results.put({
                "kind": kind,
                "query": query,
                "device_type": device_type,
                "profile": profile,
                "submitted": session.submitted,
                "is_logged_in": is_auth,
                "error": error,
            })
            if kind == "shutdown":
                return
