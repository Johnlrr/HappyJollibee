# HappyJollibee

HappyJollibee là ứng dụng desktop để chạy tìm kiếm Bing, thực hiện Daily Set và theo dõi tiến độ Microsoft Rewards từ một cửa sổ.

## Tính năng

- **Tìm kiếm PC và Mobile.** Đặt số lượt cho mỗi phiên và theo dõi số điểm Rewards ghi nhận.
- **Daily Set.** Mở các nhiệm vụ còn lại trong ngày và kiểm tra lại trạng thái sau khi chạy.
- **Chạy ngay hoặc theo lịch.** Bắt đầu và dừng phiên từ giao diện. Lịch chạy ngầm dùng systemd trên Linux/WSL và Task Scheduler trên Windows.
- **Hồ sơ tài khoản và kho từ khóa.** Lưu phiên đăng nhập riêng cho từng hồ sơ. Dùng từ khóa tùy chỉnh hoặc bổ sung chủ đề từ RSS.
- **Nhật ký và Telegram.** Xem tiến độ trong ứng dụng. Có thể nhận báo cáo cuối phiên và cảnh báo khi cần đăng nhập lại hoặc điểm tạm thời không tăng.

## Hướng dẫn sử dụng

### Cài đặt và mở ứng dụng

Cần **Python 3.10 trở lên** có Tkinter và **Microsoft Edge**. Sau khi tải dự án, mở terminal trong thư mục `HappyJollibee`.

**Ubuntu / Debian / WSL2**

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-tk xvfb
./start.sh
```

Trên WSL2, cần WSLg để mở cửa sổ. Dùng `./start.sh --check-only` để kiểm tra phụ thuộc mà không mở giao diện.

**Windows:** Cài Python kèm Tcl/Tk, rồi mở [Start.bat](Start.bat).

**macOS:** Chạy `./start.command` từ thư mục dự án.

### Đăng nhập và chạy một phiên

1. Chọn hoặc thêm hồ sơ tài khoản trong Control Center.
2. Bấm **Đăng nhập / Làm mới Cookie**, đăng nhập tài khoản Microsoft trong Edge rồi đóng cửa sổ Edge.
3. Chỉnh số lượt tìm kiếm PC và Mobile. Bật **Tự động làm Daily Set** nếu muốn thực hiện nhiệm vụ trong phiên.
4. Để dùng danh sách riêng, chỉnh từ khóa trong tab **Kho từ khóa & RSS**, mỗi dòng một từ khóa. Bật **Nạp từ khóa RSS xu hướng** nếu muốn bổ sung chủ đề từ RSS.
5. Bấm **Lưu cấu hình**, rồi chọn **Chạy ngay 1 phiên (V2)**. Xem tiến độ trong tab **Nhật ký hoạt động**.

### Đặt lịch và bật thông báo

- Trong **Telegram & Lịch trình**, nhập giờ theo định dạng `HH:MM`, phân cách bằng dấu phẩy, ví dụ `09:00, 12:00, 14:30`. Bấm **Lưu cấu hình** rồi **Kích hoạt chạy ngầm**. Khi đổi khung giờ của lịch đang bật, tắt lịch rồi kích hoạt lại.
- Để nhận thông báo Telegram, nhập **Bot Token** và **Chat ID** trong cùng tab, rồi bấm **Gửi tin nhắn Test kết nối**.

### Dùng dòng lệnh

Trên Linux/WSL, chạy lệnh sau trong thư mục dự án để xem các tùy chọn của runner.

```bash
./.venv/bin/python cli_runner.py --help
```
