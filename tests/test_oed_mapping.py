"""Unit tests for OED schema constants, address assembly, and AddressMatch mapping."""

from __future__ import annotations

import pytest

from mailwoman_oed.oed import (
    ADDRESS_MATCH_LABELS,
    AddressMatchCode,
    build_address_query,
    format_geocoder_label,
    has_valid_coordinates,
    map_geocode_to_oed,
)


def test_build_address_query_prefers_area_name_and_skips_blanks() -> None:
    row = {
        "StreetAddress": "1600 Pennsylvania Ave NW",
        "City": "Washington",
        "AreaCode": "DC",
        "AreaName": "District of Columbia",
        "PostalCode": "20500",
        "CountryCode": "us",
    }
    assert (
        build_address_query(row)
        == "1600 Pennsylvania Ave NW, Washington, District of Columbia, 20500, US"
    )

    fallback_row = {
        "streetaddress": "10 Downing Street",
        "city": "London",
        "areacode": "LDN",
        "areaname": "",
        "postalcode": "SW1A 2AA",
        "countrycode": "gb",
    }
    assert build_address_query(fallback_row) == "10 Downing Street, London, LDN, SW1A 2AA, GB"


def test_has_valid_coordinates() -> None:
    assert has_valid_coordinates({"Latitude": "51.5034", "Longitude": "-0.1278"}) is True
    assert has_valid_coordinates({"Latitude": "", "Longitude": "-0.1278"}) is False
    assert has_valid_coordinates({"Latitude": "95.0", "Longitude": "0.0"}) is False
    assert has_valid_coordinates({"Latitude": "NaN", "Longitude": "0.0"}) is False
    assert has_valid_coordinates({"Latitude": "abc", "Longitude": "1.0"}) is False


@pytest.mark.parametrize(
    ("payload", "expected_code", "expected_quality"),
    [
        (
            {
                "lat": 38.8977,
                "lon": -77.0365,
                "resolution_tier": "address_point",
                "epistemic_status": "designated",
                "placement": "rooftop",
            },
            AddressMatchCode.EXACT_ADDRESS_BUILDING,
            1.0,
        ),
        (
            {
                "lat": 38.8977,
                "lon": -77.0365,
                "resolution_tier": "address_point",
                "epistemic_status": "observed",
                "placement": "parcel",
            },
            AddressMatchCode.PARCEL,
            0.95,
        ),
        (
            {
                "lat": 52.517,
                "lon": 13.388,
                "resolution_tier": "interpolated",
                "epistemic_status": "derived",
            },
            AddressMatchCode.INTERPOLATED_STREET,
            0.85,
        ),
        (
            {
                "lat": 48.8566,
                "lon": 2.3522,
                "resolution_tier": "street",
                "epistemic_status": "derived",
            },
            AddressMatchCode.BLOCK_GROUP_STREETNAME,
            0.70,
        ),
        (
            {
                "lat": 51.5034,
                "lon": -0.1278,
                "resolution_tier": "postcode",
                "epistemic_status": "designated",
                "postcode": "SW1A 2AA",
            },
            AddressMatchCode.HIGH_RESOLUTION_POSTCODE,
            0.65,
        ),
        (
            {
                "lat": 38.895,
                "lon": -77.036,
                "resolution_tier": "postcode",
                "epistemic_status": "designated",
                "postcode": "20500",
                "uncertainty_m": 2500.0,
            },
            AddressMatchCode.POSTAL_CODE,
            0.55,
        ),
        (
            {
                "lat": 48.8566,
                "lon": 2.3522,
                "resolution_tier": "admin",
                "epistemic_status": "designated",
                "hierarchy": [{"tag": "locality", "name": "Paris"}],
            },
            AddressMatchCode.CITY_CENTROID,
            0.45,
        ),
        (
            {
                "lat": 36.7783,
                "lon": -119.4179,
                "resolution_tier": "admin",
                "epistemic_status": "designated",
                "hierarchy": [{"tag": "region", "name": "California"}],
            },
            AddressMatchCode.AREA,
            0.30,
        ),
        (
            {
                "lat": 46.2276,
                "lon": 2.2137,
                "resolution_tier": "admin",
                "epistemic_status": "designated",
                "hierarchy": [{"tag": "country", "name": "France"}],
            },
            AddressMatchCode.COUNTRY,
            0.15,
        ),
        (
            {
                "lat": 25.7617,
                "lon": -80.1918,
                "resolution_tier": "coordinate",
                "epistemic_status": "observed",
            },
            AddressMatchCode.USER_COORDINATE,
            1.0,
        ),
        (
            {
                "lat": None,
                "lon": None,
                "resolution_tier": "admin",
                "epistemic_status": "unresolved",
            },
            AddressMatchCode.UNGEOCODED,
            0.0,
        ),
    ],
)
def test_map_geocode_to_oed_tiers(
    payload: dict,
    expected_code: AddressMatchCode,
    expected_quality: float,
) -> None:
    mapped = map_geocode_to_oed(payload)
    assert mapped.address_match is expected_code
    assert mapped.geocode_quality == pytest.approx(expected_quality)
    assert int(mapped.address_match) in ADDRESS_MATCH_LABELS


def test_format_geocoder_label_respects_varchar20_limit() -> None:
    assert format_geocoder_label({}) == "Mailwoman"
    assert format_geocoder_label({"engine": {"version": "11.5.0"}}) == "Mailwoman 11.5.0"
    long_label = format_geocoder_label(
        {"engine": {"version": "11.5.0-rc.20261222+abcdef"}}
    )
    assert len(long_label) <= 20
