# Finance Car AI CRM (demo)

A full AI CRM demo for Finance Car Vehicle Trading, Dubai. Sample data only; the client's own website is never touched.
Live at https://financecar-demo.greatodeal.tech (server folder `/var/www/financecar-demo`, service `financecar-demo`, port 8440).

| Page | What it does |
|---|---|
| Dashboard | New leads today, hot leads, test drives, estimates, calls, emails sent / opened / replied, lead sources chart |
| Pipeline | Buyers and sellers in 7 stages, each with score and full history |
| WhatsApp agent | Claude answers in English and Arabic, shares stock with photos, values sellers' cars, books test drives. "Chat as a customer" test window |
| Stock | The 12 sample cars: the only cars and prices the AI may say |
| Price estimate | Range in AED, confidence and reason, from similar cars on other dealers' websites and past sales |
| Lead finder | TomTom, Geoapify and OpenStreetMap for Dubai, Abu Dhabi, Sharjah; map and table; website emails; no duplicates |
| Emails | AI email per business, day 3 and day 7 follow-ups, opened / clicked / replied, unsubscribe link |
| AI calls | Retell: browser call, "Call this lead", recording, transcript, summary, score |
| Follow-ups | WhatsApp follow-ups, test drive reminders, daily report |
| Settings | Connected / not connected only. Keys live in `.env` and are never sent to the browser |

## Run

    python -m venv .venv && .venv/bin/pip install -r requirements.txt
    DEMO_PASSWORD=something .venv/bin/uvicorn app.main:app --port 8440
    .venv/bin/python -m pytest -q          # 20 tests, no keys or network needed
    .venv/bin/python -m app.quiz           # 10 customer questions to the real AI (needs ANTHROPIC_API_KEY)
    .venv/bin/python -m app.voice          # make or update the two voice agents (needs the Retell keys)

## Server

    bash deploy/setup.sh      # first time: database, .env, demo login, service, nginx
    bash deploy/update.sh     # later: pull, test, restart

All keys go in `.env` (see `.env.example`). AI is Claude only (`ANTHROPIC_API_KEY`).
