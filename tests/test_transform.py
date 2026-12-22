"""Tests for orbit categorization and DataFrame transforms."""

import datetime
import unittest

import pandas as pd

from spacex_graphs.parsing import LaunchRecord
from spacex_graphs.transform import (
    DAYS_IN_LEAP_YEAR,
    LaunchFrame,
    build_cumulative_frame,
    build_dataframe,
    by_year_caption,
    by_year_summary,
    calendar_day,
    categorize_starlink,
    category_changes,
    chart_caption,
    clean_orbit_category,
    cumulative_caption,
    cumulative_summary,
    launch_succeeded,
    payload_mass_by_year_orbit,
    unrecognized_orbits,
    years_missing_mass,
)
from spacex_graphs.validation import PublishedLaunch


class TestCleanOrbitCategory(unittest.TestCase):
    def test_known_orbits_map_to_categories(self):
        self.assertEqual(clean_orbit_category("GTO"), "GTO/GEO")
        self.assertEqual(clean_orbit_category("LEO (ISS)"), "LEO (Other)")
        self.assertEqual(clean_orbit_category("LEO (Starlink)"), "LEO (Starlink)")

    def test_footnote_brackets_removed(self):
        self.assertEqual(clean_orbit_category("GTO[338]"), "GTO/GEO")

    def test_unknown_orbit_falls_back_to_other(self):
        self.assertEqual(clean_orbit_category("Nowhere"), "Other")

    def test_starship_test_flight_dash(self):
        self.assertEqual(clean_orbit_category("—"), "Transatmospheric")

    def test_suborbital_is_transatmospheric(self):
        self.assertEqual(clean_orbit_category("Suborbital[19]"), "Transatmospheric")
        self.assertEqual(clean_orbit_category("Sub-orbital[8]"), "Transatmospheric")

    def test_starlink_on_suborbital_trajectory_is_transatmospheric(self):
        self.assertEqual(
            clean_orbit_category("Transatmospheric (Starlink)"), "Transatmospheric"
        )
        self.assertEqual(
            clean_orbit_category("Suborbital (Starlink)"), "Transatmospheric"
        )

    def test_unmapped_leo_variants_fall_back_to_leo(self):
        self.assertEqual(clean_orbit_category("Elliptical LEO"), "LEO (Other)")
        self.assertEqual(clean_orbit_category("Low Earth orbit"), "LEO (Other)")
        self.assertEqual(
            clean_orbit_category("Elliptical LEO (Starlink)"), "LEO (Starlink)"
        )

    def test_en_dash_and_footnote_variants(self):
        self.assertEqual(clean_orbit_category("Sun–Earth L1 insertion"), "Other")
        self.assertEqual(
            clean_orbit_category(
                "Heliocentric 0.99–1.67 AU[248] (close to Mars transfer orbit)"
            ),
            "Heliocentric",
        )

    def test_case_insensitive_lookup_and_pattern_fallbacks(self):
        for raw, expected in (
            ("HEo FOR P/2 ORBIT", "Other"),
            ("low earth orbit[42]", "LEO (Other)"),
            (" polar sso ", "SSO (Other)"),
            ("super-synchronous gto", "GTO/GEO"),
            ("transfer to geo", "GTO/GEO"),
            ("inclined meo", "MEO"),
            ("Medium Earth orbit", "MEO"),
            ("Geostationary orbit", "GTO/GEO"),
            ("Sun-synchronous orbit", "SSO (Other)"),
            ("Sub–orbital trajectory", "Transatmospheric"),
            ("transatmospheric test", "Transatmospheric"),
            ("Heliocentric (Mars flyby)[7]", "Heliocentric"),
            ("heliocentric 1 AU", "Heliocentric"),
            ("BLT to lunar orbit", "BLT"),
            ("Ballistic Lunar Transfer via L1", "BLT"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(clean_orbit_category(raw), expected)


class TestCategorizeStarlink(unittest.TestCase):
    def test_starlink_payload_tagged(self):
        self.assertEqual(categorize_starlink("Starlink 6-1", "LEO"), "LEO (Starlink)")

    def test_other_payload_unchanged(self):
        self.assertEqual(categorize_starlink("Crew Dragon", "LEO"), "LEO (Other)")

    def test_starlink_tag_not_doubled(self):
        self.assertEqual(
            categorize_starlink("20 Starlink V3", "LEO (Starlink)"), "LEO (Starlink)"
        )

    def test_starlink_is_recognized_in_any_case(self):
        for payload in ("STARLINK Group 6-1", "starlink v2 mini", "Starlink"):
            with self.subTest(payload=payload):
                self.assertEqual(categorize_starlink(payload, "LEO"), "LEO (Starlink)")

    def test_starship_starlink_flights(self):
        for orbit, expected in (
            ("—", "Transatmospheric"),
            ("Transatmospheric", "Transatmospheric"),
            ("GEO", "GTO/GEO"),
            ("MEO", "MEO"),
            ("Ballistic lunar transfer (BLT)", "BLT"),
            ("LEO / MEO", "Other"),
            ("Polar (Retrograde)", "LEO (Starlink)"),
            ("SSO", "SSO (Starlink)"),
        ):
            with self.subTest(orbit=orbit):
                self.assertEqual(categorize_starlink("20 Starlink V3", orbit), expected)


class TestOrbitCategories(unittest.TestCase):
    def test_every_mapping_value_is_a_known_category(self):
        from spacex_graphs.config import ORBIT_CATEGORIES, ORBIT_MAPPING

        unknown = sorted(set(ORBIT_MAPPING.values()) - set(ORBIT_CATEGORIES))
        self.assertEqual(unknown, [])

    def test_fallbacks_are_known_categories(self):
        from spacex_graphs.config import ORBIT_CATEGORIES

        for orbit in ("Elliptical LEO", "Elliptical LEO (Starlink)", "Nowhere", ""):
            with self.subTest(orbit=orbit):
                self.assertIn(clean_orbit_category(orbit), ORBIT_CATEGORIES)

    def test_every_category_has_a_color_in_legend_order(self):
        from spacex_graphs.config import ORBIT_CATEGORIES
        from spacex_graphs.plotting import ORBIT_COLORS

        self.assertEqual(tuple(ORBIT_COLORS), ORBIT_CATEGORIES)


EXPECTED_ORBIT_MAPPING = {
    "Ballistic lunar transfer (BLT)": "BLT",
    "BLT": "BLT",
    "Classified": "Other",
    "GEO": "GTO/GEO",
    "GTO": "GTO/GEO",
    "HEO for P/2 orbit": "Other",
    "Heliocentric": "Heliocentric",
    "Heliocentric 0.99–1.67 AU (close to Mars transfer orbit)": "Heliocentric",
    "High Elliptical HEO": "Other",
    "LEO": "LEO (Other)",
    "LEO (ISS)": "LEO (Other)",
    "LEO (Starlink)": "LEO (Starlink)",
    "LEO / MEO": "Other",
    "MEO": "MEO",
    "Molniya": "Other",
    "PO": "LEO (Other)",
    "Polar": "LEO (Other)",
    "Polar LEO": "LEO (Other)",
    "Polar orbit": "LEO (Other)",
    "Polar orbit LEO": "LEO (Other)",
    "Polar (Retrograde)": "LEO (Other)",
    "Retrograde LEO": "LEO (Other)",
    "SSO": "SSO (Other)",
    "SSO (Starlink)": "SSO (Starlink)",
    "Sub-orbital": "Transatmospheric",
    "Suborbital": "Transatmospheric",
    "Sun–Earth L1": "Other",
    "Sun–Earth L1 insertion": "Other",
    "Sun–Earth L2": "Other",
    "Sun–Earth L2 injection": "Other",
    "TLI": "Other",
    "Transatmospheric": "Transatmospheric",
    "—": "Transatmospheric",
    "Suborbital (Starlink)": "Transatmospheric",
    "Sub-orbital (Starlink)": "Transatmospheric",
    "Transatmospheric (Starlink)": "Transatmospheric",
}


class TestOrbitMappingTable(unittest.TestCase):
    """Pins these entries, so recategorizing an orbit is a deliberate change.

    Mapping a new orbit needs no change here.
    """

    def test_pinned_entries_are_unchanged(self):
        from spacex_graphs.config import ORBIT_MAPPING

        self.assertLessEqual(set(EXPECTED_ORBIT_MAPPING), set(ORBIT_MAPPING))
        # Looked up as launches are, in case a new key differs only in case
        self.assertEqual(
            {orbit: clean_orbit_category(orbit) for orbit in EXPECTED_ORBIT_MAPPING},
            EXPECTED_ORBIT_MAPPING,
        )

    def test_starlink_payloads_take_the_starlink_category(self):
        for orbit, expected in [
            ("LEO", "LEO (Starlink)"),
            ("SSO", "SSO (Starlink)"),
            ("Suborbital", "Transatmospheric"),
        ]:
            with self.subTest(orbit=orbit):
                self.assertEqual(
                    categorize_starlink("Starlink Group 1", orbit), expected
                )


class TestOrbitMapping(unittest.TestCase):
    def test_every_mapping_key_is_reachable(self):
        # clean_orbit_category strips "[...]" footnotes before the lookup, so a
        # key containing brackets could never match
        from spacex_graphs.config import ORBIT_MAPPING

        unreachable = [key for key in ORBIT_MAPPING if "[" in key]
        self.assertEqual(unreachable, [])

    def test_both_blt_spellings_map_to_blt(self):
        self.assertEqual(clean_orbit_category("BLT"), "BLT")
        self.assertEqual(clean_orbit_category("Ballistic lunar transfer (BLT)"), "BLT")


def _launch(when, mass, orbit="LEO", payload="Sat"):
    return LaunchRecord(when.year, orbit, payload, mass, when, "Falcon 9")


class TestUnrecognizedOrbits(unittest.TestCase):
    def test_lists_each_launch_that_no_category_recognizes(self):
        when = datetime.datetime(2026, 5, 1)
        orbits = ["LEO", "Nowhere", "Molniya", "inclined meo", "Nowhere", ""]
        launches = [_launch(when, 1, orbit=orbit) for orbit in orbits]
        self.assertEqual(unrecognized_orbits(launches), ["Nowhere", "Nowhere", ""])


class TestCategoryChanges(unittest.TestCase):
    def _published(self, launch):
        return PublishedLaunch(
            launch.launch_datetime.date(),
            launch.vehicle,
            launch.payload,
            launch.orbit,
            launch.payload_mass,
            True,
        )

    def test_describes_published_launches_in_a_new_category(self):
        when = datetime.datetime(2026, 5, 1, 9)
        starlink = _launch(when, 1, payload="Starlink: Group 1")
        other = _launch(when.replace(hour=20), 1, payload="Sat")
        published = [self._published(r) for r in (starlink, other)]
        # Order, times, new launches and text in the same category don't matter
        retimed = other._replace(launch_datetime=when.replace(hour=21), orbit="Polar")
        new = _launch(when.replace(hour=23), 1, orbit="GTO")
        self.assertEqual(category_changes([new, retimed, starlink], published), [])
        # Without its prefix, a Starlink launch would move to "LEO (Other)"
        renamed = starlink._replace(payload="Group 1")
        self.assertEqual(
            category_changes([renamed, other], published),
            ["2026-05-01 Falcon 9: LEO (Starlink) -> LEO (Other)"],
        )
        self.assertEqual(
            category_changes([renamed, other._replace(orbit="SSO")], published),
            ["2026-05-01 Falcon 9: LEO (Starlink) -> SSO (Other)"],
        )


class TestUnreportedMass(unittest.TestCase):
    def _year(self, year, known, unreported):
        when = datetime.datetime(year, 5, 1)
        return [_launch(when, 1)] * known + [_launch(when, None)] * unreported

    def test_years_with_over_a_tenth_unreported_are_missing_mass(self):
        failure = _launch(datetime.datetime(2023, 5, 1), None)._replace(
            outcome="Failure"
        )
        df = build_dataframe(
            [
                *self._year(2010, 0, 1),
                *[*self._year(2023, 4, 0), failure],  # counts as 0 kg regardless
                *self._year(2024, 9, 1),  # exactly a tenth
                *self._year(2025, 8, 1),
                *self._year(2026, 5, 0),
            ]
        )
        self.assertEqual(years_missing_mass(df), {2010, 2025})

    def test_only_a_chart_with_marked_years_explains_the_mark(self):
        self.assertEqual(by_year_caption("Source.", frozenset()), "Source.")
        self.assertEqual(
            by_year_caption("Source.", {2026}),
            "Source.\n* Low total: over 10% of that year's successful launches "
            "have no reported mass.",
        )

    def test_only_a_chart_with_ticks_explains_them(self):
        for unreported, expected in (
            (0, "Source."),
            (1, "Source. Ticks mark these launches."),
        ):
            df = build_dataframe(self._year(2026, 1, unreported))
            frame = build_cumulative_frame(df, datetime.date(2026, 8, 1))
            with self.subTest(unreported=unreported):
                self.assertEqual(cumulative_caption("Source.", frame), expected)

    def test_the_summary_names_the_marked_years(self):
        frame = payload_mass_by_year_orbit(build_dataframe(self._year(2026, 1, 1)))
        self.assertNotIn("asterisk", by_year_summary(frame, 2026))
        self.assertTrue(
            by_year_summary(frame, 2026, {2026, 2010}).endswith(
                " Marked with an asterisk: 2010, 2026."
            )
        )

    def test_cumulative_points_flag_successes_without_a_mass(self):
        when = datetime.datetime(2026, 5, 1)
        unreported = _launch(when.replace(month=6), None)
        failure = _launch(when.replace(month=7), None)._replace(outcome="Failure")
        df = build_dataframe([_launch(when, 1), unreported, failure])
        frame = build_cumulative_frame(df, datetime.date(2026, 8, 1))
        self.assertEqual(
            frame["MassUnreported"].tolist(), [False, False, True, False, False]
        )


class TestBuildDataFrame(unittest.TestCase):
    def test_keeps_raw_orbit_alongside_category(self):
        df = build_dataframe([_launch(datetime.datetime(2024, 1, 5), 1, "GTO[12]")])
        self.assertEqual(df.loc[0, "RawOrbit"], "GTO[12]")
        self.assertEqual(df.loc[0, "Orbit"], "GTO/GEO")

    def test_grouping_sums_mass_per_year_and_category(self):
        df = build_dataframe(
            [
                _launch(datetime.datetime(2024, 1, 5), 100, payload="A"),
                _launch(datetime.datetime(2024, 2, 5), 200, payload="B"),
                _launch(datetime.datetime(2024, 3, 5), 50, orbit="GTO", payload="C"),
            ]
        )
        grouped = payload_mass_by_year_orbit(df)
        self.assertEqual(list(grouped.columns), ["Year", "Orbit", "PayloadMass"])
        self.assertEqual(
            sorted(zip(grouped["Orbit"], grouped["PayloadMass"], strict=True)),
            [("GTO/GEO", 50), ("LEO (Other)", 300)],
        )

    def test_only_successful_launches_with_known_mass_count(self):
        when = datetime.datetime(2024, 1, 5)
        df = build_dataframe(
            [
                LaunchRecord(2024, "LEO", "A", 100, when, "Falcon 9", "Success"),
                LaunchRecord(2024, "LEO", "B", 200, when, "Falcon 9", "Failure"),
                LaunchRecord(2024, "LEO", "C", None, when, "Falcon 9", "Success"),
            ]
        )
        self.assertEqual(list(df["PayloadMass"]), [100, 0, 0])
        self.assertEqual(df["ReportedMass"].tolist()[:2], [100, 200])
        self.assertTrue(df["ReportedMass"].isna().iloc[2])

    def test_outcome_classification(self):
        for outcome, counts in [
            ("Success", True),
            ("Successful simulated failure", True),
            ("Failure", False),
            ("Precluded (pre-flight failure)", False),
            ("Unsuccessful", False),
            ("Partial success", False),
            ("Success (partial failure)", False),
            ("Success (payload failure)", False),
            ("success", True),
        ]:
            with self.subTest(outcome=outcome):
                self.assertEqual(launch_succeeded(outcome), counts)


class TestChartCaption(unittest.TestCase):
    def test_names_the_source_latest_launch_and_unknown_masses(self):
        df = build_dataframe(
            [
                LaunchRecord(
                    2026, "LEO", "A", 100, datetime.datetime(2026, 9, 2), "F9"
                ),
                LaunchRecord(
                    2026, "LEO", "NROL", None, datetime.datetime(2026, 8, 1), "F9"
                ),
                # Failed launches already count 0, so they aren't "unknown"
                LaunchRecord(
                    2026,
                    "LEO",
                    "B",
                    None,
                    datetime.datetime(2026, 7, 1),
                    "F9",
                    "Failure",
                ),
            ]
        )
        caption = chart_caption(df)
        self.assertIn("Wikipedia contributors", caption)
        self.assertIn("CC BY-SA 4.0", caption)
        self.assertIn("through 2 September 2026", caption)
        self.assertIn("1 successful launch with no reported", caption)
        self.assertIn("counts as 0 kg", caption)

    def test_multiple_unknown_masses_use_plural(self):
        launch = _launch(datetime.datetime(2026, 5, 1), None)
        caption = chart_caption(build_dataframe([launch, launch]))
        self.assertIn("2 successful launches", caption)
        self.assertIn("count as 0 kg", caption)

    def test_gives_the_latest_two_years_shares_of_unknown_masses(self):
        def launches(year, known, unknown):
            when = datetime.datetime(year, 5, 1)
            return [_launch(when, 1)] * known + [_launch(when, None)] * unknown

        failed = _launch(datetime.datetime(2026, 5, 1), None)._replace(
            outcome="Failure"
        )
        older, last, latest = (
            launches(2024, 1, 4),
            launches(2025, 9, 1),
            launches(2026, 3, 2),
        )
        for records, expected in (
            (
                [*older, *last, *latest, failed],
                "7 successful launches with no reported payload mass "
                "count as 0 kg,\nincluding 2 of 5 in 2026 and 1 of 10 in 2025.",
            ),
            ([*older, *last, *launches(2026, 3, 0)], "including 1 of 10 in 2025."),
            ([*older, *launches(2026, 3, 0)], "4 successful launches"),
            (launches(2026, 3, 0), "count as 0 kg."),
        ):
            with self.subTest(expected=expected):
                caption = chart_caption(build_dataframe(records))
                self.assertIn(expected, caption)
                self.assertEqual("including" in caption, "including" in expected)

    def test_empty_frames_have_no_latest_date(self):
        for frame in (LaunchFrame(pd.DataFrame()), build_dataframe([])):
            caption = chart_caption(frame)
            self.assertIn("CC BY-SA 4.0", caption)
            self.assertIn("No launches available", caption)


class TestCalendarDay(unittest.TestCase):
    def test_every_date_has_its_leap_year_day(self):
        for date, expected in (
            (datetime.date(2025, 1, 1), 1),
            (datetime.date(2025, 2, 28), 59),
            (datetime.date(2024, 2, 28), 59),
            (datetime.date(2024, 2, 29), 60),
            (datetime.date(2024, 3, 1), 61),
            (datetime.date(2025, 3, 1), 61),
            (datetime.date(2026, 10, 3), 277),
            (datetime.date(2024, 12, 31), 366),
            (datetime.date(2025, 12, 31), 366),
        ):
            with self.subTest(date=date):
                self.assertEqual(calendar_day(date), expected)

    def test_a_date_has_the_same_day_in_every_year(self):
        for month, day in ((1, 31), (3, 1), (7, 4), (12, 31)):
            days = {
                calendar_day(datetime.date(year, month, day))
                for year in range(2017, 2031)
            }
            with self.subTest(month=month, day=day):
                self.assertEqual(len(days), 1)


class TestSummaries(unittest.TestCase):
    TODAY = datetime.date(2026, 10, 3)

    def _df(self):
        return build_dataframe(
            [
                _launch(datetime.datetime(2024, 5, 1), 1_000),
                _launch(datetime.datetime(2025, 5, 1), 2_500_000),
                _launch(datetime.datetime(2026, 5, 1), 3_000_000),
            ]
        )

    def test_bar_chart_summary_names_the_years_and_totals(self):
        summary = by_year_summary(payload_mass_by_year_orbit(self._df()), 2026)
        self.assertEqual(
            summary,
            "Stacked bar chart of the payload mass SpaceX launched each year from "
            "2024 to 2026, split by destination orbit. The heaviest full year is "
            "2025, with 2,500,000 kg. 2026 so far totals 3,000,000 kg.",
        )

    def test_cumulative_summary_names_year_end_totals(self):
        frame = build_cumulative_frame(self._df(), self.TODAY)
        self.assertEqual(
            cumulative_summary(frame, self.TODAY),
            "Line chart of the cumulative payload mass SpaceX launched over each "
            "year from 2024 to 2026, one line per year on a shared calendar. "
            "Year-end totals: 2025 2,500,000 kg, 2024 1,000 kg. "
            "2026 reached 3,000,000 kg by 3 October.",
        )

    def test_summaries_pick_the_peak_year_and_the_latest_three(self):
        masses = {2022: 5, 2023: 9, 2024: 7, 2025: 6, 2026: 8}
        df = build_dataframe(
            [_launch(datetime.datetime(year, 5, 1), kg) for year, kg in masses.items()]
        )
        self.assertIn(
            "The heaviest full year is 2023, with 9 kg.",
            by_year_summary(payload_mass_by_year_orbit(df), 2026),
        )
        self.assertIn(
            "Year-end totals: 2025 6 kg, 2024 7 kg, 2023 9 kg.",
            cumulative_summary(build_cumulative_frame(df, self.TODAY), self.TODAY),
        )

    def test_summaries_without_a_current_year(self):
        # Early January, before the current year's first launch
        df = self._df()
        today = datetime.date(2027, 1, 3)
        summary = by_year_summary(payload_mass_by_year_orbit(df), today.year)
        self.assertTrue(
            summary.endswith("The heaviest full year is 2026, with 3,000,000 kg.")
        )
        cumulative = cumulative_summary(build_cumulative_frame(df, today), today)
        self.assertTrue(
            cumulative.endswith(
                "Year-end totals: 2026 3,000,000 kg, 2025 2,500,000 kg, 2024 1,000 kg."
            )
        )
        self.assertNotIn("2027", cumulative)

    def test_summaries_without_launches(self):
        empty = build_dataframe([])
        self.assertIn(
            "no launches to show", by_year_summary(payload_mass_by_year_orbit(empty))
        )
        self.assertIn(
            "no launches to show",
            cumulative_summary(build_cumulative_frame(empty, self.TODAY), self.TODAY),
        )


class TestBuildCumulativeFrame(unittest.TestCase):
    TODAY = datetime.date(2026, 10, 3)

    def _series(self, records, year):
        frame = build_cumulative_frame(build_dataframe(records), self.TODAY)
        points = frame[frame["Year"] == year]
        return list(
            zip(points["DayOfYear"], points["CumulativePayloadMass"], strict=True)
        )

    def test_past_year_runs_from_jan_1_to_dec_31(self):
        records = [
            _launch(datetime.datetime(2025, 3, 1, 12), 100),
            _launch(datetime.datetime(2025, 2, 1, 12), 50),
        ]
        # Days are on the shared leap-year calendar: 2025 skips February 29
        self.assertEqual(
            self._series(records, 2025), [(1, 0), (32, 50), (61, 150), (366, 150)]
        )

    def test_current_year_ends_today(self):
        records = [_launch(datetime.datetime(2026, 5, 1), 10)]
        # October 3 is day 276 of 2026, and day 277 on the leap-year calendar
        self.assertEqual(self._series(records, 2026)[-1], (277, 10))

    def test_leap_and_common_years_share_one_calendar(self):
        dates = {
            2024: [(2, 28), (2, 29), (3, 1), (12, 31)],
            2025: [(2, 28), (3, 1), (12, 31)],
        }
        records = [
            _launch(datetime.datetime(year, month, day, 12), 1)
            for year, days in dates.items()
            for month, day in days
        ]
        frame = build_cumulative_frame(build_dataframe(records), self.TODAY)
        days = {
            (when.year, when.month, when.day): day
            for when, day in zip(frame["DateTime"], frame["DayOfYear"], strict=True)
            if when.hour == 12
        }
        self.assertEqual(
            days,
            {
                (2024, 2, 28): 59,
                (2024, 2, 29): 60,
                (2024, 3, 1): 61,
                (2024, 12, 31): 366,
                (2025, 2, 28): 59,
                (2025, 3, 1): 61,
                (2025, 12, 31): 366,
            },
        )
        # Both years' lines end on the same day, December 31st
        ends = frame.groupby("Year")["DayOfYear"].last()
        self.assertEqual(ends.tolist(), [DAYS_IN_LEAP_YEAR] * 2)

    def test_period_end_follows_last_day_launches(self):
        for day in (datetime.date(2025, 12, 31), self.TODAY):
            with self.subTest(day=day):
                when = datetime.datetime.combine(day, datetime.time(20))
                end = when.replace(hour=23, minute=59, second=59)
                frame = build_cumulative_frame(
                    build_dataframe([_launch(when, 10), _launch(end, 20)]), self.TODAY
                )
                self.assertEqual(frame["DateTime"].tolist()[-3:], [when, end, end])
                self.assertEqual(
                    frame["CumulativePayloadMass"].tolist()[-3:], [10, 30, 30]
                )

    def test_midnight_launch_on_jan_1_never_steps_backwards(self):
        records = [_launch(datetime.datetime(2025, 1, 1), 70)]
        series = self._series(records, 2025)
        self.assertEqual(series[0], (1, 0))  # the line starts at the origin
        masses = [mass for _, mass in series]
        self.assertEqual(masses, sorted(masses))
        self.assertEqual(masses[-1], 70)

    def test_years_before_minimum_are_dropped(self):
        records = [
            _launch(datetime.datetime(2015, 6, 1), 1),
            _launch(datetime.datetime(2025, 6, 1), 1),
        ]
        frame = build_cumulative_frame(build_dataframe(records), self.TODAY)
        self.assertEqual(sorted(frame["Year"].unique()), [2025])

    def test_input_frame_is_not_modified(self):
        df = build_dataframe([_launch(datetime.datetime(2025, 6, 1), 1)])
        before = df.copy()
        build_cumulative_frame(df, self.TODAY)
        self.assertTrue(df.equals(before))


if __name__ == "__main__":
    unittest.main()
