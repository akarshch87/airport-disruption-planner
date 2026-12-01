# Airport Disruption Planner

A flight disruption analysis and airport conditions dashboard for airport operations planning. The project compares a simple probabilistic model with an airport average, then translates expected disruptions into an illustrative hourly workload scenario. It runs entirely on the Python standard library.

## What it does

1. Reads flight records for one destination airport and validates dates, scheduled times and outcomes.
2. Holds out the final 20 percent of observed flight dates for testing and excludes a configurable calendar gap before the test period.
3. Estimates disruption probability from historical weekday and scheduled arrival time patterns, with smoothing toward the overall training rate.
4. Compares the model with the overall training rate using Brier score. Lower is better.
5. Produces an HTML report and a machine readable JSON file with hourly scenarios.

A disruption means a cancellation, diversion or arrival at least 15 minutes late. Cancellation and diversion are included in this project's composite measure; the 15 minute threshold applies to arrival delay.

## Current airport conditions

[View the Newark airport conditions dashboard](https://akarshch87.github.io/airport-disruption-planner/)

The published page is refreshed by a scheduled GitHub Actions workflow approximately every 30 minutes. GitHub schedules may be delayed, so always check the displayed snapshot time.

`conditions.py` retrieves current FAA airport advisories and NOAA aviation weather reports, then creates a timestamped HTML page and JSON snapshot. It does not require an API key. The data sources can be unavailable, and an absent advisory is not proof of normal operations.

```powershell
python conditions.py --airport EWR --station KEWR --output site
```

The airport is an FAA code and the station is the corresponding four character aviation weather identifier. Open `site/index.html` to view the generated snapshot. Refresh it by running the command again. The airport conditions feed does not provide individual flight status, rental bookings or fleet availability.

## Forecast a supplied schedule

`forecast.py` scores a user supplied schedule without needing outcomes for those future flights. The CSV must contain `FlightDate`, `Dest` and `CRSArrTime`. A separate file or files must contain historical flight outcomes. Forecast dates must be on or after the specified date.

```powershell
python forecast.py --history data/january.csv data/february.csv --schedule schedule.csv --as-of 2026-06-01 --airport EWR --output forecast.json
```

The default 60 day gap excludes recent history but does not guarantee historical publication dates. The schedule must be obtained separately, and its completeness and duplicates are not verified. The forecast does not incorporate current advisories or weather. These data sources are presented separately because their effects on flight disruptions have not been modeled.

## Historical evaluation

An evaluation using BTS reporting carrier records for Newark arrivals from January through June 2026 produced the following results:

| Measure | Result |
| --- | --- |
| Training period | January 1 through April 24, 2026 |
| Training flights | 38,511 |
| Excluded gap | 30 calendar days, 10,034 flights |
| Test period | May 25 through June 30, 2026 |
| Test flights | 12,288 |
| Baseline Brier score | 0.16480 |
| Model Brier score | 0.15599 |

The model scored better than the baseline in this one test period. This does not establish that it will outperform in other seasons or airports. The flight records were downloaded from the BTS table linked below on December 1, 2026. The raw data is not included in the repository. The complete numerical report is available in `evaluation_results.json`.

## Requirements

Python 3.10 or later. No packages or credentials are required.

## Run an example

```powershell
python airport_planner.py --demo --output output
```

Open `output/report.html`. The example records are generated and do not represent actual flights or rental demand.

## Run with historical flights

Download flight level CSV data from the [Bureau of Transportation Statistics on time performance table](https://www.transtats.bts.gov/DL_SelectFields.aspx?QO_fu146_anzr=&gnoyr_VQ=FGJ). Include these columns:

| BTS column | Also accepted | Meaning |
| --- | --- | --- |
| FlightDate | FL_DATE | Flight date |
| Dest | DEST | Scheduled destination airport code |
| CRSArrTime | CRS_ARR_TIME | Scheduled local arrival time as HHMM |
| Cancelled | CANCELLED | Cancellation indicator |
| Diverted | DIVERTED | Diversion indicator |
| ArrDelayMinutes | ARR_DELAY_NEW | Nonnegative arrival delay in minutes |

```powershell
python airport_planner.py --input data/january.csv data/february.csv --airport EWR --output output
```

Use several months or more of data for a meaningful holdout. Invalid rows are skipped and counted. Cancellation and diversion rows do not require an arrival delay. Files are processed locally; the program does not download data or upload it elsewhere.

## Options

| Option | Purpose | Default |
| --- | --- | --- |
| `--gap-days` | Calendar days excluded immediately before the test period | 30 |
| `--scenario-days` | Number of test dates shown in the report | 3 |
| `--customers-per-disruption` | Hypothetical customer multiplier per disrupted flight | 2 |
| `--customers-per-vehicle-unit` | Customers represented by one vehicle workload unit | 1 |
| `--customers-per-agent-unit` | Customers represented by one agent workload unit per hour | 4 |

Run `python airport_planner.py --help` for the full command line. A larger gap may require more historical data.

## Run the tests

```powershell
python -m unittest -v
```

## Interpretation and limitations

The test is retrospective. Flight dates and schedules are taken from the downloaded historical records, and the data was downloaded after the test period. The input schedule is assumed to be available ahead of time. The reporting gap is a sensitivity assumption, not proof that the training data was published by the forecast date. BTS describes its reporting and release process [here](https://www.bts.gov/explore-topics-and-geography/topics/airline-time-performance-and-causes-flight-delays). Data covers reporting carriers and does not represent all flights.

The BTS flight date generally represents the departure date. An overnight flight can therefore appear on a different date from its scheduled arrival. Cancelled and diverted flights are attributed to the original scheduled destination and hour. The program does not use weather or live flight updates.

The customer multiplier is a user supplied scenario assumption, not an observed conversion rate. Vehicle and agent figures are hourly workload equivalents, not actual fleet availability, recommended staffing, or predicted bookings. The model should be compared with the baseline on real held out data before making claims about its usefulness.
