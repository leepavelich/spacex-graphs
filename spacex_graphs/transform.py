"""Transforms parsed launch records into the DataFrames the plots consume."""

import datetime
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, NewType

import pandas as pd

from spacex_graphs.config import (
    BLT,
    GTO_GEO,
    HELIOCENTRIC,
    LEO_OTHER,
    LEO_STARLINK,
    MARK_UNREPORTED_MASS_ABOVE,
    MEO,
    MIN_CUMULATIVE_YEAR,
    ORBIT_MAPPING,
    OTHER_ORBIT,
    SSO_OTHER,
    SSO_STARLINK,
    STARLINK_CAPACITY_START,
    TRANSATMOSPHERIC,
    OrbitCategory,
)
from spacex_graphs.parsing import FOOTNOTE, LaunchRecord
from spacex_graphs.validation import OutcomeKind, PublishedLaunch, outcome_kind


class Col:
    """Column names of the frames built here.

    Plotting and output import these instead of repeating the strings, so the
    frames' shape is one visible contract rather than an implicit one.
    """

    YEAR: Final = "Year"
    RAW_ORBIT: Final = "RawOrbit"
    ORBIT: Final = "Orbit"
    PAYLOAD: Final = "Payload"
    REPORTED_MASS: Final = "ReportedMass"
    MASS: Final = "PayloadMass"
    DATETIME: Final = "DateTime"
    VEHICLE: Final = "Vehicle"
    OUTCOME: Final = "Outcome"
    DAY_OF_YEAR: Final = "DayOfYear"
    CUMULATIVE_MASS: Final = "CumulativePayloadMass"
    MASS_UNREPORTED: Final = "MassUnreported"


# The three frame shapes passed between transform, plotting, and output. They
# are distinct types so that mypy rejects, say, the launch frame where the
# per-year totals are expected; only the functions here create them.
# One row per launch, from build_dataframe:
LaunchFrame = NewType("LaunchFrame", pd.DataFrame)
# Counted mass per year and orbit category, from payload_mass_by_year_orbit:
YearOrbitFrame = NewType("YearOrbitFrame", pd.DataFrame)
# Per-year cumulative mass points, from build_cumulative_frame:
CumulativeFrame = NewType("CumulativeFrame", pd.DataFrame)

# The cumulative chart overlays every year on one shared calendar: a leap
# year's, so that each date sits on the same day number in every year. Without
# it, March 1 onwards would be a day further right in leap years than in others.
LEAP_REFERENCE_YEAR: Final = 2020
DAYS_IN_LEAP_YEAR: Final = 366


_CASEFOLDED_ORBITS = MappingProxyType(
    {raw.casefold(): category for raw, category in ORBIT_MAPPING.items()}
)

# Fallbacks for orbit text not in ORBIT_MAPPING, tried in order
_ORBIT_PATTERNS: Final[tuple[tuple[re.Pattern[str], OrbitCategory], ...]] = (
    (re.compile(r"\b(?:sub[-–— ]?orbital|transatmospheric)\b"), TRANSATMOSPHERIC),
    (re.compile(r"\bheliocentric\b"), HELIOCENTRIC),
    (re.compile(r"\b(?:blt|ballistic lunar transfer)\b"), BLT),
    (re.compile(r"\b(?:sso|sun[-–— ]synchronous)\b"), SSO_OTHER),
    (re.compile(r"\b(?:gto|geo|geostationary)\b"), GTO_GEO),
    (re.compile(r"\b(?:meo|medium earth orbit)\b"), MEO),
    (re.compile(r"\b(?:leo|low earth orbit)\b"), LEO_OTHER),
)


def _starlink_category(category: OrbitCategory) -> OrbitCategory:
    if category == LEO_OTHER:
        return LEO_STARLINK
    if category == SSO_OTHER:
        return SSO_STARLINK
    return category


def _known_category(orbit: str) -> OrbitCategory | None:
    """The category for raw orbit text, or None if nothing recognizes it."""
    cleaned = " ".join(FOOTNOTE.sub("", orbit).casefold().split())
    known = _CASEFOLDED_ORBITS.get(cleaned)
    if known is not None:
        return known
    for pattern, category in _ORBIT_PATTERNS:
        if pattern.search(cleaned):
            return _starlink_category(category) if "(starlink)" in cleaned else category
    return None


def clean_orbit_category(orbit: str) -> OrbitCategory:
    """Maps raw orbit text, without footnotes, to a configured category."""
    return _known_category(orbit) or OTHER_ORBIT


def unrecognized_orbits(records: Iterable[LaunchRecord]) -> list[str]:
    """The orbit text of each launch that is "Other" only for want of a match."""
    return [r.orbit for r in records if _known_category(r.orbit) is None]


def categorize_starlink(payload: str, orbit: str) -> OrbitCategory:
    """Maps the raw orbit first, then tags Starlink payloads in LEO or SSO."""
    category = clean_orbit_category(orbit)
    return (
        _starlink_category(category) if "starlink" in payload.casefold() else category
    )


def _categories_by_day(
    launches: Iterable[tuple[datetime.date, str, str, str]],
) -> dict[tuple[datetime.date, str], Counter[OrbitCategory]]:
    """Counts the categories of (date, vehicle, payload, orbit) launches, grouped
    by date and vehicle."""
    days: dict[tuple[datetime.date, str], Counter[OrbitCategory]]
    days = defaultdict(Counter)
    for date, vehicle, payload, orbit in launches:
        days[(date, vehicle)][categorize_starlink(payload, orbit)] += 1
    return days


def category_changes(
    records: Iterable[LaunchRecord], published: Iterable[PublishedLaunch]
) -> list[str]:
    """Describes each published launch that moved to another orbit category.

    Published launches are categorized again here, by their raw orbit and payload,
    so changing ORBIT_MAPPING isn't a change: only new text from Wikipedia is.
    Launches are compared by date and vehicle, as in check_published_launches.
    """
    before = _categories_by_day(
        (launch.date, launch.vehicle, launch.payload, launch.orbit)
        for launch in published
    )
    after = _categories_by_day(
        (r.launch_datetime.date(), r.vehicle, r.payload, r.orbit) for r in records
    )
    return [
        f"{date.isoformat()} {vehicle}: {old} -> {new}"
        for (date, vehicle), categories in before.items()
        for old, new in zip(
            (categories - after[(date, vehicle)]).elements(),
            (after[(date, vehicle)] - categories).elements(),
            strict=False,
        )
    ]


def launch_succeeded(outcome: str) -> bool:
    """Whether a launch's payload mass counts toward the graphs.

    Qualified failures (even after "Success") don't count. The Crew Dragon
    abort test is a success because it delivered its test payload.
    """
    return outcome_kind(outcome) is OutcomeKind.SUCCESS


def build_dataframe(records: Sequence[LaunchRecord]) -> LaunchFrame:
    """Builds the launch DataFrame with standardized orbit categories.

    "Orbit" holds the category used by the graphs and "RawOrbit" the
    Wikipedia text. "ReportedMass" is the mass Wikipedia gives (missing when
    unknown), and "PayloadMass" is the mass the graphs count: the reported
    mass for successful launches, and 0 for failures or unknown masses.
    """
    df = pd.DataFrame(
        {
            Col.YEAR: [r.year for r in records],
            Col.RAW_ORBIT: [r.orbit for r in records],
            Col.PAYLOAD: [r.payload for r in records],
            Col.REPORTED_MASS: pd.array(
                [r.payload_mass for r in records], dtype="Int64"
            ),
            Col.MASS: [
                (r.payload_mass or 0) if launch_succeeded(r.outcome) else 0
                for r in records
            ],
            Col.DATETIME: pd.to_datetime([r.launch_datetime for r in records]),
            Col.VEHICLE: [r.vehicle for r in records],
            Col.OUTCOME: [r.outcome for r in records],
        }
    )
    df[Col.ORBIT] = [categorize_starlink(r.payload, r.orbit) for r in records]
    return LaunchFrame(df)


def _mass_unreported(df: LaunchFrame) -> pd.Series[bool]:
    """Whether each launch succeeded but counts as 0 kg for want of a mass."""
    return df[Col.REPORTED_MASS].isna() & df[Col.OUTCOME].map(launch_succeeded)


def years_missing_mass(df: LaunchFrame) -> frozenset[int]:
    """The years whose totals are well short because many masses are unreported."""
    launched = df.loc[df[Col.OUTCOME].map(launch_succeeded), Col.YEAR].value_counts()
    unreported = df.loc[_mass_unreported(df), Col.YEAR].value_counts()
    share = unreported / launched
    return frozenset(share.index[share > MARK_UNREPORTED_MASS_ABOVE].astype(int))


def by_year_caption(caption: str, incomplete_years: Collection[int]) -> str:
    """chart_caption for the bar chart, which marks the incomplete_years."""
    if not incomplete_years:
        return caption
    return (
        f"{caption}\n* Low total: over {MARK_UNREPORTED_MASS_ABOVE:.0%} of that "
        "year's successful launches have no reported mass."
    )


def cumulative_caption(caption: str, frame: CumulativeFrame) -> str:
    """chart_caption for the cumulative chart, which has ticks on its lines.

    The caption explains them, on its last line, because a legend entry or
    another line would leave less room for the data.
    """
    if not frame[Col.MASS_UNREPORTED].any():
        return caption
    return f"{caption} Ticks mark these launches."


def chart_caption(df: LaunchFrame) -> str:
    """The note under each chart: its source, how current it is, and the
    launches that count as zero because their mass isn't reported.

    It gives the latest two years' shares because missing masses are unevenly
    spread: a year with more of them looks lighter than it was. Built only from
    the data (not the clock), so the charts change only when the launches do.
    """
    source = "Data: Wikipedia contributors, CC BY-SA 4.0"
    if df.empty:
        return f"{source}. No launches available."
    latest = df[Col.DATETIME].max()
    successes = df[df[Col.OUTCOME].map(launch_succeeded)]
    launched = successes[Col.YEAR].value_counts()
    unreported = df.loc[_mass_unreported(df), Col.YEAR]
    total = len(unreported)
    shares = [
        f"{missing} of {launched[year]} in {year}"
        for year in (latest.year, latest.year - 1)
        if (missing := int((unreported == year).sum()))
    ]
    including = f",\nincluding {' and '.join(shares)}" if shares else ""
    launches = "launch" if total == 1 else "launches"
    count = "counts" if total == 1 else "count"
    return (
        f"{source}, launches through "
        f"{latest.day} {latest:%B %Y}.\n{total} successful {launches} with no "
        f"reported payload mass {count} as 0 kg{including}."
    )


def payload_mass_by_year_orbit(df: LaunchFrame) -> YearOrbitFrame:
    """Sums payload mass grouped by year and orbit category."""
    return YearOrbitFrame(
        df.groupby([Col.YEAR, Col.ORBIT])[Col.MASS].sum().reset_index()
    )


def calendar_day(date: datetime.date) -> int:
    """The date's day number on the shared leap-year calendar, from 1 to 366.

    March 1 is day 61 and December 31 day 366 in every year, so lines for
    leap and common years line up date for date.
    """
    return date.replace(year=LEAP_REFERENCE_YEAR).timetuple().tm_yday


def _calendar_days(dates: pd.Series[pd.Timestamp]) -> pd.Series[int]:
    """calendar_day for a datetime Series: common years skip February 29."""
    after_february = (dates.dt.month > 2) & ~dates.dt.is_leap_year
    days: pd.Series[int] = dates.dt.day_of_year + after_february.astype(int)
    return days


def _period_end(year: int, today: datetime.date) -> datetime.datetime:
    """The end of the last day plotted: today for the current year."""
    last_day = today if year == today.year else datetime.date(year, 12, 31)
    return datetime.datetime.combine(last_day, datetime.time(23, 59, 59))


def build_cumulative_frame(df: LaunchFrame, today: datetime.date) -> CumulativeFrame:
    """Builds the per-year cumulative payload mass series for plotting.

    Each year from MIN_CUMULATIVE_YEAR onwards gets a zero-mass point on
    January 1st, so its line starts at the origin, and a point at the end of
    its period (December 31st, or `today` for the current year), so its line
    extends to there. Returns one row per point, with "DayOfYear" (the day on
    the shared leap-year calendar: see calendar_day), "CumulativePayloadMass",
    and "MassUnreported" (a launch that should have raised the line) ready to
    plot.
    """
    recent = df[df[Col.YEAR] >= MIN_CUMULATIVE_YEAR]
    launches = recent[[Col.YEAR, Col.MASS, Col.DATETIME]].assign(
        **{Col.MASS_UNREPORTED: _mass_unreported(LaunchFrame(recent))}
    )
    years = recent[Col.YEAR].unique()
    starts = pd.DataFrame(
        {
            Col.YEAR: years,
            Col.MASS: 0,
            Col.DATETIME: [datetime.datetime(y, 1, 1) for y in years],
            Col.MASS_UNREPORTED: False,
        }
    )
    ends = pd.DataFrame(
        {
            Col.YEAR: years,
            Col.MASS: 0,
            Col.DATETIME: [_period_end(y, today) for y in years],
            Col.MASS_UNREPORTED: False,
        }
    )

    points = pd.concat([starts, launches, ends], ignore_index=True)
    points[Col.DATETIME] = pd.to_datetime(points[Col.DATETIME])
    # Keep boundaries on the correct side of any launches at the exact time.
    points = points.sort_values([Col.YEAR, Col.DATETIME], kind="stable")
    points[Col.CUMULATIVE_MASS] = points.groupby(Col.YEAR)[Col.MASS].cumsum()
    points[Col.DAY_OF_YEAR] = _calendar_days(points[Col.DATETIME])
    return CumulativeFrame(points.reset_index(drop=True))


def _kg(mass: float) -> str:
    return f"{mass:,.0f} kg"


def _by_year(series: pd.Series[float]) -> dict[int, float]:
    """A Series indexed by year as a plain dict, oldest year first."""
    return dict(
        sorted(zip(map(int, series.index.tolist()), map(float, series), strict=True))
    )


def by_year_summary(
    frame: YearOrbitFrame,
    current_year: int | None = None,
    incomplete_years: Collection[int] = (),
) -> str:
    """A text description of the bar chart for screen readers.

    Like chart_caption, it is built only from the data.
    """
    if frame.empty:
        return "Bar chart of SpaceX payload mass launched by year: no launches to show."
    totals = _by_year(frame.groupby(Col.YEAR)[Col.MASS].sum())
    parts = [
        f"Stacked bar chart of the payload mass SpaceX launched each year from "
        f"{min(totals)} to {max(totals)}, split by destination orbit."
    ]
    complete = {year: mass for year, mass in totals.items() if year != current_year}
    if complete:
        heaviest = max(complete, key=complete.__getitem__)
        parts.append(
            f"The heaviest full year is {heaviest}, with {_kg(complete[heaviest])}."
        )
    if current_year in totals:
        parts.append(f"{current_year} so far totals {_kg(totals[current_year])}.")
    if incomplete_years:
        years = ", ".join(map(str, sorted(incomplete_years)))
        parts.append(f"Marked with an asterisk: {years}.")
    return " ".join(parts)


def cumulative_summary(frame: CumulativeFrame, today: datetime.date) -> str:
    """A text description of the cumulative chart for screen readers.

    Names the year-end totals of the latest years and the current year's total
    so far. Like chart_caption, it is built only from the data and the date
    the frame was built for.
    """
    if frame.empty:
        return (
            "Line chart of SpaceX cumulative payload mass launched by year: "
            "no launches to show."
        )
    finals = _by_year(frame.groupby(Col.YEAR)[Col.CUMULATIVE_MASS].last())
    parts = [
        f"Line chart of the cumulative payload mass SpaceX launched over each "
        f"year from {min(finals)} to {max(finals)}, one line per year on a "
        f"shared calendar."
    ]
    past = [year for year in finals if year != today.year][-3:][::-1]
    if past:
        totals = ", ".join(f"{year} {_kg(finals[year])}" for year in past)
        parts.append(f"Year-end totals: {totals}.")
    if today.year in finals:
        parts.append(
            f"{today.year} reached {_kg(finals[today.year])} by {today.day} {today:%B}."
        )
    return " ".join(parts)


# Nominal downlink per satellite. Keep integer Gbps until the chart formats
# the cumulative totals, since rounding every flight would introduce drift.
_V2_MINI_GBPS: Final = 96
_V3_GBPS: Final = 1_000
_V2_MINI_KG: Final = 575

# A rideshare's total mass need not be the mass of its Starlinks. Sources
# for these counts are in outputs/README.md.
_RIDESHARE_COUNTS = MappingProxyType({"17-43": 21, "10-50": 29})


def _satellite_count(record: LaunchRecord) -> int | None:
    """Use only counts attached to Starlink, never group IDs or co-payloads."""
    if record.starlink_count is not None:
        return record.starlink_count
    payload = FOOTNOTE.sub("", record.payload).casefold()
    group = re.search(r"\bstarlink:?\s+group\s+(\d+-\d+)\b", payload)
    if group:
        count = re.match(r"\s*\((\d+) satellites?\)", payload[group.end() :])
        if count:
            return int(count[1])
        if group[1] in _RIDESHARE_COUNTS:
            return _RIDESHARE_COUNTS[group[1]]
        # Only infer a count for a dedicated Falcon flight with an exact
        # multiple of the optimized Mini mass. V3 masses are rounded.
        if record.vehicle == "Falcon 9" and group[0] == payload.strip():
            satellites, remainder = divmod(record.payload_mass or 0, _V2_MINI_KG)
            if not remainder:
                return satellites
    count = re.search(r"(?:^|\+\s*)(\d+) starlink\b", payload)
    return int(count[1]) if count else None


@dataclass(frozen=True)
class CapacityPoint:
    when: datetime.datetime
    falcon_gbps: int
    starship_gbps: int

    @property
    def total_gbps(self) -> int:
        return self.falcon_gbps + self.starship_gbps


@dataclass(frozen=True)
class StarlinkCapacity:
    """Cumulative nominal downlink, including start and end boundary points."""

    points: tuple[CapacityPoint, ...]
    omitted: int

    @property
    def launches(self) -> int:
        return len(self.points) - 2

    @property
    def subtitle(self) -> str:
        flights = "launch" if self.launches == 1 else "launches"
        total = self.points[-1].total_gbps / 1000
        return f"Estimated cumulative downlink  ·  {total:,.1f} Tbps from {self.launches} {flights}"

    @property
    def caption(self) -> str:
        latest = self.points[-2].when
        through = f" through {latest:%d %b %Y}" if self.launches else ""
        source = f"Launches{through} · Wikipedia contributors, CC BY-SA 4.0"
        rates = f"Downlink per satellite · {_V2_MINI_GBPS} Gbps on Falcon 9 and {_V3_GBPS / 1000:g} Tbps on Starship"
        missing = (
            f"\nLaunches omitted for unknown satellite counts: {self.omitted}."
            if self.omitted
            else ""
        )
        return f"{source}\n{rates}{missing}"

    @property
    def summary(self) -> str:
        last = self.points[-1]
        return (
            f"Cumulative Starlink capacity launched from {self.points[0].when:%d %B %Y} through {last.when:%d %B %Y}. "
            f"{self.subtitle}. Falcon 9 added {last.falcon_gbps / 1000:,.1f} Tbps "
            f"and Starship added {last.starship_gbps / 1000:,.1f} Tbps."
        )


def starlink_capacity(
    records: Iterable[LaunchRecord], today: datetime.date
) -> StarlinkCapacity:
    """Accumulate orbital Starlink deployments from a fixed start through today."""
    falcon = starship = omitted = 0
    points = [CapacityPoint(STARLINK_CAPACITY_START, 0, 0)]
    for record in sorted(records, key=lambda r: r.launch_datetime):
        if (
            record.launch_datetime < STARLINK_CAPACITY_START
            or record.launch_datetime.date() > today
            or (
                record.vehicle != "Falcon 9" and not record.vehicle.endswith("Starship")
            )
            or not launch_succeeded(record.outcome)
            or categorize_starlink(record.payload, record.orbit)
            not in (LEO_STARLINK, SSO_STARLINK)
            or "simulator" in record.payload.casefold()
        ):
            continue
        count = _satellite_count(record)
        if not count:
            omitted += 1
            continue
        if record.vehicle == "Falcon 9":
            falcon += count * _V2_MINI_GBPS
        else:
            starship += count * _V3_GBPS
        points.append(CapacityPoint(record.launch_datetime, falcon, starship))
    points.append(CapacityPoint(_period_end(today.year, today), falcon, starship))
    return StarlinkCapacity(tuple(points), omitted)
