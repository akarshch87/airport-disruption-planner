"""Historical flight disruption analysis and illustrative operations planning."""

import argparse
import csv
import html
import json
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

REQUIRED = ("FL_DATE", "DEST", "CRS_ARR_TIME", "CANCELLED", "DIVERTED", "ARR_DELAY_NEW")
ALIASES = {
    "FLIGHTDATE": "FL_DATE",
    "CRSARRTIME": "CRS_ARR_TIME",
    "ARRDELAYMINUTES": "ARR_DELAY_NEW",
}


def canonical_name(value):
    name = str(value).strip().upper()
    return ALIASES.get(name, name)


def clean_row(row):
    row = {canonical_name(k): v for k, v in row.items() if k is not None}
    try:
        raw_date = str(row["FL_DATE"]).strip()
        try:
            day = date.fromisoformat(raw_date)
        except ValueError:
            day = datetime.strptime(raw_date, "%m/%d/%Y %I:%M:%S %p").date()
        airport = str(row["DEST"]).strip().upper()
        raw_time = str(row["CRS_ARR_TIME"]).strip()
        numeric_time = float(raw_time)
        if not math.isfinite(numeric_time) or not numeric_time.is_integer():
            raise ValueError("invalid scheduled time")
        clock = int(numeric_time)
        if clock == 2400:
            clock = 0
        hour, minute = divmod(clock, 100)
        if not airport or not 0 <= hour <= 23 or not 0 <= minute < 60:
            raise ValueError("invalid airport or scheduled time")
        cancelled = float(row["CANCELLED"])
        diverted = float(row["DIVERTED"])
        if cancelled not in (0, 1) or diverted not in (0, 1):
            raise ValueError("invalid outcome")
        if cancelled or diverted:
            disrupted = 1
        else:
            delay = float(row["ARR_DELAY_NEW"])
            if not math.isfinite(delay) or delay < 0:
                raise ValueError("invalid arrival delay")
            disrupted = int(delay >= 15)
        return day, airport, hour, disrupted
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def read_flights(paths, airport):
    flights, rejected = [], 0
    for path in paths:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError(f"{path}: empty CSV")
            names = [canonical_name(name) for name in reader.fieldnames if name]
            if len(names) != len(set(names)):
                raise ValueError(f"{path}: duplicate columns after normalization")
            columns = set(names)
            missing = set(REQUIRED) - columns
            if missing:
                raise ValueError(f"{path}: missing columns {', '.join(sorted(missing))}")
            for row in reader:
                flight = clean_row(row)
                if flight is None:
                    rejected += 1
                elif flight[1] == airport:
                    flights.append(flight)
    if not flights:
        raise ValueError(f"No valid flights for {airport}")
    return sorted(flights), rejected


def evaluate(flights, gap_days=30):
    dates = sorted({row[0] for row in flights})
    if len(dates) < 10:
        raise ValueError("At least 10 distinct flight dates are required")
    cutoff = dates[max(1, int(len(dates) * 0.8))]
    train_end = cutoff - timedelta(days=gap_days + 1)
    train = [row for row in flights if row[0] <= train_end]
    test = [row for row in flights if row[0] >= cutoff]
    if not train:
        raise ValueError("No training flights remain after the reporting gap; provide more history or reduce --gap-days")
    global_rate = sum(row[3] for row in train) / len(train)
    counts = defaultdict(lambda: [0, 0])
    for day, airport, hour, disrupted in train:
        group = counts[(day.weekday(), hour // 4)]
        group[0] += disrupted
        group[1] += 1
    # Smoothing protects sparse groups and uses training observations only.
    prior = 25
    predictions = []
    for day, airport, hour, outcome in test:
        successes, count = counts[(day.weekday(), hour // 4)]
        prediction = (successes + prior * global_rate) / (count + prior)
        predictions.append((day, hour, outcome, prediction))
    baseline = sum((global_rate - row[2]) ** 2 for row in predictions) / len(predictions)
    score = sum((row[3] - row[2]) ** 2 for row in predictions) / len(predictions)
    return cutoff, train, predictions, global_rate, baseline, score


def build_report(flights, rejected, airport, source, share, cars, staff, test_days, gap_days=30):
    cutoff, train, predictions, rate, baseline, score = evaluate(flights, gap_days)
    available_days = sorted({row[0] for row in predictions})
    selected = set(available_days[-test_days:])
    windows = defaultdict(lambda: [0, 0, 0.0])
    for day, hour, outcome, prediction in predictions:
        if day in selected:
            item = windows[(day, hour)]
            item[0] += 1
            item[1] += outcome
            item[2] += prediction
    rows = []
    for (day, hour), (count, actual, expected) in sorted(windows.items()):
        hypothetical_customers = expected * share
        vehicles = math.ceil(hypothetical_customers / cars)
        agents = math.ceil(hypothetical_customers / staff)
        rows.append({"date": day.isoformat(), "scheduled_arrival_hour": hour,
                     "flights": count, "observed_disruptions": actual,
                     "expected_disruptions": round(expected, 2),
                     "illustrative_customers": round(hypothetical_customers, 2),
                     "illustrative_vehicle_units": vehicles, "illustrative_agent_units": agents})
    return {"source": source, "airport": airport, "target": "Cancellation, diversion, or arrival at least 15 minutes late",
            "cutoff": cutoff.isoformat(), "gap_days": gap_days, "gap_flights": len(flights) - len(train) - len(predictions), "training_flights": len(train),
            "test_flights": len(predictions), "train_start": train[0][0].isoformat(),
            "train_end": train[-1][0].isoformat(), "test_end": predictions[-1][0].isoformat(),
            "rejected_rows": rejected, "training_disruption_rate": round(rate, 5),
            "baseline_brier": round(baseline, 5), "model_brier": round(score, 5),
            "model": "Smoothed historical disruption rate by scheduled local arrival hour and weekday",
            "assumptions": {"customers_per_disrupted_flight": share, "customers_per_vehicle_unit": cars,
                            "customers_per_agent_unit": staff},
            "scenario_days": len(selected), "windows": rows}


def write_html(report, output):
    def escape(value):
        return html.escape(str(value))

    fields = ("date", "scheduled_arrival_hour", "flights", "observed_disruptions",
              "expected_disruptions", "illustrative_customers", "illustrative_vehicle_units",
              "illustrative_agent_units")
    rows = "".join("<tr>" + "".join(f"<td>{escape(item[key])}</td>" for key in fields)
                   + "</tr>" for item in report["windows"])
    a = report["assumptions"]
    difference = report["model_brier"] - report["baseline_brier"]
    if difference < 0:
        comparison = "The model scored better than the baseline on this test period."
    elif difference > 0:
        comparison = "The baseline scored better than the model on this test period."
    else:
        comparison = "The model and baseline have the same rounded score on this test period."
    source_note = "Fictional example" if report["source"].startswith("Fictional") else "Historical input"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Airport disruption planner</title>
<style>
:root{{color-scheme:light;--ink:#142839;--muted:#526a78;--line:#d8e1e4;--accent:#087d79}}
*{{box-sizing:border-box}}body{{margin:0;background:#f4f7f6;color:var(--ink);font:16px/1.55 system-ui,sans-serif}}
main{{max-width:1260px;margin:auto;padding:48px 24px 64px}}header{{border-bottom:1px solid var(--line);padding-bottom:28px}}
.eyebrow{{color:var(--accent);font-size:.75rem;font-weight:750;letter-spacing:.1em;text-transform:uppercase}}
h1{{font-size:clamp(2.1rem,5vw,3.5rem);line-height:1.08;margin:12px 0}}h2{{font-size:1.3rem;margin:0 0 12px}}
p{{max-width:850px;margin:10px 0;color:var(--muted)}}.badge{{display:inline-block;border:1px solid #aad4cc;border-radius:50px;padding:4px 12px;color:#0a6966;background:#e7f5f1;font-size:.8rem;font-weight:700}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:24px 0}}
.card,.panel{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:22px}}.card small{{display:block;color:var(--muted);font-size:.82rem}}.value{{font-size:1.8rem;font-weight:730}}
.panel{{margin:16px 0}}.comparison{{color:var(--ink);font-weight:650}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}.grid .panel{{margin:0}}
.tablewrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}}th,td{{padding:12px 14px;text-align:right;border-bottom:1px solid #e8eeef}}th{{font-size:.76rem;color:var(--muted);font-weight:700}}td:first-child,th:first-child{{text-align:left}}footer{{margin-top:28px;color:var(--muted);font-size:.85rem}}
</style></head><body><main>
<header><div class="eyebrow">Airport operations research</div><h1>Disruption planner</h1>
<p>Historical flight disruption patterns and an illustrative operations scenario for {escape(report['airport'])}.</p><span class="badge">{escape(source_note)}</span></header>
<div class="cards"><div class="card"><small>Training flights</small><div class="value">{report['training_flights']:,}</div></div>
<div class="card"><small>Test flights</small><div class="value">{report['test_flights']:,}</div></div>
<div class="card"><small>Baseline Brier score</small><div class="value">{report['baseline_brier']:.5f}</div></div>
<div class="card"><small>Model Brier score</small><div class="value">{report['model_brier']:.5f}</div></div></div>
<section class="panel"><div class="eyebrow">Model evaluation</div><h2>Comparison with historical average</h2>
<p class="comparison">{escape(comparison)}</p><p>Lower Brier scores indicate better probability forecasts. The model uses weekday and scheduled arrival hour. The baseline assigns every flight the training period disruption rate of {report['training_disruption_rate']:.1%}.</p>
<p>Training: {escape(report['train_start'])} to {escape(report['train_end'])}. Test: {escape(report['cutoff'])} to {escape(report['test_end'])}. A {report['gap_days']} day gap excludes {report['gap_flights']:,} flights between the periods. This gap is an assumption and does not verify publication dates.</p></section>
<section class="panel"><div class="eyebrow">Illustrative scenarios</div><h2>Hourly workload</h2>
<p>The last {report['scenario_days']} available test dates are shown. A disruption is a cancellation, diversion, or arrival at least 15 minutes late. Rows use the flight date and scheduled arrival hour, which can differ from the arrival calendar date.</p>
<div class="tablewrap"><table><thead><tr><th>Flight date</th><th>Hour</th><th>Flights</th><th>Observed disruptions</th><th>Expected disruptions</th><th>Illustrative customers</th><th>Vehicle units</th><th>Agent units</th></tr></thead><tbody>{rows}</tbody></table></div></section>
<div class="grid"><section class="panel"><h2>Scenario assumptions</h2><p>Each expected disrupted flight creates {a['customers_per_disrupted_flight']} hypothetical rental customers. One vehicle unit serves {a['customers_per_vehicle_unit']} customers and one agent unit serves {a['customers_per_agent_unit']} customers per hour.</p><p>These are workload equivalents, not predicted bookings, staffing recommendations, or a fleet allocation.</p></section>
<section class="panel"><h2>Scope and limits</h2><p>Results apply only to records in the supplied dataset. The analysis assumes the flight schedule is available in advance. It uses no real time flight or weather information.</p><p>Cancelled and diverted flights are attributed to their original scheduled destination and time. Invalid input rows across all airports: {report['rejected_rows']:,}.</p></section></div>
<footer>Data source: {escape(report['source'])}</footer></main></body></html>"""
    output.write_text(page, encoding="utf-8")


def make_demo(path):
    rng = random.Random(1729)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(REQUIRED)
        for d in range(90):
            day = date(2025, 1, 1) + timedelta(days=d)
            for hour in (8, 12, 16, 20):
                for _ in range(8):
                    chance = 0.15 + (0.12 if hour >= 16 else 0)
                    delay = rng.choice((15, 35, 70)) if rng.random() < chance else 0
                    writer.writerow([day, "EWR", hour * 100, 0, 0, delay])


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return number


def nonnegative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be finite and nonnegative")
    return number


def main():
    p = argparse.ArgumentParser(description="Analyze historical airport disruption and illustrative workload")
    p.add_argument("--input", type=Path, nargs="+")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--airport", default="EWR")
    p.add_argument("--output", type=Path, default=Path("output"))
    p.add_argument("--customers-per-disruption", type=nonnegative, default=2)
    p.add_argument("--customers-per-vehicle-unit", type=positive, default=1)
    p.add_argument("--customers-per-agent-unit", type=positive, default=4)
    p.add_argument("--scenario-days", type=int, default=3)
    p.add_argument("--gap-days", type=int, default=30, help="calendar days excluded before the test period (default: 30)")
    args = p.parse_args()
    if bool(args.input) == args.demo:
        p.error("choose either --demo or --input")
    if not 0 <= args.gap_days <= 3650:
        p.error("--gap-days must be between 0 and 3650")
    if not 1 <= args.scenario_days <= 31:
        p.error("--scenario-days must be between 1 and 31")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.demo:
        path = args.output / "fictional_flights.csv"
        make_demo(path)
        paths, source = [path], "Fictional generated flight records"
    else:
        paths, source = args.input, "User supplied historical flight records"
    try:
        flights, rejected = read_flights(paths, args.airport.strip().upper())
        report = build_report(flights, rejected, args.airport.strip().upper(), source,
                              args.customers_per_disruption, args.customers_per_vehicle_unit,
                              args.customers_per_agent_unit, args.scenario_days, args.gap_days)
        (args.output / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        write_html(report, args.output / "report.html")
    except (ValueError, OSError, csv.Error) as exc:
        p.exit(1, f"Error: {exc}\n")
    print(f"Report: {args.output / 'report.html'}")
    print(f"Model Brier: {report['model_brier']}; baseline: {report['baseline_brier']}")


if __name__ == "__main__":
    main()
