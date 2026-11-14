import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flutter_machine import parse_flutter_machine_output


class FlutterMachineOutputTests(unittest.TestCase):
    def test_reads_version_json_after_first_run_banner(self):
        banner = "\n".join(
            [
                "Building flutter tool...",
                "Welcome to Flutter!",
                "The Flutter CLI collects anonymous usage and crash reports.",
                *(["Run flutter config --no-analytics to disable analytics."] * 13),
            ]
        )
        machine_json = """{
  "frameworkVersion": "3.44.1",
  "dartSdkVersion": "3.12.1"
}"""

        parsed = parse_flutter_machine_output(f"{banner}\n{machine_json}\n")

        self.assertEqual(parsed["frameworkVersion"], "3.44.1")
        self.assertEqual(parsed["dartSdkVersion"], "3.12.1")


if __name__ == "__main__":
    unittest.main()
