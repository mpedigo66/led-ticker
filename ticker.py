#!/usr/bin/env python3
"""
LED sports ticker for a Raspberry Pi driving HUB75 RGB LED matrix panels.

- Pulls live scores from ESPN's public (unofficial) scoreboard feed
- Optionally mixes in news headlines from RSS feeds
- Scrolls everything right-to-left on the panel

On the Pi it uses hzeller's rpi-rgb-led-matrix ("rgbmatrix") library.
On a PC it falls back to RGBMatrixEmulator (pip install RGBMatrixEmulator)
so you can test layout without the hardware.

Run:  sudo ./venv/bin/python ticker.py [--config config.toml]
"""

import argparse
import json
import logging
import os
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    sys.exit("Python 3.11+ is required (Raspberry Pi OS Bookworm or newer).")

try:
    from rgbmatrix import RGBMatrix, RGBMatrixOptions, graphics
    EMULATED = False
except ImportError:
    try:
        from RGBMatrixEmulator import RGBMatrix, RGBMatrixOptions, graphics  # type: ignore
        EMULATED = True
    except ImportError:
        RGBMatrix = RGBMatrixOptions = graphics = None  # only --once works without a display lib
        EMULATED = None

HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("ticker")

ESPN_URL = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"
USER_AGENT = "led-ticker/1.0 (+raspberry pi)"


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def load_config(path):
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    return cfg


def color(hex_str):
    hex_str = hex_str.lstrip("#")
    r, g, b = (int(hex_str[i:i + 2], 16) for i in (0, 2, 4))
    return graphics.Color(r, g, b)


# --------------------------------------------------------------------------- #
# Data sources
# --------------------------------------------------------------------------- #
def http_get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_espn(data, label, favorites):
    """Turn an ESPN scoreboard JSON payload into a list of game dicts."""
    games = []
    for ev in data.get("events", []):
        try:
            comp = ev["competitions"][0]
            status = comp.get("status") or ev.get("status") or {}
            stype = status.get("type", {})
            teams = {c.get("homeAway"): c for c in comp.get("competitors", [])}
            away, home = teams.get("away"), teams.get("home")
            if not away or not home:
                continue
            g = {
                "league": label,
                "away": away["team"].get("abbreviation", "?"),
                "home": home["team"].get("abbreviation", "?"),
                "away_score": away.get("score", ""),
                "home_score": home.get("score", ""),
                "state": stype.get("state", "pre"),  # pre / in / post
                "detail": stype.get("shortDetail", ""),
                "start": ev.get("date", ""),
            }
            g["favorite"] = bool(favorites & {g["away"], g["home"]})
            games.append(g)
        except (KeyError, IndexError, TypeError) as e:
            log.debug("skipping malformed event: %s", e)
    return games


def fetch_league(lg, favorites):
    url = ESPN_URL.format(sport=lg["sport"], league=lg["league"])
    data = json.loads(http_get(url))
    return parse_espn(data, lg.get("label", lg["league"].upper()), favorites)


def fetch_rss(feed, max_items):
    root = ET.fromstring(http_get(feed["url"]))
    titles = []
    for item in root.iter("item"):
        t = item.findtext("title")
        if t:
            titles.append(" ".join(t.split()))
        if len(titles) >= max_items:
            break
    return [{"label": feed.get("label", "NEWS"), "title": t} for t in titles]


def sort_games(games, live_first=True):
    order = {"in": 0, "pre": 1, "post": 2} if live_first else {"in": 0, "post": 1, "pre": 2}
    return sorted(games, key=lambda g: (not g["favorite"], order.get(g["state"], 3), g["start"]))


class DataStore:
    """Fetches data on a background thread; the render loop reads snapshots."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.games = []
        self.headlines = []
        self.updated = None
        self.version = 0

    def refresh(self):
        favs = {t.upper() for t in self.cfg.get("favorites", {}).get("teams", [])}
        only_favs = self.cfg.get("favorites", {}).get("only_favorites", False)
        games, heads = [], []
        for lg in self.cfg.get("leagues", []):
            if not lg.get("enabled", True):
                continue
            try:
                games.extend(fetch_league(lg, favs))
            except Exception as e:  # network hiccups shouldn't kill the ticker
                log.warning("fetch %s failed: %s", lg.get("league"), e)
        if only_favs and favs:
            games = [g for g in games if g["favorite"]]
        hide_final = self.cfg.get("display", {}).get("hide_final", False)
        if hide_final:
            games = [g for g in games if g["state"] != "post"]
        news = self.cfg.get("news", {})
        if news.get("enabled", False):
            for feed in news.get("feeds", []):
                try:
                    heads.extend(fetch_rss(feed, news.get("max_items_per_feed", 5)))
                except Exception as e:
                    log.warning("rss %s failed: %s", feed.get("url"), e)
        with self.lock:
            # Keep last good data if everything failed this round
            if games or not self.games:
                self.games = sort_games(games)
            if heads or not news.get("enabled", False):
                self.headlines = heads
            self.updated = datetime.now()
            self.version += 1
        log.info("refreshed: %d games, %d headlines", len(games), len(heads))

    def loop(self, interval):
        while True:
            time.sleep(interval)
            try:
                self.refresh()
            except Exception:
                log.exception("refresh failed")

    def snapshot(self):
        with self.lock:
            return list(self.games), list(self.headlines), self.version


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def build_segments(games, headlines, colors):
    """A 'segment' is (text, Color). The ticker draws them left to right."""
    sep = ("   •   ", colors["separator"])  # bullet may not exist in BDF; fallback below
    segs = []
    for g in games:
        status_col = colors["live"] if g["state"] == "in" else (
            colors["final"] if g["state"] == "post" else colors["scheduled"])
        segs.append((g["league"] + " ", colors["league"]))
        team_col = colors["favorite"] if g["favorite"] else colors["team"]
        if g["state"] == "pre":
            segs.append((f"{g['away']} @ {g['home']} ", team_col))
        else:
            segs.append((f"{g['away']} ", team_col))
            segs.append((f"{g['away_score']} ", colors["score"]))
            segs.append((f"{g['home']} ", team_col))
            segs.append((f"{g['home_score']} ", colors["score"]))
        segs.append((g["detail"], status_col))
        segs.append(sep)
    for h in headlines:
        segs.append((h["label"] + ": ", colors["league"]))
        segs.append((h["title"], colors["news"]))
        segs.append(sep)
    if not segs:
        segs = [("Waiting for scores...", colors["team"]), sep]
    return segs


class Ticker:
    def __init__(self, cfg):
        self.cfg = cfg
        m = cfg["matrix"]
        opts = RGBMatrixOptions()
        opts.rows = m.get("rows", 32)
        opts.cols = m.get("cols", 64)
        opts.chain_length = m.get("chain_length", 1)
        opts.parallel = m.get("parallel", 1)
        opts.hardware_mapping = m.get("hardware_mapping", "adafruit-hat")
        opts.gpio_slowdown = m.get("gpio_slowdown", 2)
        opts.brightness = m.get("brightness", 60)
        opts.pwm_bits = m.get("pwm_bits", 11)
        opts.pwm_lsb_nanoseconds = m.get("pwm_lsb_nanoseconds", 130)
        opts.disable_hardware_pulsing = m.get("disable_hardware_pulsing", False)
        if m.get("led_rgb_sequence"):
            opts.led_rgb_sequence = m["led_rgb_sequence"]
        if m.get("panel_type"):
            opts.panel_type = m["panel_type"]
        if hasattr(opts, "drop_privileges"):
            # Keep root so we can still read fonts/config from a home directory.
            opts.drop_privileges = False
        self.matrix = RGBMatrix(options=opts)
        self.canvas = self.matrix.CreateFrameCanvas()

        d = cfg["display"]
        self.font = graphics.Font()
        font_path = os.path.expanduser(d["font"])
        if not os.path.isabs(font_path):
            font_path = os.path.join(HERE, font_path)
        self.font.LoadFont(font_path)
        self.speed = d.get("speed_px_per_sec", 40)
        self.fps = d.get("fps", 60)
        self.baseline = d.get("baseline") or (self.canvas.height + self.font.height) // 2 - 2
        c = d.get("colors", {})
        defaults = {
            "league": "#4FA3FF", "team": "#FFFFFF", "favorite": "#FFB000",
            "score": "#FFE000", "live": "#30FF30", "final": "#A0A0A0",
            "scheduled": "#80C0FF", "separator": "#555555", "news": "#FFFFFF",
        }
        self.colors = {k: color(c.get(k, v)) for k, v in defaults.items()}

    def text_width(self, text):
        # Missing glyphs report -1; treat them as zero width.
        return sum(max(0, self.font.CharacterWidth(ord(ch))) for ch in text)

    def _fix_glyphs(self, segs):
        # BDF fonts from the library may not include the bullet character.
        if self.font.CharacterWidth(0x2022) <= 0:
            segs = [(t.replace("•", "|"), col) for t, col in segs]
        return segs

    def run(self, store):
        pos = self.canvas.width
        segs, total_w, seen_version = [], 0, -1
        frame_time = 1.0 / self.fps
        px_per_frame = self.speed / self.fps
        fpos = float(pos)
        while True:
            t0 = time.monotonic()
            # Only swap in new data at the start of a pass, so text doesn't jump.
            if fpos >= self.canvas.width or not segs:
                games, heads, ver = store.snapshot()
                if ver != seen_version or not segs:
                    segs = self._fix_glyphs(build_segments(games, heads, self.colors))
                    total_w = sum(self.text_width(t) for t, _ in segs)
                    seen_version = ver

            self.canvas.Clear()
            x = int(fpos)
            for text, col in segs:
                w = self.text_width(text)
                if x + w >= 0 and x < self.canvas.width:
                    graphics.DrawText(self.canvas, self.font, x, self.baseline, col, text)
                x += w
                if x >= self.canvas.width:
                    break
            self.canvas = self.matrix.SwapOnVSync(self.canvas)

            fpos -= px_per_frame
            if fpos + total_w < 0:
                fpos = float(self.canvas.width)

            dt = time.monotonic() - t0
            if dt < frame_time:
                time.sleep(frame_time - dt)



# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description="LED matrix sports ticker")
    ap.add_argument("--config", default=os.path.join(HERE, "config.toml"))
    ap.add_argument("--once", action="store_true",
                    help="fetch data once, print the ticker text, and exit (no display)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    store = DataStore(cfg)

    if args.once:
        store.refresh()
        games, heads, _ = store.snapshot()
        plain = {k: None for k in ("league", "team", "favorite", "score", "live",
                                   "final", "scheduled", "separator", "news")}
        print("".join(t for t, _ in build_segments(games, heads, plain)))
        return

    if EMULATED is None:
        sys.exit("No display library found. On the Pi run ./install.sh; on a PC: pip install RGBMatrixEmulator")
    if EMULATED:
        log.info("rgbmatrix not found - running in RGBMatrixEmulator mode")
    store.refresh()  # first fetch before drawing
    interval = cfg.get("refresh", {}).get("seconds", 45)
    threading.Thread(target=store.loop, args=(interval,), daemon=True).start()

    ticker = Ticker(cfg)
    try:
        ticker.run(store)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
