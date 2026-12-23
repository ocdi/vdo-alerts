#!/bin/sh
# Run as the desktop user; only the machine-wide installation needs sudo.
set -eu
cd "$(dirname "$0")"

if [ "$(id -u)" = 0 ]; then
    echo "Run sh install.sh as your desktop user, without sudo." >&2
    exit 1
fi
for tool in /usr/bin/vdostats /usr/bin/notify-send /usr/bin/python3; do
    if [ ! -x "$tool" ]; then
        echo "Missing $tool. See README.md for the required packages." >&2
        exit 1
    fi
done

sudo install -D -m 0644 vdo-alerts.py /usr/local/libexec/vdo-alerts.py
sudo install -m 0644 system/vdo-usage.service system/vdo-usage.timer /etc/systemd/system/
sudo install -m 0644 user/vdo-alerts.service user/vdo-alerts.timer /etc/systemd/user/
sudo systemctl daemon-reload
sudo systemctl enable vdo-usage.timer
sudo systemctl restart vdo-usage.timer
sudo systemctl --global enable vdo-alerts.timer

systemctl --user daemon-reload
if systemctl --user is-active --quiet graphical-session.target; then
    systemctl --user restart vdo-alerts.timer
fi
