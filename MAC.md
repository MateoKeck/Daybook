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

## Keep the Mac mini running after closing Terminal

First run Daybook normally, test the iPhone connection, and stop the foreground server with Control-C. Keep the repository in a stable location in your Mac account. The optional login service uses the same Python and checkout that you install it from.

1. For a plain local workspace, skip to step 3. For remote phone access or connected accounts, run `mkdir -p "$HOME/.config/daybook"`. Create `~/.config/daybook/service.json` as a private file with `(umask 077; touch "$HOME/.config/daybook/service.json")` and `chmod 600 "$HOME/.config/daybook/service.json"`.
2. Edit that file locally with the `DAYBOOK_` settings you use when running Daybook in Terminal. The example below uses fictional values. Use the actual hostname and owner login from [private phone setup](PHONE.md). You can add the installed Ollama model, Mac Shortcuts allowlist, data-directory path and selected connector settings. Keep private credentials out of the repository.

   ```json
   {
     "DAYBOOK_PUBLIC_HOST": "my-mini.example-tailnet.ts.net",
     "DAYBOOK_TAILSCALE_LOGIN": "owner@example.invalid",
     "DAYBOOK_TIMEZONE": "America/Los_Angeles"
   }
   ```

3. On the Mac mini run `python3 mac_startup.py install` and then `python3 mac_startup.py status`. Open your private Daybook URL on the phone. Repeating the install command restarts the service after settings or application changes. If you change Python interpreters, run the uninstall and install commands from the same checkout to register the new interpreter.
4. Keep the Mac awake and signed in. On a Mac desktop, check **System Settings → Energy → Prevent automatic sleeping when the display is off**. This user service starts after login. FileVault or a restart can require someone to unlock and sign in first. Ollama and Tailscale must also be running for the features that use them.
5. To remove only the background service, run `python3 mac_startup.py uninstall`. Your Daybook workspace and connection settings stay in your account.

[Apple’s Mac sleep and wake settings](https://support.apple.com/guide/mac-help/mchle41a6ccd/mac)
