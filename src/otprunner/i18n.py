"""Translations with gettext. The source language is English; catalogs live in ``locale/``.

We do not use gettext's default selection: with ``LANGUAGE=en_US:es`` it would look for an
"en" catalog, not find it and fall back to Spanish even though the user prefers English.
Here the first language in the list that is English or has a catalog wins.
"""

from __future__ import annotations

import gettext
import os
from importlib.resources import files

DOMAIN = "otprunner"

_tr: gettext.NullTranslations | None = None


def localedir() -> str:
    return str(files("otprunner") / "locale")


def available() -> list[str]:
    """Languages with a compiled catalog (besides English, the source language)."""
    base = files("otprunner") / "locale"
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if (d / "LC_MESSAGES" / f"{DOMAIN}.mo").is_file())


def _preferred() -> list[str]:
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var)
        if value:
            return [lang for lang in value.split(":") if lang]
    return []


def translation_for(language: str | None) -> gettext.NullTranslations:
    langs = [language] if language else _preferred()
    for lang in langs:
        code = lang.split(".")[0].split("@")[0]
        if code in ("C", "POSIX") or code == "en" or code.startswith("en_"):
            break
        t = gettext.translation(DOMAIN, localedir(), languages=[code], fallback=True)
        if type(t) is not gettext.NullTranslations:
            return t
    return gettext.NullTranslations()


def setup(language: str | None = None) -> None:
    """Sets the language (None = the environment's). Call after reading the config."""
    global _tr
    _tr = translation_for(language)


def _translations() -> gettext.NullTranslations:
    if _tr is None:
        setup()
    return _tr


def _(message: str) -> str:
    return _translations().gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    return _translations().ngettext(singular, plural, n)


def N_(message: str) -> str:
    """Marks a string for extraction without translating it yet (it is translated where used)."""
    return message
