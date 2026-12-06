import tempfile
import unittest
from pathlib import Path

from csv_evidence.pointintime import decision_frame

HEADER = "time,available_at,revision,open,high,low,close\n"
DECISION = "2026-01-01T10:02:00Z"
METADATA = {
    "source_id": "synthetic-fixture",
    "asset": "NQ",
    "timezone": "UTC",
    "schema_version": "1",
    "revision": "vintage",
}
EARLY_ROW = "2026-01-01T10:00:00Z,2026-01-01T10:00:05Z,1,100,101,99,100.5\n"
LATE_ROW = "2026-01-01T10:01:00Z,2026-05-01T00:00:00Z,1,100,102,99,101\n"


class PointInTimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / "decision.csv"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, *rows):
        self.path.write_text(HEADER + "".join(rows), encoding="utf-8")

    def frame(self, **overrides):
        arguments = {"as_of": DECISION, "metadata": METADATA, "delimiter": ","}
        arguments.update(overrides)
        return decision_frame(self.path, **arguments)

    def test_rows_published_after_the_decision_are_excluded(self):
        self.write(EARLY_ROW, LATE_ROW)
        result = self.frame()
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertEqual(result["included_rows"], 1)
        self.assertEqual(result["excluded_future_rows"], 1)

    def test_future_row_poisoning_cannot_move_a_historical_decision_hash(self):
        self.write(EARLY_ROW, LATE_ROW)
        original = self.frame()["decision_sha256"]
        self.assertIsNotNone(original)
        # Same past row, rewritten future row, and an inserted future row.
        self.write(EARLY_ROW, "2026-01-01T10:01:00Z,2026-05-01T00:00:00Z,1,999,9999,1,9999\n")
        self.assertEqual(self.frame()["decision_sha256"], original)
        self.write(EARLY_ROW, LATE_ROW, "2026-01-01T10:01:30Z,2026-06-01T00:00:00Z,1,1,2,0,1\n")
        self.assertEqual(self.frame()["decision_sha256"], original)

    def test_past_row_edit_does_move_the_decision_hash(self):
        self.write(EARLY_ROW, LATE_ROW)
        original = self.frame()["decision_sha256"]
        self.write(EARLY_ROW.replace("100.5", "100.25"), LATE_ROW)
        self.assertNotEqual(self.frame()["decision_sha256"], original)

    def test_undeclared_source_identity_fails_closed(self):
        self.write(EARLY_ROW)
        for field in ("source_id", "asset", "timezone", "schema_version", "revision"):
            with self.subTest(field=field):
                metadata = dict(METADATA)
                metadata.pop(field)
                result = self.frame(metadata=metadata)
                self.assertFalse(result["eligible"])
                self.assertIsNone(result["decision_sha256"])
                self.assertIn(f"declared_metadata_missing:{field}", result["reasons"])

    def test_missing_availability_column_fails_closed(self):
        self.path.write_text(
            "time,revision,open,high,low,close\n2026-01-01T10:00:00Z,1,100,101,99,100\n",
            encoding="utf-8",
        )
        result = self.frame()
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["decision_sha256"])
        self.assertIn("missing_columns:available_at", result["reasons"])

    def test_naive_availability_is_rejected_not_inferred(self):
        self.write("2026-01-01T10:00:00Z,2026-01-01T10:00:05,1,100,101,99,100\n")
        result = self.frame()
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["decision_sha256"])

    def test_availability_before_event_time_fails_closed(self):
        self.write("2026-01-01T10:00:00Z,2026-01-01T09:59:59Z,1,100,101,99,100\n")
        result = self.frame()
        self.assertFalse(result["eligible"])
        self.assertIn("availability_precedes_event_time:2", result["reasons"])

    def test_later_vintage_is_not_used_by_an_earlier_decision(self):
        older = "2026-01-01T10:00:00Z,2026-01-01T10:00:05Z,1,100,101,99,100\n"
        newer = "2026-01-01T10:00:00Z,2026-02-01T00:00:00Z,2,100,101,99,107\n"
        self.write(older, newer)
        result = self.frame()
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertEqual(result["included_rows"], 1)
        self.assertEqual(result["excluded_future_rows"], 1)

    def test_no_rows_available_at_decision_time_fails_closed(self):
        self.write(LATE_ROW)
        result = self.frame()
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["decision_sha256"])
        self.assertIn("no_rows_available_at_decision_time", result["reasons"])

    def test_frame_never_claims_execution_or_coverage(self):
        self.write(EARLY_ROW)
        result = self.frame()
        self.assertEqual(result["authority"], "research_only")
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["coverage_claim_allowed"])

    def test_nonexistent_file_is_an_error_not_an_empty_frame(self):
        with self.assertRaises(FileNotFoundError):
            decision_frame(self.root / "missing.csv", as_of=DECISION, metadata=METADATA)

    def test_naive_decision_instant_is_rejected(self):
        self.write(EARLY_ROW)
        with self.assertRaises(ValueError):
            self.frame(as_of="2026-01-01T10:02:00")


if __name__ == "__main__":
    unittest.main()
