"""Runs a simulation against a real PostgreSQL server.

Skipped unless TEST_POSTGRES_URL is set. SQLite accepts date/text comparisons
that PostgreSQL rejects, so the in-memory tests cannot catch those errors.
"""
import os
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.services.query import get_events
from app.simulator.engine import DigitalTwinSimulator

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")


def test_simulation_and_date_filters_on_postgres():
    engine = create_engine(URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        DigitalTwinSimulator(db, seed=42).run(days=10, start_date=date(2026, 1, 1))
        day = date(2026, 1, 5)
        events = get_events(db, date_from=day, date_to=day)
        assert events
        assert {event.event_time.date() for event in events} == {day}
    engine.dispose()
