"""Regression checks for the historical airport disruption planner."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import airport_planner as planner


class FlightInputTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "FlightDate": "2025-01-01",
            "Dest": "EWR",
            "CRSArrTime": "0930",
            "Cancelled": "0",
            "Diverted": "0",
            "ArrDelayMinutes": "14",
        }

    def test_disruption_boundary_and_missing_delay_for_cancelled_flight(self):
        self.assertEqual(planner.clean_row(self.row), (date(2025, 1, 1), "EWR", 9, 0))
        self.row["ArrDelayMinutes"] = "15"
        self.assertEqual(planner.clean_row(self.row)[-1], 1)
        self.row.update(Cancelled="1", ArrDelayMinutes="")
        self.assertEqual(planner.clean_row(self.row)[-1], 1)

    def test_bts_export_timestamp_is_accepted(self):
        self.row["FlightDate"] = "1/1/2025 12:00:00 AM"
        self.assertEqual(planner.clean_row(self.row)[0], date(2025, 1, 1))

    def test_bad_values_are_rejected(self):
        for key, value in (("CRSArrTime", "123.5"), ("CRSArrTime", "1260"),
                           ("Cancelled", "2"), ("ArrDelayMinutes", "nan"),
                           ("FlightDate", "2025-02-30")):
            with self.subTest(key=key, value=value):
                row = dict(self.row)
                row[key] = value
                self.assertIsNone(planner.clean_row(row))

    def test_duplicate_normalized_columns_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.csv"
            path.write_text("FlightDate,FL_DATE,Dest,CRSArrTime,Cancelled,Diverted,ArrDelayMinutes\n",
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate columns"):
                planner.read_flights([path], "EWR")

    def test_airport_filter_and_invalid_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flights.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(self.row))
                writer.writeheader()
                writer.writerow(self.row)
                writer.writerow(dict(self.row, Dest="JFK"))
                writer.writerow(dict(self.row, CRSArrTime="2500"))
            flights, rejected = planner.read_flights([path], "EWR")
            self.assertEqual(len(flights), 1)
            self.assertEqual(rejected, 1)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        start = date(2025, 1, 1)
        self.flights = [(start + timedelta(days=i), "EWR", 8, i % 2) for i in range(100)]

    def test_training_gap_and_baseline_are_correct(self):
        cutoff, train, predictions, rate, baseline, score = planner.evaluate(self.flights, 30)
        self.assertEqual(cutoff, date(2025, 3, 22))
        self.assertEqual(train[-1][0], cutoff - timedelta(days=31))
        self.assertTrue(all(row[0] >= cutoff for row in predictions))
        self.assertAlmostEqual(rate, sum(row[3] for row in train) / len(train))
        expected = sum((rate - row[2]) ** 2 for row in predictions) / len(predictions)
        self.assertAlmostEqual(baseline, expected)
        self.assertGreaterEqual(score, 0)
        self.assertLessEqual(score, 1)

    def test_too_large_gap_fails_clearly(self):
        with self.assertRaisesRegex(ValueError, "No training flights"):
            planner.evaluate(self.flights, 100)

    def test_test_outcomes_do_not_change_predictions(self):
        original = planner.evaluate(self.flights, 30)
        cutoff = original[0]
        changed = [(day, airport, hour, 1 - outcome if day >= cutoff else outcome)
                   for day, airport, hour, outcome in self.flights]
        altered = planner.evaluate(changed, 30)
        self.assertEqual([r[3] for r in original[2]], [r[3] for r in altered[2]])


class CommandLineTests(unittest.TestCase):
    def test_demo_generates_reproducible_report(self):
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, str(Path(planner.__file__)), "--demo", "--output", directory]
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((Path(directory) / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(report["source"], "Fictional generated flight records")
            self.assertEqual(report["gap_days"], 30)
            self.assertGreater(report["test_flights"], 0)
            self.assertTrue((Path(directory) / "report.html").is_file())


if __name__ == "__main__":
    unittest.main()
