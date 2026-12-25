# Settings

Last updated: 25 December 2026

## business.yaml

One file in the admin's profile folder describes the business. `business.example.yaml` is a filled-in example with comments. Restart the gateway and the leads page after a change.

A missing owner, a wrong type or an unknown time zone stops the admin, and the log names the key. Unknown keys and odd values only give a warning. `python tools/check.py --hermes-home PATH` shows both.

| Key | What it is for | Without it |
|---|---|---|
| `owners` | Name and phone of each owner. They get the notices and can test with `/admin` | Required |
| `bot_phone` | The bot's own number | Its self-chat counts as a customer |
| `admin_name`, `brand`, `offer` | How the admin is called, where it is from, and the short label in notices | "Admin", empty, the brand |
| `customer_word` | What notices call the person: "calon pembeli", "pelanggan" | "calon" |
| `country_code` | The prefix that marks a phone number | `62` |
| `business_phone` | The number given to a stranger who reaches the owners' profile | `bot_phone` |
| `timezone`, `timezone_label` | The clock for "tomorrow", nights and follow-ups | `Asia/Jakarta`, `WIB` |
| `page_url` | Address of the leads page. Notices link to it | No links |
| `bridge_url` | Hermes' WhatsApp bridge | `http://127.0.0.1:3000/send` |
| `models` | `admin` writes, `helper` sorts, `admin_effort` goes from low to max | Sonnet 5.5, Haiku 5.5, low |
| `prices`, `idr_per_usd` | For the cost shown on the page, per million tokens | Prices of November 2026, 16500 |
| `human_delay` | Wait like a person before the first bubble | `true` |
| `funnel` | What cold, warm and hot mean in your business | A general description |
| `deal` | When a deal is ready, and the facts to put in that notice | A general description |
| `follow_up` | Texts for when writing a personal follow-up fails | A general text |
| `calendars` | Name and iCal address (https) of other booking calendars | None |
| `peak_calendar` | Long weekends and holidays in Indonesia | Off |
| `page` | Name, place, price and link shown on the page | Empty |

## The leads page

```powershell
python web/server.py [--host 127.0.0.1] [--port 8750] [--allow-host NAME]
```

| Variable | What it does |
|---|---|
| `WA_ADMIN_HOME` | The admin's profile folder. Default: `profiles/admin` in the Hermes folder |
| `WA_ADMIN_TOKEN` | Asks for this token first, 16 characters or more. Required with any `--host` other than this PC |
| `WA_ADMIN_HOSTS` | More host names to answer to, separated by commas. `page_url` is included already |

## Hermes and the simulator

| Variable | What it does |
|---|---|
| `WA_ADMIN_PROFILE` | The admin's profile, when it isn't called `admin` |
| `HERMES_HOME` | The Hermes folder, when it isn't in the usual place |
| `SIM_SCENARIOS` | `scenarios_rental`, `scenarios_seller`, `scenarios_cs` or a file of your own |
| `SIM_MODEL`, `SIM_PROSPECT_MODEL`, `SIM_EFFORT` | The admin's model, the customers' model and the admin's effort in a simulation |

## Fixed values

These are constants at the top of the plugin's files.

| Value | Where |
|---|---|
| 15 messages in 10 minutes or 80 in a day is a flood; 3000 characters is too long | `guard.py` |
| Second strike blocks, for 24 hours | `guard.py` |
| Sorted after 90 quiet seconds | `reply.py` |
| Follow-ups between 08:00 and 21:00 | `followups.py` |
| Calendars read every 30 minutes, at most 2 MB each | `followups.py`, `bookings.py` |
