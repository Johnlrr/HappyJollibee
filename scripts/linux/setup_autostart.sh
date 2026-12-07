#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"

cat > "$UNIT_DIR/happyjollibee.service" <<EOF
[Unit]
Description=HappyJollibee Schedule Queue
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
WorkingDirectory=$DIR
ExecStart="$DIR/scripts/linux/run_xvfb.sh" --scheduler
TimeoutStartSec=infinity
EOF

install -m 644 "$DIR/scripts/linux/systemd/happyjollibee.timer" "$UNIT_DIR/happyjollibee.timer"
systemctl --user daemon-reload
systemctl --user enable happyjollibee.timer
systemctl --user restart happyjollibee.timer
