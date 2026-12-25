#!/usr/bin/env python3
"""Reblic — Native Ubuntu (GTK 4 / libadwaita) remote for Samsung Tizen TVs."""

from __future__ import annotations

import ipaddress
import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")

from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tv_client import (  # noqa: E402
    CLIENT_NAME,
    LOG_FILE,
    TVManager,
    friendly_error,
    logger,
)

APP_CSS = """
window, .reblic-root {
  background-color: #080a0f;
  color: #f3f5f9;
}

headerbar {
  background-color: #0e1118;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
  box-shadow: none;
  min-height: 52px;
}

.reblic-card {
  background-color: #12151e;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 20px;
  padding: 16px;
}

.card-title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #8b93a7;
}

.status-pill {
  background-color: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.10);
  border-radius: 999px;
  padding: 5px 12px;
  font-size: 13px;
  font-weight: 600;
  color: #c7cedd;
}

.status-pill:hover {
  background-color: rgba(255, 255, 255, 0.09);
  border-color: rgba(255, 255, 255, 0.18);
}

.status-dot {
  min-width: 9px;
  min-height: 9px;
  border-radius: 999px;
  background-color: #f59e0b;
}

.status-dot.connected {
  background-color: #22c55e;
}

.status-dot.offline {
  background-color: #ef4444;
}

.pair-pill {
  background-color: rgba(59, 130, 246, 0.22);
  border: 1px solid rgba(59, 130, 246, 0.45);
  border-radius: 999px;
  color: #93c5fd;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 12px;
}

.pair-pill:hover {
  background-color: rgba(59, 130, 246, 0.34);
}

.power-btn {
  background-color: rgba(239, 68, 68, 0.16);
  border: 1px solid rgba(239, 68, 68, 0.32);
  border-radius: 999px;
  color: #fca5a5;
  padding: 5px 12px;
  font-weight: 600;
}

.power-btn:hover {
  background-color: rgba(239, 68, 68, 0.28);
}

.top-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 999px;
  color: #f3f5f9;
  padding: 5px 12px;
}

.top-btn:hover {
  background-color: #222736;
}

.dpad-ring {
  background-image: radial-gradient(circle at 50% 35%, #202636, #141822 72%);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  padding: 14px;
}

.dpad-dir {
  background-color: transparent;
  border: none;
  border-radius: 999px;
  min-width: 56px;
  min-height: 56px;
  color: #a9b1c4;
  font-size: 20px;
  font-weight: 700;
}

.dpad-dir:hover {
  background-color: rgba(255, 255, 255, 0.06);
  color: #ffffff;
}

.dpad-dir:active {
  background-color: rgba(59, 130, 246, 0.28);
}

.dpad-ok {
  background-image: linear-gradient(160deg, #282f42, #181c28);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  min-width: 78px;
  min-height: 78px;
  color: #ffffff;
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.dpad-ok:hover {
  background-image: linear-gradient(160deg, #323b52, #1f2433);
}

.dpad-ok:active {
  background-image: none;
  background-color: #3b82f6;
}

.pill-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 14px;
  color: #f3f5f9;
  min-height: 40px;
  font-size: 13px;
  font-weight: 500;
}

.pill-btn:hover {
  background-color: #232838;
  border-color: rgba(255, 255, 255, 0.16);
}

.pill-btn:active {
  background-color: #2d3549;
}

.pill-btn.muted-active {
  background-color: rgba(239, 68, 68, 0.18);
  border-color: rgba(239, 68, 68, 0.42);
  color: #fca5a5;
}

.vol-badge {
  font-variant-numeric: tabular-nums;
  font-size: 13px;
  font-weight: 700;
  color: #f3f5f9;
}

scale trough {
  background-color: #222736;
  min-height: 6px;
  border-radius: 999px;
}

scale highlight {
  background-color: #3b82f6;
  min-height: 6px;
  border-radius: 999px;
}

scale slider {
  background-color: #ffffff;
  border: 2px solid #3b82f6;
  border-radius: 999px;
  min-width: 18px;
  min-height: 18px;
}

scale.muted highlight {
  background-color: #ef4444;
}

scale.muted slider {
  border-color: #ef4444;
  opacity: 0.75;
}

.vol-badge.muted {
  color: #fca5a5;
}

.trackpad-box {
  background-image: linear-gradient(180deg, #161a26, #10131c);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 16px;
  min-height: 155px;
}

.trackpad-box.dragging {
  border-color: rgba(59, 130, 246, 0.65);
}

.seg-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 999px;
  color: #8b93a7;
  font-size: 11px;
  font-weight: 700;
  padding: 3px 9px;
  min-height: 24px;
}

.seg-btn.active {
  background-color: #2a3146;
  color: #f3f5f9;
  border-color: rgba(255, 255, 255, 0.16);
}

.text-entry {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 12px;
  color: #f3f5f9;
  min-height: 40px;
  padding: 0 12px;
}

.send-btn {
  background-color: #3b82f6;
  border: none;
  border-radius: 12px;
  color: #ffffff;
  font-weight: 600;
  min-height: 40px;
  padding: 0 16px;
}

.send-btn:hover {
  background-color: #2563eb;
}

.app-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 10px 6px;
  color: #e5e9f2;
  font-size: 12px;
  font-weight: 500;
}

.app-btn:hover {
  background-color: #23293a;
  border-color: rgba(255, 255, 255, 0.16);
}

.app-badge {
  border-radius: 10px;
  min-width: 34px;
  min-height: 34px;
  color: #ffffff;
  font-size: 13px;
  font-weight: 800;
}

.app-yt { background-color: #dc2626; }
.app-nf { background-color: #b91c1c; }
.app-pr { background-color: #0284c7; }
.app-ds { background-color: #1d4ed8; }
.app-jh { background-color: #7c3aed; }
.app-sp { background-color: #16a34a; }
.app-at { background-color: #374151; }
.app-tp { background-color: #e11d48; }
.app-fc { background-color: #ea580c; }
.app-br { background-color: #2563eb; }

.app-btn.running {
  border-color: rgba(34, 197, 94, 0.50);
  background-color: rgba(34, 197, 94, 0.08);
}

.sync-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 999px;
  color: #a9b1c4;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 10px;
  min-height: 24px;
}

.sync-btn:hover {
  background-color: #23293a;
  color: #f3f5f9;
}

.shortcut-hint {
  color: #7c859a;
  font-size: 11px;
}

.device-card {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 14px;
  padding: 10px 12px;
  color: #f3f5f9;
}

.device-card.current {
  border-color: rgba(59, 130, 246, 0.55);
  background-color: rgba(59, 130, 246, 0.10);
}

.device-row {
  background-color: transparent;
  border: none;
  border-radius: 10px;
  padding: 2px 2px;
  color: #f3f5f9;
}

.device-row:hover {
  background-color: rgba(255, 255, 255, 0.04);
}

.device-actions-bar {
  border-top: 1px solid rgba(255, 255, 255, 0.07);
  padding-top: 8px;
}

.sub-action-btn {
  background-color: #222738;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  color: #d7ddec;
  font-size: 12px;
  font-weight: 600;
  min-height: 30px;
  padding: 2px 12px;
}

.sub-action-btn:hover {
  background-color: #2c3348;
  border-color: rgba(255, 255, 255, 0.22);
}

.sub-action-btn.danger {
  background-color: rgba(239, 68, 68, 0.14);
  border-color: rgba(239, 68, 68, 0.30);
  color: #fca5a5;
}

.sub-action-btn.danger:hover {
  background-color: rgba(239, 68, 68, 0.26);
  border-color: rgba(239, 68, 68, 0.48);
}

.mini-pill {
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  padding: 2px 9px;
  min-height: 20px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  background-color: rgba(255, 255, 255, 0.07);
  color: #cbd5e1;
}

.mini-pill.on {
  background-color: rgba(34, 197, 94, 0.14);
  border-color: rgba(34, 197, 94, 0.34);
  color: #86efac;
}

.mini-pill.paired {
  background-color: rgba(59, 130, 246, 0.14);
  border-color: rgba(59, 130, 246, 0.36);
  color: #93c5fd;
}

.action-chip {
  border-radius: 10px;
  padding: 5px 11px;
  font-size: 12px;
  font-weight: 700;
  background-color: #3b82f6;
  color: #ffffff;
}

.action-chip.switch {
  background-color: #252b3d;
  color: #f3f5f9;
  border: 1px solid rgba(255, 255, 255, 0.14);
}

.action-chip.active {
  background-color: rgba(34, 197, 94, 0.18);
  color: #86efac;
  border: 1px solid rgba(34, 197, 94, 0.35);
}

.pair-banner {
  background-color: rgba(59, 130, 246, 0.18);
  border: 1px solid rgba(59, 130, 246, 0.38);
  border-radius: 12px;
  padding: 10px 12px;
  color: #bfdbfe;
  font-size: 12px;
}

.focus-mode-pad {
  background-image: linear-gradient(180deg, #121622, #0b0e16);
  border: 1px solid rgba(59, 130, 246, 0.35);
  border-radius: 20px;
}

.focus-mode-pad.dragging {
  border-color: rgba(129, 140, 248, 0.85);
  background-image: linear-gradient(180deg, #161c2e, #0e1220);
}

.focus-mode-title {
  font-size: 16px;
  font-weight: 700;
  color: #f3f5f9;
}

.focus-mode-pill {
  background-color: rgba(59, 130, 246, 0.16);
  border: 1px solid rgba(59, 130, 246, 0.36);
  border-radius: 999px;
  color: #93c5fd;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 12px;
}

.exit-pill {
  background-color: rgba(239, 68, 68, 0.16);
  border: 1px solid rgba(239, 68, 68, 0.34);
  border-radius: 999px;
  color: #fca5a5;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 12px;
}

.exit-pill:hover {
  background-color: rgba(239, 68, 68, 0.28);
}

.numpad-btn {
  background-color: #191d29;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 12px;
  color: #f3f5f9;
  min-height: 40px;
  font-size: 15px;
  font-weight: 600;
}

.numpad-btn:hover {
  background-color: #232838;
  border-color: rgba(255, 255, 255, 0.18);
}

.numpad-btn:active {
  background-color: #3b82f6;
}

.muted {
  color: #8b93a7;
  font-size: 12px;
}
"""


def _load_css() -> None:
    provider = Gtk.CssProvider()
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(APP_CSS)
    else:
        provider.load_from_data(APP_CSS.encode("utf-8"))
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _make_card(title: str) -> tuple[Gtk.Box, Gtk.Box]:
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    card.add_css_class("reblic-card")
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    lbl = Gtk.Label(label=title.upper(), xalign=0.0)
    lbl.add_css_class("card-title")
    lbl.set_hexpand(True)
    header.append(lbl)
    card.append(header)
    return card, header


class DevicesDialog(Adw.Window):
    """Multi-TV switcher & local-network discovery modal."""

    def __init__(self, parent: "ReblicWindow") -> None:
        super().__init__(
            title="Samsung TVs",
            transient_for=parent,
            modal=True,
            default_width=410,
            default_height=460,
        )
        self.parent_win = parent
        self.tv = parent.tv

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.rescan_btn = Gtk.Button(label="Rescan")
        self.rescan_btn.add_css_class("top-btn")
        self.rescan_btn.connect("clicked", lambda _b: self.start_scan())
        header.pack_end(self.rescan_btn)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(14)
        body.set_margin_bottom(14)
        body.set_margin_start(14)
        body.set_margin_end(14)

        self.sub_lbl = Gtk.Label(label="Tap a TV to switch or pair", xalign=0.0)
        self.sub_lbl.add_css_class("muted")
        body.append(self.sub_lbl)

        self.pair_banner = Gtk.Label(label="", xalign=0.0, wrap=True)
        self.pair_banner.add_css_class("pair-banner")
        self.pair_banner.set_visible(False)
        body.append(self.pair_banner)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll.set_child(self.list_box)
        body.append(scroll)

        manual_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.manual_entry = Gtk.Entry()
        self.manual_entry.set_placeholder_text("Or enter TV IP (e.g. 192.168.1.6)")
        self.manual_entry.set_hexpand(True)
        self.manual_entry.add_css_class("text-entry")
        self.manual_entry.connect("activate", self._on_manual_pair)
        manual_btn = Gtk.Button(label="Pair IP")
        manual_btn.add_css_class("send-btn")
        manual_btn.connect("clicked", self._on_manual_pair)
        manual_box.append(self.manual_entry)
        manual_box.append(manual_btn)
        body.append(manual_box)

        toolbar.set_content(body)
        self.set_content(toolbar)

        self._render_devices(self.tv.saved_devices(), scanning=True)
        self.start_scan()

    def _clear_list(self) -> None:
        while True:
            child = self.list_box.get_first_child()
            if child is None:
                break
            self.list_box.remove(child)

    def _render_devices(self, devices: list[dict[str, Any]], scanning: bool = False) -> None:
        self._clear_list()
        if not devices:
            msg = (
                "Scanning your local network for Samsung TVs…"
                if scanning
                else "No Samsung TVs found. Make sure the TV is on and on the same LAN, or enter its IP below."
            )
            lbl = Gtk.Label(label=msg, wrap=True, justify=Gtk.Justification.CENTER)
            lbl.add_css_class("muted")
            lbl.set_margin_top(28)
            lbl.set_margin_bottom(28)
            self.list_box.append(lbl)
            return

        for d in devices:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("device-card")
            if d.get("current"):
                card.add_css_class("current")

            btn = Gtk.Button()
            btn.add_css_class("device-row")
            btn.set_tooltip_text(f"{d['name']} ({d['ip']})")

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            meta.set_hexpand(True)

            name_lbl = Gtk.Label(label=str(d["name"]), xalign=0.0)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            meta.append(name_lbl)

            detail_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            model_lbl = Gtk.Label(label=str(d.get("model") or "Samsung TV"), xalign=0.0)
            model_lbl.add_css_class("muted")
            detail_row.append(model_lbl)

            power_state = str(d.get("power_state") or "").lower()
            if power_state == "on":
                p = Gtk.Label(label="On")
                p.set_valign(Gtk.Align.CENTER)
                p.add_css_class("mini-pill")
                p.add_css_class("on")
                detail_row.append(p)
            elif power_state == "saved":
                p = Gtk.Label(label="Saved")
                p.set_valign(Gtk.Align.CENTER)
                p.add_css_class("mini-pill")
                detail_row.append(p)

            if d.get("paired"):
                pr = Gtk.Label(label="Paired")
                pr.set_valign(Gtk.Align.CENTER)
                pr.add_css_class("mini-pill")
                pr.add_css_class("paired")
                detail_row.append(pr)

            meta.append(detail_row)
            row.append(meta)

            action_lbl = Gtk.Label(label="Pair")
            action_lbl.add_css_class("action-chip")
            if d.get("current") and self.tv.connected:
                action_lbl.set_text("Active")
                action_lbl.add_css_class("active")
            elif d.get("current") and d.get("paired"):
                action_lbl.set_text("Connect")
                action_lbl.add_css_class("switch")
            elif d.get("paired"):
                action_lbl.set_text("Switch")
                action_lbl.add_css_class("switch")
            row.append(action_lbl)

            btn.set_child(row)
            btn.connect("clicked", lambda _b, dev=d, lbl=action_lbl: self._on_device_clicked(dev, lbl))
            card.append(btn)

            if d.get("paired"):
                actions_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
                actions_bar.add_css_class("device-actions-bar")
                if d.get("current") and self.tv.connected:
                    disc_btn = Gtk.Button(label="Disconnect")
                    disc_btn.add_css_class("sub-action-btn")
                    disc_btn.set_tooltip_text("Disconnect now (keeps pairing token)")
                    disc_btn.connect("clicked", lambda _b, dev=d: self._on_disconnect_clicked(dev))
                    actions_bar.append(disc_btn)
                unpair_btn = Gtk.Button(label="Unpair")
                unpair_btn.add_css_class("sub-action-btn")
                unpair_btn.add_css_class("danger")
                unpair_btn.set_tooltip_text("Delete saved pairing token for this TV")
                unpair_btn.connect("clicked", lambda _b, dev=d: self._on_unpair_clicked(dev))
                actions_bar.append(unpair_btn)
                card.append(actions_bar)

            self.list_box.append(card)

    def start_scan(self) -> None:
        self.rescan_btn.set_sensitive(False)
        self.sub_lbl.set_text("Scanning local network (SSDP + port 8002)…")

        def worker() -> None:
            devices = self.tv.discover_merged()
            GLib.idle_add(self._on_scan_done, devices)

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, devices: list[dict[str, Any]]) -> bool:
        self.rescan_btn.set_sensitive(True)
        self._render_devices(devices, scanning=False)
        count = len(devices)
        self.sub_lbl.set_text(
            f"{count} TV{'s' if count != 1 else ''} available — tap to control"
            if count
            else "No Samsung TVs discovered yet"
        )
        return False

    def _set_rows_sensitive(self, sensitive: bool) -> None:
        child = self.list_box.get_first_child()
        while child is not None:
            child.set_sensitive(sensitive)
            child = child.get_next_sibling()

    def _on_device_clicked(self, dev: dict[str, Any], badge: Gtk.Label) -> None:
        self._set_rows_sensitive(False)
        prev = badge.get_text()
        badge.set_text("Connecting…" if dev.get("paired") else "Pairing…")

        def worker() -> None:
            if dev.get("paired"):
                ok, needs_pair, err = self.tv.select_and_connect(dev)
                if not needs_pair:
                    GLib.idle_add(self._on_select_done, ok, dev, err, badge, prev)
                    return
            GLib.idle_add(self._show_pair_banner, str(dev.get("name") or dev["ip"]))
            ok, err = self.tv.pair(dev)
            GLib.idle_add(self._on_pair_done, ok, err, badge, prev)

        threading.Thread(target=worker, daemon=True).start()

    def _show_pair_banner(self, target: str) -> bool:
        self.pair_banner.set_text(
            f'Waiting for approval on {target}… Press "Allow" for "{CLIENT_NAME}" on your TV remote (30s).'
        )
        self.pair_banner.set_visible(True)
        return False

    def _on_select_done(
        self, ok: bool, dev: dict[str, Any], err: str | None, badge: Gtk.Label, prev: str
    ) -> bool:
        self.parent_win.update_status_ui()
        if ok:
            self.parent_win.show_toast(f"Controlling {self.tv.name or dev['name']}")
            self.close()
            return False
        self._set_rows_sensitive(True)
        badge.set_text(prev)
        self.pair_banner.set_text(friendly_error(err, "Could not connect to your TV."))
        self.pair_banner.set_visible(True)
        return False

    def _on_disconnect_clicked(self, dev: dict[str, Any]) -> None:
        self._set_rows_sensitive(False)

        def worker() -> None:
            self.tv.disconnect()
            GLib.idle_add(self._after_disconnect_or_unpair, f"Disconnected from {dev['name']}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_unpair_clicked(self, dev: dict[str, Any]) -> None:
        self._set_rows_sensitive(False)

        def worker() -> None:
            ok, err = self.tv.unpair(dev)
            msg = f"Unpaired {dev['name']}" if ok else (err or "Unpair failed")
            GLib.idle_add(self._after_disconnect_or_unpair, msg, ok)

        threading.Thread(target=worker, daemon=True).start()

    def _after_disconnect_or_unpair(self, msg: str, ok: bool = True) -> bool:
        self.parent_win.update_status_ui()
        self.parent_win.show_toast(msg)
        if not ok:
            self.pair_banner.set_text(msg)
            self.pair_banner.set_visible(True)
        self._render_devices(self.tv.saved_devices(), scanning=True)
        self.start_scan()
        return False

    def _on_pair_done(self, ok: bool, err: str | None, badge: Gtk.Label | None, prev: str) -> bool:
        self.parent_win.update_status_ui()
        if ok:
            self.pair_banner.set_visible(False)
            self.parent_win.show_toast(f"Connected to {self.tv.name or self.tv.host} — good to go!")
            self.close()
            return False
        self._set_rows_sensitive(True)
        if badge is not None:
            badge.set_text(prev)
        self.pair_banner.set_text(friendly_error(err, "Pairing timed out — try again."))
        self.pair_banner.set_visible(True)
        return False

    def _on_manual_pair(self, _widget: Gtk.Widget) -> None:
        raw_ip = self.manual_entry.get_text().strip()
        if not raw_ip:
            return
        try:
            ip = str(ipaddress.IPv4Address(raw_ip))
        except ValueError:
            self.pair_banner.set_text("Please enter a valid IPv4 address (e.g. 192.168.1.6).")
            self.pair_banner.set_visible(True)
            return
        self._set_rows_sensitive(False)
        self._show_pair_banner(ip)

        def worker() -> None:
            ok, err = self.tv.pair({"ip": ip})
            GLib.idle_add(self._on_pair_done, ok, err, None, "")

        threading.Thread(target=worker, daemon=True).start()


class TrackpadModeWindow(Adw.Window):
    """Focused trackpad + keyboard control mode; press Esc (or Ctrl+Q) to exit."""

    SPEED_PRESETS = (1.0, 2.0, 3.0, 4.5, 6.0)

    def __init__(self, parent: "ReblicWindow") -> None:
        super().__init__(
            title="Trackpad Mode",
            transient_for=parent,
            modal=True,
            default_width=640,
            default_height=460,
            resizable=False,
        )
        self.parent_win = parent
        self.typing_mode = False
        self._live_text = ""
        self._last_motion_x: float | None = None
        self._last_motion_y: float | None = None
        self._left_down = False
        self._is_dragging = False
        self._drag_dist = 0.0
        self._scroll_accum_x = 0.0
        self._scroll_accum_y = 0.0
        self._last_scroll_ts = 0.0

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_title(False)
        header.set_decoration_layout(":close")

        self.mode_btn = Gtk.Button(label="Nav Mode")
        self.mode_btn.add_css_class("focus-mode-pill")
        self.mode_btn.set_tooltip_text("Toggle Nav / Typing mode (Tab)")
        self.mode_btn.connect("clicked", lambda _b: self._toggle_typing_mode())
        header.pack_start(self.mode_btn)

        self.speed_btn = Gtk.Button(label=f"Speed: {self.parent_win._sensitivity:g}×")
        self.speed_btn.add_css_class("top-btn")
        self.speed_btn.set_tooltip_text("Click to cycle cursor speed (1× → 6×)")
        self.speed_btn.connect("clicked", lambda _b: self._cycle_speed())
        header.pack_start(self.speed_btn)

        paste_btn = Gtk.Button(label="Paste")
        paste_btn.add_css_class("top-btn")
        paste_btn.set_tooltip_text("Paste laptop clipboard directly to TV (Ctrl+V)")
        paste_btn.connect("clicked", lambda _b: self._paste_from_clipboard())
        header.pack_start(paste_btn)

        exit_btn = Gtk.Button(label="Exit  (Ctrl+Esc)")
        exit_btn.add_css_class("exit-pill")
        exit_btn.connect("clicked", lambda _b: self.close())
        header.pack_end(exit_btn)
        toolbar.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(14)
        body.set_margin_bottom(14)
        body.set_margin_start(14)
        body.set_margin_end(14)

        self.pad = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.pad.add_css_class("focus-mode-pad")
        self.pad.set_vexpand(True)
        self.pad.set_hexpand(True)

        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        center.set_halign(Gtk.Align.CENTER)
        center.set_valign(Gtk.Align.CENTER)
        center.set_vexpand(True)

        title = Gtk.Label(label="Trackpad & Keyboard Mode")
        title.add_css_class("focus-mode-title")
        self.status_lbl = Gtk.Label(
            label="Move cursor freely · Left click OK · Right click Back"
        )
        self.status_lbl.add_css_class("muted")
        hint = Gtk.Label(
            label="Hold & move: Drag  ·  2-finger / Wheel: Scroll  ·  Ctrl+V: Paste  ·  Esc: Back  ·  Ctrl+Esc: Exit",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        hint.add_css_class("shortcut-hint")

        center.append(title)
        center.append(self.status_lbl)
        center.append(hint)
        self.pad.append(center)
        body.append(self.pad)

        # Hover motion sends relative cursor deltas immediately (no drag hold required)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.pad.add_controller(motion)

        # Left button press/release supports both Click (-> OK) and Drag (LeftPress + Move + LeftRelease)
        left_click = Gtk.GestureClick()
        left_click.set_button(1)
        left_click.connect("pressed", self._on_left_pressed)
        left_click.connect("released", self._on_left_released)
        left_click.connect("stopped", self._on_left_stopped)
        self.pad.add_controller(left_click)

        # Right click -> Back (KEY_RETURN)
        right_click = Gtk.GestureClick()
        right_click.set_button(3)
        right_click.connect("pressed", self._on_right_click)
        self.pad.add_controller(right_click)

        # Smooth 2-finger touchpad + discrete mouse wheel scroll (vertical & horizontal)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        scroll.connect("scroll-end", self._on_scroll_end)
        self.pad.add_controller(scroll)

        # Keyboard controller for Esc exit + Nav/Typing forwarding
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        toolbar.set_content(body)
        self.set_content(toolbar)

    def _cycle_speed(self) -> None:
        cur = self.parent_win._sensitivity
        next_val = self.SPEED_PRESETS[0]
        for v in self.SPEED_PRESETS:
            if v > cur + 0.05:
                next_val = v
                break
        self.parent_win._sensitivity = next_val
        self.speed_btn.set_label(f"Speed: {next_val:g}×")
        self.status_lbl.set_text(f"Cursor speed → {next_val:g}×")

    def _toggle_typing_mode(self) -> None:
        self.typing_mode = not self.typing_mode
        if self.typing_mode:
            self.mode_btn.set_label("Typing Mode")
            self.status_lbl.set_text("Typing reflects live on TV · Tab: Nav · Esc: Exit")
        else:
            if self._live_text:
                self._live_text = ""
                threading.Thread(target=self.parent_win.tv.commit_text, daemon=True).start()
            self.mode_btn.set_label("Nav Mode")
            self.status_lbl.set_text("Move cursor freely · Left click OK · Right click Back")

    def _on_motion(self, _ctrl: Gtk.EventControllerMotion, x: float, y: float) -> None:
        if self._last_motion_x is None or self._last_motion_y is None:
            self._last_motion_x = x
            self._last_motion_y = y
            return
        dx = x - self._last_motion_x
        dy = y - self._last_motion_y
        self._last_motion_x = x
        self._last_motion_y = y
        if self._left_down:
            self._drag_dist += math.hypot(dx, dy)
            if not self._is_dragging and self._drag_dist >= 5.0:
                self._is_dragging = True
                self.pad.add_css_class("dragging")
                self.status_lbl.set_text("Dragging… release to drop")
                threading.Thread(
                    target=lambda: self.parent_win.tv.mouse_action("LeftPress"),
                    daemon=True,
                ).start()
        self.parent_win._queue_cursor_delta(dx, dy)

    def _on_leave(self, _ctrl: Gtk.EventControllerMotion) -> None:
        self._last_motion_x = None
        self._last_motion_y = None

    def _on_left_pressed(self, _g: Gtk.GestureClick, _n: int, _x: float, _y: float) -> None:
        self.set_focus(None)
        self._left_down = True
        self._is_dragging = False
        self._drag_dist = 0.0

    def _on_left_released(self, _g: Gtk.GestureClick, _n: int, _x: float, _y: float) -> None:
        if self._is_dragging:
            self._end_drag()
        elif self._left_down:
            self._left_down = False
            self.status_lbl.set_text("Click → OK")
            self.parent_win._send_key("KEY_ENTER")

    def _on_left_stopped(self, _g: Gtk.GestureClick) -> None:
        if self._is_dragging:
            self._end_drag()
        self._left_down = False

    def _end_drag(self) -> None:
        self._left_down = False
        self._is_dragging = False
        self.pad.remove_css_class("dragging")
        self.status_lbl.set_text("Dropped")
        threading.Thread(
            target=lambda: self.parent_win.tv.mouse_action("LeftRelease"),
            daemon=True,
        ).start()

    def _on_right_click(self, _g: Gtk.GestureClick, _n: int, _x: float, _y: float) -> None:
        self.set_focus(None)
        self.status_lbl.set_text("Right click → Back")
        self.parent_win._send_key("KEY_RETURN")

    def _on_scroll_end(self, _ctrl: Gtk.EventControllerScroll) -> None:
        self._scroll_accum_x = 0.0
        self._scroll_accum_y = 0.0

    def _on_scroll(self, ctrl: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        unit = ctrl.get_unit()
        now = time.monotonic()
        is_surface = unit == Gdk.ScrollUnit.SURFACE

        # Discrete mouse wheel ticks fire immediately; 2-finger smooth scroll accumulates deltas
        threshold = 18.0 if is_surface else 0.8
        self._scroll_accum_x += dx
        self._scroll_accum_y += dy

        if is_surface and (now - self._last_scroll_ts) < 0.08:
            return True

        key_to_send: str | None = None
        label = ""
        if abs(self._scroll_accum_y) >= abs(self._scroll_accum_x):
            if self._scroll_accum_y >= threshold:
                key_to_send, label = "KEY_DOWN", "Scroll → Down"
                self._scroll_accum_y -= threshold
                self._scroll_accum_x = 0.0
            elif self._scroll_accum_y <= -threshold:
                key_to_send, label = "KEY_UP", "Scroll → Up"
                self._scroll_accum_y += threshold
                self._scroll_accum_x = 0.0
        else:
            if self._scroll_accum_x >= threshold:
                key_to_send, label = "KEY_RIGHT", "Scroll → Right"
                self._scroll_accum_x -= threshold
                self._scroll_accum_y = 0.0
            elif self._scroll_accum_x <= -threshold:
                key_to_send, label = "KEY_LEFT", "Scroll → Left"
                self._scroll_accum_x += threshold
                self._scroll_accum_y = 0.0

        if key_to_send:
            self._last_scroll_ts = now
            self.status_lbl.set_text(label)
            self.parent_win._send_key(key_to_send)
        return True

    def _paste_from_clipboard(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        clipboard = display.get_clipboard()
        clipboard.read_text_async(None, self._on_clipboard_ready)

    def _push_live_text(self, text: str) -> None:
        def worker() -> None:
            ok, err = self.parent_win.tv.send_text_live(text)
            if not ok:
                msg = friendly_error(err, "Couldn't send text to your TV.")
                GLib.idle_add(lambda: (self.status_lbl.set_text(msg), False)[1])

        threading.Thread(target=worker, daemon=True).start()

    def _on_clipboard_ready(self, clipboard: Gdk.Clipboard, result: Any) -> None:
        try:
            text = clipboard.read_text_finish(result)
        except Exception as exc:
            logger.debug("Clipboard read failed: %s", exc)
            self.status_lbl.set_text("Couldn't read clipboard")
            return
        if not text:
            self.status_lbl.set_text("Clipboard is empty")
            return
        preview = text.replace("\n", " ")
        if len(preview) > 28:
            preview = preview[:28] + "…"

        if self.typing_mode:
            self._live_text += text
            self.status_lbl.set_text(f"Live → {self._live_text[-36:]}")
            self._push_live_text(self._live_text)
            return

        self.status_lbl.set_text(f"Pasting → {preview}")

        def worker() -> None:
            ok, err = self.parent_win.tv.send_text(text)
            if ok:
                GLib.idle_add(lambda: (self.status_lbl.set_text(f"Pasted → {preview}"), False)[1])
            else:
                msg = friendly_error(err, "Couldn't paste text to your TV.")
                GLib.idle_add(lambda: (self.status_lbl.set_text(msg), False)[1])

        threading.Thread(target=worker, daemon=True).start()

    def _on_key_pressed(
        self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, state: Gdk.ModifierType
    ) -> bool:
        # Ctrl+Esc or Ctrl+Q exits Trackpad Mode (commit any live text first)
        ctrl_held = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if (keyval == Gdk.KEY_Escape and ctrl_held) or (
            keyval in (Gdk.KEY_q, Gdk.KEY_Q) and ctrl_held
        ):
            if self._live_text:
                self._live_text = ""
                threading.Thread(target=self.parent_win.tv.commit_text, daemon=True).start()
            self.close()
            return True

        # Plain Esc acts as Back (KEY_RETURN) on the TV
        if keyval == Gdk.KEY_Escape:
            self.status_lbl.set_text("Key → Back")
            self.parent_win._send_key("KEY_RETURN")
            return True

        # Ctrl+V / Ctrl+Shift+V pastes laptop clipboard directly to TV
        if keyval in (Gdk.KEY_v, Gdk.KEY_V) and (state & Gdk.ModifierType.CONTROL_MASK):
            self._paste_from_clipboard()
            return True

        if keyval == Gdk.KEY_Tab:
            self._toggle_typing_mode()
            return True

        if self.typing_mode:
            if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                if self._live_text:
                    self._live_text = ""
                    self.status_lbl.set_text("Committed text to TV")
                    threading.Thread(target=self.parent_win.tv.commit_text, daemon=True).start()
                else:
                    self.status_lbl.set_text("Key → OK")
                    self.parent_win._send_key("KEY_ENTER")
                return True
            if keyval == Gdk.KEY_BackSpace:
                if self._live_text:
                    self._live_text = self._live_text[:-1]
                    self.status_lbl.set_text(
                        f"Live → {self._live_text[-36:]}" if self._live_text else "Live → (cleared)"
                    )
                    if self._live_text:
                        self._push_live_text(self._live_text)
                    else:
                        threading.Thread(target=self.parent_win.tv.commit_text, daemon=True).start()
                else:
                    self.status_lbl.set_text("Key → Back")
                    self.parent_win._send_key("KEY_RETURN")
                return True
            uni = Gdk.keyval_to_unicode(keyval)
            if uni >= 32:
                self._live_text += chr(uni)
                self.status_lbl.set_text(f"Live → {self._live_text[-36:]}")
                self._push_live_text(self._live_text)
                return True
            return False

        # Left click returns focus to the trackpad so Enter / Space controls the TV again
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space, Gdk.KEY_KP_Space):
            self.status_lbl.set_text("Key → OK")
            self.parent_win._send_key("KEY_ENTER")
            return True

        # Nav Mode shortcuts (no normal-mode Vol/Mute/Home hotkeys in Trackpad Mode)
        key_map = {
            Gdk.KEY_Up: "KEY_UP",
            Gdk.KEY_Down: "KEY_DOWN",
            Gdk.KEY_Left: "KEY_LEFT",
            Gdk.KEY_Right: "KEY_RIGHT",
            Gdk.KEY_Return: "KEY_ENTER",
            Gdk.KEY_KP_Enter: "KEY_ENTER",
            Gdk.KEY_BackSpace: "KEY_RETURN",
        }
        tv_key = key_map.get(keyval)
        if tv_key:
            self.status_lbl.set_text(f"Key → {tv_key}")
            self.parent_win._send_key(tv_key)
            return True
        return False


class ReblicWindow(Adw.ApplicationWindow):
    """Main Reblic Ubuntu desktop window."""

    def __init__(self, app: Adw.Application, tv: TVManager) -> None:
        super().__init__(
            application=app,
            title="Reblic",
            default_width=460,
            default_height=820,
            resizable=False,
        )
        self.tv = tv
        self._sensitivity = 1.0
        self._vol_timer_id: int | None = None
        self._audio_sync_timer_id: int | None = None
        self._suppress_vol_signal = False
        self._current_volume: int | None = None
        self._muted = False
        self._active_app: str | None = None
        self._trackpad_mode_win: TrackpadModeWindow | None = None
        self._drag_last_x = 0.0
        self._drag_last_y = 0.0
        self._drag_dist = 0.0
        self._cursor_lock = threading.Lock()
        self._pending_dx = 0.0
        self._pending_dy = 0.0
        self._cursor_flushing = False

        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self._build_header())
        toolbar.set_content(self._build_body())
        self.toast_overlay.set_content(toolbar) if hasattr(self.toast_overlay, "set_content") else self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

        # Global keyboard shortcuts (CAPTURE phase so focused buttons don't swallow Enter/arrows)
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        self.update_status_ui()

        # Startup metadata, silent connection check, live UPnP audio sync, and active app check
        threading.Thread(target=self._startup_connect, daemon=True).start()
        threading.Thread(target=self._fetch_audio_state, daemon=True).start()
        self._monitor_id = GLib.timeout_add_seconds(5, self._poll_status)
        self._audio_poll_id = GLib.timeout_add_seconds(3, self._poll_audio_state)
        self._app_poll_id = GLib.timeout_add_seconds(8, self._poll_active_app)

    def _build_header(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        header.set_show_title(False)
        header.set_decoration_layout(":minimize,close")

        # Clickable TV switcher pill
        self.status_btn = Gtk.Button()
        self.status_btn.add_css_class("status-pill")
        self.status_btn.set_tooltip_text("Click to switch or pair Samsung TVs")
        pill_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_dot = Gtk.Box()
        self.status_dot.add_css_class("status-dot")
        self.status_dot.set_valign(Gtk.Align.CENTER)
        self.status_lbl = Gtk.Label(label="Connecting to TV…")
        self.status_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_lbl.set_max_width_chars(28)
        chev = Gtk.Label(label="▾")
        chev.set_opacity(0.65)
        pill_box.append(self.status_dot)
        pill_box.append(self.status_lbl)
        pill_box.append(chev)
        self.status_btn.set_child(pill_box)
        self.status_btn.connect("clicked", lambda _b: self._open_devices_dialog())
        header.pack_start(self.status_btn)

        self.pair_btn = Gtk.Button(label="Pair TV")
        self.pair_btn.add_css_class("pair-pill")
        self.pair_btn.set_visible(False)
        self.pair_btn.connect("clicked", self._on_pair_clicked)

        power_btn = Gtk.Button(label="⏻")
        power_btn.add_css_class("power-btn")
        power_btn.set_tooltip_text("Power Toggle (P)")
        power_btn.connect("clicked", lambda _b: self._run_power())

        home_btn = Gtk.Button(label="⌂")
        home_btn.add_css_class("top-btn")
        home_btn.set_tooltip_text("Home (H)")
        home_btn.connect("clicked", lambda _b: self._send_key("KEY_HOME"))

        header.pack_end(power_btn)
        header.pack_end(home_btn)
        header.pack_end(self.pair_btn)
        return header

    def _build_body(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add_css_class("reblic-root")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(14)
        root.set_margin_end(14)

        root.append(self._build_nav_card())
        root.append(self._build_volume_card())
        root.append(self._build_trackpad_card())
        root.append(self._build_text_card())

        hint = Gtk.Label(
            label="↑↓←→ Navigate  ·  Enter OK  ·  Esc Back  ·  +/− Vol  ·  M Mute  ·  H Home",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        hint.add_css_class("shortcut-hint")
        root.append(hint)

        scroll.set_child(root)
        return scroll

    def _build_nav_card(self) -> Gtk.Box:
        card, header = _make_card("Navigation")
        num_toggle = Gtk.ToggleButton(label="123")
        num_toggle.add_css_class("sync-btn")
        num_toggle.set_tooltip_text("Toggle number pad (or type 0–9 on keyboard)")
        header.append(num_toggle)

        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        wrap.set_halign(Gtk.Align.FILL)

        dpad_ring = Gtk.Grid(row_spacing=4, column_spacing=4)
        dpad_ring.add_css_class("dpad-ring")
        dpad_ring.set_halign(Gtk.Align.CENTER)

        def dir_btn(symbol: str, key: str, tip: str) -> Gtk.Button:
            b = Gtk.Button(label=symbol)
            b.add_css_class("dpad-dir")
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda _w: self._send_key(key))
            return b

        ok_btn = Gtk.Button(label="OK")
        ok_btn.add_css_class("dpad-ok")
        ok_btn.set_tooltip_text("OK / Enter")
        ok_btn.connect("clicked", lambda _w: self._send_key("KEY_ENTER"))

        dpad_ring.attach(dir_btn("▲", "KEY_UP", "Up"), 1, 0, 1, 1)
        dpad_ring.attach(dir_btn("◀", "KEY_LEFT", "Left"), 0, 1, 1, 1)
        dpad_ring.attach(ok_btn, 1, 1, 1, 1)
        dpad_ring.attach(dir_btn("▶", "KEY_RIGHT", "Right"), 2, 1, 1, 1)
        dpad_ring.attach(dir_btn("▼", "KEY_DOWN", "Down"), 1, 2, 1, 1)
        wrap.append(dpad_ring)

        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        for label, key, tip in (
            ("↩  Back", "KEY_RETURN", "Back (Esc / Backspace)"),
            ("⚙  Settings", "KEY_MENU", "Menu / Settings"),
            ("▭  Source", "KEY_SOURCE", "Input Source"),
        ):
            b = Gtk.Button(label=label)
            b.add_css_class("pill-btn")
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda _w, k=key: self._send_key(k))
            nav_row.append(b)
        wrap.append(nav_row)

        # Collapsible Numpad (1-9, 0, Ch-/Ch+)
        num_revealer = Gtk.Revealer()
        num_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        num_revealer.set_reveal_child(False)
        num_grid = Gtk.Grid(row_spacing=8, column_spacing=8, column_homogeneous=True)
        num_grid.set_margin_top(4)
        keys = [
            ("1", "KEY_1"), ("2", "KEY_2"), ("3", "KEY_3"),
            ("4", "KEY_4"), ("5", "KEY_5"), ("6", "KEY_6"),
            ("7", "KEY_7"), ("8", "KEY_8"), ("9", "KEY_9"),
            ("Ch −", "KEY_CHDOWN"), ("0", "KEY_0"), ("Ch +", "KEY_CHUP"),
        ]
        for idx, (label, tv_key) in enumerate(keys):
            nb = Gtk.Button(label=label)
            nb.add_css_class("numpad-btn")
            nb.connect("clicked", lambda _w, k=tv_key: self._send_key(k))
            num_grid.attach(nb, idx % 3, idx // 3, 1, 1)
        num_revealer.set_child(num_grid)
        num_toggle.connect("toggled", lambda btn: num_revealer.set_reveal_child(btn.get_active()))
        wrap.append(num_revealer)

        card.append(wrap)
        return card

    def _build_volume_card(self) -> Gtk.Box:
        card, header = _make_card("Volume & Playback")
        self.vol_lbl = Gtk.Label(label="20")
        self.vol_lbl.add_css_class("vol-badge")
        header.append(self.vol_lbl)

        self.vol_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.vol_scale.set_draw_value(False)
        self.vol_scale.set_value(20)
        self.vol_scale.set_hexpand(True)
        self.vol_scale.connect("value-changed", self._on_volume_changed)
        card.append(self.vol_scale)

        vol_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        vol_down_btn = Gtk.Button(label="Vol −")
        vol_down_btn.add_css_class("pill-btn")
        vol_down_btn.set_tooltip_text("Volume Down (-)")
        vol_down_btn.connect("clicked", lambda _w: self._send_key("KEY_VOLDOWN"))
        vol_row.append(vol_down_btn)

        self.mute_btn = Gtk.Button()
        self.mute_btn.add_css_class("pill-btn")
        self.mute_btn.set_tooltip_text("Mute (M)")
        mute_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mute_box.set_halign(Gtk.Align.CENTER)
        self.mute_icon = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic")
        self.mute_lbl = Gtk.Label(label="Mute")
        mute_box.append(self.mute_icon)
        mute_box.append(self.mute_lbl)
        self.mute_btn.set_child(mute_box)
        self.mute_btn.connect("clicked", lambda _w: self._send_key("KEY_MUTE"))
        vol_row.append(self.mute_btn)

        vol_up_btn = Gtk.Button(label="Vol +")
        vol_up_btn.add_css_class("pill-btn")
        vol_up_btn.set_tooltip_text("Volume Up (+)")
        vol_up_btn.connect("clicked", lambda _w: self._send_key("KEY_VOLUP"))
        vol_row.append(vol_up_btn)
        card.append(vol_row)

        pb_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        for icon_name, key, tip in (
            ("media-seek-backward-symbolic", "KEY_REWIND", "Rewind"),
            ("media-playback-start-symbolic", "KEY_PLAY", "Play"),
            ("media-playback-pause-symbolic", "KEY_PAUSE", "Pause"),
            ("media-seek-forward-symbolic", "KEY_FF", "Fast Forward"),
        ):
            b = Gtk.Button(icon_name=icon_name)
            b.add_css_class("pill-btn")
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda _w, k=key: self._send_key(k))
            pb_row.append(b)
        card.append(pb_row)
        return card

    def _build_trackpad_card(self) -> Gtk.Box:
        card, header = _make_card("Trackpad")
        sens_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._sens_btns: list[Gtk.Button] = []
        for label, val in (("1×", 1.0), ("3×", 3.0), ("5×", 5.0)):
            sb = Gtk.Button(label=label)
            sb.add_css_class("seg-btn")
            if val == self._sensitivity:
                sb.add_css_class("active")
            sb.connect("clicked", lambda _w, v=val, btn=sb: self._set_sensitivity(v, btn))
            sens_box.append(sb)
            self._sens_btns.append(sb)
        header.append(sens_box)

        focus_btn = Gtk.Button(label="Trackpad Mode")
        focus_btn.add_css_class("sync-btn")
        focus_btn.set_tooltip_text("Capture trackpad & keyboard control (T) — Esc to exit")
        focus_btn.connect("clicked", lambda _b: self._open_trackpad_mode())
        header.append(focus_btn)

        self.trackpad = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.trackpad.add_css_class("trackpad-box")
        self.trackpad.set_halign(Gtk.Align.FILL)
        self.trackpad.set_valign(Gtk.Align.CENTER)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.set_halign(Gtk.Align.CENTER)
        inner.set_valign(Gtk.Align.CENTER)
        inner.set_vexpand(True)
        t1 = Gtk.Label(label="Drag to move cursor")
        t1.add_css_class("muted")
        t2 = Gtk.Label(label="Click: OK  ·  Right click: Back  ·  Scroll: 2-finger / Wheel")
        t2.add_css_class("shortcut-hint")
        inner.append(t1)
        inner.append(t2)
        self.trackpad.append(inner)

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.trackpad.add_controller(drag)

        # Right click -> Back on compact trackpad
        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect("pressed", lambda _g, _n, _x, _y: self._send_key("KEY_RETURN"))
        self.trackpad.add_controller(rc)

        # Smooth 2-finger touchpad + mouse wheel scroll on compact trackpad
        self._mini_scroll_x = 0.0
        self._mini_scroll_y = 0.0
        self._mini_scroll_ts = 0.0
        mini_scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        mini_scroll.connect("scroll", self._on_mini_scroll)
        mini_scroll.connect("scroll-end", self._on_mini_scroll_end)
        self.trackpad.add_controller(mini_scroll)

        card.append(self.trackpad)

        # Quick compact trackpad actions: OK, Back, Paste clipboard
        tp_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True)
        for label, cb, tip in (
            ("Click / OK", lambda _b: self._send_key("KEY_ENTER"), "Left click / OK"),
            ("Back", lambda _b: self._send_key("KEY_RETURN"), "Right click / Back"),
            ("Paste", lambda _b: self._paste_clipboard_to_tv(), "Paste laptop clipboard to TV"),
        ):
            ab = Gtk.Button(label=label)
            ab.add_css_class("pill-btn")
            ab.set_tooltip_text(tip)
            ab.connect("clicked", cb)
            tp_actions.append(ab)
        card.append(tp_actions)
        return card

    def _on_mini_scroll_end(self, _ctrl: Gtk.EventControllerScroll) -> None:
        self._mini_scroll_x = 0.0
        self._mini_scroll_y = 0.0

    def _on_mini_scroll(self, ctrl: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        unit = ctrl.get_unit()
        now = time.monotonic()
        is_surface = unit == Gdk.ScrollUnit.SURFACE
        threshold = 18.0 if is_surface else 0.8
        self._mini_scroll_x += dx
        self._mini_scroll_y += dy
        if is_surface and (now - self._mini_scroll_ts) < 0.08:
            return True
        key_to_send: str | None = None
        if abs(self._mini_scroll_y) >= abs(self._mini_scroll_x):
            if self._mini_scroll_y >= threshold:
                key_to_send = "KEY_DOWN"
                self._mini_scroll_y -= threshold
                self._mini_scroll_x = 0.0
            elif self._mini_scroll_y <= -threshold:
                key_to_send = "KEY_UP"
                self._mini_scroll_y += threshold
                self._mini_scroll_x = 0.0
        else:
            if self._mini_scroll_x >= threshold:
                key_to_send = "KEY_RIGHT"
                self._mini_scroll_x -= threshold
                self._mini_scroll_y = 0.0
            elif self._mini_scroll_x <= -threshold:
                key_to_send = "KEY_LEFT"
                self._mini_scroll_x += threshold
                self._mini_scroll_y = 0.0
        if key_to_send:
            self._mini_scroll_ts = now
            self._send_key(key_to_send)
        return True

    def _paste_clipboard_to_tv(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        display.get_clipboard().read_text_async(None, self._on_mini_clipboard_ready)

    def _on_mini_clipboard_ready(self, clipboard: Gdk.Clipboard, result: Any) -> None:
        try:
            text = clipboard.read_text_finish(result)
        except Exception:
            self.show_toast("Couldn't read clipboard")
            return
        if not text:
            self.show_toast("Clipboard is empty")
            return

        def worker() -> None:
            ok, err = self.tv.send_text(text)
            GLib.idle_add(self._after_cmd, ok, err, "Pasted text to TV")

        threading.Thread(target=worker, daemon=True).start()

    def _build_text_card(self) -> Gtk.Box:
        card, _header = _make_card("Text Input")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.text_entry = Gtk.Entry()
        self.text_entry.set_placeholder_text("Type text for TV search…")
        self.text_entry.set_hexpand(True)
        self.text_entry.add_css_class("text-entry")
        self.text_entry.connect("activate", self._on_send_text)
        send_btn = Gtk.Button(label="Send")
        send_btn.add_css_class("send-btn")
        send_btn.connect("clicked", self._on_send_text)
        row.append(self.text_entry)
        row.append(send_btn)
        card.append(row)
        return card

    def show_toast(self, message: str) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(2)
        self.toast_overlay.add_toast(toast)

    def update_status_ui(self) -> None:
        label = self.tv.name or self.tv.host
        paired = self.tv.has_token()
        self.status_dot.remove_css_class("connected")
        self.status_dot.remove_css_class("offline")
        self.status_btn.set_tooltip_text(f"{label} ({self.tv.host}) — click to switch TV")
        if not paired:
            self.status_dot.add_css_class("offline")
            self.status_lbl.set_text(f"Not Paired · {label}")
            self.pair_btn.set_visible(True)
        elif self.tv.connected:
            self.status_dot.add_css_class("connected")
            if self._active_app:
                self.status_lbl.set_text(f"{label} · {self._active_app}")
                self.status_btn.set_tooltip_text(
                    f"{label} is on {self._active_app} ({self.tv.host}) — click to switch TV"
                )
            else:
                self.status_lbl.set_text(f"{label}")
            self.pair_btn.set_visible(False)
        elif self.tv.manual_disconnect:
            self.status_lbl.set_text(f"Disconnected · {label}")
            self.pair_btn.set_visible(False)
        else:
            # Paired TV with ports closed is in standby / powered off
            self.status_lbl.set_text(f"Power Off · {label}")
            self.status_btn.set_tooltip_text(
                f"{label} is powered off (standby) — press Power to turn on"
            )
            self.pair_btn.set_visible(False)

    def _poll_active_app(self) -> bool:
        if not self.tv.connected:
            if self._active_app is not None:
                self._active_app = None
                self.update_status_ui()
            return True

        def worker() -> None:
            app_name = self.tv.get_active_app()
            GLib.idle_add(self._apply_active_app, app_name)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _apply_active_app(self, app_name: str | None) -> bool:
        if app_name != self._active_app:
            self._active_app = app_name
            self.update_status_ui()
        return False

    def _startup_connect(self) -> None:
        if not self.tv.name or not self.tv.tv_id:
            self.tv.refresh_metadata(timeout=1.0)
        self.tv.check_connection(blocking=True)
        GLib.idle_add(self._finish_poll)

    def _poll_status(self) -> bool:
        def worker() -> None:
            if not self.tv.name or not self.tv.tv_id:
                self.tv.refresh_metadata(timeout=1.0)
            self.tv.check_connection(blocking=False)
            GLib.idle_add(self._finish_poll)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _finish_poll(self) -> bool:
        self.update_status_ui()
        return False

    def _open_devices_dialog(self) -> None:
        dlg = DevicesDialog(self)
        dlg.present()

    def _on_pair_clicked(self, _btn: Gtk.Button) -> None:
        self.pair_btn.set_sensitive(False)
        self.show_toast(f'Press "Allow" for "{CLIENT_NAME}" on your TV (30s)')

        def worker() -> None:
            ok, err = self.tv.pair()
            GLib.idle_add(self._on_quick_pair_done, ok, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_quick_pair_done(self, ok: bool, err: str | None) -> bool:
        self.pair_btn.set_sensitive(True)
        self.update_status_ui()
        self.show_toast(
            f"Connected to {self.tv.name or self.tv.host}!"
            if ok
            else friendly_error(err, "Pairing failed — try again.")
        )
        return False

    def _set_volume_ui(self, volume: int) -> None:
        clamped = max(0, min(100, int(volume)))
        self._current_volume = clamped
        if self._muted:
            return
        self._suppress_vol_signal = True
        try:
            self.vol_scale.set_value(clamped)
            self.vol_lbl.set_text(str(clamped))
        finally:
            self._suppress_vol_signal = False

    def _set_mute_ui(self, muted: bool) -> None:
        self._muted = bool(muted)
        self._suppress_vol_signal = True
        try:
            if self._muted:
                self.mute_btn.add_css_class("muted-active")
                self.mute_icon.set_from_icon_name("audio-volume-muted-symbolic")
                self.mute_lbl.set_text("Muted")
                self.vol_scale.add_css_class("muted")
                self.vol_scale.set_value(0)
                self.vol_lbl.add_css_class("muted")
                self.vol_lbl.set_text("Muted")
            else:
                self.mute_btn.remove_css_class("muted-active")
                self.mute_icon.set_from_icon_name("audio-volume-high-symbolic")
                self.mute_lbl.set_text("Mute")
                self.vol_scale.remove_css_class("muted")
                self.vol_lbl.remove_css_class("muted")
                if self._current_volume is not None:
                    self.vol_scale.set_value(self._current_volume)
                    self.vol_lbl.set_text(str(self._current_volume))
        finally:
            self._suppress_vol_signal = False

    def _poll_audio_state(self) -> bool:
        if self._vol_timer_id is None and self._audio_sync_timer_id is None:
            threading.Thread(target=self._fetch_audio_state, daemon=True).start()
        return True

    def _fetch_audio_state(self) -> None:
        volume, muted, source = self.tv.get_audio_state()
        if volume is None and muted is None:
            return
        GLib.idle_add(self._apply_audio_state, volume, muted, source)

    def _apply_audio_state(
        self, volume: int | None, muted: bool | None, source: str
    ) -> bool:
        if self._vol_timer_id is not None:
            return False
        if source == "upnp" or self._current_volume is None:
            if volume is not None and volume != self._current_volume:
                self._set_volume_ui(volume)
            if muted is not None and muted != self._muted:
                self._set_mute_ui(muted)
        return False

    def _schedule_audio_sync(self, delay_ms: int = 350) -> None:
        if self._audio_sync_timer_id is not None:
            GLib.source_remove(self._audio_sync_timer_id)
        self._audio_sync_timer_id = GLib.timeout_add(delay_ms, self._run_audio_sync)

    def _run_audio_sync(self) -> bool:
        self._audio_sync_timer_id = None
        threading.Thread(target=self._fetch_audio_state, daemon=True).start()
        return False

    def _send_key(self, key: str) -> None:
        def worker() -> None:
            ok, err = self.tv.send_key(key, 1)
            GLib.idle_add(self._after_key, key, ok, err)

        threading.Thread(target=worker, daemon=True).start()

    def _after_key(self, key: str, ok: bool, err: str | None) -> bool:
        self.update_status_ui()
        if not ok:
            self.show_toast(friendly_error(err))
            return False
        if key in ("KEY_VOLUP", "KEY_VOLDOWN"):
            base = self._current_volume if self._current_volume is not None else int(round(self.vol_scale.get_value()))
            self._set_volume_ui(base + (1 if key == "KEY_VOLUP" else -1))
            self._schedule_audio_sync(350)
        elif key == "KEY_MUTE":
            self._set_mute_ui(not self._muted)
            self._schedule_audio_sync(350)
        return False

    def _run_power(self) -> None:
        def worker() -> None:
            ok, err = self.tv.power_toggle()
            GLib.idle_add(self._after_cmd, ok, err, "Power signal sent")

        threading.Thread(target=worker, daemon=True).start()

    def _on_send_text(self, _widget: Gtk.Widget) -> None:
        text = self.text_entry.get_text()
        if not text:
            return

        def worker() -> None:
            ok, err = self.tv.send_text(text)
            GLib.idle_add(self._after_text, ok, err)

        threading.Thread(target=worker, daemon=True).start()

    def _after_text(self, ok: bool, err: str | None) -> bool:
        self.update_status_ui()
        if ok:
            self.text_entry.set_text("")
            self.show_toast("Text sent")
        else:
            self.show_toast(friendly_error(err, "Couldn't send text to your TV."))
        return False

    def _on_volume_changed(self, scale: Gtk.Scale) -> None:
        if self._suppress_vol_signal:
            return
        val = int(round(scale.get_value()))
        self._current_volume = val
        if self._muted and val > 0:
            self._set_mute_ui(False)
        self.vol_lbl.set_text(str(val))
        if self._vol_timer_id is not None:
            GLib.source_remove(self._vol_timer_id)
        self._vol_timer_id = GLib.timeout_add(150, self._commit_volume, val)

    def _commit_volume(self, val: int) -> bool:
        self._vol_timer_id = None

        def worker() -> None:
            ok, err = self.tv.set_volume(val)
            GLib.idle_add(self._after_cmd, ok, err, f"Volume {val}")
            if ok:
                GLib.idle_add(self._schedule_audio_sync, 350)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _set_sensitivity(self, val: float, active_btn: Gtk.Button) -> None:
        self._sensitivity = val
        for b in self._sens_btns:
            b.remove_css_class("active")
        active_btn.add_css_class("active")

    def _on_drag_begin(self, _g: Gtk.GestureDrag, _x: float, _y: float) -> None:
        self._drag_last_x = 0.0
        self._drag_last_y = 0.0
        self._drag_dist = 0.0
        self.trackpad.add_css_class("dragging")

    def _open_trackpad_mode(self) -> None:
        if self._trackpad_mode_win is not None:
            self._trackpad_mode_win.present()
            return
        dlg = TrackpadModeWindow(self)
        self._trackpad_mode_win = dlg
        dlg.connect("close-request", self._on_trackpad_mode_closed)
        dlg.present()

    def _on_trackpad_mode_closed(self, _win: Gtk.Window) -> bool:
        self._trackpad_mode_win = None
        return False

    def _queue_cursor_delta(self, raw_dx: float, raw_dy: float) -> None:
        with self._cursor_lock:
            self._pending_dx += raw_dx * self._sensitivity
            self._pending_dy += raw_dy * self._sensitivity
            if not self._cursor_flushing:
                self._cursor_flushing = True
                threading.Thread(target=self._flush_cursor_loop, daemon=True).start()

    def _on_drag_update(self, _g: Gtk.GestureDrag, off_x: float, off_y: float) -> None:
        raw_dx = off_x - self._drag_last_x
        raw_dy = off_y - self._drag_last_y
        self._drag_last_x = off_x
        self._drag_last_y = off_y
        self._drag_dist += math.hypot(raw_dx, raw_dy)
        self._queue_cursor_delta(raw_dx, raw_dy)

    def _flush_cursor_loop(self) -> None:
        while True:
            with self._cursor_lock:
                dx = int(round(self._pending_dx))
                dy = int(round(self._pending_dy))
                self._pending_dx -= dx
                self._pending_dy -= dy
                if dx == 0 and dy == 0:
                    self._cursor_flushing = False
                    return
            ok, err = self.tv.move_cursor(dx, dy)
            logger.info("ACTION cursor dx=%d dy=%d ok=%s err=%s", dx, dy, ok, err)
            if not ok:
                with self._cursor_lock:
                    self._pending_dx = 0.0
                    self._pending_dy = 0.0
                    self._cursor_flushing = False
                GLib.idle_add(self._after_cmd, False, err)
                return

    def _on_drag_end(self, _g: Gtk.GestureDrag, _off_x: float, _off_y: float) -> None:
        self.trackpad.remove_css_class("dragging")
        if self._drag_dist < 5.0:
            self._send_key("KEY_ENTER")

    def _after_cmd(self, ok: bool, err: str | None, success_msg: str | None = None) -> bool:
        self.update_status_ui()
        if not ok:
            self.show_toast(friendly_error(err))
        elif success_msg:
            self.show_toast(success_msg)
        return False

    def _on_key_pressed(
        self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType
    ) -> bool:
        if self._trackpad_mode_win is not None:
            return False
        focus = self.get_focus()
        if isinstance(focus, (Gtk.Entry, Gtk.Text, Gtk.Editable)):
            if keyval == Gdk.KEY_Escape:
                self.set_focus(None)
                return True
            return False

        if keyval in (Gdk.KEY_t, Gdk.KEY_T):
            self._open_trackpad_mode()
            return True

        if keyval in (Gdk.KEY_p, Gdk.KEY_P):
            self._run_power()
            return True

        key_map = {
            Gdk.KEY_Up: "KEY_UP",
            Gdk.KEY_Down: "KEY_DOWN",
            Gdk.KEY_Left: "KEY_LEFT",
            Gdk.KEY_Right: "KEY_RIGHT",
            Gdk.KEY_Return: "KEY_ENTER",
            Gdk.KEY_KP_Enter: "KEY_ENTER",
            Gdk.KEY_space: "KEY_ENTER",
            Gdk.KEY_KP_Space: "KEY_ENTER",
            Gdk.KEY_Escape: "KEY_RETURN",
            Gdk.KEY_BackSpace: "KEY_RETURN",
            Gdk.KEY_plus: "KEY_VOLUP",
            Gdk.KEY_equal: "KEY_VOLUP",
            Gdk.KEY_KP_Add: "KEY_VOLUP",
            Gdk.KEY_minus: "KEY_VOLDOWN",
            Gdk.KEY_underscore: "KEY_VOLDOWN",
            Gdk.KEY_KP_Subtract: "KEY_VOLDOWN",
            Gdk.KEY_m: "KEY_MUTE",
            Gdk.KEY_M: "KEY_MUTE",
            Gdk.KEY_h: "KEY_HOME",
            Gdk.KEY_H: "KEY_HOME",
            Gdk.KEY_0: "KEY_0", Gdk.KEY_KP_0: "KEY_0",
            Gdk.KEY_1: "KEY_1", Gdk.KEY_KP_1: "KEY_1",
            Gdk.KEY_2: "KEY_2", Gdk.KEY_KP_2: "KEY_2",
            Gdk.KEY_3: "KEY_3", Gdk.KEY_KP_3: "KEY_3",
            Gdk.KEY_4: "KEY_4", Gdk.KEY_KP_4: "KEY_4",
            Gdk.KEY_5: "KEY_5", Gdk.KEY_KP_5: "KEY_5",
            Gdk.KEY_6: "KEY_6", Gdk.KEY_KP_6: "KEY_6",
            Gdk.KEY_7: "KEY_7", Gdk.KEY_KP_7: "KEY_7",
            Gdk.KEY_8: "KEY_8", Gdk.KEY_KP_8: "KEY_8",
            Gdk.KEY_9: "KEY_9", Gdk.KEY_KP_9: "KEY_9",
        }
        tv_key = key_map.get(keyval)
        if not tv_key:
            return False
        self._send_key(tv_key)
        return True


class ReblicApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="dev.cunol.Reblic")
        self.tv = TVManager()
        self.win: ReblicWindow | None = None

    def do_activate(self) -> None:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        _load_css()
        if self.win is None:
            logger.info(
                "APP start tv=%s:%s name=%r paired=%s log=%s",
                self.tv.host,
                self.tv.port,
                self.tv.name,
                self.tv.has_token(),
                LOG_FILE,
            )
            self.win = ReblicWindow(self, self.tv)
        self.win.present()

    def do_shutdown(self) -> None:
        self.tv.close()
        logger.info("APP stop")
        Adw.Application.do_shutdown(self)


def main() -> int:
    app = ReblicApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
