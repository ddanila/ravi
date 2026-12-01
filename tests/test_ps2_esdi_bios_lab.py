"""Real IBM code control-flow tests, optional only when archive ROMs are absent."""

import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ps2_basic"))

ROM_DIRECTORY = Path("build/esdi-audit")
AVAILABLE = importlib.util.find_spec("unicorn") and all(
    (ROM_DIRECTORY / name).exists() for name in ("90X8969.BIN", "90X8970.BIN")
)


@unittest.skipUnless(AVAILABLE, "requires Unicorn and identified archived BIOS ROMs")
class BiosLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import esdi_bios_lab

        cls.lab = esdi_bios_lab
        cls.bios = cls.lab.load_bios(ROM_DIRECTORY)

    def test_post_order_and_drive_count(self):
        for scenario, disks in (("one-drive", 1), ("two-drives", 2)):
            result = self.lab.startup(self.bios, scenario)
            self.assertEqual(result["bda_disks"], disks)
            events = result["events"]
            self.assertEqual(
                [e["ax"][:2] for e in events[:4]], ["0D", "1C", "0D", "1C"]
            )
            self.assertEqual(events[1]["ax"], "1C0C")
            self.assertEqual(events[3]["ax"], "1C06")
            self.assertEqual(sum(e.get("ax", "")[:2] == "0F" for e in events), 17)
            self.assertEqual(result["int13"], "ae0400dc")

    def test_wrap_precheck_is_accepted_but_other_failures_stop(self):
        self.assertEqual(self.lab.startup(self.bios, "wrap-1e")["bda_disks"], 1)
        for scenario in ("wrap-fails", "reset-fails"):
            events = self.lab.startup(self.bios, scenario)["events"]
            self.assertFalse(any(e.get("ax", "")[:2] == "11" for e in events))
            self.assertTrue(any("post_error" in e for e in events))

    def test_disk_count_does_not_prove_configuration(self):
        result = self.lab.startup(self.bios, "config-invalid")
        # The option ROM leaves one disk counted despite both synthetic seeks failing.
        self.assertEqual(result["bda_disks"], 1)
        self.assertTrue(any("post_error" in e for e in result["events"]))

    def test_sender_success_and_delayed_cir(self):
        for scenario in ("ready", "cir-delayed"):
            for words in ((0x0609, 0), (0x0629, 0), (0x4605, 0, 0, 0)):
                result = self.lab.command_sender(self.bios, scenario, words)
                self.assertFalse(result["carry"])
                self.assertEqual(result["words"], list(words))

    def test_sender_faults_stop_submission(self):
        for scenario in (
            "initial-busy",
            "busy-never-asserts",
            "cir-stuck",
            "busy-lost",
        ):
            result = self.lab.command_sender(self.bios, scenario)
            self.assertTrue(result["carry"])
            self.assertEqual(
                result["words"], [0x0609] if scenario == "busy-lost" else []
            )


if __name__ == "__main__":
    unittest.main()
