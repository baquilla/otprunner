"""Fake accounts for demos and screenshots (``otprunner serve --demo``)."""

from __future__ import annotations

import secrets

from .otpauth import Account
from .store import MemoryStore

ACCOUNTS = (
    ("GitHub", "alice"),
    ("GitLab", "alice"),
    ("Google", "alice@example.com"),
    ("Proton", "alice@proton.me"),
    ("Amazon", "alice@example.com"),
    ("AWS", "alice (root)"),
    ("Cloudflare", "alice@example.com"),
    ("Dropbox", "alice@example.com"),
    ("Mastodon", "@alice@fosstodon.org"),
    ("Nextcloud", "alice"),
    ("PayPal", "alice@example.com"),
    ("Bitwarden", "alice@example.com"),
    ("Discord", "alice#4242"),
    ("DigitalOcean", "alice@example.com"),
)


def store() -> MemoryStore:
    """In-memory store with random secrets: none of this exists outside the process."""
    s = MemoryStore()
    for issuer, name in ACCOUNTS:
        acc = Account(secret=secrets.token_bytes(20), name=name, issuer=issuer)
        s.data[acc.label] = acc.to_uri()
    return s
