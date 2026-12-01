"""Install over the unchanged BASIC receiver, retaining its far-call context."""

import time

from .host import Monitor


def exact(transport, length, timeout=10):
    deadline = time.monotonic() + timeout
    result = bytearray()
    while len(result) < length:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Bootstrap response incomplete; do not retry blindly")
        result.extend(transport.read(length - len(result), left))
    return bytes(result)


def legacy_upload(transport, payload, execute=True):
    if not 1 <= len(payload) <= 1024:
        raise ValueError("Legacy payload must be 1..1024 bytes")
    for value in payload.ljust(1024, b"\0"):
        byte = bytes([value])
        transport.write(byte)
        if exact(transport, 1) != byte:
            raise ValueError("Legacy RAM echo differs; execution withheld")
    time.sleep(0.05)
    transport.write(b"G" if execute else b"R")


def install(transport, bootstrap, image):
    legacy_upload(transport, bootstrap)
    if exact(transport, 4) != b"LDR1":
        raise ValueError("Bootstrap refused or unexpected response")
    for value in image:
        byte = bytes([value])
        transport.write(byte)
        if exact(transport, 1) != byte:
            raise ValueError("Monitor RAM echo differs; stop transfer")
    if exact(transport, 4) != b"RDY1":
        raise ValueError("Monitor CRC verification failed; no commands sent")
    monitor = Monitor(transport)
    if not monitor.identify().startswith(b"P2\x01"):
        raise ValueError("Unexpected monitor identity")
    return monitor
