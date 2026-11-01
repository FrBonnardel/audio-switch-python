from dataclasses import replace
import logging
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtWidgets import QApplication

from app import AudioPopup, TrayApplication, headset_icon, popup_position, speaker_icon
from audio import AudioState, Output


class PopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.audio = Mock()
        self.state = AudioState(
            (Output("headphones", "Headphones"), Output("speakers", "Speakers")),
            "speakers", 37, False,
        )
        self.audio.snapshot.return_value = self.state
        self.popup = AudioPopup(self.audio)
        self.popup.refresh()

    def tearDown(self):
        self.popup.hide()
        self.popup.deleteLater()
        self.app.processEvents()

    def test_initial_state_does_not_write_volume(self):
        self.assertEqual(self.popup.slider.value(), 37)
        self.assertTrue(self.popup.buttons["speakers"].isChecked())
        self.audio.set_volume.assert_not_called()

    def test_volume_and_mute(self):
        self.popup.slider.setValue(100)
        self.audio.set_volume.assert_called_once_with("speakers", 100)
        self.popup.mute.click()
        self.audio.set_mute.assert_called_once_with("speakers", True)

    def test_one_click_selects_output_and_preserves_its_volume(self):
        self.audio.snapshot.return_value = replace(self.state, default_id="headphones", volume=22)
        self.popup.buttons["headphones"].click()
        self.audio.select_output.assert_called_once_with("headphones")
        self.assertTrue(self.popup.buttons["headphones"].isChecked())
        self.assertFalse(self.popup.buttons["speakers"].isChecked())
        self.assertEqual(self.popup.slider.value(), 22)
        self.audio.set_volume.assert_not_called()

    def test_hotplug_and_external_changes(self):
        self.audio.snapshot.return_value = AudioState(
            (Output("usb", "USB audio"),), "usb", 75, True
        )
        self.popup.refresh()
        self.assertEqual(list(self.popup.buttons), ["usb"])
        self.assertEqual(self.popup.slider.value(), 75)
        self.assertTrue(self.popup.mute.isChecked())

    def test_empty_devices_disables_controls(self):
        self.audio.snapshot.return_value = AudioState((), None, 0, False)
        self.popup.refresh()
        self.assertFalse(self.popup.slider.isEnabled())
        self.assertFalse(self.popup.mute.isEnabled())
        self.assertEqual(self.popup.buttons, {})

    def test_read_failure_is_logged_and_recovery_reenables_controls(self):
        self.audio.snapshot.side_effect = OSError("Device removed")
        with self.assertLogs("AudioSwitchPython", logging.ERROR):
            self.assertFalse(self.popup.refresh())
        self.assertFalse(self.popup.slider.isEnabled())
        self.assertFalse(self.popup.error.isHidden())
        self.audio.snapshot.side_effect = None
        self.assertTrue(self.popup.refresh())
        self.assertTrue(self.popup.slider.isEnabled())
        self.assertTrue(self.popup.error.isHidden())

    def test_switch_failure_does_not_claim_success(self):
        self.audio.select_output.side_effect = OSError("Access denied")
        with self.assertLogs("AudioSwitchPython", logging.ERROR):
            self.popup.buttons["headphones"].click()
        self.assertTrue(self.popup.buttons["speakers"].isChecked())
        self.assertIn("Access denied", self.popup.error.text())

    def test_mute_failure_restores_button(self):
        self.audio.set_mute.side_effect = OSError("Access denied")
        with self.assertLogs("AudioSwitchPython", logging.ERROR):
            self.popup.mute.click()
        self.assertFalse(self.popup.mute.isChecked())

    def test_drag_not_overwritten_by_polling(self):
        self.popup.slider.setSliderDown(True)
        self.popup.slider.setValue(60)
        self.popup.refresh()
        self.assertEqual(self.popup.slider.value(), 60)

    def test_timer_only_runs_when_open(self):
        self.popup.open_at(QPoint(300, 500))
        self.app.processEvents()
        self.assertEqual(self.popup.timer.isActive(), self.popup.isVisible())
        self.popup.show()
        self.assertTrue(self.popup.timer.isActive())
        self.popup.hide()
        self.assertFalse(self.popup.timer.isActive())

    def test_icons_and_multimonitor_position(self):
        self.assertFalse(speaker_icon().isNull())
        self.assertFalse(speaker_icon(True).isNull())
        available = QRect(-1920, -100, 1920, 1080)
        size = QSize(380, 400)
        for anchor in (QPoint(-1920, -100), QPoint(-1, 979), QPoint(-900, 500)):
            position = popup_position(anchor, size, available)
            self.assertTrue(available.contains(QRect(position, size)))

    def test_headset_icons_are_distinct(self):
        images = [
            icon.pixmap(64, 64).toImage()
            for icon in (speaker_icon(), speaker_icon(True), headset_icon(), headset_icon(True))
        ]
        for index, image in enumerate(images):
            self.assertFalse(image.isNull())
            for other in images[index + 1:]:
                self.assertNotEqual(image, other)

    def test_tray_icon_tracks_radio_even_with_popup_open(self):
        controller = TrayApplication.__new__(TrayApplication)
        controller.tray = Mock()
        controller.headset_status = Mock()
        controller.automation = Mock()
        controller.popup = Mock()
        controller.popup.isVisible.return_value = True
        controller.icon_muted = False
        with patch("app.headset_icon") as headset, patch("app.speaker_icon") as speaker:
            controller.headset_presence(True)
            headset.assert_called_once_with(False)
            controller.tray.setIcon.assert_called_with(headset.return_value)
            controller.headset_presence(False)
            speaker.assert_called_once_with(False)
            controller.tray.setIcon.assert_called_with(speaker.return_value)

    def test_periodic_audio_refresh_does_not_replace_headset_with_speaker(self):
        controller = TrayApplication.__new__(TrayApplication)
        controller.tray = Mock()
        controller.popup = Mock()
        controller.popup.audio.snapshot.return_value = self.state
        controller.headset_connected = True
        with patch("app.headset_icon") as headset, patch("app.speaker_icon") as speaker:
            controller.update_tooltip()
            headset.assert_called_once_with(False)
            speaker.assert_not_called()
