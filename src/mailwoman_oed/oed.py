"""Official Oasis LMF Open Exposure Data (OED) geocoding schema and tier mapping.

Field names and `AddressMatch` codes follow OasisLMF/ODS_OpenExposureData
(`OpenExposureData/OEDInputFields.csv` and `OpenExposureData/OtherValues.csv`, OED v4.0.0).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class AddressMatchCode(IntEnum):
    """Official OED `AddressMatch` codes (`OpenExposureData/OtherValues.csv`)."""

    UNGEOCODED = 0
    USER_COORDINATE = 1
    EXACT_ADDRESS_BUILDING = 2
    PARCEL = 3
    INTERPOLATED_STREET = 4
    HIGH_RESOLUTION_POSTCODE = 5
    BLOCK_GROUP_STREETNAME = 6
    POSTAL_CODE = 7
    CITY_CENTROID = 8
    AREA = 9
    CRESTA_LOW_RES = 10
    COUNTRY = 20


ADDRESS_MATCH_LABELS: dict[int, str] = {
    AddressMatchCode.UNGEOCODED: "Ungeocoded",
    AddressMatchCode.USER_COORDINATE: "User Coordinate",
    AddressMatchCode.EXACT_ADDRESS_BUILDING: "Exact Address - Building",
    AddressMatchCode.PARCEL: "Parcel",
    AddressMatchCode.INTERPOLATED_STREET: "Interpolated Street",
    AddressMatchCode.HIGH_RESOLUTION_POSTCODE: "High Resolution Postcode",
    AddressMatchCode.BLOCK_GROUP_STREETNAME: "Block Group / Streetname",
    AddressMatchCode.POSTAL_CODE: "Postal Code",
    AddressMatchCode.CITY_CENTROID: "City Centroid",
    AddressMatchCode.AREA: "Area",
    AddressMatchCode.CRESTA_LOW_RES: "CRESTA (low res)",
    AddressMatchCode.COUNTRY: "Country",
}

OED_GEOCODE_COLUMNS: tuple[str, ...] = (
    "Latitude",
    "Longitude",
    "AddressMatch",
    "GeocodeQuality",
    "Geocoder",
)

# Official OED `Geocoder` column is `varchar(20)` in OEDInputFields.csv.
MAX_GEOCODER_LENGTH = 20

_HIGH_RES_POSTCODE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # UK full unit postcode (e.g. EC3A 5NR, SW1A 2AA)
    re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$"),
    # Netherlands 6-character postcode (e.g. 1012 JS)
    re.compile(r"^\d{4}\s*[A-Z]{2}$"),
    # Canada 6-character postcode (e.g. K1A 0B1)
    re.compile(r"^[A-Z]\d[A-Z]\s*\d[A-Z]\d$"),
    # US ZIP+4 (e.g. 20500-0005)
    re.compile(r"^\d{5}-\d{4}$"),
    # Ireland Eircode (e.g. D02 X285)
    re.compile(r"^[A-Z]\d{2}\s*[A-Z\d]{4}$"),
    # Singapore 6-digit building-level postal code
    re.compile(r"^\d{6}$"),
)

_COUNTRY_ADMIN_TYPES = frozenset({"country", "dependency"})
_AREA_ADMIN_TYPES = frozenset(
    {"region", "macroregion", "county", "macrocounty", "state", "province", "district"}
)


@dataclass(frozen=True)
class OEDGeocodeValues:
    """Mapped OED geocoding field values for one `location.csv` row."""

    latitude: float | None
    longitude: float | None
    address_match: AddressMatchCode
    geocode_quality: float
    geocoder: str


def _lookup_field(row: Mapping[str, str | None], name: str) -> str:
    """Case-insensitive lookup returning a stripped string."""
    if name in row and row[name] is not None:
        return str(row[name]).strip()
    lowered = name.lower()
    for key, value in row.items():
        if key.lower() == lowered and value is not None:
            return str(value).strip()
    return ""


def has_valid_coordinates(row: Mapping[str, str | None]) -> bool:
    """Return True when the OED row already carries valid WGS-84 Latitude and Longitude."""
    raw_lat = _lookup_field(row, "Latitude")
    raw_lon = _lookup_field(row, "Longitude")
    if not raw_lat or not raw_lon:
        return False
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except ValueError:
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def build_address_query(row: Mapping[str, str | None]) -> str:
    """Construct a clean postal address query from OED `location.csv` columns."""
    street = _lookup_field(row, "StreetAddress")
    city = _lookup_field(row, "City")
    area_name = _lookup_field(row, "AreaName")
    area_code = _lookup_field(row, "AreaCode")
    postal_code = _lookup_field(row, "PostalCode")
    country_code = _lookup_field(row, "CountryCode").upper()

    area = area_name or area_code
    parts = [part for part in (street, city, area, postal_code, country_code) if part]
    return ", ".join(parts)


def _is_high_resolution_postcode(
    postcode: str | None,
    uncertainty_m: float | None,
) -> bool:
    if uncertainty_m is not None and uncertainty_m <= 250.0:
        return True
    if not postcode:
        return False
    normalized = postcode.strip().upper()
    return any(pattern.match(normalized) for pattern in _HIGH_RES_POSTCODE_PATTERNS)


def _classify_admin_tier(result: Mapping[str, Any]) -> tuple[AddressMatchCode, float]:
    hierarchy = result.get("hierarchy")
    finest_tag: str | None = None
    if isinstance(hierarchy, list) and hierarchy:
        first = hierarchy[0]
        if isinstance(first, Mapping):
            raw_tag = first.get("tag")
            if isinstance(raw_tag, str) and raw_tag.strip():
                finest_tag = raw_tag.strip().lower()

    if finest_tag is None:
        candidates = result.get("candidates")
        if isinstance(candidates, list) and candidates:
            first_cand = candidates[0]
            if isinstance(first_cand, Mapping):
                raw_type = first_cand.get("placetype") or first_cand.get("tag")
                if isinstance(raw_type, str) and raw_type.strip():
                    finest_tag = raw_type.strip().lower()

    if finest_tag in _COUNTRY_ADMIN_TYPES:
        return AddressMatchCode.COUNTRY, 0.15
    if finest_tag in _AREA_ADMIN_TYPES:
        return AddressMatchCode.AREA, 0.30
    return AddressMatchCode.CITY_CENTROID, 0.45


def format_geocoder_label(result: Mapping[str, Any] | None = None) -> str:
    """Format an OED-compliant `Geocoder` string (`varchar(20)`)."""
    if isinstance(result, Mapping):
        engine = result.get("engine")
        if isinstance(engine, Mapping):
            version = engine.get("version")
            if isinstance(version, str) and version.strip():
                candidate = f"Mailwoman {version.strip()}"
                if len(candidate) <= MAX_GEOCODER_LENGTH:
                    return candidate
                return candidate[:MAX_GEOCODER_LENGTH]
    return "Mailwoman"


def map_geocode_to_oed(result: Mapping[str, Any]) -> OEDGeocodeValues:
    """Map a Mailwoman `POST /geocode` response to official OED geocoding columns."""
    lat = result.get("lat")
    lon = result.get("lon")
    epistemic_status = str(result.get("epistemic_status") or "").strip().lower()
    tier = str(result.get("resolution_tier") or "").strip().lower()
    placement = str(result.get("placement") or "").strip().lower()
    uncertainty_raw = result.get("uncertainty_m")
    uncertainty_m = float(uncertainty_raw) if isinstance(uncertainty_raw, (int, float)) else None
    geocoder = format_geocoder_label(result)

    has_coords = (
        isinstance(lat, (int, float))
        and isinstance(lon, (int, float))
        and math.isfinite(lat)
        and math.isfinite(lon)
    )
    if not has_coords or epistemic_status == "unresolved":
        return OEDGeocodeValues(
            latitude=None,
            longitude=None,
            address_match=AddressMatchCode.UNGEOCODED,
            geocode_quality=0.0,
            geocoder=geocoder,
        )

    lat_f = float(lat)
    lon_f = float(lon)

    if tier == "address_point":
        code = (
            AddressMatchCode.PARCEL
            if placement == "parcel"
            else AddressMatchCode.EXACT_ADDRESS_BUILDING
        )
        if epistemic_status == "designated":
            quality = 1.0
        elif epistemic_status == "observed":
            quality = 0.95
        else:
            quality = 0.90
    elif tier == "venue":
        code = AddressMatchCode.EXACT_ADDRESS_BUILDING
        quality = 0.90
    elif tier == "interpolated":
        code = AddressMatchCode.INTERPOLATED_STREET
        quality = 0.85
    elif tier in ("intersection", "street"):
        code = AddressMatchCode.BLOCK_GROUP_STREETNAME
        quality = 0.70
    elif tier == "postcode":
        postcode = result.get("postcode")
        if _is_high_resolution_postcode(
            str(postcode) if postcode is not None else None,
            uncertainty_m,
        ):
            code = AddressMatchCode.HIGH_RESOLUTION_POSTCODE
            quality = 0.65
        else:
            code = AddressMatchCode.POSTAL_CODE
            quality = 0.55
    elif tier == "admin":
        code, quality = _classify_admin_tier(result)
    elif tier == "coordinate":
        code = AddressMatchCode.USER_COORDINATE
        quality = 1.0
    elif tier in ("plus_code", "digipin", "spatial_id", "h3", "geohash"):
        if uncertainty_m is not None and uncertainty_m <= 25.0:
            code, quality = AddressMatchCode.EXACT_ADDRESS_BUILDING, 0.95
        elif uncertainty_m is not None and uncertainty_m <= 250.0:
            code, quality = AddressMatchCode.INTERPOLATED_STREET, 0.80
        else:
            code, quality = AddressMatchCode.BLOCK_GROUP_STREETNAME, 0.65
    else:
        code, quality = AddressMatchCode.CITY_CENTROID, 0.40

    return OEDGeocodeValues(
        latitude=lat_f,
        longitude=lon_f,
        address_match=code,
        geocode_quality=round(max(0.0, min(1.0, quality)), 4),
        geocoder=geocoder,
    )
