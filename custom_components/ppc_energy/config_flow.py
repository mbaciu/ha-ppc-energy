"""Config flow: cookies of a myPPC session the user opened in the browser (+ optional payment code).

No username/password on purpose: PPC's login is behind Google reCAPTCHA, which only the
user passes. Nothing here logs in or works around it.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aiohttp import CookieJar
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import PpcClient, PpcError, PpcSessionExpired, parse_cookies
from .const import CONF_BASE_URL, CONF_COOKIES, CONF_PAYMENT_CODE, DOMAIN, LOGIN_URL

PLACEHOLDERS = {"portal": LOGIN_URL}


async def validate_session(hass, cookies: str, code: str) -> tuple[dict[str, str], str | None]:
    if not parse_cookies(cookies):
        return {CONF_COOKIES: "cookies_format"}, None
    session = async_create_clientsession(hass, auto_cleanup=False, cookie_jar=CookieJar())
    client = PpcClient(session, cookies, code)
    try:
        await client.balance()
    except PpcSessionExpired:
        return {CONF_COOKIES: "session_invalid"}, None
    except PpcError as err:
        return ({CONF_PAYMENT_CODE: "payment_code"} if "payment code" in str(err) else {"base": "cannot_connect"}), None
    finally:
        await session.close()
    return {}, client.payment_code


class PpcConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PpcOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cookies = (user_input.get(CONF_COOKIES) or "").strip()
            if not cookies:  # wait for the browser extension to deliver the session
                return self.async_create_entry(title="PPC (waiting for the browser session)",
                                               data={CONF_PAYMENT_CODE: (user_input.get(CONF_PAYMENT_CODE) or "").strip()})
            errors, code = await validate_session(self.hass, cookies, user_input.get(CONF_PAYMENT_CODE, ""))
            if not errors:
                await self.async_set_unique_id(code)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=f"PPC ({code})",
                                               data={CONF_COOKIES: cookies, CONF_PAYMENT_CODE: code})
        return self.async_show_form(
            step_id="user", errors=errors, description_placeholders=PLACEHOLDERS,
            data_schema=vol.Schema({vol.Optional(CONF_COOKIES): str, vol.Optional(CONF_PAYMENT_CODE): str}),
        )

    async def _cookies_step(self, step_id: str, entry, user_input) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cookies = user_input[CONF_COOKIES].strip()
            errors, _ = await validate_session(self.hass, cookies, entry.data.get(CONF_PAYMENT_CODE, ""))
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_COOKIES: cookies})
        return self.async_show_form(step_id=step_id, errors=errors, description_placeholders=PLACEHOLDERS,
                                    data_schema=vol.Schema({vol.Required(CONF_COOKIES): str}))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._cookies_step("reconfigure", self._get_reconfigure_entry(), user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._cookies_step("reauth_confirm", self._get_reauth_entry(), user_input)


class PpcOptionsFlow(OptionsFlow):
    """Shows the session-bridge address; base URL for links."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        from .bridge import webhook_url

        if user_input is not None:
            url = (user_input.get(CONF_BASE_URL) or "").strip().rstrip("/")
            panel = (user_input.get("browser_panel") or "").strip()
            return self.async_create_entry(data={**({CONF_BASE_URL: url} if url else {}),
                                                 **({"browser_panel": panel} if panel else {})})
        current = self.config_entry.options.get(CONF_BASE_URL, "")
        return self.async_show_form(
            step_id="init", description_placeholders={"bridge_url": webhook_url(self.hass, self.config_entry)},
            data_schema=vol.Schema({
                vol.Optional(CONF_BASE_URL, description={"suggested_value": current}): str,
                vol.Optional("browser_panel", description={
                    "suggested_value": self.config_entry.options.get("browser_panel", "")}): str,
            }),
        )
