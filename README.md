# wa-admin-kit

A WhatsApp admin that chats like a real person, sells, negotiates within limits you set, and hands the owners
only what needs them. It runs on [Hermes Agent](https://github.com/NousResearch/hermes-agent) with Claude, from a
single WhatsApp number on your own PC.

The kit was built and tuned on a real apartment rental ("Cindy from NestHaven Arunika"): 7 rounds of 20-chat
simulations plus live chats. Everything specific to that business now lives in config and prompt files, so the same
code can run as an online-shop admin or a customer-service desk.

## What it does

- **Answers every stranger's DM** on the bot number with a persona (`SOUL.md` = facts and rules, `VOICE.md` = how it
  types). It replies in 1–3 short bubbles, with human typing pauses, emoji kept rare, and in the customer's own
  language.
- **Owners keep the number for themselves.** Their own chats go to their normal Hermes assistant. `/admin` lets an
  owner test the admin from their own phone, and `/back` switches back.
- **Funnel**: after each pause in a chat, a small model labels the lead cold / warm / hot, pulls out the details, and
  sends the owners a WhatsApp recap.
- **Owner loop**:
  - Questions the admin promised to check go to the owners right away.
  - "Deal ready" goes out as one ready-to-act notice.
  - A 07:30 digest lists everything waiting since the night before.
  - At 08:30 the admin writes to those customers first, using the owner's answer if there is one.
- **Follow-ups**: a personal message after 24 h of silence, and one more after 2 more days for warm/hot leads.
- **Abuse guard**: flooding, prompt injection, scams and spam are dropped before any model call, or warned and then
  blocked, and the owners get a report. The admin profile never has tools.
- **Leads page** (`web/`) shows:
  - every chat, live;
  - stage, notes and per-chat instructions;
  - take-over (the admin goes quiet) and sending as the owner;
  - bookings, and the admin on/off switch.
- **Simulator** (`tools/sim/`) runs scripted customer personas against the real plugin and reports cost per chat.

## Layout

```
business.example.yaml      everything the code needs to know about the business
hermes/admin-profile/      the admin's Hermes profile: config, wa-admin plugin
hermes/plugins/owner-guard routing between owners and strangers, /admin test mode (default profile)
hermes/skills/             the /admin and /back commands
hermes/config-snippets.yaml  what to merge into Hermes' main config
hermes/patches/            a small Hermes patch (no quoted bubble on replies)
personas/rental-example/   the tuned rental persona (reference for detail and tone)
personas/seller-template/  SOUL/VOICE + business.yaml keys for an online seller
personas/cs-template/      the same for customer service
web/                       leads page (python web/server.py)
tools/sim/                 persona simulator + cost summary
tests/test_offline.py      checks that need no Hermes, WhatsApp or API key
```

## Setup

See **[SETUP.md](SETUP.md)**. It is written so you can hand it to Claude Code and say "set this up for me". The
agent installs everything, then interviews you about your business to write the persona.

## Cost (Claude API, Nov 2026 prices)

With Sonnet 5.5 at low effort writing the replies and Haiku 5.5 classifying:

| | Cost |
|---|---|
| Per turn | about Rp160 |
| Per full chat (8–16 turns) | about Rp1,250 |
| 50 prospects a month | about Rp60–70 rb |

With Haiku writing the replies too, the cost is about Rp15 per turn, but the replies feel noticeably stiffer.
