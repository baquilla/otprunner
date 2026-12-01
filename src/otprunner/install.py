"""Registration of the runner in the user's desktop (no root).

Files created:

- ``$XDG_DATA_HOME/krunner/dbusplugins/otprunner.desktop``: runner metadata
  (Plasma 5.27 and 6 read this directory).
- ``$XDG_DATA_HOME/dbus-1/services/<bus>.service``: DBus activation.
- ``$XDG_CONFIG_HOME/systemd/user/otprunner.service``: if there is a systemd user instance;
  DBus activation hands over to it (logs in journalctl, restart on failure).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import APP_NAME, __version__, clipboard, config, i18n, session
from .i18n import N_, _
from .runner import BUS_NAME, OBJECT_PATH

UNIT = "otprunner.service"
# Not translated here: the .desktop file gets a Comment[xx] for each available catalog.
COMMENT = N_("TOTP codes from the system keystore")


# TODO: config.config_path, keyboard.token_path and capture.private_dir also read XDG
# variables; move them to one small helper if another directory is needed.
def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


ICON = "otprunner"
# (package file, hicolor theme directory): simplified version at 16/22 px
ICON_FILES = (
    ("otprunner.svg", "scalable/apps"),
    ("otprunner-small.svg", "16x16/apps"),
    ("otprunner-small.svg", "22x22/apps"),
)


def paths() -> dict[str, Path]:
    icons = _data_home() / "icons/hicolor"
    return {
        "runner": _data_home() / "krunner/dbusplugins/otprunner.desktop",
        "dbus": _data_home() / f"dbus-1/services/{BUS_NAME}.service",
        "systemd": _config_home() / "systemd/user" / UNIT,
        **{f"icon {d.split('/')[0]}": icons / d / f"{ICON}.svg" for _, d in ICON_FILES},
    }


def install_icons() -> list[Path]:
    from importlib.resources import files

    out = []
    icons = _data_home() / "icons/hicolor"
    for src, d in ICON_FILES:
        dest = icons / d / f"{ICON}.svg"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((files("otprunner") / "data" / src).read_bytes())
        out.append(dest)
    # If the user has an icon cache in hicolor, regenerate it.
    if (icons / "icon-theme.cache").exists():
        _run(["gtk-update-icon-cache", "-f", "-t", str(icons)])
    else:
        os.utime(icons)
    return out


def exec_line() -> str:
    exe = sys.executable
    if any(c.isspace() for c in exe):
        raise RuntimeError(_("the interpreter path contains spaces, which is not supported: {path}").format(path=exe))
    return f"{exe} -m otprunner serve"


def has_systemd_user() -> bool:
    if not shutil.which("systemctl"):
        return False
    r = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True)
    return r.returncode == 0


def match_regex(keywords: list[str]) -> str | None:
    """Regex that KRunner applies before calling us (avoids a DBus call per keystroke)."""
    if not keywords or not all(re.fullmatch(r"[\w-]+", k) for k in keywords):
        return None
    return "(?i)^(" + "|".join(keywords) + ")( .*)?$"


def runner_desktop(cfg: config.Config) -> str:
    lines = [
        "[Desktop Entry]",
        f"Name={APP_NAME}",
        f"Comment={COMMENT}",
        *(f"Comment[{lang}]={i18n.translation_for(lang).gettext(COMMENT)}" for lang in i18n.available()),
        f"Icon={ICON}",
        "Type=Service",
        "X-KDE-ServiceTypes=Plasma/Runner",
        "X-KDE-PluginInfo-Name=otprunner",
        f"X-KDE-PluginInfo-Version={__version__}",
        "X-KDE-PluginInfo-License=GPL-3.0-or-later",
        "X-KDE-PluginInfo-EnabledByDefault=true",
        "X-Plasma-API=DBus",
        "X-Plasma-API-Minimum-Version=2.0",
        f"X-Plasma-DBusRunner-Service={BUS_NAME}",
        f"X-Plasma-DBusRunner-Path={OBJECT_PATH}",
        "X-Plasma-Request-Actions-Once=true",
    ]
    rx = match_regex(cfg.keywords)
    if rx:
        lines.append(f"X-Plasma-Runner-Match-Regex={rx}")
    return "\n".join(lines) + "\n"


def dbus_service(systemd: bool) -> str:
    out = f"[D-BUS Service]\nName={BUS_NAME}\nExec={exec_line()}\n"
    if systemd:
        out += f"SystemdService={UNIT}\n"
    return out


def systemd_unit() -> str:
    return f"""[Unit]
Description={APP_NAME}: TOTP codes for KRunner
PartOf=graphical-session.target

[Service]
Type=dbus
BusName={BUS_NAME}
ExecStart={exec_line()}
Restart=on-failure
RestartSec=2
"""


def _run(cmd: list[str]) -> None:
    if shutil.which(cmd[0]):
        subprocess.run(cmd, capture_output=True)


KRUNNER_SETTLE = 5.0  # seconds a just-started KRunner gets before being asked to quit


def _krunner_age(proc: Path = Path("/proc")) -> float | None:
    """Seconds since this user's KRunner started, or None if it is not running."""
    try:
        uptime = float((proc / "uptime").read_text().split()[0])
        ticks = os.sysconf("SC_CLK_TCK")
        pids = [d for d in proc.iterdir() if d.name.isdigit()]
    except (OSError, ValueError):
        return None
    for d in pids:
        try:
            if (d / "comm").read_text().strip() != "krunner" or d.stat().st_uid != os.getuid():
                continue
            # Field 22 of stat is the start time in clock ticks after boot; the command name
            # (field 2) may contain spaces, so count from the closing parenthesis.
            fields = (d / "stat").read_text().rsplit(")", 1)[1].split()
            return uptime - int(fields[19]) / ticks
        except (OSError, ValueError, IndexError):
            continue
    return None


_DBUS = ("org.freedesktop.DBus", "/org/freedesktop/DBus")
_RELOAD_DBUS = (
    ["busctl", "--user", "call", *_DBUS, "org.freedesktop.DBus", "ReloadConfig"],
    ["gdbus", "call", "--session", "-d", _DBUS[0], "-o", _DBUS[1], "-m", "org.freedesktop.DBus.ReloadConfig"],
    ["dbus-send", "--session", "--print-reply", f"--dest={_DBUS[0]}", _DBUS[1], "org.freedesktop.DBus.ReloadConfig"],
)


def reload_dbus() -> None:
    """Makes the session bus see the added or removed service file.

    dbus-daemon watches its service directories, but dbus-broker (Ubuntu 26.10 and others)
    does not: without this, KRunner cannot start the service until the next login.
    """
    for cmd in _RELOAD_DBUS:
        if shutil.which(cmd[0]):
            _run(cmd)
            return


def restart_krunner() -> None:
    """Makes KRunner read the plugins again, by quitting it.

    It does not watch the plugin directory, and is relaunched through DBus activation the next
    time it opens. Plasma 6 KRunner may crash when asked to quit while it is still starting,
    so a just-started one gets a few seconds first, and one that is not running is left alone.
    """
    age = _krunner_age()
    if age is None:
        return
    if age < KRUNNER_SETTLE:
        time.sleep(KRUNNER_SETTLE - age)
    for q in ("kquitapp6", "kquitapp5"):
        if shutil.which(q):
            _run([q, "krunner"])
            return


def install(verbose: bool = True) -> int:
    cfg = config.load()
    systemd = has_systemd_user()
    p = paths()
    files = {"runner": runner_desktop(cfg), "dbus": dbus_service(systemd)}
    if systemd:
        files["systemd"] = systemd_unit()
    runner_changed = not p["runner"].exists() or p["runner"].read_text() != files["runner"]
    for key, content in files.items():
        p[key].parent.mkdir(parents=True, exist_ok=True)
        p[key].write_text(content)
        if verbose:
            print(_("written: {path}").format(path=p[key]))
    for icon in install_icons():
        if verbose:
            print(_("written: {path}").format(path=icon))
    if systemd:
        _run(["systemctl", "--user", "daemon-reload"])
        # If an instance was running, make it pick up the new code/config.
        _run(["systemctl", "--user", "try-restart", UNIT])
    reload_dbus()
    if runner_changed:  # KRunner only needs to restart when its plugin list changes
        restart_krunner()
    if verbose:
        kws = " / ".join(cfg.keywords)
        if session.detect().kde is False:
            print("\n" + _("Done. KRunner is part of KDE Plasma: on this desktop, use the command line"))
            print(_("(“otprunner code <filter>”, “otprunner add”…). See “otprunner --help”."))
        else:
            print("\n" + _("Done. Open KRunner and type “{keywords}”.").format(keywords=kws))
        if systemd:
            print(_("Logs: {command}").format(command=f"journalctl --user -u {UNIT}"))
        hint = clipboard.reader_hint()
        if hint:
            print("\n! " + hint)
    return 0


def uninstall(verbose: bool = True) -> int:
    if has_systemd_user():
        _run(["systemctl", "--user", "stop", UNIT])
    had_runner = paths()["runner"].exists()
    for f in paths().values():
        if f.exists():
            f.unlink()
            if verbose:
                print(_("removed: {path}").format(path=f))
    if has_systemd_user():
        _run(["systemctl", "--user", "daemon-reload"])
    reload_dbus()
    if had_runner:
        restart_krunner()
    if verbose:
        print(_("Uninstalled. The secrets are still in the keystore."))
    return 0
