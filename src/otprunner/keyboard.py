"""Types text into the window the user was in before opening KRunner (the *Type* action).

- X11: ``xdotool`` and ``xprop``.
- Plasma 6 on Wayland: KWin scripts to find and focus the window (see :mod:`kwin`), and the
  Remote Desktop portal to send the keys. The portal asks for permission the first time;
  its restore token is kept so that it does not ask again.

Safety rule: the window is chosen when KRunner opens (the topmost normal window under it)
and the text is only typed if that window has the focus, after activating it if needed.
Otherwise nothing is typed and the caller copies the code instead.

TODO: if a third method appears (e.g. wlroots virtual keyboard), turn the X11 and portal
branches of target_window/type_text into backend classes with one interface.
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

from . import kwin, portal, proc, session
from .dbusutil import DBusCallError, call
from .i18n import _

log = logging.getLogger(__name__)

_TARGET_TYPES = ("_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG")
_PROPS = ("WM_CLASS", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE", "_NET_WM_DESKTOP", "_NET_WM_PID")
_HEX = re.compile(r"0x[0-9a-fA-F]+")


class KeyboardError(RuntimeError):
    pass


def wayland() -> bool:
    return session.detect().wayland is True


def method() -> str | None:
    """The typing method that would be used, or None if there is none."""
    if wayland():
        return "portal" if session.detect().plasma6 else None
    if os.environ.get("DISPLAY") and shutil.which("xdotool") and shutil.which("xprop"):
        return "xdotool"
    return None


def install_hint() -> str:
    if wayland():
        return _("on Wayland, typing needs Plasma 6: the code is copied instead")
    return _("install xdotool and xprop (x11-utils) to type codes (otherwise they are copied)")


async def _run(cmd: str, *args: str, timeout: float = 3) -> str:
    try:
        r = await proc.run([cmd, *args], timeout)
    except proc.ProcTimeout:
        raise KeyboardError(_("{command} did not answer").format(command=cmd)) from None
    if r.rc != 0:
        raise KeyboardError(r.error or f"{cmd}: exit {r.rc}")
    return r.text


def _desktop(prop: str) -> int | None:
    m = re.search(r"=\s*(\d+)", prop)
    return int(m.group(1)) if m else None


# TODO: on X11 the xprop calls run one after another, top to bottom; asyncio.gather over the
# top few windows would save a few ms (it runs in the background, so it is not urgent).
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
        prop = {ln.split("(")[0]: ln for ln in props.splitlines()}  # "WM_CLASS(STRING) = …" → WM_CLASS
        wm_class = prop.get("WM_CLASS", "").casefold()
        if any(f'"{c}"' in wm_class for c in kwin.SKIP):
            continue
        types = prop.get("_NET_WM_WINDOW_TYPE", "")
        if "_NET_WM_WINDOW_TYPE_" in types and not any(t in types for t in _TARGET_TYPES):
            continue  # docks, notifications, menus, tooltips…
        if "_NET_WM_STATE_HIDDEN" in prop.get("_NET_WM_STATE", ""):
            continue  # minimized
        desk = _desktop(prop.get("_NET_WM_DESKTOP", ""))
        if current is not None and desk not in (None, current, 0xFFFFFFFF):
            continue  # on another virtual desktop
        # X11 reuses window ids once a window is gone: keep its process to tell them apart.
        return f"{int(wid, 16)}:{_pid(prop.get('_NET_WM_PID', ''))}"
    return None


def _pid(prop: str) -> str:
    m = re.search(r"=\s*(\d+)", prop)
    return m.group(1) if m else ""


async def _same_window(wid: str, pid: str) -> bool:
    """Whether window ``wid`` still belongs to process ``pid`` (it was not closed and reused)."""
    try:
        out = await _run("xprop", "-id", hex(int(wid)), "_NET_WM_PID")
        line = next((ln for ln in out.splitlines() if ln.startswith("_NET_WM_PID")), "")
        return _pid(line) == pid
    except (KeyboardError, OSError, ValueError):
        return False


async def _active() -> str:
    try:
        return await _run("xdotool", "getactivewindow")
    except KeyboardError:
        return ""  # no active window (focus moving)


async def _ensure_focus(active, activate, target: str, wait: float) -> None:
    """Waits until KRunner loses the focus, then makes sure ``target`` has it.

    ``active()`` returns (window id, whether it is KRunner/Plasma); ``activate(id)`` focuses a
    window and says whether it worked. Raises KeyboardError if ``target`` does not get it.
    """
    end = time.monotonic() + wait
    while True:
        current, is_runner = await active()
        if (current and not is_runner) or time.monotonic() >= end:
            break
        await asyncio.sleep(0.05)
    # KWin may hand the focus to another window: bring back the one the user was in.
    if current != target and not await activate(target):
        raise KeyboardError(_("could not give the focus back to the previous window"))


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
    target, _sep, pid = target.partition(":")
    closed = _("the previous window was closed")
    if not await _same_window(target, pid):
        raise KeyboardError(closed)
    try:
        runner = set((await _run("xdotool", "search", "--classname", "krunner")).split())
    except KeyboardError:
        runner = set()  # search exits with 1 when nothing matches

    async def active():
        current = await _active()
        return current, current in runner

    async def activate(window):
        with contextlib.suppress(KeyboardError):
            await _run("xdotool", "windowactivate", "--sync", window, timeout=2)
        return await _active() == window

    await _ensure_focus(active, activate, target, wait)
    if not await _same_window(target, pid):
        raise KeyboardError(closed)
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
            {"session_handle_token": Variant("s", portal.token())},
            10,
        )
        if code != 0:
            raise KeyboardError(_("the Remote Desktop portal refused the session"))
        rd = res["session_handle"].value
        opts = {"types": Variant("u", _KEYBOARD), "persist_mode": Variant("u", _PERSIST)}
        with contextlib.suppress(OSError):
            opts["restore_token"] = Variant("s", token_path().read_text().strip())
        code, _res = await portal.request(bus, RD, "SelectDevices", "oa{sv}", [rd], opts, 10)
        if code == 0:
            code, res = await portal.request(bus, RD, "Start", "osa{sv}", [rd, ""], {}, PERMISSION_TIMEOUT)
    except (DBusCallError, portal.PortalTimeout) as e:
        raise KeyboardError(str(e)) from None
    if code != 0:
        await _close(bus, rd)
        raise KeyboardError(_("permission to type was not granted"))
    if "restore_token" in res:
        _save_token(res["restore_token"].value)
    return rd


async def _close(bus, rd: str) -> None:
    with contextlib.suppress(DBusCallError):
        await call(bus, portal.DEST, rd, "org.freedesktop.portal.Session", "Close")


# TODO: _ensure_focus polls KWin every 50 ms (one script per poll); a single script waiting
# on workspace.windowActivated would answer as soon as the focus moves.
async def _focus(bus, target: str, wait: float) -> None:
    try:
        await _ensure_focus(lambda: kwin.active_window(bus), lambda w: kwin.activate(bus, w), target, wait)
    except kwin.KWinError as e:
        raise KeyboardError(str(e)) from None


async def _portal_type(bus, text: str, target: str, wait: float) -> None:
    rd = await _start_session(bus)  # first: the permission dialog may take the focus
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
                    [rd, {}, keysym(ch), pressed],
                )
            await asyncio.sleep(0.01)
    except DBusCallError as e:
        raise KeyboardError(str(e)) from None
    finally:
        await _close(bus, rd)
