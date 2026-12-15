import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import extensions as ext


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "tools.json"
        self.endpoint = "https://reading.example/api/items"
        self.tool = dict(name="app_reading_item", description="Add a reading list item.", endpoint=self.endpoint,
                         parameters={"type":"object","properties":{"title":{"type":"string"},"priority":{"type":"integer"}},
                                     "required":["title"],"additionalProperties":False}, token_env="MY_READING_TOKEN")
        self.put([self.tool])
        env = patch.dict(os.environ, DAYBOOK_EXTENSIONS_FILE=str(self.config), MY_READING_TOKEN="demo")
        env.start()
        self.addCleanup(env.stop)

    def put(self, rows):
        self.config.write_text(json.dumps(rows))

    def test_absent_config_and_approved_schema(self):
        with patch.dict(os.environ, DAYBOOK_EXTENSIONS_FILE=""):
            self.assertEqual(ext.definitions(),[])
        t = ext.definitions()[0]
        self.assertTrue(t["requires_approval"])
        self.assertIn(self.endpoint,t["description"])
        self.assertIn("destination",t["parameters"]["required"])
        self.assertNotIn("MY_READING_TOKEN",json.dumps(t))

    def test_missing_credential_reports_unavailability_without_disclosing_it(self):
        with patch.dict(os.environ, MY_READING_TOKEN=""):
            tool = ext.definitions()[0]
        self.assertFalse(tool["available"])
        self.assertIn("credential", tool["availability_reason"])
        self.assertNotIn("MY_READING_TOKEN", json.dumps(tool))

    def test_fixed_post(self):
        with patch.object(ext,"_post",return_value={"id":"item1"}) as send:
            result=ext.execute("app_reading_item",dict(title="Read",priority=2,destination=self.endpoint))
        self.assertEqual(result["id"],"item1")
        req=send.call_args.args[0]
        self.assertEqual(req.full_url,self.endpoint)
        self.assertEqual(req.method,"POST")
        self.assertEqual(req.get_header("Authorization"),"Bearer demo")
        self.assertEqual(json.loads(req.data),{"title":"Read","priority":2})

    def test_invalid_calls_do_not_send(self):
        cases=[{"title":"X","url":"https://other.example","destination":self.endpoint},
               {"title":"X","destination":"https://other.example"},
               {"title":"X","priority":True,"destination":self.endpoint},
               {"destination":self.endpoint},{"title":"x"*9000,"destination":self.endpoint}]
        with patch.object(ext,"_post") as send:
            for args in cases:
                with self.subTest(args=list(args)),self.assertRaises(ext.Invalid):
                    ext.execute("app_reading_item",args)
            send.assert_not_called()

    def test_bad_config_rejected(self):
        for rows in ([self.tool,self.tool], [dict(self.tool,requires_approval=False)],
                     [dict(self.tool,endpoint="http://reading.example")], [dict(self.tool,endpoint="https://u:p@reading.example")],
                     [dict(self.tool,name="email_send")], [dict(self.tool,token_env="TOKEN\nX")]):
            with self.subTest(rows=rows):
                self.put(rows)
                with self.assertRaises(ValueError): ext.definitions()
        with patch.dict(os.environ,DAYBOOK_FILES_DIR=str(self.config.parent)):
            with self.assertRaisesRegex(ValueError,"outside"): ext.definitions()

    def test_failed_acknowledgement_is_uncertain(self):
        with patch.object(ext,"_post",side_effect=TimeoutError) as send:
            out=ext.execute("app_reading_item",{"title":"One","destination":self.endpoint})
            self.assertEqual(out["status"],"uncertain")
            self.assertEqual(send.call_count,1)

    def test_config_change_invalidates_destination(self):
        self.put([dict(self.tool,endpoint="https://new.example/api")])
        with patch.object(ext,"_post") as send, self.assertRaises(ext.Invalid):
            ext.execute("app_reading_item",{"title":"Great book","destination":self.endpoint})
        send.assert_not_called()

    def test_redirect_disabled(self):
        self.assertIsNone(ext._NoRedirect().redirect_request(None,None,307,"",{},"https://elsewhere.example"))
