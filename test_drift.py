import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

import drift


class LogTests(unittest.TestCase):
    def test_setup_groups(self):
        lines = [
            "Current runner version: '2.325.0'",
            "##[group]Runner Image Provisioner", "Version: 20260101.123",
            "##[endgroup]", "##[group]Runner Image", "Image: ubuntu-24.04",
            "Version: 20260302.42.1", "##[endgroup]", "Version: 20260509.12",
        ]
        prefix = "test (ubuntu)\tSet up job\t2026-03-04T01:02:03.1234567Z "
        self.assertEqual(drift.parse([prefix + line for line in lines]), {
            "runner.agent": ["2.325.0"], "runner.image": ["ubuntu-24.04"],
            "runner.build": ["20260302.42.1"],
        })

    def test_separate_matrix_jobs(self):
        suffix = "\tbuild\t2026-03-04T01:02:03Z python: 3.12.1"
        with self.assertRaisesRegex(ValueError, "Multiple jobs"):
            drift.parse(["linux" + suffix, "mac" + suffix])

    def test_repeated_values(self):
        data = drift.parse(["\x1b[32mNode.js: v22.1.0\x1b[0m", "node=20.1.0",
                            "node: 20.1.0", "git version 2.45.0"])
        self.assertEqual(data["node"], ["20.1.0", "22.1.0"])
        self.assertEqual(data["git"], ["2.45.0"])

    def test_noise_and_bom(self):
        self.assertEqual(drift.parse(["\ufeff2026-03-03T03:02:01Z .NET SDK: 8.0.402",
                                      "node: 1.2.3 unrelated text", "OTHER=sample"]),
                         {"dotnet": ["8.0.402"]})

    def test_unknown_data(self):
        with self.assertRaises(ValueError):
            drift.parse(["Version: 20260101.1.0", "unrelated"])

    def test_demo_exit_codes_and_json(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(drift.main(["--demo", "--json", "--check"]), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data["npm"]["status"], "incomplete")
        self.assertIsNone(data["npm"]["after"])
        self.assertEqual(data["python"]["status"], "same")
        self.assertEqual(data["runner.build"]["status"], "changed")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(drift.main(["--demo"]), 0)

    def test_file_comparison(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            a, b = [Path(folder) / name for name in ("before", "after")]
            a.write_text("python: 3.11.0\nnpm: 10.1.0\n")
            b.write_text("python: 3.11.0\n")
            self.assertEqual(drift.main([str(a), str(b), "--check"]), 0)
            b.write_text("python: 3.12.0\n")
            self.assertEqual(drift.main([str(a), str(b), "--check"]), 1)

    def test_invalid_args(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            drift.main(["one.log"])
        self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
