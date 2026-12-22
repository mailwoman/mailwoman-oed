"""Integration tests for concurrent OED CSV batch geocoding with a mock HTTP server."""

from __future__ import annotations

import csv
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from mailwoman_oed.client import MailwomanClient
from mailwoman_oed.processor import geocode_oed_csv


@pytest.fixture()
def mock_mailwoman_server() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    received: list[dict[str, Any]] = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/health":
                body = json.dumps({"status": "ok", "uptime_s": 12.5}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw)
            with lock:
                received.append(
                    {
                        "path": self.path,
                        "api_key": self.headers.get("X-API-Key"),
                        "body": payload,
                    }
                )

            address = payload.get("address", "")
            # Add slight jitter for Washington so concurrent threads finish out of order.
            if "Washington" in address:
                time.sleep(0.03)
                resp = {
                    "lat": 38.8976763,
                    "lon": -77.0365298,
                    "resolution_tier": "address_point",
                    "epistemic_status": "designated",
                    "placement": "rooftop",
                    "engine": {"version": "11.5.0"},
                }
            elif "Downing Street" in address:
                resp = {
                    "lat": 51.503396,
                    "lon": -0.127764,
                    "resolution_tier": "postcode",
                    "epistemic_status": "designated",
                    "postcode": "SW1A 2AA",
                    "engine": {"version": "11.5.0"},
                }
            elif "Brickell" in address:
                resp = {
                    "lat": 25.7617000,
                    "lon": -80.1918000,
                    "resolution_tier": "interpolated",
                    "epistemic_status": "derived",
                    "engine": {"version": "11.5.0"},
                }
            elif "FAIL_HTTP" in address:
                err = json.dumps(
                    {"error": "geocoder unavailable", "detail": "no index loaded"}
                ).encode("utf-8")
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(err)
                return
            elif "UNKNOWN_PLACE" in address:
                resp = {
                    "lat": None,
                    "lon": None,
                    "resolution_tier": "admin",
                    "epistemic_status": "unresolved",
                    "engine": {"version": "11.5.0"},
                }
            else:
                resp = {
                    "lat": 52.5170365,
                    "lon": 13.3888599,
                    "resolution_tier": "address_point",
                    "epistemic_status": "observed",
                    "placement": "parcel",
                    "engine": {"version": "11.5.0"},
                }

            body = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}", received
    finally:
        server.shutdown()
        server.server_close()


def test_geocode_sample_csv_preserves_columns_order_and_skips_existing(
    mock_mailwoman_server: tuple[str, list[dict[str, Any]]],
    tmp_path: Path,
) -> None:
    base_url, received = mock_mailwoman_server
    sample_csv = Path(__file__).resolve().parent.parent / "examples" / "sample_location.csv"
    output_csv = tmp_path / "geocoded_location.csv"
    report_json = tmp_path / "report.json"

    client = MailwomanClient(base_url, api_key="oed-secret")
    assert client.health()["status"] == "ok"

    report = geocode_oed_csv(
        sample_csv,
        output_csv,
        client,
        concurrency=4,
        overwrite=False,
    )
    report.write_json(report_json)

    assert report.total_rows == 6
    assert report.geocoded_rows == 5
    assert report.skipped_existing_rows == 1
    assert report.ungeocoded_rows == 0
    assert report.error_rows == 0
    assert all(req["api_key"] == "oed-secret" for req in received)
    assert len(received) == 5

    with sample_csv.open("r", encoding="utf-8", newline="") as handle:
        in_reader = csv.DictReader(handle)
        in_fields = in_reader.fieldnames
        in_rows = list(in_reader)

    with output_csv.open("r", encoding="utf-8", newline="") as handle:
        out_reader = csv.DictReader(handle)
        assert out_reader.fieldnames == in_fields
        out_rows = list(out_reader)

    # Row order preserved exactly.
    assert [r["LocNumber"] for r in out_rows] == [r["LocNumber"] for r in in_rows]

    # Row 0 (US Washington) -> Exact Address - Building (2), quality 1.00.
    assert out_rows[0]["Latitude"] == "38.8976763"
    assert out_rows[0]["Longitude"] == "-77.0365298"
    assert out_rows[0]["AddressMatch"] == "2"
    assert out_rows[0]["GeocodeQuality"] == "1.00"
    assert out_rows[0]["Geocoder"] == "Mailwoman 11.5.0"

    # Row 1 (GB SW1A 2AA postcode fallback) -> High Resolution Postcode (5).
    assert out_rows[1]["AddressMatch"] == "5"
    assert out_rows[1]["GeocodeQuality"] == "0.65"

    # Row 2 (DE Berlin parcel) -> Parcel (3), quality 0.95.
    assert out_rows[2]["AddressMatch"] == "3"
    assert out_rows[2]["GeocodeQuality"] == "0.95"

    # Row 4 (Miami pre-geocoded) preserved untouched when overwrite=False.
    assert out_rows[4]["Latitude"] == "25.7616810"
    assert out_rows[4]["AddressMatch"] == "1"
    assert out_rows[4]["Geocoder"] == "ClientSurvey"

    # JSON summary report is valid and matches counts.
    loaded_report = json.loads(report_json.read_text(encoding="utf-8"))
    assert loaded_report["geocoded_rows"] == 5
    assert loaded_report["skipped_existing_rows"] == 1
    assert loaded_report["address_match_counts"] == {"2": 1, "3": 3, "5": 1}


def test_overwrite_and_missing_columns_and_errors(
    mock_mailwoman_server: tuple[str, list[dict[str, Any]]],
    tmp_path: Path,
) -> None:
    base_url, _ = mock_mailwoman_server
    input_csv = tmp_path / "minimal_location.csv"
    output_csv = tmp_path / "minimal_out.csv"

    with input_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["PortNumber", "AccNumber", "LocNumber", "StreetAddress", "CountryCode"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "PortNumber": "P1",
                "AccNumber": "A1",
                "LocNumber": "L1",
                "StreetAddress": "1450 Brickell Ave",
                "CountryCode": "US",
            }
        )
        writer.writerow(
            {
                "PortNumber": "P1",
                "AccNumber": "A1",
                "LocNumber": "L2",
                "StreetAddress": "FAIL_HTTP",
                "CountryCode": "US",
            }
        )
        writer.writerow(
            {
                "PortNumber": "P1",
                "AccNumber": "A1",
                "LocNumber": "L3",
                "StreetAddress": "UNKNOWN_PLACE",
                "CountryCode": "ZZ",
            }
        )
        writer.writerow(
            {
                "PortNumber": "P1",
                "AccNumber": "A1",
                "LocNumber": "L4",
                "StreetAddress": "",
                "CountryCode": "",
            }
        )

    client = MailwomanClient(base_url)
    report = geocode_oed_csv(input_csv, output_csv, client, concurrency=2, overwrite=True)

    assert report.total_rows == 4
    assert report.geocoded_rows == 1
    assert report.error_rows == 1
    assert report.empty_address_rows == 1
    assert report.ungeocoded_rows == 3
    assert len(report.errors) == 1
    assert report.errors[0]["loc_number"] == "L2"

    with output_csv.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == [
            "PortNumber",
            "AccNumber",
            "LocNumber",
            "StreetAddress",
            "CountryCode",
            "Latitude",
            "Longitude",
            "AddressMatch",
            "GeocodeQuality",
            "Geocoder",
        ]
        rows = list(reader)

    assert rows[0]["AddressMatch"] == "4"
    assert rows[1]["AddressMatch"] == "0"
    assert rows[1]["Latitude"] == ""
    assert rows[2]["AddressMatch"] == "0"
    assert rows[3]["AddressMatch"] == "0"
