"""Grounded tools the copilot calls. Every number in an answer comes from one of these."""
from __future__ import annotations

import json
from datetime import date, timedelta
from functools import lru_cache

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import SKU, DailyNetworkKPI, ScenarioRun, Supplier, SupplyChainEvent, Warehouse
from app.services import query as svc
from app.simulator.disruptions import (
    CapacityReduction,
    DemandSpike,
    DisruptionConfig,
    LeadTimeIncrease,
    SupplierShutdown,
    WarehouseShutdown,
)
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.events import SUPPLIER_DELAY
from app.simulator.mitigations import BackupSupplier, MitigationConfig

WHATIF_START = date(2026, 1, 1)
WHATIF_SEED = 42
DISRUPTION_START_DAY = 7  # a week of normal operations first
MAX_DISRUPTION_DAYS = 28


def network_summary(db: Session, run_id: str | None = None) -> dict:
    """Run-level KPIs: fill rate, stockouts, cost, and the worst day."""
    rows = svc.get_network_kpis(db, run_id=run_id)
    if not rows:
        return {"error": "No simulation data yet."}
    demand = sum(r.demand_units for r in rows)
    fulfilled = sum(r.fulfilled_units for r in rows)
    worst = min(rows, key=lambda r: r.fill_rate)
    return {
        "days": len(rows),
        "start": str(rows[0].kpi_date),
        "end": str(rows[-1].kpi_date),
        "fill_rate": fulfilled / demand if demand else 1.0,
        "stockout_units": sum(r.stockout_units for r in rows),
        "total_cost": float(sum(r.total_cost for r in rows)),
        "worst_day": str(worst.kpi_date),
        "worst_day_fill_rate": worst.fill_rate,
    }


def worst_skus(db: Session, run_id: str | None = None, limit: int = 5) -> list[dict]:
    """SKUs with the most stockout units, with their supplier."""
    supplier_of = dict(db.execute(select(SKU.id, SKU.supplier_id)).all())
    rows = sorted(svc.get_sku_kpis(db, run_id=run_id), key=lambda r: r["total_stockout_units"], reverse=True)
    return [
        {
            "sku": r["sku_code"],
            "description": r["description"],
            "supplier_id": supplier_of.get(r["sku_id"]),
            "stockout_units": r["total_stockout_units"],
            "fill_rate": r["fill_rate"],
            "shortage_cost": float(r["total_shortage_cost"]),
        }
        for r in rows[:limit]
        if r["total_stockout_units"] > 0
    ]


def stockouts_by_supplier(db: Session, run_id: str | None = None) -> list[dict]:
    """Where stockouts concentrate: units short per supplier of the SKU."""
    supplier_of = dict(db.execute(select(SKU.id, SKU.supplier_id)).all())
    totals: dict[int, int] = {}
    for r in svc.get_sku_kpis(db, run_id=run_id):
        sid = supplier_of.get(r["sku_id"])
        totals[sid] = totals.get(sid, 0) + r["total_stockout_units"]
    grand = sum(totals.values())
    return [
        {"supplier_id": sid, "stockout_units": units, "share": units / grand if grand else 0.0}
        for sid, units in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
        if units > 0
    ]


def supplier_performance(db: Session, run_id: str | None = None) -> list[dict]:
    """Per supplier: orders placed, orders that arrived late, and reorders blocked by a shutdown.

    The stored delay events mix two things: a late shipment (delay_days > 0) and a reorder that
    could not be placed at all because the supplier was shut down. They are separated here so a
    shutdown does not read as a delay rate above 100%.
    """
    selected = svc._selected_run(db, run_id)
    reliability = dict(db.execute(select(Supplier.id, Supplier.reliability)).all())
    stmt = select(SupplyChainEvent.supplier_id, SupplyChainEvent.details).where(
        SupplyChainEvent.event_type == SUPPLIER_DELAY
    )
    if selected:
        stmt = stmt.where(SupplyChainEvent.run_id == selected)
    late: dict[int, list[float]] = {}
    blocked: dict[int, int] = {}
    for supplier_id, details in db.execute(stmt).all():
        info = json.loads(details) if details else {}
        if info.get("indefinite") or not info.get("delay_days"):
            blocked[supplier_id] = blocked.get(supplier_id, 0) + 1
        else:
            late.setdefault(supplier_id, []).append(float(info["delay_days"]))
    rows = []
    for r in svc.get_supplier_kpis(db, run_id=run_id):
        sid, days = r["supplier_id"], late.get(r["supplier_id"], [])
        orders = r["total_purchase_orders"]
        rows.append(
            {
                "supplier_id": sid,
                "purchase_orders": orders,
                "late_orders": len(days),
                "late_rate": len(days) / orders if orders else 0.0,
                "avg_days_late": sum(days) / len(days) if days else 0.0,
                "reorders_blocked": blocked.get(sid, 0),
                "reliability": reliability.get(sid),
            }
        )
    return rows


def low_stock(db: Session, run_id: str | None = None, limit: int = 8) -> dict:
    alerts = sorted(svc.get_low_stock_alerts(db, run_id=run_id), key=lambda a: a["shortfall"], reverse=True)
    return {"count": len(alerts), "top": alerts[:limit]}


def latest_scenario(db: Session) -> dict | None:
    run = db.scalar(select(ScenarioRun).order_by(ScenarioRun.created_at.desc(), ScenarioRun.id.desc()).limit(1))
    if run is None:
        return None
    return {
        "name": run.name,
        "days": run.days,
        "delta_fill_rate": run.delta_fill_rate,
        "delta_total_cost": float(run.delta_total_cost) if run.delta_total_cost is not None else None,
        "delta_stockout_units": run.delta_stockout_units,
        "recovery_days": run.recovery_days,
        "scenario_run_id": run.scenario_run_id,
        "baseline_run_id": run.baseline_run_id,
        "disruptions": {k: v for k, v in json.loads(run.disruption_config or "{}").items() if v},
    }


def dimension_counts(db: Session) -> dict:
    return {
        "warehouses": db.scalar(select(func.count(Warehouse.id))),
        "suppliers": db.scalar(select(func.count(Supplier.id))),
        "skus": db.scalar(select(func.count(SKU.id))),
    }


# ── What-if ─────────────────────────────────────────────────────────────────────


def build_whatif(spec: dict) -> tuple[DisruptionConfig, int]:
    """Turn a parsed request into a disruption starting a week in. Returns (config, horizon days)."""
    start = WHATIF_START + timedelta(days=DISRUPTION_START_DAY)
    length = max(1, min(int(spec.get("duration_days") or 14), MAX_DISRUPTION_DAYS))
    end = start + timedelta(days=length - 1)
    cfg = DisruptionConfig()
    if spec.get("supplier_id") and spec.get("kind", "shutdown") == "shutdown":
        cfg.supplier_shutdowns.append(SupplierShutdown(spec["supplier_id"], start, end))
    if spec.get("kind") == "capacity" and spec.get("supplier_id"):
        cfg.capacity_reductions.append(CapacityReduction(spec["supplier_id"], spec.get("capacity", 0.5), start, end))
    if spec.get("kind") == "lead_time" and spec.get("extra_days"):
        suppliers = [spec["supplier_id"]] if spec.get("supplier_id") else []
        cfg.lead_time_increases.append(LeadTimeIncrease(spec["extra_days"], start, end, supplier_ids=suppliers))
    if spec.get("demand_multiplier"):
        warehouses = [spec["warehouse_id"]] if spec.get("warehouse_id") else []
        cfg.demand_spikes.append(DemandSpike(spec["demand_multiplier"], start, end, warehouse_ids=warehouses))
    if spec.get("kind") == "warehouse_shutdown" and spec.get("warehouse_id"):
        cfg.warehouse_shutdowns.append(WarehouseShutdown(spec["warehouse_id"], start, end))
    horizon = max(30, DISRUPTION_START_DAY + length + 10)
    return cfg, horizon


def _policies(supplier_ids: tuple[int, ...]) -> dict[str, MitigationConfig | None]:
    policies: dict[str, MitigationConfig | None] = {"No action": None}
    if supplier_ids:
        policies["Safety stock x3"] = MitigationConfig(
            safety_stock_multiplier=3.0, safety_stock_supplier_ids=supplier_ids
        )
        backups = tuple(BackupSupplier(primary_supplier_id=i) for i in supplier_ids)
        policies["Backup supplier"] = MitigationConfig(backup_suppliers=backups)
        policies["Safety stock x2 + backup"] = MitigationConfig(
            safety_stock_multiplier=2.0, safety_stock_supplier_ids=supplier_ids, backup_suppliers=backups
        )
    else:
        policies["Safety stock x3"] = MitigationConfig(safety_stock_multiplier=3.0)
    return policies


def _run_scratch(disruptions: DisruptionConfig | None, mitigation: MitigationConfig | None, days: int) -> dict:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            run = DigitalTwinSimulator(db, WHATIF_SEED, disruptions, mitigation).run(days=days, start_date=WHATIF_START)
            kpis = db.scalars(select(DailyNetworkKPI).where(DailyNetworkKPI.run_id == run["run_id"])).all()
            demand = sum(k.demand_units for k in kpis)
            return {
                "fill_rate": sum(k.fulfilled_units for k in kpis) / demand if demand else 1.0,
                "stockout_units": sum(k.stockout_units for k in kpis),
                "total_cost": float(sum(k.total_cost for k in kpis)),
                "avg_inventory_value": float(sum(k.inventory_value for k in kpis) / len(kpis)),
            }
    finally:
        engine.dispose()


@lru_cache(maxsize=32)
def _whatif_cached(key: str) -> tuple:
    spec = json.loads(key)
    disruptions, horizon = build_whatif(spec)
    supplier_ids = tuple(s.supplier_id for s in disruptions.supplier_shutdowns + disruptions.capacity_reductions)
    supplier_ids += tuple(i for lt in disruptions.lead_time_increases for i in lt.supplier_ids)
    supplier_ids = tuple(dict.fromkeys(supplier_ids))
    rows = [{"policy": "Normal operations (no disruption)", **_run_scratch(None, None, horizon)}]
    for name, mitigation in _policies(supplier_ids).items():
        label = name if name != "No action" else "Disruption, no action"
        rows.append({"policy": label, **_run_scratch(disruptions, mitigation, horizon)})
    return tuple(rows), horizon


def what_if(spec: dict) -> dict:
    """Simulate a disruption and the main responses in scratch databases (run history is untouched)."""
    rows, horizon = _whatif_cached(json.dumps(spec, sort_keys=True))
    return {
        "spec": spec,
        "horizon_days": horizon,
        "disruption_start_day": DISRUPTION_START_DAY + 1,
        "results": list(rows),
    }
