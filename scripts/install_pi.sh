#!/bin/bash
set -e

cd "$(dirname "$0")/.."

echo "WeinXpress Raspberry Installation"
echo "--------------------------------"

sudo apt update
sudo apt install -y python3 python3-venv python3-pip git

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip

# RPi.GPIO kann auf manchen Raspberry OS Versionen bereits systemseitig vorhanden sein.
pip install -r requirements.txt || true
pip install Flask==3.0.3 pyserial==3.5

echo ""
echo "Installation fertig."
echo "Start mit:"
echo "./scripts/start_pi.sh"
