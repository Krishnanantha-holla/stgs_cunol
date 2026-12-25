# cunol! — Samsung Tizen TV Remote (`stgs_cunol`)

Two sleek, dark-mode ways to control Samsung Tizen TVs on Ubuntu (Wayland):

1. **Web / Chrome App Remote** (`server.py` + `static/index.html`) — FastAPI + WebSocket backend with a minimal responsive web UI.
2. **Reblic** (`reblic/`) — Native Ubuntu **GTK 4 + libadwaita** desktop app (no browser or local web server required).

---

## Project Structure

```text
.
├── server.py               # FastAPI + WebSocket backend (127.0.0.1:8765)
├── static/
│   └── index.html          # Dark-mode single-page remote UI
├── launch.sh               # Starts FastAPI server and opens Chrome --app window
├── reblic/
│   ├── reblic.py           # Native GTK 4 + libadwaita desktop app
│   ├── tv_client.py        # Self-contained TVManager, LAN discovery, UPnP audio, app probing
│   ├── assets/reblic.svg   # Vector app icon
│   ├── reblic.desktop      # XDG desktop entry
│   ├── launch.sh           # Launches Reblic directly
│   └── install.sh          # Installs Reblic into ~/.local/share/applications/
├── .gitignore
└── README.md
```

---

## Prerequisites

- **OS:** Ubuntu (tested on Ubuntu 26.04 with Wayland)
- **Network:** Computer and Samsung Tizen TV on the same local network (LAN/Wi-Fi)
- **Python venv:** `~/tvremote-env` with `samsungtvws`, `fastapi`, `uvicorn`, and `websockets`
- **System packages (for Reblic):** Python 3 with `PyGObject` (`gi`), **GTK 4.0**, and **libadwaita 1** (pre-installed on Ubuntu Desktop)
- **Optional:**
  - `google-chrome` (for the standalone web app window via `./launch.sh`)
  - SmartThings CLI (`~/.local/bin/smartthings`) for cloud fallback (Wake-on-LAN `switch:on`, `switch:off`, `audioVolume`, `audioMute`, and app launch)

### Install Python Dependencies

```bash
python3 -m venv ~/tvremote-env
~/tvremote-env/bin/pip install samsungtvws fastapi uvicorn websockets
```

---

## Configuration (Optional Environment Variables)

Both the web server and **Reblic** work out of the box with auto-discovery, and also support optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TV_IP` | `192.168.1.6` | Default TV IP before discovery/pairing |
| `TV_PORT` | `8002` | Samsung TV WebSocket port (`8002` TLS w/ token) |
| `TV_TOKEN_FILE` | `~/.samsungtv_token` | Primary saved auth token path |
| `SMARTTHINGS_BIN` | `~/.local/bin/smartthings` | Path to SmartThings CLI binary |
| `SMARTTHINGS_DEVICE_ID` | *(device UUID)* | Optional SmartThings TV device ID for fallback commands |
| `REBLIC_CLIENT_NAME` | `cunol!` | Device name shown on the TV pairing prompt |

---

## Option 1: Reblic (Native Ubuntu Desktop App)

### Launch

```bash
./reblic/launch.sh
```

> `reblic/tv_client.py` runs with `/usr/bin/python3` (for native GTK 4 + libadwaita) and automatically adds `~/tvremote-env/lib/python*/site-packages` to `sys.path` to load `samsungtvws`.

### Add to Ubuntu App Menu / Dock

```bash
./reblic/install.sh
```

This copies `assets/reblic.svg` and installs `reblic.desktop` into `~/.local/share/applications/reblic.desktop`.

### Features

- **Multi-TV Discovery & Switching:**
  - Click the top-left TV pill to open **Samsung TVs** (shows saved TVs immediately and scans your LAN via SSDP + parallel `/24` port `8002` probing).
  - Displays the TV's friendly name instead of its IP address.
  - Tap a paired TV to switch immediately (no TV popup); tap an unpaired TV to run a 30-second pairing handshake for **`cunol!`**.
  - Supports **Disconnect** (closes connection while keeping the saved token) and **Unpair** (deletes the saved token and removes it from `~/.config/reblic/devices.json`).
  - Manual IP entry fallback is included at the bottom of the dialog.
- **Navigation & Controls:**
  - Fixed, non-resizable `460×820` dark-mode remote (`:minimize,close` header buttons).
  - Circular D-pad (`Up`, `Down`, `Left`, `Right`, `OK`), `Back`, `Settings`, `Source`, `Home`, and `Power`.
  - Playback buttons (`Rewind`, `Play`, `Pause`, `Fast Forward`) with monochrome GNOME symbolic icons.
- **Live Volume & Mute Sync:**
  - Reads and sets real-time hardware volume & mute directly over local UPnP (`http://<tv-ip>:9197/upnp/control/RenderingControl1`) with SmartThings CLI fallback.
  - Polls every 3s and re-syncs 350ms after any volume/mute action.
  - When muted, the slider moves to `0` (red-tinted) and the badge displays **`Muted`**, restoring your previous volume on unmute.
- **Trackpad Mode (`Trackpad Mode` button or `T`):**
  - Expanded `640×460` interactive surface — hover/move freely to move the TV cursor (no hold required).
  - **Left click:** OK (`KEY_ENTER`) · **Right click:** Back (`KEY_RETURN`) · **Scroll:** Up/Down.
  - **Cursor speed button:** Cycles `1× → 2× → 3× → 4.5× → 6×` (synced with the main card's `1.5× / 3× / 5×` presets).
  - **Built-in text bar** + **`Ctrl+V`** clipboard paste + **Typing Mode** (`Tab`) that buffers text and commits the full string with `send_text()` + `end_text()` on **`Enter`**.
  - **Isolated hotkeys:** Normal-mode shortcuts (`+`/`−`, `M`, `H`) are disabled during Trackpad Mode.
  - **Exit:** Press **`Esc`** or **`Ctrl+Q`** (or click **Exit**).
- **Quick Apps:**
  - Live-probes known Tizen app IDs via `GET http://<tv-ip>:8001/api/v2/applications/<id>` on startup, TV switch, and **`↻ Sync`**, highlighting currently running apps.
  - Click **`Manage`** to toggle apps on/off without dealing with raw App IDs (custom App ID entry is tucked inside **Advanced**).
- **Plain-English Errors & Logs:**
  - User-facing toasts translate technical errors (e.g. SmartThings `409`, SSL timeouts) into clear messages while full details are written to `reblic/actions.log`.

---

## Option 2: Web / Chrome App Remote

### Launch

```bash
./launch.sh
```

This starts `server.py` on `http://127.0.0.1:8765` (logs to `/tmp/tv-remote-ui.log` and `actions.log`) and opens a standalone Chrome app window (`google-chrome --app=http://127.0.0.1:8765`).

### Endpoints

| Endpoint | Description |
| --- | --- |
| `GET /` | Serves `static/index.html` |
| `GET /api/status` | Returns connection, pairing, TV name/model/IP, and last error |
| `GET /api/devices` | Lists saved TVs from `tv_config.json` |
| `GET /api/discover` | Scans LAN (SSDP + `/24` port `8002`) and merges with saved TVs |
| `POST /api/select` | Switches to a paired TV silently (or flags `needs_pair: true`) |
| `POST /api/pair` | Runs 30s pairing handshake (`cunol!`) and persists token + config |
| `POST /api/key` | Sends a Samsung remote key (e.g. `KEY_UP`, `KEY_HOME`) |
| `POST /api/text` | Sends text to the TV via `send_text` |
| `POST /api/cursor` | Sends relative cursor delta (`dx`, `dy`) |
| `POST /api/power` | Toggles/turns TV on or off (WS + SmartThings fallback) |
| `POST /api/volume` | Sets TV volume `0–100` via SmartThings CLI |
| `POST /api/mute` | Toggles/sets mute state |
| `POST /api/app` | Launches a Tizen app by ID (WS + SmartThings fallback) |
| `WS /ws` | Low-latency cursor moves, key presses, and live status broadcasts |

---

## Keyboard Shortcuts (Normal Mode)

| Key | Action |
| --- | --- |
| `↑` `↓` `←` `→` | Navigate D-pad |
| `Enter` | OK / Select (`KEY_ENTER`) |
| `Esc` / `Backspace` | Back (`KEY_RETURN`) |
| `+` / `=` / `-` | Volume Up / Down |
| `M` | Mute / Unmute |
| `H` | Home (`KEY_HOME`) |
| `T` | Open Trackpad Mode *(Reblic)* |

---

## First-Time TV Pairing & Tips

1. Make sure the TV is turned on and connected to the same network as your Ubuntu machine.
2. Click **Pair TV** (or **Find TVs** / the TV pill and pick your TV).
3. Press **Allow** on your TV screen when **`cunol!`** appears (you have 30 seconds).
4. On the TV, verify **Settings → General → External Device Manager → Device Connection Manager → Access Notification** is set to **First Time Only** so the TV trusts **`cunol!`** across future sessions.
5. Note for newer Samsung Tizen (2021+) firmware: Samsung disables `tv.app_list()` over WebSocket, so Reblic detects installed apps by probing `http://<tv-ip>:8001/api/v2/applications/<id>`. If you ever want to export *all* regional app IDs directly from the TV, enable Developer Mode once and run:
   ```bash
   sdb connect <tv-ip>:26101
   sdb shell 0 applist
   ```
   Then turn Developer Mode back off.
