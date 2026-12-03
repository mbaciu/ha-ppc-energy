"""Session bridge: receives the cookies of a portal session the user opened in a browser.

The "HA Session Bridge" browser extension POSTs here right after the user has logged in by
hand (the human check stays with the human). The endpoint is a Home Assistant webhook with a
random, per-entry id; it only accepts cookies that myPPC itself confirms as a live session
(for the same payment code once one is known), then saves them and reloads the entry.
"""
from __future__ import annotations

import logging
import secrets
import time

from aiohttp import web

from homeassistant.components import persistent_notification, webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import LOGIN_URL, CONF_BASE_URL, CONF_COOKIES, CONF_PAYMENT_CODE, CONF_WEBHOOK_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)
PORTAL_ID = "myppc"


def cookie_header(value) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{k}={v}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(f"{c['name']}={c['value']}" for c in value if isinstance(c, dict) and "name" in c)
    return str(value or "")


def webhook_url(hass: HomeAssistant, entry: ConfigEntry) -> str:
    base = entry.options.get(CONF_BASE_URL)
    if not base:
        try:
            base = get_url(hass, prefer_external=True, allow_cloud=False)
        except NoURLAvailableError:
            base = ""
    return f"{base}/api/webhook/{entry.data[CONF_WEBHOOK_ID]}"


async def async_setup_bridge(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if not entry.data.get(CONF_WEBHOOK_ID):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: f"{DOMAIN}_{secrets.token_urlsafe(24)}"}
        )
        persistent_notification.async_create(
            hass,
            "Session bridge address for the **HA Session Bridge** browser extension (keep it private):\n\n"
            f"`{webhook_url(hass, entry)}`\n\nIt is also shown under the integration's Configure.",
            title="PPC Energy – session bridge", notification_id=f"{DOMAIN}_bridge",
        )

    async def handle(hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        from .config_flow import validate_session  # avoid import cycle at load time

        if request.method == "GET":  # status for the browser: does Home Assistant need a session?
            # heartbeat: HA Session Bridge restarts the browser add-on when the extension goes quiet
            hass.data[f"{DOMAIN}_last_poll"] = time.monotonic()
            coord = getattr(entry, "runtime_data", None)
            ok = bool(coord is not None and coord.session_ok and not hass.data.get(f"{DOMAIN}_login_requested"))
            out = {}
            pending = hass.data.get(f"{DOMAIN}_fill")
            if pending and time.monotonic() - pending[0] > 300:
                hass.data.pop(f"{DOMAIN}_fill", None)
                hass.data[f"{DOMAIN}_fill_state"] = "expired"
                pending = None
            if pending:
                out["fill_pending"] = True
                if request.query.get("take_fill") == "1":
                    out["fill"] = hass.data.pop(f"{DOMAIN}_fill")[1]
                    hass.data[f"{DOMAIN}_fill_state"] = "filled"
            out["fill_state"] = hass.data.get(f"{DOMAIN}_fill_state")
            return web.json_response({**out, "ok": True, "portal": PORTAL_ID, "session_ok": ok,
                                      "login_needed": not ok, "login_url": LOGIN_URL})
        try:
            body = await request.json()
        except ValueError:
            return web.json_response({"ok": False, "error": "bad_request"}, status=400)
        if isinstance(body.get("fill"), dict):  # phone page -> extension (kept in memory, 2 min)
            f = body["fill"]
            user, pw = str(f.get("user") or "")[:200], str(f.get("password") or "")[:200]
            if not user or not pw:
                return web.json_response({"ok": False, "error": "empty"})
            hass.data[f"{DOMAIN}_fill"] = (time.monotonic(), {"user": user, "password": pw})
            hass.data[f"{DOMAIN}_fill_state"] = "pending"
            hass.data[f"{DOMAIN}_login_requested"] = True  # make sure the login page is open
            return web.json_response({"ok": True})
        cookies = cookie_header(body.get("cookies"))
        if not cookies:
            return web.json_response({"ok": False, "error": "no_cookies"}, status=400)
        known = entry.data.get(CONF_PAYMENT_CODE, "")
        errors, code = await validate_session(hass, cookies, known)
        if errors:
            return web.json_response({"ok": False, "error": next(iter(errors.values()))})
        if known and code != known:
            return web.json_response({"ok": False, "error": "other_account"})
        _LOGGER.info("PPC Energy: new myPPC session received from the browser bridge")
        hass.config_entries.async_update_entry(
            entry, title=f"PPC ({code})", unique_id=code,
            data={**entry.data, CONF_COOKIES: cookies, CONF_PAYMENT_CODE: code},
        )
        persistent_notification.async_dismiss(hass, f"{DOMAIN}_bridge")
        hass.data.pop(f"{DOMAIN}_login_requested", None)
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN):
            ctx = flow.get("context", {})
            if ctx.get("source") in ("reauth", "reconfigure") and ctx.get("entry_id") == entry.entry_id:
                hass.config_entries.flow.async_abort(flow["flow_id"])
        return web.json_response({"ok": True, "portal": PORTAL_ID, "account": code})

    webhook.async_register(hass, DOMAIN, "PPC Energy session bridge", entry.data[CONF_WEBHOOK_ID],
                           handle, allowed_methods=["GET", "POST"], local_only=False)
    entry.async_on_unload(lambda: webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID]))
