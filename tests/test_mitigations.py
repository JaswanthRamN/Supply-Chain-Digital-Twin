from datetime import date

from sqlalchemy import select

from app.db.models import SupplyChainEvent
from app.services.scenario import _recovery_days
from app.simulator.disruptions import DisruptionConfig, SupplierShutdown
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.events import DEMAND_CREATED, PURCHASE_ORDER_CREATED
from app.simulator.mitigations import BackupSupplier, MitigationConfig

SHUTDOWN = DisruptionConfig(supplier_shutdowns=[SupplierShutdown(2, date(2026, 1, 3), date(2026, 1, 12))])


def _events(db, run_id, event_type):
    return db.scalars(
        select(SupplyChainEvent)
        .where(SupplyChainEvent.run_id == run_id, SupplyChainEvent.event_type == event_type)
        .order_by(SupplyChainEvent.id)
    ).all()


def test_demand_is_identical_between_baseline_and_disruption(db):
    base = DigitalTwinSimulator(db, seed=7).run(days=15)
    hit = DigitalTwinSimulator(db, seed=7, disruptions=SHUTDOWN).run(days=15)
    demand = [[e.quantity for e in _events(db, r["run_id"], DEMAND_CREATED)] for r in (base, hit)]
    assert demand[0] == demand[1]


def test_backup_supplier_orders_during_shutdown(db):
    mitigation = MitigationConfig(backup_suppliers=(BackupSupplier(primary_supplier_id=2),))
    run = DigitalTwinSimulator(db, seed=7, disruptions=SHUTDOWN, mitigations=mitigation).run(days=15)
    orders = [
        e for e in _events(db, run["run_id"], PURCHASE_ORDER_CREATED)
        if e.supplier_id == 2 and date(2026, 1, 3) <= e.event_time.date() <= date(2026, 1, 12)
    ]
    assert orders
    assert all(e.cost > 35 for e in orders)


def test_safety_stock_applies_only_to_selected_suppliers():
    config = MitigationConfig(safety_stock_multiplier=2.0, safety_stock_supplier_ids=(2,))
    assert config.reorder_point(40, 2) == 80
    assert config.reorder_point(40, 1) == 40


def test_one_day_bounce_does_not_count_as_recovery():
    fills = [0.5, 0.5, 1.0, 0.5, 1.0, 1.0, 1.0]
    baseline = [{"kpi_date": f"2026-01-{i:02d}", "fill_rate": 0.99} for i in range(1, 8)]
    scenario = [{"kpi_date": f"2026-01-{i:02d}", "fill_rate": f} for i, f in enumerate(fills, 1)]
    config = DisruptionConfig(supplier_shutdowns=[SupplierShutdown(1, date(2026, 1, 1), date(2026, 1, 2))])
    assert _recovery_days(baseline, scenario, config) == 3
