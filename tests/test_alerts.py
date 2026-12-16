"""Exercise real Daybook conversations and local encryption using synthetic push subscriptions."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from importlib.util import find_spec

from agent_runtime import AgentRuntime
import daybook_alerts as alerts


class CatchupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"assistant.sqlite3"
        self.model = Mock(side_effect=AssertionError("unexpected model call"))
        self.rt = AgentRuntime(self.path, model=self.model)

    def test_pending_action_and_cursor_survive_voice_retry_and_restart(self):
        state = self.rt._load("main")
        pending = {"name":"email_send","id":"synthetic-pending","arguments":{"subject":"Fixture draft"}}
        state.update(pending=pending, status="approval_required")
        self.rt._save(state)
        with closing(sqlite3.connect(self.path)) as db, db:
            for n in range(7):
                alerts.record(db,"main",str(n),f"Fixture change {n}.")
            alerts.record(db,"other","private","Other session.")
        result = self.rt.voice("main","Catch me up since we last spoke", "fixture-retry")
        self.assertIn("Fixture change 4",result["spoken"])
        self.assertNotIn("Fixture change 5",result["spoken"])
        self.assertIn("email send",result["spoken"])
        self.rt = AgentRuntime(self.path,model=self.model)
        duplicate = self.rt.voice("main","Catch me up since we last spoke","fixture-retry")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["spoken"],result["spoken"])
        with self.assertRaisesRegex(ValueError,"different dictation"):
            self.rt.voice("main","Send a test alert","fixture-retry")
        again = self.rt.turn("main","Catch me up")
        self.assertIn("Fixture change 6",again["messages"][-1]["content"])
        self.assertNotIn("Fixture change 4",again["messages"][-1]["content"])
        self.assertNotIn("Other session",str(again))
        self.assertEqual(again["pending"],pending)
        self.assertEqual(self.rt._load("main")["history"],[])
        self.model.assert_not_called()

    def test_only_changes_after_previous_normal_turn_and_no_implicit_reenable(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            alerts.record(db,"main","before","Earlier photo meeting.")
        self.rt.turn("main","Remember my focus music is instrumental jazz.")
        self.rt.turn("main","Stop calendar catch-up")
        self.rt.voice("main","Turn on lunch alerts","fixture-lunch")
        with closing(sqlite3.connect(self.path)) as db, db:
            alerts.record(db,"main","after","Later design meeting.")
        answer = self.rt.turn("main","Catch me up")["messages"][-1]["content"]
        self.assertIn("Later design",answer)
        self.assertNotIn("Earlier photo",answer)
        self.rt.turn("main","Stop lunch alerts")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT lunch,catchup FROM alert_rules WHERE sid='main'").fetchone(),(0,0))
        self.model.assert_not_called()

    def test_an_intervening_request_preserves_unread_pages(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            for n in range(7):
                alerts.record(db,"main",str(n),f"Update {n}.")
        first = self.rt.turn("main","Catch me up")["messages"][-1]["content"]
        self.assertIn("Update 4.",first)
        self.rt.turn("main","Remember my favorite song is Respect.")
        with closing(sqlite3.connect(self.path)) as db, db:
            alerts.record(db,"main","latest","Brand new update.")
        page = self.rt.voice("main","Catch me up")["spoken"]
        self.assertIn("Update 5.",page)
        self.assertIn("Update 6.",page)
        self.assertNotIn("Brand new update",page)
        self.assertIn("Brand new update",self.rt.voice("main","Catch me up")["spoken"])

    def test_editing_a_queued_checkin_does_not_notify_twice(self):
        identifier,_ = self.rt.follow.create("main","Sample follow-up",goal=True)
        store = self.rt.follow
        item = store.get("main",identifier)
        item.update(status="waiting",due=1)
        store.save("main",item)
        self.assertTrue(store.attention("main",store.get("main",identifier),2))
        queued = store.get("main",identifier)
        store.edit("main",{"id":identifier,"revision":queued["revision"],"action":"continue","note":"Fixture note"})
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM alert_events").fetchone()[0],1)

    def test_followup_checkin_is_recorded_once_without_model(self):
        with patch.dict(os.environ,{"DAYBOOK_OLLAMA_MODEL":""}):
            identifier,_ = self.rt.follow.create("main","Confirm the fixture pickup",goal=True)
            item = self.rt.follow.get("main",identifier)
            item.update(status="waiting",due=1)
            self.rt.follow.save("main",item)
            import followthrough
            followthrough.tick(self.rt)
            followthrough.tick(self.rt)
        answer = self.rt.voice("main","What did I miss?")["spoken"]
        self.assertEqual(answer.count("Scheduled check-in"),1)
        self.assertIn("fixture pickup",answer)
        self.model.assert_not_called()


@unittest.skipUnless(find_spec("pywebpush"), "Install requirements.txt to rehearse Web Push encryption")
class PushTests(unittest.TestCase):
    def setUp(self):
        import http_ece
        from cryptography.hazmat.primitives import serialization as ser
        from cryptography.hazmat.primitives.asymmetric import ec
        self.ece = http_ece
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        public = self.key.public_key().public_bytes(ser.Encoding.X962,ser.PublicFormat.UncompressedPoint)
        self.sub = {"endpoint":"https://web.push.apple.com/fixture-only",
                    "keys":{"auth":alerts.b64(self.auth),"p256dh":alerts.b64(public)}}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"agent.sqlite"
        self.rt = AgentRuntime(self.path)
        env = patch.dict(os.environ, {"DAYBOOK_PUSH_CONTACT":"mailto:owner@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        self.register()

    def register(self):
        alerts.device_request(self.path,"subscribe",{"subscription":self.sub})

    def test_encrypts_generic_payload_to_selected_fixture_device(self):
        import requests
        with patch("calendar_api.status",return_value={"google":False,"apple":False}):
            public = alerts.config(self.path)["public_key"]
            self.assertEqual(alerts.config(self.path)["public_key"],public)
        result = alerts.device_request(self.path,"test",{"endpoint":self.sub["endpoint"]})
        self.assertIn("queued",result["message"])
        self.register()
        with closing(sqlite3.connect(self.path)) as db, db:
            alerts.record(db,"main","first","Fixture medical appointment",True)
            alerts.record(db,"main","first","Repeated observation",True)
            alerts.record(db,"elsewhere","another","Other session",True)
        payloads = []
        def capture(_session, request, **kwargs):
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(request.url,self.sub["endpoint"])
            self.assertIn(public,request.headers["Authorization"])
            raw = self.ece.decrypt(request.body,private_key=self.key,auth_secret=self.auth,version="aes128gcm")
            payloads.append(json.loads(raw))
            response = requests.Response()
            response.status_code = 201
            response._content = b""
            return response
        with patch("requests.sessions.Session.send",capture):
            self.assertTrue(alerts.dispatch(self.path))
            self.assertTrue(alerts.dispatch(self.path))
            self.assertFalse(alerts.dispatch(self.path))
        self.assertEqual([p["kind"] for p in payloads],["test","activity"])
        for notice in payloads:
            self.assertEqual(set(notice),{"kind","tag"})

    def test_retry_survives_restart_and_expired_subscription_stops_delivery(self):
        from time import time
        with closing(sqlite3.connect(self.path)) as db, db:
            alerts.record(db,"main","test","Synthetic change",True)
        with patch.object(alerts,"deliver",side_effect=[503,410]) as send:
            self.assertTrue(alerts.dispatch(self.path))
            self.assertFalse(alerts.dispatch(self.path))
            with closing(sqlite3.connect(self.path)) as db, db:
                self.assertGreater(db.execute("SELECT available FROM push_queue").fetchone()[0],time())
                db.execute("UPDATE push_queue SET available=0")
            self.assertTrue(alerts.dispatch(self.path))
            self.assertEqual(send.call_args_list[0].args,send.call_args_list[1].args)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM push_devices").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM push_queue").fetchone()[0],0)

    def test_unsubscribe_discards_queued_jobs_and_invalid_registration_is_rejected(self):
        alerts.device_request(self.path,"test",{"endpoint":self.sub["endpoint"]})
        alerts.device_request(self.path,"unsubscribe",{"endpoint":self.sub["endpoint"]})
        self.assertFalse(alerts.dispatch(self.path))
        with self.assertRaises(ValueError):
            alerts.device_request(self.path,"subscribe",{"subscription":{**self.sub,"endpoint":"https://example.invalid/push"}})
        with self.assertRaises(ValueError):
            alerts.device_request(self.path,"subscribe",{"subscription":{**self.sub,"keys":{}}})
