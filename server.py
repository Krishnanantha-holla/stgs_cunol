import asyncio
import concurrent.futures
import html
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from samsungtvws import SamsungTVWS
from samsungtvws import exceptions as tv_exceptions

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
LOG_FILE = BASE_DIR / "actions.log"
CONFIG_FILE = BASE_DIR / "tv_config.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
logger = logging.getLogger("tv-remote")

TV_IP = os.environ.get("TV_IP", "192.168.1.6")
TV_PORT = int(os.environ.get("TV_PORT", "8002"))
TOKEN_FILE = os.path.expanduser(os.environ.get("TV_TOKEN_FILE", "~/.samsungtv_token"))
SMARTTHINGS_BIN = os.path.expanduser(
    os.environ.get("SMARTTHINGS_BIN", "~/.local/bin/smartthings")
)
SMARTTHINGS_DEVICE_ID = os.environ.get(
    "SMARTTHINGS_DEVICE_ID", "79d7bef6-7838-e0f7-da03-acda8a329d92"
)


def _is_nonempty_file(path: str) -> bool:
    try:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _device_key(tv_id: str | None, ip: str) -> str:
    return (tv_id or "").strip() or f"ip:{ip}"


def load_tv_store() -> dict[str, Any]:
    """Load multi-TV registry from tv_config.json (migrates flat legacy format)."""
    if CONFIG_FILE.is_file():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if isinstance(data.get("devices"), dict):
                    return {
                        "active_id": str(data.get("active_id") or ""),
                        "devices": data["devices"],
                    }
                if data.get("ip"):
                    key = _device_key(data.get("id"), str(data["ip"]))
                    return {"active_id": key, "devices": {key: data}}
        except Exception as exc:
            logger.warning("Failed to read %s: %s", CONFIG_FILE, exc)
    return {"active_id": "", "devices": {}}


def save_tv_store(store: dict[str, Any]) -> None:
    try:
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
    # Also match saved entry by IP when ID is missing on one side
    for entry in devices.values():
        if entry.get("ip") == ip and entry.get("token_file"):
            if not tv_id or not entry.get("id") or tv_id == entry.get("id"):
                return os.path.expanduser(str(entry["token_file"]))
    # Keep existing token file if it's the same TV (even after a DHCP IP change)
    if tv_id and current_id and tv_id == current_id:
        return current_token_file
    # First TV / no existing paired token yet -> use default ~/.samsungtv_token
    if not devices and not _is_nonempty_file(current_token_file):
        return TOKEN_FILE
    if not _is_nonempty_file(TOKEN_FILE) and not any(
        os.path.expanduser(str(e.get("token_file") or "")) == TOKEN_FILE for e in devices.values()
    ):
        return TOKEN_FILE
    # Switching to a genuinely different TV -> give it its own token file
    if tv_id:
        suffix = re.sub(r"[^A-Za-z0-9]+", "_", tv_id.removeprefix("uuid:")).strip("_")[:24]
    else:
        suffix = ip.replace(".", "_")
    return os.path.expanduser(f"~/.samsungtv_token_{suffix}")


def _local_subnets(fallback_ip: str) -> list[ipaddress.IPv4Network]:
    candidates: set[str] = set()
    # Discover primary outbound LAN IP without sending packets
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
        targets = (
            "urn:samsung.com:device:RemoteControlReceiver:1",
            "ssdp:all",
        )
        for st in targets:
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
            if "samsung" in text or "remotecontrolreceiver" in text or ":8001/" in text or ":8002/" in text:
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


def _fetch_tv_info(ip: str, timeout: float = 1.0) -> dict[str, Any] | None:
    url = f"http://{ip}:8001/api/v2/"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode(errors="replace"))
    except Exception:
        return None
    device = raw.get("device") if isinstance(raw.get("device"), dict) else {}
    tv_type = str(raw.get("type") or device.get("type") or "")
    if "samsung" not in tv_type.lower() and "smarttv" not in tv_type.lower() and not device.get("modelName"):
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
        "mac": str(device.get("wifiMac") or ""),
    }


def discover_samsung_tvs(fallback_ip: str) -> list[dict[str, Any]]:
    candidate_ips = _ssdp_discover(timeout=1.2)

    # Also scan local /24 subnet(s) on port 8002 (covers routers blocking multicast)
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
            futures = {pool.submit(_fetch_tv_info, ip, 1.0): ip for ip in sorted(candidate_ips)}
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
                            "mac": "",
                        }
                    )

    devices.sort(key=lambda d: (d["name"].lower(), d["ip"]))
    return devices


class TVManager:
    """Thread-safe, auto-reconnecting wrapper around SamsungTVWS."""

    def __init__(
        self,
        host: str,
        port: int,
        token_file: str,
        name: str | None = None,
        model: str | None = None,
        tv_id: str | None = None,
        store: dict[str, Any] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.token_file = token_file
        self.name = name or ""
        self.model = model or ""
        self.tv_id = tv_id or ""
        self.store: dict[str, Any] = store if store is not None else {"active_id": "", "devices": {}}
        self._lock = threading.Lock()
        self._tv: SamsungTVWS | None = None
        self.connected: bool = False
        self.last_error: str | None = None
        self._last_connect_attempt: float = 0.0

    def status_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "paired": self.has_token(),
            "ip": self.host,
            "port": self.port,
            "name": self.name,
            "model": self.model,
            "id": self.tv_id,
            "last_error": self.last_error,
        }

    def saved_devices_list(self) -> list[dict[str, Any]]:
        devices = self.store.get("devices", {})
        result: list[dict[str, Any]] = []
        for entry in devices.values():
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

    def refresh_metadata(self, timeout: float = 1.0) -> bool:
        info = _fetch_tv_info(self.host, timeout=timeout)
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
            changed = (ip != self.host) or (port != self.port) or (new_token_file != self.token_file)
            if changed:
                self._close_locked()
                self._last_connect_attempt = 0.0
                self.last_error = None
            self.host = ip
            self.port = port
            self.token_file = new_token_file
            # Look up cached metadata for this device if caller omitted it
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

    def _persist_locked(self) -> None:
        devices = self.store.setdefault("devices", {})
        # Remove temporary ip:<host> key once we know the real TV UUID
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

    def persist_config(self) -> None:
        with self._lock:
            self._persist_locked()

    def has_token(self) -> bool:
        return _is_nonempty_file(self.token_file)

    def _create_client(self, timeout: float | None = None) -> SamsungTVWS:
        if timeout is None:
            timeout = 3.0 if self.has_token() else 30.0
        return SamsungTVWS(
            host=self.host,
            port=self.port,
            token_file=self.token_file,
            timeout=timeout,
            key_press_delay=0.0,
            name="cunol!",
        )

    def _close_locked(self) -> None:
        if self._tv is not None:
            try:
                self._tv.close()
            except Exception:
                pass
            self._tv = None
        self.connected = False

    def _ensure_connected_locked(self, force: bool = False, allow_pair: bool = True) -> bool:
        if self._tv is not None and self._tv.is_alive():
            self.connected = True
            return True

        # Never trigger background pairing popups when no token exists yet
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
            self.last_error = None
            logger.info("Connected to Samsung TV at %s:%s", self.host, self.port)
            return True
        except tv_exceptions.UnauthorizedError as exc:
            self.last_error = f"TV authorization rejected: {exc}"
            logger.warning(self.last_error)
        except (TimeoutError, OSError, tv_exceptions.ConnectionFailure, Exception) as exc:
            if not self.has_token():
                self.last_error = "Waiting for TV approval: click 'Allow' on TV within 30s"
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

    def pair(self) -> tuple[bool, str | None]:
        with self._lock:
            ok = self._ensure_connected_locked(force=True, allow_pair=True)
            return ok, self.last_error

    def _send_with_retry(self, action_name: str, fn) -> tuple[bool, str | None]:
        with self._lock:
            if not self.has_token():
                self.connected = False
                self.last_error = "Not paired yet — click 'Pair TV' and allow on TV"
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
        return self._send_with_retry(
            f"send_key({key})",
            lambda tv: tv.send_key(key, times=times, key_press_delay=0.0),
        )

    def send_text(self, text: str) -> tuple[bool, str | None]:
        return self._send_with_retry("send_text", lambda tv: tv.send_text(text))

    def move_cursor(self, dx: int, dy: int) -> tuple[bool, str | None]:
        with self._lock:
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

    def run_app(self, app_id: str) -> tuple[bool, str | None]:
        return self._send_with_retry(
            f"run_app({app_id})",
            lambda tv: tv.run_app(app_id),
        )

    def close(self) -> None:
        with self._lock:
            self._close_locked()


async def run_smartthings_command(command: str, timeout: float = 8.0) -> tuple[bool, str]:
    """Run a SmartThings CLI command asynchronously without blocking the event loop."""
    if not os.path.exists(SMARTTHINGS_BIN):
        return False, f"SmartThings CLI not found at {SMARTTHINGS_BIN}"
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            SMARTTHINGS_BIN,
            "devices:commands",
            SMARTTHINGS_DEVICE_ID,
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        if proc.returncode == 0:
            return True, stdout.decode(errors="replace").strip()
        err = stderr.decode(errors="replace").strip() or stdout.decode(errors="replace").strip()
        return False, err or f"SmartThings exited with code {proc.returncode}"
    except asyncio.TimeoutError:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        return False, "SmartThings CLI timed out"
    except Exception as exc:
        return False, f"SmartThings error: {exc}"


_store = load_tv_store()
_active_cfg = _store.get("devices", {}).get(_store.get("active_id", ""), {})
if not _active_cfg and _store.get("devices"):
    _active_cfg = next(iter(_store["devices"].values()))
tv_manager = TVManager(
    host=str(_active_cfg.get("ip") or TV_IP),
    port=int(_active_cfg.get("port") or TV_PORT),
    token_file=os.path.expanduser(str(_active_cfg.get("token_file") or TOKEN_FILE)),
    name=str(_active_cfg.get("name") or ""),
    model=str(_active_cfg.get("model") or ""),
    tv_id=str(_active_cfg.get("id") or ""),
    store=_store,
)
ws_clients: set[WebSocket] = set()


async def broadcast_status() -> None:
    if not ws_clients:
        return
    payload = json.dumps({"type": "status", **tv_manager.status_dict()})
    stale: list[WebSocket] = []
    for client in list(ws_clients):
        try:
            await client.send_text(payload)
        except Exception:
            stale.append(client)
    for client in stale:
        ws_clients.discard(client)


async def connection_monitor(stop_event: asyncio.Event) -> None:
    prev_state: tuple[bool, str, str] | None = None
    while not stop_event.is_set():
        connected = await asyncio.to_thread(tv_manager.check_connection, False)
        if not tv_manager.name or not tv_manager.tv_id:
            await asyncio.to_thread(tv_manager.refresh_metadata, 1.0)
        cur_state = (connected, tv_manager.host, tv_manager.name)
        if cur_state != prev_state:
            prev_state = cur_state
            await broadcast_status()
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=4.0)
        except asyncio.TimeoutError:
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not tv_manager.name or not tv_manager.tv_id:
        await asyncio.to_thread(tv_manager.refresh_metadata, 1.0)
    logger.info(
        "SERVER start tv=%s:%s name=%r paired=%s log=%s",
        tv_manager.host,
        tv_manager.port,
        tv_manager.name,
        tv_manager.has_token(),
        LOG_FILE,
    )
    stop_event = asyncio.Event()
    monitor_task = asyncio.create_task(connection_monitor(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass
        await asyncio.to_thread(tv_manager.close)
        logger.info("SERVER stop")


app = FastAPI(title="Samsung TV Remote", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class KeyRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=64, pattern="^[A-Z0-9_]+$")
    times: int = Field(default=1, ge=1, le=10)


class TextRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=512)


class CursorRequest(BaseModel):
    dx: int = Field(..., ge=-500, le=500)
    dy: int = Field(..., ge=-500, le=500)


class VolumeRequest(BaseModel):
    volume: int = Field(..., ge=0, le=100)


class PowerRequest(BaseModel):
    action: str = Field(default="toggle", pattern="^(toggle|on|off)$")


class MuteRequest(BaseModel):
    action: str = Field(default="toggle", pattern="^(toggle|mute|unmute)$")


class AppRequest(BaseModel):
    app_id: str = Field(..., min_length=1, max_length=64, pattern="^[A-Za-z0-9._-]+$")


class PairRequest(BaseModel):
    ip: str | None = Field(default=None, max_length=64)
    port: int | None = Field(default=None, ge=1, le=65535)
    name: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    id: str | None = Field(default=None, max_length=128)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    await asyncio.to_thread(tv_manager.check_connection, False)
    return tv_manager.status_dict()


@app.get("/api/devices")
async def get_devices() -> dict[str, Any]:
    return {"ok": True, "devices": tv_manager.saved_devices_list()}


@app.get("/api/discover")
async def get_discover() -> dict[str, Any]:
    discovered = await asyncio.to_thread(discover_samsung_tvs, tv_manager.host)
    merged: dict[str, dict[str, Any]] = {}

    for d in discovered:
        is_current = bool(
            (d["id"] and tv_manager.tv_id and d["id"] == tv_manager.tv_id)
            or d["ip"] == tv_manager.host
        )
        d["current"] = is_current
        d["paired"] = tv_manager.is_device_paired(d["id"], d["ip"])
        d["saved"] = _device_key(d["id"], d["ip"]) in tv_manager.store.get("devices", {})
        merged[_device_key(d["id"], d["ip"])] = d

    # Include saved devices that might currently be in standby / not discovered
    for s in tv_manager.saved_devices_list():
        key = _device_key(s["id"], s["ip"])
        if key not in merged:
            merged[key] = s

    devices = list(merged.values())
    devices.sort(key=lambda d: (not d["current"], not d["paired"], d["power_state"] != "on", d["name"].lower(), d["ip"]))
    logger.info(
        "ACTION discover found=%d total=%d devices=%s",
        len(discovered),
        len(devices),
        [(d["name"], d["ip"], "paired" if d["paired"] else "new") for d in devices],
    )
    return {"ok": True, "devices": devices}


@app.post("/api/select")
async def post_select(req: PairRequest) -> JSONResponse:
    if not req.ip:
        return JSONResponse(status_code=422, content={"ok": False, "error": "IP address required"})
    try:
        validated_ip = str(ipaddress.IPv4Address(req.ip.strip()))
    except ValueError:
        return JSONResponse(status_code=422, content={"ok": False, "error": "Invalid IPv4 address"})

    tv_manager.select_device(
        ip=validated_ip,
        port=req.port or 8002,
        name=req.name,
        model=req.model,
        tv_id=req.id,
    )
    if not tv_manager.name or not tv_manager.tv_id:
        await asyncio.to_thread(tv_manager.refresh_metadata, 1.0)

    if not tv_manager.has_token():
        await broadcast_status()
        return JSONResponse(
            status_code=200,
            content={"ok": False, "needs_pair": True, **tv_manager.status_dict()},
        )

    ok = await asyncio.to_thread(tv_manager.check_connection, True)
    tv_manager.persist_config()
    logger.info(
        "ACTION select ip=%s name=%r ok=%s err=%s",
        tv_manager.host,
        tv_manager.name,
        ok,
        tv_manager.last_error,
    )
    await broadcast_status()
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"ok": ok, "needs_pair": False, **tv_manager.status_dict(), "error": tv_manager.last_error},
    )


@app.post("/api/pair")
async def post_pair(req: PairRequest | None = None) -> JSONResponse:
    if req is not None and req.ip:
        try:
            validated_ip = str(ipaddress.IPv4Address(req.ip.strip()))
        except ValueError:
            return JSONResponse(
                status_code=422,
                content={"ok": False, "error": "Invalid IPv4 address"},
            )
        tv_manager.select_device(
            ip=validated_ip,
            port=req.port or 8002,
            name=req.name,
            model=req.model,
            tv_id=req.id,
        )
        # Fill in TV metadata from /api/v2/ if user entered a manual IP
        if not tv_manager.name or not tv_manager.tv_id:
            info = await asyncio.to_thread(_fetch_tv_info, validated_ip, 1.0)
            if info:
                tv_manager.select_device(
                    ip=validated_ip,
                    port=req.port or info["port"],
                    name=req.name or info["name"],
                    model=req.model or info["model"],
                    tv_id=req.id or info["id"],
                )

    ok, err = await asyncio.to_thread(tv_manager.pair)
    if ok:
        tv_manager.persist_config()
    logger.info(
        "ACTION pair ip=%s name=%r ok=%s paired=%s err=%s",
        tv_manager.host,
        tv_manager.name,
        ok,
        tv_manager.has_token(),
        err,
    )
    await broadcast_status()
    status_code = 200 if ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"ok": ok, **tv_manager.status_dict(), "error": err},
    )


@app.post("/api/key")
async def post_key(req: KeyRequest) -> JSONResponse:
    ok, err = await asyncio.to_thread(tv_manager.send_key, req.key, req.times)
    logger.info("ACTION key=%s times=%d ok=%s err=%s", req.key, req.times, ok, err)
    await broadcast_status()
    status_code = 200 if ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"ok": ok, "connected": tv_manager.connected, "error": err},
    )


@app.post("/api/text")
async def post_text(req: TextRequest) -> JSONResponse:
    ok, err = await asyncio.to_thread(tv_manager.send_text, req.text)
    logger.info("ACTION text=%r ok=%s err=%s", req.text, ok, err)
    await broadcast_status()
    status_code = 200 if ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"ok": ok, "connected": tv_manager.connected, "error": err},
    )


@app.post("/api/cursor")
async def post_cursor(req: CursorRequest) -> JSONResponse:
    ok, err = await asyncio.to_thread(tv_manager.move_cursor, req.dx, req.dy)
    logger.info("ACTION cursor dx=%d dy=%d ok=%s err=%s", req.dx, req.dy, ok, err)
    status_code = 200 if ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"ok": ok, "connected": tv_manager.connected, "error": err},
    )


@app.post("/api/power")
async def post_power(req: PowerRequest) -> JSONResponse:
    if req.action == "on":
        ok, msg = await run_smartthings_command("switch:on")
        logger.info("ACTION power=%s method=smartthings ok=%s msg=%s", req.action, ok, msg)
        return JSONResponse(
            status_code=200 if ok else 502,
            content={"ok": ok, "method": "smartthings", "error": None if ok else msg},
        )

    if req.action == "off":
        ok, err = await asyncio.to_thread(tv_manager.send_key, "KEY_POWER", 1)
        if ok:
            logger.info("ACTION power=off method=ws ok=True")
            await broadcast_status()
            return JSONResponse(content={"ok": True, "method": "ws", "error": None})
        ok_st, msg_st = await run_smartthings_command("switch:off")
        logger.info("ACTION power=off method=smartthings ok=%s msg=%s", ok_st, msg_st)
        return JSONResponse(
            status_code=200 if ok_st else 502,
            content={"ok": ok_st, "method": "smartthings", "error": None if ok_st else msg_st},
        )

    # Toggle: use local WS KEY_POWER when connected, else SmartThings switch:on
    if tv_manager.connected:
        ok, err = await asyncio.to_thread(tv_manager.send_key, "KEY_POWER", 1)
        if ok:
            logger.info("ACTION power=toggle method=ws ok=True")
            await broadcast_status()
            return JSONResponse(content={"ok": True, "method": "ws", "error": None})
        logger.warning("ACTION power=toggle method=ws ok=False err=%s", err)
        await broadcast_status()
        return JSONResponse(
            status_code=503,
            content={"ok": False, "method": "ws", "connected": tv_manager.connected, "error": err},
        )

    ok_st, msg_st = await run_smartthings_command("switch:on")
    logger.info("ACTION power=toggle method=smartthings ok=%s msg=%s", ok_st, msg_st)
    return JSONResponse(
        status_code=200 if ok_st else 502,
        content={"ok": ok_st, "method": "smartthings", "error": None if ok_st else msg_st},
    )


@app.post("/api/volume")
async def post_volume(req: VolumeRequest) -> JSONResponse:
    ok, msg = await run_smartthings_command(f"audioVolume:setVolume({req.volume})")
    logger.info("ACTION volume=%d method=smartthings ok=%s msg=%s", req.volume, ok, msg)
    return JSONResponse(
        status_code=200 if ok else 502,
        content={"ok": ok, "volume": req.volume, "error": None if ok else msg},
    )


@app.post("/api/mute")
async def post_mute(req: MuteRequest) -> JSONResponse:
    if req.action == "toggle":
        ok, err = await asyncio.to_thread(tv_manager.send_key, "KEY_MUTE", 1)
        await broadcast_status()
        if ok:
            logger.info("ACTION mute=toggle method=ws ok=True")
            return JSONResponse(content={"ok": True, "method": "ws", "error": None})
        ok_st, msg_st = await run_smartthings_command("audioMute:mute")
        logger.info("ACTION mute=toggle fallback=smartthings(mute) ok=%s msg=%s ws_err=%s", ok_st, msg_st, err)
        return JSONResponse(
            status_code=200 if ok_st else 502,
            content={"ok": ok_st, "method": "smartthings", "connected": tv_manager.connected, "error": None if ok_st else msg_st},
        )

    cmd = "audioMute:mute" if req.action == "mute" else "audioMute:unmute"
    ok_st, msg_st = await run_smartthings_command(cmd)
    logger.info("ACTION mute=%s method=smartthings ok=%s msg=%s", req.action, ok_st, msg_st)
    return JSONResponse(
        status_code=200 if ok_st else 502,
        content={"ok": ok_st, "method": "smartthings", "error": None if ok_st else msg_st},
    )


@app.post("/api/app")
async def post_app(req: AppRequest) -> JSONResponse:
    ok, err = await asyncio.to_thread(tv_manager.run_app, req.app_id)
    await broadcast_status()
    if ok:
        logger.info("ACTION app=%s method=ws ok=True", req.app_id)
        return JSONResponse(content={"ok": True, "method": "ws", "error": None})

    ok_st, msg_st = await run_smartthings_command(
        f'custom.launchapp:launchApp("{req.app_id}")'
    )
    logger.info("ACTION app=%s method=smartthings ok=%s msg=%s ws_err=%s", req.app_id, ok_st, msg_st, err)
    return JSONResponse(
        status_code=200 if ok_st else 502,
        content={
            "ok": ok_st,
            "method": "smartthings",
            "connected": tv_manager.connected,
            "error": None if ok_st else (msg_st or err),
        },
    )


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    ws_clients.add(ws)
    logger.info("WS client connected (total=%d)", len(ws_clients))
    await ws.send_text(json.dumps({"type": "status", **tv_manager.status_dict()}))
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type")
            if msg_type == "move":
                try:
                    dx = max(-500, min(500, int(msg.get("dx", 0))))
                    dy = max(-500, min(500, int(msg.get("dy", 0))))
                except (ValueError, TypeError):
                    continue
                if dx != 0 or dy != 0:
                    ok, err = await asyncio.to_thread(tv_manager.move_cursor, dx, dy)
                    logger.info("ACTION ws_move dx=%d dy=%d ok=%s err=%s", dx, dy, ok, err)
                    if not ok:
                        await broadcast_status()
                        await ws.send_text(
                            json.dumps(
                                {
                                    "type": "error",
                                    "connected": tv_manager.connected,
                                    "paired": tv_manager.has_token(),
                                    "error": err,
                                }
                            )
                        )
            elif msg_type == "key":
                key = str(msg.get("key", ""))
                if key and len(key) <= 64 and all(c.isalnum() or c == "_" for c in key):
                    ok, err = await asyncio.to_thread(tv_manager.send_key, key, 1)
                    logger.info("ACTION ws_key=%s ok=%s err=%s", key, ok, err)
                    if not ok:
                        await broadcast_status()
                        await ws.send_text(
                            json.dumps(
                                {
                                    "type": "error",
                                    "connected": tv_manager.connected,
                                    "paired": tv_manager.has_token(),
                                    "error": err,
                                }
                            )
                        )
    except WebSocketDisconnect:
        pass
    finally:
        ws_clients.discard(ws)
        logger.info("WS client disconnected (total=%d)", len(ws_clients))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")
