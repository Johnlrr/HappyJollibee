#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "=== HappyJollibee (macOS) ==="

# Tìm Python 3
PYTHON_BIN=""
for candidate in "${HAPPYJOLLIBEE_PYTHON:-python3}" /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if command -v "$candidate" &>/dev/null; then
        if "$candidate" -c 'import sys, tkinter; assert sys.version_info >= (3, 10)' 2>/dev/null; then
            PYTHON_BIN="$candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "[LỖI] Không tìm thấy Python 3.10+ có Tkinter trên máy macOS."
    echo "Hãy cài đặt Python qua brew: brew install python-tk"
    read -p "Nhấn Enter để thoát..."
    exit 1
fi

echo "Sử dụng Python: $PYTHON_BIN"

# Tạo venv nếu chưa có
VENV_DIR="$SCRIPT_DIR/.venv"
if [ ! -d "$VENV_DIR" ]; then
    echo "Đang tạo môi trường ảo Python (.venv)..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

VENV_PYTHON="$VENV_DIR/bin/python"

# Kiểm tra thư viện
if ! "$VENV_PYTHON" -c 'import playwright, customtkinter' 2>/dev/null; then
    echo "Đang cài đặt thư viện cần thiết..."
    "$VENV_PYTHON" -m pip install --upgrade pip
    "$VENV_PYTHON" -m pip install -r "$SCRIPT_DIR/requirements.txt"
fi

echo "Đang khởi chạy HappyJollibee..."
exec "$VENV_PYTHON" "$SCRIPT_DIR/app.py" "$@"
