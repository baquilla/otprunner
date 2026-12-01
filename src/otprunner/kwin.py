"""Window queries on Plasma 6 (Wayland) through short KWin scripts.

Wayland does not let clients see other windows, but KWin can run scripts sent over DBus. Each
query loads a tiny script that answers through ``callDBus`` to an object this process exports
on the session bus, then unloads it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import tempfile

from dbus_fast.service import ServiceInterface, method

from .dbusutil import DBusCallError, call

IFACE = "io.github.baquilla.otprunner.KWin"
TIMEOUT = 3  # seconds for a script to answer
PATH = "/io/github/baquilla/otprunner/kwin"

# Windows that are never a target: KRunner and the Plasma shell (panels, desktop, popups).
SKIP = ("krunner", "plasmashell")

_TARGET_JS = """
const skip = SKIP;
let found = "";
const order = workspace.stackingOrder;
for (let i = order.length - 1; i >= 0; i--) {  // top to bottom
  const w = order[i];
  const cls = String(w.resourceClass).toLowerCase();
  if (skip.some(s => cls.includes(s))) continue;
  if (!(w.normalWindow || w.dialog) || w.minimized) continue;
  if (!w.onAllDesktops && !w.desktops.includes(workspace.currentDesktop)) continue;
  found = w.internalId.toString();
  break;
}
reply(found);
"""

_ACTIVE_JS = """
const w = workspace.activeWindow;
reply(JSON.stringify(w ? {id: w.internalId.toString(), cls: String(w.resourceClass).toLowerCase()} : {}));
"""

_ACTIVATE_JS = """
let ok = false;
for (const w of workspace.stackingOrder) {
  if (w.internalId.toString() === TARGET) {
    if (workspace.activeWindow !== w) workspace.activeWindow = w;
    ok = workspace.activeWindow === w;
  }
}
reply(ok ? "yes" : "no");
"""


class KWinError(RuntimeError):
    pass


class _Callback(ServiceInterface):
    def __init__(self) -> None:
        super().__init__(IFACE)
        self.futures: dict[str, asyncio.Future] = {}

    @method()
    def Result(self, token: s, value: s):  # noqa: F821 (DBus signature)
        fut = self.futures.pop(token, None)
        if fut is not None and not fut.done():
            fut.set_result(value)


# bus → its exported _Callback. dbus-fast buses do not support weak references; the service
# has a single bus for its whole life, so keeping it here costs nothing.
_callbacks: dict = {}


def _callback(bus) -> _Callback:
    cb = _callbacks.get(bus)
    if cb is None:
        cb = _callbacks[bus] = _Callback()
        bus.export(PATH, cb)
    return cb


async def _call(bus, path: str, iface: str, member: str, sig: str = "", body=None):
    try:
        return await call(bus, "org.kde.KWin", path, iface, member, sig, body)
    except DBusCallError as e:
        raise KWinError(f"KWin {member}: {e}") from None


async def run(bus, js: str) -> str:
    """Runs ``js`` in KWin; the script answers with ``reply(string)``."""
    cb = _callback(bus)
    token = secrets.token_hex(6)
    fut = asyncio.get_running_loop().create_future()
    cb.futures[token] = fut
    head = (
        f"function reply(v) {{ callDBus({json.dumps(bus.unique_name)}, {json.dumps(PATH)}, {json.dumps(IFACE)},"
        f' "Result", {json.dumps(token)}, v); }}\n'
    )
    fd, path = tempfile.mkstemp(prefix="otprunner-", suffix=".js")
    plugin = f"otprunner-{token}"
    try:
        with os.fdopen(fd, "w") as f:
            f.write(head + js)
        (sid,) = await _call(bus, "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", [path, plugin])
        await _call(bus, f"/Scripting/Script{sid}", "org.kde.kwin.Script", "run")
        return await asyncio.wait_for(fut, TIMEOUT)
    except asyncio.TimeoutError:
        raise KWinError("KWin did not answer") from None
    finally:
        cb.futures.pop(token, None)
        with contextlib.suppress(Exception):
            await _call(bus, "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", [plugin])
        with contextlib.suppress(OSError):
            os.unlink(path)


async def target_window(bus) -> str | None:
    """The topmost normal window on the current desktop, not KRunner nor Plasma."""
    found = await run(bus, f"const SKIP = {json.dumps(list(SKIP))};\n" + _TARGET_JS)
    return found or None


async def active_window(bus) -> tuple[str, bool]:
    """(id of the active window, whether it is KRunner/Plasma)."""
    info = json.loads(await run(bus, _ACTIVE_JS))
    return info.get("id", ""), any(s in info.get("cls", "") for s in SKIP)


async def activate(bus, window: str) -> bool:
    """Gives the focus to ``window``; True if it has it now."""
    return await run(bus, f"const TARGET = {json.dumps(window)};\n" + _ACTIVATE_JS) == "yes"
