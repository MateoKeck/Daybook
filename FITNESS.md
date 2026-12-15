# Private fitness brief

Use the Daybook running on your Mac. From Assistant or the [Siri shortcut](WATCH.md), ask **“What’s my fitness brief?”** You can also open **Apps & agents → Fitness → Show fitness brief**. The answer gives the date for each source. The Mac formats the numbers directly, without putting them in the conversation database or sending them to a language model. Siri can speak them aloud; use the on-screen button when you prefer privacy.

## Start with Apple Health

Pick one of these two ways to bring activity totals to your Mac. Neither requires an App Store release.

- **Use an existing export.** In Health on your iPhone, tap **Summary → your picture → Export All Health Data**. Transfer the ZIP privately to your Mac, for example using AirDrop. In the Daybook folder run `python3 fitness.py --import-apple "$HOME/Downloads/export.zip"`, substituting the file you chose. The uncompressed export.xml limit is 1 GiB. For larger exports use the iPhone Shortcut option below. Daybook reads the XML on your Mac and keeps the latest seven dates of exercise minutes and stand hours from the activity ring summaries. The ZIP contains other health information and stays wherever you put it. Do not upload it to Daybook, GitHub, or a chat. Reimport to update. [Apple’s export instructions](https://support.apple.com/guide/iphone/share-your-health-data-iph5ede58c3d/ios)
- **Send exercise minutes from the iPhone.** This shares one daily total. Complete [private phone access](PHONE.md), then build the shortcut below. You control which Health data Shortcuts may read.

1. In Shortcuts create **Update Daybook exercise**. Add **Find Health Samples**, select **Exercise Minutes**, and set **Start Date** to **is today**. If you have overlapping sources, filter to one, such as your Apple Watch. Run it to grant read access.
2. Get the **Value** of the matching samples in minutes. Add **Calculate Statistics → Sum** for the values. If there are no samples, stop the shortcut without submitting a value. Compare the first result against Fitness on your iPhone before relying on it.
3. Add **Current Date** and **Format Date** with custom format `yyyy-MM-dd`. Add **Get Contents of URL** pointing at your private Daybook address plus `/api/fitness/apple`.
4. Choose **POST**, request body **JSON**. Add the text field `day` using the formatted date and the **Number** field `exercise_minutes` using the sum. Add **Show Result** to see the saved receipt. A repeat update replaces that day's exercise total. Run it whenever you want a fresh figure.
5. To remove these Daybook summaries, run `python3 fitness.py --clear-apple` on the Mac using the same `DAYBOOK_DATA_DIR` as your server, if customized. Remove the shortcut or its Health access to stop future updates.

## Use Strava through Claude

Strava offers its own subscriber connector. In the Strava app, open **You → Settings → AI Assistants** and follow the connection steps for Claude. In Daybook choose **Apps & agents → Fitness → Prepare Strava question**. Copy the prepared question and submit it in your connected Claude app. Your activity records and the reply stay in that service; Daybook prepares the question locally. This handoff uses your personal Claude session, even if you have a separate Anthropic API key configured for other Daybook requests.

[Strava connector setup, supported assistants and disconnect steps](https://support.strava.com/en-us/articles/15401531-how-do-i-connect-strava-to-an-ai-assistant) · [Strava API policy](https://www.strava.com/legal/api_policy)

## If you get a WHOOP

The optional read-only adapter displays the latest recovery score and the date WHOOP updated the record. It uses the v2 recovery endpoint and requests no workouts, profile, location, or raw measurements. If WHOOP has not scored the latest record, Daybook reports that status.

1. Register your personal application in the [WHOOP Developer Dashboard](https://developer-dashboard.whoop.com/) and complete WHOOP’s OAuth authorization for `read:recovery`. Use the **access token** from the completed OAuth exchange. A client ID, client secret or membership alone cannot authorize the request. [WHOOP’s step-by-step token walkthrough](https://developer.whoop.com/docs/tutorials/access-token-postman/) · [OAuth reference](https://developer.whoop.com/docs/developing/oauth/) · [WHOOP API reference](https://developer.whoop.com/api/)
2. In the Terminal where you run Daybook, stop the server and enter the following. Paste the access token at the hidden prompt. Keep it out of source control.

   ```sh
   read -rs DAYBOOK_WHOOP_ACCESS_TOKEN
   export DAYBOOK_WHOOP_ACCESS_TOKEN
   python3 server.py --setup
   ```

3. Ask for the fitness brief. This version supports an already-authorized access token. When it expires, renew it through your WHOOP OAuth setup, replace it in the Mac environment, and restart Daybook. For a workspace without Ollama, start with `python3 server.py`.
4. To disconnect, stop the server, run `unset DAYBOOK_WHOOP_ACCESS_TOKEN` and restart Daybook. Revoke access in WHOOP if desired. Daybook fetches the score on request and does not retain the WHOOP response.

The hosted preview includes the setup guide and Strava prompt handoff. Personal totals and device connections use the Mac-backed workspace.
