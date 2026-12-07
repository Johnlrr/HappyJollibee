# HappyJollibee

Hệ thống tự động hóa tìm kiếm Bing và hoàn thành nhiệm vụ **Microsoft Rewards** thế hệ 2.0, được thiết kế theo kiến trúc **Dual-Node (Phân tán 2 máy / 2 địa chỉ IP)** với mô phỏng hành vi sinh học con người (Biological Human-Fidelity Simulation), cơ chế tự phục hồi (Self-Healing), theo dõi điểm vòng lặp kín (Closed-Loop Rewards Tracking), và tự động thích ứng với cơ chế chống bot (Anti-Bot & Cooldown Backoff) của Microsoft.

---

## 📑 Mục lục
1. [Kiến trúc tổng quan & Sơ đồ hoạt động](#1-kiến-trúc-tổng-quan--sơ-đồ-hoạt-động)
2. [Các tính năng & Cơ chế cốt lõi](#2-các-tính-năng--cơ-chế-cốt-lõi)
3. [Cấu trúc mã nguồn](#3-cấu-trúc-mã-nguồn)
4. [Hướng dẫn cài đặt & Vận hành theo Hệ điều hành](#4-hướng-dẫn-cài-đặt--vận-hành-theo-hệ-điều-hành)
   - [A. Native Linux (Ubuntu / Debian)](#a-native-linux-ubuntu--debian)
   - [B. WSL2 Linux (Windows Subsystem for Linux)](#b-wsl2-linux-windows-subsystem-for-linux)
   - [C. Windows Native (Windows 10 / 11)](#c-windows-native-windows-10--11)
   - [D. macOS](#d-macos)
5. [Cấu hình Thông báo Telegram](#5-cấu-hình-thông-báo-telegram)
6. [Quy tắc an toàn chống khóa tài khoản](#6-quy-tắc-an-toàn-chống-khóa-tài-khoản)

---

## 1. Kiến trúc tổng quan & Sơ đồ hoạt động

### Mô hình phân tán 2 máy (Dual-Node Topology)
Để tránh bị Microsoft phát hiện hành vi cày nhiều tài khoản trên cùng 1 địa chỉ mạng / phần cứng, hệ thống phân bổ mỗi tài khoản quản lý độc lập trên một thiết bị riêng biệt:

```mermaid
flowchart LR
    subgraph Machine1["🖥️ Node 1: Máy công ty (Ubuntu Linux)"]
        direction TB
        Cron1["systemd Timer (09:30, 14:00, 20:30)"]
        Runner1["cli_runner.py (Account 2)"]
        Xvfb1["Màn hình ảo Xvfb (Edge Headless)"]
        Cron1 --> Runner1 --> Xvfb1
    end

    subgraph Machine2["💻 Node 2: Máy cá nhân (Windows / WSL2)"]
        direction TB
        Sched2["Task Scheduler / Timer (08:30, 20:30)"]
        Runner2["cli_runner.py (Account 1)"]
        Edge2["Silent Browser Session (Edge)"]
        Sched2 --> Runner2 --> Edge2
    end

    subgraph Cloud["☁️ Dịch vụ đám mây"]
        Bing["Microsoft Rewards Cloud"]
        TG["Telegram Bot Service"]
    end

    Xvfb1 -- "IP Mạng Công ty (Account 2)" --> Bing
    Edge2 -- "IP Mạng Gia đình (Account 1)" --> Bing

    Runner1 -. "Báo cáo tiến độ & Điểm số" .-> TG
    Runner2 -. "Báo cáo tiến độ & Điểm số" .-> TG
```

---

### Quy trình chạy vòng lặp khép kín (Closed-Loop Engine)
Mỗi phiên chạy tự động đối chiếu điểm số thực tế trên tài khoản và tự động hạ nhiệt khi dính giới hạn tìm kiếm (Search Cooldown):

```mermaid
flowchart TD
    Start(["🚀 Bắt đầu phiên chạy"]) --> Jitter["Start Jitter (Chờ ngẫu nhiên 30s - 300s)"]
    Jitter --> CheckDaily{"Đã đạt trần điểm hôm nay?"}
    CheckDaily -- "Đã xong 100%" --> ExitClean(["Thoát êm - Không spam server"])
    
    CheckDaily -- "Chưa hoàn thành" --> InitBrowser["Khởi tạo trình duyệt & Kiểm tra đăng nhập"]
    InitBrowser --> CheckAuth{"Phiên đăng nhập hợp lệ?"}
    CheckAuth -- "Mất phiên / Bị văng" --> AlertTG["Báo động Auth-Wall qua Telegram"] --> EndFail(["Dừng"])
    
    CheckAuth -- "Hợp lệ" --> DailySet["Tự động quét & Hoàn thành Daily Set / Quests"]
    DailySet --> DesktopLoop["Bắt đầu chuỗi tìm kiếm Desktop (Batch K=3)"]
    
    DesktopLoop --> SearchAction["Mô phỏng gõ phím ngẫu nhiên, chuột Bézier & SERP Dwell"]
    SearchAction --> ReadPoints["Trích xuất điểm Rewards thực tế từ DOM"]
    
    ReadPoints --> CheckPoints{"Điểm có tăng sau Batch?"}
    CheckPoints -- "Có tăng (+9 điểm)" --> MorePC{"Đạt mốc PC (90đ)?"}
    MorePC -- "Chưa" --> DesktopLoop
    MorePC -- "Đạt mốc" --> SwitchMob["Chuyển ngữ cảnh sang Mobile (Android Emulation)"]
    
    CheckPoints -- "Không tăng (Cooldown 15p)" --> SleepCool["Đóng trình duyệt, giải phóng RAM\nNghỉ ngẫu nhiên 16 - 21 phút"]
    SleepCool --> CheckCooldownCount{"Cooldown 3 lần liên tiếp?"}
    CheckCooldownCount -- "Có" --> NotifyCool["Tạm dừng phiên, báo Telegram"] --> EndFail
    CheckCooldownCount -- "Chưa" --> DesktopLoop
    
    SwitchMob --> MobileLoop["Tìm kiếm Mobile (Batch K=3)"]
    MobileLoop --> DoneAll["Cập nhật trạng thái ngày vào daily_state.json"]
    DoneAll --> ReportTG["Gửi báo cáo tổng kết điểm khả dụng về Telegram"]
    ReportTG --> Finish(["🏁 Kết thúc phiên"])
```

---

## 2. Các tính năng & Cơ chế cốt lõi

### 1. Mô phỏng sinh học con người (Biological Human-Fidelity)
* **Quỹ đạo chuột Bézier phi tuyến tính:** Chuột không di chuyển thẳng tắp mà uốn cong tự nhiên theo định luật Fitts, có độ rung tay nhẹ ngẫu nhiên (micro-jitters) và lướt qua các thành phần UI trước khi click.
* **Cuộn trang quán tính (Inertial Fluid Scrolling):** Giả lập bánh xe chuột và vuốt màn hình cảm ứng với gia tốc và độ giảm tốc chân thực, dừng lại đọc nội dung ngẫu nhiên.
* **Bộ gõ phím biến thiên & Gõ nhầm (Human Typing & Typos):** Tốc độ gõ 35–65ms/ký tự tuân theo phân phối chuẩn Gauss; có xác suất ~2% gõ nhầm ký tự liền kề trên bàn phím QWERTY, dừng lại 120–250ms nhận thức sai sót, bấm `Backspace` xóa đi và gõ lại đúng.
* **Tương tác trang kết quả tìm kiếm (SERP Dwell & Click-Through):** Sau khi tìm kiếm, bot không đứng im mà cuộn xem kết quả, có 35% xác suất bấm mở vào một trang báo/bài viết ngẫu nhiên, dừng lại đọc 10–25 giây rồi quay lại Bing.

### 2. Chuỗi từ khóa động ngữ cảnh (Contextual Query Chaining)
* **50% Xu hướng thời gian thực (Live RSS Trends):** Tự động cào tin tức nóng hổi trong ngày từ Google Trends và Bing Trending RSS.
* **50% Bộ từ khóa tự nhiên:** Tuyển tập hàng trăm từ khóa đời sống, khoa học, công nghệ, phim ảnh, lịch sử được tách riêng trong [keywords.py](keywords.py).
* **Chuỗi truy vấn liên kết (Search Chaining):** Liên kết các tìm kiếm theo luồng suy nghĩ tò mò của con người (ví dụ: *Năng lượng hạt nhân* $\to$ *Ưu nhược điểm điện hạt nhân* $\to$ *Nhà máy điện hạt nhân tại Việt Nam*).

### 3. Vòng lặp khép kín & Tự phục hồi chống Cooldown
* Đọc trực tiếp điểm số thực tế từ thẻ DOM của Bing Rewards sau mỗi cụm $K=3$ lượt tìm kiếm.
* Khi phát hiện điểm không tăng (do dính cơ chế giới hạn 15 phút của Microsoft), hệ thống tự động:
  1. Tắt trình duyệt hoàn toàn để giải phóng RAM/CPU.
  2. Ngủ ngẫu nhiên từ 16 đến 21 phút.
  3. Mở lại trình duyệt và tiếp tục phiên làm việc bình thường.

### 4. Tự động hóa Daily Set & Hoạt động thưởng (Quests)
* Tự động điều hướng vào trang Dashboard của Microsoft Rewards, tìm kiếm các thẻ hoạt động chưa hoàn thành (Quiz, Polls, thẻ khám phá) và kích hoạt hoàn tất để duy trì chuỗi Streak điểm thưởng liên tục.

### 5. Start Jitter & Khóa tiến trình chống xung đột
* **Adaptive Start Jitter:** Trì hoãn ngẫu nhiên từ 30s đến 300s trước mỗi phiên chạy, ngăn ngừa tạo ra mốc thời gian cố định gây nghi ngờ cho hệ thống giám sát bot.
* **Process Lock (`ProcessLock`):** Sử dụng khóa tập tin độc quyền (`fcntl` trên Linux, `msvcrt` trên Windows) bảo vệ từng profile, tuyệt đối không gây xung đột hoặc hỏng dữ liệu tài khoản khi có nhiều lịch kích hoạt trùng nhau.

---

## 3. Cấu trúc mã nguồn

```
HappyJollibee/
├── app.py                      # Trung tâm điều khiển Control Center (CustomTkinter Navy & Amber)
├── cli_runner.py               # Bộ thực thi tự động ngầm không giao diện (Zero-Touch CLI Runner)
├── browser_session.py          # Quản lý phiên Edge/Playwright, Context và Anti-detection
├── human_behavior.py           # Mô phỏng chuột Bézier, cuộn quán tính, bộ gõ tự nhiên, SERP Dwell
├── query_provider.py           # Tạo chuỗi từ khóa ngữ cảnh & Cào RSS Google/Bing Trends
├── keywords.py                 # Cơ sở dữ liệu từ khóa đa chủ đề
├── rewards_tracker.py          # Trích xuất điểm số DOM và tự động giải Daily Set
├── core.py                     # Tiện ích chung, lưu/tải trạng thái, gửi tin Telegram, kiểm tra Lock
│
├── Start.bat                   # [1-Click] Khởi động Control Center trên Windows
├── start.sh                    # [1-Click] Khởi động Control Center trên Linux / WSL
├── start.command               # [1-Click] Khởi động Control Center trên macOS
│
├── scripts/                    # Toàn bộ script hệ điều hành & tự động hóa chạy ngầm
│   ├── linux/
│   │   ├── run_xvfb.sh         # Chạy ngầm trong màn hình ảo Xvfb
│   │   ├── setup_autostart.sh  # Đăng ký dịch vụ systemd user timer
│   │   ├── disable_autostart.sh# Hủy đăng ký systemd timer
│   │   └── systemd/            # Cấu hình dịch vụ systemd mẫu
│   │       ├── happyjollibee.service
│   │       └── happyjollibee.timer
│   └── windows/
│       ├── setup_task.bat      # Đăng ký tác vụ Windows Task Scheduler
│       ├── uninstall_task.bat  # Hủy đăng ký tác vụ Task Scheduler
│       ├── run_background.bat  # Script thực thi ngầm trên Windows
│       └── run_silent.vbs      # VBScript chạy ẩn tuyệt đối không gián đoạn màn hình
│
└── data/                       # Dữ liệu nội bộ (được cách ly bởi .gitignore)
    ├── settings.json           # Cấu hình tham số, Telegram Bot Token, Chat ID, Lịch trình
    ├── daily_state_*.json      # Trạng thái tiến độ điểm số tích lũy trong ngày
    └── profiles/               # Thư mục chứa Cookie/Session riêng biệt từng nick
```

---

## 4. Hướng dẫn cài đặt & Vận hành (Quy trình 1-Window Control Center)

Nhờ kiến trúc **1-Window Control Center**, mọi thao tác cấu hình, đăng nhập tài khoản, kiểm tra Telegram và kích hoạt lịch chạy ngầm hệ điều hành đều được khép kín trực tiếp trên giao diện đồ họa.

---

### Bước 1: Chuẩn bị môi trường & Thư viện

#### 🐧 Trên Linux (Ubuntu / Debian / WSL2):
Mở Terminal tại thư mục dự án và chạy:
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-tk python3-pip xvfb
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install msedge
# (Nếu không dùng Edge có thể thay bằng: playwright install chromium)
```

#### 🪟 Trên Windows (Windows 10 / 11):
* Cài đặt **Python 3.10+** (tích chọn ô *"Add Python to PATH"* khi cài đặt).
* Đảm bảo máy đã có trình duyệt **Microsoft Edge**.

#### 🍎 Trên macOS
* Cài Python 3.10 trở lên có Tkinter và Microsoft Edge.
* Chạy `./start.command` từ thư mục dự án để mở Control Center.

---

### Bước 2: Mở Control Center & Kích hoạt Chạy ngầm 1-Click

1. **Khởi động ứng dụng:**
   * **Linux / WSL2:** Chạy `./start.sh` trong terminal.
   * **Windows:** Nhấp đúp chuột vào file [Start.bat](Start.bat).
2. **Đăng nhập tài khoản:**
   * Chọn tài khoản quản lý của máy (Node 1 chạy `Account 2`, Node 2 chạy `Account 1`).
   * Bấm **`Đăng nhập / Làm mới Cookie`** $\to$ Cửa sổ trình duyệt Edge mở lên $\to$ Đăng nhập tài khoản Microsoft của bạn rồi đóng trình duyệt.
   * Ứng dụng tự động kiểm tra và hiển thị badge: **`✓ Sẵn sàng (Phiên hợp lệ)`**.
3. **Cấu hình Telegram & Lịch trình (Tab 2):**
   * Điền `Telegram Bot Token` và `Chat ID`. Bấm **`✉ Gửi tin nhắn Test kết nối`** để xác nhận kết nối thành công.
   * Điền khung giờ chạy mong muốn (mặc định: `09:30, 14:00, 20:30`).
4. **Kích hoạt tự động hóa:**
   * Bấm nút **`⚡ KÍCH HOẠT CHẠY NGẦM`** màu Amber ngay trên thanh điều khiển.
   * Hệ thống sẽ tự động đăng ký dịch vụ `systemd timer` (Linux) hoặc `Task Scheduler` (Windows). Thanh trạng thái góc trên sẽ chuyển sang:
     **`● LỊCH NGẦM: ĐANG BẬT (09:30, 14:00, 20:30)`**.
   * Nút bấm tự chuyển thành **`■ TẮT LỊCH CHẠY NGẦM`** để bạn có thể hủy lịch bất kỳ lúc nào chỉ bằng một cú nhấp.
5. **(Tùy chọn) Chạy bù thủ công:**
   * Bấm **`▶ CHẠY NGAY 1 PHIÊN (V2)`** để chạy ngay lập tức với 100% logic V2 (Closed-loop, Cooldown, Daily Set) và xem nhật ký trực tiếp tại tab **`Nhật ký hoạt động (Live Logs)`**.

---

## 5. Cấu hình Thông báo Telegram

Hệ thống hỗ trợ gửi báo cáo kết quả, số điểm kiếm được và cảnh báo an toàn trực tiếp về điện thoại của bạn qua Telegram.

Bạn có thể điền Token & Chat ID trực tiếp tại **Tab "Telegram & Lịch trình"** trên Control Center và bấm **"Gửi tin nhắn Test"** để kiểm tra ngay lập tức. Toàn bộ thông số được lưu tự động vào `data/settings.json`.
```json
{
  "selected_account": "Account 2",
  "accounts": ["Account 1", "Account 2"],
  "desktop_count": 15,
  "mobile_count": 10,
  "jitter": 300,
  "serp_click_probability": 0.35,
  "auto_daily_set": true,
  "enable_trending_rss": true,
  "telegram_bot_token": "YOUR_BOT_TOKEN_HERE",
  "telegram_chat_id": "YOUR_CHAT_ID_HERE",
  "schedule_times": "09:30, 14:00, 20:30"
}
```

### Các thông báo tự động gửi về Telegram:
1. 🎉 **Báo cáo hoàn thành phiên:** Cập nhật số điểm Desktop, Mobile và tổng điểm thưởng khả dụng.
2. ⏳ **Cảnh báo Cooldown:** Thông báo khi Microsoft tạm dừng cộng điểm và thời gian ngủ hạ nhiệt.
3. ⚠️ **Cảnh báo Auth-Wall:** Báo ngay khi phiên đăng nhập bị hết hạn để bạn vào đăng nhập lại kịp thời.

---

## 6. Quy tắc an toàn chống khóa tài khoản

Để đảm bảo an toàn tuyệt đối cho tài khoản Microsoft Rewards:
* **Nguyên tắc 1 tài khoản / 1 thiết bị:** Không bao giờ chạy đồng thời 2 tài khoản trên cùng 1 máy trong cùng một thời điểm. Máy công ty chạy `Account 2`, máy nhà chạy `Account 1`.
* **Không dùng VPN / Proxy bẩn:** Tuyệt đối không bật các tiện ích VPN miễn phí hoặc IP datacenter khi đang chạy tìm kiếm Rewards.
* **Tôn trọng khoảng cách tìm kiếm:** Giữ nguyên giãn cách ngẫu nhiên từ 4s – 8s giữa các lượt tìm kiếm và tính năng Start Jitter.
* **Bảo mật thư mục `data/profiles/`:** Thư mục này chứa phiên đăng nhập (Cookie) của bạn. Hệ thống đã thêm vào `.gitignore` để tránh bị đẩy nhầm lên GitHub/GitLab. Không bao giờ chia sẻ thư mục này cho người khác.
