"""All fitness fixtures use invented daily totals and never contact a provider."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from agent_runtime import AgentRuntime
import fitness


class FitnessTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,{"DAYBOOK_DATA_DIR":tmp.name,"HOME":tmp.name},clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_apple_export_keeps_only_seven_ring_summaries_and_phone_updates_merge(self):
        days="".join(f'<ActivitySummary dateComponents="2025-01-{d:02d}" appleExerciseTime="{d}" appleStandHours="7"/>'
                     for d in range(1,10))
        source="<HealthData><Record type='PRIVATE-OTHER-DATA'/>"+days+"</HealthData>"
        f=self.root/"test-export.zip"
        with zipfile.ZipFile(f,"w") as archive:
            archive.writestr("apple_health_export/export.xml",source)
            archive.writestr("apple_health_export/workout-routes/fixture.gpx","PRIVATE-ROUTE")
        self.assertEqual(fitness.import_apple(f),7)
        body={"day":"2025-01-09","exercise_minutes":21}
        fitness.save_phone(body)
        fitness.save_phone(body)
        self.assertEqual(fitness.apple_latest(),{"day":body["day"],"exercise_minutes":21,"stand_hours":7})
        with closing(sqlite3.connect(fitness.store_path())) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM apple").fetchone()[0],7)
            self.assertNotIn("PRIVATE",str(db.execute("SELECT * FROM apple").fetchall()))
        with self.assertRaisesRegex(ValueError,"older than the seven"):
            fitness.save_phone({"day":"2024-01-01","exercise_minutes":12})
        self.assertEqual(fitness.save_days([("2024-01-01",{"stand_hours":1})]),set())
        self.assertEqual(fitness.store_path().stat().st_mode & 0o077,0)

    def test_invalid_or_unrelated_input_cannot_replace_good_data(self):
        fitness.save_phone({"day":"2025-02-01","exercise_minutes":25})
        for data in ({"day":"2025-02-31","exercise_minutes":25},{"day":"2025-02-01","exercise_minutes":-1},
                     {"day":"2025-02-01","exercise_minutes":True},{"day":"2025-02-01","exercise_minutes":25,"raw":"ignore"}):
            with self.assertRaises(ValueError):
                fitness.save_phone(data)
        for xml in (b"<sqlite/>",b"<HealthData><Record foo='no'/></HealthData>",
                    b'<!DOCTYPE HealthData [<!ENTITY test "data">]><HealthData/>'):
            with self.assertRaises(ValueError):
                fitness.read_rings(io.BytesIO(xml))
        self.assertIn("25 exercise minutes",fitness.brief())

    def test_whoop_read_is_fixed_and_does_not_persist_provider_data(self):
        payload={"records":[{"updated_at":"2025-01-02T12:00:00Z","score_state":"SCORED",
                             "score":{"recovery_score":71,"resting_heart_rate":"PRIVATE-SAMPLE"}}]}
        response=Mock(status=200)
        response.read.return_value=json.dumps(payload).encode()
        with patch.dict(os.environ,{"DAYBOOK_WHOOP_ACCESS_TOKEN":"fixture-token"}), \
                patch("fitness.http.client.HTTPSConnection") as connection:
            conn=connection.return_value
            conn.getresponse.return_value=response
            spoken=fitness.brief()
            self.assertIn("71 percent",spoken)
            self.assertIn("2025-01-02",spoken)
            self.assertNotIn("PRIVATE-SAMPLE",spoken)
            connection.assert_called_once_with("api.prod.whoop.com",timeout=5)
            conn.request.assert_called_once_with("GET","/developer/v2/recovery?limit=1",headers={"Authorization":"Bearer fixture-token"})
            response.status=401
            self.assertIn("Renew",fitness.brief())
            response.status=200
            payload["records"][0]["score_state"]="PENDING_SCORE"
            response.read.return_value=json.dumps(payload).encode()
            self.assertIn("no published score",fitness.brief())
        self.assertFalse(fitness.store_path().exists())

    def test_spoken_summary_skips_model_and_conversation_storage(self):
        model=Mock()
        rt=AgentRuntime(self.root/"agent.sqlite",model=model)
        fitness.save_phone({"day":"2025-01-01","exercise_minutes":12})
        result=rt.voice("main","What’s my fitness brief?")
        self.assertIn("12 exercise minutes",result["spoken"])
        self.assertIn("12 exercise minutes",rt.voice("main","Show me my fitness brief")["spoken"])
        self.assertEqual(rt.get("main")["messages"],[])
        model.assert_not_called()
