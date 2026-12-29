"""Verify the relationship between Solcast metadata and the dashboard order."""
import json
import unittest

from solcast_resources.lib.solar_sites import parse_site_details, parse_sites


def details(*sites):
    return parse_site_details(json.dumps({"sites": sites}).encode("utf-8"))


class SiteDetails(unittest.TestCase):
    def test_only_display_fields_ordered_like_dashboard(self):
        se = dict(resource_id="z", name="[B]Garage[/B]\n 1", azimuth="-134.5",
                  latitude=48, longitude=12, api_key="private")
        sw = dict(resource_id="a", name="Haus", azimuth=135)
        expected = [dict(id="z", label="Südost", name="Garage 1", azimuth=-134.5,
                         direction="Südost"),
                    dict(id="a", label="Südwest", name="Haus", azimuth=135,
                         direction="Südwest")]
        for rows in [(se, sw), (sw, se)]:
            raw = json.dumps({"sites": [dict(is_sample=True), *rows]})
            self.assertEqual(parse_site_details(raw), expected)
            self.assertEqual(parse_sites(raw), [(s["id"], s["label"]) for s in expected])

    def test_unknown_angle_is_not_inferred_from_name(self):
        for value in (None, ""):
            self.assertEqual(details(dict(resource_id="a", name="Nord", azimuth=value)),
                             [dict(id="a", label="Nord", name="Nord", azimuth=None, direction="")])
        self.assertEqual(details(dict(resource_id="a", azimuth=0)),
                         [dict(id="a", label="Nord", name="", azimuth=0, direction="Nord")])

    def test_matching_directions_keep_orientation_when_labels_change(self):
        for names, labels in [(("Haus", "Garage"), ["Haus", "Garage"]),
                              (("", ""), ["Ost 1", "Ost 2"])]:
            sites = details(dict(resource_id="b", azimuth=-95, name=names[1]),
                            dict(resource_id="a", azimuth=-85, name=names[0]))
            self.assertEqual([s["label"] for s in sites], labels)
            self.assertEqual([s["direction"] for s in sites], ["Ost", "Ost"])
            self.assertEqual([s["azimuth"] for s in sites], [-85, -95])

    def test_duplicate_ids_with_different_angles_are_ambiguous(self):
        site = dict(resource_id="a", azimuth=-135)
        with self.assertRaises(ValueError):
            details(site, dict(site, azimuth=-132))
