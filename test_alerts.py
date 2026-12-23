"""Exercise the source copy without touching the live monitor or desktop."""
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


class AlertTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        spec = importlib.util.spec_from_file_location(
            "alerts", Path(__file__).with_name("vdo-alerts.py"))
        self.alerts = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name):
            spec.loader.exec_module(self.alerts)
        self.alerts.SAMPLE = Path(tmp.name) / "current"
        mock_notify = patch.object(self.alerts, "notify")
        self.notify = mock_notify.start()
        self.addCleanup(mock_notify.stop)

    def test_uses_counters_even_when_display_percentage_rounds_up(self):
        rows = list(self.alerts.readings(
            "Device 1K-blocks Used Available Use% Space saving%\n"
            "/dev/mapper/ubuntu--vg-vdorootpool-vpool 10000 7999 2001 80% 20%\n"
            "vg_vdo-vdopool-vpool 10485760 9437184 1048576 90% 45%\n"))
        self.assertEqual(rows, [("/home", 79.99, 2001 / 1024**2), ("/code", 90, 1)])

    def test_thresholds_and_reminders(self):
        for percent, seconds in [(80, 86400), (90, 3600), (95, 600), (98, 60)]:
            with self.subTest(percent=percent):
                self.notify.reset_mock()
                state = {}
                for now in (0, seconds - 1, seconds):
                    self.alerts.check(state, "/home", percent, 1, now)
                self.assertEqual(self.notify.call_count, 2)
                self.assertEqual(self.notify.call_args.args[2], percent >= 95)

    def test_escalation_reset_and_independent_pools(self):
        state = {}
        for now, percent in enumerate([79, 80, 81, 90, 95, 98, 99, 70, 90]):
            self.alerts.check(state, "/home", percent, 1, now)
        self.assertEqual(self.notify.call_count, 5)
        self.alerts.check(state, "/code", 90, 1, 9)
        self.assertEqual(self.notify.call_count, 6)

    def test_reminders_are_saved_separately_for_each_user(self):
        self.alerts.SAMPLE.write_text(
            "ubuntu--vg-vdorootpool-vpool 10000 9000 1000 90% 10%\n"
            "vg_vdo-vdopool-vpool 10000 5000 5000 50% 45%\n")
        for user in ("first", "second", "first", "second"):
            self.alerts.STATE = self.alerts.SAMPLE.with_name(user + ".json")
            self.alerts.main()
        self.assertEqual(self.notify.call_count, 2)

    def test_stale_reading_and_recovery(self):
        self.alerts.SAMPLE.write_text(
            "ubuntu--vg-vdorootpool-vpool 10000 9800 200 98% 10%\n"
            "vg_vdo-vdopool-vpool 10000 5000 5000 50% 45%\n")
        os.utime(self.alerts.SAMPLE, (1, 1))
        with patch.object(self.alerts, "journal_alerts") as fallback, \
                patch("time.clock_gettime", side_effect=[0, 65, 70]), \
                patch("builtins.print"):
            self.alerts.main()
            self.alerts.main()
            fallback.assert_called_once()
            self.notify.assert_not_called()
            os.utime(self.alerts.SAMPLE)
            self.alerts.main()
        self.assertIn("Emergency", self.notify.call_args.args[0])
        self.assertNotIn("missing_since", self.alerts.STATE.read_text())
