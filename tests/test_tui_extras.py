"""Tests for the TUI config-file and report-export helpers."""

import json
from types import SimpleNamespace

from wifite3.tui import config_file, export
from wifite3.tui import screens


def test_config_roundtrip(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setattr(config_file, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_file, "CONFIG_PATH", path)

    values = {"band": "all", "scan_time": 60, "min_power": 10,
              "wordlist": 'has "quote".txt', "pmkid": True, "wps": False}
    assert config_file.save(values)
    assert config_file.load() == values


def test_config_missing_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(config_file, "CONFIG_PATH", tmp_path / "nope.toml")
    assert config_file.load() == {}


def _target(**kw):
    base = dict(essid="Net", essid_known=True, bssid="C0:FF:EE:00:00:01",
                channel=6, encryption="WPA2", authentication="PSK",
                power=-40, wps="locked", clients=[1, 2], manufacturer="Acme")
    base.update(kw)
    return SimpleNamespace(**base)


def test_export_writes_json_and_html(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "_cracked", lambda: [])
    targets = [_target(), _target(essid="x", essid_known=False, encryption="WPA3",
                                  authentication="SAE", bssid="C0:FF:EE:00:00:02")]
    json_path, html_path = export.export(targets, out_dir=tmp_path)

    data = json.loads(json_path.read_text())
    assert data["target_count"] == 2
    assert data["targets"][1]["essid"] is None  # hidden SSID masked

    html = html_path.read_text()
    assert "<title>wifite3 report</title>" in html
    assert "(hidden)" in html
    assert 'class="wpa3"' in html  # WPA3 row tagged


def test_export_includes_cracked(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "_cracked",
                        lambda: [{"essid": "Net", "bssid": "C0:FF:EE:00:00:01",
                                  "type": "WPA", "key": "secret123"}])
    _, html_path = export.export([_target()], out_dir=tmp_path)
    html = html_path.read_text()
    assert "Cracked" in html and "secret123" in html


def test_results_load_cracked(tmp_path):
    good = tmp_path / "cracked.json"
    good.write_text('[{"bssid": "AA:BB", "key": "k"}]')
    assert screens._load_cracked(str(good)) == [{"bssid": "AA:BB", "key": "k"}]
    # missing and malformed both degrade to an empty list
    assert screens._load_cracked(str(tmp_path / "missing.json")) == []
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert screens._load_cracked(str(bad)) == []


def test_results_load_captured(tmp_path):
    hs = tmp_path / "hs"
    hs.mkdir()
    (hs / "handshake_Home_C0-FF-EE-00-00-01_2026.cap").write_text("")
    (hs / "pmkid_Net_AA-BB-CC-00-00-02_2026.22000").write_text("")
    (hs / "unrelated.txt").write_text("")
    found = set(screens._load_captured(str(hs)))
    assert found == {"C0:FF:EE:00:00:01", "AA:BB:CC:00:00:02"}
    assert screens._load_captured(str(tmp_path / "nope")) == []
