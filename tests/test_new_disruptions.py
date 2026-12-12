from datetime import date

from sqlalchemy import select

from app.db.models import SupplyChainEvent
from app.simulator.disruptions import DisruptionConfig, LeadTimeIncrease, WarehouseShutdown
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.events import INVENTORY_TRANSFER, PURCHASE_ORDER_CREATED, SHIPMENT_RECEIVED

START, END = date(2026, 1, 3), date(2026, 1, 12)


def _events(db, disruptions, event_type, days=20):
    run = DigitalTwinSimulator(db, seed=7, disruptions=disruptions).run(days=days)
    return db.scalars(
        select(SupplyChainEvent)
        .where(SupplyChainEvent.run_id == run["run_id"], SupplyChainEvent.event_type == event_type)
    ).all()


def _in_window(event):
    return START <= event.event_time.date() <= END


def test_closed_warehouse_does_not_receive_order_or_donate(db):
    config = DisruptionConfig(warehouse_shutdowns=[WarehouseShutdown(1, START, END)])
    for event_type in (SHIPMENT_RECEIVED, PURCHASE_ORDER_CREATED):
        assert not [e for e in _events(db, config, event_type) if e.warehouse_id == 1 and _in_window(e)]
    transfers = [e for e in _events(db, config, INVENTORY_TRANSFER) if _in_window(e)]
    assert not [e for e in transfers if e.reference == "FROM-WH1"]


def test_receipts_held_during_shutdown_arrive_after_reopening(db):
    config = DisruptionConfig(warehouse_shutdowns=[WarehouseShutdown(1, START, END)])
    received = _events(db, config, SHIPMENT_RECEIVED)
    assert [e for e in received if e.warehouse_id == 1 and e.event_time.date() > END]


def test_all_warehouses_closed_does_not_fail(db):
    config = DisruptionConfig(warehouse_shutdowns=[WarehouseShutdown(i, START, END) for i in (1, 2, 3)])
    assert not [e for e in _events(db, config, INVENTORY_TRANSFER) if _in_window(e)]


def test_lead_time_increase_applies_only_to_selected_supplier(db):
    config = DisruptionConfig(lead_time_increases=[LeadTimeIncrease(5, START, END, [2])])
    orders = [e for e in _events(db, config, PURCHASE_ORDER_CREATED) if _in_window(e)]
    waits = {}
    for order in orders:
        expected = date.fromisoformat(order.details.split('"expected_arrival_date": "')[1][:10])
        waits.setdefault(order.supplier_id, []).append((expected - order.event_time.date()).days)
    assert min(waits[2]) >= 9  # supplier 2 base lead time is 4 days
    assert min(waits[1]) == 3


def test_api_accepts_new_disruption_types():
    from app.api.schemas import ScenarioRequest

    body = ScenarioRequest(
        name="x",
        lead_time_increases=[{"extra_days": 2, "start_date": START, "end_date": END}],
        warehouse_shutdowns=[{"warehouse_id": 1, "start_date": START, "end_date": END}],
    )
    assert body.lead_time_increases[0].extra_days == 2
    assert body.warehouse_shutdowns[0].warehouse_id == 1
