# mailwoman-oed

Offline Open Exposure Data (OED) batch geocoder CLI for [Oasis LMF](https://oasislmf.org/) catastrophe modeling portfolios, powered by a local or self-hosted [Mailwoman](https://mailwoman.dev) HTTP server.

## Why self-hosted Mailwoman for OED portfolios?

Commercial geocoding APIs create two recurring blockers for catastrophe insurance exposure preparation:

1. **Zero per-row fees:** Geocoding millions of insured locations across renewal cycles, treaty submissions, and sensitivity runs costs $0 in per-request API charges when running against a local Mailwoman server.
2. **Zero coordinate-storage or redistribution restrictions:** Commercial geocoder terms of service frequently prohibit caching, persisting, or sharing geocoded `Latitude`/`Longitude` coordinates inside exposure databases, reinsurer bordereaux, or Oasis LMF exposure files. Self-hosted Mailwoman with open national address registers lets you store and exchange geocoded OED `location.csv` files without proprietary geocoder lock-in.
3. **Zero heavy runtime dependencies:** Pure Python standard library (`csv`, `urllib.request`, `concurrent.futures`, `argparse`) — installs cleanly into air-gapped actuarial and cat-modeling environments.

## Installation

```bash
pip install mailwoman-oed
```

Start a local Mailwoman server (default `http://localhost:9895`):

```bash
mailwoman serve --port 9895
```

## Quick start

```bash
mailwoman-oed examples/sample_location.csv \
  -o geocoded_location.csv \
  --report geocoding_report.json \
  --concurrency 8 \
  --check-health
```

By default, rows that already contain valid WGS-84 `Latitude` and `Longitude` values are preserved untouched. Pass `--overwrite` to re-geocode every row.

### CLI options

| Option | Env var | Default | Description |
| --- | --- | --- | --- |
| `input` | — | *(required)* | Input OED `location.csv` file |
| `-o, --output` | — | *(required)* | Output geocoded OED `location.csv` file |
| `--url` | `MAILWOMAN_URL` | `http://localhost:9895` | Base URL of the Mailwoman HTTP server |
| `--api-key` | `MAILWOMAN_API_KEY` | *(none)* | Optional `X-API-Key` header value |
| `--concurrency` | — | `8` | Maximum concurrent `POST /geocode` requests |
| `--timeout` | — | `30` | Per-request timeout in seconds |
| `--overwrite` | — | `false` | Re-geocode rows that already have valid coordinates |
| `--profile` | — | `functional` | Mailwoman geocoding profile (`functional` or `legal`) |
| `--report` | — | *(none)* | Write a JSON summary report of match-tier distribution |
| `--check-health` | — | `false` | Verify `GET /health` before starting |

## Official OED column and `AddressMatch` compliance

Column names, types, and `AddressMatch` codes match the official [OasisLMF/ODS_OpenExposureData](https://github.com/OasisLMF/ODS_OpenExposureData) specification (`OpenExposureData/OEDInputFields.csv` and `OpenExposureData/OtherValues.csv`, OED v4.0.0):

- **Input address columns read:** `StreetAddress`, `City`, `AreaName` (fallback `AreaCode`), `PostalCode`, `CountryCode`. All other existing OED columns and exact row order are preserved verbatim.
- **Output geocoding columns populated** (appended only when absent from the input header):
  - `Latitude` (`decimal`, `[-90, 90]`)
  - `Longitude` (`decimal`, `[-180, 180]`)
  - `AddressMatch` (`tinyint`, official OED geocoding resolution code)
  - `GeocodeQuality` (`float`, `[0, 1]`)
  - `Geocoder` (`varchar(20)`, e.g. `Mailwoman 11.5.0`)

### Mailwoman `resolution_tier` to OED `AddressMatch` mapping

| Mailwoman `resolution_tier` (and placement/hierarchy) | OED `AddressMatch` | Official OED label | `GeocodeQuality` |
| --- | --- | --- | --- |
| `unresolved` / no coordinates | `0` | Ungeocoded | `0.00` |
| `coordinate` | `1` | User Coordinate | `1.00` |
| `address_point` (`rooftop` / `entrance` / `access` / unset) | `2` | Exact Address - Building | `1.00` (`designated`) / `0.95` (`observed`) / `0.90` |
| `venue` | `2` | Exact Address - Building | `0.90` |
| `address_point` (`placement == "parcel"`) | `3` | Parcel | `1.00` (`designated`) / `0.95` (`observed`) / `0.90` |
| `interpolated` | `4` | Interpolated Street | `0.85` |
| `postcode` (unit-level / `uncertainty_m <= 250`) | `5` | High Resolution Postcode | `0.65` |
| `street` / `intersection` | `6` | Block Group / Streetname | `0.70` |
| `postcode` (district / area-level) | `7` | Postal Code | `0.55` |
| `admin` (`locality` / `city` / `borough` / `neighbourhood`) | `8` | City Centroid | `0.45` |
| `admin` (`region` / `state` / `county` / `province`) | `9` | Area | `0.30` |
| `admin` (`country` / `dependency`) | `20` | Country | `0.15` |

## Example JSON summary report (`--report`)

```json
{
  "input_path": "examples/sample_location.csv",
  "output_path": "geocoded_location.csv",
  "total_rows": 6,
  "geocoded_rows": 5,
  "ungeocoded_rows": 0,
  "skipped_existing_rows": 1,
  "empty_address_rows": 0,
  "error_rows": 0,
  "address_match_counts": {
    "2": 4,
    "5": 1
  },
  "address_match_by_label": {
    "Exact Address - Building": 4,
    "High Resolution Postcode": 1
  },
  "resolution_tier_counts": {
    "address_point": 4,
    "postcode": 1
  },
  "epistemic_status_counts": {
    "designated": 5
  },
  "mean_geocode_quality": 0.93,
  "elapsed_seconds": 0.0412,
  "errors": []
}
```

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

## License

MIT — see [LICENSE](LICENSE).
