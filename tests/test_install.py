import re

import pytest

from otprunner import config, install


def test_match_regex():
    rx = install.match_regex(["otp", "otpr"])
    py = re.compile(rx.replace("(?i)", ""), re.IGNORECASE)
    assert py.match("otp") and py.match("OTPR git") and not py.match("otpx") and not py.match("hola otp")
    assert install.match_regex(["o.t"]) is None


def test_generated_files(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    desktop = install.runner_desktop(config.Config())
    assert "X-Plasma-API=DBus" in desktop and "X-Plasma-API-Minimum-Version=2.0" in desktop
    assert "\\s" not in desktop  # en .desktop "\s" significa espacio
    svc = install.dbus_service(systemd=True)
    assert "SystemdService=otprunner.service" in svc and " -m otprunner serve" in svc
    assert "SystemdService" not in install.dbus_service(systemd=False)
    assert "Type=dbus" in install.systemd_unit()
    p = install.paths()
    assert str(p["runner"]).endswith("data/krunner/dbusplugins/otprunner.desktop")


def test_install_icons(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    out = install.install_icons()
    assert [p.relative_to(tmp_path).as_posix() for p in out] == [
        "icons/hicolor/scalable/apps/otprunner.svg",
        "icons/hicolor/16x16/apps/otprunner.svg",
        "icons/hicolor/22x22/apps/otprunner.svg",
    ]
    assert all(p.read_text().startswith("<svg") for p in out)
    assert "Icon=otprunner" in install.runner_desktop(config.Config())
    assert all(p in install.paths().values() for p in out)


def test_install_writes_dbus_files(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(install, "has_systemd_user", lambda: False)
    monkeypatch.setattr(install, "_run", lambda cmd: None)
    restarts = []
    monkeypatch.setattr(install, "restart_krunner", lambda: restarts.append(1))
    reloads = []
    monkeypatch.setattr(install, "reload_dbus", lambda: reloads.append(1))
    assert install.install(verbose=False) == 0
    assert install.install(verbose=False) == 0  # same plugin file: KRunner is left alone
    assert len(restarts) == 1
    install.uninstall(verbose=False)
    install.uninstall(verbose=False)  # nothing left to remove: no restart
    assert len(restarts) == 2 and len(reloads) == 4  # the bus always rereads its service files
    assert install.install(verbose=False) == 0
    new = install.paths()["dbus"]
    assert new.name == "io.github.baquilla.otprunner.service"
    assert "Name=io.github.baquilla.otprunner" in new.read_text()
    assert "X-Plasma-DBusRunner-Service=io.github.baquilla.otprunner" in install.paths()["runner"].read_text()


def _fake_proc(root, comm, started_ticks, uptime):
    root.mkdir(parents=True, exist_ok=True)
    (root / "uptime").write_text(f"{uptime} 0.0\n")
    d = root / "4242"
    d.mkdir(parents=True)
    (d / "comm").write_text(comm + "\n")
    fields = ["S"] + ["0"] * 18 + [str(started_ticks)] + ["0"] * 10  # field 22 after "(comm)"
    (d / "stat").write_text(f"4242 ({comm}) " + " ".join(fields) + "\n")


def test_krunner_age(tmp_path):
    import os

    ticks = os.sysconf("SC_CLK_TCK")
    _fake_proc(tmp_path, "krunner", started_ticks=100 * ticks, uptime=103.5)
    assert install._krunner_age(tmp_path) == pytest.approx(3.5)
    other = tmp_path / "other"
    _fake_proc(other, "plasmashell", started_ticks=0, uptime=50)
    assert install._krunner_age(other) is None


def test_restart_waits_for_a_starting_krunner(monkeypatch):
    calls, slept = [], []
    monkeypatch.setattr(install, "_krunner_age", lambda: 1.0)
    monkeypatch.setattr(install.time, "sleep", slept.append)
    monkeypatch.setattr(install, "_run", calls.append)
    monkeypatch.setattr(install.shutil, "which", lambda name: f"/usr/bin/{name}")
    install.restart_krunner()
    assert slept == [install.KRUNNER_SETTLE - 1.0] and calls and calls[0][1] == "krunner"
    calls.clear()
    monkeypatch.setattr(install, "_krunner_age", lambda: None)  # not running: nothing to do
    install.restart_krunner()
    assert calls == []
