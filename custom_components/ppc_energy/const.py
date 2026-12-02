"""Constants for PPC Energy (myPPC)."""
from datetime import timedelta

DOMAIN = "ppc_energy"
ROOT = "https://myppc.ppcenergy.ro"
ENDPOINT = f"{ROOT}/bff/api/soap"
# Public client routing value shipped in the portal JS, not a credential
# (from McG04/myppc-mcg-home-assistant).
CLIENT_UUID = "e59080c8-7aa0-11f1-ab07-0242ac120002"
PAY_URL = f"{ROOT}/facturi-si-plati"
PORTAL_URL = f"{ROOT}/acasa"
LOGIN_URL = f"{ROOT}/autentificare"
CURRENCY = "RON"

CONF_COOKIES = "cookies"
CONF_PAYMENT_CODE = "payment_code"
CONF_BASE_URL = "link_base_url"
CONF_WEBHOOK_ID = "webhook_id"

# A light call every 10 min keeps the borrowed browser session alive; full read every 3 h.
KEEPALIVE_INTERVAL = timedelta(minutes=10)
FULL_REFRESH = timedelta(hours=3)

EVENT_NEW_INVOICE = "ppc_energy_new_invoice"
EVENT_NEW_PAYMENT = "ppc_energy_new_payment"
EVENT_SESSION_EXPIRED = "ppc_energy_session_expired"
