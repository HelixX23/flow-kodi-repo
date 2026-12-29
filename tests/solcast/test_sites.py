"""Tests for Solcast rooftop discovery. All API responses are synthetic."""
import json
import unittest

from solcast_resources.lib.solar_sites import parse_sites


def response(*sites, **meta):
    return json.dumps(dict(meta, sites=sites)).encode("utf-8")


class SiteDiscovery(unittest.TestCase):
    def test_southeast_before_southwest_regardless_of_server_order(self):
        se = dict(resource_id="z-ost", name="Haus 1", azimuth=-135)
        sw = dict(resource_id="a-west", name="Haus 2", azimuth="135")
        for rows in [(se, sw), (sw, se)]:
            data = response(*rows, page_count=1, current_page=1, total_records=2)
            self.assertEqual(parse_sites(data), [("z-ost", "Südost"), ("a-west", "Südwest")])

    def test_sample_sites_are_excluded_before_checking_ids_or_azimuth(self):
        real = dict(resource_id="real", azimuth=180, is_sample=False, tags=["private"])
        for flag in ["is_sample", "is_sample_site", "is_fallback", "is_fallback_site"]:
            raw = response({"tags": ["-solcast-sample-site"]}, real,
                           {"tags": ["-solcast-fallback-site"]}, {flag: "true"})
            self.assertEqual(parse_sites(raw), [("real", "Süd")])
        with self.assertRaisesRegex(ValueError, "Keine eigene"):
            parse_sites(response({"is_sample": True}))

    def test_all_directions_and_wraparound(self):
        for azimuth, direction in [(0, "Nord"), (-45, "Nordost"), (-90, "Ost"),
                                   (-180, "Süd"), (90, "West"), (45, "Nordwest")]:
            self.assertEqual(parse_sites(response(dict(resource_id="id", azimuth=azimuth))),
                             [("id", direction)])

    def test_same_direction_and_missing_azimuth(self):
        sites = [dict(resource_id="b", azimuth=-90), dict(resource_id="a", azimuth=-90)]
        self.assertEqual(parse_sites(response(*sites)), [("a", "Ost 1"), ("b", "Ost 2")])
        sites[0]["name"], sites[1]["name"] = "Dach", "Garage"
        self.assertEqual(parse_sites(response(*sites)), [("a", "Garage"), ("b", "Dach")])
        self.assertEqual(parse_sites(response(dict(resource_id="one"))), [("one", "Anlage")])
        self.assertEqual(parse_sites(response(dict(resource_id="a", name="Süd West"),
                                              dict(resource_id="z", name="Süd Ost"))),
                         [("z", "Süd Ost"), ("a", "Süd West")])

    def test_no_kodi_markup_coordinates_or_account_fields(self):
        private = dict(resource_id="clean", name="[B]Garten[/B]\n Dach", latitude=48.2,
                       longitude=12.8, api_key="private-value")
        self.assertEqual(parse_sites(response(private)), [("clean", "Garten Dach")])
        private["name"] = "a"*1024
        self.assertEqual(len(parse_sites(response(private))[0][1]), 36)

    def test_duplicates_and_ambiguous_lists(self):
        site = dict(resource_id="test", azimuth=-90)
        self.assertEqual(parse_sites(response(site, site)), [("test", "Ost")])
        for raw in [response(site, dict(site, azimuth=90)),
                    response(site, dict(site, resource_id="TEST")),
                    response(site, dict(resource_id="a"), dict(resource_id="b")),
                    response(site, page_count=2), response(site, current_page=2),
                    response(site, total_records=4)]:
            with self.assertRaises(ValueError):
                parse_sites(raw)

    def test_invalid_or_untrusted_data_never_echoed(self):
        site = dict(resource_id="valid")
        cases = [b"", b"\xff", b"private-value", b"{}", b"null", b"[]", b'{"sites": {}}',
                 response(), response(site, None), response(site, {}), response(site, {"tags": 1}),
                 response(dict(site, name=123))]
        for value in ("private-value/../", "", "a"*129, "a?b", "a\n", [], 1):
            cases.append(response(site, dict(resource_id=value)))
        for angle in (float("nan"), float("inf"), False, {}, 181, -181, "private-value"):
            cases.append(response(dict(site, azimuth=angle)))
        for raw in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as fault:
                    parse_sites(raw)
                self.assertNotIn("private-value", str(fault.exception))


if __name__ == "__main__":
    unittest.main()
