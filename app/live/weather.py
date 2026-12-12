"""Turn active National Weather Service alerts into disruption inputs.

Site coordinates are illustrative: the network is simulated, only the alerts are real.
The mapping from an alert to days of disruption is a modelling assumption.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

API_URL = "https://api.weather.gov/alerts/active"
HEADERS = {
    "User-Agent": "supply-chain-digital-twin (github.com/JaswanthRamN/supply-chain-digital-twin)",
    "Accept": "application/geo+json",
}
SEVERITIES = {"Severe", "Extreme"}
MAX_DISRUPTION_DAYS = 7


@dataclass(frozen=True)
class Site:
    kind: str  # "supplier" or "warehouse"
    id: int
    city: str
    latitude: float
    longitude: float


SITES = (
    Site("warehouse", 1, "Allentown, PA", 40.6023, -75.4714),
    Site("warehouse", 2, "Joliet, IL", 41.5250, -88.0817),
    Site("warehouse", 3, "Reno, NV", 39.5296, -119.8138),
    Site("supplier", 1, "Detroit, MI", 42.3314, -83.0458),
    Site("supplier", 2, "Houston, TX", 29.7604, -95.3698),
    Site("supplier", 3, "Charlotte, NC", 35.2271, -80.8431),
    Site("supplier", 4, "Seattle, WA", 47.6062, -122.3321),
    Site("supplier", 5, "Phoenix, AZ", 33.4484, -112.0740),
)


@dataclass(frozen=True)
class Alert:
    site: Site
    event: str
    severity: str
    days: int


def disruption_days(properties: dict, now: datetime) -> int:
    """Whole days until the alert ends (or expires), between 1 and MAX_DISRUPTION_DAYS."""
    stamp = properties.get("ends") or properties.get("expires")
    if not stamp:
        return 1
    hours = (datetime.fromisoformat(stamp) - now).total_seconds() / 3600
    return min(MAX_DISRUPTION_DAYS, max(1, math.ceil(hours / 24)))


def fetch_alerts(client: httpx.Client | None = None, now: datetime | None = None) -> tuple[list[Alert], list[str]]:
    """Longest severe alert per site, plus the cities that could not be checked."""
    now = now or datetime.now(timezone.utc)
    own_client = client is None
    client = client or httpx.Client(timeout=10, headers=HEADERS)
    alerts: list[Alert] = []
    failed: list[str] = []
    try:
        for site in SITES:
            try:
                response = client.get(API_URL, params={"point": f"{site.latitude},{site.longitude}"})
                response.raise_for_status()
                found = [
                    Alert(site, p["event"], p["severity"], disruption_days(p, now))
                    for p in (feature["properties"] for feature in response.json()["features"])
                    if p.get("status") == "Actual" and p.get("severity") in SEVERITIES
                ]
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                failed.append(site.city)
                continue
            if found:
                alerts.append(max(found, key=lambda alert: alert.days))
    finally:
        if own_client:
            client.close()
    return alerts, failed
