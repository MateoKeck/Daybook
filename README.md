# Daybook

Daybook brings your work and personal calendar, daily tasks, reminders, weather and assistant requests into one mobile-friendly workspace. Run it on your own computer. The core app uses Python 3.10+ and a browser, with no build step or ChatGPT account required.

## Start on your computer

```sh
git clone https://github.com/MateoKeck/Daybook.git
cd Daybook
python3 server.py
```

Open **http://localhost:8765**. The initial view includes a clearly labeled sample day. Choose **Remove samples** for an empty workspace, then **Add new** to enter your first task or event.

## Use the same workspace on your phone

Follow [the phone setup guide](PHONE.md) to open the app through a private HTTPS address. Both devices share the workspace stored on your computer. Keep the computer awake and the server running. Reload on a second device to pick up edits. If concurrent changes conflict, Daybook keeps a recovery copy in the losing browser’s local storage.

## Calendar and assistant setup

- [Connect Google Calendar and Apple iCloud Calendar](CALENDARS.md). You can select one calendar from each service. The setup guide covers credentials, calendar selection, permissions and recurring-event limits.
- **Assistant** supports built-in commands such as “Remind me to pick up groceries tomorrow at 6 pm” or “What is on my schedule today?” Timed reminders appear while the app is open.
- **Approvals** holds proposed calendar changes. Review the details, then confirm or cancel. To authorize a specific calendar action at the outset, use the exact-action checkbox or the explicit scheduling command shown in Assistant.
- **Optional local AI** uses an installed Ollama model. Start Ollama, run `ollama pull llama3.2`, then start Daybook with `DAYBOOK_OLLAMA_MODEL=llama3.2 python3 server.py` in a macOS or Linux shell. The model interprets requests. The action layer handles approvals.
- **Apps & agents** keeps links to your tools. Messaging, reservations and payments currently produce drafts for review. Live execution requires additional provider integrations.
- **Weather** uses Open-Meteo and defaults to San Francisco. Choose **Use my location** to request weather for your device location.

## Data and hosting

The local Python server stores workspace data and calendar action receipts in SQLite under `~/.daybook`. Calendar credentials live separately under `~/.config/daybook`. The browser caches workspace data on each device. Back up those directories privately. Public source contains only software and fictitious sample items.

The `dist/` directory can also run on static HTTPS hosting. Static hosting supports browser-local tasks, schedules, requests, reviews and weather. Each browser has its own workspace there. Use the Python server for connected calendars, durable shared state and the optional local model.

## Verify

```sh
python3 -m unittest discover -s tests -v
```

Daybook is licensed under [Apache License 2.0](LICENSE).
