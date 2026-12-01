# Daybook

A personal executive assistant you can run on your own computer and use from your phone. One conversation can combine tools and carry results from one step to the next. For example, ask it to find a brief in your shared folder, turn it into a one-page Word document, and attach the verified document to an email draft for a contact. You can review the proposed file and recipient on your phone before anything changes or goes out.

## Start

With Python 3.10 or newer:

```sh
git clone https://github.com/MateoKeck/Daybook.git
cd Daybook
python3 server.py
```

Open **http://localhost:8765**. The initial Today screen contains sample data. Choose **Remove samples**, then **Add new** to start your own day. The daily view combines your calendar, tasks, reminders and forecast. Weather defaults to San Francisco and can use the browser's location.

**For open-ended conversation**, install [Ollama](https://ollama.com/) on the same computer, run a model that supports tools, and restart Daybook with the model name. For example, with Ollama running:

```sh
ollama pull llama3.2
export DAYBOOK_OLLAMA_MODEL=llama3.2
python3 check_model.py
python3 server.py
```

The optional model check runs a rehearsal before you connect any accounts. Daybook asks the installed model to find a synthetic brief, read its unique code, and prepare an email containing that code. A pass requires the correct recipient, subject and code at the approval screen. The rehearsal uses a temporary conversation and an in-memory set of three tools. It cannot access your files or send email. Each run generates a new filename and code.

If the check passes but a normal conversation times out, the larger set of tools can take longer for a CPU-only model to process. Daybook waits 90 seconds for each local model response by default. To allow six minutes per response, run `export DAYBOOK_OLLAMA_TIMEOUT_SECONDS=360` in the same terminal before starting the server or running the check. The Siri shortcut can acknowledge a saved request while the model continues working.

Open **Assistant**, type a request or choose **Dictate**. The conversation persists across sessions. When the assistant needs to send, book, or modify a file or calendar, it shows the proposed arguments. You can approve, decline, or use **Choose an action** to authorize specified details upfront. If a provider times out after a submission, check the destination before retrying. Without a model, built-in commands and the local tool picker remain available.

## Connect your devices and apps

| What you want to do | Setup and limits |
|---|---|
| Use the same workspace on your phone and computer | [Private phone setup](PHONE.md). The computer hosts the workspace and must stay awake. |
| Speak a request to Siri | [iPhone and Apple Watch shortcut](WATCH.md). The shortcut posts to the same conversation and reads the reply. Your device needs to reach the private server. |
| Combine work and personal calendars | [Google and Apple iCloud Calendar](CALENDARS.md). Choose one calendar per provider. Local events work immediately. |
| Look up a contact, read an email, or send a message | [Mail, contacts, and files](TOOLS.md). IMAP reading and SMTP sending use accounts you configure. Without a mail account, prepare an unsent draft. |
| Use Apple Mail or an existing Mac shortcut | [Mac tools](MAC.md). Opt in on the Mac that runs Daybook. |
| Read, revise, or create a document | Share a dedicated folder with the server. [Text file setup](TOOLS.md) and [Word and Excel setup](OFFICE.md). |
| Reserve a restaurant table | [Restaurant connections](RESERVATIONS.md). With an authorized booking service, Daybook can check offers and book a specific table after approval. Otherwise it opens a booking service for you to finish. A booking requires a confirmation receipt. |
| Add another app or agent | [Custom tools](EXTENSIONS.md). Register a fixed operator-owned endpoint and typed inputs. It becomes available to the same conversation. |

## Data

Workspace state, approvals, and conversations are saved locally under `~/.daybook`. Calendar credentials live under `~/.config/daybook`. Your browser caches workspace data on each device. Back up the directories privately. Public source includes fictitious sample items. Set `DAYBOOK_TIMEZONE` to your IANA timezone if the host uses a different one.

You can also host `dist/` as a static site. The static edition supports a browser-local workspace, voice capture where available, built-in commands, email and reservation handoffs, and editing a selected text file. Connected accounts, shared conversation history and multi-tool reasoning require the Python server. Timed task reminders alert while the app is open.

## Development

The Python HTTP server serves a buildless HTML/JS frontend. The assistant runtime in `agent_runtime.py` runs the tool loop and persists decisions. `assistant_tools.py` supplies capabilities from configured adapters.

```sh
python3 -m unittest discover -s tests -v
```

Tests exercise workflows with temporary files, simulated model replies and provider fixtures. Live provider tests require your accounts and devices. Licensed under [Apache 2.0](LICENSE).
