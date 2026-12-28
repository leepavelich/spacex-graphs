"""Static configuration: data sources, HTTP settings, paths, and orbit categories."""

import datetime
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal, NamedTuple

# Default directories, relative to the current directory; cli.run passes them
# down, so nothing else reads these
OUTPUT_DIR: Final = "outputs"
CACHE_DIR: Final = ".cache"

REQUEST_TIMEOUT: Final = 10
MAX_FETCH_WORKERS: Final = 5
MAX_RESPONSE_BYTES: Final = 20 * 1024 * 1024
# Wikimedia's User-Agent policy asks automated clients to identify themselves
# with a way to get in touch, and may block generic or spoofed browser UAs:
# https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy
HEADERS: Final[Mapping[str, str]] = MappingProxyType(
    {"User-Agent": "spacex-graphs/1.0 (https://github.com/leepavelich/spacex-graphs)"}
)

# Launch tables come in one of these layouts, each with its own row parser
TableLayout = Literal["falcon", "starship"]


class Page(NamedTuple):
    """A Wikipedia launch list: a display name, its URL, and its table layout."""

    name: str
    url: str
    layout: TableLayout


_FALCON_LIST: Final = (
    "https://en.wikipedia.org/wiki/List_of_Falcon_9_and_Falcon_Heavy_launches"
)
_STARSHIP_LIST: Final = "https://en.wikipedia.org/wiki/List_of_Starship_launches"

# The Wikipedia pages listing SpaceX launches
WIKIPEDIA_PAGES: Final[tuple[Page, ...]] = (
    Page("Falcon 2010-2019", f"{_FALCON_LIST}_(2010%E2%80%932019)", "falcon"),
    Page("Falcon 2020-2022", f"{_FALCON_LIST}_(2020%E2%80%932022)", "falcon"),
    Page("Falcon 2023", f"{_FALCON_LIST}_(2023)", "falcon"),
    Page("Falcon 2024", f"{_FALCON_LIST}_(2024)", "falcon"),
    Page("Falcon current", _FALCON_LIST, "falcon"),
    Page("Starship launches", _STARSHIP_LIST, "starship"),
)

# When Wikipedia can't be reached, cached pages are used only if they were last
# confirmed current within this window. Past it the run fails instead, so a
# blocked or broken fetch can't keep publishing frozen data as if it were new.
STALE_CACHE_LIMIT: Final = datetime.timedelta(days=3)

# Falcon has launched every year since 2012 (2011 had no launches). A past year
# with no Falcon launches means a page is missing from WIKIPEDIA_PAGES, most
# likely because Wikipedia split a year out of the current list into its own page.
FIRST_CONTINUOUS_YEAR: Final = 2012

# The newest parsed Falcon launch must be at most this old. Falcon hasn't gone
# more than 18 days between launches since 2022, so a longer gap almost always
# means new launches have stopped parsing; if SpaceX really has paused for
# this long, raise the limit until launches resume.
MAX_DAYS_SINCE_LAUNCH: Final = 30

# Generous upper bounds (kg) to catch unit errors rather than enforce rated
# capacity. A Starship block variant has the same ceiling as Starship.
MAX_PAYLOAD_MASS_KG: Final[Mapping[str, int]] = MappingProxyType(
    {"Falcon 1": 2_000, "Falcon 9": 30_000, "Falcon Heavy": 75_000, "Starship": 300_000}
)
DEFAULT_MAX_PAYLOAD_MASS_KG: Final = MAX_PAYLOAD_MASS_KG["Starship"]

# Catch likely digit or unit regressions while allowing ordinary corrections.
MAX_PUBLISHED_MASS_DROP_FRACTION: Final = 0.5
MIN_PUBLISHED_MASS_DROP_KG: Final = 1_000

# Wikipedia sometimes corrects a published launch's orbit. Tolerate a few in one
# run, with a warning, but catch a change to a whole table's orbits or payloads.
MAX_PUBLISHED_CATEGORY_CHANGES: Final = 5

# A launch with an unfamiliar outcome counts as 0 kg. Tolerate one or two, with a
# warning for each run, but catch a swapped or reworded column. This is a count,
# not a fraction, so it stays as strict as the history grows.
MAX_UNRECOGNIZED_OUTCOMES: Final = 2

# Launches whose orbit text matches nothing below count as "Other". Tolerate a few
# new orbits, with a warning for each run, but catch a swapped or reworded column.
# This is a count, not a fraction, so it stays as strict as the history grows.
MAX_UNRECOGNIZED_ORBITS: Final = 5

# The bar chart marks a year's total as low when more than this share of its
# successful launches have no reported mass
MARK_UNREPORTED_MASS_ABOVE: Final = 0.1

# Fixed origin for the capacity chart. Only its right edge advances with time.
STARLINK_CAPACITY_START: Final = datetime.datetime(2025, 1, 1)

# The cumulative graph only shows years from this one onwards
MIN_CUMULATIVE_YEAR: Final = 2017

# Years before this are drawn in muted grey as context: their payload mass is
# tiny next to recent years, so they shouldn't compete for attention
HIGHLIGHT_FROM_YEAR: Final = 2020

# The orbit categories the graphs show, in legend order. Every category
# produced by ORBIT_MAPPING or transform's fallbacks must be one of these, and
# plotting must give each a color; the tests check both.
LEO_STARLINK: Final = "LEO (Starlink)"
LEO_OTHER: Final = "LEO (Other)"
SSO_STARLINK: Final = "SSO (Starlink)"
SSO_OTHER: Final = "SSO (Other)"
MEO: Final = "MEO"
GTO_GEO: Final = "GTO/GEO"
BLT: Final = "BLT"
HELIOCENTRIC: Final = "Heliocentric"
TRANSATMOSPHERIC: Final = "Transatmospheric"
OTHER_ORBIT: Final = "Other"
OrbitCategory = Literal[
    "LEO (Starlink)",
    "LEO (Other)",
    "SSO (Starlink)",
    "SSO (Other)",
    "MEO",
    "GTO/GEO",
    "BLT",
    "Heliocentric",
    "Transatmospheric",
    "Other",
]
ORBIT_CATEGORIES: Final[tuple[OrbitCategory, ...]] = (
    LEO_STARLINK,
    LEO_OTHER,
    SSO_STARLINK,
    SSO_OTHER,
    MEO,
    GTO_GEO,
    BLT,
    HELIOCENTRIC,
    TRANSATMOSPHERIC,
    OTHER_ORBIT,
)

# Maps raw Wikipedia orbit descriptions to the categories above. Footnote
# markers like "[338]" are removed before lookup, so keys never include them.
ORBIT_MAPPING: Final[Mapping[str, OrbitCategory]] = MappingProxyType(
    {
        "Ballistic lunar transfer (BLT)": BLT,
        BLT: BLT,
        "Classified": OTHER_ORBIT,
        "GEO": GTO_GEO,
        "GTO": GTO_GEO,
        "HEO for P/2 orbit": OTHER_ORBIT,
        HELIOCENTRIC: HELIOCENTRIC,
        "Heliocentric 0.99–1.67 AU (close to Mars transfer orbit)": HELIOCENTRIC,
        "High Elliptical HEO": OTHER_ORBIT,
        "LEO": LEO_OTHER,
        "LEO (ISS)": LEO_OTHER,
        LEO_STARLINK: LEO_STARLINK,
        "LEO / MEO": OTHER_ORBIT,
        MEO: MEO,
        "Molniya": OTHER_ORBIT,
        "PO": LEO_OTHER,
        "Polar": LEO_OTHER,
        "Polar LEO": LEO_OTHER,
        "Polar orbit": LEO_OTHER,
        "Polar orbit LEO": LEO_OTHER,
        "Polar (Retrograde)": LEO_OTHER,  # Fram2: a crewed polar LEO flight
        "Retrograde LEO": LEO_OTHER,
        "SSO": SSO_OTHER,
        SSO_STARLINK: SSO_STARLINK,
        "Sub-orbital": TRANSATMOSPHERIC,
        "Suborbital": TRANSATMOSPHERIC,
        "Sun–Earth L1": OTHER_ORBIT,
        "Sun–Earth L1 insertion": OTHER_ORBIT,
        "Sun–Earth L2": OTHER_ORBIT,
        "Sun–Earth L2 injection": OTHER_ORBIT,
        "TLI": OTHER_ORBIT,
        TRANSATMOSPHERIC: TRANSATMOSPHERIC,
        "—": TRANSATMOSPHERIC,  # Starship test flights often have — for orbit
        # Starship flights that carried Starlink satellites (or simulators) on a
        # suborbital trajectory: the payload never reached orbit, so it counts as
        # Transatmospheric rather than as a Starlink orbit
        "Suborbital (Starlink)": TRANSATMOSPHERIC,
        "Sub-orbital (Starlink)": TRANSATMOSPHERIC,
        "Transatmospheric (Starlink)": TRANSATMOSPHERIC,
    }
)
