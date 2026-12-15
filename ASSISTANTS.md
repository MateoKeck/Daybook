# Use another assistant from Daybook

Open **Assistant** and type or dictate **“Ask Muse to suggest three dinner ideas for Friday.”** Daybook prepares the exact prompt. Tap **Copy request**, open Muse, paste it and submit it yourself. Say **“Prepare for Claude: …”** or **“Prepare for ChatGPT: …”** to get the same copy-and-open card, even with an API connected. All three personal-app handoffs also work in the static web app. This lets you pick a personal chat or project in the destination. Opening the link alone shares no prompt. Muse here means Muse from Meta.

With the [private phone connection](PHONE.md) and [Ask Daybook shortcut](WATCH.md), Siri can prepare the request on your Mac and the card will appear in the same conversation on your iPhone. The installed Home Screen app opens Assistant. Explicitly addressed requests work without Ollama. Open-ended multi-step planning uses the local model.

## Keep routine turns small

Say **“Add a work task to buy printer paper tomorrow.”** The Mac saves the task in Daybook and reads back its list and due date without calling a language model. With no date it uses today in the Mac’s configured Daybook time zone. A compound request such as **“Look over my tasks and calendar, find a free hour, and propose a focus block”** goes to the regular planner with Daybook’s existing action approvals.

For a self-contained question like **“Which of my work tasks are due tomorrow?”**, Daybook sends only the current turn and the task-list tool. To run these questions on a smaller model, install a tool-capable model in Ollama on the Mac, set `DAYBOOK_OLLAMA_FAST_MODEL` to its installed name alongside `DAYBOOK_OLLAMA_MODEL`, and restart Daybook. Use a locally installed model for local inference. Daybook checks that the small model supports tools and uses local inference before sending the request. If the optional model is unset or fails that check, Daybook uses the regular model with the same read-only tool. Earlier conversation and the full tool catalog stay available for multi-step requests. An explicit request for Claude or ChatGPT still uses the named assistant and its review screen.

## Get an answer in Daybook

On the Mac running Daybook, set the corresponding pair in the server's environment. Keep the actual keys out of Git and browser settings. Choose a text model your API account can use.

| Destination | API key variable | Model ID variable |
| --- | --- | --- |
| Claude via Anthropic | `DAYBOOK_ANTHROPIC_API_KEY` | `DAYBOOK_ANTHROPIC_MODEL` |
| ChatGPT via OpenAI | `DAYBOOK_OPENAI_API_KEY` | `DAYBOOK_OPENAI_MODEL` |

Restart the server in that environment. In Assistant, ask **“Ask Claude: Give me three questions to open a planning meeting.”** Daybook shows the model and exact prompt for review. Confirm to send it, or decline to keep it local. The API may charge your account. Only that prompt goes into the API request, with an output limit of 1,024 tokens. The API returns a text reply in Daybook. It has no access to your personal chats or projects through this connection. If the outcome is uncertain, check the provider before repeating the request.

For a short single-line request via Siri, say **“Review pending action”** and follow the spoken confirmation. Use **“Prepare for ChatGPT: …”** to get a personal-app handoff even when the API is configured. Muse uses the personal-app handoff.

[Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) · [OpenAI Responses API](https://platform.openai.com/docs/api-reference/responses/create) · [Muse](https://applink.muse.ai/)
