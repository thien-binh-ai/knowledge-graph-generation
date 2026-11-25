import os
import time
import uuid


def new_id() -> str:
    """UUIDv7 (RFC 9562, D3) as a string: 48-bit ms timestamp + random, so ids sort by creation time."""
    # shortcut: hand-rolled because uuid.uuid7 needs Python 3.14; switch to it when we upgrade.
    value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10))
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0b11 << 62)) | (0b10 << 62)  # RFC variant
    return str(uuid.UUID(int=value))
