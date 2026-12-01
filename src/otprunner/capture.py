"""Getting OTP URIs from a screenshot or the clipboard.

Capture: spectacle (region) → XDG Screenshot portal (interactive; works on Wayland) →
gnome-screenshot → maim. The images hold secrets: they are written to
``$XDG_RUNTIME_DIR/otprunner`` (tmpfs, 0700) and always deleted, including the one
the portal saved wherever it chose.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dbus_fast import Variant

from . import portal, proc, session
from .dbusutil import DBusCallError, call, name_available
from .i18n import _

log = logging.getLogger(__name__)

CAPTURE_TIMEOUT = 180  # the user has to select the area


class CaptureError(RuntimeError):
    pass


class CaptureCancelled(CaptureError):
    pass


class NoQRFound(CaptureError):
    pass


def private_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    d = Path(base) / "otprunner"
    d.mkdir(mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return d


# --- decoding ------------------------------------------------------------------
def decode_qr(path: Path) -> list[str]:
    """Texts of all the QR codes in the image."""
    import zxingcpp
    from PIL import Image

    with Image.open(path) as img:
        img.load()
        results = zxingcpp.read_barcodes(img)
        if not results:  # small or low-contrast QR codes: try upscaled and in grayscale
            big = img.convert("L").resize((img.width * 2, img.height * 2))
            results = zxingcpp.read_barcodes(big)
    return [r.text for r in results if r.text]


# --- capture ------------------------------------------------------------------
async def _run(cmd: list[str], timeout: float = CAPTURE_TIMEOUT) -> int:
    try:
        r = await proc.run(cmd, timeout)
    except proc.ProcTimeout:
        raise CaptureError(_("{tool}: timed out").format(tool=cmd[0])) from None
    if r.rc:
        log.debug("%s rc=%s: %s", cmd[0], r.rc, r.error)
    return r.rc


def _x11() -> bool:
    return session.detect().x11 is True


async def _portal(bus, out: Path) -> Path:
    """Interactive org.freedesktop.portal.Screenshot. Returns the path the portal chose."""
    try:
        code, results = await portal.request(
            bus,
            "org.freedesktop.portal.Screenshot",
            "Screenshot",
            "sa{sv}",
            [""],
            {"interactive": Variant("b", True)},
            CAPTURE_TIMEOUT,
        )
    except portal.PortalTimeout:
        raise CaptureError(_("{tool}: timed out").format(tool="portal")) from None
    if code == 1:
        raise CaptureCancelled("cancelled")
    if code != 0 or "uri" not in results:
        raise CaptureError(_("the portal returned no screenshot (code {code})").format(code=code))
    parts = urlsplit(results["uri"].value)
    return Path(unquote(parts.path))


async def providers(bus) -> list[str]:
    out = []
    if shutil.which("spectacle"):
        out.append("spectacle")
    if bus is not None and await name_available(bus, "org.freedesktop.portal.Desktop"):
        out.append("portal")
    if _x11() and shutil.which("gnome-screenshot"):
        out.append("gnome-screenshot")
    if _x11() and shutil.which("maim"):
        out.append("maim")
    return out


async def screenshot(bus, provider: str, out: Path) -> Path:
    """Capture an area chosen by the user. Returns the image path."""
    if provider == "portal":
        return await _portal(bus, out)
    cmd = {
        "spectacle": ["spectacle", "-b", "-n", "-r", "-o", str(out)],
        "gnome-screenshot": ["gnome-screenshot", "-a", "-f", str(out)],
        "maim": ["maim", "-s", str(out)],
    }[provider]
    rc = await _run(cmd)
    if not out.exists() or out.stat().st_size == 0:
        raise (
            CaptureCancelled("cancelled")
            if rc in (0, 1)
            else CaptureError(_("{tool}: exit code {rc}").format(tool=provider, rc=rc))
        )
    return out


async def from_screen(bus, delay: float = 0.4) -> list[str]:
    """Ask the user for a screen area and return the texts of any QR codes in it."""
    provs = await providers(bus)
    if not provs:
        raise CaptureError(_("no screen capture tool: install spectacle or xdg-desktop-portal"))
    await asyncio.sleep(delay)  # let KRunner finish closing
    out = private_dir() / f"capture-{secrets.token_hex(6)}.png"
    errors = []
    for prov in provs:
        img = None
        try:
            img = await screenshot(bus, prov, out)
            texts = await asyncio.get_running_loop().run_in_executor(None, decode_qr, img)
            if not texts:
                raise NoQRFound(_("no QR code detected in the captured area"))
            return texts
        except (CaptureCancelled, NoQRFound):
            raise
        except CaptureError as e:
            errors.append(f"{prov}: {e}")
        except (OSError, DBusCallError) as e:
            errors.append(f"{prov}: {e}")
        finally:
            for p in {out, img} - {None}:
                try:
                    p.unlink(missing_ok=True)
                except OSError as e:
                    log.warning("could not delete %s: %s", p, e)
    raise CaptureError("; ".join(errors))


# --- clipboard -----------------------------------------------------------------
async def _read_cmd(cmd: list[str]) -> bytes | None:
    if not shutil.which(cmd[0]):
        return None
    try:
        r = await proc.run(cmd, 5)
    except (OSError, proc.ProcTimeout):
        return None
    return r.out if r.rc == 0 and r.out else None


async def clipboard_text(bus) -> str:
    # The real clipboard first: Klipper only has its history, which skips text marked as
    # secret (password managers) and would then return an older entry.
    for cmd in (["wl-paste", "-n", "-t", "text"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-bo"]):
        if cmd[0] == "wl-paste" and not os.environ.get("WAYLAND_DISPLAY"):
            continue
        data = await _read_cmd(cmd)
        if data:
            return data.decode(errors="replace")
    if bus is not None:
        try:
            if await name_available(bus, "org.kde.klipper"):
                (txt,) = await call(
                    bus, "org.kde.klipper", "/klipper", "org.kde.klipper.klipper", "getClipboardContents"
                )
                return txt
        except DBusCallError:
            pass
    return ""


async def clipboard_image_qr() -> list[str]:
    """QR codes from an image copied to the clipboard (e.g. "copy image" in the browser)."""
    cmds = []
    if os.environ.get("WAYLAND_DISPLAY"):
        cmds.append(["wl-paste", "-t", "image/png"])
    if os.environ.get("DISPLAY"):
        cmds.append(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"])
    for cmd in cmds:
        data = await _read_cmd(cmd)
        if not data:
            continue
        path = private_dir() / f"clip-{secrets.token_hex(6)}.png"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            return await asyncio.get_running_loop().run_in_executor(None, decode_qr, path)
        except OSError:
            continue
        finally:
            path.unlink(missing_ok=True)
    return []
