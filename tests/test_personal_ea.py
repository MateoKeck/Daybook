"""Phone-to-Mac rehearsals with synthetic notes, fake providers and a mocked Mac command."""
from datetime import datetime, timezone
from email.utils import format_datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape

from agent_runtime import AgentRuntime
import kitchen_brief
import mac_tools
import personal_context
import voice_review
import work_connectors


class PersonalEATests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,{"DAYBOOK_DATA_DIR":tmp.name},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.model=Mock(return_value={"content":"A planning suggestion."})
        self.rt=AgentRuntime(self.root/"agent.sqlite",model=self.model)

    def ask(self,text):
        return self.rt.turn("main",text)["messages"][-1]["content"]

    def test_remember_recall_update_and_forget_across_restarts(self):
        self.ask("Remember that my focus music is instrumental jazz.")
        self.ask("Remember my dinner time is six.")
        self.rt=AgentRuntime(self.root/"agent.sqlite",model=self.model)
        self.assertIn("instrumental jazz",self.ask("What do you remember about me?"))
        self.assertEqual(self.ask("What is my focus music?"),"instrumental jazz")
        self.ask("Remember my focus music is soft piano.")
        spoken=self.rt.voice("main","Play my focus music on Spotify")["spoken"]
        self.assertIn("soft piano on Spotify",spoken)
        self.assertTrue(self.rt.get("main")["messages"][-1]["spotify_handoff"])
        self.assertNotIn("six",spoken)
        self.model.assert_not_called()
        self.ask("Help me plan focus music for writing.")
        prompt=str(self.model.call_args.args[0])
        self.assertIn("soft piano",prompt)
        self.assertNotIn("instrumental jazz",prompt)
        self.assertNotIn("dinner time",prompt)
        self.ask("Forget my focus music.")
        self.ask("Suggest focus music for writing.")
        self.assertNotIn("soft piano",str(self.model.call_args.args[0]))
        self.assertNotIn("focus music",self.rt.turn("other","Show my preferences")["messages"][-1]["content"].split("Try")[0])
        self.assertIsNone(personal_context.music({},"Find my meeting notes and then email them"))
        self.assertEqual(self.rt.get("main")["status"],"ready")

    def test_compound_preference_does_not_hide_the_other_request(self):
        self.ask("Remember my writing style is concise and friendly.")
        self.ask("Remember my email style is clear and text-free.")
        self.ask('Remember my favorite quote is "Hello, send my love to Alex."')
        self.assertIn("remember",self.ask("Remember my presentation style is explain the problem then show the examples"))
        self.assertIn("remember",self.ask("Remember my hobbies are cooking and open water swimming"))
        self.assertIn("remember",self.ask("Remember my layout is explain the problem then show the calendar layout"))
        self.assertIn("remember",self.ask("Remember my editing workflow is draft the text then summarize the social draft for LinkedIn"))
        self.assertIn("remember",self.ask("Remember my meeting workflow is draft the text then summarize the meeting note Rehearsal"))
        self.assertIn("remember",self.ask("Remember my editing process is draft the text then summarize the social draft for LinkedIn"))
        for text in (
            "Remember my focus music is jazz and send my notes to Alex",
            "Forget my writing style and then email my notes",
            "Remember my city is Seattle; book a dinner reservation",
            "Remember my focus music is jazz and play my focus music on Spotify",
            "Remember my focus music is jazz, then play my focus music on Spotify",
            "Remember my focus music is jazz then play my focus music on Spotify",
            "Remember my city is Seattle and show my meeting notes",
            "Remember my city is Seattle and read Granola note not_12345678901234",
            "Remember my city is Seattle and show my latest Granola notes",
            'Remember my city is "Seattle and then book a table',
            "Remember my city is Seattle. Send my notes to Alex",
            "Remember my city is Seattle and also send my notes to Alex",
            "Remember my city is Seattle and can you send my notes to Alex",
            "Remember my city is Seattle and will you send my notes to Alex",
            "Remember my city is Seattle and summarize meeting note Rehearsal",
            "Remember my city is Seattle and summarize social draft LinkedIn",
            "Remember my editing workflow is draft the text then summarize the social draft for LinkedIn and send my notes",
            "Remember my editing workflow is draft then summarize the social draft for LinkedIn (and send my notes to Alex)",
            'Remember my favorite quote is "Hello, send my love to Alex.", then play jazz',
            'Remember my monitor size is 27" and send my notes to Alex',
        ):
            with self.subTest(text=text):
                answer=self.ask(text)
                self.assertIn("separately",answer)
                self.assertEqual(self.rt._load("main")["preferences"],{"writing style":"concise and friendly", "email style":"clear and text-free", "favorite quote":'"Hello, send my love to Alex."', "presentation style":"explain the problem then show the examples", "hobbies":"cooking and open water swimming", "layout":"explain the problem then show the calendar layout", "editing workflow":"draft the text then summarize the social draft for LinkedIn", "meeting workflow":"draft the text then summarize the meeting note Rehearsal", "editing process":"draft the text then summarize the social draft for LinkedIn"})
        self.assertIn("separately",self.rt.voice("main","Remember my city is Paris and then schedule dinner")["spoken"])
        self.assertEqual(self.rt._load("main")["preferences"],{"writing style":"concise and friendly", "email style":"clear and text-free", "favorite quote":'"Hello, send my love to Alex."', "presentation style":"explain the problem then show the examples", "hobbies":"cooking and open water swimming", "layout":"explain the problem then show the calendar layout", "editing workflow":"draft the text then summarize the social draft for LinkedIn", "meeting workflow":"draft the text then summarize the meeting note Rehearsal", "editing process":"draft the text then summarize the social draft for LinkedIn"})
        self.model.assert_not_called()

    def test_preference_keys_and_playback_use_their_own_grammars(self):
        self.ask("Remember my work and play balance is equal.")
        self.assertEqual(self.ask("What is my work and play balance?"), "equal")
        self.ask("Remember my hobbies are reading and book collecting.")
        self.assertEqual(self.ask("What are my hobbies?"), "reading and book collecting")
        self.ask("Remember my hobbies are reading and book collecting on weekends.")
        self.assertEqual(self.ask("What are my hobbies?"), "reading and book collecting on weekends")
        self.assertIn("separately", self.ask("Remember my hobbies are reading and book collecting on weekends and book a table"))
        self.ask("Remember my preferred channels are email and text messages.")
        self.assertEqual(self.ask("What are my preferred channels?"), "email and text messages")
        self.assertIn("separately", self.ask("Remember my preferred channels are email and text Alex"))
        for phrase in ("'Respect the artists' and writers' work and send my regards'",
                       "‘Respect the artists’ and writers’ work and send my regards’",
                       "‘Respect the artists’ work and send my regards’",
                       "'Respect the artists' work and send my regards'"):
            self.ask("Remember my favorite quote is " + phrase)
            self.assertEqual(self.ask("What is my favorite quote?"), phrase)
            self.assertIn("separately", self.ask("Remember my favorite quote is " + phrase + " and send my notes"))
        for command in ("put on my focus music on Spotify", "find my focus music on Spotify",
                        'put on "jazz"', 'find “music”', "book a dinner reservation",
                        "show my preferences", "show my saved preferences"):
            with self.subTest(command=command):
                self.assertIn("separately", self.ask("Remember my city is Seattle and " + command))
        self.assertIn("separately", self.ask("Forget my work and play balance and send my notes"))
        self.assertEqual(self.ask("What is my work and play balance?"), "equal")
        self.assertIn("Removed", self.ask("Forget my work and play balance"))
        self.assertIsNone(personal_context.music({}, "find my music notes"))
        self.assertNotIn("city", self.rt._load("main")["preferences"])
        self.model.assert_not_called()

    def test_voice_distinguishes_song_titles_from_procedure_steps(self):
        self.ask("Remember my favorite song is Write Me a Letter.")
        for link in ("then", "and then"):
            with self.subTest(link=link):
                spoken = self.rt.voice("main", f"Remember my favorite song is write me a letter {link} "
                                       "summarize meeting note Rehearsal")["spoken"]
                self.assertIn("separately", spoken)
                self.assertEqual(self.ask("What is my favorite song?"), "Write Me a Letter")

        steps = "collect feedback and then summarize the meeting note Rehearsal"
        self.ask("Remember my editing process is " + steps)
        self.assertEqual(self.ask("What is my editing process?"), steps)
        for extra in (" and send my notes", " (and please send my notes)", "; book dinner"):
            self.assertIn("separately", self.ask("Remember my editing process is " + steps + extra))
            self.assertEqual(self.ask("What is my editing process?"), steps)
        self.assertIn("separately", self.ask("Remember my editing process is draft "
                                             "then could you summarize the meeting note Rehearsal"))
        self.assertIn("separately", self.ask("Forget my editing process then summarize meeting note Rehearsal"))
        literal = '"Write Me a Letter and Then Summarize Meeting Note Rehearsal"'
        self.ask("Remember my favorite song is " + literal)
        self.assertEqual(self.ask("What is my favorite song?"), literal)
        self.assertIsNone(self.rt.get("main")["pending"])
        self.model.assert_not_called()

    def test_music_names_keep_delimiters_and_reject_document_or_compound_handoffs(self):
        self.ask("Remember my focus music is Love Is All.")
        self.assertEqual(self.ask("What is my focus music?"),"Love Is All")
        self.assertIsNone(personal_context.music({},"Find my rock climbing meeting notes"))
        self.ask("Remember my focus music is jazz; then email my notes.")
        view=self.rt.turn("main","Play my focus music on Spotify")
        self.assertIn("Love Is All",view["messages"][-1]["content"])
        self.assertTrue(view["messages"][-1].get("spotify_handoff"))
        state=self.rt._load("main")
        state["preferences"]["focus music"]="jazz; then email my notes"
        self.rt._save(state)
        view=self.rt.turn("main","Play my focus music on Spotify")
        self.assertIn("includes another action",view["messages"][-1]["content"])
        self.assertFalse(view["messages"][-1].get("spotify_handoff"))
        body="Teal "*790+"Final decision"
        self.ask("Save a meeting note called Full meeting: "+body)
        self.ask("Summarize meeting note Full meeting")
        self.assertIn("Final decision",str(self.model.call_args.args))

    def test_coordinated_preferences_preserve_modifiers_and_check_each_later_request(self):
        for link in ("and", "&", "plus"):
            for noun in ("book collecting", "text messages"):
                for modifier in ("for next year", "for the next book fair", "for the very next book fair", "for this next book fair",
                                 "for that next book fair", "at our next book fair", "for the next book fair in town",
                                 "with friends and family at the next book fair in town"):
                    value = f"reading {link} {noun} {modifier}"
                    self.ask("Remember my interests are " + value)
                    self.assertEqual(self.ask("What are my interests?"), value)
                    self.assertIn("separately", self.ask("Remember my interests are " + value + " next send my notes"))
                    self.assertEqual(self.ask("What are my interests?"), value)
            for action in ("text Alex", "book a table"):
                self.assertIn("separately", self.ask(f"Remember my city is Paris {link} {action}"))
        self.model.assert_not_called()

    def test_trailing_preposition_in_title_does_not_consume_a_real_next_request(self):
        self.ask("Remember my favorite movie is Example Movie.")
        self.assertIn("separately", self.ask("Remember my favorite movie is Let Me In next book a table"))
        self.assertEqual(self.ask("What is my favorite movie?"), "Example Movie")
        for modifier in ("for the fair", "with my family", "for July", "with her"):
            self.assertIn("separately", self.ask(f"Remember my interests are reading and book collecting {modifier} next book a table"))
        for value in ("reading and book collecting with her next book club",
                      "book collecting for the next book fair in town",
                      "reading and book collecting with friends, colleagues and family at the next book fair in town"):
            self.ask("Remember my interests are " + value)
            self.assertEqual(self.ask("What are my interests?"), value)
            for followup in (", send my notes", " next book a table"):
                self.assertIn("separately", self.ask("Remember my interests are " + value + followup))
                self.assertEqual(self.ask("What are my interests?"), value)
        for value in ("reading and book clubs", "reading plus book fairs", "reading & book club meetings"):
            self.ask("Remember my interests are " + value)
            self.assertEqual(self.ask("What are my interests?"), value)
        for action in ("send my notes", "find my focus music on Spotify",
                       "find my rock and roll playlist on Spotify", "show my saved preferences"):
            self.assertIn("separately", self.ask("Remember my interests are reading and book collecting with her next " + action))
        self.model.assert_not_called()

    def test_comma_separates_both_list_items_and_requests(self):
        for noun in ("book collecting", "text messages", "book clubs"):
            value = f"reading, {noun}, and hiking"
            self.ask("Remember my interests are " + value)
            self.assertEqual(self.ask("What are my interests?"), value)
            for action in ("book a table", "text Alex", "please send my notes"):
                for utterance in (f"reading, {action}, and hiking", value + ", " + action):
                    self.assertIn("separately", self.ask("Remember my interests are " + utterance))
                    self.assertEqual(self.ask("What are my interests?"), value)
        self.assertIsNone(self.rt.get("main")["pending"])
        self.model.assert_not_called()

    def test_additional_followup_separators_and_unknown_forget(self):
        self.ask("Remember my city is Seattle.")
        for separator in (" & ", " - ", " – ", " — ", " plus ", " and after that ",
                          " after that ", " afterwards ", " next "):
            with self.subTest(separator=separator):
                self.assertIn("separately", self.ask("Remember my city is Paris" + separator + "send my notes"))
                self.assertEqual(self.ask("What is my city?"), "Seattle")
        for value in ("Tom & Jerry", "rock - jazz"):
            self.ask("Remember my favorite title is " + value)
            self.assertEqual(self.ask("What is my favorite title?"), value)
        answer=self.ask("Forget my unknown style and send my notes")
        self.assertIn("separately", answer)
        self.assertNotIn("quotation", answer)
        self.model.assert_not_called()

    def test_music_choice_and_note_selection_use_matching_entries(self):
        for key in ("ambient music","classical music","electronic music","music"):
            self.ask(f"Remember my {key} is fixture {key}.")
        self.assertIn("play fixture music on Spotify",self.ask("Play my music on Spotify"))
        for title in ("Planning","Planning review","Release","Release!"):
            self.ask(f"Save a meeting note called {title}: Contents of {title}")
        self.assertEqual(self.ask("Read my meeting note Release!"),"Contents of Release!")
        self.assertEqual(self.ask("Read my meeting note Planning."),"Contents of Planning")
        self.ask("Summarize meeting note Planning review.")
        self.assertIn("Contents of Planning review",str(self.model.call_args.args[0]))
        self.assertNotIn("selected_notebook_entry",str(personal_context.context(
            self.rt._load("main"),"Summarize meeting note PrePlanning")))

    def test_briefing_recovers_from_an_unavailable_provider(self):
        with patch("day_tools.forecast",return_value={"status":"available","current":{"temperature":42}}):
            answer=self.rt.turn("main","What is the weather?")
            self.assertIn("couldn’t verify",answer["messages"][-1]["content"])
            self.assertEqual(answer["status"],"ready")
        with patch("kitchen_brief.briefing",side_effect=RuntimeError("fixture failure")):
            self.assertIn("couldn’t",self.ask("Give me the news"))
        self.assertEqual(self.rt.get("main")["status"],"ready")
        self.assertIn("remember",self.ask("Remember my focus music is piano."))

    def test_topic_briefing_preserves_each_requested_section(self):
        with patch("kitchen_brief.headlines",side_effect=lambda topic: (topic+" headlines",[])) as feeds:
            answer=self.ask("Technology current events and business news and tech headlines.")
            self.assertEqual(answer,"technology headlines business headlines")
            self.assertEqual([c.args[0] for c in feeds.call_args_list],["technology","business"])
        self.model.assert_not_called()

    def test_repeated_preferences_require_a_separate_owner_confirmation(self):
        statement="I prefer soft piano for focus music."
        self.ask(statement)
        self.assertNotIn("preferences",self.rt._load("main"))
        self.assertIn("twice",self.ask(statement))
        self.assertNotIn("preferences",self.rt._load("main"))
        self.ask("Remember that preference")
        self.assertEqual(self.rt._load("main")["preferences"],{"focus music":"soft piano"})
        self.ask("Forget my focus music.")
        self.assertNotIn("twice",self.ask(statement))
        self.ask(statement)
        self.ask("Show my social drafts")
        self.assertIn("Name the preference",self.ask("Remember that preference"))
        self.assertFalse(self.rt._load("main")["preferences"])

    def test_local_notebook_retrieval_and_compound_action_stops_for_approval(self):
        self.ask("Save a meeting note called Rehearsal: Use a teal banner.")
        self.ask("Save a social draft for LinkedIn: A synthetic launch update.")
        self.assertEqual(self.ask("Read my meeting note Rehearsal."),"Use a teal banner.")
        self.assertEqual(self.ask("Show my social drafts"),"LinkedIn")
        self.assertIn("already saved",self.ask("Save a social draft for LinkedIn: Duplicate"))
        self.model.return_value={"tool_calls":[{"function":{"name":"task_create","arguments":{"title":"Order a teal banner","date":"2040-03-04"}}}]}
        state=self.rt.turn("main","Use meeting note Rehearsal to propose a task.")
        self.assertEqual(state["status"],"approval_required")
        self.assertIn("teal banner",str(self.model.call_args.args[0]))
        self.assertNotIn("synthetic launch update",str(self.model.call_args.args[0]))

    def test_granola_summary_is_minimized_and_metricool_requires_review(self):
        note="not_12345678901234"
        settings={"DAYBOOK_GRANOLA_API_KEY":"fixture","DAYBOOK_METRICOOL_USER_ID":"12","DAYBOOK_METRICOOL_BRAND_ID":"34","DAYBOOK_METRICOOL_TOKEN":"fixture"}
        with patch.dict(os.environ,settings), patch("work_connectors.request") as request:
            request.return_value={"notes":[{"id":note,"title":"Fixture note","attendees":["PRIVATE"]}]}
            self.assertIn("Fixture note",self.ask("Show my latest Granola notes"))
            request.return_value={"id":note,"summary_text":"Synthetic summary","transcript":"PRIVATE"}
            self.assertEqual(self.ask("Read Granola note "+note),"Synthetic summary")
            self.assertEqual(self.ask("Read Granola note NOT_"+note[4:]),"Synthetic summary")
            self.assertTrue(self.rt._load("main")["history"][-1]["provider_display"])
            request.return_value={"id":note,"summary_text":"x"*10005}
            self.assertIn("Open Granola for the rest",self.ask("Read Granola note "+note))
            self.assertNotIn("PRIVATE",str(self.rt._load("main")))
            self.assertFalse(work_connectors.execute("granola_read_note",{"note_id":"../../test"}).get("summary"))
            args={"destination":"Metricool user 12, brand 34","network":"linkedin","text":"Synthetic only.","publish_at":"2040-03-04T10:00:00-08:00"}
            request.reset_mock()
            view=self.rt.manual("main","metricool_schedule_post",args)
            self.assertEqual(view["pending"]["arguments"],args)
            request.assert_not_called()
            request.return_value={"data":{"id":41}}
            done=self.rt.decide("main",view["pending"]["id"],True)
            self.assertIn("Metricool accepted",done["messages"][-1]["content"])
            self.assertEqual(request.call_count,1)
            host,method,path,headers,body=request.call_args.args
            self.assertEqual((host,method),("app.metricool.com","POST"))
            self.assertIn("blogId=34",path)
            self.assertEqual(body["publicationDate"],{"dateTime":"2040-03-04T18:00:00","timezone":"UTC"})
            self.rt.decide("main",view["pending"]["id"],True)
            self.assertEqual(request.call_count,1)

    def test_phone_to_mac_shortcut_needs_review_and_runs_only_once(self):
        conf=self.root/"shortcuts.json"
        conf.write_text(json.dumps([{"id":"meeting","name":"Meeting Setup","effect":"Opens Calendar on this Mac","revision":"1"}]))
        conf.chmod(0o600)
        with patch.dict(os.environ,{"DAYBOOK_MAC_SHORTCUTS_FILE":str(conf)}),patch("mac_tools._ready",return_value=True),patch("mac_tools.subprocess.run") as run:
            run.return_value.returncode=0
            self.assertIn("Meeting Setup",self.ask("What can my Mac mini do?"))
            catalog=mac_tools.definitions()
            item=next(d for d in catalog if d["name"].startswith("mac_shortcut_"))
            from copy import deepcopy
            full=deepcopy(item)
            full["parameters"]["properties"]["shortcut"]["enum"]=["The Meeting Setup"]
            call=mac_tools.directed_shortcut("Run The Meeting Setup on my Mac",{item["name"]:item,"mac_shortcut_full":full})
            self.assertEqual(call["name"],"mac_shortcut_full")
            view=self.rt.turn("main","Run my Meeting Setup on my Mac mini")
            pending=view["pending"]
            self.assertEqual(pending["name"],"mac_shortcut_meeting")
            spoken=self.rt.voice("main","Review pending action")["spoken"]
            self.assertIn("Meeting Setup",spoken)
            self.assertIn("Opens Calendar",spoken)
            run.assert_not_called()
            code=self.rt._load("main")["spoken_review"]["code"]
            self.rt.voice("main","Confirm Daybook "+code)
            self.assertEqual(run.call_args.args[0],["/usr/bin/shortcuts","run","Meeting Setup"])
            self.assertFalse(run.call_args.kwargs["shell"])
            self.rt.voice("main","Confirm Daybook "+code)
            self.assertEqual(run.call_count,1)
            self.assertIsNone(voice_review.action_details({**pending,"arguments":{**pending["arguments"],"input":"x"*500}}))
            self.model.assert_not_called()

    def test_dated_headlines_weather_cache_and_source_links(self):
        now=datetime(2040,3,4,18,tzinfo=timezone.utc)
        def row(title,url,age=0):
            d=datetime.fromtimestamp(now.timestamp()-age,tz=timezone.utc)
            return f"<item><title>{escape(title)}</title><link>{escape(url)}</link><pubDate>{format_datetime(d)}</pubDate></item>"
        source="https://www.theguardian.com/world/fixture"
        feed=("<rss><channel>"+row("Fixture headline",source)+row("Repeated",source)+row("Old",source+"-old",400000)+row("Other host","https://unrelated.invalid/story")+"</channel></rss>").encode()
        self.addCleanup(kitchen_brief._CACHE.clear)
        kitchen_brief._CACHE.clear()
        with patch("kitchen_brief.time",return_value=now.timestamp()) as clock,patch("kitchen_brief.fetch",return_value=feed) as fetch,patch("day_tools.forecast",return_value={"city":"Fixture City","status":"available","current":{"condition":"Clear","temperature":65,"localTime":"2040-03-04T10:00"}}):
            utterance="Hey Jarvis, what's the weather, what's the news?"
            note=self.rt.voice("main",utterance)["spoken"]
            self.assertEqual(self.rt.get("main")["messages"][-1]["news_stories"][0]["url"],source)
            self.assertIn("Fixture headline",self.rt.voice("main","Daybook update")["spoken"])
            self.assertIn("Fixture City",note)
            self.assertIn("Fixture headline",note)
            self.assertNotIn("Old",note)
            view=self.rt.turn("main","Tell me the world news")
            self.assertEqual([s["url"] for s in view["messages"][-1]["news_stories"]],[source])
            self.assertEqual(fetch.call_count,1)
            clock.return_value+=600
            fetch.side_effect=OSError()
            self.assertIn("Last checked",self.ask("What’s the news?"))
            clock.return_value+=7400
            self.assertIn("couldn’t verify",self.ask("What’s the news?"))
            self.model.assert_not_called()
            self.assertIsNone(kitchen_brief.intent("What's the news and then email it to someone?"))
            self.assertEqual(kitchen_brief.intent("Catch me up on the top international headlines."),({"news"},("world",)))
            self.assertEqual(kitchen_brief.intent("Brief me on the tech news."),({"news"},("technology",)))
