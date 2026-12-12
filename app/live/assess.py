"""Run the alerts through the simulator and compare responses."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import DailyNetworkKPI
from app.live.weather import Alert
from app.simulator.disruptions import DisruptionConfig, SupplierShutdown, TransferDelay
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.mitigations import BackupSupplier, MitigationConfig

START = date(2026, 1, 1)
DAYS = 30
ALERT_DAY = START + timedelta(days=7)  # leave a week of normal operations first
SEED = 42


def build_disruptions(alerts: list[Alert]) -> DisruptionConfig:
    """Supplier alerts stop new orders; warehouse alerts delay transfers network-wide."""
    shutdowns = [
        SupplierShutdown(a.site.id, ALERT_DAY, ALERT_DAY + timedelta(days=a.days - 1))
        for a in alerts
        if a.site.kind == "supplier"
    ]
    warehouse_days = [a.days for a in alerts if a.site.kind == "warehouse"]
    delays = []
    if warehouse_days:
        longest = max(warehouse_days)
        delays.append(TransferDelay(1, ALERT_DAY, ALERT_DAY + timedelta(days=longest - 1)))
    return DisruptionConfig(supplier_shutdowns=shutdowns, transfer_delays=delays)


def _policies(supplier_ids: tuple[int, ...]) -> dict[str, MitigationConfig | None]:
    policies: dict[str, MitigationConfig | None] = {"No action": None}
    if supplier_ids:
        policies["Safety stock x3"] = MitigationConfig(
            safety_stock_multiplier=3.0, safety_stock_supplier_ids=supplier_ids
        )
        policies["Backup supplier"] = MitigationConfig(
            backup_suppliers=tuple(BackupSupplier(primary_supplier_id=i) for i in supplier_ids)
        )
    return policies


def compare_responses(alerts: list[Alert]) -> list[dict]:
    """Fill rate and cost per response, in a scratch database so run history is untouched."""
    disruptions = build_disruptions(alerts)
    supplier_ids = tuple(s.supplier_id for s in disruptions.supplier_shutdowns)
    cases = {"Normal operations": (None, None)}
    cases.update({name: (disruptions, m) for name, m in _policies(supplier_ids).items()})

    rows = []
    for name, (disruption, mitigation) in cases.items():
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            run = DigitalTwinSimulator(db, SEED, disruption, mitigation).run(days=DAYS, start_date=START)
            kpis = db.scalars(select(DailyNetworkKPI).where(DailyNetworkKPI.run_id == run["run_id"])).all()
            rows.append({
                "response": name,
                "fill_rate": sum(k.fulfilled_units for k in kpis) / sum(k.demand_units for k in kpis),
                "stockout_units": sum(k.stockout_units for k in kpis),
                "total_cost": float(sum(k.total_cost for k in kpis)),
            })
        engine.dispose()
    return rows
