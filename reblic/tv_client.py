"""Self-contained Samsung Tizen TV backend for Reblic (Ubuntu desktop app)."""

from __future__ import annotations

import concurrent.futures
import glob
import html
import ipaddress
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

APP_DIR = Path(__file__).resolve().parent
PARENT_DIR = APP_DIR.parent
LOG_FILE = APP_DIR / "actions.log"
CONFIG_DIR = Path(os.path.expanduser("~/.config/reblic"))
CONFIG_FILE = CONFIG_DIR / "devices.json"
APPS_CONFIG_FILE = CONFIG_DIR / "apps.json"
LEGACY_CONFIG_FILE = PARENT_DIR / "tv_config.json"

# Known Samsung Tizen app catalog probed live against /api/v2/applications/<id>.
# Order mirrors your TV's home bar; apps returning 404 are hidden automatically.
DEFAULT_APP_CATALOG: list[dict[str, Any]] = [
    {"name": "Tata Play", "app_id": "3202010022078", "short": "TP", "css": "app-tp"},
    {"name": "Prime Video", "app_id": "3201910019365", "short": "P", "css": "app-pr"},
    {"name": "YouTube", "app_id": "111299001912", "short": "YT", "css": "app-yt"},
    {"name": "Spotify", "app_id": "3201606009684", "short": "S", "css": "app-sp"},
    {"name": "JioHotstar", "app_id": "3201901017640", "short": "JH", "css": "app-jh"},
    {"name": "FanCode", "app_id": "3202111025614", "short": "FC", "css": "app-fc"},
    {"name": "Browser", "app_id": "3202010022079", "short": "BR", "css": "app-br"},
    {"name": "Netflix", "app_id": "3201907018807", "short": "N", "css": "app-nf"},
    {"name": "Apple TV", "app_id": "3201807016597", "short": "TV", "css": "app-at", "hidden": True},
]

DEFAULT_TV_IP = os.environ.get("TV_IP", "192.168.1.6")
DEFAULT_TV_PORT = int(os.environ.get("TV_PORT", "8002"))
DEFAULT_TOKEN_FILE = os.path.expanduser(os.environ.get("TV_TOKEN_FILE", "~/.samsungtv_token"))
SMARTTHINGS_BIN = os.path.expanduser(
    os.environ.get("SMARTTHINGS_BIN", "~/.local/bin/smartthings")
)
SMARTTHINGS_DEVICE_ID = os.environ.get(
    "SMARTTHINGS_DEVICE_ID", "79d7bef6-7838-e0f7-da03-acda8a329d92"
)
CLIENT_NAME = os.environ.get("REBLIC_CLIENT_NAME", "cunol!")


def _bootstrap_venv_site_packages() -> None:
    """Allow system Python (with GTK 4 / libadwaita) to import samsungtvws from ~/tvremote-env."""
    venv_root = os.path.expanduser("~/tvremote-env")
    for pattern in (
        os.path.join(venv_root, "lib", "python*", "site-packages"),
        os.path.join(venv_root, "lib64", "python*", "site-packages"),
    ):
        for path in sorted(glob.glob(pattern)):
            if path not in sys.path:
                sys.path.append(path)


_bootstrap_venv_site_packages()

from samsungtvws import SamsungTVWS  # noqa: E402
from samsungtvws import exceptions as tv_exceptions  # noqa: E402
from samsungtvws.remote import RemoteControlCommand  # noqa: E402


def setup_logger() -> logging.Logger:
    log = logging.getLogger("reblic")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.addHandler(fh)
    log.addHandler(sh)
    return log


logger = setup_logger()


def _is_nonempty_file(path: str) -> bool:
    try:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _device_key(tv_id: str | None, ip: str) -> str:
    return (tv_id or "").strip() or f"ip:{ip}"


def load_tv_store() -> dict[str, Any]:
    """Load multi-TV registry from ~/.config/reblic/devices.json (seeding from ../tv_config.json)."""
    for candidate in (CONFIG_FILE, LEGACY_CONFIG_FILE):
        if not candidate.is_file():
            continue
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if isinstance(data.get("devices"), dict):
                    store = {
                        "active_id": str(data.get("active_id") or ""),
                        "devices": data["devices"],
                    }
                    if candidate != CONFIG_FILE:
                        save_tv_store(store)
                    return store
                if data.get("ip"):
                    key = _device_key(data.get("id"), str(data["ip"]))
                    store = {"active_id": key, "devices": {key: data}}
                    save_tv_store(store)
                    return store
        except Exception as exc:
            logger.warning("Failed to read %s: %s", candidate, exc)
    return {"active_id": "", "devices": {}}


def save_tv_store(store: dict[str, Any]) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(store, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to write %s: %s", CONFIG_FILE, exc)


def _token_file_for_device(
    tv_id: str | None,
    ip: str,
    store: dict[str, Any],
    current_id: str | None,
    current_token_file: str,
) -> str:
    devices = store.get("devices", {})
    key = _device_key(tv_id, ip)
    if key in devices and devices[key].get("token_file"):
        return os.path.expanduser(str(devices[key]["token_file"]))
    for entry in devices.values():
        if entry.get("ip") == ip and entry.get("token_file"):
            if not tv_id or not entry.get("id") or tv_id == entry.get("id"):
                return os.path.expanduser(str(entry["token_file"]))
    if tv_id and current_id and tv_id == current_id:
        return current_token_file
    if not devices and not _is_nonempty_file(current_token_file):
        return DEFAULT_TOKEN_FILE
    if not _is_nonempty_file(DEFAULT_TOKEN_FILE) and not any(
        os.path.expanduser(str(e.get("token_file") or "")) == DEFAULT_TOKEN_FILE
        for e in devices.values()
    ):
        return DEFAULT_TOKEN_FILE
    if tv_id:
        suffix = re.sub(r"[^A-Za-z0-9]+", "_", tv_id.removeprefix("uuid:")).strip("_")[:24]
    else:
        suffix = ip.replace(".", "_")
    return os.path.expanduser(f"~/.samsungtv_token_{suffix}")


def _local_subnets(fallback_ip: str) -> list[ipaddress.IPv4Network]:
    candidates: set[str] = set()
    for target in (("192.168.1.1", 80), ("10.0.0.1", 80), ("8.8.8.8", 80)):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(target)
            local_ip = sock.getsockname()[0]
            sock.close()
            if local_ip and not local_ip.startswith("127."):
                candidates.add(local_ip)
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("127."):
                candidates.add(addr)
    except OSError:
        pass
    if fallback_ip and not fallback_ip.startswith("127."):
        candidates.add(fallback_ip)

    networks: list[ipaddress.IPv4Network] = []
    seen: set[str] = set()
    for addr in sorted(candidates):
        try:
            net = ipaddress.IPv4Network(f"{addr}/24", strict=False)
            if str(net) not in seen:
                seen.add(str(net))
                networks.append(net)
        except ValueError:
            pass
    return networks


def _ssdp_discover(timeout: float = 1.2) -> set[str]:
    found: set[str] = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.settimeout(0.35)
        for st in ("urn:samsung.com:device:RemoteControlReceiver:1", "ssdp:all"):
            msg = (
                "M-SEARCH * HTTP/1.1\r\n"
                "HOST: 239.255.255.250:1900\r\n"
                'MAN: "ssdp:discover"\r\n'
                "MX: 1\r\n"
                f"ST: {st}\r\n"
                "\r\n"
            ).encode("ascii")
            try:
                sock.sendto(msg, ("239.255.255.250", 1900))
            except OSError:
                pass

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            text = data.decode(errors="ignore").lower()
            if (
                "samsung" in text
                or "remotecontrolreceiver" in text
                or ":8001/" in text
                or ":8002/" in text
            ):
                found.add(addr[0])
    finally:
        sock.close()
    return found


def _probe_port(ip: str, port: int = 8002, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def fetch_tv_info(ip: str, timeout: float = 1.0) -> dict[str, Any] | None:
    url = f"http://{ip}:8001/api/v2/"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode(errors="replace"))
    except Exception:
        return None
    device = raw.get("device") if isinstance(raw.get("device"), dict) else {}
    tv_type = str(raw.get("type") or device.get("type") or "")
    if (
        "samsung" not in tv_type.lower()
        and "smarttv" not in tv_type.lower()
        and not device.get("modelName")
    ):
        return None
    name = html.unescape(str(raw.get("name") or device.get("name") or f"Samsung TV ({ip})"))
    token_auth = str(device.get("TokenAuthSupport", "true")).lower() == "true"
    port = 8002 if token_auth else 8001
    return {
        "ip": ip,
        "port": port,
        "name": name,
        "model": str(device.get("modelName") or device.get("model") or "Samsung SmartTV"),
        "os": str(device.get("OS") or "Tizen"),
        "id": str(raw.get("id") or device.get("id") or ""),
        "power_state": str(device.get("PowerState") or "unknown").lower(),
    }


def discover_samsung_tvs(fallback_ip: str) -> list[dict[str, Any]]:
    candidate_ips = _ssdp_discover(timeout=1.2)
    scan_ips: list[str] = []
    for net in _local_subnets(fallback_ip):
        for host in net.hosts():
            ip = str(host)
            if ip not in candidate_ips:
                scan_ips.append(ip)

    if scan_ips:
        with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
            futures = {pool.submit(_probe_port, ip, 8002, 0.35): ip for ip in scan_ips}
            for fut in concurrent.futures.as_completed(futures):
                if fut.result():
                    candidate_ips.add(futures[fut])

    devices: list[dict[str, Any]] = []
    if candidate_ips:
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            futures = {pool.submit(fetch_tv_info, ip, 1.0): ip for ip in sorted(candidate_ips)}
            for fut in concurrent.futures.as_completed(futures):
                info = fut.result()
                if info is not None:
                    devices.append(info)
                elif _probe_port(futures[fut], 8002, 0.35):
                    ip = futures[fut]
                    devices.append(
                        {
                            "ip": ip,
                            "port": 8002,
                            "name": f"Samsung TV ({ip})",
                            "model": "Unknown",
                            "os": "Tizen",
                            "id": "",
                            "power_state": "unknown",
                        }
                    )

    devices.sort(key=lambda d: (d["name"].lower(), d["ip"]))
    return devices


def friendly_error(raw_error: str | None, fallback: str = "Couldn't complete that action. Try again.") -> str:
    """Translate technical API/network errors into short, plain-English messages."""
    if not raw_error:
        return fallback
    low = raw_error.lower()
    if "not paired" in low:
        return "Pair your TV first to use this control."
    if "disconnected" in low:
        return "Disconnected — tap your TV name to reconnect."
    if "409" in low or "device is offline" in low or "not online" in low:
        return "Your TV is turned off or offline."
    if any(tok in low for tok in ("401", "403", "unauthorized", "authorization rejected")):
        return "Permission needed — please re-pair your TV."
    if "429" in low or "rate limit" in low:
        return "Too many requests — wait a moment and try again."
    if "smartthings cli not found" in low:
        return "SmartThings backup isn't installed on this computer."
    if "waiting for approval" in low:
        return f'Press "Allow" for "{CLIENT_NAME}" on your TV screen.'
    if any(
        tok in low
        for tok in (
            "timeout",
            "timed out",
            "unreachable",
            "connection refused",
            "connection reset",
            "no route to host",
            "network is unreachable",
            "broken pipe",
            "errno",
            "eof",
            "ssl",
            "socket",
            "failed to establish",
            "offline",
        )
    ):
        return "Can't reach your TV. Check that it's on and connected to Wi-Fi."
    if "404" in low or "not found" in low:
        return "Couldn't find that TV or app."
    if "status 5" in low or "request to api failed" in low or "{" in raw_error or "traceback" in low:
        return "Your TV didn't respond. Try again in a moment."
    short = raw_error.strip().splitlines()[0]
    return short if len(short) <= 72 else fallback


def run_smartthings_command(command: str, timeout: float = 8.0) -> tuple[bool, str]:
    if not os.path.exists(SMARTTHINGS_BIN):
        return False, f"SmartThings CLI not found at {SMARTTHINGS_BIN}"
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            [SMARTTHINGS_BIN, "devices:commands", SMARTTHINGS_DEVICE_ID, command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, stderr = proc.communicate(timeout=timeout)
        if proc.returncode == 0:
            return True, stdout.strip()
        err = stderr.strip() or stdout.strip()
        return False, err or f"SmartThings exited with code {proc.returncode}"
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.kill()
            proc.wait()
        return False, "SmartThings CLI timed out"
    except Exception as exc:
        return False, f"SmartThings error: {exc}"


def _upnp_soap_request(
    host: str,
    action: str,
    body_xml: str,
    port: int = 9197,
    path: str = "/upnp/control/RenderingControl1",
    timeout: float = 1.5,
) -> str | None:
    service = "urn:schemas-upnp-org:service:RenderingControl:1"
    url = f"http://{host}:{port}{path}"
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{service}">{body_xml}</u:{action}></s:Body>'
        "</s:Envelope>"
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=xml,
        headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{service}#{action}"',
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        logger.debug("UPnP %s failed on %s: %s", action, host, exc)
        return None


def get_upnp_audio_state(host: str, timeout: float = 1.5) -> tuple[int | None, bool | None]:
    """Read live hardware (volume 0-100, muted) directly from Samsung TV UPnP."""
    volume: int | None = None
    muted: bool | None = None

    vol_xml = _upnp_soap_request(
        host,
        "GetVolume",
        "<InstanceID>0</InstanceID><Channel>Master</Channel>",
        timeout=timeout,
    )
    if vol_xml:
        m = re.search(r"<CurrentVolume>\s*(\d+)\s*</CurrentVolume>", vol_xml)
        if m:
            volume = max(0, min(100, int(m.group(1))))

    mute_xml = _upnp_soap_request(
        host,
        "GetMute",
        "<InstanceID>0</InstanceID><Channel>Master</Channel>",
        timeout=timeout,
    )
    if mute_xml:
        m = re.search(r"<CurrentMute>\s*([01]|true|false)\s*</CurrentMute>", mute_xml, re.I)
        if m:
            muted = m.group(1).lower() in ("1", "true")

    return volume, muted


def set_upnp_volume(host: str, volume: int, timeout: float = 1.5) -> bool:
    vol = max(0, min(100, int(volume)))
    res = _upnp_soap_request(
        host,
        "SetVolume",
        f"<InstanceID>0</InstanceID><Channel>Master</Channel><DesiredVolume>{vol}</DesiredVolume>",
        timeout=timeout,
    )
    return res is not None


def load_app_catalog() -> list[dict[str, Any]]:
    """Load app catalog from ~/.config/reblic/apps.json (auto-creating default if missing)."""
    if APPS_CONFIG_FILE.is_file():
        try:
            data = json.loads(APPS_CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return [entry for entry in data if isinstance(entry, dict) and entry.get("app_id")]
        except Exception as exc:
            logger.warning("Failed to read %s: %s", APPS_CONFIG_FILE, exc)
    save_app_catalog(DEFAULT_APP_CATALOG)
    return [dict(item) for item in DEFAULT_APP_CATALOG]


def save_app_catalog(entries: list[dict[str, Any]]) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        APPS_CONFIG_FILE.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to write %s: %s", APPS_CONFIG_FILE, exc)


def probe_installed_apps(
    host: str,
    catalog: list[dict[str, Any]] | None = None,
    timeout: float = 1.2,
) -> list[dict[str, Any]]:
    """Probe /api/v2/applications/<id> in parallel; return installed visible apps in order."""
    entries = catalog if catalog is not None else load_app_catalog()
    visible_entries = [e for e in entries if not e.get("hidden")]

    def _check(entry: dict[str, Any]) -> dict[str, Any] | None:
        app_id = str(entry["app_id"])
        url = f"http://{host}:8001/api/v2/applications/{app_id}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                if resp.status != 200:
                    return None
                info = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return None
        merged = dict(entry)
        merged["installed"] = True
        merged["running"] = bool(info.get("running"))
        merged["visible"] = bool(info.get("visible"))
        merged["version"] = str(info.get("version") or "")
        return merged

    results: list[dict[str, Any] | None] = [None] * len(visible_entries)
    if visible_entries:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            future_map = {
                pool.submit(_check, entry): idx for idx, entry in enumerate(visible_entries)
            }
            for fut in concurrent.futures.as_completed(future_map):
                results[future_map[fut]] = fut.result()

    installed = [r for r in results if r is not None]
    logger.info(
        "ACTION sync_apps host=%s installed=%s",
        host,
        [f"{a['name']}({'run' if a.get('running') else 'idle'})" for a in installed],
    )
    return installed


def get_smartthings_audio_state(
    timeout: float = 8.0,
) -> tuple[int | None, bool | None, str]:
    """Fetch (volume 0-100, muted, iso_timestamp) from SmartThings CLI status."""
    if not os.path.exists(SMARTTHINGS_BIN):
        return None, None, ""
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            [SMARTTHINGS_BIN, "devices:status", SMARTTHINGS_DEVICE_ID, "-j"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, _stderr = proc.communicate(timeout=timeout)
        if proc.returncode != 0:
            return None, None, ""
        data = json.loads(stdout)
        main = data.get("components", {}).get("main", {})
        vol_entry = main.get("audioVolume", {}).get("volume", {})
        mute_entry = main.get("audioMute", {}).get("mute", {})
        vol_val = vol_entry.get("value")
        volume = max(0, min(100, int(vol_val))) if vol_val is not None else None
        mute_val = mute_entry.get("value")
        muted = (str(mute_val).lower() == "muted") if mute_val is not None else None
        ts = str(vol_entry.get("timestamp") or mute_entry.get("timestamp") or "")
        return volume, muted, ts
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.kill()
            proc.wait()
        return None, None, ""
    except Exception as exc:
        logger.debug("SmartThings audio status read failed: %s", exc)
        return None, None, ""


class TVManager:
    """Thread-safe multi-TV SamsungTVWS manager with safe pairing and action logging."""

    def __init__(self) -> None:
        self.store = load_tv_store()
        active_cfg = self.store.get("devices", {}).get(self.store.get("active_id", ""), {})
        if not active_cfg and self.store.get("devices"):
            active_cfg = next(iter(self.store["devices"].values()))
        self.host = str(active_cfg.get("ip") or DEFAULT_TV_IP)
        self.port = int(active_cfg.get("port") or DEFAULT_TV_PORT)
        self.token_file = os.path.expanduser(
            str(active_cfg.get("token_file") or DEFAULT_TOKEN_FILE)
        )
        self.name = str(active_cfg.get("name") or "")
        self.model = str(active_cfg.get("model") or "")
        self.tv_id = str(active_cfg.get("id") or "")
        self._lock = threading.Lock()
        self._tv: SamsungTVWS | None = None
        self.connected = False
        self.manual_disconnect = False
        self.last_error: str | None = None
        self._last_connect_attempt = 0.0
        self._last_st_audio_poll = 0.0

    def has_token(self) -> bool:
        return _is_nonempty_file(self.token_file)

    def status_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "paired": self.has_token(),
            "disconnected": self.manual_disconnect,
            "ip": self.host,
            "port": self.port,
            "name": self.name,
            "model": self.model,
            "id": self.tv_id,
            "last_error": self.last_error,
        }

    def saved_devices(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for entry in self.store.get("devices", {}).values():
            if not isinstance(entry, dict) or not entry.get("ip"):
                continue
            token_path = os.path.expanduser(str(entry.get("token_file") or ""))
            entry_id = str(entry.get("id") or "")
            is_current = bool(
                (entry_id and self.tv_id and entry_id == self.tv_id)
                or entry.get("ip") == self.host
            )
            result.append(
                {
                    "ip": str(entry["ip"]),
                    "port": int(entry.get("port") or 8002),
                    "name": str(entry.get("name") or entry["ip"]),
                    "model": str(entry.get("model") or "Samsung SmartTV"),
                    "os": str(entry.get("os") or "Tizen"),
                    "id": entry_id,
                    "power_state": "on" if (is_current and self.connected) else "saved",
                    "current": is_current,
                    "paired": _is_nonempty_file(token_path),
                    "saved": True,
                }
            )
        result.sort(key=lambda d: (not d["current"], not d["paired"], d["name"].lower(), d["ip"]))
        return result

    def is_device_paired(self, tv_id: str | None, ip: str) -> bool:
        token_path = _token_file_for_device(
            tv_id=tv_id or None,
            ip=ip,
            store=self.store,
            current_id=self.tv_id or None,
            current_token_file=self.token_file,
        )
        return _is_nonempty_file(token_path)

    def discover_merged(self) -> list[dict[str, Any]]:
        discovered = discover_samsung_tvs(self.host)
        merged: dict[str, dict[str, Any]] = {}
        for d in discovered:
            is_current = bool(
                (d["id"] and self.tv_id and d["id"] == self.tv_id) or d["ip"] == self.host
            )
            d["current"] = is_current
            d["paired"] = self.is_device_paired(d["id"], d["ip"])
            d["saved"] = _device_key(d["id"], d["ip"]) in self.store.get("devices", {})
            merged[_device_key(d["id"], d["ip"])] = d
        for s in self.saved_devices():
            key = _device_key(s["id"], s["ip"])
            if key not in merged:
                merged[key] = s
        devices = list(merged.values())
        devices.sort(
            key=lambda d: (
                not d["current"],
                not d["paired"],
                d["power_state"] != "on",
                d["name"].lower(),
                d["ip"],
            )
        )
        logger.info(
            "ACTION discover found=%d total=%d devices=%s",
            len(discovered),
            len(devices),
            [(d["name"], d["ip"], "paired" if d["paired"] else "new") for d in devices],
        )
        return devices

    def _create_client(self, timeout: float | None = None) -> SamsungTVWS:
        if timeout is None:
            timeout = 3.0 if self.has_token() else 30.0
        return SamsungTVWS(
            host=self.host,
            port=self.port,
            token_file=self.token_file,
            timeout=timeout,
            key_press_delay=0.0,
            name=CLIENT_NAME,
        )

    def _close_locked(self) -> None:
        if self._tv is not None:
            try:
                self._tv.close()
            except Exception:
                pass
            self._tv = None
        self.connected = False

    def _persist_locked(self) -> None:
        devices = self.store.setdefault("devices", {})
        ip_key = f"ip:{self.host}"
        if self.tv_id and ip_key in devices:
            devices.pop(ip_key, None)
        key = _device_key(self.tv_id, self.host)
        devices[key] = {
            "ip": self.host,
            "port": self.port,
            "name": self.name,
            "model": self.model,
            "id": self.tv_id,
            "token_file": self.token_file,
        }
        self.store["active_id"] = key
        save_tv_store(self.store)

    def refresh_metadata(self, timeout: float = 1.0) -> bool:
        info = fetch_tv_info(self.host, timeout=timeout)
        if not info:
            return False
        changed = False
        with self._lock:
            if info["name"] and info["name"] != self.name:
                self.name = info["name"]
                changed = True
            if info["model"] and info["model"] != self.model:
                self.model = info["model"]
                changed = True
            if info["id"] and info["id"] != self.tv_id:
                self.tv_id = info["id"]
                changed = True
            if (changed or not self.store.get("devices")) and self.has_token():
                self._persist_locked()
        return changed

    def _ensure_connected_locked(self, force: bool = False, allow_pair: bool = False) -> bool:
        if self._tv is not None and self._tv.is_alive():
            self.connected = True
            return True
        if self.manual_disconnect and not force:
            self.connected = False
            return False
        if not self.has_token() and not allow_pair:
            self.connected = False
            return False
        now = time.monotonic()
        cooldown = 2.0 if self.has_token() else 10.0
        if not force and (now - self._last_connect_attempt) < cooldown:
            self.connected = False
            return False
        self._last_connect_attempt = now
        self._close_locked()
        try:
            client = self._create_client()
            client.open()
            self._tv = client
            self.connected = True
            self.manual_disconnect = False
            self.last_error = None
            logger.info("Connected to %s (%s:%s)", self.name or self.host, self.host, self.port)
            return True
        except tv_exceptions.UnauthorizedError as exc:
            self.last_error = f"TV authorization rejected: {exc}"
            logger.warning(self.last_error)
        except Exception as exc:
            if not self.has_token():
                self.last_error = f"Waiting for approval: press 'Allow' for '{CLIENT_NAME}' on TV"
            else:
                self.last_error = f"TV unreachable ({type(exc).__name__}): {exc}"
            logger.debug(self.last_error)
        self._close_locked()
        return False

    def check_connection(self, blocking: bool = True) -> bool:
        if not self._lock.acquire(blocking=blocking):
            return self.connected
        try:
            return self._ensure_connected_locked(force=False, allow_pair=False)
        finally:
            self._lock.release()

    def select_device(
        self,
        ip: str,
        port: int = 8002,
        name: str | None = None,
        model: str | None = None,
        tv_id: str | None = None,
    ) -> None:
        with self._lock:
            new_token_file = _token_file_for_device(
                tv_id=tv_id or None,
                ip=ip,
                store=self.store,
                current_id=self.tv_id or None,
                current_token_file=self.token_file,
            )
            changed = (
                (ip != self.host)
                or (port != self.port)
                or (new_token_file != self.token_file)
            )
            if changed:
                self._close_locked()
                self._last_connect_attempt = 0.0
                self.last_error = None
            self.host = ip
            self.port = port
            self.token_file = new_token_file
            existing = self.store.get("devices", {}).get(_device_key(tv_id, ip), {})
            if name is not None:
                self.name = name
            elif changed:
                self.name = str(existing.get("name") or "")
            if model is not None:
                self.model = model
            elif changed:
                self.model = str(existing.get("model") or "")
            if tv_id is not None:
                self.tv_id = tv_id
            elif changed:
                self.tv_id = str(existing.get("id") or "")

    def disconnect(self) -> None:
        """Close active WebSocket without deleting the saved pairing token."""
        with self._lock:
            self._close_locked()
            self.manual_disconnect = True
            self.last_error = None
        logger.info("ACTION disconnect ip=%s name=%r", self.host, self.name)

    def unpair(self, device: dict[str, Any] | None = None) -> tuple[bool, str | None]:
        """Delete saved token and remove device entry from Reblic's device store."""
        with self._lock:
            target_ip = str((device or {}).get("ip") or self.host)
            target_id = str((device or {}).get("id") or "")
            if not device:
                target_id = self.tv_id

            target_key = _device_key(target_id, target_ip)
            devices = self.store.get("devices", {})
            entry = devices.get(target_key, {})
            if not entry:
                for k, v in list(devices.items()):
                    if isinstance(v, dict) and v.get("ip") == target_ip:
                        if not target_id or not v.get("id") or v.get("id") == target_id:
                            target_key = k
                            entry = v
                            break

            token_path = os.path.expanduser(
                str(entry.get("token_file") or "")
            ) or _token_file_for_device(
                tv_id=target_id or None,
                ip=target_ip,
                store=self.store,
                current_id=self.tv_id or None,
                current_token_file=self.token_file,
            )

            is_current = bool(
                (target_id and self.tv_id and target_id == self.tv_id)
                or target_ip == self.host
            )
            if is_current:
                self._close_locked()
                self.manual_disconnect = False
                self.last_error = None

            removed = False
            try:
                if token_path and os.path.exists(token_path):
                    os.remove(token_path)
                    removed = True
            except OSError as exc:
                logger.warning("Failed to delete token %s: %s", token_path, exc)
                return False, f"Failed to remove token: {exc}"

            if target_key in devices:
                devices.pop(target_key, None)
            if self.store.get("active_id") == target_key:
                self.store["active_id"] = next(iter(devices), "")
            save_tv_store(self.store)

            target_name = str(
                (device or {}).get("name") or entry.get("name") or self.name or target_ip
            )

        logger.info(
            "ACTION unpair ip=%s name=%r token_removed=%s",
            target_ip,
            target_name,
            removed,
        )
        return True, None

    def select_and_connect(self, device: dict[str, Any]) -> tuple[bool, bool, str | None]:
        """Returns (ok, needs_pair, error)."""
        ip = str(ipaddress.IPv4Address(str(device["ip"]).strip()))
        self.select_device(
            ip=ip,
            port=int(device.get("port") or 8002),
            name=device.get("name"),
            model=device.get("model"),
            tv_id=device.get("id"),
        )
        if not self.name or not self.tv_id:
            self.refresh_metadata(timeout=1.0)
        if not self.has_token():
            return False, True, None
        with self._lock:
            self.manual_disconnect = False
            ok = self._ensure_connected_locked(force=True, allow_pair=False)
            self._persist_locked()
        logger.info(
            "ACTION select ip=%s name=%r ok=%s err=%s",
            self.host,
            self.name,
            ok,
            self.last_error,
        )
        return ok, False, self.last_error

    def pair(self, device: dict[str, Any] | None = None) -> tuple[bool, str | None]:
        if device and device.get("ip"):
            ip = str(ipaddress.IPv4Address(str(device["ip"]).strip()))
            self.select_device(
                ip=ip,
                port=int(device.get("port") or 8002),
                name=device.get("name"),
                model=device.get("model"),
                tv_id=device.get("id"),
            )
            if not self.name or not self.tv_id:
                self.refresh_metadata(timeout=1.0)
        with self._lock:
            ok = self._ensure_connected_locked(force=True, allow_pair=True)
            if ok:
                self._persist_locked()
            err = self.last_error
        logger.info(
            "ACTION pair ip=%s name=%r ok=%s paired=%s err=%s",
            self.host,
            self.name,
            ok,
            self.has_token(),
            err,
        )
        return ok, err

    def _send_with_retry(self, action_name: str, fn: Callable[[SamsungTVWS], None]) -> tuple[bool, str | None]:
        with self._lock:
            if not self.has_token():
                self.connected = False
                self.last_error = "Not paired yet — click 'Pair TV' and allow on TV"
                return False, self.last_error
            if self.manual_disconnect:
                self.connected = False
                self.last_error = "Disconnected — click your TV pill to reconnect"
                return False, self.last_error
            for attempt in range(2):
                was_alive = self._tv is not None and self._tv.is_alive()
                if not self._ensure_connected_locked(force=(attempt == 0), allow_pair=False):
                    return False, self.last_error or "TV is offline"
                assert self._tv is not None
                try:
                    fn(self._tv)
                    self.last_error = None
                    return True, None
                except Exception as exc:
                    self.last_error = f"{action_name} failed: {exc}"
                    logger.warning("%s failed on attempt %d: %s", action_name, attempt + 1, exc)
                    self._close_locked()
                    if not was_alive:
                        break
            return False, self.last_error

    def send_key(self, key: str, times: int = 1) -> tuple[bool, str | None]:
        ok, err = self._send_with_retry(
            f"send_key({key})", lambda tv: tv.send_key(key, times=times, key_press_delay=0.0)
        )
        logger.info("ACTION key=%s times=%d ok=%s err=%s", key, times, ok, err)
        return ok, err

    def send_text(self, text: str) -> tuple[bool, str | None]:
        def _send_and_commit(tv: SamsungTVWS) -> None:
            tv.send_text(text)
            tv.end_text()

        ok, err = self._send_with_retry("send_text", _send_and_commit)
        logger.info("ACTION text=%r ok=%s err=%s", text, ok, err)
        return ok, err

    def send_text_live(self, text: str) -> tuple[bool, str | None]:
        """Replace active TV IME text live without calling end_text()."""
        ok, err = self._send_with_retry("send_text_live", lambda tv: tv.send_text(text))
        logger.info("ACTION text_live=%r ok=%s err=%s", text, ok, err)
        return ok, err

    def commit_text(self) -> tuple[bool, str | None]:
        """Finish/commit an active live text input session on the TV."""
        ok, err = self._send_with_retry("commit_text", lambda tv: tv.end_text())
        logger.info("ACTION text_commit ok=%s err=%s", ok, err)
        return ok, err

    def move_cursor(self, dx: int, dy: int) -> tuple[bool, str | None]:
        with self._lock:
            if self.manual_disconnect:
                return False, "Disconnected — click your TV pill to reconnect"
            if not self._ensure_connected_locked(force=False, allow_pair=False):
                return False, self.last_error or (
                    "Not paired yet — click 'Pair TV' and allow on TV"
                    if not self.has_token()
                    else "TV is offline"
                )
            assert self._tv is not None
            try:
                self._tv.move_cursor(int(dx), int(dy), duration=0)
                self.last_error = None
                return True, None
            except Exception as exc:
                self.last_error = f"move_cursor failed: {exc}"
                self._close_locked()
                return False, self.last_error

    def mouse_action(self, cmd: str) -> tuple[bool, str | None]:
        """Send a ProcessMouseDevice action (LeftPress, LeftRelease, LeftClick, RightClick)."""
        with self._lock:
            if self.manual_disconnect:
                return False, "Disconnected — click your TV pill to reconnect"
            if not self._ensure_connected_locked(force=False, allow_pair=False):
                return False, self.last_error or (
                    "Not paired yet — click 'Pair TV' and allow on TV"
                    if not self.has_token()
                    else "TV is offline"
                )
            assert self._tv is not None
            try:
                self._tv._ws_send(
                    RemoteControlCommand(
                        {
                            "Cmd": cmd,
                            "TypeOfRemote": "ProcessMouseDevice",
                        }
                    ),
                    key_press_delay=0,
                )
                self.last_error = None
                return True, None
            except Exception as exc:
                self.last_error = f"mouse_action({cmd}) failed: {exc}"
                self._close_locked()
                return False, self.last_error

    def run_app(self, app_id: str) -> tuple[bool, str | None]:
        ok, err = self._send_with_retry(f"run_app({app_id})", lambda tv: tv.run_app(app_id))
        if ok:
            logger.info("ACTION app=%s method=ws ok=True", app_id)
            return True, None
        ok_st, msg_st = run_smartthings_command(f'custom.launchapp:launchApp("{app_id}")')
        logger.info(
            "ACTION app=%s method=smartthings ok=%s msg=%s ws_err=%s",
            app_id,
            ok_st,
            msg_st,
            err,
        )
        return ok_st, None if ok_st else (msg_st or err)

    def power_toggle(self) -> tuple[bool, str | None]:
        if self.connected:
            ok, err = self.send_key("KEY_POWER", 1)
            logger.info("ACTION power=toggle method=ws ok=%s err=%s", ok, err)
            return ok, err
        ok_st, msg_st = run_smartthings_command("switch:on")
        logger.info("ACTION power=toggle method=smartthings ok=%s msg=%s", ok_st, msg_st)
        return ok_st, None if ok_st else msg_st

    def get_active_app(self) -> str | None:
        """Return the name of the currently visible app on the TV (local REST, no cloud)."""
        if not self.connected:
            return None
        entries = [{**e, "hidden": False} for e in load_app_catalog()]
        apps = probe_installed_apps(self.host, catalog=entries, timeout=0.8)
        for app in apps:
            if app.get("visible"):
                return str(app.get("name") or "")
        return None

    def get_audio_state(self) -> tuple[int | None, bool | None, str]:
        """Prefer live local UPnP volume/mute (no cloud cache); rate-limit SmartThings fallback."""
        volume, muted = get_upnp_audio_state(self.host)
        if volume is not None or muted is not None:
            return volume, muted, "upnp"
        # When TV is in standby/off, avoid hammering SmartThings (rate limit: 10 req/min)
        now = time.monotonic()
        if (now - self._last_st_audio_poll) < 60.0:
            return None, None, ""
        self._last_st_audio_poll = now
        st_vol, st_mute, _ts = get_smartthings_audio_state()
        if st_vol is not None or st_mute is not None:
            return st_vol, st_mute, "smartthings"
        return None, None, ""

    def set_volume(self, volume: int) -> tuple[bool, str | None]:
        vol = max(0, min(100, int(volume)))
        if set_upnp_volume(self.host, vol):
            logger.info("ACTION volume=%d method=upnp ok=True", vol)
            return True, None
        ok, msg = run_smartthings_command(f"audioVolume:setVolume({vol})")
        logger.info("ACTION volume=%d method=smartthings ok=%s msg=%s", vol, ok, msg)
        return ok, None if ok else msg

    def close(self) -> None:
        with self._lock:
            self._close_locked()
