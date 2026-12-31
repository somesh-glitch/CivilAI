"""Canonical UUIDv7 generator for CivilAI entities."""

import os
import time
import uuid


def new_uuid7() -> uuid.UUID:
    """Generate a time-ordered RFC 9562 UUIDv7."""
    unix_ts_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    rand_bytes = bytearray(os.urandom(10))

    b = bytearray(16)
    b[0:6] = unix_ts_ms.to_bytes(6, byteorder="big")
    # Version 7 in high nibble of byte 6
    b[6] = 0x70 | (rand_bytes[0] & 0x0F)
    b[7] = rand_bytes[1]
    # Variant 10xx in top 2 bits of byte 8
    b[8] = 0x80 | (rand_bytes[2] & 0x3F)
    b[9:16] = rand_bytes[3:10]
    return uuid.UUID(bytes=bytes(b))
