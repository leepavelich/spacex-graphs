# SpaceX Payload Mass and Starlink Capacity

This project uses Wikipedia launch records to chart SpaceX payload mass by year and destination and estimate how much Starlink downlink capacity Falcon 9 and Starship have launched since January 1, 2025. Suborbital flights, such as Starship test flights carrying Starlink simulators, count as launched mass under the Transatmospheric category.

The scraper reads Wikipedia's year-specific Falcon launch archives as well as the current Falcon and Starship launch pages. The graphs and CSV are derived from those pages, written by Wikipedia contributors and licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

Wikipedia gives no payload mass for some launches, mostly classified ones, and the mass charts count those as 0 kg. Treat each total as a lower bound, and compare years with care: some years have more unknown masses than others. On the cumulative chart, a tick crosses the line at each launch without a reported mass, so a flat stretch full of ticks is missing data rather than launches. The bar chart puts an asterisk on years where more than 10% of successful launches have no reported mass. The caption under each chart gives the number for the latest two years.

## Payload Mass Launched by Year and Destination

![Payload Mass Launched by Year and Destination](outputs/payload_mass_to_orbit_by_year.svg)

## Cumulative Payload Mass Launched (2017 onwards)

![Cumulative Payload Mass Launched](outputs/cumulative_payload_mass_to_orbit.svg)

## Starlink capacity added since the start of 2025

![Cumulative Starlink downlink capacity launched by Falcon 9 and Starship](outputs/starlink_capacity.svg)

The chart starts at zero on January 1, 2025 and extends through the current UTC day. Each step adds the estimated downlink capacity of a successful Starlink launch to low Earth or sun-synchronous orbit. The blue band shows Starship’s contribution to the total. The chart excludes simulators and suborbital tests.

### Capacity assumptions

| Launch vehicle | Assumed satellite | Downlink per satellite |
| --- | --- | ---: |
| Falcon 9 | Starlink V2 Mini, including direct-to-cell variants | [96 Gbps](https://www.rvmobileinternet.com/2025-satellite-mobile-internet-update-starlink-kuiper-direct-to-cellular-and-more/) |
| Starship | Starlink V3 | [1 Tbps](https://starlink.com/ls/updates/starlink-version-3-satellites) |

The chart multiplies each batch’s satellite count by the rate above. It counts capacity at launch and never subtracts retired satellites, so the total measures what SpaceX has launched. Actual network throughput depends on which satellites are in service and how much traffic they carry.

Satellite counts come from Wikipedia’s launch descriptions or payload names. If a dedicated Falcon 9 flight has no count, the chart assumes **575 kg per satellite** and accepts only exact multiples. It never infers counts from combined rideshare mass. The chart caption and run log flag any launches omitted for lack of a count. See [rideshare counts and rounding](outputs/README.md#starlink-capacity).

## Running with Docker (recommended)

Docker installs the pinned dependencies for you. You need Docker with Docker Compose.

```bash
docker compose run --build --rm graphs
```

`--build` keeps the image up to date with the code, and is quick when nothing has changed. The command fetches the Wikipedia pages and saves the graphs and CSV to `outputs/`. A container has no display, so Docker always saves rather than showing the graphs on screen. To add flags, include `--output` too, as in `docker compose run --build --rm graphs --output -q`. Downloaded pages are kept in a Docker volume, so later runs only re-download pages that changed.

The scheduled workflow uses this Dockerfile, whose base image is pinned by digest, for its tests and renders. Local Docker and CI use the same fonts and produce byte-identical SVGs for the same checkout, launch data, UTC date, and image platform. To match CI on an ARM host, run `DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose run --build --rm graphs`.

The container runs as a user with ID 1000. On a Linux host where your user ID differs, run it as your own user so the files it writes in `outputs/` belong to you:

```bash
docker compose run --build --rm --user "$(id -u):$(id -g)" graphs
```

Keep using the same UID with a given cache volume. Fresh volumes let any UID create files, but the sticky bit prevents non-owners from replacing another UID's files. If you switch UIDs or hit a permission error in an older cache, remove the disposable cache with `docker compose down -v`. This does not remove the bind-mounted `outputs/` directory, which must itself be writable by the UID you run as.

## Running locally

You need Python 3.15 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements.txt

# Show the graphs on screen
python3 graphs.py

# Save the graphs and CSV to outputs/
python3 graphs.py --output
```

`python3 -m spacex_graphs` supports the same options. Add `-q` to print only warnings and errors.

## Outputs

With `--output`, the script writes four files to `outputs/`:

- `payload_mass_to_orbit_by_year.svg`: a stacked bar chart of payload mass launched to each destination by year
- `cumulative_payload_mass_to_orbit.svg`: a line chart of cumulative payload mass launched, from 2017 onwards
- `starlink_capacity.svg`: a step chart of estimated cumulative Starlink downlink capacity in Tbps since January 1, 2025, by vehicle and in total
- `spacex_launches.csv`: every parsed launch, with its raw and categorized orbit and its outcome. `Payload Mass (kg)` is the mass Wikipedia reports, blank when unknown or classified. `Counted Mass (kg)` is what the mass charts sum, which is 0 for failed launches and for launches whose mass is unknown.

All three SVGs set `role="img"` and use `aria-labelledby` to point to a `<title>` and a `<desc>` for screen readers. They switch to a dark palette automatically when the viewer matches `prefers-color-scheme: dark`. The cumulative chart labels highlighted years directly and uses a shared 366-day leap-year x-axis so the same calendar dates line up in leap and common years.

Downloaded pages are cached in `.cache/`. The script asks Wikipedia for updates without re-downloading unchanged pages. Every run with `--output` writes all four files again. The same launch data, UTC date, code, and libraries give byte-identical files, so Git shows a change only when there is one.

The run exits with code 1 and does not publish when any of these checks fails.

- A completed year from 2012 onwards has no Falcon launches.
- A Wikipedia page can't be fetched or parses to no launches, and has no usable cached copy confirmed current within the past three days. With such a copy, the run succeeds on the cached data and prints a warning, so a page whose layout has changed can take up to three days to fail the run.
- No Falcon launch is found within the past 30 days.
- A table row looks like a past launch but can't be parsed.
- A launch in the published CSV is missing, its known mass becomes unknown, or its reported mass drops by both more than 50% and at least 1,000 kg.
- A launch in the published CSV that counted toward the graphs no longer has a successful outcome.
- More than five launches in the published CSV move to another orbit category in one run. Up to five are published, with a warning that names them.
- A reported payload mass is negative or exceeds its vehicle's plausibility limit.
- No outcomes are classified as successful, or more than two launches have an outcome the script doesn't recognize. Up to two count as 0 kg, with a warning that names them.
- More than five launches have an orbit the script doesn't recognize. Up to five count as `Other`, with a warning that names them.
- The published baseline CSV exists but is malformed.

A GitHub Actions workflow runs the tests and renders daily in Docker, then commits any changed outputs. See [Output methodology](outputs/README.md#methodology) for how the CSV and graphs handle rideshares and incomplete mass data.

### Troubleshooting scheduled updates

Open the failed run linked in the `scheduled-graph-update` issue and read its annotations and job summary. Close the issue once a scheduled run succeeds.

- If a past year has no Falcon launches, or many published launches from one year go missing, check whether Wikipedia moved them to their own archive page. This can happen at any time of year. Add the new page and its table layout to `WIKIPEDIA_PAGES` in `config.py`. Don't delete the CSV for this: the launches still exist, and without the baseline a partial move could be published.
- If a published launch or its mass goes missing or stops counting, its reported mass drops sharply, or many launches change orbit category, check Wikipedia and the parser first. If the source change is genuine and should pass, explain it in a PR and delete `outputs/spacex_launches.csv` in that PR. The next scheduled run will establish a fresh validation baseline.
- If orbits aren't recognized, map their exact text to a category in `ORBIT_MAPPING` in `config.py`. A warning about one or two new orbits is fixed the same way.
- If outcomes aren't recognized, check that the table's outcome column hasn't moved. If the wording is just new, teach `_SUCCESS` or `_FAILURE` in `validation.py` to match it.
- If a row can't be parsed or a page has no launches, compare the page's table with its row parser in `parsing.py`. A mistyped date is quicker to correct on Wikipedia.
- If a payload mass is implausible, check it against the launch's source and correct Wikipedia if it's a typo. Raise the vehicle's limit in `MAX_PAYLOAD_MASS_KG` only for a real payload.
- If no Falcon launch is recent but launches have continued, look for a new page or table layout. If SpaceX really has paused, raise `MAX_DAYS_SINCE_LAUNCH` until launches resume.

The daily job runs the tests before it renders. Adding a page or an orbit, or raising the launch gap to at most 120 days, needs no test changes. Changing or removing an existing page, orbit, or other limit also means updating the test that pins it.

## Project Structure

`graphs.py` and `python3 -m spacex_graphs` are equivalent entry points. The implementation lives in the `spacex_graphs/` package:

- `config.py` — Wikipedia URLs, HTTP settings, orbit-category mapping
- `errors.py` — shared error type for data that cannot be published
- `cache.py` — HTTP caching (ETag/Last-Modified)
- `parsing.py` — parses launch records from Wikipedia's HTML tables
- `validation.py` — checks the parsed launches are complete enough to publish
- `transform.py` — orbit categorization and DataFrame preparation
- `plotting.py` — builds the matplotlib figures
- `output.py` — writes the SVG and CSV files
- `cli.py` — command-line interface and orchestration

## Development

Install the development tools, which include the runtime dependencies:

```bash
pip install --require-hashes -r requirements-dev.txt
```

From the repository root, run:

```bash
scripts/check.sh
```

The script runs the Python checks, dependency audits, and a read-only lockfile sync check. It also runs `actionlint`, `hadolint`, and `shellcheck` when installed locally. CI runs these checks on every pull request, on pushes to `main`, and weekly. It runs the three infrastructure linters in hardened, digest-pinned containers and runs the full unit suite in the same hardened runtime image as the scheduled workflow.

To repeat CI's Docker smoke checks and its unit tests in the runtime image, run:

```bash
docker build --tag spacex-graphs .
docker run --rm spacex-graphs --help
docker run --rm --user 12345:12345 --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges:true spacex-graphs --help
docker run --rm --user 12345:12345 --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --entrypoint python3 spacex-graphs -m spacex_graphs --help
docker run --rm --network none --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges:true --user 12345:12345 \
  -v "$PWD/tests:/app/tests:ro" -v "$PWD/outputs:/app/outputs:ro" \
  --entrypoint python3 spacex-graphs -m unittest discover -s tests
```

Dependencies are declared in `requirements.in` and `requirements-dev.in` and locked, with hashes, in the matching `.txt` files. Edit the `.in` file and run `scripts/update-locks.sh` to change a dependency. For bulk upgrades, match Dependabot's seven-day cooldown by setting a UTC cutoff:

```bash
cutoff=$(python3 -c 'from datetime import UTC, datetime, timedelta; print((datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds"))')
UV_EXCLUDE_NEWER="$cutoff" scripts/update-locks.sh --upgrade
```

Set the environment variable rather than passing `--exclude-newer`, which would change the lock header. CI fails if a lock doesn't match its `.in` file.

Leave committing the generated SVGs and CSV to the scheduled workflow. A local run changes those tracked files, which can block the next `git pull`; run `git restore 'outputs/*.svg' 'outputs/*.csv'` to discard your copies. Use the CI Docker platform for preview renders when you need a byte-for-byte match. Matplotlib uses its bundled DejaVu Sans font, but FreeType builds and other platform rendering differences can change a native render.

## License

The code is released under the [MIT License](LICENSE). The graphs and CSV in `outputs/` are adapted from Wikipedia content by Wikipedia contributors, so they are licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) instead; [outputs/README.md](outputs/README.md) has the attribution. The test fixtures are Wikipedia excerpts under the same license, as [tests/fixtures/README.md](tests/fixtures/README.md) notes.

## Contributing

Contributions are welcome. [AGENTS.md](AGENTS.md) describes the project's design rules and conventions, for people and coding agents alike: Conventional Commits, rebasing branches rather than merging `main`, and attaching before-and-after renders when a change alters the graphs.
