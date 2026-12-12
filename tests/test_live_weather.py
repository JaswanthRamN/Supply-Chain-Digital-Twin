from datetime import datetime, timedelta, timezone

import httpx

from app.live import weather
from app.live.assess import build_disruptions, compare_responses

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)


def _feature(severity="Severe", hours=50, status="Actual"):
    ends = (NOW + timedelta(hours=hours)).isoformat()
    return {"properties": {"event": "Flood Warning", "severity": severity, "status": status, "ends": ends}}


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_only_actual_severe_alerts_count():
    def handler(request):
        houston = request.url.params["point"].startswith("29.76")
        features = [_feature(), _feature("Extreme", 500, "Test"), _feature("Minor", 500)] if houston else []
        return httpx.Response(200, json={"features": features})

    alerts, failed = weather.fetch_alerts(_client(handler), NOW)
    assert [(a.site.city, a.days) for a in alerts] == [("Houston, TX", 3)]
    assert failed == []


def test_unreachable_sites_are_reported_not_treated_as_clear():
    alerts, failed = weather.fetch_alerts(_client(lambda request: httpx.Response(503)), NOW)
    assert alerts == []
    assert len(failed) == len(weather.SITES)


def test_duration_is_capped_and_never_below_one_day():
    assert weather.disruption_days(_feature(hours=900)["properties"], NOW) == 7
    assert weather.disruption_days(_feature(hours=1)["properties"], NOW) == 1
    assert weather.disruption_days({}, NOW) == 1


def test_alerts_map_to_shutdowns_and_transfer_delays():
    supplier = next(s for s in weather.SITES if s.kind == "supplier" and s.id == 2)
    warehouse = next(s for s in weather.SITES if s.kind == "warehouse")
    config = build_disruptions([weather.Alert(supplier, "x", "Severe", 3), weather.Alert(warehouse, "x", "Severe", 2)])
    assert [s.supplier_id for s in config.supplier_shutdowns] == [2]
    assert (config.supplier_shutdowns[0].end_date - config.supplier_shutdowns[0].start_date).days == 2
    assert config.transfer_delays[0].extra_days == 1


def test_comparison_lists_each_response():
    supplier = next(s for s in weather.SITES if s.kind == "supplier" and s.id == 2)
    rows = compare_responses([weather.Alert(supplier, "x", "Extreme", 7)])
    assert [r["response"] for r in rows] == ["Normal operations", "No action", "Safety stock x3", "Backup supplier"]
    assert rows[1]["stockout_units"] > rows[0]["stockout_units"]
