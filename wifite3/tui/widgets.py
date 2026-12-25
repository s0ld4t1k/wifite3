#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Reusable presentation helpers for the Wifite3 TUI."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rich.text import Text
from textual.message import Message
from textual.reactive import reactive
from textual.widgets import DataTable, Static

from ..model.target import WPSState

# Phosphor-green console palette (Omarchy × cool-retro-term). Colour is
# signal: amber for live/selected, green for a good outcome, red for a
# broken or weak one; the chrome glows a dim CRT green.
TEXT = "#7fe3a6"
BRIGHT = "#c8ffe0"
MUTED = "#4f9e6f"
FAINT = "#357a4e"
DIM = "#2f6b45"
ACCENT = "#e0a64b"
GREEN = "#7dfcad"
RED = "#e0705c"
AMBER = "#d9b164"
STEEL = "#4f9e6f"

ENC_STYLES = {
    "WPA3": f"bold {GREEN}",
    "WPA2": BRIGHT,
    "WPA": f"bold {AMBER}",
    "WEP": f"bold {RED}",
    "OWE": STEEL,
    "OPEN": RED,
    "WPA2/WPA3": f"bold {GREEN}",
}

AUTH_STYLES = {
    "SAE": GREEN,
    "PSK": MUTED,
    "MGT": STEEL,
    "OWE": STEEL,
}


class OptionToggle(Static, can_focus=True):
    """A one-line checkbox with a readable mark instead of Textual's ``X``."""

    BINDINGS = [("enter,space", "toggle", "toggle")]
    value = reactive(False)

    class Changed(Message):
        def __init__(self, toggle: "OptionToggle", value: bool) -> None:
            self.toggle = toggle
            self.value = value
            super().__init__()

        @property
        def control(self) -> "OptionToggle":
            return self.toggle

    def __init__(self, label: str, value: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._label = label
        self.value = value

    def render(self) -> Text:
        text = Text()
        text.append("[", style=FAINT)
        text.append("✓" if self.value else " ", style=ACCENT if self.value else FAINT)
        text.append("] ", style=FAINT)
        text.append(self._label, style=TEXT if self.value else MUTED)
        return text

    def action_toggle(self) -> None:
        self.value = not self.value
        self.post_message(self.Changed(self, self.value))

    def on_click(self) -> None:
        self.focus()
        self.action_toggle()


COLUMNS: list[tuple[str, str, int | None]] = [
    ("sel", "", 2),
    ("ssid", "NETWORK", 26),
    ("bssid", "BSSID", 17),
    ("ch", "CH", 3),
    ("band", "BAND", 4),
    ("enc", "SECURITY", 8),
    ("auth", "AUTH", 6),
    ("pwr", "dBm", 5),
    ("wps", "WPS", 4),
    ("cli", "CLI", 4),
]


def power_dbm(target: Any) -> str:
    power = getattr(target, "power", 0) or 0
    if power <= 0:
        return "--"
    return f"-{max(0, 100 - int(power))}"


def power_style(target: Any) -> str:
    power = getattr(target, "power", 0) or 0
    if power <= 0:
        return FAINT
    if power < 25:
        return RED
    if power < 45:
        return AMBER
    if power < 70:
        return MUTED
    return TEXT


def signal_bar(target: Any) -> Text:
    power = getattr(target, "power", 0) or 0
    bar = Text()
    levels = [
        (75, "▂▄▆█", GREEN),
        (50, "▂▄▆", TEXT),
        (25, "▂▄", AMBER),
        (1, "▂", RED),
    ]
    for threshold, glyphs, style in levels:
        if power >= threshold:
            bar.append(glyphs, style)
            return bar
    bar.append("····", DIM)
    return bar


def wps_state(target: Any) -> WPSState:
    state = getattr(target, "wps", WPSState.NONE)
    try:
        return WPSState(state)
    except Exception:
        return WPSState.NONE


def wps_label(target: Any) -> str:
    return {
        WPSState.UNLOCKED: f"[{GREEN}]open[/]",
        WPSState.LOCKED: f"[{AMBER}]locked[/]",
        WPSState.UNKNOWN: f"[{MUTED}]?[/]",
        WPSState.NONE: f"[{FAINT}]—[/]",
    }.get(wps_state(target), f"[{FAINT}]—[/]")


def wps_plain(target: Any) -> tuple[str, str]:
    return {
        WPSState.UNLOCKED: ("open", GREEN),
        WPSState.LOCKED: ("locked", AMBER),
        WPSState.UNKNOWN: ("unknown", MUTED),
        WPSState.NONE: ("none", FAINT),
    }.get(wps_state(target), ("none", FAINT))


def band_label(target: Any) -> str:
    frequency = getattr(target, "frequency", None)
    if frequency:
        if 2400 <= frequency < 2500:
            return "2.4"
        if 5150 <= frequency < 5925:
            return "5"
        if 5925 <= frequency <= 7125:
            return "6"
    channel = getattr(target, "channel", -1)
    if 1 <= channel <= 14:
        return "2.4"
    if 32 <= channel <= 177:
        return "5"
    if channel > 177:
        return "6"
    return "?"


def ssid_text(target: Any) -> Text:
    essid = getattr(target, "essid", None)
    known = getattr(target, "essid_known", False)
    if known and essid:
        text = Text(essid[:26], style=f"bold {BRIGHT}")
    else:
        text = Text(f"({getattr(target, 'bssid', 'hidden')})", style=f"italic {FAINT}")
    if getattr(target, "decloaked", False):
        text.append(" *", style=ACCENT)
    return text


def encryption_text(target: Any) -> Text:
    enc = getattr(target, "primary_encryption", None) or getattr(target, "encryption", "") or "?"
    style = ENC_STYLES.get(enc, MUTED)
    if getattr(target, "wpa3_info", None) is not None and enc in {"WPA2", "WPA"}:
        style = GREEN
    return Text(enc, style=style)


def auth_text(target: Any) -> Text:
    auth = getattr(target, "primary_authentication", None) or getattr(target, "authentication", "") or "—"
    return Text(auth, style=AUTH_STYLES.get(auth, FAINT))


def vendor_for(bssid: str) -> str:
    try:
        from ..config import Configuration

        Configuration.load_manufacturers()
        oui = bssid.replace(":", "").upper()[:6]
        return (Configuration.manufacturers or {}).get(oui, "") or "unknown"
    except Exception:
        return "unknown"


def _client_names(target: Any, limit: int = 6) -> str:
    clients = getattr(target, "clients", []) or []
    names = ", ".join(getattr(client, "station", "?") for client in clients[:limit])
    if len(clients) > limit:
        names += f" +{len(clients) - limit}"
    return names


def target_details(target: Any, selected: bool) -> Text:
    """Rich text for the inspector pane."""
    known = getattr(target, "essid_known", False)
    essid = target.essid if known else ""
    vendor = vendor_for(target.bssid)
    enc = getattr(target, "primary_encryption", target.encryption)
    auth = getattr(target, "primary_authentication", target.authentication)
    clients = getattr(target, "clients", []) or []

    lines = Text()
    lines.append(essid or "(hidden network)", style=f"bold {BRIGHT}")
    if getattr(target, "decloaked", False):
        lines.append("  decloaked", style=ACCENT)
    if selected:
        lines.append("      SELECTED FOR ATTACK", style=f"bold {ACCENT}")
    lines.append("\n")

    lines.append(target.bssid, style=MUTED)
    lines.append(f"   {vendor}", style=FAINT)
    lines.append("\n")

    lines.append(f"ch {target.channel}", style=TEXT)
    lines.append(f"  ·  {band_label(target)} GHz", style=TEXT)
    lines.append(f"  ·  {power_dbm(target)} dBm  ", style=TEXT)
    lines.append_text(signal_bar(target))
    lines.append(f"  ·  {getattr(target, 'beacons', 0)} beacons", style=FAINT)
    lines.append("\n")

    wps_text, wps_style = wps_plain(target)
    lines.append("WPS ", style=FAINT)
    lines.append(wps_text, style=wps_style)
    lines.append("  ·  ", style=FAINT)
    lines.append(str(len(clients)), style=TEXT if clients else FAINT)
    lines.append(" clients", style=FAINT)
    if getattr(target, "wpa3_info", None) is not None:
        pmf = getattr(target.wpa3_info, "pmf_status", "?")
        transition = " transition" if getattr(target.wpa3_info, "is_transition", False) else ""
        lines.append(f"  ·  PMF {pmf}{transition}", style=GREEN)
    if getattr(target, "honeypot_score", 0):
        lines.append("  ·  honeypot risk", style=AMBER)
    lines.append("\n")

    if clients:
        lines.append(_client_names(target), style=MUTED)
    return lines


def target_side(target: Any, selected: bool) -> Text:
    """Compact fact sheet shown to the right of the inspector."""
    enc = getattr(target, "primary_encryption", target.encryption) or "?"
    auth = getattr(target, "primary_authentication", target.authentication) or "—"
    wps_text, wps_style = wps_plain(target)
    clients = getattr(target, "clients", []) or []
    rows: list[tuple[str, Text]] = [
        ("SECURITY", Text(f"{enc} / {auth}", style=ENC_STYLES.get(enc, TEXT))),
        ("WPS", Text(wps_text, style=wps_style)),
        ("CLIENTS", Text(str(len(clients)), style=TEXT if clients else FAINT)),
    ]
    if getattr(target, "wpa3_info", None) is not None:
        pmf = getattr(target.wpa3_info, "pmf_status", "?")
        rows.append(("PMF", Text(str(pmf), style=GREEN)))
    if getattr(target, "honeypot_score", 0):
        rows.append(
            ("HONEYPOT", Text(f"score {target.honeypot_score}", style=AMBER)),
        )
    else:
        rows.append(("HONEYPOT", Text("no signals", style=FAINT)))

    side = Text()
    width = max(len(label) for label, _ in rows)
    for index, (label, value) in enumerate(rows):
        side.append(label.ljust(width), style=FAINT)
        side.append("  ", style=FAINT)
        side.append_text(value)
        if index < len(rows) - 1:
            side.append("\n")
    side.append("\n")
    if selected:
        side.append("queued for attack", style=ACCENT)
    else:
        side.append("space to select", style=DIM)
    return side


def sort_targets(
    targets: list[Any], column: str, reverse: bool = False, query: str = ""
) -> list[Any]:
    query = query.strip().lower()
    if query:
        targets = [
            target
            for target in targets
            if query in (getattr(target, "essid", "") or "").lower()
            or query in getattr(target, "bssid", "").lower()
            or query in vendor_for(getattr(target, "bssid", "")).lower()
        ]

    def key(target: Any):
        if column == "ssid":
            return (getattr(target, "essid", "") or "~").lower()
        if column == "bssid":
            return getattr(target, "bssid", "")
        if column == "ch":
            return getattr(target, "channel", 0)
        if column == "band":
            return band_label(target)
        if column == "enc":
            return getattr(target, "primary_encryption", "")
        if column == "auth":
            return getattr(target, "primary_authentication", "")
        if column == "pwr":
            return getattr(target, "power", 0)
        if column == "wps":
            return 1 if wps_state(target) == WPSState.UNLOCKED else 0
        if column == "cli":
            return len(getattr(target, "clients", []) or [])
        return getattr(target, "power", 0)

    return sorted(targets, key=key, reverse=reverse)


def short_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def timestamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def add_target_row(table: DataTable, target: Any, selected: bool) -> None:
    marker = Text("●", style=ACCENT) if selected else Text("○", style=DIM)
    channel = getattr(target, "channel", 0)
    clients = getattr(target, "clients", []) or []
    table.add_row(
        marker,
        ssid_text(target),
        Text(target.bssid, style=MUTED),
        Text(str(channel), style=TEXT if channel < 15 else MUTED),
        Text(band_label(target), style=ACCENT if band_label(target) == "6" else FAINT),
        encryption_text(target),
        auth_text(target),
        Text(power_dbm(target), style=power_style(target)),
        Text.from_markup(wps_label(target)),
        Text(str(len(clients)), style=TEXT if clients else FAINT),
        key=target.bssid,
    )
