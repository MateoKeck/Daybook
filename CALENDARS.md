# Connect your calendars

Run setup on the computer that runs Daybook. Both connections are optional. Each points to one calendar, and you can display both together. Google defaults to Work and iCloud to Personal.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Google Calendar

Enable the Google Calendar API in your Google Cloud project, configure the OAuth consent screen and any required test users, and create a **Desktop app** client. Download its client JSON. Run the command below and approve Calendar event access in the browser. A company’s Workspace administrator may need to allow the app.

```sh
python calendar_api.py connect-google --client ~/Downloads/client_secret.json
```

Daybook uses your primary calendar. For a different calendar, set `DAYBOOK_GOOGLE_CALENDAR` to the calendar ID before starting the server. [Google’s desktop setup](https://developers.google.com/workspace/calendar/api/quickstart/python)

## Apple Calendar

This connection reads and writes an **iCloud calendar**. Calendars under “On My Mac” and non-iCloud accounts displayed in the Apple Calendar app are separate. Enable two-factor authentication for your Apple Account, then create an app-specific password. Run setup, enter your Apple Account email and that password at the hidden prompt, and choose one of the calendars returned by iCloud.

```sh
python calendar_api.py connect-apple
```

Alternatively set `DAYBOOK_APPLE_EMAIL`, `DAYBOOK_APPLE_PASSWORD`, and `DAYBOOK_APPLE_CALENDAR` in the server environment. Use the calendar’s exact display name. Recurring iCloud appointments appear in the agenda. Edit these appointments in Apple Calendar to preserve the series. [Apple’s password instructions](https://support.apple.com/en-us/102654)

## Local settings

Run `python calendar_api.py status` to see which connections have local configuration. The next calendar read tests the actual credentials. Setup saves Google and Apple credentials in owner-only files under `~/.config/daybook`. Set `DAYBOOK_CONFIG_DIR` to select another private directory outside the source tree. Keep your server on loopback. To disconnect, remove the corresponding token/config file and revoke the app’s access in your provider account. Remove any environment credentials too.

Set `DAYBOOK_GOOGLE_SCOPE` or `DAYBOOK_APPLE_SCOPE` to `work` or `personal` to change grouping. Set `DAYBOOK_TIMEZONE` to an IANA name such as `America/Los_Angeles` for date-only query boundaries. Timed edits use explicit offsets. All-day event end dates are exclusive.
