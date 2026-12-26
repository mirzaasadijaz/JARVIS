# Tool inventory

Generated from `core/policy.py` with `python run_cli.py tools --markdown`. A test fails if this file is out of date.

39 tools. *Approval* is whether a person must confirm the call. *Who* is whose messages can trigger it.

| Group | Tool | What it can do | Approval | Who | Needs in `.env` |
|---|---|---|---|---|---|
| Weather | `get_weather` | reads a public API | no | owner, contacts | `OPENWEATHERMAP_API_KEY` |
| Weather | `get_forecast` | reads a public API | no | owner, contacts | `OPENWEATHERMAP_API_KEY` |
| Desktop | `take_screenshot` | reads your screen | no | owner, at the computer | nothing |
| Desktop | `click_at` | controls the mouse | always | owner, at the computer | nothing |
| Desktop | `type_text` | controls the keyboard | always | owner, at the computer | nothing |
| Desktop | `press_key` | controls the keyboard | always | owner, at the computer | nothing |
| Desktop | `open_application` | starts a program | always | owner, at the computer | nothing |
| Desktop | `read_clipboard` | reads your clipboard | always | owner, at the computer | nothing |
| Desktop | `write_clipboard` | replaces your clipboard | always | owner, at the computer | nothing |
| WhatsApp | `send_whatsapp_message` | sends a message as you | always | owner | `WHATSAPP_ENABLED`, `WEBHOOK_SECRET` |
| WhatsApp | `send_whatsapp_voice_note` | sends a message as you | always | owner | `WHATSAPP_ENABLED`, `WEBHOOK_SECRET`, `ELEVENLABS_API_KEY` |
| Scheduling | `set_alarm` | adds a local alarm | no | owner | nothing |
| Scheduling | `schedule_reminder` | adds a local reminder | no | owner | nothing |
| Scheduling | `list_reminders` | reads local reminders | no | owner | nothing |
| Scheduling | `cancel_reminder` | removes a local reminder | no | owner | nothing |
| Memory | `save_note` | stores a note | after untrusted data | owner | `VOYAGE_API_KEY` |
| Memory | `search_notes` | reads your notes | no | owner | `VOYAGE_API_KEY` |
| Memory | `list_notes` | reads your notes | no | owner | `VOYAGE_API_KEY` |
| Memory | `delete_note` | deletes a note | always | owner | `VOYAGE_API_KEY` |
| Email | `send_email` | sends an email as you | always | owner | `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` |
| Email | `search_inbox` | reads your inbox | no | owner | `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` |
| Social | `post_to_instagram` | publishes a public post | always | owner | `META_PAGE_ACCESS_TOKEN`, `INSTAGRAM_BUSINESS_ACCOUNT_ID` |
| Social | `post_to_facebook_page` | publishes a public post | always | owner | `META_PAGE_ACCESS_TOKEN` |
| Research | `search_wikipedia` | reads a public site | no | owner, contacts | nothing |
| Research | `web_search` | reads a public API | no | owner | `SERPAPI_API_KEY` |
| Maps | `geocode` | reads a public API | no | owner, contacts | nothing |
| Maps | `get_directions` | reads a public API | no | owner, contacts | nothing |
| Browser | `browser_navigate` | opens a public web page | after private + untrusted data | owner | nothing |
| Browser | `browser_click` | clicks on a web page | always | owner | nothing |
| Browser | `browser_type` | types into a web page | always | owner | nothing |
| Browser | `browser_get_text` | reads the open page | no | owner | nothing |
| Browser | `browser_get_html` | reads the open page | no | owner | nothing |
| Files | `read_file` | reads allowed folders | no | owner | nothing |
| Files | `write_file` | writes in allowed folders | always | owner | nothing |
| Files | `apply_patch` | edits in allowed folders | always | owner | nothing |
| Documents | `ingest_local_file` | indexes a file from allowed folders | no | owner | `VOYAGE_API_KEY` |
| Documents | `search_documents` | reads indexed files | no | owner | `VOYAGE_API_KEY` |
| Documents | `list_documents` | reads indexed file names | no | owner | `VOYAGE_API_KEY` |
| Documents | `delete_document` | removes a file from the index | always | owner | `VOYAGE_API_KEY` |
