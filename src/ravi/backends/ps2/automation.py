"""86Box's optional automation socket, shared by Linux and macOS.

Guest code enters only through set-1 keyboard events and the emulated UART.
"""

import json
import socket
import time


class Automation:
    def __init__(self, path, log=None):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(60)
        self.socket.connect(str(path))
        self.stream = self.socket.makefile("rwb", buffering=0)
        self.log = log

    def command(self, command):
        if "\n" in command:
            raise ValueError("Commands must be a single line")
        self.stream.write((command + "\n").encode())
        reply = json.loads(self.stream.readline())
        if self.log:
            self.log.write(json.dumps({"command": command, "reply": reply}) + "\n")
            self.log.flush()
        if not reply.get("ok"):
            raise RuntimeError(reply)
        return reply

    def screen(self):
        return "\n".join(
            bytes.fromhex(row).decode("cp437") for row in self.command("text")["chars"]
        )

    def key(self, code):
        self.command(f"key down {code}")
        self.command("step 40")
        self.command(f"key up {code}")
        self.command("step 20")

    def type(self, text):
        rows = [
            ("1234567890-=", 2),
            ("qwertyuiop[]", 16),
            ("asdfghjkl;'", 30),
            ("zxcvbnm,./", 44),
        ]
        keys = {
            char: start + index
            for chars, start in rows
            for index, char in enumerate(chars)
        }
        keys.update({" ": 57, "\n": 28, "\\": 43, "`": 41})
        shifted = dict(zip('!@#$%^&*()_+{}:"<>?|~', "1234567890-=[];',./\\`"))
        for char in text:
            shift = char.isupper() or char in shifted
            base = shifted.get(char, char.lower())
            if shift:
                self.command("key down 42")
            self.key(keys[base])
            if shift:
                self.command("key up 42")
            self.command("step 12")

    def close(self):
        self.stream.close()
        self.socket.close()


class Serial:
    """Transport-compatible UART bridge. Read advances the held guest clock."""

    def __init__(self, automation, log=None):
        self.automation = automation
        self.position = 0
        self.log = log

    def write(self, data):
        self.automation.command("serial write 1 " + data.hex())
        if self.log:
            self.log.write(json.dumps({"tx": data.hex()}) + "\n")

    def read(self, size, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = self.automation.command(
                f"serial read 1 {self.position} {min(size, 65536)}"
            )
            if reply["lost"]:
                raise IOError("Emulator UART capture overflow")
            self.position = reply["next"]
            data = bytes.fromhex(reply["data"])
            if data:
                if self.log:
                    self.log.write(json.dumps({"rx": data.hex()}) + "\n")
                return data
            self.automation.command("step 2")
        return b""

    def close(self):
        pass  # automation session is owned by the harness
