"""Concurrent OED `location.csv` batch geocoder preserving columns and row order."""

from __future__ import annotations

import csv
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mailwoman_oed.client import MailwomanClient, MailwomanHTTPError
from mailwoman_oed.oed import (
    ADDRESS_MATCH_LABELS,
    OED_GEOCODE_COLUMNS,
    AddressMatchCode,
    OEDGeocodeValues,
    build_address_query,
    has_valid_coordinates,
    map_geocode_to_oed,
)


@dataclass
class BatchReport:
    """Summary metrics for one OED batch geocoding run."""

    input_path: str
    output_path: str
    total_rows: int = 0
    geocoded_rows: int = 0
    ungeocoded_rows: int = 0
    skipped_existing_rows: int = 0
    empty_address_rows: int = 0
    error_rows: int = 0
    address_match_counts: dict[str, int] = field(default_factory=dict)
    address_match_by_label: dict[str, int] = field(default_factory=dict)
    resolution_tier_counts: dict[str, int] = field(default_factory=dict)
    epistemic_status_counts: dict[str, int] = field(default_factory=dict)
    mean_geocode_quality: float | None = None
    elapsed_seconds: float = 0.0
    errors: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_path": self.input_path,
            "output_path": self.output_path,
            "total_rows": self.total_rows,
            "geocoded_rows": self.geocoded_rows,
            "ungeocoded_rows": self.ungeocoded_rows,
            "skipped_existing_rows": self.skipped_existing_rows,
            "empty_address_rows": self.empty_address_rows,
            "error_rows": self.error_rows,
            "address_match_counts": self.address_match_counts,
            "address_match_by_label": self.address_match_by_label,
            "resolution_tier_counts": self.resolution_tier_counts,
            "epistemic_status_counts": self.epistemic_status_counts,
            "mean_geocode_quality": self.mean_geocode_quality,
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "errors": self.errors,
        }

    def write_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")


@dataclass
class _RowOutcome:
    index: int
    status: str  # "geocoded" | "ungeocoded" | "skipped_existing" | "empty_address" | "error"
    values: OEDGeocodeValues | None = None
    resolution_tier: str | None = None
    epistemic_status: str | None = None
    error: str | None = None


def _resolve_column_map(fieldnames: list[str]) -> tuple[list[str], dict[str, str]]:
    """Return output header (preserving existing casing) and canonical -> actual column mapping."""
    lower_to_actual = {name.lower(): name for name in fieldnames}
    output_fields = list(fieldnames)
    col_map: dict[str, str] = {}

    for canonical in OED_GEOCODE_COLUMNS:
        existing = lower_to_actual.get(canonical.lower())
        if existing is not None:
            col_map[canonical] = existing
        else:
            output_fields.append(canonical)
            col_map[canonical] = canonical

    return output_fields, col_map


def _geocode_single_row(
    index: int,
    row: dict[str, str],
    client: MailwomanClient,
    overwrite: bool,
) -> _RowOutcome:
    if not overwrite and has_valid_coordinates(row):
        return _RowOutcome(index=index, status="skipped_existing")

    query = build_address_query(row)
    if not query:
        return _RowOutcome(
            index=index,
            status="empty_address",
            values=OEDGeocodeValues(
                latitude=None,
                longitude=None,
                address_match=AddressMatchCode.UNGEOCODED,
                geocode_quality=0.0,
                geocoder="Mailwoman",
            ),
        )

    try:
        response = client.geocode(query)
    except MailwomanHTTPError as exc:
        return _RowOutcome(
            index=index,
            status="error",
            values=OEDGeocodeValues(
                latitude=None,
                longitude=None,
                address_match=AddressMatchCode.UNGEOCODED,
                geocode_quality=0.0,
                geocoder="Mailwoman",
            ),
            error=str(exc),
        )

    mapped = map_geocode_to_oed(response)
    status = "geocoded" if mapped.latitude is not None else "ungeocoded"
    tier = response.get("resolution_tier")
    epistemic = response.get("epistemic_status")
    return _RowOutcome(
        index=index,
        status=status,
        values=mapped,
        resolution_tier=str(tier) if tier is not None else None,
        epistemic_status=str(epistemic) if epistemic is not None else None,
    )


def _apply_oed_values(
    row: dict[str, str],
    values: OEDGeocodeValues,
    col_map: dict[str, str],
) -> None:
    row[col_map["Latitude"]] = "" if values.latitude is None else f"{values.latitude:.7f}"
    row[col_map["Longitude"]] = "" if values.longitude is None else f"{values.longitude:.7f}"
    row[col_map["AddressMatch"]] = str(int(values.address_match))
    row[col_map["GeocodeQuality"]] = f"{values.geocode_quality:.2f}"
    row[col_map["Geocoder"]] = values.geocoder


def geocode_oed_csv(
    input_path: Path,
    output_path: Path,
    client: MailwomanClient,
    *,
    concurrency: int = 8,
    overwrite: bool = False,
) -> BatchReport:
    """Batch-geocode an OED `location.csv` file via Mailwoman and write an updated OED CSV."""
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")

    started = time.monotonic()

    with input_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"Input CSV '{input_path}' has no header row")
        input_fields = list(reader.fieldnames)
        rows = [dict(row) for row in reader]

    output_fields, col_map = _resolve_column_map(input_fields)
    outcomes: list[_RowOutcome | None] = [None] * len(rows)

    if rows:
        max_workers = min(concurrency, len(rows))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(_geocode_single_row, idx, row, client, overwrite)
                for idx, row in enumerate(rows)
            ]
            for future in as_completed(futures):
                outcome = future.result()
                outcomes[outcome.index] = outcome

    report = BatchReport(
        input_path=str(input_path),
        output_path=str(output_path),
        total_rows=len(rows),
    )

    match_counter: Counter[int] = Counter()
    tier_counter: Counter[str] = Counter()
    epistemic_counter: Counter[str] = Counter()
    qualities: list[float] = []

    for idx, row in enumerate(rows):
        outcome = outcomes[idx]
        assert outcome is not None

        if outcome.status == "skipped_existing":
            report.skipped_existing_rows += 1
            for canonical in OED_GEOCODE_COLUMNS:
                row.setdefault(col_map[canonical], "")
            continue

        if outcome.values is not None:
            _apply_oed_values(row, outcome.values, col_map)
            match_counter[int(outcome.values.address_match)] += 1
            qualities.append(outcome.values.geocode_quality)

        if outcome.status == "geocoded":
            report.geocoded_rows += 1
        elif outcome.status == "ungeocoded":
            report.ungeocoded_rows += 1
        elif outcome.status == "empty_address":
            report.empty_address_rows += 1
            report.ungeocoded_rows += 1
        elif outcome.status == "error":
            report.error_rows += 1
            report.ungeocoded_rows += 1
            report.errors.append(
                {
                    "row_index": idx,
                    "loc_number": row.get("LocNumber") or "",
                    "error": outcome.error or "Unknown error",
                }
            )

        if outcome.resolution_tier:
            tier_counter[outcome.resolution_tier] += 1
        if outcome.epistemic_status:
            epistemic_counter[outcome.epistemic_status] += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    report.address_match_counts = {
        str(code): count for code, count in sorted(match_counter.items())
    }
    report.address_match_by_label = {
        ADDRESS_MATCH_LABELS.get(code, f"Code {code}"): count
        for code, count in sorted(match_counter.items())
    }
    report.resolution_tier_counts = dict(sorted(tier_counter.items()))
    report.epistemic_status_counts = dict(sorted(epistemic_counter.items()))
    report.mean_geocode_quality = (
        round(sum(qualities) / len(qualities), 4) if qualities else None
    )
    report.elapsed_seconds = time.monotonic() - started
    return report
