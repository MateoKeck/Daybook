# Ask Daybook with Siri and Apple Watch

Say **“Siri, Ask Daybook”**, wait for dictation to start, then ask your question. Shortcuts sends the transcript to your running Daybook server and reads its response aloud. Each invocation uses the same conversation as Assistant on your phone.

To call your assistant **Jarvis**, rename the installed shortcut to **Jarvis** in Shortcuts. Say **“Siri, Jarvis”**, pause for dictation, then give the request. The spoken review phrases are still **“Review pending action”** and **“Confirm Daybook”** followed by the code. This uses Siri as the voice trigger.

For **“Hey Jarvis”** phrase training and spoken news or weather, follow [the hands-free iPhone guide](PERSONAL.md#cooking-with-jarvis).

## Connect the iPhone first

Finish [private phone access](PHONE.md), then send a test request from Assistant on your iPhone. Keep the server awake and running. Explicit requests like “Ask Muse to suggest three dinner ideas” work without a model. Enable the [local model](README.md#start) for open-ended requests. For example, the turn URL for a machine named `my-computer.example-tailnet.ts.net` would be `https://my-computer.example-tailnet.ts.net/api/agent/voice`. Use the actual HTTPS hostname from your setup.

## Install the template from your Mac

1. From the project directory run the following. Apple receives the generic template for validation when signing. The template contains a placeholder hostname and no credentials.

   ```sh
   python3 make_shortcut.py --sign --output "$HOME/Downloads/Ask Daybook.shortcut"
   open "$HOME/Downloads/Ask Daybook.shortcut"
   ```

2. Inspect the four actions, add the shortcut, and name it **Ask Daybook**. Edit **Get Contents of URL** and replace `https://daybook.invalid/api/agent/voice` with your turn URL.
3. Enable iCloud sync for Shortcuts on your Mac and iPhone. On iPhone, run the shortcut, allow dictation and access to your Daybook hostname when prompted, and ask “Prepare for Claude: Suggest three dinner ideas.” Check that you hear a reply and see the turn in Assistant.
4. In the shortcut’s **Details**, enable **Show on Apple Watch**. Open the watch’s Shortcuts app and tap **Ask Daybook**. You can also add it as a watch-face complication.

The generator’s action chain and variable bindings have automated tests. Native signing, import, Siri invocation and watch hardware still need verification on your devices. If your Shortcuts version rejects the template or shows a disconnected variable, create the shortcut directly as described below. [Apple’s shortcut signing guide](https://support.apple.com/guide/shortcuts-mac/apd455c82f02/mac) · [Apple Watch shortcut setup](https://support.apple.com/guide/shortcuts/run-shortcuts-from-apple-watch-apd5888b0858/ios)

## Build it directly on iPhone

In Shortcuts, tap **+**, name it **Ask Daybook**, and add these actions in order.

| Action | Configuration |
| --- | --- |
| Dictate Text | Use your preferred language and stop listening after a pause. |
| Get Contents of URL | Set the URL to your private turn URL. Expand options, choose **POST**, and select **JSON** for Request Body. Add a **Text** field named `text`. Tap its value and select the **Dictated Text** variable from the first action. Add another **Text** field named `session_id` with the literal value `main`. |
| Get Dictionary Value | Choose **Value** for key `spoken`. Set the dictionary input to **Contents of URL**, the output from the preceding action. |
| Speak Text | Select **Dictionary Value** as the text to speak. |

Try the shortcut on iPhone, then enable **Show on Apple Watch** in its Details. [Apple’s JSON request guide](https://support.apple.com/guide/shortcuts-mac/apd58d46713f/mac) · [Apple’s dictionary action guide](https://support.apple.com/guide/shortcuts/apdf01294032/ios)

## Review a request

For a long request, Siri reads a receipt while Daybook continues working. Run **Ask Daybook** again and dictate **“Daybook update”** to hear the latest answer in the same conversation. You can also open Assistant on your phone. Returning to the conversation or reconnecting refreshes its messages. While a saved request is running, the visible conversation checks for the result automatically. Tap **Refresh status** while a request is running, or **Refresh conversation** when the conversation is ready. For a standalone restaurant search without a booking provider, Siri reads the requested details and tells you where to check tables on your phone.

When an action is waiting, run the same shortcut and dictate **“Review pending action.”** For a new local Daybook calendar event, Siri reads the calendar, title, dates and times. For a short plain-text email, Siri reads the delivery method, recipient, subject and entire body aloud. For a short [Claude or OpenAI API request](ASSISTANTS.md), Siri reads the provider, billing notice, model and complete prompt. Longer or multiline requests need review on the phone. Use this where it is appropriate to hear those details.

1. Listen to the full review and its code.
2. Run **Ask Daybook** again. Say **“Confirm Daybook”** followed by the individual digits Siri gave you, or **“Cancel Daybook”** followed by those digits. Each code belongs to that one proposal and expires after five minutes.
3. Ask for **“Daybook update”** to hear the result. A decision can take longer than the shortcut waits. The phone conversation retains the receipt.

For attachments, longer or multiline messages, external calendars, reservations and other complex actions, open Assistant on your phone to see the full proposal. The existing four-action shortcut supports spoken review when it points to `/api/agent/voice`. The review phrases are available with plain dictation. API clients submitting a `request_id` use the regular saved-request path.

If the network drops, check Assistant when you reconnect. A saved voice request can finish after your device disconnects. Requests that never reached the server must be dictated again. The shortcut recognizes an immediate repeat of the same dictation within 90 seconds. An intervening conversation request starts a new turn, so you can confirm a newly reviewed routine. To intentionally ask it twice within that window, use the phone conversation. Custom clients can pass a unique `request_id` and reuse it with the same text on every retry. An accepted ID stays bound to its original text in that conversation. After a server restart Daybook automatically picks up saved requests that had not started; for an interrupted turn open Assistant and check its status before choosing Resume.

If your existing shortcut points to `/api/agent/turn`, update its URL to `/api/agent/voice` to get the fast acknowledgment and retry behavior.

## If the watch cannot reach Daybook

Run the shortcut on iPhone using the same URL. A working phone connection does not establish that the watch can reach the same private HTTPS route. Test dictation and connectivity on the watch in the environment where you plan to use it. If a watch request cannot reach the tailnet host or the server rejects its identity, use Siri on the connected iPhone. No public endpoint or stored login header is required. If speech is blank, temporarily add **Show Result** after the HTTP request and inspect the response for an error or the `spoken` field.
