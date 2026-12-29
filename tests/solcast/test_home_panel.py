"""Exercise the actual strip renderer with deterministic local half-hour data."""
import struct
import unittest
from datetime import datetime
from unittest.mock import patch

from solcast_resources.lib import home_panel
from solcast_resources.lib.display import Surface
from solcast_resources.lib.solar_model import build

START = int(datetime(2026, 6, 16).timestamp())


class HomePanelTests(unittest.TestCase):
    def draw(self, hour, names, first=0, updated=START):
        now = START + hour * 3600
        sites = [[(START + (i + 1) * 1800, power if 18 <= i % 48 < 32 else 0)
                  for i in range(first, 96)] for power in (1, 2)[:len(names)]]
        week = build(sites, now)
        labels = []

        class InspectSurface(Surface):
            def text(self, value, *args, **kwargs):
                labels.append(value)
                return super().text(value, *args, **kwargs)

        with patch.object(home_panel, 'Surface', InspectSurface):
            frame = home_panel.render(week, names, now, {'updated': updated})
        self.assertEqual(frame[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(struct.unpack('>II', frame[16:24]), (1680, 256))
        return labels

    def test_two_roofs_show_daily_energy_and_change_to_peak_after_production(self):
        names = ['Haus', 'Garage']
        day = self.draw(11, names)
        for label in ('Gesamt', 'Heute erwartet', '21,0', '21,0 kWh', 'Jetzt geschätzt',
                      '3,00', '7,0', '14,0', 'Stand 00:00', 'Haus', 'Garage'):
            self.assertIn(label, day)
        night = self.draw(20, names)
        self.assertNotIn('Jetzt geschätzt', night)
        self.assertIn('Spitze 09:00', night)

    def test_no_inflated_totals_for_partial_data(self):
        labels = self.draw(13, ['Ost', 'West'], first=24, updated=START - 3600)
        self.assertIn('Heute noch erwartet', labels)
        self.assertIn('Stand 15.06. 23:00', labels)
        for energy in ('9,0', '3,0', '6,0'):
            self.assertIn(energy, labels)
        self.assertNotIn('Heute erwartet', labels)
        self.assertNotIn('21,0', labels)

    def test_single_roof_and_missing_today(self):
        names = ['Südwest mit einem sehr langen Namen']
        full = self.draw(13, names)
        self.assertNotIn('Gesamt', full)
        self.assertIn('Heute noch', full)
        self.assertIn('Spitze 09:00', full)
        partial = self.draw(13, names, first=24)
        self.assertIn('Spitze morgen', partial)
        self.assertNotIn('Heute noch', partial)
        tomorrow = self.draw(13, names, first=48, updated=None)
        self.assertIn('Keine Prognose für heute', tomorrow)
        self.assertIn('7,0 kWh', tomorrow)
        self.assertIn('–', tomorrow)
        self.assertIn('Stand –', tomorrow)
