"""The client's set-up guide for the call agent test lab: one account and one key for each voice provider.

The same words make the /lab/setup page and the PDF (deploy/make_guide_pdf.py).
Links, menu names, free credit and smallest top-up were read on each provider's own pages on the date below.
Where a provider's pages did not agree, or a name could not be confirmed, the step says where to look instead of guessing.
"""

CHECKED = "16 December 2026"
SAFETY = "Safety: copy the key once, straight into the .env file. Never send a key by WhatsApp or email, and never put it in a chat or a screenshot."
SITE = "https://financecar-demo.greatodeal.tech"

GUIDE = [
    {
        "id": "retell", "name": "Retell AI", "optional": False,
        "what": "A platform for AI phone and web call agents.",
        "why": "It is made for phone calls: fast answers and natural turn taking. It is the provider the Finance Car demo already uses.",
        "signup": "https://dashboard.retellai.com",
        "steps": [
            "Open the sign-up link and make an account.",
            "In the dashboard, open Settings, then the API Keys section.",
            "Press Add and give the key a name, for example Finance Car lab. Leave the permissions as they are (full access).",
            "Copy the key. Use this secret API key, not a key from the Public Keys list.",
        ],
        "money": "No card is needed to start: a new account has $10 of free trial credit. When it is used up, calls stop. Add more under Billing, Buy credits; the smallest amount is $10.",
        "env": ["RETELL_API_KEY"],
    },
    {
        "id": "ultravox", "name": "Ultravox", "optional": False,
        "what": "A voice AI that listens and speaks with one speech model.",
        "why": "It is the cheapest fixed price ($0.05 a minute) and answers very fast, because one model does the listening and the thinking.",
        "signup": "https://app.ultravox.ai",
        "steps": [
            "Open the sign-up link and make an account.",
            "In the left menu, click Settings.",
            "In the API Keys section, press Generate New Key. Give it a name and save.",
            "Copy the key.",
        ],
        "money": "The first 30 minutes are free. After that it is $0.05 a minute, billed each month, and Ultravox asks you to set up payment by card. There is no top-up to buy first.",
        "env": ["ULTRAVOX_API_KEY"],
    },
    {
        "id": "openai", "name": "OpenAI Realtime", "optional": False,
        "what": "OpenAI's live speech-to-speech model (the small 'mini' one).",
        "why": "It is a well-known model with a low cost per minute, and it understands many languages.",
        "signup": "https://platform.openai.com/signup",
        "steps": [
            "Open the sign-up link and make an account. A mobile number is needed to verify it.",
            "Open https://platform.openai.com/api-keys",
            "Press Create new secret key. Leave the permissions on All.",
            "Copy the key at once. OpenAI shows the full key only one time.",
        ],
        "money": "Credit is needed before voice calls work: the free level does not include the voice model. Open billing (Settings, Billing), add payment details and press Buy credits. The smallest amount is $5. This is separate from a ChatGPT subscription.",
        "env": ["OPENAI_API_KEY"],
    },
    {
        "id": "elevenlabs", "name": "ElevenLabs Agents", "optional": False,
        "what": "Voice agents from ElevenLabs, the company known for very natural voices.",
        "why": "Its voices are among the most human sounding, also in Arabic.",
        "signup": "https://elevenlabs.io/app/sign-up",
        "steps": [
            "Open the sign-up link and make an account.",
            "Open https://elevenlabs.io/app/developers/api-keys (or choose MCP and API in the side menu, then the API Keys tab).",
            "Create a new key and give it a name.",
            "A new key is limited at first. If you see a Restrict Key switch, turn it off so the key has full access. If you keep it on, allow at least Agents (read and write), Voices (read) and User (read).",
            "Copy the key at once. ElevenLabs shows the full key only one time.",
        ],
        "money": "No card is needed to start: the free plan includes 15 minutes of calls. After that calls cost $0.08 a minute. To add credit open Subscription and press Add credits; the smallest amount is $5.",
        "env": ["ELEVENLABS_API_KEY"],
    },
    {
        "id": "vapi", "name": "Vapi", "optional": True,
        "what": "A platform that joins three services into one call agent: Deepgram to listen, an OpenAI model to think, an ElevenLabs voice to speak.",
        "why": "Optional. It shows what a mix of the best single parts sounds like. It costs more per minute than the others.",
        "signup": "https://dashboard.vapi.ai",
        "steps": [
            "Open the sign-up link and make an account.",
            "Open https://dashboard.vapi.ai/org/api-keys (API Keys in the side menu).",
            "There are two lists: Private API Keys and Public API Keys. You need one key from each.",
            "Copy the private key to the line VAPI_API_KEY and the public key to the line VAPI_PUBLIC_KEY.",
            f"If the public key has Allowed Origins filled in, add {SITE}. Leave Transient Assistant allowed, or the call will not start.",
        ],
        "money": "A new account has $5 of free credit. After that it is prepaid: press Buy credits (under Billing). Vapi does not state the smallest amount on its pages.",
        "env": ["VAPI_API_KEY", "VAPI_PUBLIC_KEY"],
        "env_note": "Vapi needs both lines.",
    },
    {
        "id": "deepgram", "name": "Deepgram Voice Agent", "optional": True,
        "what": "A voice agent from Deepgram, the speech-to-text company.",
        "why": "Optional. It has a large free credit to test with. It has no Arabic voice of its own: for Arabic calls the lab uses the ElevenLabs voice, so it also needs the ElevenLabs key.",
        "signup": "https://console.deepgram.com/signup",
        "steps": [
            "Open the sign-up link and make an account.",
            "In the console, look for API Keys: in the left menu, or under the project's Settings.",
            "Press the button to create a new API key and give it a name.",
            "For the role (permissions) choose Member. It may be under Advanced.",
            "Create the key and copy it at once. Deepgram does not show it again.",
        ],
        "money": "No card is needed to start: a new account has $200 of free credit. After that it is pay as you go, with no minimum stated.",
        "env": ["DEEPGRAM_API_KEY"],
    },
]
