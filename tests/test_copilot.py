from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.copilot import agent, tools
from app.copilot.agent import Copilot
from app.copilot.intent import parse
from app.db.session import get_db
from app.main import app
from app.services.scenario import run_scenario
from app.simulator.disruptions import DisruptionConfig, SupplierShutdown
from app.simulator.engine import DigitalTwinSimulator


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("How is the network doing?", "summary"),
        ("Which SKUs are short the most?", "worst_skus"),
        ("Why did fill rate drop?", "drivers"),
        ("Which items are running low?", "low_stock"),
        ("How did the last scenario compare to baseline?", "scenario"),
        ("Which suppliers are late?", "suppliers"),
        ("hello", "unknown"),
        ("what can you do", "help"),
    ],
)
def test_intents(question, intent):
    assert parse(question).name == intent


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What if supplier 2 goes down for 2 weeks?", {"kind": "shutdown", "supplier_id": 2, "duration_days": 14}),
        ("what if demand doubles for 10 days", {"demand_multiplier": 2.0, "duration_days": 10}),
        ("what if demand goes up 30% for 5 days", {"demand_multiplier": 1.3, "duration_days": 5}),
        (
            "What if the central warehouse closes for a week?",
            {"kind": "warehouse_shutdown", "warehouse_id": 2, "duration_days": 7},
        ),
        (
            "supplier 3 at 40% capacity for 10 days, what happens",
            {"kind": "capacity", "supplier_id": 3, "capacity": 0.4},
        ),
        ("what if lead times rise 5 extra days", {"kind": "lead_time", "extra_days": 5}),
        (
            "what if supplier 1 fails and demand is 1.5x for 3 weeks",
            {"kind": "shutdown", "demand_multiplier": 1.5, "duration_days": 21},
        ),
    ],
)
def test_what_if_parsing(question, expected):
    intent = parse(question)
    assert intent.name == "what_if"
    assert expected.items() <= intent.params["spec"].items()


def test_build_whatif_caps_duration_and_extends_horizon():
    cfg, horizon = tools.build_whatif({"kind": "shutdown", "supplier_id": 2, "duration_days": 400})
    shutdown = cfg.supplier_shutdowns[0]
    assert (shutdown.end_date - shutdown.start_date).days + 1 == tools.MAX_DISRUPTION_DAYS
    assert horizon >= tools.DISRUPTION_START_DAY + tools.MAX_DISRUPTION_DAYS


def test_supplier_performance_separates_blocked_reorders_from_late_orders(db):
    shutdown = DisruptionConfig(supplier_shutdowns=[SupplierShutdown(2, date(2026, 1, 3), date(2026, 1, 12))])
    run = DigitalTwinSimulator(db, seed=7, disruptions=shutdown).run(days=15)
    rows = {r["supplier_id"]: r for r in tools.supplier_performance(db, run["run_id"])}
    assert rows[2]["reorders_blocked"] > 0
    assert all(0 <= r["late_rate"] <= 1 for r in rows.values())
    assert rows[1]["reorders_blocked"] == 0


def test_answers_are_grounded_in_the_run(db):
    run_scenario(
        db,
        name="s2",
        days=15,
        seed=7,
        start_date=date(2026, 1, 1),
        disruptions=DisruptionConfig(supplier_shutdowns=[SupplierShutdown(2, date(2026, 1, 3), date(2026, 1, 12))]),
    )
    copilot = Copilot(db)
    summary = tools.network_summary(db)
    answer = copilot.ask("How is the network doing?")
    assert f"{summary['fill_rate'] * 100:.1f}%" in answer.text
    assert "network_summary" in answer.tools_used

    drivers = copilot.ask("Why did fill rate drop?")
    assert "Supplier 2" in drivers.text
    assert drivers.table

    scenario = copilot.ask("How did the last scenario compare to baseline?")
    assert "'s2'" in scenario.text
    assert "-" in scenario.text.split("moved fill rate by")[1][:4]


def test_empty_database_gives_a_clear_answer(db):
    assert "No simulation data" in Copilot(db).ask("How is the network doing?").text


def test_what_if_text_compares_policies(db, monkeypatch):
    canned = iter(
        [
            {"fill_rate": 0.99, "stockout_units": 100, "total_cost": 20000.0, "avg_inventory_value": 150000.0},
            {"fill_rate": 0.90, "stockout_units": 900, "total_cost": 30000.0, "avg_inventory_value": 140000.0},
            {"fill_rate": 0.97, "stockout_units": 300, "total_cost": 26000.0, "avg_inventory_value": 190000.0},
            {"fill_rate": 0.95, "stockout_units": 500, "total_cost": 35000.0, "avg_inventory_value": 150000.0},
            {"fill_rate": 0.98, "stockout_units": 200, "total_cost": 33000.0, "avg_inventory_value": 170000.0},
        ]
    )
    monkeypatch.setattr(tools, "_run_scratch", lambda *a, **k: next(canned))
    tools._whatif_cached.cache_clear()
    answer = Copilot(db).ask("What if supplier 4 goes down for 10 days?")
    assert answer.intent == "what_if"
    assert "99.0% to 90.0%" in answer.text
    assert "Safety stock x2 + backup at 98.0%" in answer.text
    assert "Lowest cost: Safety stock x3" in answer.text
    assert len(answer.table) == 5
    tools._whatif_cached.cache_clear()


def test_llm_failure_falls_back_to_rule_text(db, monkeypatch):
    run_scenario(db, name="x", days=10, seed=7, start_date=date(2026, 1, 1), disruptions=DisruptionConfig())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(agent.httpx.ConnectError("down")))
    answer = Copilot(db).ask("How is the network doing?")
    assert answer.mode == "rules"
    assert "filled" in answer.text


def test_llm_text_is_used_when_available(db, monkeypatch):
    run_scenario(db, name="x", days=10, seed=7, start_date=date(2026, 1, 1), disruptions=DisruptionConfig())

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"content": [{"type": "text", "text": "Rewritten."}]}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **k: Resp())
    answer = Copilot(db).ask("How is the network doing?")
    assert (answer.mode, answer.text) == ("llm", "Rewritten.")


def test_api_endpoint(db):
    DigitalTwinSimulator(db, seed=42).run(days=5)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        r = client.post("/copilot/ask", json={"question": "Which SKUs are short the most?"})
        assert r.status_code == 200
        body = r.json()
        assert body["intent"] == "worst_skus"
        assert body["mode"] == "rules"
        assert client.post("/copilot/ask", json={"question": "x"}).status_code == 422
    finally:
        app.dependency_overrides.clear()
