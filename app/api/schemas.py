from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class WarehouseOut(_ORM):
    id: int
    code: str
    name: str
    region: str


class SupplierOut(_ORM):
    id: int
    code: str
    name: str
    base_lead_time_days: int
    reliability: float


class SKUOut(_ORM):
    id: int
    code: str
    description: str
    supplier_id: int
    unit_cost: Decimal
    holding_cost_daily: Decimal
    shortage_cost: Decimal
    reorder_point: int
    reorder_qty: int


class DimensionsOut(BaseModel):
    warehouses: list[WarehouseOut]
    suppliers: list[SupplierOut]
    skus: list[SKUOut]


class InventorySnapshotOut(_ORM):
    id: int
    run_id: str
    snapshot_date: date
    warehouse_id: int
    sku_id: int
    on_hand: int
    on_order: int
    backorder: int


class LowStockAlertOut(BaseModel):
    warehouse_id: int
    sku_id: int
    sku_code: str
    on_hand: int
    reorder_point: int
    shortfall: int


class SupplyChainEventOut(_ORM):
    id: int
    run_id: str
    event_time: datetime
    event_type: str
    warehouse_id: int | None
    sku_id: int | None
    supplier_id: int | None
    quantity: int
    cost: Decimal
    reference: str | None
    details: str | None


class NetworkKPIOut(_ORM):
    id: int
    run_id: str
    kpi_date: date
    demand_units: int
    fulfilled_units: int
    stockout_units: int
    fill_rate: float
    inventory_units: int
    inventory_value: Decimal
    holding_cost: Decimal
    ordering_cost: Decimal
    transfer_cost: Decimal
    shortage_cost: Decimal
    total_cost: Decimal


class WarehouseKPIOut(_ORM):
    id: int
    run_id: str
    kpi_date: date
    warehouse_id: int
    demand_units: int
    fulfilled_units: int
    stockout_units: int
    fill_rate: float
    inventory_units: int
    inventory_value: Decimal
    holding_cost: Decimal
    ordering_cost: Decimal
    transfer_cost: Decimal
    shortage_cost: Decimal
    total_cost: Decimal


class SKUKPIOut(BaseModel):
    sku_id: int
    sku_code: str
    description: str
    total_stockout_units: int
    total_shortage_cost: Decimal
    total_demand_units: int
    fill_rate: float


class SupplierKPIOut(BaseModel):
    supplier_id: int
    supplier_code: str
    name: str
    total_purchase_orders: int
    total_delays: int
    delay_rate: float
    avg_delay_days: float


class SimulationResult(BaseModel):
    run_id: str
    run_type: str
    baseline_run_id: str | None
    scenario_name: str | None
    days: int
    seed: int
    start_date: date
    end_date: date
    status: str


class SimulationRunOut(_ORM):
    id: str
    run_type: str
    baseline_run_id: str | None
    scenario_name: str | None
    seed: int
    simulation_start: date
    simulation_end: date
    status: str
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None


class _Window(BaseModel):
    start_date: date
    end_date: date


class _Targeted(_Window):
    sku_ids: list[int] = Field(default_factory=list)
    warehouse_ids: list[int] = Field(default_factory=list)


class SupplierShutdownIn(_Targeted):
    supplier_id: int


class DemandSpikeIn(_Targeted):
    multiplier: float = Field(gt=0)


class TransferDelayIn(_Targeted):
    extra_days: int = Field(ge=1)


class LeadTimeIncreaseIn(_Targeted):
    extra_days: int = Field(ge=1)
    supplier_ids: list[int] = Field(default_factory=list)


class CapacityReductionIn(_Targeted):
    supplier_id: int
    capacity: float = Field(ge=0, le=1)


class WarehouseShutdownIn(_Window):
    warehouse_id: int


class InventoryLossIn(BaseModel):
    warehouse_id: int
    fraction: float = Field(gt=0, le=1)
    loss_date: date
    sku_ids: list[int] = Field(default_factory=list)
    supplier_ids: list[int] = Field(default_factory=list)


class ScenarioRequest(BaseModel):
    name: str
    days: int = Field(30, ge=1, le=365)
    seed: int = 42
    start_date: date = date(2026, 1, 1)
    compare_to_baseline: bool = True
    supplier_shutdowns: list[SupplierShutdownIn] = Field(default_factory=list)
    demand_spikes: list[DemandSpikeIn] = Field(default_factory=list)
    transfer_delays: list[TransferDelayIn] = Field(default_factory=list)
    lead_time_increases: list[LeadTimeIncreaseIn] = Field(default_factory=list)
    warehouse_shutdowns: list[WarehouseShutdownIn] = Field(default_factory=list)
    capacity_reductions: list[CapacityReductionIn] = Field(default_factory=list)
    inventory_losses: list[InventoryLossIn] = Field(default_factory=list)


class ScenarioRunOut(_ORM):
    id: int
    name: str
    created_at: datetime
    days: int
    seed: int
    start_date: date
    end_date: date
    baseline_run_id: str | None
    scenario_run_id: str
    disruption_config: str | None
    delta_fill_rate: float | None
    delta_total_cost: Decimal | None
    delta_stockout_units: int | None
    recovery_days: int | None
    kpi_snapshot: str | None


class CopilotQuestion(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    run_id: str | None = None


class CopilotAnswerOut(BaseModel):
    answer: str
    intent: str
    tools_used: list[str]
    table: list[dict] | None = None
    mode: str
