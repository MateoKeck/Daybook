# Connect Apple Mail and Shortcuts on a Mac

Run Daybook under your logged-in Mac account. These connections use apps already set up on that Mac. They work from the local Assistant’s **Choose an action** menu with or without Ollama.

For an end-to-end example from iPhone or Watch, see [Run something on your Mac mini](PERSONAL.md#run-something-on-your-mac-mini).

## Apple Mail

1. Open Mail and check that the account you want to send from is configured as your default outgoing account.
2. Start Daybook from the project folder with `DAYBOOK_MAC_MAIL=1 python3 server.py`.
3. Choose **mac mail send** in Assistant. Enter one recipient email address, the subject and the complete message. Review the exact action before confirming it. macOS may prompt you to let the process running Daybook control Mail on the Mac. You can manage that permission in **System Settings → Privacy & Security → Automation**.

A successful receipt says **Submitted to Apple Mail**. Mail handles queueing and delivery. Check its Outbox and Sent folders for the message. After an uncertain result, verify those folders before requesting another send. Remove `DAYBOOK_MAC_MAIL` and restart the server to disable this connection.

## Apple Shortcuts

Build and test a shortcut in the Mac Shortcuts app. For example, create a shortcut called **Daybook Add Reminder** that accepts text and uses **Add New Reminder** to put that text in your Personal list. Choose a distinct name and configure the shortcut to complete without interactive prompts when possible.

Create an owner-controlled file outside Daybook’s writable files directory, for example `~/.config/daybook/shortcuts.json`, with the following contents.

```json
[
  {
    "id": "add_reminder",
    "name": "Daybook Add Reminder",
    "effect": "Adds the supplied text as a reminder in my Personal list.",
    "revision": "1"
  }
]
```

Start the local server with these settings in the same terminal.

```sh
chmod 600 "$HOME/.config/daybook/shortcuts.json"
export DAYBOOK_MAC_SHORTCUTS_FILE="$HOME/.config/daybook/shortcuts.json"
python3 server.py
```

Open **Assistant → Choose an action → mac shortcut add reminder**. The approval includes the shortcut name, its stated effect, a configuration fingerprint and any input text. Only shortcuts named in the owner’s allowlist are available. The selected shortcut receives plain text through its **Shortcut Input**. Use inputs as data in your shortcut. Keep commands, destinations, and permission decisions in the locally authored workflow. Changes to a shortcut entry invalidate an earlier proposal for that entry.

The allowlist identifies a shortcut by name. Editing its workflow in Apple Shortcuts does not update Daybook’s configuration automatically. Update the effect and bump its revision before using a changed workflow. A successful shortcut receipt reports command completion. Check the destination app for downstream effects. On timeout or an ambiguous result, Daybook records uncertainty and leaves verification to you.

Remove an entry to disable that shortcut, or unset `DAYBOOK_MAC_SHORTCUTS_FILE` and restart the server to disable the bridge. Invalid allowlists, unavailable executables and unsupported operating systems expose no Shortcut actions.

[Apple’s command-line Shortcuts guide](https://support.apple.com/guide/shortcuts-mac/run-shortcuts-from-the-command-line-apd455c82f02/mac) · [Apple’s Terminal automation guide](https://support.apple.com/guide/terminal/automate-tasks-using-applescript-and-terminal-trml1003/mac)
