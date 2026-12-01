"""Types text into the window the user was in before opening KRunner (the *Type* action).

X11 only for now, with ``xdotool`` and ``xprop``. On Wayland, xdotool only reaches XWayland
windows, so it is not used there (the Remote Desktop portal will come later).

Safety rule: the window is chosen when KRunner opens (the topmost normal window under it)
and the text is only typed if that window has the focus, after activating it if needed.
Otherwise nothing is typed and the caller copies the code instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import time

from .i18n import _

# Windows that are never a target: KRunner itself and the Plasma shell (panels, desktop).
_SKIP_CLASSES = ("krunner", "plasmashell")
_TARGET_TYPES = ("_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG")
_PROPS = ("WM_CLASS", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE", "_NET_WM_DESKTOP")
_HEX = re.compile(r"0x[0-9a-fA-F]+")


class KeyboardError(RuntimeError):
    pass


def wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


def method() -> str | None:
    """The typing method that would be used, or None if there is none."""
    if not wayland() and os.environ.get("DISPLAY") and shutil.which("xdotool") and shutil.which("xprop"):
        return "xdotool"
    return None


def install_hint() -> str:
    if wayland():
        return _("typing is not supported on Wayland yet: the code is copied instead")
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


async def target_window() -> str | None:
    """The window to type into: the topmost normal window on the current desktop that is not
    KRunner nor part of Plasma. Call it while KRunner is open. Returns an xdotool window id.
    """
    if method() is None:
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


async def type_text(text: str, target: str | None, wait: float = 2.0) -> str:
    """Types ``text`` into ``target`` (from :func:`target_window`) once KRunner has closed.

    Raises KeyboardError, without typing anything, unless ``target`` has the focus.
    Returns the method used.
    """
    m = method()
    if m is None:
        raise KeyboardError(install_hint())
    if target is None:
        raise KeyboardError(_("could not tell which window to type into"))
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
