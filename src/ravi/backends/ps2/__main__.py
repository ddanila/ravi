"""Interactive monitor over a physical serial port (explicit experimental use)."""

import argparse
import json
import shlex
import tempfile
from pathlib import Path

from ravi.transport import LoggedTransport, SerialTransport

from .bootstrap import install
from .build import build
from .host import Monitor
from .protocol import Op


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--attach",
        action="store_true",
        help="Reconnect to a resident monitor; never upload",
    )
    parser.add_argument(
        "--last-request", type=int, help="Last request ID from the previous session"
    )
    args = parser.parse_args()
    if args.attach != (args.last_request is not None):
        parser.error("--attach requires --last-request, and vice versa")
    if args.last_request is not None and not 0 <= args.last_request < 65535:
        parser.error("Last request ID must be in 0..65534")
    args.output.mkdir(parents=True, exist_ok=False)
    with (
        tempfile.TemporaryDirectory() as work,
        SerialTransport(args.port, baud=9600, exclusive=True) as serial,
        (args.output / "rx.bin").open("wb") as rx,
        (args.output / "tx.bin").open("wb") as tx,
    ):
        transport = LoggedTransport(serial, rx, tx)
        if args.attach:
            monitor = Monitor(transport)
            monitor.request_id = args.last_request
            monitor.uncertain = True
            monitor.resynchronize()
        else:
            bootstrap, image = build(work)
            (args.output / "monitor.bin").write_bytes(image)
            (args.output / "bootstrap.bin").write_bytes(bootstrap)
            monitor = install(transport, bootstrap, image)
        print("P2 ready. identify, map, read ADDRESS LENGTH FILE, write ADDRESS FILE,")
        print(
            "upload FILE, call, test ADDRESS LENGTH, extended, recover 1|2, resync, exit. Numbers accept 0x prefixes."
        )

        def checkpoint():
            (args.output / "session.json").write_text(
                json.dumps(
                    {
                        "last_request": monitor.request_id,
                        "uncertain": monitor.uncertain,
                        "recovery_required": monitor.recovery_required,
                        "closed": monitor.closed,
                    },
                    indent=2,
                )
                + "\n"
            )

        checkpoint()
        while not monitor.closed:
            try:
                words = shlex.split(input("p2> "))
                if not words:
                    continue
                command, *params = words
                if command == "identify" and not params:
                    print(monitor.identify())
                elif command == "resync" and not params:
                    print(monitor.resynchronize())
                elif command == "extended" and not params:
                    print(monitor.extended_info())
                elif command == "recover" and len(params) == 1:
                    monitor.recover(int(params[0]))
                elif command == "map" and not params:
                    print(monitor.command(Op.MAP).hex())
                elif command == "read" and len(params) == 3:
                    Path(params[2]).write_bytes(
                        monitor.read(int(params[0], 0), int(params[1], 0))
                    )
                elif command == "write" and len(params) == 2:
                    monitor.write(int(params[0], 0), Path(params[1]).read_bytes())
                elif command == "upload" and len(params) == 1:
                    monitor.upload(Path(params[0]).read_bytes())
                elif command == "call" and not params:
                    print(repr(monitor.call()))
                elif command == "test" and len(params) == 2:
                    monitor.test(int(params[0], 0), int(params[1], 0))
                elif command == "exit" and not params:
                    monitor.exit()
                else:
                    print("Invalid command/arguments")
            except EOFError:
                if monitor.uncertain or monitor.recovery_required:
                    print(
                        "Target left resident; recovery state has not been discarded."
                    )
                    break
                monitor.exit()
            except Exception as error:
                print(f"{type(error).__name__}: {error}")
                if monitor.uncertain:
                    print("Session uncertain; stopped without replay or reset.")
                    print("Only explicit resync is permitted before further commands.")
            finally:
                checkpoint()


if __name__ == "__main__":
    main()
