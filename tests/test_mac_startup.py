import json
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import Mock, patch

import mac_startup


class MacStartupTests(unittest.TestCase):
    def test_install_is_repeatable_and_uninstall_preserves_settings(self):
        with tempfile.TemporaryDirectory() as directory, patch("mac_startup.Path.home",return_value=Path(directory)),patch("mac_startup.launch") as launch:
            config=mac_startup.config_path()
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"DAYBOOK_OLLAMA_MODEL":"fixture-model","DAYBOOK_METRICOOL_TOKEN":"fixture-secret"}))
            config.chmod(0o600)
            launch.return_value=Mock(returncode=1)
            mac_startup.manage("install")
            args=launch.call_args.args[0]
            self.assertEqual(args[0],"bootstrap")
            job=Path(args[2])
            data=plistlib.loads(job.read_bytes())
            self.assertEqual(data["Label"],mac_startup.LABEL)
            self.assertEqual(data["ProgramArguments"][-1],"run")
            self.assertNotIn("fixture-secret",str(data))
            launch.return_value=Mock(returncode=0)
            mac_startup.manage("install")
            self.assertEqual(launch.call_args.args[0][0],"kickstart")
            mac_startup.manage("uninstall")
            self.assertFalse(job.exists())
            self.assertTrue(config.exists())

    def test_changed_python_can_remove_only_this_checkout_service(self):
        with tempfile.TemporaryDirectory() as directory, patch("mac_startup.Path.home",return_value=Path(directory)),patch("mac_startup.launch") as launch:
            launch.return_value=Mock(returncode=1)
            with patch("mac_startup.sys.executable","/fixture/python-old"):
                mac_startup.manage("install")
            job=Path(launch.call_args.args[0][2])
            original=job.read_bytes()
            other=plistlib.loads(original)
            other["ProgramArguments"][1]="/fixture/other/mac_startup.py"
            job.write_bytes(plistlib.dumps(other))
            with self.assertRaises(ValueError):
                mac_startup.manage("uninstall")
            self.assertTrue(job.exists())
            job.write_bytes(original)
            mac_startup.manage("uninstall")
            self.assertFalse(job.exists())

    def test_failed_write_leaves_install_retryable(self):
        with tempfile.TemporaryDirectory() as directory, patch("mac_startup.Path.home",return_value=Path(directory)),patch("mac_startup.launch") as launch:
            destination=Path(directory)/"Library"/"LaunchAgents"
            with patch("mac_startup.os.link",side_effect=OSError("fixture disk error")),self.assertRaises(OSError):
                mac_startup.manage("install")
            self.assertEqual(list(destination.iterdir()),[])
            launch.assert_not_called()
            launch.return_value=Mock(returncode=1)
            mac_startup.manage("install")
            self.assertTrue(Path(launch.call_args.args[0][2]).is_file())

    def test_run_passes_only_configured_values_to_the_daybook_server(self):
        with tempfile.TemporaryDirectory() as directory, patch("mac_startup.Path.home",return_value=Path(directory)):
            config=mac_startup.config_path()
            config.parent.mkdir(parents=True)
            config.write_text('{"DAYBOOK_OLLAMA_MODEL":"local-fixture"}')
            config.chmod(0o600)
            # A successful exec replaces this process, so the fixture exits at that boundary.
            with patch("mac_startup.os.execve",side_effect=SystemExit) as execute, self.assertRaises(SystemExit):
                mac_startup.manage("run")
            executable,argv,env=execute.call_args.args
            self.assertEqual(argv[0],executable)
            self.assertEqual(Path(argv[1]).name,"server.py")
            self.assertEqual(env["DAYBOOK_OLLAMA_MODEL"],"local-fixture")

    def test_bad_or_public_settings_do_not_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/"service.json"
            self.assertEqual(mac_startup.settings(p),{})
            p.write_text('{"PATH":"invalid"}')
            p.chmod(0o600)
            with self.assertRaises(ValueError):
                mac_startup.settings(p)
            p.write_text('{"DAYBOOK_PUBLIC_HOST":"fixture.example"}')
            p.chmod(0o644)
            with self.assertRaises(ValueError):
                mac_startup.settings(p)
            p.chmod(0o600)
            self.assertEqual(mac_startup.settings(p)["DAYBOOK_PUBLIC_HOST"],"fixture.example")
