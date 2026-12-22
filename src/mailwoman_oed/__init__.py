"""Offline Open Exposure Data (OED) batch geocoder for Oasis LMF powered by Mailwoman."""

from mailwoman_oed.client import MailwomanClient, MailwomanHTTPError
from mailwoman_oed.oed import (
    ADDRESS_MATCH_LABELS,
    OED_GEOCODE_COLUMNS,
    AddressMatchCode,
    build_address_query,
    map_geocode_to_oed,
)
from mailwoman_oed.processor import BatchReport, geocode_oed_csv

__all__ = [
    "ADDRESS_MATCH_LABELS",
    "AddressMatchCode",
    "BatchReport",
    "MailwomanClient",
    "MailwomanHTTPError",
    "OED_GEOCODE_COLUMNS",
    "build_address_query",
    "geocode_oed_csv",
    "map_geocode_to_oed",
]
__version__ = "0.1.0"
