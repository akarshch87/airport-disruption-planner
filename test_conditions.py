import unittest
from urllib.error import URLError
import conditions


class ConditionsTests(unittest.TestCase):
    def test_live_events_and_weather_are_separate(self):
        def fetch(url):
            if url == conditions.FAA:
                return [{'airportId': 'EWR', 'groundStop': {'impactingCondition': 'wind'}}]
            return [{'icaoId': 'KEWR', 'rawOb': 'METAR KEWR', 'reportTime': '2026-01-01T12:00:00Z'}]
        result = conditions.snapshot('EWR', 'KEWR', fetch)
        self.assertEqual(result['faa']['advisories'][0]['type'], 'Ground stop')
        self.assertEqual(result['weather']['report']['icaoId'], 'KEWR')
        self.assertIn('METAR KEWR', conditions.render(result))

    def test_failed_feed_is_not_reported_as_no_advisory(self):
        def fetch(url):
            if url == conditions.FAA:
                raise URLError('offline')
            return []
        result = conditions.snapshot('EWR', 'KEWR', fetch)
        self.assertEqual(result['faa']['status'], 'unavailable')
        self.assertEqual(result['weather']['status'], 'no_report')
        self.assertIn('could not be checked', conditions.render(result))

    def test_unrecognized_feed_shape_is_not_treated_as_clear(self):
        result = conditions.snapshot('EWR', 'KEWR', lambda url: {'unexpected': []})
        self.assertEqual(result['faa']['status'], 'unavailable')
        self.assertEqual(result['weather']['status'], 'unavailable')

    def test_html_escapes_feed_contents(self):
        def fetch(url):
            return ([{'airportId':'EWR', 'groundStop':{'reason':'<script>alert(1)</script>'}}]
                    if url == conditions.FAA else [])
        page = conditions.render(conditions.snapshot('EWR', 'KEWR', fetch))
        self.assertNotIn('<script>alert(1)</script>', page)
        self.assertIn('&lt;script&gt;', page)


if __name__ == '__main__':
    unittest.main()
