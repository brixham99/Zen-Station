#!/usr/bin/env bash
# Install udev + systemd bits so a connecting Xbox pad can wake the telly.
# Idempotent. Sourced or run from install.sh; needs ROOT, USER, and need_sudo.
set -euo pipefail

ROOT="${ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
USER="${USER:-$(id -un)}"
RULES_SRC="$ROOT/tools/99-zen-station-cec.rules"
RULES_DST="/etc/udev/rules.d/99-zen-station-cec.rules"
UNIT_DST="/etc/systemd/system/zen-station-cec-wake.service"
UNIT_IN="$ROOT/tools/zen-station-cec-wake.service.in"

need_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

if [ ! -f "$RULES_SRC" ] || [ ! -f "$UNIT_IN" ]; then
  echo "CEC install files missing under $ROOT/tools" >&2
  exit 1
fi

# Prefer the repo venv if present; fall back to system python3.
if [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="$(command -v python3)"
fi

echo "--- HDMI-CEC (TV power) ---"
# /dev/cec* is typically root:video — make sure this user can open it.
if command -v usermod >/dev/null 2>&1; then
  need_sudo usermod -aG video "$USER" 2>/dev/null || true
fi

echo "Installing udev rule and oneshot service (user $USER, root $ROOT)"

umask 022
need_sudo install -m 644 "$RULES_SRC" "$RULES_DST"

# Fill in the machine-specific paths. The script itself lives in the repo,
# so a later git pull updates behaviour without re-running this installer.
tmp="$(mktemp)"
sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$USER|g" -e "s|@PYTHON@|$PYTHON|g" "$UNIT_IN" > "$tmp"
need_sudo install -m 644 "$tmp" "$UNIT_DST"
rm -f "$tmp"

need_sudo systemctl daemon-reload
# Do not enable the oneshot; udev starts it on pad connect.
need_sudo udevadm control --reload-rules 2>/dev/null || true
need_sudo udevadm trigger --subsystem-match=input --action=add 2>/dev/null || true

echo "HDMI-CEC wake hook installed (udev + zen-station-cec-wake.service)."
echo "The TV must have CEC on (Anynet+ / SimpLink / Bravia Sync). A non-ARC HDMI port is fine."
