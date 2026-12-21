#!/bin/bash
# Installs tools/camera_stream.py as a system service: starts at boot, restarts if it stops.
# Run once on the Pi:   bash ~/final/tools/install_stream_service.sh
set -e
DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(whoami)"
PY="$DIR/venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

sudo tee /etc/systemd/system/vss-stream.service > /dev/null <<UNIT
[Unit]
Description=VSS camera stream (http port 8000)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$DIR
ExecStart=$PY -u $DIR/tools/camera_stream.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable vss-stream.service
sudo systemctl restart vss-stream.service
sleep 3
systemctl --no-pager --lines=8 status vss-stream.service || true
echo
echo "Yayin adresi (ayni WiFi'deki bilgisayarda tarayiciya yaz):"
for ip in $(hostname -I); do case "$ip" in *:*) ;; *) echo "    http://$ip:8000";; esac; done
echo "    http://$(hostname).local:8000"
