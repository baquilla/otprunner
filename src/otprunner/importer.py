"""Extracts accounts from free text (otpauth:// and otpauth-migration://) and adds them to the store."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import migration
from .i18n import _
from .otpauth import Account, OtpError
from .store import Store

_URI_RE = re.compile(r"otpauth(?:-migration)?://[^\s\"'<>]+", re.IGNORECASE)


@dataclass
class Parsed:
    accounts: list[Account] = field(default_factory=list)
    batches: list[migration.Batch] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def parse_text(text: str) -> Parsed:
    """Finds every OTP URI in ``text``. Errors do not abort the rest."""
    out = Parsed()
    for uri in _URI_RE.findall(text):
        try:
            if migration.is_migration_uri(uri):
                batch = migration.decode(uri)
                out.batches.append(batch)
                out.accounts.extend(batch.accounts)
            else:
                out.accounts.append(Account.from_uri(uri))
        except OtpError as e:
            out.errors.append(f"{uri[:40]}…: {e}")
    return out


@dataclass
class ImportResult:
    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # same secret and same URI already present
    updated: list[str] = field(default_factory=list)  # same secret: URI replaced, name kept
    renamed: list[tuple[str, str]] = field(default_factory=list)  # (wanted, assigned)


def _unique(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    n = 2
    while f"{name} ({n})" in taken:
        n += 1
    return f"{name} ({n})"


async def import_accounts(store: Store, accounts: list[Account], name: str | None = None) -> ImportResult:
    """Adds ``accounts`` to the store.

    - If an account with the same secret already exists, it keeps its name and its URI is
      replaced by the incoming one (or skipped if identical).
    - If the name is taken by another account, a " (n)" suffix is added.
    - ``name`` is only used when there is a single account.
    """
    if name and len(accounts) != 1:
        name = None
    existing = await store.all()
    by_secret = {a.secret: (n, a) for n, a in existing.items()}
    taken = set(existing)
    res = ImportResult()
    for acc in accounts:
        if acc.secret in by_secret:
            old_name, old = by_secret[acc.secret]
            if acc.to_uri() == old.to_uri():
                res.skipped.append(old_name)
            else:
                await store.put(old_name, acc, replace=True)
                by_secret[acc.secret] = (old_name, acc)
                res.updated.append(old_name)
            continue
        wanted = (name or acc.label or _("unnamed")).strip()
        final = _unique(wanted, taken)
        await store.put(final, acc)
        taken.add(final)
        by_secret[acc.secret] = (final, acc)
        res.added.append(final)
        if final != wanted:
            res.renamed.append((wanted, final))
    return res
