#!/usr/bin/env bash
# One-time setup for the LED ticker on a Raspberry Pi 4 (Raspberry Pi OS Bookworm or newer).
# Run from inside the cloned repo:   ./install.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_USER="${SUDO_USER:-$USER}"
USER_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
MATRIX_DIR="$USER_HOME/rpi-rgb-led-matrix"
VENV="$REPO_DIR/venv"

if [[ $EUID -eq 0 && -z "${SUDO_USER:-}" ]]; then
  echo "Run this as your normal user (it will call sudo when needed)."; exit 1
fi

echo "==> Installing system packages"
sudo apt-get update
sudo apt-get install -y git build-essential python3-dev python3-venv python3-pip \
  python3-pil cython3

echo "==> Getting rpi-rgb-led-matrix driver"
if [[ -d "$MATRIX_DIR/.git" ]]; then
  git -C "$MATRIX_DIR" pull --ff-only
else
  git clone --depth 1 https://github.com/hzeller/rpi-rgb-led-matrix.git "$MATRIX_DIR"
fi

echo "==> Creating Python virtual environment"
python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install --upgrade pip setuptools wheel cython

echo "==> Building driver + Python bindings into the venv"
(
  cd "$MATRIX_DIR"
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
  if ! make build-python PYTHON="$VENV/bin/python" || ! make install-python PYTHON="$VENV/bin/python"; then
    echo "   make install-python failed; trying pip install of the bindings"
    "$VENV/bin/pip" install "$MATRIX_DIR" || "$VENV/bin/pip" install "$MATRIX_DIR/bindings/python"
  fi
)
"$VENV/bin/python" -c "import rgbmatrix; print('   rgbmatrix OK')"

echo "==> Copying fonts"
mkdir -p "$REPO_DIR/fonts"
cp "$MATRIX_DIR"/fonts/*.bdf "$REPO_DIR/fonts/"

echo "==> Disabling onboard audio (it conflicts with the matrix timing)"
BOOT_CFG=/boot/firmware/config.txt; [[ -f $BOOT_CFG ]] || BOOT_CFG=/boot/config.txt
CMDLINE=/boot/firmware/cmdline.txt; [[ -f $CMDLINE ]] || CMDLINE=/boot/cmdline.txt
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf >/dev/null
if grep -q '^dtparam=audio=on' "$BOOT_CFG"; then
  sudo sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$BOOT_CFG"
elif ! grep -q '^dtparam=audio=off' "$BOOT_CFG"; then
  echo "dtparam=audio=off" | sudo tee -a "$BOOT_CFG" >/dev/null
fi

echo "==> Reserving CPU core 3 for the display (reduces flicker)"
if ! grep -q 'isolcpus=3' "$CMDLINE"; then
  sudo sed -i '1 s/$/ isolcpus=3/' "$CMDLINE"
fi

echo "==> Installing systemd services"
for f in led-ticker.service led-ticker-update.service led-ticker-update.timer; do
  sed -e "s|__REPO_DIR__|$REPO_DIR|g" -e "s|__USER__|$RUN_USER|g" \
    "$REPO_DIR/systemd/$f" | sudo tee "/etc/systemd/system/$f" >/dev/null
done
chmod +x "$REPO_DIR/update.sh" "$REPO_DIR/ticker.py"
sudo systemctl daemon-reload
sudo systemctl enable led-ticker.service led-ticker-update.timer

echo
echo "Done. Reboot to apply the audio/CPU changes:  sudo reboot"
echo "After reboot the ticker starts automatically. Logs: journalctl -u led-ticker -f"
