#!/usr/bin/env python3
"""Dump the structure of ``otpauth-migration://`` URIs without showing secrets.

Useful to compare a Google Authenticator export with the one OTPRunner generates:
it shows each protobuf field (number, wire type and value or length). Secrets are never
shown; names and issuers only with ``--names``.

    zbarcam --raw -1 /dev/video0 | scripts/migration-dump.py
    scripts/migration-dump.py 'otpauth-migration://offline?data=…'
"""

from __future__ import annotations

import base64
import sys
from urllib.parse import parse_qs, urlsplit

TOP = {1: "otp_parameters", 2: "version", 3: "batch_size", 4: "batch_index", 5: "batch_id"}
OTP = {1: "secret", 2: "name", 3: "issuer", 4: "algorithm", 5: "digits", 6: "type", 7: "counter"}


def varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i


def fields(b: bytes):
    i = 0
    while i < len(b):
        key, i = varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = varint(b, i)
            yield num, wt, v, i
        elif wt == 2:
            n, i = varint(b, i)
            yield num, wt, b[i : i + n], i
            i += n
        elif wt == 1:
            yield num, wt, b[i : i + 8], i
            i += 8
        elif wt == 5:
            yield num, wt, b[i : i + 4], i
            i += 4
        else:
            raise ValueError(f"wire type {wt} at byte {i}")


def dump(uri: str, names: bool) -> None:
    q = parse_qs(urlsplit(uri.strip()).query)
    raw = q["data"][0]
    print(
        f"URI: {len(uri.strip())} characters; data base64: {len(raw)} (padding {'yes' if raw.endswith('=') else 'no'}, "
        f"'+' {'yes' if '+' in raw else 'no'}, '%' in the URI {'yes' if '%' in uri else 'no'})"
    )
    payload = base64.b64decode(raw + "=" * (-len(raw) % 4))
    print(f"payload: {len(payload)} bytes")
    for num, wt, v, _pos in fields(payload):
        label = TOP.get(num, f"field {num}?")
        if num == 1 and wt == 2:
            print(f"  [{num}] {label} ({len(v)} bytes)")
            for n2, wt2, v2, _p2 in fields(v):
                l2 = OTP.get(n2, f"field {n2}?")
                if wt2 == 0:
                    print(f"      [{n2}] {l2} = {v2}")
                elif n2 in (2, 3) and names:
                    print(f"      [{n2}] {l2} = {v2.decode('utf-8', 'replace')!r}")
                elif n2 not in OTP and wt2 == 2:
                    # Unknown field: its structure, in case it is a nested message (no values).
                    try:
                        inner = ", ".join(
                            f"[{a}] wt{b}" + (f"={c}" if b == 0 else f" {len(c)}B") for a, b, c, _ in fields(v2)
                        )
                    except (ValueError, IndexError):
                        inner = "not protobuf"
                    print(f"      [{n2}] {l2}: {len(v2)} bytes (wt {wt2}): {inner}")
                else:
                    print(f"      [{n2}] {l2}: {len(v2)} bytes (wt {wt2})")
        else:
            shown = v if wt == 0 else f"{len(v)} bytes (wt {wt})"
            print(f"  [{num}] {label} = {shown}")


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--names"]
    names = "--names" in sys.argv
    uris = args or [line for line in sys.stdin if "otpauth-migration" in line]
    for uri in uris:
        uri = uri.strip()
        if uri.startswith("QR-Code:"):
            uri = uri[len("QR-Code:") :]
        dump(uri, names)
        print()


if __name__ == "__main__":
    main()
