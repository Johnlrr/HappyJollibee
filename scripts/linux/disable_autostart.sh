#!/usr/bin/env bash
# Script hủy kích hoạt chạy ngầm qua systemd user timer
set -e

echo "=== HỦY KÍCH HOẠT CHẠY NGẦM HappyJollibee (LINUX/WSL) ==="
systemctl --user disable --now happyjollibee.timer
echo "✅ Đã tắt happyjollibee.timer thành công."
