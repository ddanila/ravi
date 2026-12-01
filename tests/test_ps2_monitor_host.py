"""Host protocol failure handling and bounded serial transactions."""

import struct
import unittest
from unittest.mock import patch

from ravi.backends.ps2.bootstrap import install
from ravi.backends.ps2.host import Monitor, RemoteError
from ravi.backends.ps2.protocol import Op, ProtocolError, Status, decode, frame


class Wire:
    def __init__(self, respond):
        self.respond = respond
        self.pending = bytearray()
        self.sent = []

    def write(self, data):
        self.sent.append(data)
        self.pending.extend(self.respond(data))

    def read(self, size, timeout):
        # Exercise fragmented headers and bodies.
        data = bytes(self.pending[: min(size, 3)])
        del self.pending[: len(data)]
        return data


class HostTests(unittest.TestCase):
    def test_fragmented_call_output(self):
        wire = Wire(
            lambda data: (
                frame(Status.OUTPUT, decode(data)[1], b"hello")
                + frame(Status.OK, decode(data)[1])
            )
        )
        self.assertEqual(Monitor(wire).call(), b"hello")

    def test_no_replay_after_bad_crc(self):
        wire = Wire(lambda data: frame(Status.OK, 1)[:-1] + b"\x00")
        monitor = Monitor(wire)
        with self.assertRaises(ProtocolError):
            monitor.identify()
        with self.assertRaises(ProtocolError):
            monitor.call()
        self.assertEqual(len(wire.sent), 1)
        self.assertTrue(monitor.uncertain)

    def test_restore_failure_blocks_exit_and_write(self):
        wire = Wire(
            lambda data: frame(
                Status.RESTORE_FAILED if decode(data)[0] == Op.TEST else Status.OK,
                decode(data)[1],
            )
        )
        monitor = Monitor(wire)
        with self.assertRaises(RemoteError):
            monitor.test(0x20000, 256)
        for action in (monitor.exit, lambda: monitor.write(0x20000, b"x")):
            with self.assertRaises(ProtocolError):
                action()
        monitor.recover(2)
        monitor.exit()
        self.assertTrue(monitor.closed)

    def test_bounds_checked_before_wire(self):
        wire = Wire(lambda data: b"")
        monitor = Monitor(wire)
        for payload in (b"", bytes(61441)):
            with self.assertRaises(ValueError):
                monitor.upload(payload)
        with self.assertRaises(ValueError):
            monitor.write(0xFFFFFFFF, b"ab")
        with self.assertRaises(ValueError):
            monitor.test(0x20001, 256)
        self.assertFalse(wire.sent)

    def test_readback_difference_withholds_call_and_seal(self):
        def respond(data):
            op, request, body = decode(data)
            result = (
                bytes(struct.unpack_from("<H", body, 4)[0]) if op == Op.READ else b""
            )
            return frame(Status.OK, request, result)

        wire = Wire(respond)
        with self.assertRaises(ProtocolError):
            Monitor(wire).upload(b"abc")
        self.assertEqual([decode(data)[0] for data in wire.sent], [Op.WRITE, Op.READ])

    def test_bootstrap_waits_for_crc_ready(self):
        wire = Wire(lambda data: data)
        wire.pending.extend(b"LDR1")
        with patch("ravi.backends.ps2.bootstrap.legacy_upload"):
            with self.assertRaises(ValueError):
                # Echo followed by a refusal, never an identify command.
                wire.respond = lambda data: data + b"BAD!"
                install(wire, b"bootstrap", b"x")
        self.assertEqual(wire.sent, [b"x"])

    def test_last_id_reserved_for_exit(self):
        wire = Wire(lambda data: frame(Status.OK, decode(data)[1]))
        monitor = Monitor(wire)
        monitor.request_id = 65534
        with self.assertRaises(ProtocolError):
            monitor.identify()
        monitor.exit()
        self.assertEqual(decode(wire.sent[0])[1], 65535)
