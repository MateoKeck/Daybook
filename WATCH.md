# Ask Daybook with Siri and Apple Watch

Say **“Siri, Ask Daybook”**, wait for dictation to start, then ask your question. Shortcuts sends the transcript to your running Daybook server and reads its response aloud. Each invocation uses the same conversation as Assistant on your phone.

## Connect the iPhone first

Finish [private phone access](PHONE.md), enable the local assistant model described in [the README](README.md), and send a test request from Assistant on your iPhone. Keep the server awake and running. For example, the turn URL for a machine named `my-computer.example-tailnet.ts.net` would be `https://my-computer.example-tailnet.ts.net/api/agent/voice`. Use the actual HTTPS hostname from your setup.

## Install the template from your Mac

1. From the project directory run the following. Apple receives the generic template for validation when signing. The template contains a placeholder hostname and no credentials.

   ```sh
   python3 make_shortcut.py --sign --output "$HOME/Downloads/Ask Daybook.shortcut"
   open "$HOME/Downloads/Ask Daybook.shortcut"
   ```

2. Inspect the four actions, add the shortcut, and name it **Ask Daybook**. Edit **Get Contents of URL** and replace `https://daybook.invalid/api/agent/voice` with your turn URL.
3. Enable iCloud sync for Shortcuts on your Mac and iPhone. On iPhone, run the shortcut, allow dictation and access to your Daybook hostname when prompted, and ask “What tools can you use?” Check that you hear a reply and see the turn in Assistant.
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

If Daybook prepares an action for approval, open **Assistant** on your phone at the same private address. Check the displayed action and approve or cancel it there. The shortcut sends voice turns and speaks the reply. It has no separate approve action. Daybook saves dictation before responding. Quick answers are spoken immediately. For a longer request, the shortcut speaks an acknowledgment and you can open the same conversation on your phone for the result or an approval. Another request during an active turn gets a spoken busy response.

If the network drops, check Assistant when you reconnect. A saved voice request can finish after your device disconnects. Requests that never reached the server must be dictated again. The shortcut recognizes repeated identical dictation in the same conversation within 90 seconds. To intentionally ask it twice within that window, use the phone conversation. Custom clients can pass a unique `request_id` and reuse it with the same text on every retry. An accepted ID stays bound to its original text in that conversation. After a server restart Daybook automatically picks up saved requests that had not started; for an interrupted turn open Assistant and check its status before choosing Resume.

If your existing shortcut points to `/api/agent/turn`, update its URL to `/api/agent/voice` to get the fast acknowledgment and retry behavior.

## If the watch cannot reach Daybook

Run the shortcut on iPhone using the same URL. A working phone connection does not establish that the watch can reach the same private HTTPS route. Test dictation and connectivity on the watch in the environment where you plan to use it. If a watch request cannot reach the tailnet host or the server rejects its identity, use Siri on the connected iPhone. No public endpoint or stored login header is required. If speech is blank, temporarily add **Show Result** after the HTTP request and inspect the response for an error or the `spoken` field.
