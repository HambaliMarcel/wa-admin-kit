# wa-admin-kit

An admin for your business WhatsApp that chats like a person, day and night. It knows your prices and house rules, negotiates only as far as you allow, and tells you which chats are worth your time.

![The leads page: chats on the left, one conversation, and what is known about the customer](docs/images/leads-page.png)

- **Answers every stranger.** Short bubbles, typing pauses and the customer's own language. What it doesn't know, it checks with you.
- **Sorts the chats.** Cold, warm or hot, with what they need, when and for how many people. You get a WhatsApp message when a chat turns serious or someone is ready to pay.
- **Comes back to people.** Open questions are followed up the next morning, silent chats after a day.
- **Steps aside.** Take over a chat, leave it an instruction or switch the admin off, from your laptop or your phone.
- **Knows your calendar.** Airbnb, Booking.com and your own bookings in one place, so it knows which nights are taken.
- **Keeps the junk out.** Spam, floods and attempts to give it new orders are stopped before they cost anything.

Made for a rental, with starters for online shops and customer service. Everything about the business is in one settings file and two text files.

## Quick start

Look around with made-up chats. No WhatsApp and no API key needed:

```powershell
pip install -r requirements.txt
python tools/demo.py
```

Then open http://127.0.0.1:8751.

The real thing runs on [Hermes Agent](https://github.com/NousResearch/hermes-agent) with the Claude API, on a PC that stays on, with a WhatsApp number of its own. [SETUP.md](SETUP.md) goes through it step by step. You can also hand that file to a coding agent and let it do the work with you.

## Commands

| Command | What it does |
|---|---|
| `python tools/demo.py` | The leads page with made-up chats |
| `python tools/setup.py --hermes-home PATH` | Copies the kit into Hermes, or updates it. `--dry-run` only shows what would change |
| `python tools/check.py --hermes-home PATH` | Lists what is missing or wrong, changes nothing |
| `python web/server.py` | The leads page on http://127.0.0.1:8750 |
| `python tools/sim/run_sim.py S1` | Lets made-up customers talk to your admin. Uses the API and costs money |
| `python tools/sim/summarize.py S1` | What those chats cost and how they went |

## What it costs

In the simulations of November 2026, with Claude Sonnet 5.5 writing and Claude Haiku 5.5 sorting, a chat of 8 to 16 messages cost about Rp1.250. Fifty customers a month come to Rp60.000 to Rp70.000.

## Development

Python 3.11 or newer. The tests need no Hermes, WhatsApp or API key:

```powershell
python -m unittest discover -s tests
```

## Documentation

- [Setup](SETUP.md)
- [How it works](docs/overview.md)
- [Settings](docs/settings.md)
- [Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)
