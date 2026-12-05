# PPC Energy (myPPC) for Home Assistant

Balance, amount to pay, due date, invoices and payments from **myPPC** (PPC Energie România),
with a link straight to the payment page. Read-only: it never pays.

## Install
**Settings → Marketplace → Add from link** → paste `https://github.com/mbaciu/ha-ppc-energy` → install → restart
Home Assistant. (Before Home Assistant 2026.12: HACS → ⋮ → Custom repositories, type *Integration*.)
Then add **PPC Energy** under Settings → Devices & services and follow the sign-in steps below.
Updates appear in the Marketplace with their release notes.

## Signing in: you log in, Home Assistant does the rest

myPPC's login is protected by Google reCAPTCHA, so this integration **never logs in by itself
and never tries to get past the check**. Instead it reuses a session that **you** open:

**Recommended — the Home Assistant browser (works from your phone, nothing to install on it)**

1. Add the app repository **https://github.com/alexbelgium/hassio-addons** under Settings →
   Apps → Install app → ⋮ → Repositories, and install the **chromium** app (an add-on before 2026.12). It runs a
   normal desktop Chromium inside Home Assistant, opened from the sidebar (Ingress).
   Turn its published ports (3000/3001) off in the app's Network settings: through
   Ingress it is protected by your Home Assistant login, on those ports it is not.
2. Install [HA Session Bridge](https://github.com/mbaciu/ha-session-bridge-extension) (Settings →
   Marketplace → Add from link) and add it under Settings → Devices & services. It installs the
   browser extension into the chromium app and configures it for this integration by itself.
3. When a read is due, the integration fires `ppc_energy_session_expired`; the extension sees
   that the integration needs a session and opens the portal's login page in that browser by
   itself. You open **chromium** from the sidebar (or the notification), log in, done: the
   extension hands the session over and closes the tab. On a phone use the fill page below.

**From a phone** (the Home Assistant browser is a picture streamed by Selkies, so the phone's
keyboard, password manager and clipboard don't reach it):

- **Fill page (recommended).** The login notification's **Completează login** button (and the
  event's `fill_url`) opens a small Home Assistant page with two native fields, so your phone's
  password manager autofill or a normal paste works there. **Send** hands the two values to the
  extension (kept only in Home Assistant's memory, 2 minutes, handed out once, never written to
  disk); the extension fills the portal's login form in the Home Assistant browser and opens it if
  needed. It never submits: you open the browser and tap the portal's login button yourself.
  The page is reachable only through that signed link (valid 2 h) (an absolute link: the Android app opens it in the phone's
  browser, where the password manager works; a relative /api link does not load in the app).
  Its "Open the Home Assistant browser" link defaults to `/app/db21ed7f_chromium` (the
  alexbelgium app's usual sidebar path); change it under Configure → *Home Assistant browser page*.
- **Paste button.** On the portal login pages the extension shows **📋 Paste**: tap a field, tap
  Paste, and the Home Assistant browser's clipboard is inserted. Note that only text copied *inside*
  Home Assistant (or put in Selkies' side panel → Clipboard) is there - other phone apps don't share
  their clipboard with it, which is why the fill page exists.
- The Home Assistant browser does not save the password (it is filled, not typed, and it is a
  separate Chromium without your Google passwords); your phone's password manager does that job.

**Reconnect now:** action `ppc_energy.request_login` asks for a fresh session immediately (sends the
notification with the fill link and makes the extension open the login page).

### Login notification with quiet hours (example)

The integration only fires `ppc_energy_session_expired`; the phone notification is your own automation.
A read can become due right after midnight, so this example notifies only between 11:00 and 21:00.
A request at night is dropped, and at 11:00 the automation calls `ppc_energy.request_login` if the session
is still off and a read is due. That fires the event again with a fresh fill link, because the
link from the night expires after 2 h. A manual "Reconnect now" (`read_due: requested`) gets
through at any hour. Change `notify.mobile_app_your_phone` and the session sensor's entity id
(Settings → Entities) to match your setup.

```yaml
alias: PPC login needed
mode: queued
triggers:
  - trigger: event
    event_type: ppc_energy_session_expired
    id: event
  - trigger: time
    at: "11:00:00"
    id: morning
actions:
  - if:
      - condition: trigger
        id: morning
    then:
      - if:
          - condition: state
            entity_id: binary_sensor.ppc_energy_myppc_session
            state: "off"
          - condition: template
            value_template: >-
              {{ (state_attr('binary_sensor.ppc_energy_myppc_session', 'next_read_due') or '9999')
                 <= now().date().isoformat() }}
        then:
          - action: ppc_energy.request_login
      - stop: Morning check done
  - condition: or
    conditions:
      - condition: time
        after: "11:00:00"
        before: "21:00:00"
      - condition: template
        value_template: "{{ trigger.event.data.read_due == 'requested' }}"
  - action: notify.mobile_app_your_phone
    data:
      title: "PPC: log in for the read"
      message: A read is due and the portal session has ended.
      data:
        tag: ppc_energy_session_expired
        clickAction: "{{ trigger.event.data.fill_url or '/app/db21ed7f_chromium' }}"
        actions:
          - action: URI
            title: Fill login
            uri: "{{ trigger.event.data.fill_url or '/app/db21ed7f_chromium' }}"
          - action: URI
            title: Open the HA browser
            uri: /app/db21ed7f_chromium
```

**Alternatives:** the same extension in your desktop Chrome/Edge/Firefox (Options page instead
of `config.js`), or paste the whole `Cookie` request header into Configure → Reconfigure.

**When does it ask?** Never just because a session ended. Data is cached; while a session works
it is kept alive and read every 3 h; once it ends Home Assistant goes quiet and only asks when a
read is actually useful: the day after the next invoice usually arrives (median of your past
issue days) or the day after the due date of an unpaid invoice.

myPPC logs an idle page out after 10 minutes; the extension closes the tab right after the hand-over.

## Entities

Balance (positive = to pay, negative = credit), Amount to pay, Next due date, Latest invoice,
Last payment, Paid this year, Payment code (diagnostic); binary sensors Payment due, Payment
overdue, myPPC session. Events: `ppc_energy_new_invoice`, `ppc_energy_new_payment`.
The portal only shows recent entries, so older invoices/payments are kept locally.

## Credits

Based on [McG04/myppc-mcg-home-assistant](https://github.com/McG04/myppc-mcg-home-assistant)
(MIT, © 2026 Călin Mihai): the myPPC backend calls and accounting rules come from it. This fork
replaces the headless-Chromium login with the browser-session approach above and drops the
Selenium dependency.

## Dashboard
Ready-made cards (an agenda of due dates and one utility card per provider) are in
[mbaciu/ha-bills-cards](https://github.com/mbaciu/ha-bills-cards).
