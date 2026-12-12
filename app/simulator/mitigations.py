from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BackupSupplier:
    """Second source used only while the primary supplier is shut down.

    The primary supplier stays on record for the order; lead time, reliability and
    the price premium come from the backup.
    """

    primary_supplier_id: int
    lead_time_days: int = 7
    reliability: float = 0.90
    price_premium: float = 0.15  # fraction of unit cost paid on top, per unit ordered


@dataclass(frozen=True)
class MitigationConfig:
    """Policy changes to test against a disruption."""

    safety_stock_multiplier: float = 1.0
    safety_stock_supplier_ids: tuple[int, ...] = ()  # empty = all suppliers
    backup_suppliers: tuple[BackupSupplier, ...] = ()

    def reorder_point(self, base: int, supplier_id: int) -> int:
        """Purchase-order trigger level. Transfer donor floors keep the base value."""
        if self.safety_stock_supplier_ids and supplier_id not in self.safety_stock_supplier_ids:
            return base
        return round(base * self.safety_stock_multiplier)

    def backup_for(self, supplier_id: int) -> BackupSupplier | None:
        return next((b for b in self.backup_suppliers if b.primary_supplier_id == supplier_id), None)
