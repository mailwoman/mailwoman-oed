"""Command-line interface for `mailwoman-oed`."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from mailwoman_oed import __version__
from mailwoman_oed.client import DEFAULT_MAILWOMAN_URL, MailwomanClient, MailwomanHTTPError
from mailwoman_oed.processor import geocode_oed_csv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mailwoman-oed",
        description=(
            "Batch-geocode an Oasis LMF Open Exposure Data (OED) location.csv file "
            "using a local or self-hosted Mailwoman server."
        ),
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Path to the input OED location.csv file.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="Path to write the geocoded OED location.csv file.",
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("MAILWOMAN_URL", DEFAULT_MAILWOMAN_URL),
        help=(
            f"Base URL of the Mailwoman HTTP server "
            f"(default: MAILWOMAN_URL or {DEFAULT_MAILWOMAN_URL})."
        ),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("MAILWOMAN_API_KEY"),
        help="Optional API key sent as X-API-Key (default: MAILWOMAN_API_KEY).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="Maximum number of concurrent POST /geocode requests (default: 8).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-request HTTP timeout in seconds (default: 30).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-geocode rows that already have valid Latitude and Longitude values.",
    )
    parser.add_argument(
        "--profile",
        choices=("functional", "legal"),
        default="functional",
        help="Mailwoman geocoding profile (default: functional).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path to write a JSON match-tier distribution summary report.",
    )
    parser.add_argument(
        "--check-health",
        action="store_true",
        help="Verify GET /health before starting batch geocoding.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.input.is_file():
        print(f"error: input file not found: {args.input}", file=sys.stderr)
        return 2

    if args.concurrency < 1:
        print("error: --concurrency must be >= 1", file=sys.stderr)
        return 2

    client = MailwomanClient(
        base_url=args.url,
        api_key=args.api_key,
        timeout=args.timeout,
        profile=args.profile,
    )

    if args.check_health:
        try:
            health = client.health()
            if health.get("status") != "ok":
                print(f"error: unexpected /health status: {health}", file=sys.stderr)
                return 1
        except MailwomanHTTPError as exc:
            print(f"error: Mailwoman health check failed: {exc}", file=sys.stderr)
            return 1

    try:
        report = geocode_oed_csv(
            args.input,
            args.output,
            client,
            concurrency=args.concurrency,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.report is not None:
        report.write_json(args.report)

    print(
        f"Processed {report.total_rows} OED rows in {report.elapsed_seconds:.2f}s: "
        f"{report.geocoded_rows} geocoded, {report.skipped_existing_rows} skipped, "
        f"{report.ungeocoded_rows} ungeocoded ({report.error_rows} errors)."
    )
    if report.address_match_by_label:
        dist = ", ".join(
            f"{label}={count}" for label, count in report.address_match_by_label.items()
        )
        print(f"OED AddressMatch distribution: {dist}")

    return 0
