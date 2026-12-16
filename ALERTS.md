# Alerts and catch-up on your phone

Run Daybook on your Mac and open its [private HTTPS address on your phone](PHONE.md). The public source and private hosted preview have no connection to your Mac. Keep the Mac awake for background checks.

## Check the connection and try an alert

1. In the Python environment you use for Daybook, run `python3 -m pip install -r requirements.txt`. Set `DAYBOOK_PUSH_CONTACT` to a contact URI you control such as `mailto:you@example.com`. Restart Daybook with this setting in the environment of the server process. The contact identifies your server to the browser push service. The Mac creates its signing key on first use and stores it in its local assistant database.
2. On iPhone with iOS 16.4 or later, open the private address in Safari, choose **Share → Add to Home Screen**, then launch Daybook from that icon. Open Assistant and tap **Check my setup**. This checks access to the Mac and displays which calendars have local configuration. Verify calendar access by opening Calendar. Try **Dictate** to check what your microphone heard.
3. Tap **Enable alerts**, allow notifications, then tap **Send test alert**. Or lock the phone and tell the Mac-backed Assistant **“Send a test alert.”** A queued test means the Mac accepted your request. Seeing the generic test message on the phone or paired Watch confirms delivery. Focus and notification settings determine where it appears. No App Store listing is required.
4. To stop delivery on a device, open **Check my setup → Turn off alerts** on that device. The phone can receive a push away from the Mac's network. Opening the private conversation still requires the [phone connection](PHONE.md).

Subscriptions enable generic alerts for due goal check-ins, matched replies to an explicit email watch, and enabled lunch alerts. Lock-screen text contains no event names, contacts, or email bodies. Tapping it opens the assistant. Open a lunch suggestion to review the proposed calendar entry. Daybook checks current availability first. Opening an alert or reviewing the entry makes no calendar change.

## Teach a lunch rule

Say **“If a meeting moves into my lunch break, let me know and find another open half hour.”** This rule watches noon to 12:30 p.m. in the Mac’s Daybook time zone. Set `DAYBOOK_TIMEZONE` if you use a different time zone. After the initial baseline, Daybook compares the next seven calendar days about once a minute. New or moved meetings that overlap lunch can trigger an alert. When all configured sources can be read, Daybook looks for the next free 30 minutes that day between 12:30 and 6 p.m. Use **“Stop lunch alerts”** to turn off the rule.

## Ask what changed

Say **“Catch me up since we last spoke.”** The first catch-up enables calendar tracking from the next successful check. Later catch-ups report recorded additions and time changes, scheduled goal check-ins, matching watched replies, and the action currently awaiting approval. Daybook does not scan your entire inbox. A catch-up requires no language model. It leaves a pending approval available for separate review.

Catch-up starts at your previous ordinary conversation request and shows up to five unread updates at a time. Ask again for the next page. Unread pages from that catch-up stay available even if you make another request in between. A first calendar scan establishes a baseline without reconstructing changes made before tracking. Moves outside the seven-day window and deletions are not reported. Say **“Stop calendar catch-up”** to disable general calendar tracking, or **“Start calendar catch-up”** to enable it again. Lunch alerts have their own switch.

[WebKit’s guide to Web Push and Apple Watch notifications](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)
