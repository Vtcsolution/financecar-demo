# Finance Car AI Call Agent Test Lab

One open page to talk to the same Finance Car sales agent on six voice AI providers, one at a time, and compare them.

- Local: http://localhost:8440/lab
- Demo server: https://financecar-demo.greatodeal.tech/lab

There is no login. Anyone who has the address can start test calls, and test calls cost money on your provider accounts. Share the address only with the team.

## Set-up guide for the client

- Page: `/lab/setup` (guide, where to paste the keys, and the test checklist).
- PDF: `/lab/setup/AI-Call-Agent-Setup-Guide.pdf` (the file is `app/web/assets/AI-Call-Agent-Setup-Guide.pdf`).
- Order: Retell, Ultravox, OpenAI, ElevenLabs, then Vapi and Deepgram as optional.
- For each provider: what it is, why we test it, the sign-up link, the click path to the key, whether a card or credit is needed and the smallest amount, the `.env` line, and the safety note.
- The words are in `app/lab_guide.py`. Links, menu names and amounts were checked against each provider's own pages on 16 December 2026. Where the pages did not agree or a name could not be confirmed, the step says where to look. After changing the words, make the PDF again: `pip install fpdf2`, then `python deploy/make_guide_pdf.py`.

## Check key

Each card has **Check key**, and the top of the page has **Check all keys**. The server makes one free, read-only request to the provider. It starts no call and spends no credit. The key stays on the server.

| Result | Meaning | Fix |
|---|---|---|
| Key works | The provider accepted the key | Start a test call |
| Key wrong or expired | The provider refused the key | Create a new key and paste it on its line in `.env`, restart |
| No credit on the account | The key is fine, the account has nothing to spend | Add credit at the provider |
| Could not check | The provider did not answer, or the key is real but limited | Read the line on the card |

What each check can see:

| Provider | Request | Wrong key | No credit |
|---|---|---|---|
| Retell | list voices | yes | not visible to a key check; the first call says so |
| Ultravox | account details | yes | yes (free minutes and plan) |
| OpenAI | list models | yes | only when OpenAI refuses the request; it also warns when the voice model is not on the account |
| ElevenLabs | plan details, then list agents | yes | yes (plan credits), and whether the key may use Agents |
| Vapi | list assistants, with the private key | yes | not visible; the public key is checked by the first call |
| Deepgram | list projects, then the balance | yes | yes, when the key may read the balance |

## Test checklist

On `/lab/setup`, one row for each provider: key works, English call completed, Arabic call completed, interrupting works, rated 1 to 5, cost per minute noted. Four lines fill themselves in from the key check and the saved test calls; "interrupting works" and "cost noted" are ticked by hand. Under the comparison table the lab names the **best provider for quality** (highest "sounds human" average) and the **best for price** (lowest price a minute among the tested ones).

## 1. Add the keys

Keys are read only from the `.env` file on the server. They are never sent to the browser, printed or logged.

1. Open `.env` (copy the new lines from `.env.example` if they are not there).
2. Fill in the key of each provider you want to test:

| Provider | Line in `.env` | Where to get it |
|---|---|---|
| Vapi | `VAPI_PUBLIC_KEY` (and `VAPI_API_KEY`) | dashboard.vapi.ai, API Keys |
| Retell AI | `RETELL_API_KEY` | dashboard.retellai.com, API Keys |
| Ultravox | `ULTRAVOX_API_KEY` | app.ultravox.ai, Settings, API Keys |
| ElevenLabs Agents | `ELEVENLABS_API_KEY` | elevenlabs.io, profile, API Keys |
| Deepgram Voice Agent | `DEEPGRAM_API_KEY` | console.deepgram.com, API Keys (role Member or higher) |
| OpenAI Realtime | `OPENAI_API_KEY` | platform.openai.com, API keys |
| Lead score after a call | `ANTHROPIC_API_KEY` | already set for the demo |

3. Restart the demo: `systemctl restart financecar-demo`.
4. Reload the page. A provider with its key says **Ready**. One without says **Missing key**.

Once, on the demo server, also run this so that live sockets work (needed for Deepgram, and for Retell's live words):

```
bash /var/www/financecar-demo/deploy/lab-nginx.sh
```

## 2. Set the credit and the prices

- **Starting credit:** on each provider's card, type the dollars you loaded on that account and press **Save**. The card then shows minutes used, money spent and minutes left (remaining credit divided by the price a minute).
- **Prices:** edit `lab_config.json`. Each provider has `price_per_minute` in US dollars. The defaults are from the public price lists, checked on 2026-12-16; the note beside each says what it includes.
- **Longest call:** `max_call_minutes` in the same file, 5 by default. The page ends the call at that time, and the provider is told the same limit where it has one (Vapi, Retell, Ultravox, ElevenLabs, Deepgram socket).
- Models and voices can be changed in `lab_config.json` too.

The cost shown is an estimate: call length times the price a minute. The real bill is on each provider's own dashboard.

## 3. Test

1. Choose the language of the next call: English or Arabic (Gulf).
2. On a **Ready** card press **Start call** and allow the microphone.
3. Talk like a customer. Interrupt the agent while it speaks. Ask for a market price or a discount to check the confidential rule.
4. Press **End call**. The card shows the lead score (Hot, Warm or Cold, with a % and a reason).
5. Give 1 to 5 for "sounds human".
6. The call is saved in the comparison table at the bottom: provider, length, cost, reply time and rating. **Download as CSV** saves the table.

Reply time is measured in the browser the same way for every provider: from the moment your voice stops to the moment the agent starts speaking.

## What is the same on every provider

- Persona Noor, a female voice, and the same opening line.
- The same instructions (`app/lab_prompt.py`): one or two short sentences, small acknowledgements, a short filler before looking something up, contractions, never "As an AI".
- The same job: find the need, answer from the 12 sample cars, collect name, number, car and budget, and ask "Would you prefer we follow up on WhatsApp or by call?".
- The same confidential rule: only the approved selling prices from the stock list. No market rates, competitor prices or internal reports; "a sales advisor will confirm that".

## How each provider is set for barge-in and turn taking

| Provider | Barge-in | End of turn |
|---|---|---|
| Vapi | stops after 0.2 s of caller voice | smart endpointing, 0.4 s wait |
| Retell AI | interruption sensitivity 1 (highest) | responsiveness 0.9, light backchannel |
| Ultravox | caller voice interrupts after 0.09 s | 0.416 s of silence |
| ElevenLabs Agents | interruption events on | turn eagerness normal |
| Deepgram Voice Agent | playback is dropped when the caller speaks | Deepgram's own (no setting with Nova) |
| OpenAI Realtime | interrupt on caller voice | semantic turn detection |

## Arabic

- Vapi, Retell, Ultravox, ElevenLabs and OpenAI are set to the chosen language for the call.
- Deepgram has no Arabic voice. When Arabic is chosen and `ELEVENLABS_API_KEY` is set, the Deepgram agent speaks with an ElevenLabs voice; without that key it speaks with the English voice and the page says so.
- Ultravox picks an Arabic voice from its voice list; set `voice_arabic` in `lab_config.json` to choose one.

## Which provider is best: not tested yet

No real test call has been made yet. This machine has no provider keys, and a call needs a person at a microphone. The checks that were run are automatic ones: the page loads, each provider's session is built as its documentation says, the key checks read made-up provider answers correctly, and no key reaches the browser (`tests/test_lab.py`).

So the "best human feel" answer has to come from your own calls in the table. What is known before testing, from the public prices checked on 2026-12-16:

| Provider | Price a minute (estimate) |
|---|---|
| OpenAI Realtime mini | about $0.04 (billed per token, varies) |
| Ultravox | $0.05 |
| Deepgram Voice Agent | $0.075 |
| ElevenLabs Agents | $0.08 plus a small LLM cost |
| Vapi | about $0.10 |
| Retell AI | about $0.10 with an ElevenLabs voice, about $0.07 with a platform voice |

Suggested test: two calls on each provider, one English and one Arabic, with the same questions. Then read the "Average for each provider" table.

## Known limits

- The provider connections were written from the public documentation of 2026-12-16 and have not been tried with real keys. If a provider shows an error on the first call, the message on the page says what the provider answered.
- ElevenLabs Agents does not send words while the caller is still speaking; they appear when the sentence is finished.
- Retell's live words come through the demo server. If that socket is not open, the voice still works and the words are missing.
- OpenAI Realtime has no server-side call length limit; the page ends the call.

## Files

- `app/lab.py`: the page's routes and sockets
- `app/lab_checks.py`: the key checks
- `app/lab_guide.py`, `deploy/make_guide_pdf.py`: the set-up guide and its PDF
- `app/web/lab-setup.html`, `app/web/assets/lab-setup.js`: the set-up page and checklist
- `app/lab_providers.py`: the six providers
- `app/lab_prompt.py`: the agent's persona, rules and stock list
- `app/lab_store.py`, `lab_config.json`: prices, credit, saved test calls (`data/lab.json`)
- `app/web/lab.html`, `app/web/assets/lab.js`, `lab-providers.js`, `lab.css`: the page
