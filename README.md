# HappyJollibee

HappyJollibee là ứng dụng desktop để tự động hóa tìm kiếm Bing và Daily Set cho nhiều tài khoản Microsoft Rewards theo lịch riêng của từng hồ sơ.

## Tính năng

- **Tìm kiếm PC và Mobile.** Đặt số lượt cho mỗi phiên và theo dõi số điểm Rewards ghi nhận.
- **Daily Set.** Mở các nhiệm vụ còn lại trong ngày và kiểm tra lại trạng thái sau khi chạy.
- **Chạy ngay hoặc theo lịch.** Bắt đầu và dừng phiên từ giao diện. Khi bật chạy ngầm, các hồ sơ đã bật lịch tự chạy đến giờ đã cài đặt. Lịch dùng systemd trên Linux/WSL và Task Scheduler trên Windows.
- **Quản lý nhiều tài khoản.** Thêm và chuyển giữa các hồ sơ. Mỗi hồ sơ có phiên đăng nhập Edge và tiến độ Rewards riêng.
- **Kho từ khóa và RSS.** Dùng từ khóa tùy chỉnh hoặc bổ sung chủ đề từ RSS.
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

### Thêm và chuyển tài khoản

1. Trong mục **Tài khoản quản trị**, bấm **+ Thêm nick** và đặt tên cho hồ sơ mới.
2. Bấm **Đăng nhập / Làm mới Cookie**, đăng nhập tài khoản Microsoft tương ứng trong Edge rồi đóng cửa sổ Edge. Lặp lại với các hồ sơ khác.
3. Chọn hồ sơ trong danh sách để xem tiến độ hoặc chạy phiên cho tài khoản đó.

### Chạy một phiên

1. Chọn hồ sơ rồi chỉnh số lượt tìm kiếm PC và Mobile. Bật **Tự động làm Daily Set** nếu muốn thực hiện nhiệm vụ trong phiên.
2. Để dùng danh sách riêng, chỉnh từ khóa trong tab **Kho từ khóa & RSS**, mỗi dòng một từ khóa. Bật **Nạp từ khóa RSS xu hướng** nếu muốn bổ sung chủ đề từ RSS.
3. Bấm **Lưu cấu hình**, rồi chọn **Chạy ngay 1 phiên (V2)**. Xem tiến độ trong tab **Nhật ký hoạt động**.

### Chạy tự động cho nhiều tài khoản

- Trong **Telegram & Lịch trình**, mỗi hồ sơ có một dòng lịch riêng. Hồ sơ mới tự xuất hiện với lịch đang tắt. Bật các hồ sơ cần chạy và nhập giờ theo định dạng `HH:MM`, ví dụ `09:00, 12:00, 14:30`.
- Để dùng cùng khung giờ, bật các hồ sơ cần áp dụng, nhập **Giờ chung** rồi bấm **Áp dụng**. Bấm **Lưu cấu hình** và **Kích hoạt chạy ngầm**. Bạn có thể lưu thay đổi lịch ngay khi bộ lập lịch đang bật.
- Các hồ sơ đến giờ cùng lúc được đưa vào hàng đợi và chạy lần lượt. Xem lượt tới và kết quả gần nhất trên từng dòng.

> Sẽ an toàn hơn nếu mỗi tài khoản chạy trên một thiết bị riêng

Để nhận thông báo Telegram cho tất cả hồ sơ, cấu hình một **Bot Token** và **Chat ID** dùng chung rồi bấm **Gửi tin nhắn Test kết nối**.

### Dùng dòng lệnh

Trên Linux/WSL, chạy lệnh sau trong thư mục dự án để xem các tùy chọn của runner. Dùng `--profile "Tên hồ sơ"` để chọn tài khoản cho phiên dòng lệnh.

```bash
./.venv/bin/python cli_runner.py --help
```
