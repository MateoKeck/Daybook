# Use Daybook as your personal assistant

Your Mac runs Daybook and stores its conversation. Connect your iPhone through the [private phone setup](PHONE.md), then install [Ask Daybook for iPhone and Watch](WATCH.md). Leave the Mac awake and the server running. You can try the built-in requests below without an API key or a model.

## Teach Daybook what matters

1. Say **“Remember my focus music is instrumental jazz.”**
2. Ask **“What do you remember about me?”** or **“What is my focus music?”**
3. Change it with **“Remember my focus music is soft piano.”** Remove it with **“Forget my focus music.”**

You can also say **“I prefer soft piano for focus music.”** If you volunteer the same preference again, Daybook offers to save it. Say **“Remember that preference”** as your next request within 15 minutes to accept. This works for focus music, workout music, meeting length, writing style and reminder time.

Daybook stores an explicitly taught preference in the current conversation on the Mac. Your phone and Watch use the same conversation by default. For planning, Daybook provides the local model with up to three saved preferences whose names match your request. An explicit Claude or ChatGPT delegation uses the prompt shown at approval. Removing a preference stops future automatic recall. Previous conversation messages can still contain what you said. Sharing notes and reading an email cannot teach Daybook a new preference.

## Teach a routine from a conversation

Try this in Assistant on your Mac, or speak each turn through the same [iPhone or Watch shortcut](WATCH.md).

1. Ask **“Help me prepare for a first meeting. Find the open commitments.”** Then ask **“Give me three questions to bring up.”**
2. Say **“Save my last two requests as my call prep routine.”** Daybook reads your directions back. For just the preceding request, say **“Save that as my call prep routine.”**
3. Check the wording for names or dates that belong to only one meeting. To revise the entire draft, say **“Change the routine steps to review the meeting note for the current subject, list open commitments, and give me three questions.”**
4. Say **“Save this routine”** as your next turn within 15 minutes. You can also say **“Discard routine draft.”**
5. Say **“Run my call prep routine for tomorrow’s meeting with Alex.”** The local planner gets the reviewed instructions and current subject. If it asks which meeting, answer directly or say **“For this routine, the afternoon meeting.”** Any email, calendar change, or other important action it proposes uses the ordinary exact-action review.

To teach directly, say **“Teach my call prep routine to list open commitments and suggest three questions.”** This also lets you replace an existing routine after reviewing the new draft. **“Show my routines”** lists names. **“Show my call prep routine”** reads the saved instructions. **“Delete my call prep routine”** asks you to confirm removal.

Daybook stores routines in the conversation on your Mac. Teaching, reviewing, listing, and reading a checklist use zero model calls. To carry out a routine, configure the [local Ollama planner](README.md#start) and connect the sources you want it to use. With no planner configured, Daybook reads the checklist. Its demonstration feature can capture one to three consecutive requests you typed or dictated after installing this version. It can add the kinds of sources used in successful calendar, task-list, or Granola reads. It leaves out retrieved content, tool arguments, and assistant replies. You can enter the directions yourself for older conversations or shared items.

## Ask for music by mood

Say **“Play my focus music on Spotify”** or **“Play mellow jazz for dinner on Spotify.”** Daybook gives you a Siri phrase, and the phone conversation includes an **Open Spotify** link. For playback in one step say **“Hey Siri, play mellow jazz for dinner on Spotify.”** Install Spotify, sign in, and allow Siri to use it when prompted. The supported music player handles playback. Daybook uses the preference you explicitly saved and needs no Spotify API token or listening history.

[Spotify’s Siri and Watch instructions](https://support.spotify.com/us/article/siri-and-spotify/) · [Spotify Developer Policy, section III](https://developer.spotify.com/personal/documentation/policy)

## Cooking with Jarvis

1. In iPhone Shortcuts, run **Ask Daybook** once while unlocked. Allow dictation and access to the Mac’s private HTTPS address. Test **“What’s the weather and the news?”**
2. Open **Settings → Accessibility → Vocal Shortcuts → Set Up** or **Add Action**. Choose **Ask Daybook** if it appears, or choose **Siri Request** and enter **Run Ask Daybook**. Train **“Hey Jarvis”** when prompted.
3. Say **“Hey Jarvis”**, pause for dictation, then **“Tell me the weather and the tech news.”** The trigger is processed on the iPhone. Turn Vocal Shortcuts off in the same menu to stop listening for the trigger.
4. Also try **“Hey Siri, Ask Daybook.”** This works with Siri’s shortcut-launch feature on iPhone and Apple Watch. Practice once with the screen locked to confirm your device’s Siri and shortcut permissions. Actions that open apps can require an unlock.

For a single phrase with no dictation pause, on your Mac run `python3 make_shortcut.py --kitchen --sign`. Open **Kitchen Brief.shortcut**, replace the placeholder URL with the same private `/api/agent/voice` address as Ask Daybook, and run it once. Assign **Kitchen Brief** to a Vocal Shortcut such as **“Jarvis, kitchen update.”** It requests weather and news and speaks the response.

The Mac fetches current weather for the Daybook location and up to three dated Guardian headlines from your selected world, US, technology, or business feed. Ask **“What’s the business news?”** to choose a section. The Mac refreshes headlines after five minutes. During an outage it identifies the last successful check and uses earlier results for up to two hours. The phone conversation links to the publisher for each story. A direct voice briefing reads the headlines aloud. These requests use no language model. The hosted preview links to the news site. Live fetches run on your Mac.

[Apple Vocal Shortcuts](https://support.apple.com/guide/iphone/use-vocal-shortcuts-iph7f242ea2c/ios) · [Run shortcuts with Siri](https://support.apple.com/guide/shortcuts/run-shortcuts-with-siri-apd07c25bb38/ios) · [The Guardian’s personal RSS feeds](https://www.theguardian.com/help/feeds)

## Meeting notes and social drafts

- **“Save a meeting note called Product review: We picked the June date. Alex owns the first draft.”**
- **“Show my meeting notes.”** Then **“Read my meeting note Product review.”**
- With the local model running, ask **“Use meeting note Product review to propose my next tasks.”**
- **“Save a social draft called Launch announcement: Here is the text I’m working on.”** Then **“Show my social drafts.”** A saved social draft stays on the Mac.

### Read a Granola summary

Create a personal API key on a supported Granola Business or Enterprise account. Set `DAYBOOK_GRANOLA_API_KEY` in the Mac server’s environment, then restart Daybook. Ask **“Show my latest Granola notes”**. Use the returned ID with **“Read Granola note [ID]”**, or ask your local planner to find and summarize a named recent meeting. Daybook requests the published summary. Transcripts, private scratch notes and attendee details are left out of the tool result. Without a key, dictate or paste selected notes using the local command above. Daybook itself does not record meetings.

[Granola personal API](https://docs.granola.ai/api-reference/list-notes) · [Granola API plan requirements](https://www.granola.ai/blog/granola-api-for-enterprise-audit-api-usage-analytics-and-compliance-archives)

### Schedule with Metricool

On an API-enabled Metricool plan, copy your API token from account settings and the user and brand IDs from the Metricool brand URL. Set `DAYBOOK_METRICOOL_TOKEN`, `DAYBOOK_METRICOOL_USER_ID`, and `DAYBOOK_METRICOOL_BRAND_ID` only on the Mac. Restart Daybook. Ask the local planner to schedule a named social draft, or open **Assistant → Choose an action → Metricool schedule post**. Review the complete text, network, account/brand, and future time with UTC offset. A successful receipt means Metricool accepted the schedule. You can check actual publication in Metricool. A timeout or missing receipt requires checking the scheduler before trying again.

[Metricool API setup, supported plans and scheduler](https://help.metricool.com/basic-guide-for-api-integration-r97af)

## Run something on your Mac mini

Create a Mac shortcut named **Meeting Setup** with just **Open App → Calendar** and register it using the [Mac Shortcuts guide](MAC.md). From your phone or Watch ask **“What can my Mac do?”**, then **“Run my Meeting Setup on my Mac mini.”** Say **“Review pending action.”** Listen for the shortcut name, effect, any input and the one-time code, then repeat the confirmation phrase. Your Mac checks that the configured action still matches the proposal before starting it. A short, single-line input can be reviewed aloud. Longer inputs use the phone review screen. macOS may ask for permission on first use. Calendar opens on the Mac running Daybook.

## Five things to try in Assistant

Open **Assistant → Try asking Daybook**, or dictate a request with **Ask Daybook** on iPhone or Watch. Free-form conversation uses a tool-capable Ollama model running on your Mac. **Choose an action** also works with the model off. Your phone and Watch must be able to reach the Mac. The hosted preview can show the interface. Your private records live on the Mac.

- **Replan after an overrun.** “My day just changed. I have until 5. Fit a 45-minute workout and 30 minutes of errands around my meetings.” Then try “Keep the workout, push the errands.” Daybook reads the local and configured calendars, shows which tasks fit and keeps the result as a draft. All-day entries appear for context. Timed events reserve their hours. Ask to put an item on your calendar when you are ready to review the exact change.
- **Give two agents different jobs.** “Coordinate agents: Claude: Suggest two picnic menus for four | ChatGPT: Compare vegetarian options for four.” Replace either name with a connected agent such as “my agent research”. Daybook shows each destination and prompt for separate approval. It returns attributed replies and compares them when the local model is available. Each vendor can charge for its approved request. Set up at least two [callable text agents](ASSISTANTS.md). Personal app handoffs such as Muse require manual submission.
- **Debrief on the walk back.** “Debrief the Atlas kickoff. I promised to draft the agenda by Friday. Sam will confirm the room. I’m waiting on the headcount. Draft a short follow-up.” Review the extracted items together. Saving creates your tasks and records the other commitments, dependencies and unsent draft. Later, say “Show my debrief for Atlas kickoff.” Sending a follow-up requires a separate exact email approval.
- **Work backward from dinner.** “Get me out the door for dinner at 7. Travel takes 35 minutes. Give me 10 minutes to wrap up and nudge me then.” Expect a 6:15 wrap-up and a 6:25 departure. Give a destination and a date if needed. Daybook uses the travel estimate you supply. You can also say “Remember my travel buffer is 10 minutes.” A notification requires an approved nudge, an awake Mac and [phone alerts](ALERTS.md) in the main conversation. “Show my nudges” lists pending reminders. A missed departure appears in catch-up.
- **Remember a decision and its reasoning.** “Remember this decision about the desk. I chose to keep mine because the larger one would crowd the room. Revisit it on February 1 at 9 AM.” Review the choice, reason and date. “What did I decide about the desk?” recalls the saved record without calling a model. Updating the reason preserves a scheduled revisit. You can cancel its nudge separately.
