#!/usr/bin/env bash
# Script tự động cấu hình chạy ngầm qua systemd user timer trên Ubuntu/Debian/WSL2
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

ACCOUNT="${1:-Account 2}"
MAX_PC="${2:-15}"
MAX_MOB="${3:-10}"
JITTER="${4:-300}"
SCHEDULES="${5:-09:30, 14:00, 20:30}"

IFS=',' read -r -a raw_times <<< "$SCHEDULES"
schedule_times=()
for raw_time in "${raw_times[@]}"; do
    clock_time="${raw_time// /}"
    if [[ -z "$clock_time" ]]; then continue; fi
    if ! [[ "$clock_time" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]]; then
        printf 'Giờ chạy không hợp lệ: %s\n' "$raw_time" >&2
        exit 1
    fi
    schedule_times+=("$clock_time")
done
if [[ "${#schedule_times[@]}" -eq 0 ]]; then
    printf 'Cần ít nhất một giờ chạy theo định dạng HH:MM.\n' >&2
    exit 1
fi

mkdir -p "$UNIT_DIR" "$DIR/logs"

echo "=== CÀI ĐẶT TỰ ĐỘNG CHẠY NGẦM HappyJollibee (LINUX/WSL) ==="
echo "📁 Thư mục cài đặt: $DIR"
echo "👤 Tài khoản quản lý: $ACCOUNT"
echo "⏰ Khung giờ chạy: $SCHEDULES"

# Tạo file service động phù hợp với thư mục hiện tại và tài khoản chỉ định
cat <<EOF > "$UNIT_DIR/happyjollibee.service"
[Unit]
Description=HappyJollibee Service ($ACCOUNT)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
TimeoutStartSec=2h
WorkingDirectory=$DIR
ExecStart="$DIR/scripts/linux/run_xvfb.sh" "$ACCOUNT" $MAX_PC $MAX_MOB $JITTER
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
EOF

# Tạo file timer động theo các mốc giờ người dùng thiết lập
TIMER_FILE="$UNIT_DIR/happyjollibee.timer"
cat <<EOF > "$TIMER_FILE"
[Unit]
Description=HappyJollibee Timer

[Timer]
EOF

for clock_time in "${schedule_times[@]}"; do
    printf 'OnCalendar=*-*-* %s:00\n' "$clock_time" >> "$TIMER_FILE"
done

cat <<EOF >> "$TIMER_FILE"
Persistent=true
RandomizedDelaySec=600

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now happyjollibee.timer

echo "✅ Đã kích hoạt happyjollibee.timer cho '$ACCOUNT' thành công!"
echo "Lịch trình kích hoạt sắp tới:"
systemctl --user list-timers happyjollibee.timer
echo "========================================================================="
