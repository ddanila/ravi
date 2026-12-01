"""Serialized PS/2 monitor transactions; never replay an uncertain operation."""

import struct
import time

from .protocol import HEADER, MAX_DATA, Op, ProtocolError, Status, decode, frame

PAYLOAD_BASE = 0x70000
PAYLOAD_LIMIT = 60 * 1024


class Monitor:
    def __init__(self, transport, timeout=10):
        self.transport = transport
        self.timeout = timeout
        self.request_id = 0
        self.uncertain = False
        self.closed = False
        self.recovery_required = False

    def _read(self, count, deadline):
        data = bytearray()
        while len(data) < count:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("P2 response incomplete; execution is not retried")
            data.extend(self.transport.read(count - len(data), remaining))
        return bytes(data)

    def command(self, op, body=b"", *, timeout=None):
        if self.closed or self.uncertain:
            raise ProtocolError("Session closed or uncertain; no implicit recovery")
        if self.recovery_required and op not in (Op.IDENTIFY, Op.RECOVER):
            raise ProtocolError(
                "Target retains a restoration failure; explicit recovery required"
            )
        if self.request_id >= 65535 or (self.request_id == 65534 and op != Op.EXIT):
            raise ProtocolError("Request IDs exhausted; final ID is reserved for exit")
        self.request_id += 1
        packet = frame(op, self.request_id, body)
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        output = bytearray()
        try:
            self.transport.write(packet)
            while True:
                head = self._read(8, deadline)
                length = HEADER.unpack_from(head, 2)[3]
                if length > MAX_DATA:
                    raise ProtocolError("Oversized response")
                status, request, data = decode(head + self._read(length + 2, deadline))
                if request != self.request_id:
                    raise ProtocolError("Unexpected/stale request ID")
                if status == Status.OUTPUT:
                    if op != Op.CALL or len(output) + len(data) > 1024 * 1024:
                        raise ProtocolError("Unexpected or excessive diagnostic output")
                    output.extend(data)
                    continue
                if status == Status.RESTORE_FAILED:
                    self.recovery_required = True
                if status != Status.OK:
                    raise RemoteError(status, data)
                if op == Op.RECOVER:
                    self.recovery_required = False
                if op == Op.EXIT:
                    self.closed = True
                return bytes(output) if op == Op.CALL else data
        except RemoteError:
            raise
        except Exception:
            self.uncertain = True
            raise

    def resynchronize(self):
        """Explicit, read-only recovery. Never replay the uncertain operation."""
        if self.closed:
            raise ProtocolError("Session closed")
        # Allow a partial target frame to expire, then discard stale traffic.
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.transport.read(4096, min(0.1, deadline - time.monotonic()))
        self.uncertain = False
        try:
            identity = self.identify()
            if not identity.startswith(b"P2\x01"):
                raise ProtocolError("Unexpected monitor identity")
            return identity
        except Exception:
            self.uncertain = True
            raise

    def extended_info(self):
        data = self.command(Op.EXTENDED_INFO)
        if len(data) != 8:
            raise ProtocolError("Invalid extended-memory report")
        end, e0, e1, kib = struct.unpack("<IBBH", data)
        return {"end_exclusive": end, "port_e0": e0, "port_e1": e1, "bios_kib": kib}

    def recover(self, backup=1):
        if backup not in (1, 2):
            raise ValueError("Select backup 1 or 2 explicitly")
        return self.command(Op.RECOVER, bytes([backup]))

    def identify(self):
        return self.command(Op.IDENTIFY)

    def read(self, address, length):
        self._range(address, length)
        result = bytearray()
        while len(result) < length:
            count = min(MAX_DATA, length - len(result))
            data = self.command(
                Op.READ, struct.pack("<IH", address + len(result), count)
            )
            if len(data) != count:
                self.uncertain = True
                raise ProtocolError("Short memory response")
            result.extend(data)
        return bytes(result)

    @staticmethod
    def _range(address, length):
        if length < 0 or address < 0 or address + length > 0x100000000:
            raise ValueError("Invalid physical range")

    def write(self, address, data):
        self._range(address, len(data))
        for offset in range(0, len(data), MAX_DATA - 4):
            self.command(
                Op.WRITE,
                struct.pack("<I", address + offset)
                + data[offset : offset + MAX_DATA - 4],
            )

    def upload(self, payload):
        from ravi.integrity import crc16_ccitt

        if not 1 <= len(payload) <= PAYLOAD_LIMIT:
            raise ValueError("Payload must contain 1..61440 bytes")
        self.write(PAYLOAD_BASE, payload)
        if self.read(PAYLOAD_BASE, len(payload)) != payload:
            raise ProtocolError("Payload readback differs; call withheld")
        self.command(Op.SEAL, struct.pack("<HH", len(payload), crc16_ccitt(payload)))

    def call(self, *, timeout=180):
        return self.command(Op.CALL, timeout=timeout)

    def exit(self):
        self.command(Op.EXIT)

    def test(self, address, length):
        self._range(address, length)
        if not length or length % 256 or address % 256:
            raise ValueError("Tests require aligned 256-byte blocks")
        for current in range(address, address + length, 256):
            self.command(Op.TEST, struct.pack("<I", current))


class RemoteError(ProtocolError):
    def __init__(self, status, data):
        self.status, self.data = status, data
        super().__init__(f"Monitor status {status}: {data.hex()}")
