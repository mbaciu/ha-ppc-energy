"""PPC Energy (myPPC): balance, invoices and payments from a myPPC session opened by the user.

Session-based rewrite of McG04/myppc-mcg-home-assistant (MIT). No headless browser, no
automated login: PPC protects its login with Google reCAPTCHA, which is the user's to pass.
"""
from __future__ import annotations

from aiohttp import CookieJar

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import PpcClient
from .bridge import async_setup_bridge
from .fill import FillView
from .const import CONF_WEBHOOK_ID
from .const import CONF_COOKIES, CONF_PAYMENT_CODE, DOMAIN
from .coordinator import PpcCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

type PpcConfigEntry = ConfigEntry[PpcCoordinator | None]


def _webhook_for_entry(hass: HomeAssistant, entry_id: str):
    entry = hass.config_entries.async_get_entry(entry_id)
    return entry.data.get(CONF_WEBHOOK_ID) if entry and entry.domain == DOMAIN else None


async def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "request_login"):
        return
    hass.http.register_view(FillView(DOMAIN, "myPPC – login", "E-mail / telefon", _webhook_for_entry))

    async def request_login(call) -> None:
        """Ask the browser bridge for a fresh session now (also: "Reconnect now")."""
        hass.data[f"{DOMAIN}_login_requested"] = True
        for entry in hass.config_entries.async_entries(DOMAIN):
            coord = getattr(entry, "runtime_data", None)
            hass.bus.async_fire(f"{DOMAIN}_session_expired", {
                "entry_id": entry.entry_id, "read_due": "requested",
                "fill_url": coord.fill_url() if coord is not None else None})

    hass.services.async_register(DOMAIN, "request_login", request_login)


async def async_setup_entry(hass: HomeAssistant, entry: PpcConfigEntry) -> bool:
    entry.runtime_data = None
    await _register_services(hass)
    await async_setup_bridge(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_reload))
    if not entry.data.get(CONF_COOKIES):
        return True  # waiting for the browser extension to deliver a session
    session = async_create_clientsession(hass, auto_cleanup=False, cookie_jar=CookieJar())
    entry.async_on_unload(session.close)  # own session: closed with the entry
    client = PpcClient(session, entry.data[CONF_COOKIES], entry.data.get(CONF_PAYMENT_CODE, ""))
    coordinator = PpcCoordinator(hass, entry, client)
    cached = await coordinator.async_load_history()
    if cached is not None:
        coordinator.data = cached  # shown at once; a read only happens if the session works
    await coordinator.async_refresh()  # never fail setup: history stays visible
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: PpcConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    if entry.runtime_data is not None and entry.runtime_data.session_ok:
        hass.bus.async_fire(f"{DOMAIN}_session_connected", {"entry_id": entry.entry_id})


async def async_unload_entry(hass: HomeAssistant, entry: PpcConfigEntry) -> bool:
    if entry.runtime_data is None:
        return True
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
