# How it works

Last updated: 25 December 2026

## What this is

A set of plugins, prompts and tools that turn [Hermes Agent](https://github.com/NousResearch/hermes-agent) into the admin of a small business on WhatsApp. It was built for an apartment rental and tuned there with simulated and real chats. The code knows nothing about apartments: the business is described in `business.yaml`, `SOUL.md` (facts and rules) and `VOICE.md` (how it types).

## A message from start to end

1. A customer writes to the bot's number. Hermes receives it through its WhatsApp bridge.
2. `owner-guard` decides who it is for. The owners keep their own Hermes assistant on the same number, everyone else gets the admin.
3. The abuse guard looks at it before any model does. Floods, very long texts and attempts to change the admin's orders are dropped and the sender is blocked for 24 hours. A customer who was chatting normally gets one warning first. A chat you took over is stored and left to you.
4. The admin model writes the answer. It gets the persona, your instructions, today's date, the taken nights and the peak periods.
5. The answer goes out in short bubbles, 8 to 25 seconds after the question (15 to 45 at night), with "typing" shown.
6. When the chat has been quiet for 90 seconds, a small model files it: cold, warm or hot, the facts, questions for you, and whether it was abuse.
7. You get a WhatsApp message when a chat becomes warm or hot, when there is a question for you, and when a deal is ready. Its link opens that chat on the leads page.

Apart from replies, the admin writes on its own in three cases:

| When | What |
|---|---|
| 24 hours without an answer | One follow-up about what they were looking for |
| Two more days, warm and hot chats only | A second and last one |
| 08:30, if it promised to ask you something | Your answer, or an honest "still waiting" |

At 07:30 you get a list of everything that waited for you overnight.

## The leads page

`web/server.py` shows what the plugin stores and lets you step in.

- **Chat.** Every conversation as it happens, with search. Reply yourself, take over, set the stage, leave an instruction for this chat or a private note.
- **Booking.** Three months at a glance. Nights that are taken twice are refused. Calendars from Airbnb and others are read every 30 minutes, and your own bookings are offered to them as an iCal address.
- **Angka.** From first chat to deal, new chats per day, how fast the first answer came, what the AI cost, nights booked, and a CSV download.
- **Admin.** On and off, the instruction for all chats, and the log of who did what.

## Files

| Path | What it is |
|---|---|
| `business.example.yaml` | Everything the code needs to know about the business |
| `hermes/admin-profile/plugins/wa-admin/` | The admin: guard, replies, sorting, follow-ups, bookings, storage |
| `hermes/plugins/owner-guard/` | Who gets the admin and who doesn't, and `/admin` test mode |
| `hermes/skills/` | The `/admin` and `/back` commands for owners |
| `hermes/config-snippets.yaml` | What Hermes' own settings need |
| `hermes/patches/` | A small Hermes patch: no quoted message on every reply |
| `personas/` | A complete rental persona, and starters for shops and customer service |
| `web/` | The leads page |
| `tools/` | Setup, check, demo and the simulator |

`leads.db` in the admin's profile folder holds all chats, facts and bookings. It is one SQLite file: copy it to back it up.

## Privacy and safety

- Chats are stored on your PC. The messages of a chat go to the Claude API to be answered and sorted, and nowhere else.
- The admin has no tools. Whatever a customer writes, it can only write back.
- When the settings can't be read or the guard fails, messages are dropped, not answered without rules.
- The leads page answers on this PC only. To open it from elsewhere it needs a token of at least 16 characters, checks the address it was called by, and accepts changes only from its own page.
- The calendar address for Airbnb holds dates, no names. It has its own key, which opens nothing else.
- Keys, chats and your filled-in settings are never part of this repository.

## Limits

- One WhatsApp number and one business per installation.
- The kit handles text. What happens to photos and voice notes depends on your Hermes settings.
- Repeating events in a calendar count once, and events marked "free" count as booked.
- The reply patch has to be applied again after a Hermes update.
- The page is in Indonesian.
