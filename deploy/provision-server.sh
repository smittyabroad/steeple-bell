#!/usr/bin/env bash
set -euo pipefail

# One-time provisioning script for your bell server (Fedora Server)
# Run directly on the host or via: ssh bell-server 'bash /opt/ecarillon/deploy/provision-server.sh'

APP_USER="${SUDO_USER:-$USER}"

echo ">>> Ensuring /opt/ecarillon ownership..."
sudo mkdir -p /opt/ecarillon/data
sudo chown -R "$APP_USER:$APP_USER" /opt/ecarillon

echo ">>> Installing system audio & synthesis packages..."
sudo dnf install -y alsa-utils ffmpeg-free fluidsynth fluid-soundfont-gm

echo ">>> Adding user '$APP_USER' to 'audio' group..."
sudo usermod -aG audio "$APP_USER"

echo ">>> Installing FiiO USB DAC udev rule (disables USB autosuspend)..."
sudo cp /opt/ecarillon/deploy/99-fiio-dac.rules /etc/udev/rules.d/99-fiio-dac.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usb || true

echo ">>> Installing ecarillon systemd service..."
sudo cp /opt/ecarillon/deploy/ecarillon.service /etc/systemd/system/ecarillon.service
sudo systemctl daemon-reload
sudo systemctl enable ecarillon.service

echo ">>> Opening TCP port 8080 in firewalld..."
if systemctl is-active --quiet firewalld; then
  sudo firewall-cmd --permanent --add-port=8080/tcp
  sudo firewall-cmd --reload
fi

echo ">>> Provisioning complete."
