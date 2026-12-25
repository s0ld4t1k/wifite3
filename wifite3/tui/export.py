#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Export a scan + crack report as JSON and HTML.

The JSON is the raw record; the HTML is a self-contained phosphor-green page
(same Omarchy × cool-retro-term palette as the TUI) that opens in any browser.
"""

from __future__ import annotations

import html as _html
import json
from datetime import datetime
from pathlib import Path


def _target_dict(target) -> dict:
    known = getattr(target, "essid_known", True)
    essid = getattr(target, "essid", None)
    clients = getattr(target, "clients", None) or []
    return {
        "essid": essid if known else None,
        "bssid": getattr(target, "bssid", ""),
        "channel": getattr(target, "channel", -1),
        "encryption": getattr(target, "encryption", "") or "",
        "authentication": getattr(target, "authentication", "") or "",
        "power": getattr(target, "power", 0),
        "wps": str(getattr(target, "wps", "")),
        "clients": len(clients),
        "manufacturer": getattr(target, "manufacturer", None),
    }


def _cracked() -> list:
    try:
        from ..model.result import CrackResult

        return CrackResult.load_all() or []
    except Exception:
        return []


def build_report(targets) -> dict:
    """Assemble the report dict from live targets and the saved crack file."""
    return {
        "tool": "wifite3",
        "generated": datetime.now().isoformat(timespec="seconds"),
        "target_count": len(targets),
        "targets": [_target_dict(t) for t in targets],
        "cracked": _cracked(),
    }


_HTML_HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>wifite3 report</title><style>
body{{background:#060b08;color:#7fe3a6;font-family:'VT323','Courier New',monospace;
font-size:18px;margin:0;padding:24px}}
h1{{color:#c8ffe0;letter-spacing:1px}}h2{{color:#e0a64b;margin-top:28px}}
.meta{{color:#2f6b45}}
table{{border-collapse:collapse;width:100%;margin-top:8px}}
th,td{{border:1px solid #1b3a26;padding:3px 8px;text-align:left;white-space:nowrap}}
th{{color:#e0a64b;letter-spacing:1px}}
tr:nth-child(even){{background:#0a120d}}
.key{{color:#9dffc6}}.wpa3{{color:#ff6a8a}}.wep{{color:#e0705c}}.muted{{color:#2f6b45}}
a{{color:#e0a64b}}
</style></head><body>
<h1>◆ WIFITE3 — scan &amp; crack report</h1>
<p class="meta">generated {generated} · {count} networks · {cracked_n} cracked</p>
"""


def _enc_class(enc: str, auth: str) -> str:
    text = f"{enc} {auth}".upper()
    if "WPA3" in text or "SAE" in text:
        return "wpa3"
    if "WEP" in text:
        return "wep"
    return ""


def _row(cells, cls="") -> str:
    tds = "".join(f'<td class="{cls}">{_html.escape(str(c))}</td>' for c in cells)
    return f"<tr>{tds}</tr>"


def render_html(report: dict) -> str:
    parts = [_HTML_HEAD.format(
        generated=_html.escape(report["generated"]),
        count=report["target_count"],
        cracked_n=len(report["cracked"]),
    )]

    parts.append("<h2>Networks</h2><table>")
    parts.append("<tr>" + "".join(
        f"<th>{h}</th>" for h in
        ("SSID", "BSSID", "CH", "ENCR", "AUTH", "PWR", "WPS", "CLI", "VENDOR")
    ) + "</tr>")
    for t in report["targets"]:
        cls = _enc_class(t["encryption"], t["authentication"])
        parts.append(_row([
            t["essid"] or "(hidden)", t["bssid"], t["channel"],
            t["encryption"] or "—", t["authentication"] or "—",
            t["power"], t["wps"] or "—", t["clients"], t["manufacturer"] or "—",
        ], cls))
    parts.append("</table>")

    if report["cracked"]:
        parts.append("<h2>Cracked</h2><table>")
        parts.append("<tr><th>SSID</th><th>BSSID</th><th>TYPE</th><th>KEY</th></tr>")
        for c in report["cracked"]:
            key = c.get("key") or c.get("password") or c.get("psk") or "—"
            parts.append(
                '<tr>'
                f'<td>{_html.escape(str(c.get("essid", "")))}</td>'
                f'<td>{_html.escape(str(c.get("bssid", "")))}</td>'
                f'<td>{_html.escape(str(c.get("type", "")))}</td>'
                f'<td class="key">{_html.escape(str(key))}</td></tr>'
            )
        parts.append("</table>")
    else:
        parts.append('<p class="muted">No cracked credentials recorded yet.</p>')

    parts.append("</body></html>")
    return "\n".join(parts)


def export(targets, out_dir=None) -> tuple[Path, Path]:
    """Write ``wifite3-report-<stamp>.json`` and ``.html``; return their paths."""
    report = build_report(targets)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = Path(out_dir) if out_dir else Path.cwd()
    base.mkdir(parents=True, exist_ok=True)
    json_path = base / f"wifite3-report-{stamp}.json"
    html_path = base / f"wifite3-report-{stamp}.html"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    html_path.write_text(render_html(report), encoding="utf-8")
    return json_path, html_path


if __name__ == "__main__":  # self-check with fake targets
    from types import SimpleNamespace
    import tempfile

    targets = [
        SimpleNamespace(essid="Home", essid_known=True, bssid="C0:FF:EE:00:00:01",
                        channel=6, encryption="WPA2", authentication="PSK",
                        power=-40, wps="locked", clients=[1, 2], manufacturer="Acme"),
        SimpleNamespace(essid="x", essid_known=False, bssid="C0:FF:EE:00:00:02",
                        channel=36, encryption="WPA3", authentication="SAE",
                        power=-55, wps="", clients=[], manufacturer=None),
    ]
    jp, hp = export(targets, out_dir=tempfile.mkdtemp())
    data = json.loads(jp.read_text())
    assert data["target_count"] == 2
    assert "<title>wifite3 report</title>" in hp.read_text()
    assert "(hidden)" in hp.read_text()  # unknown essid masked
    print("export self-check OK:", jp.name, hp.name)
