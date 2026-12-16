# Follow through and Share to Jarvis

Both features use Assistant on your [Mac-backed Daybook](PHONE.md). Keep the Mac awake and the Python server running. Enable a [tool-capable local Ollama model](README.md#start) for planning and extracting meaning from shared material. Capture, check-in timers, and viewing the extracted text work with the local server alone.

## Give Daybook a goal

1. Say **“Siri, Jarvis”** using your [Daybook shortcut](WATCH.md), pause, then say **“Own this until it’s done: Arrange dinner with Alex next week.”** You can also type it in Assistant or tap **Track a goal**.
2. Open **Following up** in the conversation. With a model and connected tools, Daybook can check your calendar and prepare an invitation. Review the actual recipient and message before sending. The item has a default check-in in 24 hours. Tap **Check in** to choose another date and time.
3. To act on Alex’s reply, configure the [read-only IMAP connection](TOOLS.md). On the goal tap **Watch for reply**, enter Alex’s exact email address and a subject phrase such as **Thursday dinner**, and save. You can also include the sender and subject when giving Daybook the goal. The local model can propose the reply watch, a future check-in or closing the goal, each for your approval. For short proposals, say **“Review pending action”** through the voice shortcut, hear the exact details, then repeat the one-use confirmation phrase. Set the watch before the reply arrives. It checks new arrivals in INBOX and uses the first match from that sender with the phrase in its subject. A matching email is a signal to continue, not verification of the sender’s identity or approval to book.
4. When the reply arrives, the assistant brings the goal, prior progress and reply back into the conversation. A booking with a configured [reservation provider](RESERVATIONS.md) still needs review of the specific offer. Without a provider the assistant can prepare a restaurant search to finish on your phone.
5. Tap **View** to inspect the captured text or matched email. **Continue** lets you add an update such as “Alex said Thursday works” if they replied by text or in person. **Check in** or **Watch for reply** sets another one-time trigger. **Finish** closes the item and stops future checks. Ask **“What am I following up on?”** to hear the open list.

Checks resume after the server restarts. Each check-in or matching reply fires once. The Mac polls a configured reply watch roughly once a minute. A pending approval or interrupted turn keeps later work queued. Resolve it in Assistant first. Updates appear in the conversation. To receive an alert for a due check-in or a matching email reply while Daybook is closed, enable [phone notifications](ALERTS.md).

## Share from your phone

**Try it before installing a shortcut.** In the Mac-backed Assistant tap **Share to Jarvis**. Paste a selection or a link, or pick one PNG, JPEG or PDF, then enter your instruction. Try sharing a concert flyer with **“What time does this start, and am I free?”** Daybook saves the item and returns to it when your conversation is available. The private hosted preview can keep a text or goal draft in that browser. Use **Copy** to carry it to your Mac-backed app.

For screenshots and PDFs install the local text readers on the Mac (if you use Homebrew):

```sh
brew install tesseract poppler
```

Restart Daybook from a Terminal where `tesseract` and `pdftotext` are on PATH. The Mac extracts text from the original image or the first eight PDF pages. One file can be up to 4 MiB and the assistant receives up to 12,000 characters. For a scanned PDF without a text layer, share a screenshot of the relevant page. Links are kept as references. Share the page's selected text or a screenshot when you want the assistant to analyze its contents.

### Add Share to Jarvis to the iPhone Share Sheet

1. Complete [private phone setup](PHONE.md). On your iPhone, confirm the Mac's private HTTPS address opens Assistant.
2. In the Daybook folder on your Mac, generate and open the shortcut. Signing sends the generic template to Apple for validation. It contains placeholder URLs and no personal credentials.

   ```sh
   python3 make_shortcut.py --share --sign --output "$HOME/Downloads/Share to Jarvis.shortcut"
   open "$HOME/Downloads/Share to Jarvis.shortcut"
   ```

3. Add it as **Share to Jarvis**. Edit the first **URL** action. Replace `https://daybook.invalid/api/agent/share` with your private Daybook HTTPS address followed by `/api/agent/share`. Turn on iCloud sync for Shortcuts on your Mac and iPhone.
4. In Photos, Files, or Safari, open an item, tap **Share**, then **Share to Jarvis**. Enter the instruction, choose **Text or link** or **Screenshot or PDF**, and allow access to your private Daybook address. A saved receipt means the Mac accepted the item. Open Assistant to see its progress.
5. If your iOS version needs manual setup, create a shortcut with **Show in Share Sheet** enabled. For a text-only version use **Ask for Input** for the instruction, then **Get Contents of URL** at your private share endpoint. Set **POST**, **JSON**, and add two text fields: `instruction` = Provided Input and `text` = Shortcut Input. For files, Base64 Encode the **Shortcut Input**, and use `file_base64` with that result instead of `text`. Use **Get Dictionary Value** for `spoken` and **Show Result** to display the receipt. [Apple’s Share Sheet input guide](https://support.apple.com/guide/shortcuts/input-types-apd7644168e1/ios)

The service stores the instruction and extracted text on the Mac. The supplied file bytes are used for extraction and discarded. The same request ID can be retried without duplicating a capture. The standard shortcut also recognizes identical recent captures for 90 seconds. An unreachable Mac cannot acknowledge a share. Keep the source and retry when connected.
