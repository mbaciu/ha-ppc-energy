"""PPC sensors."""
from __future__ import annotations

from datetime import date

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfEnergy

from .const import CURRENCY, PAY_URL
from .entity import PpcEntity


async def async_setup_entry(hass, entry, async_add_entities):
    c = entry.runtime_data
    async_add_entities([Balance(c), AmountDue(c), NextDue(c), LatestInvoice(c), LastPayment(c),
                        PaidThisYear(c), Location(c), MeterIndex(c), LastConsumption(c), ConsumptionThisYear(c)])


class _Money(PpcEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY


class Balance(_Money):
    """PPC's signed balance: positive = to pay, negative = credit."""

    _attr_icon = "mdi:scale-balance"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, c):
        super().__init__(c, "balance")

    @property
    def native_value(self):
        return self.data.balance if self.data else None

    @property
    def extra_state_attributes(self):
        d = self.data
        return {**self._base(), "amount_due": d.amount_due, "credit": d.credit} if d else {}


class AmountDue(_Money):
    _attr_icon = "mdi:cash-clock"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, c):
        super().__init__(c, "amount_due")

    @property
    def native_value(self):
        return self.data.amount_due if self.data else None

    @property
    def extra_state_attributes(self):
        d = self.data
        if not d:
            return {}
        nd = d.next_due
        return {**self._base(), "due_date": nd.isoformat() if nd else None,
                "overdue": bool(nd and nd < date.today()),
                "unpaid_invoices": [i.as_dict() for i in sorted(d.unpaid, key=lambda i: i.due or date.max)]}


class NextDue(PpcEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, c):
        super().__init__(c, "next_due_date")

    @property
    def native_value(self):
        return self.data.next_due if self.data else None

    @property
    def extra_state_attributes(self):
        nd = self.data.next_due if self.data else None
        return {**self._base(), "days_left": (nd - date.today()).days if nd else None}


class LatestInvoice(_Money):
    _attr_icon = "mdi:file-document-outline"

    def __init__(self, c):
        super().__init__(c, "latest_invoice")

    @property
    def native_value(self):
        inv = self.data.latest if self.data else None
        return inv.amount if inv else None

    @property
    def extra_state_attributes(self):
        d = self.data
        if not d:
            return {}
        inv = d.latest
        return {**self._base(), **(inv.as_dict() if inv else {}),
                "invoices": [i.as_dict() for i in d.sorted_invoices[:24]]}


class LastPayment(_Money):
    _attr_icon = "mdi:cash-check"

    def __init__(self, c):
        super().__init__(c, "last_payment")

    @property
    def native_value(self):
        p = self.data.last_payment if self.data else None
        return p.amount if p else None

    @property
    def extra_state_attributes(self):
        d = self.data
        if not d:
            return {}
        p = d.last_payment
        return {**(p.as_dict() if p else {}), "payments_url": PAY_URL,
                "payments": [x.as_dict() for x in sorted(d.payments, key=lambda x: x.date or date.min,
                                                         reverse=True)[:24]]}


class PaidThisYear(_Money):
    _attr_icon = "mdi:cash-multiple"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, c):
        super().__init__(c, "paid_this_year")

    @property
    def native_value(self):
        return self.data.paid_in_year(date.today().year) if self.data else None

    @property
    def extra_state_attributes(self):
        d, y = self.data, date.today().year
        return {"year": y, "invoiced_this_year": d.invoiced_in_year(y), "paid_last_year": d.paid_in_year(y - 1),
                "invoiced_last_year": d.invoiced_in_year(y - 1)} if d else {}


class Location(PpcEntity, SensorEntity):
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, c):
        super().__init__(c, "location")

    @property
    def native_value(self):
        return self.data.payment_code if self.data else None

    @property
    def extra_state_attributes(self):
        return dict(self.data.location) if self.data else {}


class _Energy(PpcEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _unrecorded_attributes = frozenset({"monthly", "readings", "invoices", "payments", "unpaid_invoices"})


class MeterIndex(_Energy):
    """Last meter index PPC has (usable in the Energy dashboard)."""

    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, c):
        super().__init__(c, "meter_index")

    @property
    def native_value(self):
        return self.data.meter_index if self.data else None

    @property
    def extra_state_attributes(self):
        d = self.data
        return {"meter": d.meter, "last_reading": d.last_reading.isoformat() if d.last_reading else None} if d else {}


class LastConsumption(_Energy):
    _attr_icon = "mdi:lightning-bolt"

    def __init__(self, c):
        super().__init__(c, "last_consumption")

    @property
    def native_value(self):
        m = self.data.monthly if self.data else []
        return m[-1]["kwh"] if m else None

    @property
    def extra_state_attributes(self):
        d = self.data
        if not d or not d.monthly:
            return {}
        last12 = [m["kwh"] for m in d.monthly[-12:]]
        return {"year": d.monthly[-1]["year"], "month": d.monthly[-1]["month"],
                "average_last_12": round(sum(last12) / len(last12), 1),
                "monthly": d.monthly[-24:], "readings": [r.as_dict() for r in d.readings[:24]]}


class ConsumptionThisYear(_Energy):
    _attr_icon = "mdi:lightning-bolt-outline"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, c):
        super().__init__(c, "consumption_this_year")

    @property
    def native_value(self):
        return self.data.kwh_in_year(date.today().year) if self.data else None

    @property
    def extra_state_attributes(self):
        y = date.today().year
        return {"year": y, "last_year": self.data.kwh_in_year(y - 1)} if self.data else {}
