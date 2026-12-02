"""Run the prepared initialization profiles on a future explicitly selected port.

This is not used by offline preparation. Stops on transport/protocol/cleanup
failure; a captured device error 16h is a result, not a reason to reset/retry the
same profile indefinitely. No format, media-write, CMOS-write or ROM entry call.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from esdi_init_profiles import DEFAULT_PROFILES, PROFILES


def run_campaign(port, backend, output, profiles, invoke=subprocess.run):
    output.mkdir(parents=True, exist_ok=False)
    results = []
    summary = {"complete": False, "results": results}
    try:
        for profile in profiles:
            destination = output / profile
            command = [
                sys.executable,
                str(Path(__file__).with_name("run_esdi_info.py")),
                "--port",
                port,
                "--backend",
                backend,
                "--output",
                str(destination),
                "--init-profile",
                profile,
            ]
            process = invoke(command, check=False)
            result_path = destination / "result.json"
            if not result_path.exists():
                raise RuntimeError(f"{profile}: no capture report; campaign stopped")
            capture = json.loads(result_path.read_text())
            results.append(
                {
                    "profile": profile,
                    "report": str(result_path.relative_to(output)),
                    "capture_success": capture.get("capture_success", False),
                    "device_configuration_success": capture.get(
                        "device_configuration_success"
                    ),
                }
            )
            if process.returncode or not capture.get("capture_success"):
                raise RuntimeError(
                    f"{profile}: transport/protocol/cleanup failure; campaign stopped"
                )
        summary["complete"] = True
    except Exception as error:
        summary["error"] = str(error)
        raise
    finally:
        (output / "campaign.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--backend", choices=("basic", "monitor"), default="basic")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--profiles", nargs="+", choices=tuple(PROFILES), default=list(DEFAULT_PROFILES)
    )
    args = parser.parse_args()
    run_campaign(args.port, args.backend, args.output, args.profiles)


if __name__ == "__main__":
    main()
