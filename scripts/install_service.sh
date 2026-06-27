#!/bin/bash
set -e

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_FILE="/etc/systemd/system/weinxpress.service"

sudo tee "$SERVICE_FILE" > /dev/null <<EOF
[Unit]
Description=WeinXpress Automatensteuerung
After=network.target

[Service]
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/app.py
Restart=always
User=$USER

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable weinxpress.service
sudo systemctl restart weinxpress.service

echo "Service installiert und gestartet."
echo "Status: sudo systemctl status weinxpress"
