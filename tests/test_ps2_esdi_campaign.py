"""Campaign proceeds through captured drive failures, but stops on unsafe state."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ps2_basic"))
from esdi_init_profiles import capture_outcome  # noqa: E402
from run_esdi_init_campaign import run_campaign  # noqa: E402


class CampaignTests(unittest.TestCase):
    def run_case(self, protocol_failure):
        calls = []

        def invoke(command, check):
            self.assertFalse(check)
            calls.append(command)
            output = Path(command[command.index("--output") + 1])
            output.mkdir()
            (output / "result.json").write_text(
                json.dumps(
                    {
                        "capture_success": not protocol_failure,
                        "device_configuration_success": False,
                    }
                )
            )
            return SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "campaign"
            if protocol_failure:
                with self.assertRaisesRegex(RuntimeError, "campaign stopped"):
                    run_campaign(
                        "fake", "basic", output, ["device0", "bios-reset"], invoke
                    )
            else:
                run_campaign("fake", "basic", output, ["device0", "bios-reset"], invoke)
            result = json.loads((output / "campaign.json").read_text())
        self.assertEqual(len(calls), 1 if protocol_failure else 2)
        self.assertEqual(result["complete"], not protocol_failure)

    def test_device_error_is_not_protocol_failure(self):
        self.run_case(False)

    def test_protocol_failure_stops_next_reset(self):
        self.run_case(True)


class CaptureOutcomeTests(unittest.TestCase):
    def data(self):
        data = bytearray(194)
        data[191:] = bytes([0x14, 0x27, 0])
        data[153] = 1
        data[155] = 6
        data[157:159] = bytes.fromhex("0906")
        return data

    def test_geometry_and_cleanup_are_independent(self):
        data = self.data()
        outcome = capture_outcome(data, b"OK\r\n", "bios-reset-query")
        self.assertTrue(outcome["capture_success"])
        self.assertTrue(outcome["device_configuration_success"])
        data[153] = 0x0C
        outcome = capture_outcome(data, b"OK\r\n", "bios-reset-query")
        self.assertTrue(outcome["capture_success"])
        self.assertFalse(outcome["device_configuration_success"])

    def test_wrong_pos_or_missing_return_prevents_next_experiment(self):
        for offset in (191, 192, 193):
            data = self.data()
            data[offset] ^= 1
            self.assertFalse(
                capture_outcome(data, b"OK\r\n", "bios-reset-query")["capture_success"]
            )
        self.assertFalse(
            capture_outcome(self.data(), b"", "bios-reset-query")["capture_success"]
        )

    def test_incomplete_reset_or_query_prevents_next_experiment(self):
        for offset in (71, 111, 151):
            data = self.data()
            data[offset] = 4
            self.assertFalse(
                capture_outcome(data, b"OK\r\n", "bios-reset-query")["capture_success"]
            )

    def test_abort_completion_is_cleanup_not_geometry(self):
        data = self.data()
        data[111] = 4
        data[114] = 0x20
        data[153] = 9
        outcome = capture_outcome(data, b"OK\r\n", "timeout-abort")
        self.assertTrue(outcome["capture_success"])
        self.assertTrue(outcome["abort_completed"])
        self.assertFalse(outcome["device_configuration_success"])
        data[153] = 0x0A
        self.assertFalse(
            capture_outcome(data, b"OK\r\n", "timeout-abort")["capture_success"]
        )
        data[151] = 4
        data[153] = 9
        self.assertFalse(
            capture_outcome(data, b"OK\r\n", "timeout-abort")["capture_success"]
        )
