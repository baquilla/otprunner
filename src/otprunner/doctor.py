"""Environment diagnosis: which keystores and tools are present and which would be used."""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import sys
from dataclasses import dataclass, field

from . import APP_NAME, __version__, camera, config, i18n, keyboard, session
from .dbusutil import NoSessionBus, name_available, session_bus
from .i18n import _
from .session import Session
from .store import BACKENDS, StoreUnavailable, kwallet, secretservice

OK, NO, WARN = "✔", "✘", "!"
GREEN, ORANGE, RED = "🟢", "🟠", "🔴"  # works · works, can be improved · must be fixed


def i18n_status() -> str:
    t = i18n._translations()
    lang = (t.info().get("language") or "?") if type(t).__name__ != "NullTranslations" else "en"
    return _("{current} (available: {langs})").format(current=lang, langs=", ".join(["en", *i18n.available()]))


def _env() -> list[tuple[str, str]]:
    return [
        (APP_NAME, __version__),
        ("Python", f"{platform.python_version()} ({sys.executable})"),
        (_("Session"), os.environ.get("XDG_SESSION_TYPE", "?")),
        (_("Desktop"), os.environ.get("XDG_CURRENT_DESKTOP", "?")),
        ("Plasma", os.environ.get("KDE_SESSION_VERSION", _("no"))),
        (
            _("Config"),
            str(config.config_path()) + ("" if config.config_path().exists() else " " + _("(missing, using defaults)")),
        ),
        (_("Language"), i18n_status()),
    ]


def _maybe(flag: bool | None) -> bool:
    """Show an option that applies when ``flag`` is true, or when the session is unknown."""
    return flag is not False


@dataclass
class Section:
    title: str
    status: str = GREEN
    items: list[tuple[bool | None, str, str]] = field(default_factory=list)  # (ok, name, note); None: info
    hints: list[str] = field(default_factory=list)
    in_use: int | None = None  # index of the item marked "in use"

    def add(self, ok: bool | None, name: str, note: str = "") -> None:
        self.items.append((ok, name, note))

    def options(self, opts: list[tuple[str, bool]], status: str, hint: str) -> None:
        """Alternatives where one is enough: marks the first that works, or ``status`` if none."""
        for name, ok in opts:
            self.add(ok, name)
        first = next((i for i, (_n, ok) in enumerate(opts) if ok), None)
        if first is None:
            self.worse(status, hint)
        elif len(opts) > 1:
            self.in_use = first

    def worse(self, status: str, hint: str = "") -> None:
        order = (GREEN, ORANGE, RED)
        if order.index(status) > order.index(self.status):
            self.status = status
        if hint:
            self.hints.append(hint)

    def render(self) -> list[str]:
        lines = [f"{self.status} {self.title}"]
        width = max((len(n) for _ok, n, note in self.items if note), default=0)
        for i, (ok, name, note) in enumerate(self.items):
            mark = "  ← " + _("in use") if i == self.in_use else ""
            sign = "·" if ok is None else OK if ok else NO
            text = f"{name:{width}}  {note}" if note else name
            lines.append(f"     {sign} {text}{mark}")
        lines += [f"     {WARN} {h}" for h in self.hints]
        return lines


def tool_sections(ctx: Session, has_bin, has_dbus: dict[str, bool], cam_devices: list[str], cam_readers: list[str]):
    """The sections about desktop tools, with only the options that apply to ``ctx``."""
    out = []

    if _maybe(ctx.kde):
        sec = Section("KRunner")
        krunner = [("org.kde.krunner (DBus)", has_dbus["org.kde.krunner"])]
        sec.options(krunner, RED, _("KRunner is not running (KDE Plasma only)"))
        out.append(sec)

    # Clipboard: copying needs one option; reading everything (QR images, text that Klipper
    # does not keep) needs wl-paste on Wayland or xclip on X11. Each option says what it does.
    sec = Section(_("Clipboard"))
    klipper = has_dbus["org.kde.klipper"]
    if _maybe(ctx.kde):
        sec.add(klipper, "Klipper (DBus)", _("copies; reads text it keeps"))
    copier, full_reader = klipper, False
    if _maybe(ctx.wayland):
        wl = has_bin("wl-copy") and has_bin("wl-paste")
        sec.add(wl, "wl-clipboard", _("copies and reads everything"))
        full_reader |= wl
        copier |= wl
    if _maybe(ctx.x11):
        xclip, xsel = has_bin("xclip"), has_bin("xsel")
        sec.add(xclip, "xclip", _("copies and reads everything"))
        sec.add(xsel, "xsel", _("copies; reads text"))
        full_reader |= xclip
        copier |= xclip or xsel
    if not copier:
        sec.worse(RED, _("nothing can copy to the clipboard: install wl-clipboard (Wayland) or xclip (X11)"))
    elif not full_reader:
        if ctx.wayland:
            pkg = "wl-clipboard"
        elif ctx.x11:
            pkg = "xclip"
        else:
            pkg = _("wl-clipboard (Wayland) or xclip (X11)")
        sec.worse(ORANGE, _("install {package} to read QR images and text from password managers").format(package=pkg))
    out.append(sec)

    sec = Section(_("Typing codes"))
    if ctx.wayland and ctx.plasma6:
        ok = has_dbus["org.kde.KWin"] and has_dbus["org.freedesktop.portal.Desktop"]
        if keyboard.token_path().exists():
            note = _("permission granted")
        else:
            note = _("asks for permission the first time")
        sec.add(ok, _("KWin + Remote Desktop portal"), note if ok else "")
        if not ok:
            sec.worse(ORANGE, _("install xdg-desktop-portal-kde: without it, Enter copies the code"))
    elif ctx.wayland:
        sec.add(None, "Wayland", _("typing needs Plasma 6: Enter copies the code"))
    else:
        ok = has_bin("xdotool") and has_bin("xprop")
        sec.add(ok, "xdotool + xprop")
        if not ok and ctx.x11:  # unknown session: it may be Wayland, where this does not apply
            sec.worse(ORANGE, keyboard.install_hint())
    out.append(sec)

    sec = Section(_("Screen capture"))
    opts = [("spectacle", has_bin("spectacle"))] if _maybe(ctx.kde) else []
    opts.append((_("XDG Screenshot portal"), has_dbus["org.freedesktop.portal.Desktop"]))
    if ctx.kde is not True and _maybe(ctx.x11):
        opts += [("gnome-screenshot", has_bin("gnome-screenshot")), ("maim", has_bin("maim"))]
    sec.options(opts, RED, _("install xdg-desktop-portal-kde/-gnome or spectacle"))
    out.append(sec)

    devices = ", ".join(cam_devices) or _("no /dev/video* devices")
    sec = Section(_("Camera ({devices})").format(devices=devices))
    # Only worth fixing with a camera: without one, a missing reader is no problem.
    sec.options(
        [("zbarcam", "zbarcam" in cam_readers), ("opencv", "opencv" in cam_readers)],
        ORANGE if cam_devices else GREEN,
        camera.install_hint() if cam_devices else "",
    )
    out.append(sec)

    sec = Section(_("Dialogs"))
    opts = [("kdialog", has_bin("kdialog"))] if _maybe(ctx.kde) else []
    if ctx.kde is not True:
        opts.append(("zenity", has_bin("zenity")))
    sec.options(opts, RED, _("install kdialog or zenity"))
    out.append(sec)

    sec = Section(_("Notifications"))
    sec.options(
        [("org.freedesktop.Notifications", has_dbus["org.freedesktop.Notifications"])],
        ORANGE,
        _("without notifications, errors only go to the journal"),
    )
    out.append(sec)
    return out


async def run() -> int:
    cfg = config.load()
    ctx = session.detect()
    for k, v in _env():
        print(f"{k:14} {v}")
    if not ctx.known:
        print(WARN + " " + _("not run from a desktop session: showing every option"))
    print()

    try:
        bus = await session_bus()
    except NoSessionBus as e:
        print(f"{RED} {e}")
        return 1
    try:
        sections = []

        sec = Section(_("Keystore (backend = {backend})").format(backend=cfg.backend))
        impl = {"secretservice": secretservice.SecretServiceStore, "kwallet": kwallet.KWalletStore}  # order: BACKENDS
        chosen = None
        for name in BACKENDS:
            try:
                st = await impl[name].open(bus=bus)
                desc = await st.describe()
                await st.close()
                if chosen is None and cfg.backend in ("auto", name):
                    chosen, sec.in_use = name, len(sec.items)
                sec.add(True, name, desc)
            except StoreUnavailable as e:
                sec.add(False, name, str(e))
        if chosen is None:
            sec.worse(RED, _("no usable keystore: install/enable KWallet, GNOME Keyring or KeePassXC"))
        sections.append(sec)

        from . import install

        sec = Section(_("Installation"))
        for key, path in install.paths().items():
            sec.add(path.exists(), key, str(path))
            if not path.exists():
                sec.worse(RED if key in ("runner", "dbus") else ORANGE)
        if sec.status != GREEN:
            sec.hints.append(_("run “otprunner install” to register the runner"))
        sections.append(sec)

        names = (
            "org.kde.KWin",
            "org.kde.krunner",
            "org.kde.klipper",
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.Notifications",
        )
        has_dbus = dict(zip(names, await asyncio.gather(*(name_available(bus, n) for n in names)), strict=True))
        sections += tool_sections(
            ctx, lambda b: shutil.which(b) is not None, has_dbus, camera.devices(), camera.providers()
        )

        for sec in sections:
            print("\n".join(sec.render()))
        todo = [s.title for s in sections if s.status != GREEN]
        print()
        if todo:
            print(WARN + " " + _("To review: {sections}").format(sections=", ".join(todo)))
        else:
            print(GREEN + " " + _("Everything is in order."))
        return 1 if any(s.status == RED for s in sections) else 0
    finally:
        bus.disconnect()
