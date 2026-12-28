# Security

JARVIS is an experiment for one person on their own computer. It has not had an independent security review.

## What it defends against

| Threat | Defence | What remains |
|---|---|---|
| A document, web page, email or message contains instructions | Outside text is marked as data. Sensitive tools wait for you, whatever the model was told | The model can still be misled in what it says, and can use tools that need no approval |
| Your private data is sent out through a web address | Once a conversation holds both private data and outside text, opening a page needs approval | `web_search`, maps, weather and Wikipedia queries also leave the computer and are not covered by this rule |
| A stranger writes on WhatsApp | No reply unless you allowed them. Allowed people reach 5 public, read-only tools, and their files are refused | Allowed people cost you model usage |
| Someone speaks to an unlocked computer | PIN after the wake word, lockout after wrong tries, relock after silence, approval by click | Anyone in the room can talk to it while it is unlocked |
| The model edits the wrong files | Allowed folders only, links resolved, credentials and databases refused, approval for writing | Anything inside the allowed folders can be read |
| A page reaches services on your network | The browser connects through a local proxy that looks up every address, refuses local and private ones, and connects to exactly the address it checked. This covers redirects and changing DNS answers | Public sites can still see your IP address |
| Forged requests to the server or bridge | HMAC signatures with a timestamp, each accepted once, local addresses only, size and rate limits | The list of accepted requests is lost on a restart, so a request less than five minutes old could then be repeated |
| Keys in logs or in the model's context | Known key formats and phone numbers are masked | Unusual key formats can be missed |
| Runaway cost | Limits per message and a daily cap | The cap is an estimate and leaves out some costs |

Approval always shows the exact arguments. Over WhatsApp there is no approval, so sensitive actions are declined even for you.

## Known gaps

- `data/` is not encrypted. It is readable only by your user account where the system supports it.
- A tool that timed out may still finish in the background.
- The WhatsApp bridge's saved session gives full access to the account.

## Your part

- Never commit `.env`, `data/` or `whatsapp_bridge/.wwebjs_auth/`. `.gitignore` covers them.
- Keep `SERVER_HOST` and `BRIDGE_HOST` at `127.0.0.1` unless you need otherwise.
- If a key leaks, replace it at the provider. Deleting it from Git is not enough.
- Keep `JARVIS_FILE_ROOTS` as small as you can.

## Reporting a problem

Please use **Security > Report a vulnerability** on the GitHub repository if it is available. Otherwise open an issue that says you found a security problem, without the details.
