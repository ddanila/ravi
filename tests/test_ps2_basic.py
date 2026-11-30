"""Exercise the BASIC sender against a serial peer, including failed verification."""

import importlib.util
import os
import threading
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "ps2_send", Path(__file__).parents[1] / "tools/ps2_basic/send.py"
)
sender = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sender)


class BasicSenderTests(unittest.TestCase):
    def exchange(self, execute, corrupt=False):
        master, slave = os.openpty()
        sender.configure(slave)
        received = bytearray()
        failures = []

        def peer():
            try:
                for i in range(1024):
                    byte = sender.read_byte(master)
                    received.extend(byte)
                    os.write(master, b"\xff" if corrupt and i == 9 else byte)
                    if corrupt and i == 9:
                        return
                received.extend(sender.read_byte(master))
            except Exception as error:
                failures.append(error)

        worker = threading.Thread(target=peer)
        worker.start()
        try:
            if corrupt:
                with self.assertRaisesRegex(ValueError, "execution withheld"):
                    sender.transfer(slave, b"\xcb", execute)
            else:
                sender.transfer(slave, b"\xcb", execute)
            worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(failures, [])
            expected = b"\xcb" + bytes(1023)
            self.assertEqual(
                received,
                expected[:10] if corrupt else expected + (b"G" if execute else b"R"),
            )
        finally:
            os.close(master)
            os.close(slave)

    def test_verified_commit(self):
        self.exchange(True)

    def test_verified_without_execution(self):
        self.exchange(False)

    def test_corrupt_echo_withholds_execution(self):
        self.exchange(True, corrupt=True)

    def test_silent_peer_times_out(self):
        master, slave = os.openpty()
        try:
            sender.configure(slave)
            with self.assertRaises(TimeoutError):
                sender.read_byte(slave, timeout=0.01)
        finally:
            os.close(master)
            os.close(slave)
