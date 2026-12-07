#!/usr/bin/env bash
# Script tiện ích chạy cli_runner ngầm trong màn hình ảo Xvfb (không chiếm chuột/phím)
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
mkdir -p "$DIR/logs"

PYTHON_BIN="$DIR/.venv/bin/python"
if [ ! -f "$PYTHON_BIN" ]; then
    PYTHON_BIN="python3"
fi

if [ "$1" = "--scheduler" ]; then
    exec "$PYTHON_BIN" "$DIR/schedule_runner.py"
fi

if [ "$1" = "--help" ] || [ "$1" = "-h" ]; then
    exec "$PYTHON_BIN" "$DIR/cli_runner.py" --help
fi

PROFILE="${1:-Account 2}"
MAX_PC="${2:-15}"
MAX_MOB="${3:-10}"
JITTER="${4:-300}"
LOG_FILE="$DIR/logs/runner.log"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Bắt đầu chạy background runner cho '$PROFILE'..." >> "$LOG_FILE"

if command -v xvfb-run >/dev/null 2>&1; then
    exec xvfb-run -a --server-args="-screen 0 1920x1080x24" "$PYTHON_BIN" "$DIR/cli_runner.py" \
        --profile "$PROFILE" --max-pc "$MAX_PC" --max-mobile "$MAX_MOB" --jitter "$JITTER" >> "$LOG_FILE" 2>&1
else
    echo "[LƯU Ý] Chưa cài xvfb-run (cài bằng: sudo apt install xvfb). Đang chạy trực tiếp..."
    exec "$PYTHON_BIN" "$DIR/cli_runner.py" \
        --profile "$PROFILE" --max-pc "$MAX_PC" --max-mobile "$MAX_MOB" --jitter "$JITTER" >> "$LOG_FILE" 2>&1
fi
