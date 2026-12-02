"""Shared base entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, PAY_URL, PORTAL_URL


class PpcEntity(CoordinatorEntity):
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"invoices", "payments", "unpaid_invoices"})

    def __init__(self, coordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name="PPC Energy", manufacturer="PPC Energie",
            model="myPPC", entry_type=DeviceEntryType.SERVICE, configuration_url=PORTAL_URL,
        )

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None

    @property
    def data(self):
        return self.coordinator.data

    def _base(self) -> dict:
        d = self.data
        return {"pay_url": PAY_URL, "payment_code": d.payment_code if d else None}
