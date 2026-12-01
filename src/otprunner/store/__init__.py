"""Secret stores. Each account is stored under a unique name chosen by the user."""

from __future__ import annotations

from ..i18n import _
from ..otpauth import Account
from .base import Store, StoreError, StoreUnavailable
from .memory import MemoryStore

__all__ = ["BACKENDS", "Account", "MemoryStore", "Store", "StoreError", "StoreUnavailable", "open_store"]

# Native KWallet first: it keeps everything in its own wallet folder. Its Secret Service
# bridge mixes the items into the "Secret Service" folder and treats "/" in the label
# as a folder separator.
BACKENDS = ("kwallet", "secretservice")


async def open_store(backend: str = "auto", app: str = "otprunner", bus=None) -> Store:
    """Open the first available backend (or the given one)."""
    from . import kwallet, secretservice

    impl = {"secretservice": secretservice.SecretServiceStore, "kwallet": kwallet.KWalletStore}
    order = BACKENDS if backend == "auto" else (backend,)
    reasons = []
    for name in order:
        if name not in impl:
            raise StoreError(
                _("unknown backend: {name} (valid: auto, {valid})").format(name=name, valid=", ".join(BACKENDS))
            )
        try:
            return await impl[name].open(app=app, bus=bus)
        except StoreUnavailable as e:
            reasons.append(f"{name}: {e}")
    raise StoreUnavailable(_("no keystore available:") + "\n  " + "\n  ".join(reasons))
