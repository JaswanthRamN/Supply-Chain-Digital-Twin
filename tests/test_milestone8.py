import json
from datetime import date

from sqlalchemy import select

from app.db.models import SupplyChainEvent
from app.services.scenario import run_scenario
from app.simulator.disruptions import (
    CapacityReduction,
    DisruptionConfig,
    InventoryLoss,
    SupplierShutdown,
    TransferDelay,
)
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.events import (
    INVENTORY_LOSS,
    PURCHASE_ORDER_CREATED,
    SHIPMENT_RECEIVED,
    SUPPLIER_DELAY,
)

START, END = date(2026, 1, 3), date(2026, 1, 12)


def _events(db, disruptions, event_type, days=20):
    run = DigitalTwinSimulator(db, seed=7, disruptions=disruptions).run(days=days)
    return db.scalars(
        select(SupplyChainEvent)
        .where(SupplyChainEvent.run_id == run["run_id"], SupplyChainEvent.event_type == event_type)
    ).all()


def test_capacity_reduction_short_ships_the_order(db):
    config = DisruptionConfig(capacity_reductions=[CapacityReduction(2, 0.5, START, END)])
    orders = {
        e.reference: e for e in _events(db, config, PURCHASE_ORDER_CREATED)
        if e.supplier_id == 2 and START <= e.event_time.date() <= END
    }
    assert orders
    received = db.scalars(
        select(SupplyChainEvent).where(
            SupplyChainEvent.event_type == SHIPMENT_RECEIVED, SupplyChainEvent.reference.in_(orders)
        )
    ).all()
    assert received
    assert all(e.quantity == round(orders[e.reference].quantity * 0.5) for e in received)


def test_inventory_loss_hits_only_its_target_once(db):
    config = DisruptionConfig(inventory_losses=[InventoryLoss(1, 1.0, START, sku_ids=[4])])
    events = _events(db, config, INVENTORY_LOSS)
    assert [(e.warehouse_id, e.sku_id, e.event_time.date()) for e in events] == [(1, 4, START)]
    assert events[0].quantity > 0 and events[0].cost > 0


def test_shutdown_can_target_one_warehouse(db):
    config = DisruptionConfig(supplier_shutdowns=[SupplierShutdown(2, START, END, warehouse_ids=[1])])
    blocked = [
        e for e in _events(db, config, SUPPLIER_DELAY)
        if "supplier_shutdown" in (e.details or "")
    ]
    assert blocked and {e.warehouse_id for e in blocked} == {1}


def test_transfer_delay_can_target_warehouse_and_sku():
    config = DisruptionConfig(transfer_delays=[TransferDelay(2, START, END, sku_ids=[5], warehouse_ids=[1])])
    assert config.transfer_extra_days(START, 1, 5) == 2
    assert config.transfer_extra_days(START, 2, 5) == 0
    assert config.transfer_extra_days(START, 1, 6) == 0


def test_scenario_records_new_types_and_recovery_waits_for_the_last_one(db):
    config = DisruptionConfig(
        capacity_reductions=[CapacityReduction(2, 0.5, START, END)],
        inventory_losses=[InventoryLoss(1, 0.5, date(2026, 1, 15))],
    )
    assert config.end_date() == date(2026, 1, 15)
    run = run_scenario(db, name="x", days=20, seed=7, start_date=date(2026, 1, 1), disruptions=config)
    saved = json.loads(run.disruption_config)
    assert saved["capacity_reductions"][0]["capacity"] == 0.5
    assert saved["inventory_losses"][0]["loss_date"] == "2026-01-15"


def test_api_runs_the_new_types(db):
    from app.api.routes import DISRUPTION_TYPES
    from app.api.schemas import ScenarioRequest

    assert set(DISRUPTION_TYPES) == set(DisruptionConfig.__dataclass_fields__)
    assert set(DISRUPTION_TYPES) <= set(ScenarioRequest.model_fields)
