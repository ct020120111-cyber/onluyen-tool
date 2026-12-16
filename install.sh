#!/usr/bin/env bash
# Cài đặt OnLuyen Tool v3 trên Termux (Android) hoặc Ubuntu/Debian VPS.
set -euo pipefail

if [ -n "${TERMUX_VERSION:-}" ]; then
  echo "[1/3] Termux: cài Python & Chromium..."
  pkg update -y
  pkg install -y python chromium git || pkg install -y python git
  echo "[2/3] Cài thư viện Python..."
  python3 -m pip install --no-cache-dir -r requirements.txt
  echo "[3/3] Hoàn tất! Chạy: bash start.sh (hoặc python3 run.py --doctor)"
  exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "Hãy chạy bằng root trên Linux VPS: sudo bash install.sh"
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
echo "[1/5] Cập nhật gói..."
apt-get update -y
apt-get install -y python3 python3-venv python3-pip ca-certificates curl wget git tmux

echo "[2/5] Cài trình duyệt..."
ARCH="$(uname -m)"
if [ "$ARCH" = "x86_64" ]; then
  wget -qO /tmp/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  apt-get install -y /tmp/google-chrome.deb || true
  rm -f /tmp/google-chrome.deb
else
  apt-get install -y chromium || apt-get install -y chromium-browser || true
fi

echo "[3/5] Tải mã nguồn nhánh v3..."
if [ ! -d "/opt/onluyen/.git" ]; then
  git clone --branch refactor/v3 --single-branch "https://github.com/ct020120111-cyber/onluyen-tool.git" /opt/onluyen
fi
cd /opt/onluyen
python3 run.py --install-deps --doctor

echo "[4/5] Tạo service systemd..."
cat > /etc/systemd/system/onluyen.service <<'UNIT'
[Unit]
Description=OnLuyen Studio v3
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/onluyen
ExecStart=/opt/onluyen/.venv/bin/python /opt/onluyen/run.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable onluyen
echo "[5/5] Khởi động tool..."
systemctl restart onluyen
systemctl --no-pager --full status onluyen || true
