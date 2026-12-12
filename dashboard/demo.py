"""In-process API for the hosted demo: SQLite database seeded with a baseline and one scenario."""
import os
import tempfile

import streamlit as st

DEMO_SCENARIO = {
    "name": "supplier-2-shutdown-plus-demand-spike",
    "days": 60,
    "seed": 42,
    "start_date": "2026-01-01",
    "compare_to_baseline": True,
    "supplier_shutdowns": [{"supplier_id": 2, "start_date": "2026-01-10", "end_date": "2026-01-30"}],
    "demand_spikes": [{"multiplier": 2.0, "start_date": "2026-01-15", "end_date": "2026-01-25"}],
    "transfer_delays": [],
}


@st.cache_resource(show_spinner="Setting up the demo database (first load takes a moment)…")
def get_client():
    # A new database per process, so a restart never serves results from older code.
    db_path = os.path.join(tempfile.mkdtemp(prefix="supply_chain_demo_"), "demo.db")
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{db_path}")

    from fastapi.testclient import TestClient

    from app.db.init_db import init_db
    from app.main import app

    init_db()
    client = TestClient(app)
    if not client.get("/simulation/scenarios").json():
        client.post("/simulation/run", params={"days": 60, "seed": 42, "start_date": "2026-01-01"}).raise_for_status()
        client.post("/simulation/scenario", json=DEMO_SCENARIO).raise_for_status()
    return client


def preloaded_run_id() -> str:
    """Scenario run every visitor starts on, whatever others have run since."""
    scenarios = get_client().get("/simulation/scenarios").json()
    return min(scenarios, key=lambda item: item["id"])["scenario_run_id"]
