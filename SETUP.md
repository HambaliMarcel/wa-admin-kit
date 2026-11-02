# Setup (written for Claude Code)

You are setting up a WhatsApp admin for the person you're working with (here called "the owner"). Work through the
steps in order and check each one before moving on.

The steps ask the owner only for:
- their Anthropic API key, which they paste into a file themselves;
- the WhatsApp QR scan;
- the business interview in step 6.

Never print, commit or echo the API key.

The shell commands below are Windows PowerShell. On macOS or Linux, use the matching paths: `HERMES_HOME` is usually
`~/.hermes`, so check `hermes --help` or Hermes' docs.

## 0. What the owner needs

- A PC that stays on.
  - Windows 11, macOS or Linux.
  - Python 3.11+, Node.js 18+ (for the WhatsApp bridge), and git.
- A **separate WhatsApp number** for the bot: a second SIM, with WhatsApp or WhatsApp Business installed on a phone.
  The bot runs as a linked device of that account. Don't use the owner's personal number: every stranger who
  messages it gets the admin.
- An Anthropic API key from console.anthropic.com with billing set up. A month of chats usually costs well under
  Rp100 rb (see README).

Ask which business it is: rental, online seller, customer service, or something else. That picks the template in
step 6.

## 1. Install Hermes Agent

```powershell
git clone https://github.com/NousResearch/hermes-agent.git
```

Follow Hermes' own README to install it: venv, `hermes` CLI, first run. Then:

- Find `HERMES_HOME`. It's printed by Hermes; on Windows installs it is often `%LOCALAPPDATA%\hermes`. Below it is
  called `$H`.
- Set the provider to Anthropic for the default profile. In Hermes this is `hermes config set ...` or the setup
  wizard; the key goes in `$H\.env` as `ANTHROPIC_API_KEY=`, and the owner pastes it.
- Make sure `python -c "import yaml, anthropic"` works in Hermes' venv. Install `pyyaml` and `anthropic` there if
  not.

Check: `hermes` starts and answers a message in the CLI.

## 2. Pair WhatsApp

Run `hermes whatsapp`, or `hermes gateway setup`, whichever this Hermes version has. Show the owner the QR code and
have them scan it with the bot phone: WhatsApp → Linked devices.

Check: the gateway log shows WhatsApp connected.

## 3. Patch Hermes: no quoted reply bubble

By default Hermes quotes the customer's message on every reply, which reads like a bot. From the `hermes-agent`
folder:

```powershell
git apply --check <kit>\hermes\patches\whatsapp-reply-to-mode.patch
git apply <kit>\hermes\patches\whatsapp-reply-to-mode.patch
```

If `--check` fails because Hermes changed, open `plugins/platforms/whatsapp/adapter.py` and make the same two-line
change by hand:
- read `reply_to_mode` from the platform config;
- skip `payload["replyTo"]` when it is `"off"`.

**Re-apply this after every Hermes update.**

## 4. Create the admin profile

The profile name used throughout is `admin`. If you pick another, set the environment variable
`WA_ADMIN_PROFILE=<name>` for the gateway process and for `web/server.py`, and use that name in the routes.

```powershell
hermes profile create admin            # or create $H\profiles\admin by hand if the CLI differs
Copy-Item -Recurse -Force <kit>\hermes\admin-profile\* $H\profiles\admin\
Copy-Item <kit>\hermes\admin-profile\.env.example $H\profiles\admin\.env      # owner pastes the API key into it
Copy-Item <kit>\business.example.yaml $H\profiles\admin\business.yaml
```

The persona files (`SOUL.md`, `VOICE.md`, `STYLE.md`) come in step 6.

## 5. Wire up the default profile (owners vs everyone else)

```powershell
Copy-Item -Recurse <kit>\hermes\plugins\owner-guard $H\plugins\
Copy-Item -Recurse <kit>\hermes\skills\admin, <kit>\hermes\skills\back $H\skills\
```

Merge `hermes/config-snippets.yaml` into `$H\config.yaml`, and the WhatsApp lines at its bottom into `$H\.env`.

- **Merge, don't paste a second copy of a key.** YAML keeps only the last `gateway:` or `platforms:` block, and a
  duplicate once silently emptied all routes.
- Put the owners' real numbers and the bot's own number in the routes, in international format without `+`.
- Keep `owner-guard` last in `plugins.enabled`.

Fill in `business.yaml`: `owners`, `bot_phone`, `admin_name`, `brand`, `offer`. Step 6 fills the rest.

Check: `python -c "import yaml; yaml.safe_load(open(r'$H\config.yaml'))"` parses, and the routes show up once in it.

## 6. Write the persona (the important part)

Start from the closest template:

| Business | Template | Also merge into `business.yaml` |
|---|---|---|
| Rental | `personas/rental-example/` | Already matches `business.example.yaml` |
| Online seller | `personas/seller-template/` | `business.yaml.part` |
| Customer service | `personas/cs-template/` | `business.yaml.part` |

Copy `SOUL.md` and `VOICE.md` into `$H\profiles\admin\`. Copy `STYLE.md` from rental-example too; it is only used
if the admin model is ever switched to Haiku.

**Interview the owner** to replace every `{...}` and `TODO`. Go section by section and ask a few questions at a time.
The rental persona got good this way: each round of questions filled the gaps the simulations exposed. Cover:

- **Identity**: the name the admin uses, the brand, and what to say if asked whether it's a bot.
- **Products / services**: every product with its variants and prices; real strengths, never invented ones.
- **Logistics**: stock, shipping, hours and payment methods.
- **Policies**: returns, refunds, guarantees and house rules, plus what the admin must not decide on its own.
- **Negotiation**: a matrix of the first counter and the floor for each case. The floor stays secret. Bonuses or
  discounts outside the matrix always go to the owner.
- **Escalation**: what the admin passes to the owner, and when the owners' numbers may be shared.
- **Tone**: how formal, which slang, emoji habits.
- **Business details**: the cold/warm/hot definitions and deal fields in `business.yaml` (`funnel:`, `deal:`).

Rules for the SOUL, learned the hard way:
- Write only facts the owner confirmed. Anything missing means the admin says "aku cek dulu ke owner"; that is
  correct behaviour, not a gap to paper over.
- Keep it in plain text. The model copies `**bold**` straight into WhatsApp.
- Give examples of a right and a wrong reply where tone matters: complaints, "mahal amat", the first greeting.
- Don't put owner names into replies unless the customer asks for them.

## 7. Check offline, then simulate

```powershell
python <kit>\tests\test_offline.py
```

It must end with `all N checks passed`.

Then run real conversations against the persona without WhatsApp. This costs API money, about Rp1,000–1,500 per
chat, so tell the owner first.

```powershell
$env:HERMES_HOME = "$H"; $env:WA_ADMIN_PROFILE = "admin"
$env:SIM_SCENARIOS = "scenarios_seller"     # or scenarios_rental / scenarios_cs, or your own copy
cd <kit>\tools\sim
python run_sim.py S1        # writes S1\*.json and shows each chat on the leads page
python summarize.py S1
```

- Edit the scenarios to the real business first, with personas that will hit the weak spots: hagglers, angry
  customers, foreigners, scam-fearful buyers, pranksters.
- Read every transcript. For each problem, fix `SOUL.md` or `VOICE.md` (or ask the owner the missing fact), then
  re-run only the affected scenarios.
- Simulated leads use dummy numbers starting `620`. They never get follow-ups.
- To hide them from the page afterwards: `UPDATE leads SET hidden=1 WHERE jid LIKE '620%'` in `leads.db`.

## 8. Start it

```powershell
hermes gateway run                 # foreground, for the first test
hermes gateway install             # then install it as a service so it survives reboots
```

**Restart the gateway after every change** to plugins, `config.yaml`, `business.yaml` or the persona files.

Live test:
1. From another phone that is not an owner, message the bot: you should get the admin, in bubbles, after a human-like
   pause.
2. From an owner's phone, send `/admin` and chat as a customer, then `/back`.
3. Check that the owners received the warm/hot recap.

## 9. Leads page

```powershell
$env:WA_ADMIN_HOME = "$H\profiles\admin"
python <kit>\web\server.py           # http://127.0.0.1:8750
```

- **No login.** Keep it on 127.0.0.1.
- To open it from a phone, use Tailscale or another private network with `--host 0.0.0.0`. Never expose it to the
  internet: anyone who can open it can message customers from the bot.
- Set `page_url` in `business.yaml` to the address the owners will actually open; it goes into their notices.
- Autostart: Task Scheduler (Windows), launchd or systemd. Set `WA_ADMIN_HOME` in the task.

## 10. Rental only: peak calendar

If `peak_calendar.enabled` is true, schedule a monthly run of
`python $H\profiles\admin\plugins\wa-admin\holidays.py`. It rebuilds `peak.json` from Google's Indonesian holiday
calendar, and the SOUL should have a peak price rule. Other businesses leave it off.

## Troubleshooting

- **Owner gets the admin instead of their assistant.** WhatsApp sometimes shows the owner as `<digits>@lid`. Find the
  id in the gateway log and add a route for it.
- **Replies arrive as one long message.** Check that `display.platforms.whatsapp.streaming` is `false`.
- **Replies quote the customer.** The patch from step 3 is missing; Hermes was probably updated.
- **"Invalid signature in thinking block" in `/admin` mode.** Old history was not trimmed. Make sure owner-guard is
  the kit's version.
- **Nothing reaches the owners.** Check the bridge URL (`bridge_url`, default `http://127.0.0.1:3000/send`) and the
  `sent` table in `leads.db`.
- **Prices or facts are wrong in replies.** The SOUL is the only source; fix it there. The admin never reads the web.
