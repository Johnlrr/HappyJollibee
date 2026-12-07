#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_CMD="${HAPPYJOLLIBEE_PYTHON:-python3}"

# 1. Kiểm tra Python
if ! command -v "$PYTHON_CMD" &> /dev/null; then
    echo -e "\033[0;31m[LỖI] Không tìm thấy Python 3. Hãy cài đặt Python 3.10+ trước.\033[0m"
    echo "Ví dụ: sudo apt update && sudo apt install python3 python3-venv python3-tk"
    exit 1
fi

# Kiểm tra phiên bản Python >= 3.10
"$PYTHON_CMD" -c 'import sys; assert sys.version_info >= (3, 10)' 2>/dev/null || {
    echo -e "\033[0;31m[LỖI] Cần Python phiên bản >= 3.10.\033[0m"
    exit 1
}

# 2. Kiểm tra Tkinter (Ubuntu cần gói python3-tk)
if ! "$PYTHON_CMD" -c 'import tkinter' 2>/dev/null; then
    echo -e "\033[0;31m[LỖI] Chưa cài đặt thư viện Tkinter cho Python!\033[0m"
    echo -e "\033[1;33mHãy chạy lệnh sau trong terminal để cài đặt:\033[0m"
    echo -e "    sudo apt update && sudo apt install -y python3-tk python3-venv"
    exit 1
fi

# 3. Tạo và kích hoạt môi trường ảo (.venv)
VENV_DIR="$SCRIPT_DIR/.venv"
if [ ! -d "$VENV_DIR" ]; then
    echo "Đang khởi tạo môi trường ảo Python (.venv)..."
    "$PYTHON_CMD" -m venv "$VENV_DIR"
fi

VENV_PYTHON="$VENV_DIR/bin/python"

# 4. Kiểm tra và cài đặt dependencies
if ! "$VENV_PYTHON" -c 'import playwright, customtkinter' 2>/dev/null; then
    echo "Đang cài đặt thư viện từ requirements.txt..."
    "$VENV_PYTHON" -m pip install --upgrade pip
    "$VENV_PYTHON" -m pip install -r "$SCRIPT_DIR/requirements.txt"
fi

if [ "$1" == "--check-only" ] || [ "$1" == "-CheckOnly" ]; then
    echo -e "\033[0;32m[OK] Môi trường và thư viện đã sẵn sàng!\033[0m"
    exit 0
fi

# 5. Khởi động ứng dụng
echo "Đang khởi động HappyJollibee..."
exec "$VENV_PYTHON" "$SCRIPT_DIR/app.py" "$@"
