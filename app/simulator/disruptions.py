from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# In every disruption an empty id list means "all".


def _targets(ids: list[int], value: int | None) -> bool:
    return not ids or value in ids


@dataclass
class SupplierShutdown:
    """Block a supplier from fulfilling purchase orders for a date window."""
    supplier_id: int
    start_date: date
    end_date: date
    sku_ids: list[int] = field(default_factory=list)
    warehouse_ids: list[int] = field(default_factory=list)


@dataclass
class DemandSpike:
    """Multiply demand for specific SKUs/warehouses by a factor for a date window."""
    multiplier: float
    start_date: date
    end_date: date
    sku_ids: list[int] = field(default_factory=list)
    warehouse_ids: list[int] = field(default_factory=list)


@dataclass
class TransferDelay:
    """Add days to inter-warehouse transfers, targeted by receiving warehouse and SKU."""
    extra_days: int
    start_date: date
    end_date: date
    sku_ids: list[int] = field(default_factory=list)
    warehouse_ids: list[int] = field(default_factory=list)


@dataclass
class LeadTimeIncrease:
    """Add days to purchase orders placed during the window."""
    extra_days: int
    start_date: date
    end_date: date
    supplier_ids: list[int] = field(default_factory=list)
    sku_ids: list[int] = field(default_factory=list)
    warehouse_ids: list[int] = field(default_factory=list)


@dataclass
class CapacityReduction:
    """A supplier ships only part of each order placed during the window."""
    supplier_id: int
    capacity: float  # share of each order still shipped, 0 to 1
    start_date: date
    end_date: date
    sku_ids: list[int] = field(default_factory=list)
    warehouse_ids: list[int] = field(default_factory=list)


@dataclass
class WarehouseShutdown:
    """Close a warehouse: it cannot ship, receive, order or donate stock."""
    warehouse_id: int
    start_date: date
    end_date: date


@dataclass
class InventoryLoss:
    """Remove a share of on-hand stock at one warehouse on one day (fire, damage, theft)."""
    warehouse_id: int
    fraction: float  # share of on-hand stock lost, 0 to 1
    loss_date: date
    sku_ids: list[int] = field(default_factory=list)
    supplier_ids: list[int] = field(default_factory=list)


@dataclass
class DisruptionConfig:
    """Collection of disruptions applied during a scenario simulation run."""
    supplier_shutdowns: list[SupplierShutdown] = field(default_factory=list)
    demand_spikes: list[DemandSpike] = field(default_factory=list)
    transfer_delays: list[TransferDelay] = field(default_factory=list)
    lead_time_increases: list[LeadTimeIncrease] = field(default_factory=list)
    warehouse_shutdowns: list[WarehouseShutdown] = field(default_factory=list)
    capacity_reductions: list[CapacityReduction] = field(default_factory=list)
    inventory_losses: list[InventoryLoss] = field(default_factory=list)

    def end_date(self) -> date | None:
        """Last day on which any disruption is active."""
        windows = (
            *self.supplier_shutdowns,
            *self.demand_spikes,
            *self.transfer_delays,
            *self.lead_time_increases,
            *self.warehouse_shutdowns,
            *self.capacity_reductions,
        )
        ends = [item.end_date for item in windows] + [item.loss_date for item in self.inventory_losses]
        return max(ends) if ends else None

    def demand_multiplier(self, sim_date: date, sku_id: int, warehouse_id: int) -> float:
        """Return the combined demand multiplier for a given date/sku/warehouse."""
        multiplier = 1.0
        for spike in self.demand_spikes:
            if (
                spike.start_date <= sim_date <= spike.end_date
                and _targets(spike.sku_ids, sku_id)
                and _targets(spike.warehouse_ids, warehouse_id)
            ):
                multiplier *= spike.multiplier
        return multiplier

    def is_supplier_shutdown(
        self, sim_date: date, supplier_id: int, sku_id: int | None = None, warehouse_id: int | None = None
    ) -> bool:
        """Return True if this supplier cannot take this order today."""
        return any(
            s.supplier_id == supplier_id
            and s.start_date <= sim_date <= s.end_date
            and _targets(s.sku_ids, sku_id)
            and _targets(s.warehouse_ids, warehouse_id)
            for s in self.supplier_shutdowns
        )

    def supplier_capacity(self, sim_date: date, supplier_id: int, sku_id: int, warehouse_id: int) -> float:
        """Share of an order the supplier ships; the tightest active reduction wins."""
        return min(
            (
                item.capacity
                for item in self.capacity_reductions
                if item.supplier_id == supplier_id
                and item.start_date <= sim_date <= item.end_date
                and _targets(item.sku_ids, sku_id)
                and _targets(item.warehouse_ids, warehouse_id)
            ),
            default=1.0,
        )

    def transfer_extra_days(
        self, sim_date: date, warehouse_id: int | None = None, sku_id: int | None = None
    ) -> int:
        """Return total extra transfer delay days for a delivery to this warehouse and SKU."""
        return sum(
            d.extra_days
            for d in self.transfer_delays
            if d.start_date <= sim_date <= d.end_date
            and _targets(d.warehouse_ids, warehouse_id)
            and _targets(d.sku_ids, sku_id)
        )

    def lead_time_extra_days(
        self, sim_date: date, supplier_id: int, sku_id: int | None = None, warehouse_id: int | None = None
    ) -> int:
        """Total extra lead time for an order placed on this date."""
        return sum(
            item.extra_days
            for item in self.lead_time_increases
            if item.start_date <= sim_date <= item.end_date
            and _targets(item.supplier_ids, supplier_id)
            and _targets(item.sku_ids, sku_id)
            and _targets(item.warehouse_ids, warehouse_id)
        )

    def is_warehouse_shutdown(self, sim_date: date, warehouse_id: int) -> bool:
        return any(
            item.warehouse_id == warehouse_id and item.start_date <= sim_date <= item.end_date
            for item in self.warehouse_shutdowns
        )
