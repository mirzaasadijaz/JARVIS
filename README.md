# JARVIS

An experimental personal AI agent you run on your own computer. You talk to it in a terminal, by voice, or (optionally) over WhatsApp. It can call 39 tools, and a permission layer in ordinary code, not the language model, decides which of them may run.

I use the project to study one question: **how do you give a language model real tools without letting it, or a message it reads, do something you did not agree to?**

> **Status: experimental, single user, not a commercial product.** The automated tests use fakes for every outside service. Voice, desktop control, WhatsApp and the AI providers have not been verified live in this version. See [Limitations](#limitations).

![Jarvis asks before writing a file, then before opening a link that a document told it to open](docs/images/approval.png)

*A real run of the agent, its tools and its approval prompts. The model is scripted so the example is repeatable: here it plays a model that was fooled by an instruction hidden inside `invoice.txt`. The approval step still stops it.*

**Contents:** [Capabilities](#capabilities) · [Architecture](#architecture) · [Tools](#tools) · [Memory](#memory) · [Install](#install) · [Configure](#configure) · [Use](#use) · [Optional integrations](#optional-integrations) · [Tests](#tests) · [Security](#security) · [Limitations](#limitations) · [Research directions](#research-directions)

## Capabilities

"Checked" says how each part was verified for this version.

| Capability | What it does | Checked |
|---|---|---|
| Agent loop | Picks tools, retries read-only ones, stops at fixed limits | Automated tests with a scripted model |
| Permissions and approval | Decides who may use which tool, and asks you before sensitive ones | Automated tests; approval window opened and clicked on a virtual display |
| Files | Reads and edits files in folders you allow | Automated tests on temporary folders |
| Notes and document search | Stores notes; indexes PDF, DOCX, XLSX, text and images (OCR) | Automated tests with fake embeddings; real Tesseract |
| Browser | Opens public pages, reads, clicks, types | Tried with real Chromium against local test pages |
| Reminders and alarms | Kept across restarts; announced while any part of Jarvis runs | Automated tests, and a real restart |
| WhatsApp (experimental) | Answers one-to-one chats through a Node.js bridge | Real bridge and server processes with a fake WhatsApp client |
| Weather, web search, maps, Gmail, Facebook, Instagram | Call the service's API | Input checks and errors only; not tried with real accounts |
| Voice | Wake word, PIN, speech to text, text to speech | Failure handling only; no microphone or live speech service |
| Desktop control | Screenshot, mouse, keyboard, clipboard, opening programs | Input checks and approval only; not tried on a real desktop |

AI providers: Anthropic, OpenAI, Google and Groq. One key is enough.

## Architecture

```mermaid
flowchart LR
    T[Terminal<br/>run_cli.py] --> R
    V[Voice loop<br/>run_voice.py<br/>wake word + PIN] --> R
    W[WhatsApp] <--> B[Node.js bridge<br/>whatsapp_bridge/]
    B <-->|signed HTTP| S[FastAPI server<br/>run_server.py]
    S --> R[Runner<br/>core/runner.py<br/>who is asking, time limit]
    R --> A[LangGraph agent]
    A <--> M[AI provider]
    A --> P{Policy<br/>core/policy.py}
    P -->|refused| A
    P -->|sensitive| H[You approve<br/>or decline]
    P -->|allowed| X[39 tools]
    H --> X
    A <--> D[(SQLite<br/>conversations)]
    X <--> C[(ChromaDB<br/>notes, documents)]
```

Every entry point goes through the same runner, which records who is asking and from where. The model is only shown the tools that person can use at that moment, and each call is checked again before it runs.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) follows one message through the system and explains the limits, failure handling and the Python/Node.js link.

## Tools

39 tools in 12 groups. [docs/TOOLS.md](docs/TOOLS.md) lists each one with its permissions. It is generated from the code, and a test fails if it is out of date.

| Group | Tools | Approval |
|---|---|---|
| Weather | 2 | none (read-only) |
| Desktop | 7 | all except the screenshot |
| WhatsApp | 2 | always |
| Scheduling | 4 | none (local only) |
| Memory | 4 | deleting; saving once the conversation contains outside text |
| Email | 2 | sending |
| Social | 2 | always |
| Research | 2 | none (read-only) |
| Maps | 2 | none (read-only) |
| Browser | 5 | clicking and typing; opening pages once the conversation contains private data and outside text |
| Files | 3 | writing and patching |
| Documents | 4 | deleting |

17 tools always need your approval, and 2 need it depending on what the conversation contains. People other than you can only trigger 5 public, read-only tools.

## Memory

| What | Where | How to delete it |
|---|---|---|
| Conversations | `data/jarvis.db` (SQLite), one separate thread per terminal conversation, voice loop or WhatsApp chat | `python run_cli.py forget NAME`, `/forget` in the terminal or on WhatsApp |
| Notes | `data/chroma`; the same note is stored only once | ask Jarvis to delete a note |
| Alarms and reminders | `data/reminders.db`; removed once announced | ask Jarvis to cancel one |
| Documents | `data/chroma`, in a separate collection; indexing a file again replaces it | ask Jarvis to remove a document |

Long conversations are summarized once they pass `CONTEXT_TRIGGER_TOKENS`, keeping the last 20 messages. Text that contains an API key is not saved as a note. `python run_cli.py prune --days 30` deletes idle conversations. Nothing is pruned unless you run it.

## Install

You need Python 3.11 to 3.13. Node.js 22.12 or newer is only needed for WhatsApp.

```bash
git clone https://github.com/mirzaasadijaz/JARVIS.git
cd JARVIS
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt -c constraints.txt
playwright install chromium         # only for the browser tools
cp .env.example .env                # then add one AI provider key
python run_cli.py status
```

- Without voice and desktop control, install `requirements-server.txt` instead of `requirements.txt`.
- OpenAI and Groq need one more package: `pip install langchain-openai` or `pip install langchain-groq`.
- Reading text from images needs [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html). On Linux, the PIN and approval windows need `python3-tk`.

## Configure

All settings are in `.env`, and [.env.example](.env.example) explains each one. Only one AI provider key is required; every other key switches a feature on. `python run_cli.py status` shows what is on and what is missing, without printing keys.

![Status screen](docs/images/status.png)

*Taken with placeholder keys.*

The settings you are most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `JARVIS_MODEL` | picked from your key | Model as `provider:model` |
| `JARVIS_FILE_ROOTS` | `data/workspace` | Folders the file tools may use |
| `DAILY_COST_CAP_USD` | `5` | Stops answering for the day at this estimated model cost |
| `JARVIS_FALLBACK_PROVIDERS` | none | Backup providers; they then see your conversation too |
| `WHATSAPP_ENABLED` | `false` | Turns the WhatsApp server on |

## Use

```bash
python run_cli.py              # chat in the terminal
python run_cli.py tools        # every tool and its permissions
python run_cli.py memory       # saved conversations
python run_voice.py            # voice: say "jarvis", type the PIN, "bye jarvis" exits
```

In the chat, `/help` lists the commands. Things to try:

- "Remind me at 6 pm to call Ahmed."
- "Index report.pdf and tell me what it says about the budget." (put the file in `data/workspace`)
- "Write a packing list to packing.txt." (asks for approval)

When Jarvis needs approval, the terminal asks `y/N`. The voice loop opens a window on the computer, because a spoken "yes" could come from anyone nearby. Over WhatsApp, sensitive actions are always declined.

![Approval window](docs/images/approval-window.png)

## Optional integrations

### WhatsApp: experimental and unofficial

> **Read this first.** The bridge uses [whatsapp-web.js](https://wwebjs.dev/), which automates WhatsApp Web and is not supported by WhatsApp. **Your account can be restricted or banned.** Use a number you can afford to lose. Jarvis only answers one-to-one chats. It has no bulk sending, refuses groups and broadcasts, and limits approved outgoing messages per hour. Do not use it for unsolicited messages.

1. In `.env`, set `WHATSAPP_ENABLED=true`, `WEBHOOK_SECRET` (from `openssl rand -hex 32`) and `JARVIS_OWNER_NUMBER` (your own number, such as `923001234567`).
2. Start the bridge with the same secret and scan the QR code under WhatsApp > Linked devices:
   ```bash
   cd whatsapp_bridge
   npm install
   WEBHOOK_SECRET=<same value> npm start
   # PowerShell: $env:WEBHOOK_SECRET="<same value>"; npm start
   ```
3. In a second terminal: `python run_server.py`.

Only you get a reply by default. Add people in `WHATSAPP_ALLOWED_SENDERS`; they reach public, read-only tools only.

The login session is saved in `whatsapp_bridge/.wwebjs_auth/`. Anyone with that folder can use your WhatsApp account, so never copy or commit it. To revoke it, remove the device on your phone.

**A supported alternative** is Meta's official [WhatsApp Business Platform](https://developers.facebook.com/docs/whatsapp/cloud-api/). It needs a business account and a separate number, has message rules and prices, and is not implemented here. It would replace the bridge and `whatsapp_server/bridge_client.py`; the rest could stay.

<details>
<summary>WhatsApp problems</summary>

- **`No LID for user`**: WhatsApp has not loaded that contact's hidden id. `sender.js` looks the contact up and retries. If it still fails, ask the person to message you first.
- **You are treated as a stranger**: WhatsApp may use a hidden id for you. Start the bridge once with `SHOW_CHAT_IDS=true`, write to the linked number, and copy the full id it prints, such as `22952607240241@lid`, into `JARVIS_OWNER_NUMBER`. Normally the log only shows the last digits.
- **401 errors**: the bridge and `.env` have different secrets.
- **More detail**: set `LOG_LEVEL=DEBUG`.

</details>

### Gmail

Create an OAuth client in Google Cloud, put its id and secret in `.env`, and run `python scripts/setup_gmail_oauth.py`. It prints a refresh token for `.env`; treat it like a password.

### Running as a service

`deploy/` has example systemd units with restricted permissions for the server, voice loop and bridge. `docker compose up` runs the WhatsApp server only; voice and the bridge need the host. The comments in those files explain the setup.

## Tests

No phone, API key or network is needed. The tests block real connections and use temporary folders.

```bash
pip install -r requirements-dev.txt -c constraints.txt
pytest                                      # Python
ruff check .
cd whatsapp_bridge && npm ci && npm test    # Node.js
```

Last run, 28 December 2026, on Linux:

| Suite | Result |
|---|---|
| Python 3.13 | 244 passed |
| Python 3.11 | 244 passed |
| Node.js bridge | 34 passed |

They cover tool routing, input checks, memory and deletion, permissions, provider failures, approval, and failing integrations. [CI](.github/workflows/ci.yml) runs the same commands on every pull request. It also builds the Docker image, reads a test image with its OCR and starts the server.

## Security

- **Nothing a message or document says can approve an action.** Approval comes only from you, at the computer.
- Tools without an entry in the permission table are refused, and unknown callers get the fewest rights.
- File tools stay inside allowed folders and refuse credentials and databases. The browser reaches public addresses only, through a small checking proxy.
- The server and bridge listen on this computer only and reject unsigned, old or repeated requests.
- Keys, message contents and phone numbers are masked in logs. Uploading traces to LangSmith is off by default.

**Your data leaves your computer** when a feature needs it: messages and tool results go to your AI provider, notes and documents to Voyage AI for embeddings, and audio to Deepgram and ElevenLabs.

[docs/SECURITY.md](docs/SECURITY.md) has the threat model, what is not covered, and how to report a problem.

## Limitations

- **Not tested live:** AI providers, WhatsApp, microphone and speakers, a real desktop, Gmail, Meta, weather and search accounts.
- **Prompt injection is reduced, not solved.** A fooled model can still give wrong answers, set reminders or run read-only tools. Approval only helps if you read what you approve.
- Reminders are only announced while some part of Jarvis is running. After a restart, missed ones are reported late.
- A tool that runs out of time is abandoned, not killed, so it may still finish.
- The cost cap is an estimate. It leaves out speech and embeddings.
- `npm audit` reports no known advisories, but only because `whatsapp_bridge/package.json` replaces two packages that whatsapp-web.js would bring in with newer ones. A test starts real Chrome with them; a live WhatsApp login has not been tried.
- One user per installation. There are no accounts and no encryption of `data/`.

## Research directions

These are ideas, not features:

- Measure how often known prompt-injection attacks get through, with and without each defence, on several models.
- Track where each piece of data came from, instead of marking a whole conversation.
- Compare tool selection across providers on a fixed set of tasks, including Urdu and mixed Urdu and English.
- Study when people approve without reading, and which prompts prevent it.
- Replace the unofficial bridge with the WhatsApp Business Platform.
- Run a local model for private conversations.

## Project layout

| Folder | Contents |
|---|---|
| `core/` | Agent, permissions, approval, limits, sessions, command line |
| `tools/` | The 39 tools, one file per group |
| `voice/` | Microphone, wake word, speech |
| `whatsapp_server/`, `whatsapp_bridge/` | Python server and Node.js bridge |
| `tests/` | Python tests; the bridge has its own in `whatsapp_bridge/test/` |
| `deploy/` | Example systemd units |
| `docs/` | Architecture, security, tools, and two early planning documents |

What changed in this version, and what to change in an existing setup: [CHANGES.md](CHANGES.md).
