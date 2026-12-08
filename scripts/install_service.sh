#!/bin/bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_USER="$(id -un)"
if [ "$APP_USER" = root ]; then echo "Bitte als normaler Raspberry-Benutzer starten."; exit 1; fi
sudo tee /etc/systemd/system/weinxpress.service >/dev/null <<EOF
[Unit]
Description=WeinXpress V2.1 – interner Testbetrieb
After=network.target

[Service]
Type=simple
User=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 "$APP_DIR/server.py" --gpio --host 0.0.0.0
Restart=on-failure
RestartSec=3
TimeoutStopSec=15
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable weinxpress.service
sudo systemctl restart weinxpress.service
sudo systemctl status weinxpress.service --no-pager
