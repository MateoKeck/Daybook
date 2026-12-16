# Daybook

A personal executive assistant you can run on your own computer and use from your phone. One conversation can combine tools and carry results from one step to the next. For example, ask it to find a brief in your shared folder, turn it into a one-page Word document, and attach the verified document to an email draft for a contact. You can review the proposed file and recipient on your phone before anything changes or goes out.

Try [teachable routines, personal preferences, music, voice news, meeting notes, social drafts and Mac commands](PERSONAL.md).

You can also replan a busy day, coordinate agents, debrief a meeting, plan a departure, or remember a decision. [Five requests to try on your phone](PERSONAL.md#five-things-to-try-in-assistant).

## Start

With Python 3.10 or newer:

```sh
git clone https://github.com/MateoKeck/Daybook.git
cd Daybook
python3 server.py
```

Open **http://localhost:8765**. The initial Today screen contains sample data. Choose **Remove samples**, then **Add new** to start your own day. Today shows the next timed meeting, the first outstanding task due, the forecast and a microphone for the shared Assistant. Tap a meeting to try a [spoken time correction](PHONE.md#try-a-meeting-move). Weather defaults to San Francisco and can use the browser's location.

**For open-ended conversation on your Mac**, open [Ollama](https://ollama.com/) and install a tool-capable local model. These commands use Qwen3 4B Instruct.

```sh
ollama pull qwen3:4b-instruct
python3 server.py --setup
```

Setup uses the installed model when there is only one, or lets you choose by number. It checks whether Ollama reports tool support and shows which optional connections Daybook recognizes before starting the server. Run it in the terminal where you set any calendar, phone or mail options. If Daybook is already running there, stop it with Control-C first.

To check one model and the connection settings without starting Daybook, run `python3 server.py --check-setup --model qwen3:4b-instruct`. To start with that selection directly, use `python3 server.py --setup --model qwen3:4b-instruct`. The model choice applies to this launch. Missing optional connections do not block startup. Setup contacts Ollama on this computer. Sign-in, provider delivery, and access from your phone still need checking on the devices you use.

For a behavioral test, run `DAYBOOK_OLLAMA_MODEL=qwen3:4b-instruct python3 check_model.py` with your installed model name. The optional model check runs a rehearsal before you connect any accounts. Daybook asks the installed model to find a synthetic brief, read its unique code, and prepare an email containing that code. A pass requires the correct recipient, subject and code at the approval screen. The rehearsal uses a temporary conversation and an in-memory set of three tools. It cannot access your files or send email. Each run generates a new filename and code.

Simple task captures skip the model. You can use a smaller local model for questions about your to-do list. See [model routing and examples](ASSISTANTS.md#keep-routine-turns-small).

If the check passes but a normal conversation times out, the larger set of tools can take longer for a CPU-only model to process. Daybook waits 90 seconds for each local model response by default. To allow six minutes per response, run `export DAYBOOK_OLLAMA_TIMEOUT_SECONDS=360` in the same terminal before starting the server or running the check. The Siri shortcut can acknowledge a saved request while the model continues working.

If your local model reads the information it needs but stops before using the next tool, try running `export DAYBOOK_OLLAMA_AVAILABLE_TOOLS_ONLY=1` before starting Daybook. This sends Ollama only the tools available in the current workspace. For example, an unconnected restaurant search can still prepare a phone handoff, while booking requires a configured provider. Apps & agents and the manual tool list continue to show connection readiness, and important actions still require exact approval. The default sends the full catalog. Unset the variable and restart Daybook to return to that setting.

Open **Assistant**, type a request or choose **Dictate**. The conversation persists across sessions. When the assistant needs to send, book, or modify a file or calendar, it shows the proposed arguments. You can approve, decline, or use **Choose an action** to authorize specified details upfront. If a provider times out after a submission, check the destination before retrying. Without a model, built-in commands and the local tool picker remain available.

Try “Give me my morning briefing. What needs my attention?” In one read, the assistant can see your local and connected calendars, overdue work, tasks and reminders due that day, and the forecast. Each group includes its total and up to five items. The briefing skips sample items and completed tasks. You can follow up in the same conversation to plan around a meeting or prepare a calendar change for review.

To keep working on a goal across days, say **“Own this until it’s done: Arrange dinner with Alex.”** Set a check-in or watch for a reply from a specific sender and subject. To work from another app, use **Share to Jarvis** for a link, selected text, screenshot or PDF. Both appear in the same Assistant conversation. [Follow-through and iPhone Share Sheet setup](FOLLOW.md).

## Connect your devices and apps

| What you want to do | Setup and limits |
|---|---|
| Use the same workspace on your phone and computer | [Private phone setup](PHONE.md). The computer hosts the workspace and must stay awake. |
| Receive private alerts and catch up | [Phone alerts and catch-up](ALERTS.md). Check setup, try a test push, or teach a lunch conflict rule. |
| Speak a request to Siri | [iPhone and Apple Watch shortcut](WATCH.md). The shortcut posts to the same conversation and reads the reply. Your device needs to reach the private server. |
| Ask Claude, ChatGPT, or Muse | [Assistant connections](ASSISTANTS.md). Prepare a prompt for your personal app immediately. Optional Claude and OpenAI API connections return answers in this conversation after approval. |
| Combine work and personal calendars | [Google and Apple iCloud Calendar](CALENDARS.md). Choose one calendar per provider. Local events work immediately. |
| Look up a contact, read an email, or send a message | [Mail, contacts, and files](TOOLS.md). IMAP reading and SMTP sending use accounts you configure. Without a mail account, prepare an unsent draft. |
| Use Apple Mail or an existing Mac shortcut | [Mac tools](MAC.md). Opt in on the Mac that runs Daybook. |
| Read, revise, or create a document | Share a dedicated folder with the server. [Text file setup](TOOLS.md) and [Word and Excel setup](OFFICE.md). |
| Reserve a restaurant table | [Restaurant connections](RESERVATIONS.md). With an authorized booking service, Daybook can check offers and book a specific table after approval. Otherwise it opens a booking service for you to finish. A booking requires a confirmation receipt. |
| Review private fitness totals | [Apple Health, Strava and WHOOP setup](FITNESS.md). Ask for a fitness brief on the Mac-backed app or prepare a question for Strava-connected Claude. |
| Read home sensors or control lights | [Home Assistant setup](HOME.md). Read selected sensors and review an exact light change by phone or Siri. |
| Shop on Amazon | Say “Search Amazon for a meter-long USB-C cable” or “Order paper towels from Amazon.” Daybook prepares a search on Amazon US. For an exact product, use “Find ASIN B012345678 on Amazon” with the product’s real ASIN, or paste a short canonical Amazon US product URL (such as a /dp/ link) after “Search Amazon for”. Choose the item, verify the total and delivery details, and place the order on Amazon. Works in the hosted preview as well as the Mac workspace. |
| Add another app or agent | [Custom tools](EXTENSIONS.md). Register a fixed operator-owned endpoint and typed inputs. Say “Ask my agent Research Desk to …” to send an exact prompt to a configured agent after review. |

## Data

Workspace state, approvals, and conversations are saved locally under `~/.daybook`. Calendar credentials live under `~/.config/daybook`. Your browser caches workspace data on each device. Back up the directories privately. Public source includes fictitious sample items. Set `DAYBOOK_TIMEZONE` to your IANA timezone if the host uses a different one.

You can also host `dist/` as a static site. The static edition supports a browser-local workspace, voice capture where available, built-in commands, email and reservation handoffs, and editing a selected text file. Connected accounts, shared conversation history and multi-tool reasoning require the Python server. Timed task reminders alert while the app is open.

## Development

The Python HTTP server serves a buildless HTML/JS frontend. The assistant runtime in `agent_runtime.py` runs the tool loop and persists decisions. `assistant_tools.py` supplies capabilities from configured adapters.

```sh
python3 -m unittest discover -s tests -v
node --test tests/*.test.cjs
```

The optional phone-sized browser rehearsal uses Playwright with Chromium. Install Playwright and its Chromium browser, or set `DAYBOOK_TEST_CHROMIUM` to an installed Chromium executable. The rehearsal supplies synthetic events, speech transcripts and provider responses.

Tests exercise workflows with temporary files, simulated model replies and provider fixtures. Live provider tests require your accounts and devices. Licensed under [Apache 2.0](LICENSE).
