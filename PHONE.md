# Use Daybook on your phone

Your computer runs the calendar connections, action queue, and shared workspace. Keep it awake with Daybook running when you want to use these features from your phone. The server listens on loopback. Tailscale Serve provides a private HTTPS address and identifies the signed-in user to Daybook.

1. Install Tailscale on your computer and phone, sign in on both using the same personal Tailscale account, and turn on the connection. Enable HTTPS for your tailnet if Tailscale prompts you. Your phone must be a user-owned device so Serve can supply its login identity.
2. On the computer, run the following to share the local Daybook port within your tailnet. Use a port or machine without an existing Serve configuration for that HTTPS route.

   ```sh
   tailscale serve --bg http://127.0.0.1:8765
   tailscale serve status
   ```

3. Copy the hostname from the HTTPS address that Serve prints. In the project directory, start Daybook with that hostname and the login name shown for your Tailscale account. Substitute your own values. Keep the existing provider environment settings when restarting an existing server.

   ```sh
   export DAYBOOK_PUBLIC_HOST='my-laptop.example-tailnet.ts.net'
   export DAYBOOK_TAILSCALE_LOGIN='me@example.com'
   python3 server.py --setup
   ```

   Conversational setup prints the phone address and the URL to use in Ask Daybook. For a workspace without a local model, you can still start it with `python3 server.py`.

4. On your phone, open the exact HTTPS address in the Serve output. On iPhone, use Safari’s Share menu and **Add to Home Screen**, enable **Open as Web App** if prompted, and tap **Add**. Launch Daybook from the new icon to open Assistant. On Android, use the browser’s install or home-screen option.

### Try a meeting move

From Assistant, tap **View Today**. Tap the next timed meeting, or open **Calendar** and choose one. Say “Move this to two” using **Dictate**, then say “Actually, two-thirty.” You can also type each phrase and tap **Preview move**. Check the date, both time ranges, calendar and guest list, then tap **Confirm move**. Leaving the draft keeps the original time. Local sample meetings work without an account or model. If browser speech recognition is unavailable, use keyboard dictation. Use **Edit event details** for another date.

The same instance also works at `http://localhost:8765` on your computer. Credentials remain on the computer. Daybook accepts remote requests from the configured Tailscale login. Anyone with access to your unlocked devices or local OS account can use your workspace, so use the computer and phone as personal devices.

## Troubleshooting

- **Page unreachable.** Check that the computer is awake, Tailscale is connected on both devices, and the Python process is running. Verify the destination with `tailscale serve status`. If your tailnet restricts access, allow your phone to reach the computer on HTTPS.
- **Private phone access unavailable.** Confirm both environment settings, restart Python, and open the HTTPS hostname from the Serve output. A tagged device does not supply the user identity required for this setup.
- **Stop phone access.** Run `tailscale serve --bg http://127.0.0.1:8765 off` and verify with `tailscale serve status`. Local access continues while the Python process is running.

[Tailscale Serve and identity headers](https://tailscale.com/docs/features/tailscale-serve) · [Serve CLI reference](https://tailscale.com/docs/reference/tailscale-cli/serve)

## Try a practice day and pick up your work

In Assistant choose **Take a test drive**, or say “Take me for a test drive” in the web app. The practice page works on the hosted preview and on your Mac, without account connections. Two fictional meetings overlap. Move Design review to 11 AM, type or dictate “Actually, make it 2 PM” with your phone keyboard, and check the proposed change. Close and reopen the practice page before confirming. “Where were we?” recalls the proposal. After confirming, review the separate follow-up email and choose whether to send it in practice. Progress stays in that browser. **Start over** resets the practice day.

On the Mac-backed Assistant or through the Ask Daybook shortcut, try these in your real conversation:

- **“Where were we?”** Hear the pending approval, paused question or interrupted turn, plus up to three open follow-ups. “Review pending action” opens the existing approval process.
- **“What did I finish?”** Hear up to four recent confirmed task changes, calendar changes, mail submissions or restaurant bookings from this conversation. A mail receipt confirms acceptance by the mail server.
- **“Brief me for my next meeting.”** Hear the next timed calendar entry in the next seven calendar days and an excerpt from a Daybook meeting note with a matching title. Simultaneous entries are called out.
- **“Find me 30 minutes to focus tomorrow.”** Choose 5–180 minutes today or tomorrow. Daybook checks the local calendar and configured Google and Apple calendars between 9 AM and 6 PM in your Daybook time zone. It gives you an opening and the exact time to request if you want to schedule it.

Finish or decline a pending approval before starting a meeting brief or a focus search. Both recap questions remain available during review. Focus searches treat all-day calendar entries as occupied for their full date range, even when the entry is informational.

These questions work without an LLM API key. Calendar reads require access to any calendars you’ve configured. The practice day uses fictional data throughout.
