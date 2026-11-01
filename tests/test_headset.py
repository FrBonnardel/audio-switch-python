from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings

from audio import AudioState, Output, ROLES
from headset import ArctisReceiver, AutoSwitcher, HeadsetMonitor


class ReceiverTests(unittest.TestCase):
    def probe(self, reports):
        info = {
            "product_id": 0x12AD, "usage_page": 0xFF43,
            "usage": 0x0202, "path": b"receiver",
        }
        with patch("headset.hid.enumerate", return_value=[info]), \
                patch("headset.hid.device") as factory:
            device = factory.return_value
            device.write.return_value = 31
            device.read.side_effect = reports
            result = ArctisReceiver().connected()
            device.open_path.assert_called_once_with(b"receiver")
            device.write.assert_called_once_with(bytes((6, 24)))
            device.close.assert_called_once()
            return result

    def test_actual_off_and_on_reports(self):
        self.assertFalse(self.probe([[6, 24, 0] + [0] * 28]))
        self.assertTrue(self.probe([[6, 24, 51] + [0] * 28]))
        self.assertTrue(self.probe([[6, 24, 1]]))
        self.assertTrue(self.probe([[6, 24, 100]]))

    def test_ignores_other_reports(self):
        self.assertTrue(self.probe([[6, 36, 0], [6, 24, 51]]))

    def test_invalid_battery_is_an_error(self):
        with self.assertRaises(ValueError):
            self.probe([[6, 24, 255]])

    def test_missing_receiver_is_off(self):
        with patch("headset.hid.enumerate", return_value=[]):
            self.assertFalse(ArctisReceiver().connected())

    def test_timeout_is_not_off(self):
        info = {"product_id": 0x12AD, "usage_page": 0xFF43,
                "usage": 0x0202, "path": b"receiver"}
        with patch("headset.hid.enumerate", return_value=[info]), \
                patch("headset.hid.device") as factory, \
                patch("headset.time.monotonic", side_effect=[0, 0, 1]):
            factory.return_value.read.return_value = []
            factory.return_value.write.return_value = 31
            with self.assertRaises(TimeoutError):
                ArctisReceiver().connected()
            factory.return_value.close.assert_called_once()


class AutoSwitchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.settings = QSettings(
            str(Path(self.directory.name) / "test.ini"), QSettings.Format.IniFormat
        )
        self.audio = Mock()
        self.original = {role: f"original-{role.name}" for role in ROLES}
        self.current = self.original.copy()
        self.audio.role_outputs.side_effect = lambda: self.current.copy()
        self.audio.snapshot.return_value = AudioState(
            (Output("game", "Casque (Arctis 7 Game)"),), "speakers", 28, False
        )
        self.audio.select_output.side_effect = self.select
        self.audio.set_role_outputs.side_effect = self.current.update
        self.switcher = AutoSwitcher(self.audio, self.settings)

    def tearDown(self):
        self.settings.sync()
        self.directory.cleanup()

    def select(self, target):
        self.current.update({role: target for role in ROLES})

    def test_on_off_restores_each_role_exactly(self):
        self.switcher.update(False)
        self.audio.select_output.assert_not_called()
        self.switcher.update(True)
        self.assertEqual(self.current, {role: "game" for role in ROLES})
        self.switcher.update(True)
        self.audio.select_output.assert_called_once_with("game")
        self.switcher.update(False)
        self.assertEqual(self.current, self.original)
        self.switcher.update(False)
        self.audio.set_role_outputs.assert_called_once_with(self.original)

    def test_recovers_originals_after_restart(self):
        self.switcher.update(True)
        restarted = AutoSwitcher(self.audio, self.settings)
        restarted.update(False)
        self.assertEqual(self.current, self.original)

    def test_manual_override_not_overwritten(self):
        self.switcher.update(True)
        self.current[ROLES[1]] = "manual"
        self.switcher.update(False)
        self.assertEqual(self.current[ROLES[1]], "manual")
        self.assertEqual(self.current[ROLES[0]], self.original[ROLES[0]])

    def test_disabling_restores_and_does_not_switch(self):
        self.switcher.update(True)
        self.switcher.set_enabled(False)
        self.assertEqual(self.current, self.original)
        self.switcher.update(False)
        self.switcher.update(True)
        self.audio.select_output.assert_called_once()
        self.assertFalse(AutoSwitcher(self.audio, self.settings).enabled)

    def test_enable_while_on_switches(self):
        self.switcher.set_enabled(False)
        self.switcher.update(True)
        self.switcher.set_enabled(True)
        self.assertEqual(self.current, {role: "game" for role in ROLES})

    def test_partial_switch_failure_preserves_originals_on_retry(self):
        def partial(_target):
            self.current[ROLES[0]] = "game"
            raise OSError("Partial")
        self.audio.select_output.side_effect = partial
        with self.assertRaises(OSError):
            self.switcher.update(True)
        self.audio.select_output.side_effect = self.select
        self.switcher.update(True)
        self.switcher.update(False)
        self.assertEqual(self.current, self.original)

    def test_restore_failure_keeps_recovery_state(self):
        self.switcher.update(True)
        self.audio.set_role_outputs.side_effect = OSError("Original unplugged")
        with self.assertRaises(OSError):
            self.switcher.update(False)
        self.assertTrue(self.switcher.previous)
        self.audio.set_role_outputs.side_effect = self.current.update
        self.switcher.update(False)
        self.assertEqual(self.current, self.original)

    def test_missing_game_is_an_error_without_changing_outputs(self):
        self.audio.snapshot.return_value = AudioState((), "speakers", 28, False)
        with self.assertRaisesRegex(RuntimeError, "absente"):
            self.switcher.update(True)
        self.audio.select_output.assert_not_called()

    def test_already_on_game_does_not_invent_fallback(self):
        self.current = {role: "game" for role in ROLES}
        self.switcher.update(True)
        self.switcher.update(False)
        self.audio.set_role_outputs.assert_not_called()

    def test_corrupt_recovery_state_is_explicit(self):
        self.settings.setValue("previous", '{"eConsole": "only-one-role"}')
        with self.assertRaises(ValueError):
            AutoSwitcher(self.audio, self.settings)


class MonitorTests(unittest.TestCase):
    def run_samples(self, samples):
        monitor = HeadsetMonitor()
        monitor.stop_event = Mock()
        monitor.stop_event.is_set.side_effect = [False] * len(samples) + [True]
        states, failures = [], []
        monitor.presence.connect(states.append)
        monitor.failure.connect(failures.append)
        with patch("headset.ArctisReceiver") as receiver:
            receiver.return_value.connected.side_effect = samples
            monitor.run()
        return states, failures

    def test_two_consecutive_reads_filter_radio_bounce(self):
        states, failures = self.run_samples([False, True, False, True, True, False, False])
        self.assertEqual(states, [True, False])
        self.assertEqual(failures, [])

    def test_usb_error_resets_confirmation_not_an_off_transition(self):
        states, failures = self.run_samples(
            [True, TimeoutError("GG busy"), True, True]
        )
        self.assertEqual(states, [True])
        self.assertEqual(failures, ["GG busy"])
