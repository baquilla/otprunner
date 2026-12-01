"""Requests to the XDG desktop portal (org.freedesktop.portal.Desktop).

Portal methods answer through a ``Response`` signal on a request object, whose path is
known in advance from the caller's unique name and a ``handle_token``.
"""

from __future__ import annotations

import asyncio
import secrets

from dbus_fast import Message, MessageType, Variant

from .dbusutil import call

DEST = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"


class PortalTimeout(asyncio.TimeoutError):
    pass


async def request(
    bus, iface: str, member: str, sig: str, args: list, options: dict, timeout: float
) -> tuple[int, dict]:
    """Calls ``iface.member(*args, options)`` and waits for its Response: (code, results).

    ``sig`` is the full signature, options included. Code 0 is success, 1 cancelled by the user.
    """
    token = "otprunner" + secrets.token_hex(4)
    sender = bus.unique_name.lstrip(":").replace(".", "_")
    req_path = f"{PATH}/request/{sender}/{token}"
    fut: asyncio.Future = asyncio.get_running_loop().create_future()

    def handler(msg: Message):
        is_response = msg.message_type == MessageType.SIGNAL and msg.member == "Response"
        if is_response and msg.path == req_path and not fut.done():
            fut.set_result(msg.body)

    rule = f"type='signal',interface='org.freedesktop.portal.Request',member='Response',path='{req_path}'"
    await call(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", [rule])
    bus.add_message_handler(handler)
    try:
        await call(bus, DEST, PATH, iface, member, sig, [*args, {**options, "handle_token": Variant("s", token)}])
        code, results = await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        raise PortalTimeout(f"portal {member}: timed out") from None
    finally:
        bus.remove_message_handler(handler)
        await call(
            bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RemoveMatch", "s", [rule]
        )
    return code, results
