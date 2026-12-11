# Use another assistant from Daybook

Open **Assistant** and type or dictate **“Ask Muse to suggest three dinner ideas for Friday.”** Daybook prepares the exact prompt. Tap **Copy request**, open Muse, paste it and submit it yourself. Say **“Prepare for Claude: …”** or **“Prepare for ChatGPT: …”** to get the same copy-and-open card, even with an API connected. All three personal-app handoffs also work in the static web app. This lets you pick a personal chat or project in the destination. Opening the link alone shares no prompt. Muse here means Muse from Meta.

With the [private phone connection](PHONE.md) and [Ask Daybook shortcut](WATCH.md), Siri can prepare the request on your Mac and the card will appear in the same conversation on your iPhone. The installed Home Screen app opens Assistant. Explicitly addressed requests work without Ollama. Open-ended multi-step planning uses the local model.

## Get an answer in Daybook

On the Mac running Daybook, set the corresponding pair in the server's environment. Keep the actual keys out of Git and browser settings. Choose a text model your API account can use.

| Destination | API key variable | Model ID variable |
| --- | --- | --- |
| Claude via Anthropic | `DAYBOOK_ANTHROPIC_API_KEY` | `DAYBOOK_ANTHROPIC_MODEL` |
| ChatGPT via OpenAI | `DAYBOOK_OPENAI_API_KEY` | `DAYBOOK_OPENAI_MODEL` |

Restart the server in that environment. In Assistant, ask **“Ask Claude: Give me three questions to open a planning meeting.”** Daybook shows the model and exact prompt for review. Confirm to send it, or decline to keep it local. The API may charge your account. Only that prompt goes into the API request, with an output limit of 1,024 tokens. The API returns a text reply in Daybook. It has no access to your personal chats or projects through this connection. If the outcome is uncertain, check the provider before repeating the request.

For a short single-line request via Siri, say **“Review pending action”** and follow the spoken confirmation. Use **“Prepare for ChatGPT: …”** to get a personal-app handoff even when the API is configured. Muse uses the personal-app handoff.

[Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) · [OpenAI Responses API](https://platform.openai.com/docs/api-reference/responses/create) · [Muse](https://applink.muse.ai/)
