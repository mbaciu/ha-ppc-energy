"""Phone-friendly "fill the login" page for the session bridge.

A plain HTML page with two native fields (so the phone's password manager / paste work), opened
from the login notification through a signed link. Submitting posts the two values to this
integration's bridge webhook; the HA Session Bridge extension in the Home Assistant browser
picks them up (once, within 2 minutes) and fills the portal's login form. It never submits the
form: the user taps the portal's own login button. Nothing is stored on disk.
"""
from __future__ import annotations

from datetime import timedelta
import html

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path

FILL_TTL = timedelta(hours=2)  # validity of the signed page link; sent details expire after 5 min
# Default sidebar path of the alexbelgium "chromium" add-on; override with the integration
# option `browser_panel` (Configure) if your add-on slug differs.
BROWSER_PANEL = "/app/db21ed7f_chromium"
CONF_BROWSER_PANEL = "browser_panel"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>
body{{font:16px system-ui,sans-serif;margin:0;background:#0f1215;color:#eceef2;display:flex;justify-content:center}}
main{{width:100%;max-width:420px;padding:28px 18px}}h1{{font-size:22px;margin:0 0 6px}}p{{color:#a3a9b4;margin:0 0 20px;line-height:1.4}}
label{{display:block;font-size:14px;color:#a3a9b4;margin:14px 0 6px}}
input{{width:100%;box-sizing:border-box;font:16px system-ui;padding:13px 12px;border-radius:12px;border:1px solid #34414a;background:#171b20;color:#eceef2}}
button,a.b{{display:block;width:100%;box-sizing:border-box;margin-top:22px;padding:14px;border:0;border-radius:12px;background:#5fd3c6;color:#062320;font:700 16px system-ui;text-align:center;text-decoration:none}}
a.b.alt{{background:#1f242a;color:#eceef2;border:1px solid #34414a;margin-top:12px}}#st{{margin-top:16px;color:#7fd99c;min-height:1.4em}}
@media(prefers-color-scheme:light){{body{{background:#eef2f3;color:#151a1e}}input{{background:#fff;color:#151a1e;border-color:#cfd8dc}}a.b.alt{{background:#fff;color:#151a1e;border-color:#cfd8dc}}}}
</style></head><body><main>
<h1>{title}</h1>
<p>Fill in (or let your password manager fill) and tap Send. The login form in the Home Assistant
browser gets filled and the Home Assistant app opens on it: tap the portal's login button there.</p>
<form id="f" autocomplete="on">
<label for="u">{user_label}</label><input id="u" name="username" autocomplete="username" inputmode="email" required>
<label for="p">Password / Parola</label><input id="p" name="password" type="password" autocomplete="current-password" required>
<button type="submit">Send to the Home Assistant browser</button></form>
<div id="st"></div>
<a class="b alt" id="open" href="{panel}" target="_top">Open the Home Assistant browser</a>
<script>
const PANEL = {panel_js};
const isAndroid = /Android/i.test(navigator.userAgent);
function openBrowser() {{
  // Android: jump straight into the Home Assistant app at the browser page
  window.location.href = isAndroid ? 'homeassistant://navigate' + PANEL : PANEL;
}}
document.getElementById('open').addEventListener('click', (e) => {{ e.preventDefault(); openBrowser(); }});
document.getElementById('f').addEventListener('submit', async (e) => {{
  e.preventDefault();
  const st = document.getElementById('st');
  st.textContent = 'Sending…';
  try {{
    const r = await fetch({hook}, {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify({{fill: {{user: document.getElementById('u').value, password: document.getElementById('p').value}}}})}});
    const j = await r.json();
    if (!j.ok) {{ st.textContent = 'Error: ' + (j.error || r.status); return; }}
    document.getElementById('p').value = '';
    // follow the hand-over: browser picks the details up -> you tap Login -> session arrives
    const t0 = Date.now();
    let opened = false;
    const step = async () => {{
      let s = {{}};
      try {{ s = await (await fetch({hook})).json(); }} catch (e) {{}}
      if (s.fill_pending) st.textContent = '⏳ Sent. Waiting for the Home Assistant browser to pick it up…';
      else if (s.fill_state === 'expired') {{ st.textContent = '⚠ The Home Assistant browser did not pick it up within 5 minutes. Open it (it may need a moment to start) and send again.'; return; }}
      else if (!s.session_ok) {{
        st.textContent = '✓ Login form filled – opening the Home Assistant browser… tap the login button there.';
        if (!opened) {{ opened = true; openBrowser(); }}
      }}
      else {{ st.textContent = '✅ Connected – Home Assistant has the new session and is reading your account.'; return; }}
      if (Date.now() - t0 < 300000) setTimeout(step, 2000);
      else st.textContent += ' (stopped watching after 5 min)';
    }};
    step();
  }} catch (err) {{ st.textContent = 'Error: ' + err; }}
}});
</script></main></body></html>"""


def fill_path(domain: str, entry_id: str) -> str:
    return f"/api/{domain}/fill/{entry_id}"


def signed_fill_url(hass, domain: str, entry_id: str, base: str) -> str:
    return base + async_sign_path(hass, fill_path(domain, entry_id), FILL_TTL, use_content_user=True)


class FillView(HomeAssistantView):
    requires_auth = True

    def __init__(self, domain: str, title: str, user_label: str, webhook_for_entry) -> None:
        self.url = f"/api/{domain}/fill/{{entry_id}}"
        self.name = f"api:{domain}:fill"
        self._title, self._user_label, self._webhook_for_entry = title, user_label, webhook_for_entry

    async def get(self, request: web.Request, entry_id: str) -> web.Response:
        hass = request.app["hass"]
        hook = self._webhook_for_entry(hass, entry_id)
        entry = hass.config_entries.async_get_entry(entry_id)
        panel = (entry.options.get(CONF_BROWSER_PANEL) if entry else None) or BROWSER_PANEL
        if not hook:
            return web.Response(status=404)
        body = PAGE.format(title=html.escape(self._title), user_label=html.escape(self._user_label),
                           hook=repr(f"/api/webhook/{hook}"), panel=html.escape(panel), panel_js=repr(panel))
        return web.Response(text=body, content_type="text/html",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
