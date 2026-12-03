"""Read-only client for myPPC (PPC Energy Romania), using a session opened by the user.

Based on McG04/myppc-mcg-home-assistant (MIT): same backend ("BFF") calls and the same
accounting rules. Difference: the original logs in with a headless Chromium, which PPC's
Google reCAPTCHA v3 rejects. This client NEVER logs in and never tries to pass the bot check:
the user logs in in their own browser and pastes the request's Cookie header; when PPC ends
that session, Home Assistant asks for a new one.

  POST /bff/api/soap  {"method": <name>, "data": {...}}  headers TID/SID (public client id),
       TOUCHPOINT: web, X-XSRF-TOKEN (= XSRF-TOKEN cookie) -> {"success": bool, "data": {...}}
  ConsumptionLocationsAssociatedV2 {}                         -> Rows.Row[{paymentCode, consumptionLocations.Row[...]}]
  InvoicesListV4       {idConsumptionLocation}                -> Rows.Row[{idInvoiceBill, bill, date, maturity, amount, currentAmount, paymentCode}]
  PaymentsList         {idConsumptionLocation}                -> Rows.Row[{date, total, mode}]
  OnlinePaymentsListV2 {}                                     -> Rows.Row[{documentList.Row[{documentId, maturity, balance, de_platit, paymentCode}]}]
  BalanceFromPaymentCode {paymentCode}                        -> {balance}   (positive = to pay, negative = credit)
  IndexHistoryV2       {idConsumptionLocation}                -> Rows.Row[{period "dd.mm.yyyy-dd.mm.yyyy", oldIndex "12827/citit", newIndex, quantity, um, meter, dial}]
  CompareConsumptionV2 {idConsumptionLocation}                -> Rows.Row[{year, month, quantity, um}]   (monthly kWh)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import logging
import re
from typing import Any

import aiohttp
from yarl import URL

from .const import CLIENT_UUID, ENDPOINT, ROOT

_LOGGER = logging.getLogger(__name__)
READ_METHODS = {"ConsumptionLocationsAssociatedV2", "InvoicesListV4", "PaymentsList",
                "OnlinePaymentsListV2", "BalanceFromPaymentCode", "IndexHistoryV2", "CompareConsumptionV2",
                "GetProfileAccountV1"}  # profile: only used to confirm a logout
_AUTH_WORDS = re.compile(r"auth|login|session|sesiun|token|unauthor|neautent|expir", re.I)


class PpcError(Exception):
    """Network or unexpected payload."""


class PpcSessionExpired(PpcError):
    """PPC no longer accepts the session: log in again in the browser."""


def parse_cookies(text: str) -> dict[str, str]:
    text = text.strip()
    if text.lower().startswith("cookie:"):
        text = text[7:]
    out: dict[str, str] = {}
    for part in text.replace("\n", ";").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def money(value: Any) -> Decimal:
    s = re.sub(r"\s|Lei|lei|RON", "", str(value)).replace("−", "-")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation as err:
        raise PpcError(f"unrecognised amount {value!r}") from err


def rows(data: Any) -> list[dict]:
    if not isinstance(data, dict):
        return []
    value = (data.get("Rows") or {}).get("Row", [])
    return value if isinstance(value, list) else [value] if isinstance(value, dict) else []


def _sub_rows(container: Any) -> list[dict]:
    value = (container or {}).get("Row", []) if isinstance(container, dict) else []
    return value if isinstance(value, list) else [value] if isinstance(value, dict) else []


def iso_day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return datetime.strptime(str(value)[:10], "%d.%m.%Y").date()
        except ValueError:
            return None


@dataclass
class Invoice:
    id: str
    number: str
    issued: date | None
    due: date | None
    amount: float
    amount_at_issue: float
    remaining: float

    @property
    def unpaid(self) -> bool:
        return self.remaining > 0.005

    def as_dict(self) -> dict[str, Any]:
        return {"number": self.number, "date": self.issued.isoformat() if self.issued else None,
                "due_date": self.due.isoformat() if self.due else None, "amount": self.amount,
                "amount_at_issue": self.amount_at_issue, "remaining": self.remaining, "unpaid": self.unpaid}


@dataclass
class Payment:
    date: date | None
    amount: float
    method: str

    @property
    def key(self) -> str:
        return f"{self.date}|{self.amount}|{self.method}"

    def as_dict(self) -> dict[str, Any]:
        return {"date": self.date.isoformat() if self.date else None, "amount": self.amount, "method": self.method}


@dataclass
class Reading:
    start: date | None
    end: date | None
    old: float | None
    new: float | None
    kwh: float
    kind: str
    meter: str

    def as_dict(self) -> dict[str, Any]:
        return {"start": self.start.isoformat() if self.start else None, "end": self.end.isoformat() if self.end else None,
                "index_old": self.old, "index_new": self.new, "consumption": self.kwh, "type": self.kind}


def _index(v: Any) -> tuple[float | None, str]:
    """'12827/citit' -> (12827.0, 'citit')."""
    txt = str(v or "")
    num, _, kind = txt.partition("/")
    try:
        return float(num.replace(",", ".")), kind
    except ValueError:
        return None, kind


@dataclass
class PpcData:
    payment_code: str = ""
    location: dict[str, Any] = field(default_factory=dict)
    balance: float = 0.0
    invoices: list[Invoice] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    readings: list[Reading] = field(default_factory=list)
    monthly: list[dict[str, Any]] = field(default_factory=list)  # [{year, month, kwh}] oldest first
    meter: str | None = None

    @property
    def meter_index(self) -> float | None:
        r = [x for x in self.readings if x.new is not None and x.end]
        return max(r, key=lambda x: x.end).new if r else None

    @property
    def last_reading(self) -> date | None:
        r = [x.end for x in self.readings if x.end]
        return max(r) if r else None

    def kwh_in_year(self, year: int) -> float | None:
        vals = [m["kwh"] for m in self.monthly if m["year"] == year]
        return round(sum(vals), 1) if vals else None

    @property
    def amount_due(self) -> float:
        return round(max(self.balance, 0.0), 2)

    @property
    def credit(self) -> float:
        return round(max(-self.balance, 0.0), 2)

    @property
    def sorted_invoices(self) -> list[Invoice]:
        return sorted(self.invoices, key=lambda i: (i.issued or date.min, i.id), reverse=True)

    @property
    def latest(self) -> Invoice | None:
        inv = self.sorted_invoices
        return inv[0] if inv else None

    @property
    def unpaid(self) -> list[Invoice]:
        return [i for i in self.invoices if i.unpaid]

    @property
    def next_due(self) -> date | None:
        d = [i.due for i in self.unpaid if i.due]
        return min(d) if d else None

    @property
    def last_payment(self) -> Payment | None:
        d = [p for p in self.payments if p.date]
        return max(d, key=lambda p: p.date) if d else None

    def paid_in_year(self, year: int) -> float:
        return round(sum(p.amount for p in self.payments if p.date and p.date.year == year), 2)

    def invoiced_in_year(self, year: int) -> float:
        return round(sum(i.amount for i in self.invoices if i.issued and i.issued.year == year), 2)


class PpcClient:
    """Uses the browser's session cookies. Never logs in."""

    def __init__(self, session: aiohttp.ClientSession, cookies: str, payment_code: str = "") -> None:
        self._session = session
        self.payment_code = (payment_code or "").strip()
        self.location_id: Any = None
        self.set_cookies(cookies)

    def set_cookies(self, cookies: str) -> None:
        self._session.cookie_jar.update_cookies(parse_cookies(cookies), URL(ROOT + "/"))

    def _xsrf(self) -> str | None:
        for c in self._session.cookie_jar.filter_cookies(URL(ROOT + "/")).values():
            if c.key == "XSRF-TOKEN":
                return c.value
        return None

    async def logged_in(self) -> bool:
        """Second opinion after a generic error: the profile only answers a logged-in user.
        (An expired myPPC token now comes back as a bare 'HTTP 400 Error http status codes'.)"""
        try:
            await self.call("GetProfileAccountV1", {"country": "RO"})
            _LOGGER.info("myPPC profile check: answered (session works)")
            return True
        except PpcSessionExpired as err:
            _LOGGER.info("myPPC profile check: %s", err)
            return False
        except PpcError as err:
            _LOGGER.info("myPPC profile check: %s", err)
            return "HTTP 400" not in str(err)

    async def call(self, method: str, data: dict[str, Any]) -> dict[str, Any]:
        if method not in READ_METHODS:
            raise PpcError("method not allowed (read-only client)")
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/plain, */*",
                   "Origin": ROOT, "Referer": ROOT + "/", "TID": CLIENT_UUID, "SID": CLIENT_UUID,
                   "TOUCHPOINT": "web"}
        if xsrf := self._xsrf():
            headers["X-XSRF-TOKEN"] = xsrf
        try:
            async with self._session.post(ENDPOINT, json={"method": method, "data": data}, headers=headers,
                                          allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 401, 403, 419, 440):
                    raise PpcSessionExpired(f"{method}: HTTP {resp.status}")
                body = await resp.json(content_type=None)
                if resp.status >= 400:
                    text = str((body or {}).get("error") or (body or {}).get("message") or "") if isinstance(body, dict) else ""
                    # Without a logged-in session PPC treats the call as anonymous and asks for
                    # a reCAPTCHA token: that means "not logged in", never something to solve.
                    if resp.status == 400 and (_AUTH_WORDS.search(text) or "captcha" in text.lower()):
                        raise PpcSessionExpired(f"{method}: {text}")
                    raise PpcError(f"{method}: HTTP {resp.status} {text}")
        except PpcError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise PpcError(f"{method}: {err}") from err
        if not isinstance(body, dict):
            raise PpcError(f"{method}: unexpected payload")
        if not body.get("success") or not isinstance(body.get("data"), dict):
            text = str(body.get("message") or body.get("error") or body.get("errors") or "")
            if _AUTH_WORDS.search(text) or not text:
                raise PpcSessionExpired(f"{method}: {text or 'refused'}")
            raise PpcError(f"{method}: {text}")
        return body["data"]

    async def _optional(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Consumption extras must never break the read (session errors still propagate)."""
        try:
            return await self.call(method, params)
        except PpcSessionExpired:
            raise
        except PpcError as err:
            _LOGGER.debug("PPC %s failed: %s", method, err)
            return {}

    async def locations(self) -> list[dict[str, Any]]:
        out = []
        for group in rows(await self.call("ConsumptionLocationsAssociatedV2", {})):
            for loc in _sub_rows(group.get("consumptionLocations")):
                out.append({**loc, "paymentCode": str(group.get("paymentCode"))})
        return out

    async def _select(self) -> dict[str, Any]:
        locs = await self.locations()
        sel = [p for p in locs if not self.payment_code or p["paymentCode"] == self.payment_code]
        ids = {str(p.get("idConsumptionLocation")) for p in sel}
        if len(ids) != 1:
            raise PpcError("set a payment code that identifies exactly one consumption location"
                           f" (found {len(ids)})")
        loc = sel[0]
        self.payment_code = loc["paymentCode"]
        self.location_id = loc.get("idConsumptionLocation")
        return loc

    async def balance(self) -> float:
        """Signed balance; also the keep-alive call."""
        if not self.payment_code:
            await self._select()
        data = await self.call("BalanceFromPaymentCode", {"paymentCode": self.payment_code})
        if "balance" not in data:
            raise PpcError("no balance in answer")  # never turn a missing balance into 0
        return float(money(data["balance"]))

    async def fetch(self) -> PpcData:
        loc = await self._select()
        code = self.payment_code
        params = {"idConsumptionLocation": self.location_id}
        invoices = await self.call("InvoicesListV4", params)
        payments = await self.call("PaymentsList", params)
        outstanding = await self.call("OnlinePaymentsListV2", {})
        data = PpcData(payment_code=code, balance=await self.balance())
        data.location = {k: v for k, v in loc.items() if isinstance(v, (str, int, float)) and v is not None}

        due: dict[tuple[str, Any], Decimal] = {}
        for group in rows(outstanding):
            for doc in _sub_rows(group.get("documentList")):
                if str(doc.get("paymentCode")) == code and doc.get("de_platit") is True:
                    due[(str(doc.get("documentId")), iso_day(doc.get("maturity")))] = money(doc.get("balance"))
        for r in rows(invoices):
            if str(r.get("paymentCode")) != code:
                continue
            ident, maturity = str(r.get("idInvoiceBill")), iso_day(r.get("maturity"))
            data.invoices.append(Invoice(
                id=f"{ident}|{maturity}|{r.get('tip_document', '')}", number=str(r.get("bill") or ident),
                issued=iso_day(r.get("date")), due=maturity, amount=float(money(r.get("currentAmount"))),
                amount_at_issue=float(money(r.get("amount"))),
                remaining=float(due.get((ident, maturity), Decimal("0"))),
            ))
        for r in rows(await self._optional("IndexHistoryV2", params)):
            a, _, b = str(r.get("period") or "").partition("-")
            old, _k = _index(r.get("oldIndex"))
            new, kind = _index(r.get("newIndex"))
            try:
                kwh = float(str(r.get("quantity") or 0).replace(",", "."))
            except ValueError:
                kwh = 0.0
            data.readings.append(Reading(start=iso_day(a.strip()), end=iso_day(b.strip()), old=old, new=new,
                                         kwh=kwh, kind=kind, meter=str(r.get("meter") or "")))
        if data.readings:
            data.meter = data.readings[0].meter or None
        for r in rows(await self._optional("CompareConsumptionV2", params)):
            try:
                data.monthly.append({"year": int(r.get("year")), "month": int(r.get("month")),
                                     "kwh": float(str(r.get("quantity") or 0).replace(",", "."))})
            except (TypeError, ValueError):
                continue
        data.monthly.sort(key=lambda m: (m["year"], m["month"]))
        for r in rows(payments):
            method = {"Ordin de plata": "OP", "Plata online": "online"}.get(r.get("mode"), str(r.get("mode") or ""))
            data.payments.append(Payment(date=iso_day(r.get("date")), amount=float(money(r.get("total"))),
                                         method=method))
        return data
