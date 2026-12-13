# Linux support: an AT-SPI engine for the consent prompt

**Repo:** yes-dev (crimsonsunset fork of dev-newb/yes-dev), plus computer-settings and McpMux config
**Ticket:** [crimsonsunset/yes-dev#2](https://github.com/crimsonsunset/yes-dev/issues/2)
**Branch:** main (direct commits, matching this repo's history)
**Status:** engine, docs and Ansible done and verified on a cold boot; McpMux needs the server connected and bound
**Effort:** ~half a day across three repos

## Flow state

| Field | Value |
|---|---|
| Gate | 4 (Phases 1-3 done, 4 waiting on the McpMux connect) |
| Ticket | [#2](https://github.com/crimsonsunset/yes-dev/issues/2) |
| Branch | main |
| Repos | yes-dev, computer-settings, McpMux space config |
| Isolation | in-place |
| QA mode | manual (parallel CDP attaches on erebor, read the log, McpMux tool call) |
| Gates | all |
| Updated | 2026-12-13 |

## Overview

Upstream has Windows and macOS engines and no Linux. erebor (Ubuntu 26.04,
XFCE over Chrome Remote Desktop on DISPLAY `:20`) needs one so a
`chrome-devtools-erebor` McpMux server can drive the real, signed-in Chrome the
same way `chrome-devtools-rivendell` does. Every `--autoConnect` attach raises
"Allow remote debugging?", and with no human watching the CRD session each
attach would hang until it timed out.

What was proven on erebor, Chrome 159, before this plan:

- The prompt is **not** its own X window. `xwininfo -root -tree` shows only the
  browser frame, so `xdotool search --name` can't find it. Clicking coordinates
  would work, but would move the pointer in a desktop Joe also uses.
- AT-SPI is the Linux counterpart of macOS AX, and it exposes the prompt:

```
application  "Google Chrome"
  alert  "Allow remote debugging?"          <-- direct child of the app
    ... push button "Turn off in settings" | "Cancel" | "Allow"
  frame  "<tab> - Google Chrome"
    alert  "Allow remote debugging?"        <-- same alert, repeated under its frame
```

- Chrome only builds this tree when it is asked to at launch. Without
  `--force-renderer-accessibility=basic`, every frame reports 0 children. Setting
  `toolkit-accessibility`, `org.a11y.Status.ScreenReaderEnabled` and
  `ACCESSIBILITY_ENABLED=1` on a running or restarted Chrome did nothing. Only
  the flag worked.
- The AT-SPI `press` action on Allow completes the waiting CDP handshake. Three
  parallel clients connected in 0.9, 1.4 and 1.9 s with nobody at the screen,
  with no pointer movement and no focus change.

**This is not a port of the tray.** erebor is headless and reached over CRD,
so there is nothing for a tray icon to sit in. The engine runs alone, and the
one safety net that matters unattended (the burst guard) moves into it.

## Decisions

| Decision | Rationale |
|---|---|
| AT-SPI `press` action, not xdotool clicks or keystrokes | Same property the other two engines promise: no pointer, no focus stealing. xdotool would need coordinates (the prompt isn't a window) and would fight whoever is using the CRD desktop |
| Launch Chrome with `--force-renderer-accessibility=basic` | The only thing that made Chrome publish its native-UI tree (see Overview). `basic` instead of full keeps web content out of the tree, so pages don't pay full a11y cost |
| Engine-only, no tray | A headless box has no tray to show. `watcher_linux.py` owns the burst guard itself: more than 60 approvals in 60 s pauses it for 60 s, the same default as the other builds. No arm timer: the box exists to be driven by agents, so "on" is the steady state |
| Scan only the app's direct children for the alert | The alert shows up at depth 1 under the application. Never walking into frames keeps every sweep out of web content, the lesson from `shave-down-macos-scan.md` |
| Log `[ACTION]` only after the alert is verified gone | Matches the log contract in `watcher_mac.py`. The prototype logged after `press` returned, which can't be trusted for a count. Phase 1 waits for `STATE_DEFUNCT` |
| Logs under `$XDG_STATE_HOME/yes-dev/` (`~/.local/state/yes-dev/yes-dev.log`) | XDG location for state that persists. Same line format and 1 MB rollover as the other builds, so the log stays readable by the same tooling |
| Start the engine and Chrome from XFCE autostart (`~/.config/autostart/*.desktop`) | The session already has the right `DISPLAY` and `DBUS_SESSION_BUS_ADDRESS`. Running from SSH gets a different D-Bus and sees an empty desktop (found while probing). A systemd user unit would need an import-environment step to get the same values |
| Make a user-level `google-chrome.desktop` override that adds the flag | Covers Chrome started from the panel, the menu, or as the default browser. Editing `/usr/share/applications` would be undone by every Chrome update |
| Enable remote debugging by writing `devtools.remote_debugging.user-enabled` in `Local State` (Chrome stopped) | Same pref as ticking `chrome://inspect/#remote-debugging`. It survives restarts. Rivendell has the same value set |
| Keep this in the fork; no upstream PR yet | Ship it to erebor and give it some mileage first. Revisit an upstream PR once it has run for a couple of weeks (tracked in #2) |

## Scope

**In:**
- `watcher_linux.py`: verify dismissal before logging, `--once` for testing, a
  single-instance lock
- `requirements.txt` marker note (`python3-pyatspi` is apt-only, not pip)
- `docs/linux.md` setup guide plus a README platform line
- computer-settings `linux-box` role: apt packages, yes-dev checkout, Chrome
  desktop override with the flag, the remote debugging pref, both autostart entries
- McpMux: `chrome-devtools-erebor` in the space config, the same SSH stdio
  pattern as rivendell, pointed at `joe@192.168.0.190`
- End-to-end check: an McpMux tool call lists erebor's real tabs

**Out:**
- Wayland: erebor runs X11 under CRD, and Wayland AT-SPI routing differs.
  Revisit if a Wayland box ever needs this
- A tray, puffs, the burst dialog, or Settings UI on Linux: no tray on a headless box (see Decisions)
- The upstream relay / held connection (`cdp_relay.py`) on Linux: it cuts the
  number of prompts, but this engine already answers them in about 0.5 s each.
  Revisit if prompt volume on erebor becomes a problem
- Localised Chrome: English-only, like the other builds' defaults
- Upstream PR to dev-newb/yes-dev: after mileage (see Decisions)

## Architecture

```
XFCE session (DISPLAY :20, session D-Bus)
 ├─ autostart: google-chrome --force-renderer-accessibility=basic
 │     └─ writes ~/.config/google-chrome/DevToolsActivePort (9222 + ws path)
 └─ autostart: python3 watcher_linux.py
       └─ every 250ms: AT-SPI desktop → "Google Chrome" app → direct children
            alert "Allow remote debugging?" → push button "Allow" → press
            → wait for the alert to go → log [ACTION]

Mac (McpMux) ──ssh stdio──▶ erebor: npx chrome-devtools-mcp --autoConnect
                                    └─ reads DevToolsActivePort → prompt → engine approves
```

## Files to create / modify

**yes-dev**

| File | Change |
|---|---|
| [`watcher_linux.py`](../../watcher_linux.py) | New. Dismissal check, `--once`, a lock file under the state dir |
| [`docs/linux.md`](../linux.md) | New. Flag, packages, autostart, troubleshooting (empty tree = missing flag; empty desktop = wrong D-Bus) |
| [`README.md`](../../README.md) | Add Linux to the platform list, linking `docs/linux.md` |
| [`requirements.txt`](../../requirements.txt) | A comment saying Linux needs `python3-pyatspi` from apt |
| [`CHANGELOG.md`](../../CHANGELOG.md) | Unreleased: Linux engine |

**computer-settings** (`ansible/roles/linux-box/`)

| File | Change |
|---|---|
| `tasks/browser-automation.yml` (new) | apt `nodejs npm python3-pyatspi at-spi2-core`; clone yes-dev over https; Chrome `.desktop` override; `Local State` pref; two autostart entries |
| `tasks/main.yml` | Import it under tag `browser_automation` |
| `defaults/main.yml` | `linux_box_yes_dev_path`, `linux_box_chrome_a11y_flag` |

**McpMux**

| File | Change |
|---|---|
| `~/Library/Application Support/com.mcpmux.desktop/spaces/00000000-0000-0000-0000-000000000001.json` | Add `chrome-devtools-erebor`, cloned from `chrome-devtools-rivendell` |

## Phasing

### Phase 1: Harden the engine (~1 hour) - done

- After `press`, poll up to 2 s for the alert to report `STATE_DEFUNCT` (a ref
  that throws also counts as gone). Only then write `[ACTION]`. Probed live:
  a real dismissal goes DEFUNCT in 2-55 ms and leaves the app's children
- Queued prompts are separate alerts with their own AT-SPI paths, all present
  at once, so the sweep presses each in turn
- Wait out Chromium's 500 ms input protector (`ACTIVATION_GUARD_S = 0.6`, the
  same as macOS), measured from the sweep that first saw each alert. Without
  it, a press on a brand-new alert returned success, did nothing, and hit the
  2 s verify timeout
- Don't warn about a missing Allow button until the alert is older than 2 s.
  Chrome publishes the alert before its buttons
- `--once`, and an `fcntl.flock` single-instance lock in the state dir
- Live check kept as [`tests/linux/live-consent.sh`](../../tests/linux/live-consent.sh)

**Outcome (measured):** 3, 5 and 8 parallel attaches each passed with exactly
one `[ACTION]` per client and clients connected in ~0.8 s. Four repeat runs of
3 passed with no warnings. A second engine exits 1 on the lock.

Found along the way: if a client gives up (timeout) before its prompt is
answered, Chrome leaves the prompt up. The next engine start approves it,
which is harmless, but it does count as an approval.

### Phase 2: Docs (~30 min) - done

- [`docs/linux.md`](../linux.md): install, the Chrome flag, running and
  autostart, behavior, limits, a troubleshooting table, and the live check
- README: intro line, a "Start on Linux" section, and the docs index
- `requirements.txt` comment, CHANGELOG `Unreleased` entry with the measurements

**Outcome:** following `docs/linux.md` on a fresh X11 box is enough to get a
prompt approved, with no other source needed. Phase 3 checks this for real:
the Ansible tasks are built from the guide alone.

### Phase 3: Ansible on erebor (~1.5 hours) - done

- New `linux-box/tasks/browser-automation.yml` (tag `browser_automation`)
  instead of growing `remote-desktop.yml`: apt packages, yes-dev clone over
  https to `~/yes-dev`, a user `google-chrome.desktop` copy with the flag added
  to every `Exec=`, autostart entries for Chrome and the engine, and the
  `Local State` pref (Chrome is stopped only when the pref is missing)
- The second run reports `changed=0`

**Outcome (measured):** after a full reboot with no hand steps, the CRD session
came up on its own, Chrome was running with
`--force-renderer-accessibility=basic`, the engine was running from autostart,
9222 was listening, and 3 parallel attaches connected in 0.75-0.9 s with 3
`[ACTION]` lines. Immich was back (200).

### Phase 4: McpMux and end-to-end (~30 min) - in progress

- Added `chrome-devtools-erebor` to the space JSON, cloned from rivendell with
  the host changed to `joe@192.168.0.190`. McpMux picked it up from the file
  (`Added server from user config`) but shows it `bindable` / `disconnected`
  with no tools discovered. It needs connecting in McpMux and adding to the
  same feature sets as rivendell (`All`, `bundle:browser`)
- The exact command from that entry, run directly over stdio:
  `initialize` → 37 tools → `list_pages` returned erebor's real tabs
  (New Tab, Takeout - Google Drive) in 3.1 s, with one `[ACTION]` in the
  engine log and nobody at the screen
- computer-settings changes not committed yet

**Outcome:** the MCP itself works end to end. Left: an McpMux tool call
through the mux, once the server is connected and bound.

## Key files referenced

| File | Note |
|---|---|
| [`watcher_mac.py`](../../watcher_mac.py) | Log contract (`[ACTION]` only after verified dismissal), CLI shape |
| [`watcher.ps1`](../../watcher.ps1) | The other "press, don't click" engine |
| [`docs/planning/shave-down-macos-scan.md`](shave-down-macos-scan.md) | Why the scan must stay shallow |
| [`docs/architecture.md`](../architecture.md) | Process layout of the other two platforms |
| `computer-settings/ansible/roles/yes-dev/tasks/main.yml` | How rivendell installs yes-dev (macOS tray + LaunchAgent) |
| `computer-settings/ansible/roles/linux-box/tasks/remote-desktop.yml` | erebor's XFCE/CRD setup, where the Linux wiring goes |
| McpMux `chrome-devtools-rivendell` entry | The SSH stdio + `--autoConnect` pattern being copied |

## Related documentation

- [crimsonsunset/yes-dev#2](https://github.com/crimsonsunset/yes-dev/issues/2): this ticket
- [ChromeDevTools/chrome-devtools-mcp#825](https://github.com/ChromeDevTools/chrome-devtools-mcp/issues/825): persisted approval, closed as not planned
- [ChromeDevTools/chrome-devtools-mcp#1794](https://github.com/ChromeDevTools/chrome-devtools-mcp/issues/1794): stacked prompts with several clients
