import plistlib
import unittest

import make_shortcut


class ShortcutTest(unittest.TestCase):
    def test_request_and_spoken_reply(self):
        shortcut = plistlib.loads(plistlib.dumps(make_shortcut.workflow(), fmt=plistlib.FMT_BINARY))
        self.assertIn("WatchKit", shortcut["WFWorkflowTypes"])
        actions = shortcut["WFWorkflowActions"]
        self.assertEqual([a["WFWorkflowActionIdentifier"].split(".")[-1] for a in actions],
                         ["dictatetext", "downloadurl", "getvalueforkey", "speaktext"])
        dictate, post, lookup, speak = [a["WFWorkflowActionParameters"] for a in actions]
        self.assertEqual(post["WFURL"], "https://daybook.invalid/api/agent/voice")
        self.assertEqual((post["WFHTTPMethod"],post["WFHTTPBodyType"]), ("POST","JSON"))
        fields = {row["WFKey"]["Value"]["string"]:row["WFValue"]["Value"] for row in
                  post["WFJSONValues"]["Value"]["WFDictionaryFieldValueItems"]}
        self.assertEqual(fields["session_id"]["string"], "main")
        self.assertEqual(fields["text"]["attachmentsByRange"]["{0, 1}"]["OutputUUID"], dictate["UUID"])
        self.assertEqual(lookup["WFDictionaryKey"], "spoken")
        self.assertEqual(lookup["WFInput"]["Value"]["OutputUUID"], post["UUID"])
        self.assertEqual(speak["WFText"]["Value"]["OutputUUID"], lookup["UUID"])
