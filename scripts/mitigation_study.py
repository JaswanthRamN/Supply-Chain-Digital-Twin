"""Compare mitigation policies against one disruption across many seeds.

Usage: python -m scripts.mitigation_study --seeds 30
"""
from __future__ import annotations

import csv
import statistics
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import typer
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import DailyNetworkKPI
from app.services.scenario import _recovery_days
from app.simulator.disruptions import DemandSpike, DisruptionConfig, SupplierShutdown
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.mitigations import BackupSupplier, MitigationConfig

START, DAYS, SUPPLIER = date(2026, 1, 1), 60, 2
DISRUPTION = DisruptionConfig(
    supplier_shutdowns=[SupplierShutdown(SUPPLIER, date(2026, 1, 10), date(2026, 1, 30))],
    demand_spikes=[DemandSpike(2.0, date(2026, 1, 15), date(2026, 1, 25))],
)


def _stock(multiplier: float) -> MitigationConfig:
    return MitigationConfig(safety_stock_multiplier=multiplier, safety_stock_supplier_ids=(SUPPLIER,))


BACKUP = (BackupSupplier(primary_supplier_id=SUPPLIER),)
POLICIES: dict[str, tuple[DisruptionConfig | None, MitigationConfig | None]] = {
    "Baseline (no disruption)": (None, None),
    "Safety stock x3, no disruption": (None, _stock(3.0)),
    "Disruption, no action": (DISRUPTION, None),
    "Safety stock x2": (DISRUPTION, _stock(2.0)),
    "Safety stock x3": (DISRUPTION, _stock(3.0)),
    "Backup supplier": (DISRUPTION, MitigationConfig(backup_suppliers=BACKUP)),
    "Safety stock x2 + backup": (
        DISRUPTION,
        MitigationConfig(
            safety_stock_multiplier=2.0, safety_stock_supplier_ids=(SUPPLIER,), backup_suppliers=BACKUP
        ),
    ),
}


def run_seed(seed: int) -> list[dict]:
    rows, baseline = [], []
    for policy, (disruption, mitigation) in POLICIES.items():
        # A fresh database per run keeps run time flat as policies are added.
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            result = DigitalTwinSimulator(db, seed, disruption, mitigation).run(days=DAYS, start_date=START)
            kpis = db.scalars(
                select(DailyNetworkKPI)
                .where(DailyNetworkKPI.run_id == result["run_id"])
                .order_by(DailyNetworkKPI.kpi_date)
            ).all()
            daily = [{"kpi_date": str(k.kpi_date), "fill_rate": k.fill_rate} for k in kpis]
            if policy.startswith("Baseline"):
                baseline = daily
            rows.append({
                "seed": seed,
                "policy": policy,
                "fill_rate": sum(k.fulfilled_units for k in kpis) / sum(k.demand_units for k in kpis),
                "stockout_units": sum(k.stockout_units for k in kpis),
                "total_cost": float(sum(k.total_cost for k in kpis)),
                "avg_inventory_value": float(sum(k.inventory_value for k in kpis)) / len(kpis),
                "recovery_days": _recovery_days(baseline, daily, disruption) if disruption else None,
            })
        engine.dispose()
    return rows


def main(seeds: int = 30, out: Path = Path("docs/mitigation_study.csv")) -> None:
    with ProcessPoolExecutor() as pool:
        rows = [row for batch in pool.map(run_seed, range(1, seeds + 1)) for row in batch]
    with out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    print("| Policy | Fill rate (min-max) | Stockout units | Total cost | Avg inventory value | Recovered |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for policy in POLICIES:
        group = [r for r in rows if r["policy"] == policy]
        fill = [r["fill_rate"] for r in group]
        keys = ("stockout_units", "total_cost", "avg_inventory_value")
        mean = {k: statistics.mean(r[k] for r in group) for k in keys}
        days = [r["recovery_days"] for r in group if r["recovery_days"] is not None]
        recovered = "-" if POLICIES[policy][0] is None else f"{len(days)}/{len(group)}"
        if days:
            recovered += f", median {statistics.median(days):g}d"
        print(
            f"| {policy} | {statistics.mean(fill):.1%} ({min(fill):.1%}-{max(fill):.1%}) "
            f"| {mean['stockout_units']:,.0f} | ${mean['total_cost'] / 1000:,.1f}K "
            f"| ${mean['avg_inventory_value'] / 1000:,.0f}K | {recovered} |"
        )


if __name__ == "__main__":
    typer.run(main)
