"""Keeps a borrowed portal session going for as long as the portal allows.

* Saves the cookies the portal REFRESHES during use (Set-Cookie) to its own store
  (.storage/<domain>.<entry>.session), so a Home Assistant restart continues with the current
  cookies instead of the ones captured at login. Kept apart from the config entry on purpose:
  any entry update reloads the integration. The cookies the browser extension hands over win
  as soon as they are newer (compared by a hash of entry.data[...]).
* Records how long each session lasted and why it ended (log line at INFO + attributes on
  the session binary_sensor: session_started, last_session_minutes, last_session_end,
  last_end_reason).
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import logging
from typing import Any, Callable

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)


def _hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:16]


class SessionKeeper:
    def __init__(self, hass: HomeAssistant, domain: str, entry, data_key: str, host: str,
                 label: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{domain}.{entry.entry_id}.session")
        self._entry, self._key, self._host, self._label = entry, data_key, host, label
        self._saved_cookies: str | None = None
        self.started: datetime | None = None
        self.last_minutes: int | None = None
        self.last_end: datetime | None = None
        self.last_reason: str | None = None

    # ---- cookies -----------------------------------------------------------------------
    def _jar_cookies(self, jar) -> str:
        found: dict[str, str] = {}
        for morsel in jar:
            domain = (morsel["domain"] or "").lstrip(".")
            if not domain or self._host == domain or self._host.endswith("." + domain):
                found[morsel.key] = morsel.value
        return "; ".join(f"{k}={v}" for k, v in found.items())

    async def restore(self, jar, apply: Callable[[str], None]) -> None:
        raw = await self._store.async_load() or {}
        for k in ("last_minutes", "last_reason"):
            setattr(self, k, raw.get(k))
        for k in ("started", "last_end"):
            setattr(self, k, dt_util.parse_datetime(raw[k]) if raw.get(k) else None)
        if raw.get("cookies") and raw.get("base") == _hash(self._entry.data.get(self._key)):
            apply(raw["cookies"])  # refreshed cookies from the last run of THIS session
            self._saved_cookies = raw["cookies"]
            _LOGGER.debug("%s: restored refreshed session cookies", self._label)
        elif raw.get("base") != _hash(self._entry.data.get(self._key)):
            self.started = None  # a new session came from the browser

    async def save(self, jar) -> None:
        cookies = self._jar_cookies(jar)
        if cookies and cookies != self._saved_cookies:
            self._saved_cookies = cookies
            await self._write(cookies)

    async def _write(self, cookies: str | None = None) -> None:
        await self._store.async_save({
            "base": _hash(self._entry.data.get(self._key)),
            "cookies": cookies if cookies is not None else self._saved_cookies,
            "started": self.started.isoformat() if self.started else None,
            "last_end": self.last_end.isoformat() if self.last_end else None,
            "last_minutes": self.last_minutes, "last_reason": self.last_reason,
        })

    # ---- session timing ----------------------------------------------------------------
    async def alive(self) -> None:
        if self.started is None:
            self.started = dt_util.utcnow()
            await self._write()

    async def ended(self, reason: str) -> None:
        if self.started is None:  # never seen alive (e.g. already dead at startup): keep the record
            _LOGGER.debug("%s session not usable (%s)", self._label, reason)
            return
        now = dt_util.utcnow()
        self.last_end, self.last_reason = now, reason
        self.last_minutes = int((now - self.started).total_seconds() // 60) if self.started else None
        _LOGGER.info("%s session ended after %s min (%s)", self._label,
                     self.last_minutes if self.last_minutes is not None else "?", reason)
        self.started = None
        await self._write()

    def attributes(self) -> dict[str, Any]:
        return {
            "session_started": self.started.isoformat() if self.started else None,
            "last_session_minutes": self.last_minutes,
            "last_session_end": self.last_end.isoformat() if self.last_end else None,
            "last_end_reason": self.last_reason,
        }
