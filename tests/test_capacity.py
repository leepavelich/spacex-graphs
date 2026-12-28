"""Starlink counts, cumulative downlink estimates, and direct labels."""

import datetime
import itertools
import unittest

import numpy as np
from matplotlib.text import Annotation, Text

from spacex_graphs import plotting
from spacex_graphs.parsing import LaunchRecord
from spacex_graphs.transform import starlink_capacity

TODAY = datetime.date(2026, 12, 28)
FALCON = LaunchRecord(
    2026,
    "SSO",
    "Starlink: Group 17-30",
    14375,
    datetime.datetime(2026, 1, 22),
    "Falcon 9",
)
STARSHIP = LaunchRecord(
    2026,
    "LEO",
    "Starlink Group 31-1 (26 satellites)",
    44000,
    datetime.datetime(2026, 9, 28, 12, 48),
    "Block 3 Starship",
)


class TestCapacity(unittest.TestCase):
    def test_orders_by_time_and_accumulates_before_rounding(self):
        later = FALCON._replace(
            launch_datetime=datetime.datetime(2026, 9, 28, 14), payload_mass=16675
        )
        chart = starlink_capacity([later, STARSHIP, FALCON], TODAY)
        self.assertEqual(chart.launches, 3)
        self.assertEqual(chart.omitted, 0)
        self.assertEqual(chart.points[0].when, datetime.datetime(2025, 1, 1))
        self.assertEqual(chart.points[-1].when.date(), TODAY)
        self.assertEqual(
            [p.total_gbps for p in chart.points], [0, 2400, 28400, 31184, 31184]
        )
        self.assertIn("31.2 Tbps from 3 launches", chart.subtitle)
        self.assertIn(
            "Falcon 9 added 5.2 Tbps and Starship added 26.0 Tbps", chart.summary
        )

    def test_only_successful_orbital_starlinks_within_period(self):
        excluded = [
            FALCON._replace(
                year=2024, launch_datetime=datetime.datetime(2024, 12, 31, 23, 59)
            ),
            FALCON._replace(launch_datetime=datetime.datetime(2026, 12, 29)),
            FALCON._replace(outcome="Failure"),
            FALCON._replace(outcome="Unknown"),
            FALCON._replace(payload="21 Starshield satellites"),
            FALCON._replace(vehicle="Falcon Heavy"),
            STARSHIP._replace(orbit="Transatmospheric", payload="20 Starlink V3"),
            STARSHIP._replace(payload="8 Starlink simulator satellites"),
        ]
        self.assertEqual(
            starlink_capacity(excluded, TODAY), starlink_capacity([], TODAY)
        )

    def test_new_year_keeps_the_start_and_prior_launches(self):
        first = FALCON._replace(
            year=2025,
            launch_datetime=datetime.datetime(2025, 1, 1),
            payload="Starlink: Group 6‑71",
            payload_mass=17500,
            starlink_count=24,
        )
        future = STARSHIP._replace(
            year=2028, launch_datetime=datetime.datetime(2028, 2, 29)
        )
        records = [future, STARSHIP, first]
        for day, total in [
            (datetime.date(2025, 1, 1), 2304),
            (datetime.date(2027, 1, 1), 28304),
            (datetime.date(2028, 2, 29), 54304),
            (datetime.date(2040, 6, 1), 54304),
        ]:
            with self.subTest(day=day):
                chart = starlink_capacity(records, day)
                self.assertEqual(chart.points[0].when, first.launch_datetime)
                self.assertEqual(chart.points[-1].when.date(), day)
                self.assertEqual(chart.points[-1].total_gbps, total)
                ax = plotting.plot_starlink_capacity(chart).axes[0]
                self.assertEqual(ax.get_xticklabels()[0].get_text(), "2025")
                self.assertLessEqual(len(ax.get_xticks()), 12)
                self.assertAlmostEqual(
                    ax.get_xlim()[1],
                    (day - first.launch_datetime.date()).days + 1,
                    places=4,
                )

    def test_known_rideshares_count_only_starlinks(self):
        chart = starlink_capacity(
            [
                FALCON._replace(
                    payload="Starlink: Group 17-43 + 2 Starshield satellites",
                    payload_mass=12075,
                ),
                FALCON._replace(
                    payload="Starlink: Group 10-50 + Fabships Flight 1 (semiconductor test pods x 2)",
                    payload_mass=16703,
                ),
            ],
            TODAY,
        )
        self.assertEqual(
            [p.falcon_gbps for p in chart.points], [0, 21 * 96, 50 * 96, 50 * 96]
        )

    def test_explicit_counts_take_precedence_over_mass(self):
        chart = starlink_capacity(
            [
                FALCON._replace(
                    payload="Starlink: Group 10-1 (23 satellites) + 2 other satellites"
                ),
                STARSHIP._replace(
                    payload="24 Starlink V3", payload_mass=None, vehicle="Starship"
                ),
            ],
            TODAY,
        )
        self.assertEqual(chart.points[-1].total_gbps, 23 * 96 + 24000)

    def test_no_inference_from_ambiguous_counts_or_masses(self):
        chart = starlink_capacity(
            [
                FALCON._replace(payload_mass=14400),
                FALCON._replace(payload_mass=None),
                FALCON._replace(payload="Starlink: Group 17-30 + 2 other satellites"),
                STARSHIP._replace(payload="Starlink Group 31-4"),
            ],
            TODAY,
        )
        self.assertEqual(chart.launches, 0)
        self.assertIn("unknown satellite counts: 4", chart.caption)
        self.assertFalse(plotting.plot_starlink_capacity(chart).axes[0].lines)

    def test_steps_and_direct_labels_for_one_and_two_vehicles(self):
        for records, day in [
            ([FALCON], datetime.date(2026, 1, 23)),
            ([STARSHIP], TODAY),
            ([FALCON] * 86 + [STARSHIP] * 3, TODAY),
        ]:
            with self.subTest(day=day, flights=len(records)):
                chart = starlink_capacity(records, day)
                fig = plotting.plot_starlink_capacity(chart)
                fig.canvas.draw()
                ax = fig.axes[0]
                self.assertIn("2026", [t.get_text() for t in ax.get_xticklabels()])
                self.assertEqual(
                    [line.get_label() for line in ax.lines],
                    ["Total", "Falcon 9", "Starship"],
                )
                for line in ax.lines:
                    self.assertEqual(line.get_drawstyle(), "steps-post")
                    self.assertEqual(
                        np.asarray(line.get_xdata())[-1],
                        (day - datetime.date(2025, 1, 1)).days + 1 - 1 / 86400,
                    )
                labels = [t for t in ax.texts if isinstance(t, Annotation)]
                self.assertEqual(len(labels), 3)
                boxes = [Text.get_window_extent(t) for t in labels]
                for a, b in itertools.combinations(boxes, 2):
                    self.assertFalse(a.overlaps(b))
                for text in [
                    *ax.texts,
                    *fig.texts,
                    *ax.get_xticklabels(),
                    *ax.get_yticklabels(),
                ]:
                    box = text.get_window_extent()
                    self.assertTrue(fig.bbox.contains(box.x0, box.y0))
                    self.assertTrue(fig.bbox.contains(box.x1, box.y1))
                    phone_px = (
                        float(text.get_fontsize())
                        * plotting.PHONE_WIDTH_PX
                        / (fig.get_figwidth() * 72)
                    )
                    self.assertGreaterEqual(phone_px, plotting.MIN_PHONE_TEXT_PX)
