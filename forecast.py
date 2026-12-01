"""Forecast historical disruption probabilities for a user supplied flight schedule."""

import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from airport_planner import canonical_name, read_flights

SCHEDULE_COLUMNS = {"FL_DATE", "DEST", "CRS_ARR_TIME"}


def parse_date(value):
    value = str(value).strip()
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value, "%m/%d/%Y %I:%M:%S %p").date()


def parse_hour(value):
    numeric = float(str(value).strip())
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError("invalid scheduled time")
    clock = int(numeric)
    if clock == 2400:
        clock = 0
    hour, minute = divmod(clock, 100)
    if not 0 <= hour <= 23 or not 0 <= minute < 60:
        raise ValueError("invalid scheduled time")
    return hour


def read_schedule(path, airport, as_of):
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Schedule CSV has no header")
        names = [canonical_name(name) for name in reader.fieldnames if name]
        if len(names) != len(set(names)):
            raise ValueError("Schedule contains duplicate normalized column names")
        missing = SCHEDULE_COLUMNS.difference(names)
        if missing:
            raise ValueError("Schedule is missing columns: " + ", ".join(sorted(missing)))
        for line, raw in enumerate(reader, start=2):
            row = {canonical_name(k): v for k, v in raw.items() if k is not None}
            dest = str(row.get("DEST") or "").strip().upper()
            if not dest:
                raise ValueError(f"Schedule line {line}: destination is missing")
            if dest != airport:
                continue
            try:
                day = parse_date(row["FL_DATE"])
                hour = parse_hour(row["CRS_ARR_TIME"])
            except (KeyError, ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"Schedule line {line}: invalid date or scheduled time") from exc
            if day < as_of:
                raise ValueError(f"Schedule line {line}: flight date precedes as of date")
            rows.append((day, hour))
    if not rows:
        raise ValueError(f"No schedule flights for {airport}")
    return sorted(rows)


def forecast(historical, schedule, as_of, gap_days=60, prior=25):
    if gap_days < 0:
        raise ValueError("Gap days must be nonnegative")
    if not schedule:
        raise ValueError("Schedule cannot be empty")
    if any(day < as_of for day, _ in schedule):
        raise ValueError("Schedule contains a date before the as of date")
    latest_allowed = as_of - timedelta(days=gap_days + 1)
    training = [flight for flight in historical if flight[0] <= latest_allowed]
    if not training:
        raise ValueError("No historical flights available before the training cutoff")
    rate = sum(flight[3] for flight in training) / len(training)
    groups = defaultdict(lambda: [0, 0])
    for day, _, hour, outcome in training:
        item = groups[(day.weekday(), hour // 4)]
        item[0] += outcome
        item[1] += 1
    windows = defaultdict(lambda: [0, 0.0])
    for day, hour in schedule:
        disrupted, count = groups[(day.weekday(), hour // 4)]
        probability = (disrupted + prior * rate) / (count + prior)
        window = windows[(day, hour)]
        window[0] += 1
        window[1] += probability
    return {
        "as_of_date": as_of.isoformat(),
        "gap_days": gap_days,
        "latest_allowed_training_date": latest_allowed.isoformat(),
        "training_start": min(f[0] for f in training).isoformat(),
        "training_end": max(f[0] for f in training).isoformat(),
        "training_flights": len(training),
        "training_disruption_rate": round(rate, 5),
        "scheduled_flights": len(schedule),
        "target": "Cancellation, diversion, or arrival at least 15 minutes late",
        "model": "Smoothed historical disruption rate by weekday and scheduled arrival time",
        "limitations": [
            "Forecast uses a user supplied schedule and historical outcomes, not live flight statuses or weather.",
            "A calendar gap does not verify when source records became publicly available; the user must check availability as of the forecast date.",
            "Flight date is the source schedule date and may differ from the arrival calendar date for overnight flights.",
            "Expected disruptions are sums of probabilities, not guaranteed outcomes or rental demand.",
            "Schedule completeness and duplicate flights are not verified.",
        ],
        "windows": [
            {"flight_date": day.isoformat(), "scheduled_arrival_hour": hour,
             "scheduled_flights": count, "expected_disruptions": round(expected, 3)}
            for (day, hour), (count, expected) in sorted(windows.items())
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Forecast disruptions for a supplied upcoming flight schedule")
    parser.add_argument("--history", nargs="+", required=True, type=Path)
    parser.add_argument("--schedule", required=True, type=Path)
    parser.add_argument("--airport", default="EWR")
    parser.add_argument("--as-of", required=True, type=date.fromisoformat,
                        help="Forecast date in YYYY-MM-DD format")
    parser.add_argument("--gap-days", default=60, type=int,
                        help="Calendar days excluded before the forecast date; default 60")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not 0 <= args.gap_days <= 3650:
        parser.error("--gap-days must be between 0 and 3650")
    airport = args.airport.strip().upper()
    try:
        schedule = read_schedule(args.schedule, airport, args.as_of)
        historical, rejected = read_flights(args.history, airport)
        report = forecast(historical, schedule, args.as_of, args.gap_days)
        report["airport"] = airport
        report["rejected_historical_rows_all_airports"] = rejected
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (ValueError, OSError, csv.Error, OverflowError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Forecast: {args.output}")
    print(f"Scheduled flights: {report['scheduled_flights']}")


if __name__ == "__main__":
    main()
