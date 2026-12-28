"""Tests for the CLI orchestration that don't touch the network."""

import datetime
import os
import pathlib
import tempfile
import unittest
from unittest import mock
from xml.etree import ElementTree

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import requests

from spacex_graphs import cache, cli, output, parsing, plotting, validation
from spacex_graphs.config import WIKIPEDIA_PAGES
from spacex_graphs.errors import (
    ImplausibleMassError,
    OrbitIntegrityError,
    OutcomeIntegrityError,
)
from spacex_graphs.parsing import LaunchRecord
from spacex_graphs.validation import PublishedLaunch

TODAY = datetime.date(2026, 10, 3)
# By layout, as a new page can go anywhere in the list
FALCON_PAGE = next(page for page in WIKIPEDIA_PAGES if page.layout == "falcon")
STARSHIP_PAGE = next(page for page in WIKIPEDIA_PAGES if page.layout == "starship")
SVG = "http://www.w3.org/2000/svg"


def _launch(year, month=6, day=1, payload="Starlink", vehicle="Falcon 9"):
    when = datetime.datetime(year, month, day, 12, 0)
    return LaunchRecord(year, "LEO", payload, 1, when, vehicle)


# One launch in every year the missing-year check expects, plus a recent one
# this year, so the freshness check passes
EVERY_YEAR = [
    *[_launch(year) for year in range(2012, TODAY.year)],
    _launch(TODAY.year, 10, 1),
]


class TestFetchAndParse(unittest.TestCase):
    def test_fetches_the_page_url_and_parses_with_its_layout(self):
        page = STARSHIP_PAGE
        with (
            mock.patch.object(cache, "fetch_with_cache") as fetch,
            mock.patch.object(
                cli, "parse_launch_page", return_value=["parsed"]
            ) as parse,
        ):
            fetch.side_effect = lambda url, parse_page, **kwargs: (
                parse_page(b"html"),
                False,
            )
            self.assertEqual(cli._fetch_and_parse(page, "cache-dir"), ["parsed"])
        self.assertEqual(fetch.call_args.args[0], page.url)
        self.assertEqual(
            fetch.call_args.kwargs, {"cache_dir": "cache-dir", "name": page.name}
        )
        parse.assert_called_once_with(page.layout, b"html")


class TestLoadLaunchRecords(unittest.TestCase):
    def _load(self, pages, published=None):
        """Loads with each page mapped to the records it should parse to,
        checked against the given published counts (none by default)."""
        with (
            mock.patch.object(
                cli, "_fetch_and_parse", lambda page, cache_dir: pages[page]
            ),
            mock.patch.object(
                output, "published_launches", return_value=published or []
            ),
        ):
            return cli.load_launch_records(
                TODAY, cache_dir="unused", output_dir="unused"
            )

    @staticmethod
    def _pages(first_page, filler_year=TODAY.year):
        """The first page parses to first_page; every other page parses to
        one distinct launch in filler_year."""
        pages = {
            page: [_launch(filler_year, 1, i + 1)]
            for i, page in enumerate(WIKIPEDIA_PAGES)
        }
        pages[FALCON_PAGE] = first_page
        return pages

    def test_page_with_no_records_is_fatal(self):
        pages = self._pages(EVERY_YEAR)
        empty_page = STARSHIP_PAGE
        pages[empty_page] = []
        with self.assertRaises(validation.EmptyPageError) as ctx:
            self._load(pages)
        self.assertIn(empty_page.name, str(ctx.exception))

    def test_complete_pages_load(self):
        records = self._load(self._pages(EVERY_YEAR))
        self.assertEqual(len(records), len(EVERY_YEAR) + len(WIKIPEDIA_PAGES) - 1)

    def test_missing_past_year_is_fatal(self):
        # As if Wikipedia split 2025 out into a page this project doesn't fetch.
        # The Starship page still lists its own 2025 launches.
        pages = self._pages([r for r in EVERY_YEAR if r.year != 2025])
        pages[STARSHIP_PAGE] = [_launch(2025, vehicle="Block 2 Starship")]
        with self.assertRaises(validation.MissingYearsError) as ctx:
            self._load(pages)
        self.assertIn("2025", str(ctx.exception))

    def test_current_year_may_be_empty(self):
        # Early January can legitimately have no launches yet
        today = datetime.date(2027, 1, 3)
        past = [*[r for r in EVERY_YEAR if r.year < TODAY.year], _launch(2026, 12, 20)]
        pages = self._pages(past, filler_year=2024)
        with (
            mock.patch.object(
                cli, "_fetch_and_parse", lambda page, cache_dir: pages[page]
            ),
            mock.patch.object(output, "published_launches", return_value=[]),
        ):
            records = cli.load_launch_records(
                today, cache_dir="unused", output_dir="unused"
            )
        self.assertNotIn(2027, {r.year for r in records})

    def test_launch_listed_on_two_pages_counts_once(self):
        with self.assertLogs(cli.logger, "WARNING") as logs:
            records = self._load({page: EVERY_YEAR for page in WIKIPEDIA_PAGES})
        self.assertEqual(len(records), len(EVERY_YEAR))
        self.assertIn("more than one page", logs.output[0])

    def test_published_launch_going_missing_is_fatal(self):
        gone = PublishedLaunch(
            datetime.date(2025, 3, 3), "Falcon 9", "Gone", "LEO", 1, True
        )
        with self.assertRaises(validation.PublishedLaunchesLostError):
            self._load(self._pages(EVERY_YEAR), published=[gone])

    def test_published_launches_changing_category(self):
        published = [
            PublishedLaunch(
                r.launch_datetime.date(), r.vehicle, r.payload, "LEO", 1, True
            )
            for r in EVERY_YEAR
        ]
        for changed, fatal in ((1, False), (6, True)):
            pages = self._pages(
                [r._replace(orbit="GTO") for r in EVERY_YEAR[:changed]]
                + EVERY_YEAR[changed:]
            )
            with self.subTest(changed=changed):
                if fatal:
                    with self.assertRaises(OrbitIntegrityError):
                        self._load(pages, published=published)
                    continue
                with self.assertLogs(cli.logger, "WARNING") as logs:
                    self._load(pages, published=published)
                self.assertIn(
                    "1 published launches changed orbit category: "
                    "2012-06-01 Falcon 9: LEO (Starlink) -> GTO/GEO",
                    logs.output[0],
                )

    def test_no_recent_launch_is_fatal(self):
        stale = [r for r in EVERY_YEAR if r.year < TODAY.year]
        with self.assertRaises(validation.NoRecentLaunchesError):
            self._load(self._pages(stale, filler_year=2024))

    def test_launches_after_today_are_dropped(self):
        planned = _launch(TODAY.year, 12, 24, payload="Planned")
        with self.assertLogs(cli.logger, "WARNING") as logs:
            records = self._load(self._pages([*EVERY_YEAR, planned]))
        self.assertNotIn(planned, records)
        self.assertIn("after today", logs.output[0])

    def test_scrubbed_same_day_duplicate_cannot_displace_actual_launch(self):
        launched = _launch(2026, 10, 3, payload="Actual")
        scrubbed = launched._replace(outcome="Scrubbed", payload="Cancelled")
        with self.assertLogs(cli.logger, "WARNING") as logs:
            records = self._load(self._pages([*EVERY_YEAR, scrubbed, launched]))
        self.assertIn(launched, records)
        self.assertNotIn(scrubbed, records)
        self.assertIn("have not taken place", logs.output[0])

    def test_integrity_checks_run_before_publishing(self):
        huge = EVERY_YEAR[-1]._replace(payload_mass=100_000)
        with self.assertRaises(ImplausibleMassError):
            self._load(self._pages([*EVERY_YEAR[:-1], huge]))
        with self.assertRaises(OutcomeIntegrityError):
            self._load(
                self._pages([r._replace(outcome="Cape Canaveral") for r in EVERY_YEAR])
            )

    def test_swapped_orbit_column_is_fatal(self):
        swapped = [r._replace(orbit="SpaceX") for r in EVERY_YEAR]
        with self.assertRaises(OrbitIntegrityError):
            self._load(self._pages(swapped))

    def test_a_new_outcome_is_published_with_a_warning(self):
        new = EVERY_YEAR[0]._replace(outcome="Nominal")
        with self.assertLogs(cli.logger, "WARNING") as logs:
            records = self._load(self._pages([new, *EVERY_YEAR[1:]]))
        self.assertIn(new, records)
        self.assertIn("Counted 1 launches as 0 kg", logs.output[0])
        self.assertIn("2012-06-01 Falcon 9 ('Nominal')", logs.output[0])

    def test_a_new_orbit_is_published_with_a_warning(self):
        new = [r._replace(orbit="Nowhere") for r in EVERY_YEAR[:2]]
        with self.assertLogs(cli.logger, "WARNING") as logs:
            records = self._load(self._pages([*new, *EVERY_YEAR[2:]]))
        self.assertIn(new[0], records)
        self.assertIn("Counted 2 launches", logs.output[0])
        self.assertTrue(logs.output[0].endswith("ORBIT_MAPPING: Nowhere"))


class TestMain(unittest.TestCase):
    def test_output_quiet_and_step_summary_are_forwarded(self):
        with (
            mock.patch.object(cli, "run") as run,
            mock.patch.object(cli, "_configure_logging") as configure,
            mock.patch("sys.argv", ["graphs.py", "--output", "-q"]),
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": "step-summary.md"}),
        ):
            cli.main()
        run.assert_called_once_with(True, summary_path="step-summary.md")
        configure.assert_called_once_with(True)

    def test_display_is_allowed_with_an_interactive_backend(self):
        with (
            mock.patch.object(cli, "run") as run,
            mock.patch.object(cli, "_configure_logging") as configure,
            mock.patch.object(matplotlib, "get_backend", return_value="TkAgg"),
            mock.patch("sys.argv", ["graphs.py"]),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            cli.main()
        run.assert_called_once_with(False, summary_path=None)
        configure.assert_called_once_with(False)

    def test_main_exits_nonzero_on_empty_page(self):
        with (
            mock.patch.object(
                cli, "run", side_effect=validation.EmptyPageError("no launches parsed")
            ),
            mock.patch("sys.argv", ["graphs.py", "--output"]),
            # main() configures the root logger; keep that out of other tests
            mock.patch("spacex_graphs.cli.logging.basicConfig"),
            self.assertRaises(SystemExit) as ctx,
            self.assertLogs(cli.logger, "ERROR") as logs,
        ):
            cli.main()
        self.assertIn("no launches parsed", logs.output[0])
        self.assertEqual(ctx.exception.code, 1)

    def test_main_exits_nonzero_on_every_data_error(self):
        for error in (
            validation.MissingYearsError("no launches found for 2025"),
            cache.FetchError("Falcon current could not be fetched"),
            cache.StaleCacheError("Falcon current could not be fetched"),
        ):
            with (
                self.subTest(error=type(error).__name__),
                mock.patch.object(cli, "run", side_effect=error),
                mock.patch("sys.argv", ["graphs.py", "--output"]),
                mock.patch("spacex_graphs.cli.logging.basicConfig"),
                self.assertRaises(SystemExit) as ctx,
                self.assertLogs(cli.logger, "ERROR"),
            ):
                cli.main()
            self.assertEqual(ctx.exception.code, 1)

    def test_file_system_errors_get_a_one_line_message(self):
        with (
            mock.patch.object(cli, "run", side_effect=PermissionError("denied")),
            mock.patch("sys.argv", ["graphs.py", "--output"]),
            mock.patch("spacex_graphs.cli.logging.basicConfig"),
            self.assertRaises(SystemExit) as ctx,
            self.assertLogs(cli.logger, "ERROR") as logs,
        ):
            cli.main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("file system error: denied", logs.output[0])

    def test_failures_are_fenced_in_the_step_summary(self):
        message = "invalid value\n~~~\n# not a heading <img>"
        for error in (validation.EmptyPageError(message), OSError(message)):
            with (
                self.subTest(error=type(error).__name__),
                tempfile.TemporaryDirectory() as tmp,
            ):
                summary = pathlib.Path(tmp) / "summary.md"
                with (
                    mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}),
                    mock.patch.object(cli, "run", side_effect=error),
                    mock.patch.object(cli, "_configure_logging"),
                    mock.patch("sys.argv", ["graphs.py", "--output"]),
                    self.assertLogs(cli.logger, "ERROR"),
                    self.assertRaises(SystemExit),
                ):
                    cli.main()
                contents = summary.read_text(encoding="utf-8")
                self.assertIn(f"{message}\n~~~~\n", contents)
                self.assertTrue(contents.startswith("**Failed**\n\n~~~~\n"))

    def test_an_unwritable_step_summary_still_exits_with_the_error(self):
        # A directory can't be opened for appending
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": tmp}),
            mock.patch.object(
                cli, "run", side_effect=validation.EmptyPageError("no rows")
            ),
            mock.patch.object(cli, "_configure_logging"),
            mock.patch("sys.argv", ["graphs.py", "--output"]),
            self.assertLogs(cli.logger, "WARNING") as logs,
            self.assertRaises(SystemExit) as ctx,
        ):
            cli.main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("ERROR: no rows", logs.output[0])
        self.assertIn("Could not write job summary", logs.output[1])

    def test_display_without_a_display_is_a_usage_error(self):
        # Tests run with the file-only Agg backend, like a container or CI
        with (
            mock.patch.object(cli, "run") as run,
            mock.patch("sys.argv", ["graphs.py", "-q"]),
            mock.patch("sys.stderr"),
            self.assertRaises(SystemExit) as ctx,
        ):
            cli.main()
        self.assertEqual(ctx.exception.code, 2)
        run.assert_not_called()


RECORDS = [
    LaunchRecord(2025, "LEO", "Starlink 1", 17000, datetime.datetime(2025, 3, 1), "F9"),
    LaunchRecord(2026, "GTO", "SES", 4000, datetime.datetime(2026, 2, 1), "F9"),
]
OUTPUT_FILES = [
    "cumulative_payload_mass_to_orbit.svg",
    "payload_mass_to_orbit_by_year.svg",
    "spacex_launches.csv",
    "starlink_capacity.svg",
]


class TestRun(unittest.TestCase):
    """Exercises graph and CSV generation from known launch records."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output_dir = os.path.join(tmp.name, "outputs")
        self.cache_dir = os.path.join(tmp.name, ".cache")
        self.records = list(RECORDS)
        self.enterContext(
            mock.patch.object(
                cli, "load_launch_records", lambda today, **dirs: self.records
            )
        )
        # Display mode imports pyplot when it runs, so patch it at the source
        self.show = self.enterContext(mock.patch("matplotlib.pyplot.show"))
        self.addCleanup(plt.close, "all")

    def _run(self, save_output=True):
        cli.run(
            save_output=save_output,
            today=TODAY,
            output_dir=self.output_dir,
            cache_dir=self.cache_dir,
        )

    def _outputs(self):
        if not os.path.isdir(self.output_dir):
            return []
        return sorted(os.listdir(self.output_dir))

    def test_missing_starlink_count_warns_but_keeps_the_launch_in_the_csv(self):
        self.records = [
            LaunchRecord(
                2025,
                "LEO",
                "Starlink: Group 6-71",
                17500,
                datetime.datetime(2025, 1, 6),
                "Falcon 9",
            )
        ]
        with self.assertLogs(cli.logger, level="WARNING") as logs:
            self._run()
        self.assertIn(
            "Starlink capacity chart omitted launches with unknown satellite counts: 1",
            logs.output[0],
        )
        self.assertEqual(len(output.published_launches(self.output_dir)), 1)
        svg = pathlib.Path(self.output_dir, output.CAPACITY_SVG).read_text()
        self.assertIn("Launches omitted for unknown satellite counts: 1", svg)

    def test_first_save_writes_all_outputs(self):
        existing_figures = plt.get_fignums()
        self._run()
        self.assertEqual(self._outputs(), OUTPUT_FILES)
        self.show.assert_not_called()
        self.assertEqual(plt.get_fignums(), existing_figures)

    def test_rerun_replaces_outdated_outputs_with_identical_bytes(self):
        # Such as after "git restore" brings back older committed files
        self._run()
        paths = [os.path.join(self.output_dir, name) for name in OUTPUT_FILES]
        before = [pathlib.Path(path).read_bytes() for path in paths]
        svgs = [path for path in paths if path.endswith(".svg")]
        self.assertEqual(len(svgs), 3)
        for path in svgs:
            pathlib.Path(path).write_text("outdated", encoding="utf-8")
        self._run()
        self.assertEqual([pathlib.Path(path).read_bytes() for path in paths], before)

    def test_display_mode_shows_and_writes_nothing(self):
        existing_figures = plt.get_fignums()
        self._run(save_output=False)
        self.show.assert_called_once()
        # All charts were handed to pyplot to get windows
        self.assertEqual(len(plt.get_fignums()), len(existing_figures) + 3)
        titles = {
            plt.figure(num).axes[0].get_title()
            for num in plt.get_fignums()
            if num not in existing_figures
        }
        self.assertEqual(
            titles,
            {
                "SpaceX Payload Mass Launched by Year and Destination",
                "SpaceX Cumulative Payload Mass Launched by Year",
                "Starlink capacity added since the start of 2025",
            },
        )
        self.assertEqual(self._outputs(), [])
        self.assertFalse(os.path.exists(self.output_dir))

    def test_utc_now_is_computed_once_when_today_is_omitted(self):
        utc_noon = datetime.datetime.combine(TODAY, datetime.time(12), datetime.UTC)
        with (
            mock.patch.object(cli, "datetime", wraps=datetime) as clock,
            mock.patch.object(
                cli, "load_launch_records", return_value=self.records
            ) as load,
        ):
            clock.datetime.now.return_value = utc_noon
            clock.UTC = datetime.UTC
            cli.run(False, output_dir=self.output_dir, cache_dir=self.cache_dir)
        clock.datetime.now.assert_called_once_with(datetime.UTC)
        load.assert_called_once_with(
            TODAY, output_dir=self.output_dir, cache_dir=self.cache_dir
        )


class TestFixtureRoundTrip(unittest.TestCase):
    def test_real_html_fixtures_run_through_cache_to_published_baseline(self):
        falcon, starship = FALCON_PAGE, STARSHIP_PAGE
        fixtures = pathlib.Path(__file__).parent / "fixtures"
        html = {
            falcon.url: (fixtures / "falcon_launches.html").read_bytes(),
            starship.url: (fixtures / "starship_launches.html").read_bytes(),
        }

        def get(url, *, headers, **kwargs):
            response = mock.MagicMock(spec=requests.Response)
            response.__enter__.return_value = response
            response.status_code = 304 if "If-None-Match" in headers else 200
            response.headers = {"ETag": '"fixture"'}
            response.iter_content.return_value = [html[url]]
            return response

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(cli, "WIKIPEDIA_PAGES", (falcon, starship)),
            # The Falcon fixture has no 2024 launches
            mock.patch.object(validation, "FIRST_CONTINUOUS_YEAR", 2025),
            mock.patch.object(requests.Session, "get", side_effect=get),
        ):
            cache_dir, output_dir = (
                os.path.join(tmp, name) for name in ("cache", "out")
            )
            today = datetime.date(2025, 1, 13)
            expected_count = sum(
                1
                for page in (falcon, starship)
                for record in parsing.parse_launch_page(page.layout, html[page.url])
                if record.launch_datetime.date() <= today
            )
            cli.run(True, today, cache_dir=cache_dir, output_dir=output_dir)
            baseline = output.published_launches(output_dir)
            self.assertEqual(len(baseline), expected_count)
            self.assertIn(
                PublishedLaunch(
                    datetime.date(2024, 11, 19),
                    "Block 1 Starship",
                    "Plush banana",
                    "Transatmospheric",
                    None,
                    False,
                ),
                baseline,
            )
            self.assertIn(
                PublishedLaunch(
                    datetime.date(2025, 1, 4),
                    "Falcon 9",
                    "Thuraya 4-NGS",
                    "GTO",
                    5000,
                    True,
                ),
                baseline,
            )
            self.assertEqual(sorted(os.listdir(output_dir)), OUTPUT_FILES)
            # The second run revalidates the cached pages and checks the baseline
            cli.run(True, today, cache_dir=cache_dir, output_dir=output_dir)
            self.assertEqual(output.published_launches(output_dir), baseline)


class TestRunWiring(unittest.TestCase):
    def test_charts_get_the_current_year_and_caption(self):
        records = [
            LaunchRecord(2026, "LEO", "Sat", 5, datetime.datetime(2026, 9, 30), "F9")
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                cli, "load_launch_records", lambda today, **dirs: records
            ),
            mock.patch.object(
                plotting,
                "plot_payload_mass_to_orbit_by_year",
                wraps=plotting.plot_payload_mass_to_orbit_by_year,
            ) as by_year,
            mock.patch.object(
                plotting,
                "plot_cumulative_payload_mass_to_orbit",
                wraps=plotting.plot_cumulative_payload_mass_to_orbit,
            ) as cumulative,
        ):
            cli.run(True, TODAY, output_dir=tmp, cache_dir=tmp)
        self.assertEqual(by_year.call_args.kwargs["current_year"], 2026)
        caption = by_year.call_args.kwargs["caption"]
        self.assertIn("through 30 September 2026", caption)
        self.assertEqual(cumulative.call_args.kwargs["caption"], caption)

    def test_years_missing_mass_are_marked_and_explained(self):
        when = datetime.datetime(2026, 9, 30)
        records = [LaunchRecord(2026, "LEO", "Sat", None, when, "F9")]
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                cli, "load_launch_records", lambda today, **dirs: records
            ),
            mock.patch.object(output, "save_plots") as save,
        ):
            cli.run(True, TODAY, output_dir=tmp, cache_dir=tmp)
        by_year = save.call_args.args[0][output.BY_YEAR_SVG]
        (label,) = by_year.axes[0].get_xticklabels()
        self.assertEqual(label.get_text(), "2026 YTD*")
        self.assertIn("* Low total", by_year.texts[0].get_text())
        cumulative = save.call_args.args[0][output.CUMULATIVE_SVG]
        self.assertIn("Ticks mark", cumulative.texts[0].get_text())
        self.assertNotIn("* Low total", cumulative.texts[0].get_text())
        self.assertIn(
            "asterisk: 2026", save.call_args.kwargs["descriptions"][output.BY_YEAR_SVG]
        )

    def test_svgs_are_titled_and_described_for_screen_readers(self):
        records = [
            LaunchRecord(2026, "LEO", "Sat", 5, datetime.datetime(2026, 9, 30), "F9")
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                cli, "load_launch_records", lambda today, **dirs: records
            ),
        ):
            cli.run(True, TODAY, output_dir=tmp, cache_dir=tmp)
            descriptions = {}
            for name in (output.BY_YEAR_SVG, output.CUMULATIVE_SVG):
                # The SVG was just written by this test, not untrusted input
                root = ElementTree.parse(os.path.join(tmp, name)).getroot()  # noqa: S314
                desc = root.find(f"{{{SVG}}}desc")
                assert desc is not None and desc.text is not None
                descriptions[name] = desc.text
        self.assertTrue(
            descriptions[output.BY_YEAR_SVG].startswith("Stacked bar chart")
        )
        # The current year isn't over, so it can't be the heaviest full year
        self.assertNotIn("full year", descriptions[output.BY_YEAR_SVG])
        self.assertIn("2026 so far", descriptions[output.BY_YEAR_SVG])
        self.assertTrue(descriptions[output.CUMULATIVE_SVG].startswith("Line chart"))
        for description in descriptions.values():
            # The summary comes first, then the caption
            self.assertIn("2026", description)
            self.assertTrue(description.endswith("count as 0 kg."))


class TestJobSummary(unittest.TestCase):
    def test_run_summarizes_into_the_github_step_summary(self):
        records = [
            LaunchRecord(2026, "LEO", "Sat", 5, datetime.datetime(2026, 9, 30), "F9")
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                cli, "load_launch_records", lambda today, **dirs: records
            ),
        ):
            summary = os.path.join(tmp, "summary.md")
            cli.run(True, TODAY, output_dir=tmp, cache_dir=tmp, summary_path=summary)
            with open(summary, encoding="utf-8") as f:
                text = f.read()
        self.assertIn("Parsed 1 launches; the latest is from 2026-09-30.", text)
        self.assertIn("Saved the graphs and CSV.", text)

    def test_no_summary_outside_github_actions(self):
        with mock.patch("builtins.open") as open_file:
            cli._summarize(None, "ignored")
        open_file.assert_not_called()


class TestConfigureLogging(unittest.TestCase):
    def _handlers(self, quiet):
        with mock.patch("spacex_graphs.cli.logging.basicConfig") as basic:
            cli._configure_logging(quiet)
        return basic.call_args.kwargs

    def test_progress_goes_to_stdout_and_problems_to_stderr(self):
        import logging
        import sys

        kwargs = self._handlers(quiet=False)
        self.assertEqual(kwargs["level"], logging.INFO)
        progress, problems = kwargs["handlers"]
        self.assertIs(progress.stream, sys.stdout)
        self.assertIs(problems.stream, sys.stderr)
        info = logging.LogRecord("x", logging.INFO, "", 0, "m", None, None)
        warning = logging.LogRecord("x", logging.WARNING, "", 0, "m", None, None)
        self.assertTrue(progress.filter(info))
        self.assertFalse(progress.filter(warning))
        self.assertEqual(problems.level, logging.WARNING)

    def test_problems_become_annotations_in_github_actions(self):
        import logging

        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            _, problems = self._handlers(quiet=False)["handlers"]
        warning = logging.LogRecord(
            "x", logging.WARNING, "", 0, "  ! cached", None, None
        )
        error = logging.LogRecord("x", logging.ERROR, "", 0, "ERROR: bad", None, None)
        self.assertEqual(problems.format(warning), "::warning::! cached")
        self.assertEqual(problems.format(error), "::error::ERROR: bad")
        injected = logging.LogRecord(
            "x", logging.ERROR, "", 0, "50%\r\n::notice::sneaky\n", None, None
        )
        self.assertEqual(
            problems.format(injected), "::error::50%25%0D%0A::notice::sneaky%0A"
        )

    def test_retries_are_not_reported(self):
        import logging

        urllib3 = logging.getLogger("urllib3")
        self.addCleanup(urllib3.setLevel, urllib3.level)
        urllib3.setLevel(logging.NOTSET)
        self._handlers(quiet=False)
        retries = logging.getLogger("urllib3.connectionpool")
        self.assertFalse(retries.isEnabledFor(logging.WARNING))
        self.assertTrue(cache.logger.isEnabledFor(logging.WARNING))

    def test_quiet_shows_only_warnings_and_errors(self):
        import logging

        self.assertEqual(self._handlers(quiet=True)["level"], logging.WARNING)


if __name__ == "__main__":
    unittest.main()
