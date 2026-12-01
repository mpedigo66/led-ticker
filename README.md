# LED Sports Ticker (Raspberry Pi 4 + HUB75 LED matrix)

Scrolls live NFL / NBA / NHL / MLB scores (plus optional college, soccer and news headlines) across an RGB LED matrix. Code lives on GitHub; the Pi pulls updates automatically every 15 minutes.

```
GitHub repo ──(git pull every 15 min)──▶ Raspberry Pi 4 ──▶ LED matrix
                                             ▲
                     ESPN scoreboard feed ───┘ (every 45 s)
```

## What's in the repo

| File | Purpose |
|---|---|
| `ticker.py` | Fetches scores and headlines and draws the scrolling text |
| `config.toml` | Panel size, brightness, leagues, favorite teams, colors and news feeds. **This is the file you'll edit.** |
| `install.sh` | One-time Pi setup: driver, Python environment, audio disable and auto-start services |
| `update.sh` | Pulls from GitHub and restarts the ticker if anything changed |
| `systemd/` | Auto-start service and 15-minute update timer |

---

## Step 1 — Hardware

1. Seat the **Adafruit RGB Matrix HAT or Bonnet** on the Pi's 40-pin header.
2. Connect the panel's **HUB75 ribbon** from the HAT to the panel's **input** connector. The arrows on the back of the panel point away from the input.
3. Connect the **5V 4A+ power supply** to the HAT's barrel jack, and run the panel's power leads to the HAT's screw terminals. Check polarity: red is +5V.
4. Power up in this order: Pi USB-C first, then the panel supply.

> If you have a different adapter board, or are wiring directly, set `hardware_mapping = "regular"` in `config.toml`.

## Step 2 — Prepare the Pi

1. On your computer, open **Raspberry Pi Imager** and choose **Raspberry Pi 4** → **Raspberry Pi OS Lite (64-bit)**.
2. Click **Edit settings** and set:
   - a hostname (e.g. `ticker`)
   - a username and password
   - your Wi-Fi network
   - under Services, **Enable SSH**
3. Write the card, put it in the Pi and power on. Wait about 2 minutes.
4. From your computer, connect: `ssh <username>@ticker.local`

## Step 3 — Put the code on GitHub

1. On github.com, click **New repository**. Name it `led-ticker`, make it **Public** (simplest; see the private-repo note below), and create it.
2. Click **Add file → Upload files**. Drag in everything from this folder, including the `systemd` folder, then commit.

## Step 4 — Install on the Pi

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/<your-github-username>/led-ticker.git ~/led-ticker
cd ~/led-ticker
chmod +x install.sh
./install.sh          # takes 5–10 minutes (it compiles the driver)
sudo reboot
```

After the reboot the ticker starts by itself.

## Step 5 — Check that it works

```bash
# Text-only test: fetches scores and prints the ticker line (no panel needed)
~/led-ticker/venv/bin/python ~/led-ticker/ticker.py --once

# Service status and live log
systemctl status led-ticker
journalctl -u led-ticker -f
```

## Day-to-day use

- **Change settings:** edit `config.toml` on GitHub (click the file, then the pencil icon) and commit. The Pi picks it up within 15 minutes. To apply it right away: `sudo ~/led-ticker/update.sh`
- **Stop / start:** `sudo systemctl stop led-ticker` / `sudo systemctl start led-ticker`
- **Favorite teams:** add ESPN abbreviations, e.g. `teams = ["DET", "TB"]`. Favorites appear first, in amber. Set `only_favorites = true` to show nothing else.
- **More leagues:** set `enabled = true` on the CFB, CBB or EPL blocks, or copy a block for another ESPN league.
- **Headlines:** set `[news] enabled = true`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Flicker, sparkles or garbage pixels | Raise `gpio_slowdown` to 3 or 4 |
| Panel stays dark | Check the 5V supply and that the ribbon is in the **input** connector. Some newer panels need `panel_type = "FM6126A"` |
| Colors swapped (red shows as blue, etc.) | Set `led_rgb_sequence = "RBG"` (or another order) |
| Only half the panel lights up, or the image is doubled | `rows`/`cols` don't match your panel. Check the panel's label (e.g. P3 64×32) |
| Text too big or small | Change `font` to `fonts/6x10.bdf` or `fonts/9x18B.bdf` |
| Two panels chained | Set `chain_length = 2`. Leave `cols` at the width of one panel |
| "Waiting for scores..." | The Pi has no internet, or no games are scheduled. Run the `--once` test above |

**Private repo:** make a read-only deploy key on the Pi (`ssh-keygen -t ed25519`), add the public key under the repo's **Settings → Deploy keys**, and clone with the `git@github.com:` URL.

**Data source note:** scores come from ESPN's public scoreboard endpoints. They are free and need no API key, but they're unofficial and could change. All of that code is in `fetch_league()` / `parse_espn()` in `ticker.py`, so it's easy to swap.

## Testing on a PC without the panel

```bash
pip install RGBMatrixEmulator
python ticker.py        # opens a browser or window that emulates the panel
```
For the emulator you'll need a BDF font: copy the `fonts` folder from `hzeller/rpi-rgb-led-matrix` into this folder first.
