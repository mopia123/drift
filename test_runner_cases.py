"""Offline replay of the public job setup fields linked in RUNNER_CASES.md."""
import unittest

from drift import compare, display, parse

# GitHub job ID -> runner agent, image, image build. No third-party logs stored.
SETUP = {
    114432752746: ("2.337.0", "ubuntu-26.04", "20260927.149.1"),
    114571300243: ("2.337.0", "ubuntu-26.04", "20260927.149.1"),
    116299978616: ("2.337.0", "ubuntu-26.04", "20260927.149.1"),
    116352363929: ("2.337.0", "ubuntu-26.04", "20261012.163.1"),
    130161293723: ("2.338.2", "ubuntu-24.04", "20261101.360.1"),
    130610085975: ("2.338.2", "ubuntu-26.04", "20261101.186.1"),
}

CASES = (
    ("tinytap / main", 114432752746, 114571300243, set()),
    ("tinytap / PR 369", 116299978616, 116352363929, {"runner.build"}),
    ("siege_utilities / merge group", 130161293723, 130610085975, {"runner.image", "runner.build"}),
)


def setup(job_id):
    agent, image, build = SETUP[job_id]
    # Restore the log group markers around the fields shown by the Actions UI.
    return parse([f"Current runner version: '{agent}'", "##[group]Runner Image",
                  f"Image: {image}", f"Version: {build}", "##[endgroup]"])


class RunnerCases(unittest.TestCase):
    def test_published_comparisons(self):
        for label, good, bad, expected in CASES:
            with self.subTest(case=label):
                report = compare(setup(good), setup(bad))
                self.assertEqual(set(report), {"runner.agent", "runner.image", "runner.build"})
                for field, row in report.items():
                    self.assertEqual(row["status"], "changed" if field in expected else "same")


if __name__ == "__main__":
    for label, good, bad, _ in CASES:
        print(f"\n{label} | passing job {good} -> failing job {bad}")
        display(compare(setup(good), setup(bad)))
    unittest.main()
