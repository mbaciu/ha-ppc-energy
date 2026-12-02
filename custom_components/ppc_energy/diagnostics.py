"""Diagnostics (cookies redacted)."""
from __future__ import annotations

from homeassistant.components.diagnostics import async_redact_data

from .const import CONF_COOKIES

REDACT = {CONF_COOKIES, "address", "adresa", "name", "nume"}


async def async_get_config_entry_diagnostics(hass, entry):
    c = entry.runtime_data
    d = c.data
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "session_ok": c.session_ok,
        "data": None if d is None else {
            "balance": d.balance, "location_keys": sorted(d.location),
            "invoices": [i.as_dict() for i in d.invoices], "payments": [p.as_dict() for p in d.payments],
        },
    }
