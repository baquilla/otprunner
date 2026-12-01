"""Native KWallet backend (org.kde.kwalletd5/6), for KDE without Secret Service (KF < 5.97).

Accounts are stored as "passwords" in the ``<app>`` folder of the network wallet.
"""

from __future__ import annotations

import asyncio

from ..dbusutil import DBusCallError, call, name_available, session_bus
from ..i18n import _
from .base import Store, StoreError, StoreUnavailable

IFACE = "org.kde.KWallet"
DEFAULT_WALLET = "kdewallet"
DAEMONS = (("org.kde.kwalletd6", "/modules/kwalletd6"), ("org.kde.kwalletd5", "/modules/kwalletd5"))


class KWalletStore(Store):
    backend = "kwallet"

    def __init__(self, bus, app: str, owns_bus: bool, dest: str, path: str) -> None:
        self.bus, self.app, self._owns_bus = bus, app, owns_bus
        self.dest, self.path = dest, path
        self.folder = app
        self.wallet = ""
        self.handle = -1

    @classmethod
    async def open(cls, app: str = "otprunner", bus=None) -> KWalletStore:
        owns = bus is None
        bus = bus or await session_bus()
        try:
            for dest, path in DAEMONS:
                if await name_available(bus, dest):
                    self = cls(bus, app, owns, dest, path)
                    self.wallet = await self._wallet_name()
                    return self
            raise StoreUnavailable(_("kwalletd is not on the session bus"))
        except DBusCallError as e:
            if owns:
                bus.disconnect()
            raise StoreUnavailable(str(e)) from None
        except BaseException:
            if owns:
                bus.disconnect()
            raise

    async def _wallet_name(self) -> str:
        """The network wallet's name. With no wallet yet, kwalletd6 6.29 fails to answer it
        ("Failed to query default collection"): then use the local one, or KWallet's default,
        so that opening it shows the setup wizard."""
        for member in ("networkWallet", "localWallet"):
            try:
                (name,) = await self._call(member)
                if name:
                    return name
            except DBusCallError:
                continue
        return DEFAULT_WALLET

    async def _call(self, member: str, sig: str = "", body=None):
        return await call(self.bus, self.dest, self.path, IFACE, member, sig, body)

    async def describe(self) -> str:
        return _("native KWallet ({service}), wallet “{wallet}”, folder “{folder}”").format(
            service=self.dest, wallet=self.wallet, folder=self.folder
        )

    async def close(self) -> None:
        if self._owns_bus:
            self.bus.disconnect()

    async def _open(self) -> int:
        if self.handle >= 0:
            (ok,) = await self._call("isOpen", "i", [self.handle])
            if ok:
                return self.handle
        # May show the password dialog; dbus-fast waits without a timeout.
        (existed,) = await self._call("wallets")
        (self.handle,) = await self._call("open", "sxs", [self.wallet, 0, self.app])
        if self.handle < 0 and self.wallet not in existed:
            # A new user: the open showed KWallet's first-run wizard, and kwalletd6 answers it
            # with a failure even when the wallet was created. Open it again once it exists.
            self.handle = await self._open_new()
        if self.handle < 0:
            raise StoreError(_("could not open the wallet (cancelled?)"))
        (has,) = await self._call("hasFolder", "iss", [self.handle, self.folder, self.app])
        if not has:
            await self._call("createFolder", "iss", [self.handle, self.folder, self.app])
        return self.handle

    async def _open_new(self, tries: int = 10) -> int:
        for _try in range(tries):
            (wallets,) = await self._call("wallets")
            if self.wallet in wallets:
                (handle,) = await self._call("open", "sxs", [self.wallet, 0, self.app])
                if handle >= 0:
                    return handle
            await asyncio.sleep(0.5)
        return -1

    async def _load(self) -> dict[str, str]:
        # One readPassword per entry: kwalletd6 (KF 6.24) returns nothing from readPasswordList.
        h = await self._open()
        (names,) = await self._call("entryList", "iss", [h, self.folder, self.app])
        out = {}
        for name in names:
            (uri,) = await self._call("readPassword", "isss", [h, self.folder, name, self.app])
            if uri:
                out[name] = uri
        return out

    async def _write(self, name: str, uri: str) -> None:
        h = await self._open()
        (rc,) = await self._call("writePassword", "issss", [h, self.folder, name, uri, self.app])
        if rc != 0:
            raise StoreError(_("KWallet writePassword returned {rc}").format(rc=rc))

    async def _remove(self, name: str) -> bool:
        h = await self._open()
        (has,) = await self._call("hasEntry", "isss", [h, self.folder, name, self.app])
        if not has:
            return False
        (rc,) = await self._call("removeEntry", "isss", [h, self.folder, name, self.app])
        return rc == 0
