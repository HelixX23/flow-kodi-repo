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
    def draw(self, hour, names, first=0, updated=START, day=0, powers=None):
        now = START + hour * 3600
        if powers is None:
            powers = [[power if 18 <= i % 48 < 32 else 0 for i in range(96)]
                      for power in (1, 2)[:len(names)]]
        sites = [[(START + (i + 1) * 1800, p) for i, p in enumerate(roof) if i >= first]
                 for roof in powers]
        week = build(sites, now)
        labels = []

        class InspectSurface(Surface):
            def text(self, value, *args, **kwargs):
                labels.append(value)
                return super().text(value, *args, **kwargs)

        with patch.object(home_panel, 'Surface', InspectSurface):
            frame = home_panel.render(week, names, now, {'updated': updated}, day=day)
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

    def test_tomorrow_uses_matching_curve_peak_and_roof_totals(self):
        # 09:00 to 16:00 today, 10:30 to 16:00 tomorrow, then 10:00 to 15:00.
        roofs = [([0]*18 + [p]*14 + [0]*16 +
                  [0]*21 + [2*p]*11 + [0]*16 +
                  [0]*20 + [p]*10 + [0]*18) for p in (1, 2)]
        labels = self.draw(21, ['Haus', 'Garage'], day=1, powers=roofs)
        for label in ('Morgen erwartet', '33,0', 'Übermorgen', '15,0 kWh', 'Stand 00:00',
                      '6 kW', 'Spitze 10:30', '6,00', '11,0', '22,0', 'Haus', 'Garage'):
            self.assertIn(label, labels)
        for label in ('Heute erwartet', 'Jetzt geschätzt', 'Spitze 09:00', '3 kW', '21,0'):
            self.assertNotIn(label, labels)

    def test_single_roof_tomorrow_shows_half_days_and_no_current_values(self):
        labels = self.draw(21, ['Dach'], day=1)
        for label in ('Morgen erwartet', '7,0', 'Spitze 09:00', 'Bis 12 Uhr',
                      '3,0', 'Ab 12 Uhr', '4,0', 'Übermorgen', '– kWh'):
            self.assertIn(label, labels)
        for label in ('Jetzt geschätzt', 'Heute noch', 'Heute noch erwartet'):
            self.assertNotIn(label, labels)

    def test_tomorrow_preserves_zero_partial_and_missing_data(self):
        def forecast(tomorrow):
            return self.draw(21, ['Dach'], day=1, powers=[[1]*48 + tomorrow])

        missing = forecast([])
        self.assertIn('Keine Prognose für morgen', missing)
        self.assertNotIn('Keine Prognose für heute', missing)
        partial = forecast([None]*24 + [1]*24)
        self.assertIn('–', partial)
        self.assertIn('12,0', partial)
        self.assertNotIn('Heute noch erwartet', partial)
        zero = forecast([0]*48)
        self.assertIn('0,0', zero)
        self.assertIn('0,00', zero)
        self.assertNotIn('Keine Prognose für morgen', zero)
