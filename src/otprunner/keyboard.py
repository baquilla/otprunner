"""Types text into the window the user was in before opening KRunner (the *Type* action).

- X11: ``xdotool`` and ``xprop``.
- Plasma 6 on Wayland: KWin scripts to find and focus the window (see :mod:`kwin`), and the
  Remote Desktop portal to send the keys. The portal asks for permission the first time;
  its restore token is kept so that it does not ask again.

Safety rule: the window is chosen when KRunner opens (the topmost normal window under it)
and the text is only typed if that window has the focus, after activating it if needed.
Otherwise nothing is typed and the caller copies the code instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shutil
import time
from pathlib import Path

from dbus_fast import Variant

from . import kwin, portal
from .dbusutil import DBusCallError, call
from .i18n import _

log = logging.getLogger(__name__)

# Windows that are never a target: KRunner itself and the Plasma shell (panels, desktop).
_SKIP_CLASSES = ("krunner", "plasmashell")
_TARGET_TYPES = ("_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG")
_PROPS = ("WM_CLASS", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE", "_NET_WM_DESKTOP")
_HEX = re.compile(r"0x[0-9a-fA-F]+")


class KeyboardError(RuntimeError):
    pass


def wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


def plasma6() -> bool:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    version = os.environ.get("KDE_SESSION_VERSION", "")
    return "KDE" in desktop and version.isdigit() and int(version) >= 6


def method() -> str | None:
    """The typing method that would be used, or None if there is none."""
    if wayland():
        return "portal" if plasma6() else None
    if os.environ.get("DISPLAY") and shutil.which("xdotool") and shutil.which("xprop"):
        return "xdotool"
    return None


def install_hint() -> str:
    if wayland():
        return _("on Wayland, typing needs Plasma 6: the code is copied instead")
    return _("install xdotool and xprop (x11-utils) to type codes (otherwise they are copied)")


async def _run(cmd: str, *args: str, timeout: float = 3) -> str:
    proc = await asyncio.create_subprocess_exec(
        cmd, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise KeyboardError(_("{command} did not answer").format(command=cmd)) from None
    except asyncio.CancelledError:
        proc.kill()  # do not leave the child behind (and the loop waiting for it)
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise KeyboardError(err.decode(errors="replace").strip() or f"{cmd}: exit {proc.returncode}")
    return out.decode(errors="replace").strip()


def _desktop(prop: str) -> int | None:
    m = re.search(r"=\s*(\d+)", prop)
    return int(m.group(1)) if m else None


async def target_window(bus=None) -> str | None:
    """The window to type into: the topmost normal window on the current desktop that is not
    KRunner nor part of Plasma. Call it while KRunner is open. Returns a window id.
    """
    m = method()
    if m == "portal":
        if bus is None:
            return None
        try:
            return await kwin.target_window(bus)
        except kwin.KWinError as e:
            log.warning("could not find the window to type into: %s", e)
            return None
    if m is None:
        return None
    try:
        stacking = await _run("xprop", "-root", "_NET_CLIENT_LIST_STACKING", "_NET_CURRENT_DESKTOP")
    except (KeyboardError, OSError):
        return None
    lines = stacking.splitlines()
    windows = _HEX.findall(lines[0]) if lines else []
    current = _desktop(lines[1]) if len(lines) > 1 else None
    for wid in reversed(windows):  # the list goes from bottom to top
        try:
            props = await _run("xprop", "-id", wid, *_PROPS)
        except (KeyboardError, OSError):
            continue
        wm_class = next((ln for ln in props.splitlines() if ln.startswith("WM_CLASS")), "").casefold()
        if any(f'"{c}"' in wm_class for c in _SKIP_CLASSES):
            continue
        types = next((ln for ln in props.splitlines() if ln.startswith("_NET_WM_WINDOW_TYPE")), "")
        if "_NET_WM_WINDOW_TYPE_" in types and not any(t in types for t in _TARGET_TYPES):
            continue  # docks, notifications, menus, tooltips…
        if "_NET_WM_STATE_HIDDEN" in props:
            continue  # minimized
        desk = _desktop(next((ln for ln in props.splitlines() if ln.startswith("_NET_WM_DESKTOP")), ""))
        if current is not None and desk not in (None, current, 0xFFFFFFFF):
            continue  # on another virtual desktop
        return str(int(wid, 16))
    return None


async def _active() -> str:
    try:
        return await _run("xdotool", "getactivewindow")
    except KeyboardError:
        return ""  # no active window (focus moving)


async def _wait_focus_leaves(runner: set[str], timeout: float) -> str:
    end = time.monotonic() + timeout
    while True:
        active = await _active()
        if active and active not in runner:
            return active
        if time.monotonic() >= end:
            return active
        await asyncio.sleep(0.05)


async def type_text(text: str, target: str | None, bus=None, wait: float = 2.0) -> str:
    """Types ``text`` into ``target`` (from :func:`target_window`) once KRunner has closed.

    Raises KeyboardError, without typing anything, unless ``target`` has the focus.
    Returns the method used.
    """
    m = method()
    if m is None or (m == "portal" and bus is None):
        raise KeyboardError(install_hint())
    if target is None:
        raise KeyboardError(_("could not tell which window to type into"))
    if m == "portal":
        await _portal_type(bus, text, target, wait)
        return m
    try:
        runner = set((await _run("xdotool", "search", "--classname", "krunner")).split())
    except KeyboardError:
        runner = set()  # search exits with 1 when nothing matches
    active = await _wait_focus_leaves(runner, wait)
    if active != target:
        # KWin may hand the focus to another window: bring back the one the user was in.
        with contextlib.suppress(KeyboardError):
            await _run("xdotool", "windowactivate", "--sync", target, timeout=2)
        if await _active() != target:
            raise KeyboardError(_("could not give the focus back to the previous window"))
    # --clearmodifiers: the keys of the action shortcut (Shift, Alt…) may still be held.
    await _run("xdotool", "type", "--clearmodifiers", "--delay", "12", "--", text, timeout=10)
    return m


# --- Plasma 6 on Wayland: KWin + Remote Desktop portal ---------------------------------
RD = "org.freedesktop.portal.RemoteDesktop"
_KEYBOARD = 1  # device type
_PERSIST = 2  # keep the permission until revoked
_RETURN, _UNICODE = 0xFF0D, 0x1000000
PERMISSION_TIMEOUT = 120  # the user may be reading the permission dialog


def token_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(base) / "otprunner" / "remote-desktop.token"


def _save_token(token: str) -> None:
    path = token_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)


def keysym(ch: str) -> int:
    if ch == "\n":
        return _RETURN
    code = ord(ch)
    return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else _UNICODE | code


async def _start_session(bus) -> str:
    """A Remote Desktop session with the keyboard, reusing the saved permission if there is one."""
    try:
        code, res = await portal.request(
            bus,
            RD,
            "CreateSession",
            "a{sv}",
            [],
            {"session_handle_token": Variant("s", "otprunner" + os.urandom(4).hex())},
            10,
        )
        if code != 0:
            raise KeyboardError(_("the Remote Desktop portal refused the session"))
        session = res["session_handle"].value
        opts = {"types": Variant("u", _KEYBOARD), "persist_mode": Variant("u", _PERSIST)}
        with contextlib.suppress(OSError):
            opts["restore_token"] = Variant("s", token_path().read_text().strip())
        code, _res = await portal.request(bus, RD, "SelectDevices", "oa{sv}", [session], opts, 10)
        if code == 0:
            code, res = await portal.request(bus, RD, "Start", "osa{sv}", [session, ""], {}, PERMISSION_TIMEOUT)
    except (DBusCallError, portal.PortalTimeout) as e:
        raise KeyboardError(str(e)) from None
    if code != 0:
        await _close(bus, session)
        raise KeyboardError(_("permission to type was not granted"))
    if "restore_token" in res:
        _save_token(res["restore_token"].value)
    return session


async def _close(bus, session: str) -> None:
    with contextlib.suppress(DBusCallError):
        await call(bus, portal.DEST, session, "org.freedesktop.portal.Session", "Close")


async def _focus(bus, target: str, wait: float) -> None:
    """Waits for KRunner to close, then makes sure ``target`` has the focus."""
    end = time.monotonic() + wait
    try:
        while True:
            active, is_plasma = await kwin.active_window(bus)
            if (active and not is_plasma) or time.monotonic() >= end:
                break
            await asyncio.sleep(0.05)
        if active != target and not await kwin.activate(bus, target):
            raise KeyboardError(_("could not give the focus back to the previous window"))
    except kwin.KWinError as e:
        raise KeyboardError(str(e)) from None


async def _portal_type(bus, text: str, target: str, wait: float) -> None:
    session = await _start_session(bus)  # first: the permission dialog may take the focus
    try:
        await _focus(bus, target, wait)
        for ch in text:
            for pressed in (1, 0):
                await call(
                    bus,
                    portal.DEST,
                    portal.PATH,
                    RD,
                    "NotifyKeyboardKeysym",
                    "oa{sv}iu",
                    [session, {}, keysym(ch), pressed],
                )
            await asyncio.sleep(0.01)
    except DBusCallError as e:
        raise KeyboardError(str(e)) from None
    finally:
        await _close(bus, session)
