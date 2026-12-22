"""CLI tests for `mailwoman-oed`."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mailwoman_oed.cli import main


@pytest.fixture()
def cli_mock_server() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            body = json.dumps({"status": "ok", "uptime_s": 1.0}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = json.dumps(
                {
                    "lat": 51.503396,
                    "lon": -0.127764,
                    "resolution_tier": "address_point",
                    "epistemic_status": "designated",
                    "placement": "rooftop",
                    "engine": {"version": "11.5.0"},
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_cli_end_to_end(
    cli_mock_server: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample_csv = Path(__file__).resolve().parent.parent / "examples" / "sample_location.csv"
    output_csv = tmp_path / "out.csv"
    report_json = tmp_path / "summary.json"

    exit_code = main(
        [
            str(sample_csv),
            "-o",
            str(output_csv),
            "--url",
            cli_mock_server,
            "--concurrency",
            "4",
            "--overwrite",
            "--check-health",
            "--report",
            str(report_json),
        ]
    )

    assert exit_code == 0
    assert output_csv.is_file()
    assert report_json.is_file()
    report = json.loads(report_json.read_text(encoding="utf-8"))
    assert report["total_rows"] == 6
    assert report["geocoded_rows"] == 6
    assert report["skipped_existing_rows"] == 0
    assert report["address_match_by_label"] == {"Exact Address - Building": 6}
    captured = capsys.readouterr()
    assert "Processed 6 OED rows" in captured.out


def test_cli_missing_input_returns_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main([str(tmp_path / "does_not_exist.csv"), "-o", str(tmp_path / "out.csv")])
    assert exit_code == 2
    captured = capsys.readouterr()
    assert "input file not found" in captured.err
