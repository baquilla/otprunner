"""What kind of desktop session this is: X11 or Wayland, KDE or not, Plasma 6."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Session:
    """None means unknown (e.g. run over ssh, outside the desktop session)."""

    wayland: bool | None
    kde: bool | None
    plasma6: bool = False

    @property
    def x11(self) -> bool | None:
        return None if self.wayland is None else not self.wayland

    @property
    def known(self) -> bool:
        return self.wayland is not None and self.kde is not None


def detect() -> Session:
    kind = os.environ.get("XDG_SESSION_TYPE", "")
    wayland = {"wayland": True, "x11": False}.get(kind)
    if wayland is None and os.environ.get("WAYLAND_DISPLAY"):
        wayland = True
    elif wayland is None and os.environ.get("DISPLAY"):
        wayland = False
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    version = os.environ.get("KDE_SESSION_VERSION", "")
    kde = ("KDE" in desktop.upper().split(":") or bool(version)) if desktop else None
    plasma6 = bool(kde) and version.isdigit() and int(version) >= 6
    return Session(wayland, kde, plasma6)
