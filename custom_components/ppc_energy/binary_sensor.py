"""PPC: payment due / overdue / session alive."""
from __future__ import annotations

from datetime import date

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .const import LOGIN_URL
from .entity import PpcEntity


async def async_setup_entry(hass, entry, async_add_entities):
    c = entry.runtime_data
    async_add_entities([PaymentDue(c), Overdue(c), Session(c)])


class PaymentDue(PpcEntity, BinarySensorEntity):
    _attr_icon = "mdi:cash-alert"

    def __init__(self, c):
        super().__init__(c, "payment_due")

    @property
    def is_on(self):
        return self.data.amount_due > 0 if self.data else None

    @property
    def extra_state_attributes(self):
        d = self.data
        if not d:
            return self._base()
        nd = d.next_due
        first = min(d.unpaid, key=lambda i: i.due or date.max) if d.unpaid else None
        return {**self._base(), "amount": d.amount_due, "due_date": nd.isoformat() if nd else None,
                "overdue": bool(nd and nd < date.today()), "invoice": first.number if first else None}


class Overdue(PpcEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, c):
        super().__init__(c, "overdue")

    @property
    def is_on(self):
        nd = self.data.next_due if self.data else None
        return bool(nd and nd < date.today())


class Session(PpcEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, c):
        super().__init__(c, "portal_session")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self):
        return self.coordinator.session_ok

    @property
    def extra_state_attributes(self):
        c = self.coordinator
        return {"login_url": LOGIN_URL, **c.keeper.attributes(), "next_read_due": c.read_due.isoformat(),
                "next_invoice_expected": c.invoice_expected.isoformat() if c.invoice_expected else None,
                "last_read": c.last_read.isoformat() if c.last_read else None, "last_full_refresh": c.last_full.isoformat() if c.last_full else None,
                "ended_at": c.expired_at.isoformat() if c.expired_at else None}
