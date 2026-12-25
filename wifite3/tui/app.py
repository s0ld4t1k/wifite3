#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Wifite3 Textual application."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
)

try:  # Textual >= 0.86 ships the theme system.
    from textual.theme import Theme
except Exception:  # pragma: no cover - keeps older Textual usable
    Theme = None  # type: ignore[assignment]

from .. import system
from . import config_file
from .export import export as export_report
from ..bridge import (
    INPUT_BRIDGE,
    TAP,
    EngineOptions,
    ScanRunner,
    ScanUpdate,
    demo_targets,
    ensure_engine,
    graceful_cleanup,
    install_output_tap,
)
from .screens import (
    AttackScreen,
    ConfirmScreen,
    DetailsScreen,
    DoctorScreen,
    HelpScreen,
    InputScreen,
    ResultsScreen,
)
from .widgets import (
    ACCENT,
    COLUMNS,
    FAINT,
    MUTED,
    OptionToggle,
    TEXT,
    add_target_row,
    short_time,
    sort_targets,
    target_details,
    target_side,
)

SORT_LABELS = {
    "ssid": "network",
    "bssid": "bssid",
    "ch": "channel",
    "band": "band",
    "enc": "security",
    "auth": "auth",
    "pwr": "signal",
    "wps": "wps",
    "cli": "clients",
}


@dataclass
class InputRequest:
    prompt: str
    event: threading.Event = field(default_factory=threading.Event)
    value: str | None = None


class Wifite3App(App[None]):
    """Main TUI. Scan, select, attack without leaving the keyboard."""

    TITLE = "WIFITE3"
    SUB_TITLE = "wireless audit console"
    CSS_PATH = "theme.tcss"

    BINDINGS = [
        Binding("s", "scan", "scan"),
        Binding("space", "toggle_selection", "select"),
        Binding("enter", "attack", "attack"),
        Binding("f", "focus_filter", "filter"),
        Binding("d", "details", "details"),
        Binding("question_mark", "help", "help"),
        Binding("q", "quit", "quit"),
        # Kept available but out of the footer to keep it quiet.
        Binding("a", "select_all", "all visible", show=False),
        Binding("n", "clear_selection", "clear selection", show=False),
        Binding("escape", "clear_filter", "clear filter", show=False),
        Binding("r", "refresh_interfaces", "refresh adapters", show=False),
        Binding("e", "export", "export report", show=False),
        Binding("R", "results", "previous results", show=False),
    ]

    def __init__(
        self,
        demo: bool = False,
        interface: str = "",
        wordlist: str = "",
        options: EngineOptions | None = None,
    ) -> None:
        super().__init__()
        self.demo = demo
        self.initial_interface = interface
        self.initial_wordlist = wordlist
        self.options = options or EngineOptions()
        self.targets: dict[str, object] = {}
        self.selected: set[str] = set()
        self.visible_bssids: list[str] = []
        self.adapters: list[system.Adapter] = []
        self.scan_runner: ScanRunner | None = None
        self.scanning = False
        self.scan_started = 0.0
        self.scan_elapsed = 0.0
        self.capture_interface = ""
        self.filter_text = ""
        self.sort_column = "pwr"
        self.sort_reverse = True
        self.current_bssid: str | None = None
        self._pending_input: InputRequest | None = None
        self._pending_attack: list | None = None
        self._last_status = ""
        self._demo_index = 0
        self._demo_stop = threading.Event()

    # -- layout ----------------------------------------------------------- #

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                with VerticalScroll(id="sidebar-scroll"):
                    yield Static("ADAPTER", classes="section-title first")
                    yield Select([], id="interface", prompt="detecting…", allow_blank=True, compact=True)
                    yield Static("looking for wireless interfaces…", id="adapter-info", classes="hint")
                    yield Button("Refresh adapters", id="refresh-ifaces")

                    yield Static("SCAN", classes="section-title")
                    with Horizontal(classes="pair"):
                        with Vertical(classes="field"):
                            yield Label("Band", classes="field-label")
                            yield Select(
                                [
                                    ("2.4 GHz", "2.4"),
                                    ("5 GHz", "5"),
                                    ("2.4 + 5 GHz", "all"),
                                ],
                                value="2.4",
                                id="band",
                                allow_blank=False,
                                compact=True,
                            )
                        with Vertical(classes="field"):
                            yield Label("Duration", classes="field-label")
                            yield Select(
                                [
                                    ("forever", "0"),
                                    ("30 seconds", "30"),
                                    ("60 seconds", "60"),
                                    ("2 minutes", "120"),
                                    ("5 minutes", "300"),
                                ],
                                value="0",
                                id="scan-time",
                                allow_blank=False,
                                compact=True,
                            )
                    yield Label("Minimum signal (0-99)", classes="field-label")
                    yield Input(value="0", id="min-power", type="integer", compact=True)

                    yield Static("ATTACK METHODS", classes="section-title")
                    with Grid(id="attack-options"):
                        yield OptionToggle("PMKID", value=True, id="opt-pmkid")
                        yield OptionToggle("Handshake", value=True, id="opt-handshake")
                        yield OptionToggle("WPS", value=True, id="opt-wps")
                        yield OptionToggle("WEP", value=True, id="opt-wep")
                        yield OptionToggle("WPA3/SAE", value=True, id="opt-wpa3")
                        yield OptionToggle("PMKID only", value=False, id="opt-pmkid-only")
                        yield OptionToggle("No deauth", value=False, id="opt-no-deauth")
                        yield OptionToggle("Random MAC", value=False, id="opt-random-mac")
                        yield OptionToggle("Kill procs", value=False, id="opt-kill")

                    yield Static("WORDLIST", classes="section-title")
                    yield Input(
                        value=self.initial_wordlist,
                        placeholder="path/to/wordlist.txt",
                        id="wordlist",
                        compact=True,
                    )
                    yield Static("", id="selection-info")

                with Vertical(id="sidebar-actions"):
                    yield Button("Start scan", variant="primary", id="scan")
                    with Horizontal(classes="action-row"):
                        yield Button("Doctor", id="doctor")
                        yield Button("Help", id="help")

            with Vertical(id="main"):
                with Horizontal(id="stats"):
                    yield Static("", id="stats-main")
                    yield Static("", id="stats-side")
                with Horizontal(id="toolbar"):
                    yield Input(placeholder="filter by ssid, bssid or vendor", id="filter")
                    yield Button("Attack", id="attack-top", disabled=True)
                with Vertical(id="table-area"):
                    yield DataTable(id="targets", zebra_stripes=True, cursor_type="row")
                    yield Static("", id="empty")
                with Horizontal(id="detail-wrap"):
                    yield Static("Select a target to inspect it.", id="detail")
                    yield Static("", id="detail-side")
                yield Static("ready", id="activity")

        yield Footer()

    def on_mount(self) -> None:
        self._install_theme()
        install_output_tap()
        INPUT_BRIDGE.install()
        INPUT_BRIDGE.set_handler(self.ask_engine_input)

        table = self.query_one("#targets", DataTable)
        for key, label, width in COLUMNS:
            table.add_column(label, key=key, width=width)
        self._rebuild_table()
        table.focus()

        self._apply_saved_config()
        self._update_stats()
        if self.demo:
            self.query_one("#interface", Select).set_options([("demo0  simulated adapter", "demo0")])
            self.query_one("#interface", Select).value = "demo0"
            self.query_one("#adapter-info", Static).update(
                f"[{ACCENT}]demo mode[/]  ·  no radio in use\nsynthetic scan preview"
            )
            self.set_timer(0.4, self._start_demo_scan)
        else:
            self.refresh_interfaces()
            if not system.is_linux():
                self.notify(
                    "Wifite3 scans on Linux only. Explore the UI with `wifite3 --demo`.",
                    severity="warning",
                    timeout=8,
                )
            elif not system.is_root():
                self.notify(
                    "Monitor mode needs root. Start with: sudo wifite3",
                    severity="warning",
                    timeout=8,
                )
            self.refresh()
        self.set_interval(1.0, self._tick)

    # -- saved preferences (~/.config/wifite3/config.toml) ---------------- #

    _TOGGLE_KEYS = (
        "pmkid", "handshake", "wps", "wep", "wpa3",
        "pmkid-only", "no-deauth", "random-mac", "kill",
    )
    _BANDS = {"2.4", "5", "all"}
    _SCAN_TIMES = {"0", "30", "60", "120", "300"}

    def _apply_saved_config(self) -> None:
        """Seed the sidebar from the saved config; CLI args still win."""
        cfg = config_file.load()
        if not cfg:
            return
        band = str(cfg.get("band", ""))
        if band in self._BANDS:
            try:
                self.query_one("#band", Select).value = band
            except Exception:
                pass
        scan_time = str(cfg.get("scan_time", ""))
        if scan_time in self._SCAN_TIMES:
            try:
                self.query_one("#scan-time", Select).value = scan_time
            except Exception:
                pass
        if "min_power" in cfg:
            try:
                self.query_one("#min-power", Input).value = str(int(cfg["min_power"]))
            except (ValueError, TypeError, Exception):
                pass
        # A wordlist passed on the command line takes precedence.
        if not self.initial_wordlist and cfg.get("wordlist"):
            try:
                self.query_one("#wordlist", Input).value = str(cfg["wordlist"])
            except Exception:
                pass
        for key in self._TOGGLE_KEYS:
            if key in cfg and isinstance(cfg[key], bool):
                try:
                    self.query_one(f"#opt-{key}", OptionToggle).value = cfg[key]
                except Exception:
                    pass

    def _save_config(self) -> None:
        """Persist the current sidebar choices for next launch."""
        try:
            values = {
                "band": str(self.query_one("#band", Select).value or "2.4"),
                "scan_time": int(self.query_one("#scan-time", Select).value or 0),
                "min_power": int(self.query_one("#min-power", Input).value or 0),
                "wordlist": self.query_one("#wordlist", Input).value.strip(),
            }
            for key in self._TOGGLE_KEYS:
                values[key] = bool(self.query_one(f"#opt-{key}", OptionToggle).value)
        except Exception:
            return
        config_file.save(values)

    def on_unmount(self) -> None:
        if not self.demo:
            self._save_config()
        self._demo_stop.set()
        self._pending_attack = None
        if self.scan_runner:
            self.scan_runner.stop()
        # Release any engine thread blocked in ask_engine_input().
        pending = self._pending_input
        if pending is not None:
            pending.value = ""
            pending.event.set()
            self._pending_input = None
        INPUT_BRIDGE.set_handler(None)
        graceful_cleanup(restore_interface=not self.demo)

    def _install_theme(self) -> None:
        """Register the phosphor-green (Omarchy × cool-retro-term) palette."""
        if Theme is None:
            return
        try:
            self.register_theme(
                Theme(
                    name="wifite3",
                    primary="#e0a64b",
                    secondary="#4f9e6f",
                    warning="#d9b164",
                    error="#e0705c",
                    success="#7dfcad",
                    accent="#e0a64b",
                    foreground="#7fe3a6",
                    background="#060b08",
                    surface="#0c160f",
                    panel="#0d1711",
                    dark=True,
                )
            )
            self.theme = "wifite3"
        except Exception:
            pass

    def _post(self, callback, *args) -> None:
        """call_from_thread that is safe after the app has started exiting."""
        try:
            self.call_from_thread(callback, *args)
        except Exception:
            pass

    # -- engine -> TUI input bridge --------------------------------------- #

    def ask_engine_input(self, prompt: str) -> str:
        """Called from an engine worker thread; blocks that thread only."""
        # Most engine prompts are printed via Color.p() and then input() is
        # called without arguments. Use that unfinished line as the question.
        prompt = (prompt or "").strip() or TAP.take_pending()
        request = InputRequest(prompt=prompt or "The engine needs input to continue.")
        self._pending_input = request
        try:
            self.call_from_thread(self._show_input, request)
        except Exception:
            # App is shutting down; do not leave the engine thread blocked.
            self._pending_input = None
            return ""
        if not request.event.wait(timeout=600):
            return ""
        return request.value or ""

    def _show_input(self, request: InputRequest) -> None:
        def complete(value: str | None) -> None:
            request.value = value
            request.event.set()
            self._pending_input = None

        self.push_screen(InputScreen(request.prompt), callback=complete)

    # -- adapters --------------------------------------------------------- #

    @work(thread=True, exclusive=True, group="interfaces")
    def refresh_interfaces(self) -> None:
        adapters = system.list_adapters()
        self._post(self._apply_adapters, adapters)

    def _apply_adapters(self, adapters: list[system.Adapter]) -> None:
        self.adapters = adapters
        select = self.query_one("#interface", Select)
        current = select.value if select.value != Select.NULL else None
        if adapters:
            options = [(adapter.label, adapter.name) for adapter in adapters]
            select.set_options(options)
            names = [adapter.name for adapter in adapters]
            chosen = self.initial_interface if self.initial_interface in names else None
            if chosen:
                select.value = chosen
            elif current in names:
                select.value = current
            else:
                # Prefer a monitor-capable radio, then the strongest name.
                monitor = [a for a in adapters if a.supports_monitor]
                select.value = (monitor or adapters)[0].name
            self._update_adapter_info()
        else:
            select.set_options([("no wireless adapter", Select.BLANK)])
            select.value = Select.BLANK
            info = "[#d9b164]no wireless adapter found[/]\n"
            if system.is_linux():
                info += "[#357a4e]check `ip link`, `rfkill list`, driver/firmware[/]"
            else:
                info += "[#357a4e]Linux is required for scanning; use --demo here[/]"
            self.query_one("#adapter-info", Static).update(info)
        self._update_attack_button()

    def _adapter(self) -> system.Adapter | None:
        if self.demo:
            return None
        select = self.query_one("#interface", Select)
        if select.value in (Select.NULL, Select.BLANK, None):
            return None
        for adapter in self.adapters:
            if adapter.name == select.value:
                return adapter
        return None

    def _update_adapter_info(self) -> None:
        adapter = self._adapter()
        if adapter is None:
            return
        lines = [
            f"[bold]{adapter.name}[/]  [#357a4e]{adapter.driver or 'driver?'}[/]",
            f"[#357a4e]mode[/] {adapter.mode}   [#357a4e]phy[/] {adapter.phy or '?'}   "
            f"[#357a4e]state[/] {adapter.state}",
            f"[#357a4e]caps[/] {adapter.capability_text}",
        ]
        if adapter.connected_ssid:
            lines.append(f"[#357a4e]linked to[/] {adapter.connected_ssid}")
        if adapter.supports_monitor is False:
            lines.append("[#d9b164]monitor mode not advertised by this phy[/]")
        self.query_one("#adapter-info", Static).update("\n".join(lines))

    # -- widget events ---------------------------------------------------- #

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "interface":
            self._update_adapter_info()
            self._update_attack_button()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self.filter_text = event.value
            self._rebuild_table()

    def on_option_toggle_changed(self, event: OptionToggle.Changed) -> None:
        # Keep the PMKID-only switch coherent with the PMKID option.
        if event.toggle.id == "opt-pmkid-only" and event.value:
            self.query_one("#opt-pmkid", OptionToggle).value = True

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "scan":
            self.action_scan()
        elif button_id == "attack-top":
            self.action_attack()
        elif button_id == "refresh-ifaces":
            self.refresh_interfaces()
        elif button_id == "doctor":
            self.push_screen(DoctorScreen())
        elif button_id == "help":
            self.push_screen(HelpScreen())

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "targets":
            self.current_bssid = str(event.row_key.value)
            self._update_detail()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "targets":
            self.current_bssid = str(event.row_key.value)
            self.action_attack()

    def on_data_table_header_selected(self, event: DataTable.HeaderSelected) -> None:
        if event.data_table.id != "targets":
            return
        key = str(event.column_key.value or "")
        if key in {"sel"}:
            return
        if self.sort_column == key:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = key
            self.sort_reverse = key in {"pwr", "cli", "ch"}
        self._rebuild_table()

    # -- actions ---------------------------------------------------------- #

    def action_scan(self) -> None:
        if self.scanning:
            self._stop_scan()
            return
        if self.demo:
            self._start_demo_scan()
            return
        if not system.is_linux():
            self.notify("Scanning requires Linux. Use --demo to explore.", severity="error")
            return
        if not system.is_root():
            self.notify("Root is required for monitor mode: sudo wifite3", severity="error", timeout=6)
            return
        adapter = self._adapter()
        if adapter is None:
            self.notify("No wireless adapter selected.", severity="error")
            return
        if adapter.supports_monitor is False:
            self.notify(
                f"{adapter.name}: monitor mode not advertised. Try another adapter.",
                severity="warning",
                timeout=8,
            )

        # A previous scan may already have put the radio into monitor mode and
        # renamed it (wlan0 -> wlan0mon). Reuse that interface instead of
        # trying to start monitor mode on the now-missing managed name.
        interface = self.capture_interface or adapter.name
        options = self._engine_options(interface)
        self.options = options
        runner = ScanRunner(
            interface=interface,
            on_update=lambda update: self._post(self._apply_scan_update, update),
            on_log=lambda line: self._post(self._set_status, line),
            scan_time=int(self.query_one("#scan-time", Select).value),
            options=options,
        )
        self.scan_runner = runner
        self.scanning = True
        self.scan_started = time.time()
        self.scan_elapsed = 0.0
        self._set_scan_ui(True)
        self._set_status(f"starting scan on {interface}…")
        self.run_scan(runner)

    @work(thread=True, exclusive=True, group="scan")
    def run_scan(self, runner: ScanRunner) -> None:
        install_output_tap()
        tap = TAP.start(lambda line: self._post(self._set_status, line))
        try:
            runner.run()
        finally:
            TAP.stop()
            tap.flush()
            self._post(self._scan_finished, runner.error)

    def _apply_scan_update(self, update: ScanUpdate) -> None:
        self.scan_elapsed = update.elapsed
        if update.capture_interface:
            self.capture_interface = update.capture_interface
        new_targets: dict[str, object] = {target.bssid: target for target in update.targets}
        added = len(new_targets) - len(self.targets)
        self.targets = new_targets
        self._update_stats()
        self._rebuild_table()
        self._update_attack_button()
        if update.decloaking:
            self._set_status("scanning + decloaking hidden SSIDs…")
        elif added > 0:
            self._set_status(f"+{added} new target(s) · {len(self.targets)} total")

    def _scan_finished(self, error: str | None) -> None:
        self.scanning = False
        self.scan_runner = None
        self._set_scan_ui(False)
        if error:
            self.notify(f"Scan error: {error}", severity="error", timeout=10)
            self._set_status(f"scan failed: {error}")
        else:
            self._set_status(f"scan stopped · {len(self.targets)} target(s)")
        self._update_stats()

        pending, self._pending_attack = self._pending_attack, None
        if pending:
            if error:
                self.notify("Attack cancelled: the scan failed.", severity="error")
            else:
                # airodump has released the interface by now.
                self._launch_attack(pending)

    def _stop_scan(self) -> None:
        if self.scan_runner:
            self.scan_runner.stop()
            self._set_status("stopping scan…")
        self._demo_stop.set()

    def _set_scan_ui(self, scanning: bool) -> None:
        scan = self.query_one("#scan", Button)
        scan.disabled = False
        if scanning:
            scan.label = "Stop scan"
            scan.variant = "warning"
            scan.add_class("-scanning")
        else:
            scan.label = "Start scan"
            scan.variant = "primary"
            scan.remove_class("-scanning")
        for widget_id in ("#interface", "#band", "#scan-time", "#min-power", "#wordlist", "#refresh-ifaces"):
            self.query_one(widget_id).disabled = scanning
        self._update_empty()

    def action_toggle_selection(self) -> None:
        if not self.current_bssid or self.current_bssid not in self.targets:
            return
        row = self._cursor_row()
        if self.current_bssid in self.selected:
            self.selected.discard(self.current_bssid)
        else:
            self.selected.add(self.current_bssid)
        self._rebuild_table()
        if row is not None:
            self._restore_cursor(row)
        self._update_detail()
        self._update_attack_button()

    def action_select_all(self) -> None:
        self.selected.update(self.visible_bssids)
        self._rebuild_table()
        self._update_detail()
        self._update_attack_button()

    def action_clear_selection(self) -> None:
        self.selected.clear()
        self._rebuild_table()
        self._update_detail()
        self._update_attack_button()

    def action_focus_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    def action_clear_filter(self) -> None:
        field = self.query_one("#filter", Input)
        if field.value:
            field.value = ""
            self.filter_text = ""
            self._rebuild_table()

    def action_details(self) -> None:
        target = self._current_target()
        if target is None:
            return
        self.push_screen(DetailsScreen(target, selected=target.bssid in self.selected))

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_refresh_interfaces(self) -> None:
        if not self.demo:
            self.refresh_interfaces()

    def action_export(self) -> None:
        targets = list(self.targets.values())
        if not targets:
            self.notify("Nothing to export yet — run a scan first.", severity="warning", timeout=5)
            return
        try:
            json_path, html_path = export_report(targets)
        except Exception as exc:  # pragma: no cover - filesystem errors
            self.notify(f"Export failed: {exc}", severity="error", timeout=6)
            return
        self.notify(f"Report saved: {html_path.name} (+ .json)\nin {html_path.parent}", timeout=6)
        self._set_status(f"exported {html_path.name}")

    def action_results(self) -> None:
        self.push_screen(ResultsScreen())

    def action_quit(self) -> None:
        if self.scanning:
            self.push_screen(
                ConfirmScreen(
                    "A scan is running. Stop it and quit?", yes="Stop & quit", danger=True
                ),
                callback=lambda confirmed: self.exit() if confirmed else None,
            )
        else:
            self.exit()

    def action_attack(self) -> None:
        if not self.targets:
            self.notify("No targets yet — run a scan first.", severity="warning")
            return

        targets = [self.targets[bssid] for bssid in self.selected if bssid in self.targets]
        if not targets:
            visible = [self.targets[bssid] for bssid in self.visible_bssids if bssid in self.targets]
            if not visible:
                self.notify("Nothing visible to attack (check the filter).", severity="warning")
                return
            self.push_screen(
                ConfirmScreen(
                    f"No target selected. Attack all {len(visible)} visible target(s)?",
                    yes=f"Attack {len(visible)}",
                ),
                callback=lambda confirmed: self._request_attack(visible) if confirmed else None,
            )
            return
        self._request_attack(targets)

    def _request_attack(self, targets: list) -> None:
        """Start now, or after a running scan releases the interface."""
        if self.scanning:
            self._pending_attack = targets
            self._stop_scan()
            self.notify("Scan stopped. Attack starts as soon as airodump exits.", timeout=5)
            return
        self._launch_attack(targets)

    def _launch_attack(self, targets: list) -> None:
        # Respect the attack toggles even if the engine would handle more.
        wanted: list = []
        for target in targets:
            enc = getattr(target, "primary_encryption", getattr(target, "encryption", ""))
            wpa3 = getattr(target, "wpa3_info", None) is not None or enc == "WPA3"
            wps_available = self.options.wps and getattr(target, "wps", 0) in (1, 2)
            if enc == "WEP":
                if self.options.wep:
                    wanted.append(target)
                continue
            if enc == "OWE":
                wanted.append(target)
                continue
            if wpa3 and not self.options.wpa3:
                continue
            if not (self.options.pmkid or self.options.handshake or wps_available):
                continue
            wanted.append(target)
        if not wanted:
            self.notify("Selected targets are excluded by the attack toggles.", severity="warning")
            return
        targets = wanted

        if not self.demo:
            if not system.is_linux() or not system.is_root():
                self.notify("Attacks require Linux + root. Use --demo to preview.", severity="error")
                return
            adapter = self._adapter()
            interface = self.capture_interface or (adapter.name if adapter else "")
            self.options = self._engine_options(interface)
        self.push_screen(AttackScreen(targets, demo=self.demo, options=self.options))

    # -- details / table -------------------------------------------------- #

    def _cursor_row(self) -> int | None:
        try:
            table = self.query_one("#targets", DataTable)
            return table.cursor_row
        except Exception:
            return None

    def _restore_cursor(self, row: int) -> None:
        try:
            table = self.query_one("#targets", DataTable)
            if table.row_count:
                table.move_cursor(row=min(row, table.row_count - 1))
        except Exception:
            pass

    def _current_target(self):
        if self.current_bssid:
            return self.targets.get(self.current_bssid)
        return None

    def _rebuild_table(self) -> None:
        table = self.query_one("#targets", DataTable)
        table.clear(columns=False)
        visible = sort_targets(
            list(self.targets.values()),
            column=self.sort_column,
            reverse=self.sort_reverse,
            query=self.filter_text,
        )
        self.visible_bssids = [target.bssid for target in visible]
        for target in visible:
            add_target_row(table, target, target.bssid in self.selected)
        if table.row_count:
            if self.current_bssid in self.visible_bssids:
                row = self.visible_bssids.index(self.current_bssid)
            else:
                row = 0
                self.current_bssid = self.visible_bssids[0]
            table.move_cursor(row=row)
        else:
            self.current_bssid = None
        self._update_empty()
        self._update_detail()
        self._update_attack_button()

    def _update_empty(self) -> None:
        """Show a calm placeholder over the empty target table."""
        try:
            empty = self.query_one("#empty", Static)
        except Exception:
            return
        if self.visible_bssids:
            empty.display = False
            return
        if self.filter_text:
            message = f"no networks match “{self.filter_text}”"
        elif self.scanning:
            message = "listening for beacon frames…"
        else:
            message = "no networks yet  ·  press s to start a scan"
        empty.update(Text(message, style=FAINT))
        empty.display = True

    def _update_detail(self) -> None:
        target = self._current_target()
        detail = self.query_one("#detail", Static)
        side = self.query_one("#detail-side", Static)
        if target is None:
            detail.update(Text("Select a target to inspect it.", style=FAINT))
            side.update("")
            return
        selected = target.bssid in self.selected
        detail.update(target_details(target, selected))
        side.update(target_side(target, selected))

    def _update_stats(self) -> None:
        targets = list(self.targets.values())
        clients = sum(len(getattr(target, "clients", []) or []) for target in targets)
        wps = sum(1 for target in targets if getattr(target, "wps", 0) in (1, 2))
        wpa3 = sum(1 for target in targets if getattr(target, "wpa3_info", None) is not None)
        elapsed = self.scan_elapsed if not self.scanning else time.time() - self.scan_started

        main = Text()
        if self.scanning:
            main.append("● ", style=ACCENT)
            main.append("scanning", style=ACCENT)
        else:
            main.append("● ", style="#2f6b45")
            main.append("idle", style=MUTED)
        for value, label in (
            (len(targets), "networks"),
            (clients, "clients"),
            (wps, "WPS"),
            (wpa3, "WPA3"),
        ):
            main.append("   ")
            main.append(str(value), style="bold #c8ffe0")
            main.append(f" {label}", style=MUTED)

        side = Text()
        side.append(short_time(elapsed), style="#b9c4c9")
        side.append("   sorted by ", style=FAINT)
        side.append(SORT_LABELS.get(self.sort_column, self.sort_column), style="#4f9e6f")
        side.append(" ↓" if self.sort_reverse else " ↑", style=FAINT)

        self.query_one("#stats-main", Static).update(main)
        self.query_one("#stats-side", Static).update(side)

    def _update_attack_button(self) -> None:
        count = len(self.selected)
        button = self.query_one("#attack-top", Button)
        button.disabled = not self.targets
        button.label = f"Attack selected ({count})" if count else "Attack all visible"
        button.set_class(count > 0, "-armed")
        self._update_selection_info()

    def _update_selection_info(self) -> None:
        try:
            info = self.query_one("#selection-info", Static)
        except Exception:
            return
        count = len(self.selected)
        text = Text()
        text.append("SELECTED\n", style=MUTED)
        if count == 0:
            text.append("space to choose a network", style=FAINT)
        elif count == 1:
            target = self.targets.get(next(iter(self.selected)))
            if target is not None and getattr(target, "essid_known", False) and target.essid:
                name = target.essid
            else:
                name = next(iter(self.selected))
            text.append(name[:24], style=TEXT)
            text.append("\n")
            text.append("enter", style=ACCENT)
            text.append(" to attack", style=FAINT)
        else:
            text.append(f"{count} networks", style=TEXT)
            text.append("\n")
            text.append("enter", style=ACCENT)
            text.append(" to attack", style=FAINT)
        info.update(text)

    def _set_status(self, message: str) -> None:
        message = message.strip()
        if not message or message == self._last_status:
            return
        self._last_status = message
        try:
            self.query_one("#activity", Static).update(Text("› " + message[-180:], style=FAINT))
        except Exception:
            pass

    def _tick(self) -> None:
        # The timer keeps firing while a modal or the attack screen is on top,
        # and once more during shutdown, when the dashboard widgets this touches
        # are not in the active screen. Querying them then raises NoMatches, so
        # skip the tick unless the dashboard is the live screen.
        if len(self.screen_stack) > 1:
            return
        try:
            if self.scanning:
                self._update_stats()
            self._update_detail()
        except NoMatches:
            pass

    # -- demo ------------------------------------------------------------- #

    def _start_demo_scan(self) -> None:
        if not self.demo:
            return
        if self.scanning:
            self._stop_scan()
            return
        # A modal is open or the target list is already populated: leave the
        # current view alone rather than mutating it from a timer.
        if len(self.screen_stack) > 1 or self.targets:
            return
        self._demo_stop.clear()
        self.targets = {}
        self.selected.clear()
        self._demo_index = 0
        self.scanning = True
        self.scan_started = time.time()
        self.scan_elapsed = 0.0
        self._set_scan_ui(True)
        self._set_status("demo scan started…")
        self._demo_worker()

    @work(thread=True, exclusive=True, group="demo-scan")
    def _demo_worker(self) -> None:
        samples = demo_targets()
        for index, target in enumerate(samples, start=1):
            if self._demo_stop.is_set():
                break
            self._post(self._demo_add, target, index)
            if self._demo_stop.wait(0.45):
                break
        self._post(self._demo_finished)

    def _demo_add(self, target, index: int) -> None:
        self.targets[target.bssid] = target
        self._update_stats()
        self._rebuild_table()
        self._set_status(f"demo scan: found {target.essid or target.bssid} · {len(self.targets)} targets")

    def _demo_finished(self) -> None:
        if not self.scanning:
            return
        self.scanning = False
        self.scan_elapsed = max(1.0, time.time() - self.scan_started)
        self._set_scan_ui(False)
        self._update_stats()
        self._set_status(f"demo scan complete · {len(self.targets)} targets")
        self._update_attack_button()

        pending, self._pending_attack = self._pending_attack, None
        if pending:
            self._launch_attack(pending)

    def _engine_options(self, interface: str) -> EngineOptions:
        band = str(self.query_one("#band", Select).value or "2.4")
        scan_time = int(self.query_one("#scan-time", Select).value or 0)
        try:
            min_power = int(self.query_one("#min-power", Input).value or 0)
        except ValueError:
            min_power = 0
        return EngineOptions(
            interface=interface,
            wordlist=self.query_one("#wordlist", Input).value.strip(),
            bands=band,
            scan_time=scan_time,
            min_power=min_power,
            pmkid=self.query_one("#opt-pmkid", OptionToggle).value,
            handshake=self.query_one("#opt-handshake", OptionToggle).value,
            wps=self.query_one("#opt-wps", OptionToggle).value,
            wep=self.query_one("#opt-wep", OptionToggle).value,
            wpa3=self.query_one("#opt-wpa3", OptionToggle).value,
            pmkid_only=self.query_one("#opt-pmkid-only", OptionToggle).value,
            no_deauth=self.query_one("#opt-no-deauth", OptionToggle).value,
            random_mac=self.query_one("#opt-random-mac", OptionToggle).value,
            kill_conflicts=self.query_one("#opt-kill", OptionToggle).value,
            verbose=self.options.verbose,
        )
