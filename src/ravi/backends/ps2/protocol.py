"""P2 wire format. All multibyte fields are little endian."""

import struct
from enum import IntEnum

from ravi.integrity import crc16_ccitt

SYNC = b"\xa5\x5a"
VERSION = 1
MAX_DATA = 256
HEADER = struct.Struct("<BBHH")  # version, opcode/status, request ID, body length


class Op(IntEnum):
    IDENTIFY = 1
    READ = 2
    WRITE = 3
    SEAL = 4
    CALL = 5
    EXIT = 6
    MAP = 7
    TEST = 8
    RECOVER = 9
    EXTENDED_INFO = 10


class Status(IntEnum):
    OK = 0
    BAD_FRAME = 1
    RANGE = 2
    UNSEALED = 3
    UNSUPPORTED = 4
    FAILED = 5
    RESTORE_FAILED = 6
    OUTPUT = 0x80


class ProtocolError(ValueError):
    pass


def frame(code, request, body=b""):
    if len(body) > MAX_DATA or not 1 <= request <= 65535:
        raise ValueError("Invalid frame length or request ID")
    data = HEADER.pack(VERSION, code, request, len(body)) + body
    return SYNC + data + struct.pack("<H", crc16_ccitt(data))


def decode(data):
    if len(data) < 10 or data[:2] != SYNC:
        raise ProtocolError("Missing P2 frame")
    version, code, request, length = HEADER.unpack_from(data, 2)
    if (
        version != VERSION
        or not request
        or length > MAX_DATA
        or len(data) != length + 10
    ):
        raise ProtocolError("Invalid P2 header")
    if crc16_ccitt(data[2:-2]) != struct.unpack_from("<H", data, len(data) - 2)[0]:
        raise ProtocolError("P2 CRC mismatch")
    return code, request, data[8:-2]
