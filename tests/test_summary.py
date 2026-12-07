import csv
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from summarize import summarize


ROOT = Path(__file__).resolve().parents[1]


def export(rows):
    stream = StringIO()
    writer = csv.writer(stream)
    writer.writerow(("id", "mode", "phase", "participant", "duration_ms", "declaration",
                     "assessed", "check", "condition", "condition_known"))
    writer.writerows(rows)
    stream.seek(0)
    return stream


class SummaryTests(unittest.TestCase):
    def test_retains_group_denominators_check_outcomes_and_aliases(self):
        result = summarize(export([
            ("x1", "glasses", "practice", "P1", 1000, "ready", 1, "complete", "faulty", 1),
            ("x2", "glasses", "practice", "P1", 3000, "hold", 1, "missed", "faulty", 1),
            ("x3", "glasses", "practice", "P2", 2000, "ready", 1, "unknown", "unknown", 0),
            ("x4", "glasses", "practice", "P2", 8000, "ready", 0, "", "", 0),
            ("x5", "glasses", "retest", "P1", 5000, "ready", 1, "complete", "sound", 1),
            ("x6", "phone", "practice", "P1", 7000, "hold", 1, "unknown", "faulty", 1),
        ]))
        self.assertIn("| glasses | practice | 4 | 2 | 1/4 | 1 | 1 | 1 | 1/2 | 2.500 |", result)
        self.assertIn("| glasses | retest | 1 | 1 | 1/1 | 0 | 0 | 0 | n/a (0 faulty) | 5.000 |", result)
        self.assertIn("| phone | practice | 1 | 1 | 0/1 | 0 | 1 | 0 | 0/1 | 7.000 |", result)

    def test_no_known_faults_and_no_assessment(self):
        result = summarize(export([
            ("x1", "paper", "retest", "P1", 500, "ready", 0, "", "", 0),
            ("x2", "paper", "retest", "P1", 750, "ready", 1, "unknown", "unknown", 0),
        ]))
        self.assertIn("| paper | retest | 2 | 1 | 0/2 | 0 | 1 | 1 | n/a (0 faulty) | 0.625 |", result)

    def test_duplicate_attempt_id_fails(self):
        row = ("x1", "paper", "practice", "P1", 1, "hold", 0, "", "", 0)
        with self.assertRaisesRegex(ValueError, "repeated attempt ID"):
            summarize(export([row, row]))

    def test_command_reads_downloaded_empty_csv(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, "export.csv")
            path.write_text(export([]).read(), encoding="utf-8-sig")
            result = subprocess.run([sys.executable, str(ROOT / "summarize.py"), str(path)],
                                    text=True, capture_output=True, check=True)
        self.assertEqual(result.stdout.strip(), "No recorded attempts.")


if __name__ == "__main__":
    unittest.main()
