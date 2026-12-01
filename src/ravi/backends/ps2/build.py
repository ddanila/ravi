"""Build the monitor and its length/CRC-bound BASIC bootstrap."""

import subprocess
from pathlib import Path

from ravi.integrity import crc16_ccitt

ROOT = Path(__file__).parent


def build(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    monitor = directory / "monitor.bin"
    bootstrap = directory / "bootstrap.bin"
    subprocess.run(
        [
            "nasm",
            "-I",
            str(ROOT) + "/",
            "-f",
            "bin",
            str(ROOT / "monitor.asm"),
            "-o",
            str(monitor),
        ],
        check=True,
    )
    image = monitor.read_bytes()
    subprocess.run(
        [
            "nasm",
            "-f",
            "bin",
            f"-DIMAGE_SIZE={len(image)}",
            f"-DIMAGE_CRC={crc16_ccitt(image)}",
            str(ROOT / "bootstrap.asm"),
            "-o",
            str(bootstrap),
        ],
        check=True,
    )
    return bootstrap.read_bytes(), image
