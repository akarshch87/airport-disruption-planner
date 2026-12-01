"""Checks for forward schedule scoring and historical isolation."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import forecast


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.as_of = date(2026, 6, 1)
        self.history = [(date(2026, 1, 1) + timedelta(days=i), "EWR", 8, i % 2)
                        for i in range(100)]
        self.schedule = [(date(2026, 6, 2), 8), (date(2026, 6, 2), 8)]

    def test_future_outcomes_are_excluded_and_expected_disruptions_sum(self):
        original = forecast.forecast(self.history, self.schedule, self.as_of, 30)
        extra = self.history + [(date(2026, 5, 31), "EWR", 8, 1)] * 100
        changed = forecast.forecast(extra, self.schedule, self.as_of, 30)
        self.assertEqual(original, changed)
        self.assertLessEqual(date.fromisoformat(original["training_end"]), date(2026, 5, 1))
        self.assertEqual(original["scheduled_flights"], 2)
        one = forecast.forecast(self.history, self.schedule[:1], self.as_of, 30)
        self.assertAlmostEqual(original["windows"][0]["expected_disruptions"],
                               2 * one["windows"][0]["expected_disruptions"], delta=0.0011)

    def test_no_training_or_past_schedule_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "No historical"):
            forecast.forecast(self.history, self.schedule, self.as_of, 1000)
        with self.assertRaisesRegex(ValueError, "before"):
            forecast.forecast(self.history, [(date(2026, 5, 1), 8)], self.as_of)

    def test_schedule_needs_no_outcomes_and_rejects_bad_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedule.csv"
            path.write_text("FlightDate,Dest,CRSArrTime\n2026-06-02,EWR,0815\n", encoding="utf-8")
            self.assertEqual(forecast.read_schedule(path, "EWR", self.as_of), [(date(2026, 6, 2), 8)])
            path.write_text("FlightDate,Dest,CRSArrTime\n2026-06-02,EWR,0860\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "line 2"):
                forecast.read_schedule(path, "EWR", self.as_of)

    def test_command_line_forecast_with_separate_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            history = folder / "history.csv"
            schedule = folder / "schedule.csv"
            output = folder / "forecast.json"
            with history.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["FL_DATE", "DEST", "CRS_ARR_TIME", "CANCELLED", "DIVERTED", "ARR_DELAY_NEW"])
                for day, airport, hour, outcome in self.history:
                    writer.writerow([day.isoformat(), airport, hour * 100, 0, 0, 20 if outcome else 0])
            schedule.write_text("FL_DATE,DEST,CRS_ARR_TIME\n2026-06-02,EWR,0800\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "forecast.py", "--history", str(history),
                                     "--schedule", str(schedule), "--as-of", "2026-06-01",
                                     "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["scheduled_flights"], 1)
            self.assertEqual(payload["airport"], "EWR")
            self.assertLessEqual(date.fromisoformat(payload["training_end"]), date(2026, 4, 1))


if __name__ == "__main__":
    unittest.main()
