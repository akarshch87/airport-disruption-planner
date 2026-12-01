"""Build a timestamped airport conditions page from FAA and NOAA feeds."""
import argparse
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

FAA = 'https://nasstatus.faa.gov/api/airport-events'
AWC = 'https://aviationweather.gov/api/data/metar?ids={station}&format=json'
HEADERS = {'User-Agent': 'AirportDisruptionPlanner/1.0 (public aviation conditions dashboard)', 'Accept': 'application/json'}
EVENTS = (('groundStop', 'Ground stop'), ('groundDelay', 'Ground delay program'),
          ('airportClosure', 'Airport closure'), ('arrivalDelay', 'Arrival delay'),
          ('departureDelay', 'Departure delay'), ('freeForm', 'Other FAA notice'), ('deicing', 'Deicing'))


def get_json(url):
    request = Request(url, headers=HEADERS)
    try:
        with urlopen(request, timeout=20) as response:
            if response.status == 204:
                return []
            return json.load(response)
    except HTTPError as error:
        if error.code == 204:
            return []
        raise


def snapshot(airport, station, fetch=get_json):
    if not re.fullmatch(r'[A-Z0-9]{3,4}', airport) or not re.fullmatch(r'[A-Z0-9]{4}', station):
        raise ValueError('Use a valid airport code and four character weather station code')
    result = {'airport': airport, 'station': station,
              'generated_at': datetime.now(timezone.utc).isoformat(), 'faa': {}, 'weather': {}}
    try:
        data = fetch(FAA)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ValueError('Unexpected FAA response')
        matches = [item for item in data if item.get('airportId') == airport]
        if len(matches) > 1:
            raise ValueError('Duplicate airport entries in FAA response')
        item = matches[0] if matches else {}
        advisories = []
        for key, label in EVENTS:
            event = item.get(key)
            if event is not None:
                if not isinstance(event, dict):
                    raise ValueError('Unexpected FAA advisory format')
                advisories.append({'type': label, 'details': event})
        result['faa'] = {'status': 'ok', 'retrieved_at': datetime.now(timezone.utc).isoformat(),
                         'advisories': advisories}
    except (OSError, ValueError, TypeError, URLError) as error:
        result['faa'] = {'status': 'unavailable', 'error': str(error)}
    try:
        reports = fetch(AWC.format(station=station))
        if not isinstance(reports, list) or not all(isinstance(item, dict) for item in reports):
            raise ValueError('Unexpected weather response')
        matching = [item for item in reports if item.get('icaoId') == station]
        if reports and not matching:
            raise ValueError('Weather response does not match requested station')
        result['weather'] = {'status': 'ok' if matching else 'no_report',
                             'retrieved_at': datetime.now(timezone.utc).isoformat(),
                             'report': matching[0] if matching else None}
    except (OSError, ValueError, TypeError, URLError) as error:
        result['weather'] = {'status': 'unavailable', 'error': str(error)}
    return result


def render(data):
    esc = lambda x: html.escape(str(x))
    faa = data['faa']
    if faa['status'] != 'ok':
        advisories = '<p>FAA feed unavailable. Current advisories could not be checked.</p>'
    elif not faa['advisories']:
        advisories = '<p>No advisory for this airport was listed in the FAA feed at retrieval time. This does not mean there are no flight delays.</p>'
    else:
        advisories = ''.join('<article><h3>' + esc(a['type']) + '</h3><pre>' +
                             esc(json.dumps(a['details'], indent=2, ensure_ascii=False)) + '</pre></article>'
                             for a in faa['advisories'])
    weather = data['weather']
    if weather['status'] == 'ok':
        report = weather['report']
        weather_html = '<p>' + esc(report.get('rawOb', 'No raw report')) + '</p><p>Observed: ' + esc(report.get('reportTime', 'unknown')) + '</p>'
    elif weather['status'] == 'no_report':
        weather_html = '<p>No recent weather report was returned for this station.</p>'
    else:
        weather_html = '<p>Weather feed unavailable. Current conditions could not be checked.</p>'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Airport conditions</title>
<style>body{{font:16px/1.6 system-ui;color:#16313d;background:#f2f6f5;margin:0}}main{{max-width:900px;margin:auto;padding:40px 20px}}section{{background:white;border:1px solid #d7e2e1;padding:20px;margin:18px 0;border-radius:10px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}.tag{{color:#087d79;font-weight:700}}.stale{{color:#a73622;font-weight:700}}</style></head><body><main>
<p class="tag">AIRPORT OPERATIONS</p><h1>{esc(data['airport'])} conditions</h1><p>Snapshot generated {esc(data['generated_at'])} UTC. This page is periodically refreshed and is not a flight status service.</p><p id="freshness" class="stale">Check the snapshot time before use.</p>
<section><h2>FAA airport advisories</h2>{advisories}</section><section><h2>Observed aviation weather</h2>{weather_html}</section>
<p>Sources: <a href="https://nasstatus.faa.gov/">FAA NAS Status</a> and <a href="https://aviationweather.gov/data/api/">NOAA Aviation Weather Center</a>. FAA events and weather are separate from the historical model and do not estimate bookings or staffing.</p>
<script>const age=Date.now()-Date.parse({json.dumps(data['generated_at'])});document.getElementById('freshness').textContent=age<0||age>7200000?'Snapshot may be stale. Check source sites for current conditions.':'Snapshot is less than two hours old. Check source sites for the latest conditions.';</script></main></body></html>'''


def main():
    parser = argparse.ArgumentParser(description='Create an FAA and NOAA airport conditions snapshot')
    parser.add_argument('--airport', default='EWR')
    parser.add_argument('--station', default='KEWR')
    parser.add_argument('--output', type=Path, default=Path('site'))
    args = parser.parse_args()
    try:
        data = snapshot(args.airport.strip().upper(), args.station.strip().upper())
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / 'index.html').write_text(render(data), encoding='utf-8')
        (args.output / 'conditions.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        print('FAA:', data['faa']['status'], 'Weather:', data['weather']['status'])
        if data['faa']['status'] == 'unavailable' and data['weather']['status'] == 'unavailable':
            return 1
        return 0
    except (ValueError, OSError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
