from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    CopilotAnswerOut,
    CopilotQuestion,
    DimensionsOut,
    InventorySnapshotOut,
    LowStockAlertOut,
    NetworkKPIOut,
    ScenarioRequest,
    ScenarioRunOut,
    SimulationResult,
    SimulationRunOut,
    SKUKPIOut,
    SupplierKPIOut,
    SupplyChainEventOut,
    WarehouseKPIOut,
)
from app.copilot.agent import Copilot
from app.core.config import settings
from app.db.session import get_db
from app.live import assess as live_assess
from app.live import weather
from app.services import query as svc
from app.services import scenario as scn_svc
from app.simulator.disruptions import (
    CapacityReduction,
    DemandSpike,
    DisruptionConfig,
    InventoryLoss,
    LeadTimeIncrease,
    SupplierShutdown,
    TransferDelay,
    WarehouseShutdown,
)
from app.simulator.engine import DigitalTwinSimulator
from app.simulator.events import EventType

router = APIRouter()

DISRUPTION_TYPES = {
    "supplier_shutdowns": SupplierShutdown,
    "demand_spikes": DemandSpike,
    "transfer_delays": TransferDelay,
    "lead_time_increases": LeadTimeIncrease,
    "warehouse_shutdowns": WarehouseShutdown,
    "capacity_reductions": CapacityReduction,
    "inventory_losses": InventoryLoss,
}


@router.get("/health", tags=["Utility"])
def health():
    return {"status": "ok"}


@router.get("/live/assess", tags=["Live"])
def assess_live_weather():
    """Check active weather alerts at every site and, if any, compare responses."""
    alerts, failed = weather.fetch_alerts()
    if len(failed) == len(weather.SITES):
        raise HTTPException(status_code=502, detail="The National Weather Service API could not be reached.")
    return {
        "alerts": [
            {"site": a.site.city, "kind": a.site.kind, "event": a.event, "severity": a.severity, "days": a.days}
            for a in alerts
        ],
        "unchecked_sites": failed,
        "comparison": live_assess.compare_responses(alerts) if alerts else [],
    }


@router.post("/simulation/run", response_model=SimulationResult, tags=["Simulation"])
def run_simulation(
    days: int = Query(30, ge=1, le=365),
    seed: int = Query(settings.simulation_seed),
    start_date: date = Query(date(2026, 1, 1)),
    reset: bool = Query(True),
    db: Session = Depends(get_db),
):
    return DigitalTwinSimulator(db, seed).run(
        days=days,
        start_date=start_date,
        reset=reset,
        run_type="baseline",
    )


@router.post("/simulation/scenario", response_model=ScenarioRunOut, tags=["Simulation"])
def run_scenario(
    body: ScenarioRequest = Body(...),
    db: Session = Depends(get_db),
):
    disruptions = DisruptionConfig(
        **{
            key: [kind(**item.model_dump()) for item in getattr(body, key)]
            for key, kind in DISRUPTION_TYPES.items()
        }
    )
    return scn_svc.run_scenario(
        db,
        name=body.name,
        days=body.days,
        seed=body.seed,
        start_date=body.start_date,
        disruptions=disruptions,
        compare_to_baseline=body.compare_to_baseline,
    )


@router.get("/simulation/scenarios", response_model=list[ScenarioRunOut], tags=["Simulation"])
def list_scenarios(db: Session = Depends(get_db)):
    return scn_svc.list_scenario_runs(db)


@router.get("/simulation/scenarios/{run_id}", response_model=ScenarioRunOut, tags=["Simulation"])
def get_scenario(run_id: int, db: Session = Depends(get_db)):
    run = scn_svc.get_scenario_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Scenario run {run_id} not found.")
    return run


@router.get("/simulation/runs", response_model=list[SimulationRunOut], tags=["Simulation"])
def list_simulation_runs(db: Session = Depends(get_db)):
    return scn_svc.list_simulation_runs(db)


@router.get("/simulation/runs/{run_id}", response_model=SimulationRunOut, tags=["Simulation"])
def get_simulation_run(run_id: str, db: Session = Depends(get_db)):
    run = scn_svc.get_simulation_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Simulation run {run_id} not found.")
    return run


@router.get("/inventory", response_model=list[InventorySnapshotOut], tags=["Inventory"])
def inventory(
    run_id: str | None = None,
    snapshot_date: date | None = None,
    warehouse_id: int | None = None,
    sku_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return svc.get_inventory(
        db,
        run_id=run_id,
        snapshot_date=snapshot_date,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/inventory/low-stock", response_model=list[LowStockAlertOut], tags=["Inventory"])
def low_stock(
    run_id: str | None = None,
    warehouse_id: int | None = None,
    db: Session = Depends(get_db),
):
    return svc.get_low_stock_alerts(db, run_id=run_id, warehouse_id=warehouse_id)


@router.get("/events", response_model=list[SupplyChainEventOut], tags=["Events"])
def events(
    run_id: str | None = None,
    event_type: str | None = None,
    warehouse_id: int | None = None,
    sku_id: int | None = None,
    supplier_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(200, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    if event_type is not None:
        valid = {e.value for e in EventType}
        if event_type not in valid:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid event_type '{event_type}'. Valid values: {sorted(valid)}",
            )
    return svc.get_events(
        db,
        run_id=run_id,
        event_type=event_type,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/kpis/summary", response_model=NetworkKPIOut, tags=["KPIs"])
def summary(run_id: str | None = None, db: Session = Depends(get_db)):
    latest = svc.get_kpi_summary(db, run_id=run_id)
    if latest is None:
        raise HTTPException(status_code=404, detail="No simulation data. Run a simulation first.")
    return latest


@router.get("/kpis/network", response_model=list[NetworkKPIOut], tags=["KPIs"])
def network(
    run_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    return svc.get_network_kpis(
        db,
        run_id=run_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/kpis/warehouse", response_model=list[WarehouseKPIOut], tags=["KPIs"])
def warehouse_kpis(
    run_id: str | None = None,
    warehouse_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    return svc.get_warehouse_kpis(
        db,
        run_id=run_id,
        warehouse_id=warehouse_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/kpis/sku", response_model=list[SKUKPIOut], tags=["KPIs"])
def sku_kpis(run_id: str | None = None, db: Session = Depends(get_db)):
    return svc.get_sku_kpis(db, run_id=run_id)


@router.get("/kpis/supplier", response_model=list[SupplierKPIOut], tags=["KPIs"])
def supplier_kpis(run_id: str | None = None, db: Session = Depends(get_db)):
    return svc.get_supplier_kpis(db, run_id=run_id)


@router.get("/dimensions", response_model=DimensionsOut, tags=["Dimensions"])
def dimensions(db: Session = Depends(get_db)):
    raw = svc.get_dimensions(db)
    return DimensionsOut(
        warehouses=raw["warehouses"],
        suppliers=raw["suppliers"],
        skus=raw["skus"],
    )


@router.post("/copilot/ask", response_model=CopilotAnswerOut, tags=["Copilot"])
def copilot_ask(body: CopilotQuestion = Body(...), db: Session = Depends(get_db)):
    """Answer a plain-English question from the simulation data (see app/copilot)."""
    answer = Copilot(db, run_id=body.run_id).ask(body.question)
    return CopilotAnswerOut(
        answer=answer.text,
        intent=answer.intent,
        tools_used=answer.tools_used,
        table=answer.table,
        mode=answer.mode,
    )
