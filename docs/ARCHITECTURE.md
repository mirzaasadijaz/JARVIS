# Architecture

## One message, start to finish

```mermaid
sequenceDiagram
    participant U as You
    participant E as Entry point
    participant R as Runner
    participant P as PolicyMiddleware
    participant M as Model
    participant T as Tool
    U->>E: "Email Ahmed the invoice"
    E->>R: text, thread id, who, channel
    R->>R: start the time limit, decline any old pending approval
    R->>P: run the agent
    P->>M: messages + only the tools this person may use
    M-->>P: call send_email(...)
    P-->>R: paused, approval needed
    R->>U: shows the exact arguments
    U-->>R: approve
    R->>P: resume
    P->>P: check permission, repeats and time again
    P->>T: run with a timeout
    T-->>P: result
    P->>P: strip secrets, cut to size, mark outside text
    P->>M: result
    M-->>U: "Sent."
```

The tools are ordinary Python functions. All cross-cutting rules live in middleware, so a new tool gets them without extra code, and a tool with no row in `core/policy.py` is refused.

## Files that matter

| File | Job |
|---|---|
| `core/runner.py` | `ask_jarvis()`, the only way in. Handles approvals, time limit and readable errors |
| `core/turn.py` | Who is asking and from where. Without this, a caller counts as a stranger |
| `core/policy.py` | The permission table |
| `core/middleware.py` | Applies the table, limits, retries, summaries and cost |
| `core/factory.py` | Loads tools and builds the agent. A tool group whose package is missing is skipped |
| `core/providers.py` | Chooses the model and optional fallbacks |
| `core/sessions.py` | Saved conversations |
| `core/safe_paths.py`, `core/safe_urls.py` | Which files and addresses are allowed |
| `core/public_proxy.py` | The only way out for the browser: checks every connection, redirects included |
| `core/untrusted.py`, `core/redaction.py` | Marks outside text; masks secrets |
| `whatsapp_server/access.py` | Owner, contact or no reply, from the chat id |

## Middleware order

Outermost first:

1. `PolicyMiddleware`: permissions, time, daily budget, tool errors, marking outside text
2. Summarization of long conversations
3. Email address redaction (automatic unless Gmail is set up)
4. Human approval
5. Model-call and tool-call limits
6. Tool retry, read-only tools only
7. Model fallback, only if you configured it
8. Model retry
9. Cost recording, innermost so that retries are counted

## How it avoids endless loops

| Limit | Default |
|---|---|
| Model calls per message | 20 |
| Tool calls per message | 25 |
| Same tool with the same arguments | 3 times |
| Time per message (waiting for your approval does not count) | 180 s |
| Time per tool | 30 to 180 s, set in the permission table |
| Time per model call | 60 s |
| Approvals per message | 15 |
| Graph steps, as a last resort | 320 |

## When something fails

| Failure | What happens |
|---|---|
| Tool raises an error or times out | The model gets a short error and can answer without it |
| Network error in a read-only tool | Up to 2 more tries |
| Network error while sending or posting | No retry, because the message may already have been sent |
| Model provider fails | Up to 2 more tries, then fallbacks if configured, then a plain message |
| Key missing for a tool | The model never sees that tool |
| Python package missing for a tool group | That group is skipped with a warning |
| Voice reply fails on WhatsApp | The reply is sent as text |

## Python and Node.js

```mermaid
flowchart LR
    WA[WhatsApp Web] <--> N[server.js<br/>127.0.0.1:3001]
    N -->|"POST /webhook<br/>x-webhook-signature"| F[FastAPI<br/>127.0.0.1:8000]
    F -->|"POST /send-text, /send-audio<br/>x-jarvis-signature"| N
    F --> Q[Background task<br/>one at a time per sender] --> R[Runner]
```

whatsapp-web.js only exists for Node.js, so the bridge is a separate process that moves messages and makes no decisions. Both directions are signed with HMAC-SHA256 over a timestamp and the request body, using `WEBHOOK_SECRET`. Requests older than five minutes and repeated ones are refused, so both clocks must be right. The server answers the bridge at once and does the slow work afterwards.

## Memory

- **Conversations** are LangGraph checkpoints in SQLite, one thread id per conversation. Nothing said in one thread is visible in another. Deleting overwrites the rows and empties SQLite's write-ahead log.
- **Exposure** is stored with the conversation: whether it has contained private data or text from outside. It survives summarizing, and it decides when saving notes and opening pages need approval.
- **Alarms and reminders** are rows in SQLite, shared by all running parts of Jarvis. Each due row is claimed by one of them, so it is announced once.
- **Notes and documents** are separate ChromaDB collections with Voyage embeddings. Ids are derived from the content, which prevents duplicates.
