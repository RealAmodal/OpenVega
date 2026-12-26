#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Runs as root. Lets this PC's Bluetooth say it was made by Amazon, or no Fire Stick takes it as a remote. Prints "ready".
# Bluetooth restarts for that, and again when OpenVega closes. Everything is in /run, so nothing is left after a restart either way.
set -euo pipefail

settings=/run/openvega-bluetooth
unit=/run/systemd/system/bluetooth.service.d
command=$(systemctl show -p ExecStart --value bluetooth | sed -n 's/.*argv\[\]=\(.*\) ; ignore_errors.*/\1/p')
[[ -n $command ]] || { echo "This PC has no Bluetooth service." >&2; exit 2; }

put_back() {
  trap '' INT TERM HUP
  rm -rf "$settings" "$unit/openvega.conf"
  rmdir "$unit" 2>/dev/null || true
  systemctl daemon-reload
  systemctl restart bluetooth
}
trap put_back EXIT
trap 'exit' INT TERM HUP

mkdir -p "$settings" "$unit"
{
  echo "[General]"
  echo "DeviceID = usb:0171:042f:007c"
  if [[ -r /etc/bluetooth/main.conf ]]; then  # and whatever else this PC has set
    awk '/^\[/ { general = $0 == "[General]"; if (general) next } !(general && /^[[:space:]]*DeviceID[[:space:]]*=/)' /etc/bluetooth/main.conf
  fi
} > "$settings/main.conf"
printf '[Service]\nExecStart=\nExecStart=%s --configfile=%s\n' "$command" "$settings/main.conf" > "$unit/openvega.conf"
systemctl daemon-reload
systemctl restart bluetooth
echo ready
cat > /dev/null  # until OpenVega closes this
