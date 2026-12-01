"""Optional configuration in ``$XDG_CONFIG_HOME/otprunner/config.toml``.

Example::

    backend = "auto"            # auto | secretservice | kwallet
    keywords = ["otp", "otpr"]  # KRunner keywords
    idle_timeout = 600          # idle seconds before the service quits (0 = never)
    show_codes = "selected"     # selected: only on the selected line | always | never
    on_select = "auto"          # auto | copy | type: what Enter does with the code (auto: type if possible)
    max_results = 7             # results returned: KRunner shares 15 among the runners that answer
    language = "es"             # UI language (default: the desktop's)
    camera = "/dev/video0"      # camera device (default: the scanner's)
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .i18n import _

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


SHOW_CODES = ("selected", "always", "never")
ON_SELECT = ("auto", "copy", "type")


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "otprunner" / "config.toml"


@dataclass
class Config:
    backend: str = "auto"
    keywords: list[str] = field(default_factory=lambda: ["otp", "otpr"])
    idle_timeout: float = 600
    show_codes: str = "selected"
    on_select: str = "auto"
    max_results: int = 7
    camera: str | None = None
    language: str | None = None


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    cfg = Config()
    try:
        data = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return cfg
    except (OSError, tomllib.TOMLDecodeError) as e:
        print("otprunner: " + _("ignoring {path}: {error}").format(path=path, error=e), file=sys.stderr)
        return cfg
    if isinstance(data.get("backend"), str):
        cfg.backend = data["backend"]
    kw = data.get("keywords")
    if isinstance(kw, list) and kw and all(isinstance(k, str) and k for k in kw):
        cfg.keywords = kw
    idle = data.get("idle_timeout")
    if isinstance(idle, (int, float)) and not isinstance(idle, bool) and idle >= 0:
        cfg.idle_timeout = idle
    show = data.get("show_codes")
    if show in SHOW_CODES:
        cfg.show_codes = show
    elif show is not None:
        print(
            "otprunner: "
            + _("invalid show_codes={value} (use {valid})").format(value=repr(show), valid=", ".join(SHOW_CODES)),
            file=sys.stderr,
        )
    on_select = data.get("on_select")
    if on_select in ON_SELECT:
        cfg.on_select = on_select
    elif on_select is not None:
        print(
            "otprunner: "
            + _("invalid on_select={value} (use {valid})").format(value=repr(on_select), valid=", ".join(ON_SELECT)),
            file=sys.stderr,
        )
    limit = data.get("max_results")
    if isinstance(limit, int) and not isinstance(limit, bool) and limit >= 3:
        cfg.max_results = limit
    if isinstance(data.get("camera"), str) and data["camera"]:
        cfg.camera = data["camera"]
    if isinstance(data.get("language"), str) and data["language"]:
        cfg.language = data["language"]
    return cfg
