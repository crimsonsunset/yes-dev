"""Yes, Dev engine for Linux (X11): auto-approves Chrome's "Allow remote
debugging?" consent dialog through AT-SPI, the Linux accessibility bus.

Same idea as watcher_mac.py, minus the tray: this targets headless boxes driven
over Chrome Remote Desktop, so the burst guard lives in the engine itself.

Chrome only builds its native-UI accessibility tree when asked, so launch it
with `--force-renderer-accessibility=basic`. Without that every frame reports
zero children and nothing is ever found. The dialog then shows up as:

    application  "Google Chrome"
      alert  "Allow remote debugging?"        <-- also repeated under its frame
        ... push button  "Turn off in settings" | "Cancel" | "Allow"

AT-SPI's `press` action on Allow approves the socket (verified on Chrome 159:
the waiting CDP handshake completes). No pointer movement, no focus stealing.

Needs the session's DISPLAY and DBUS_SESSION_BUS_ADDRESS, so run it from the
desktop session's autostart, not from SSH.

    python3 watcher_linux.py --observe    # log dialogs, never press
    python3 watcher_linux.py              # the real loop
"""
from __future__ import annotations

import argparse
import os
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import pyatspi

DIALOG_PATTERN = re.compile(r"^allow remote debugging\??$", re.I)
APPROVE_PATTERN = re.compile(r"^(allow|approve)$", re.I)
BROWSER_APPS = {"Google Chrome", "Chromium"}
DATA_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "yes-dev"
LOG_PATH = DATA_DIR / "yes-dev.log"


def log(message: str, level: str = "INFO") -> None:
    """Print and append one line in the format the trays parse, rolled at 1MB.

    @param message - Line body.
    @param level - Tag such as INFO, ACTION, WARN.
    """
    now = datetime.now()
    line = f"{now:%Y-%m-%d %H:%M:%S}.{now.microsecond // 1000:03d} [{level}] {message}"
    print(line, flush=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if LOG_PATH.exists() and LOG_PATH.stat().st_size > 1_048_576:
        LOG_PATH.replace(LOG_PATH.with_name(LOG_PATH.name + ".1"))
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def find_allow_button():
    """Return the first Allow button inside a consent alert, or None.

    Alerts are direct children of the browser application (and of their frame),
    so only depth 1 is scanned for the host: never the web content.

    @returns AT-SPI accessible for the Allow button, or None.
    """
    desktop = pyatspi.Registry.getDesktop(0)
    for i in range(desktop.childCount):
        app = desktop.getChildAtIndex(i)
        if app is None or app.name not in BROWSER_APPS:
            continue
        for j in range(app.childCount):
            host = app.getChildAtIndex(j)
            if host is None or host.getRole() != pyatspi.ROLE_ALERT or not DIALOG_PATTERN.match(host.name or ""):
                continue
            button = pyatspi.findDescendant(
                host, lambda n: n.getRole() == pyatspi.ROLE_PUSH_BUTTON and APPROVE_PATTERN.match(n.name or ""))
            if button is not None:
                return button
    return None


def press(button) -> bool:
    """Run the button's `press` action.

    @param button - AT-SPI accessible exposing the Action interface.
    @returns True when AT-SPI reports the action ran.
    """
    action = button.queryAction()
    for i in range(action.nActions):
        if action.getName(i) == "press":
            return bool(action.doAction(i))
    return False


def main() -> int:
    """Poll for consent alerts and approve them, pausing on a burst.

    @returns Process exit code.
    """
    ap = argparse.ArgumentParser(description="Yes, Dev Linux engine")
    ap.add_argument("--observe", action="store_true", help="log dialogs, never press")
    ap.add_argument("--interval-ms", type=int, default=250)
    ap.add_argument("--burst-limit", type=int, default=60, help="approvals per minute before pausing, 0 = off")
    args = ap.parse_args()

    recent: deque[float] = deque()
    log(f"engine started pid={os.getpid()} observe={args.observe} burst={args.burst_limit}/min")
    while True:
        time.sleep(args.interval_ms / 1000)
        try:
            button = find_allow_button()
            if button is None:
                continue
            if args.observe:
                log("dialog found (observe only)")
                time.sleep(2)
                continue
            if not press(button):
                log("press reported failure, retrying next sweep", "WARN")
                continue
            log("  APPROVED via AT-SPI press", "ACTION")
            now = time.monotonic()
            recent.append(now)
            while recent and now - recent[0] > 60:
                recent.popleft()
            if args.burst_limit and len(recent) > args.burst_limit:
                log(f"burst guard: {len(recent)} approvals in 60s, pausing 60s", "WARN")
                recent.clear()
                time.sleep(60)
            # ponytail: Chrome redraws the next queued prompt in place; a short
            # settle beats tracking stale refs. Ceiling: ~4 approvals/sec.
            time.sleep(0.25)
        except Exception as err:  # AT-SPI refs die mid-read when a dialog closes
            log(f"sweep error: {err}", "WARN")
            time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())
