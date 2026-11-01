import unittest
from unittest.mock import Mock, patch

from comtypes import COMError

from audio import AudioController, AudioState, ENDPOINT_NOT_FOUND, ROLES
from pycaw.constants import DEVICE_STATE, EDataFlow, ERole


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.enumerator = Mock()
        with patch("audio.AudioUtilities.GetDeviceEnumerator", return_value=self.enumerator):
            self.audio = AudioController()

    def test_volume_boundaries(self):
        with patch.object(self.audio, "_endpoint") as endpoint:
            for percent in (0, 1, 50, 100):
                self.audio.set_volume("speaker", percent)
                endpoint.return_value.SetMasterVolumeLevelScalar.assert_called_with(
                    percent / 100, None
                )
            for percent in (-1, 101):
                with self.assertRaises(ValueError):
                    self.audio.set_volume("speaker", percent)

    def test_mute(self):
        with patch.object(self.audio, "_endpoint") as endpoint:
            self.audio.set_mute("speaker", True)
            endpoint.return_value.SetMute.assert_called_once_with(True, None)

    def test_missing_default_is_explicit(self):
        self.enumerator.GetDefaultAudioEndpoint.side_effect = COMError(
            ENDPOINT_NOT_FOUND, "Not found", None
        )
        self.assertIsNone(self.audio.default_id())
        self.enumerator.GetDefaultAudioEndpoint.side_effect = COMError(
            -2147024891, "Access denied", None
        )
        with self.assertRaises(COMError):
            self.audio.default_id()

    def test_no_devices(self):
        with patch("audio.AudioUtilities.GetAllDevices", return_value=[]), \
                patch.object(self.audio, "default_id", return_value=None):
            self.assertEqual(self.audio.snapshot(), AudioState((), None, 0, False))

    def test_filters_render_active_and_reads_scalar_volume(self):
        devices = [
            Mock(id="z", FriendlyName="Speakers"),
            Mock(id="a", FriendlyName="Headphones"),
        ]
        with patch("audio.AudioUtilities.GetAllDevices", return_value=devices) as all_devices, \
                patch.object(self.audio, "default_id", return_value="a"), \
                patch.object(self.audio, "_endpoint") as endpoint:
            endpoint.return_value.GetMasterVolumeLevelScalar.return_value = 0.42
            endpoint.return_value.GetMute.return_value = 1
            state = self.audio.snapshot()
            all_devices.assert_called_once_with(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
            self.assertEqual([output.id for output in state.outputs], ["a", "z"])
            self.assertEqual(state.volume, 42)
            self.assertTrue(state.muted)

    def test_switches_all_roles_and_checks_result(self):
        collection = self.enumerator.EnumAudioEndpoints.return_value
        collection.GetCount.return_value = 1
        collection.Item.return_value.GetId.return_value = "speaker"
        with patch("audio.AudioUtilities.SetDefaultDevice") as select, \
                patch.object(self.audio, "default_id", return_value="speaker") as default:
            self.audio.select_output("speaker")
            select.assert_called_once_with("speaker", roles=ROLES)
            self.assertEqual([call.args[0] for call in default.call_args_list], list(ROLES))
        with patch("audio.AudioUtilities.SetDefaultDevice"), \
                patch.object(self.audio, "default_id", return_value="other"):
            with self.assertRaisesRegex(RuntimeError, "partiel"):
                self.audio.select_output("speaker")

    def test_disconnected_output_is_not_selected(self):
        self.enumerator.EnumAudioEndpoints.return_value.GetCount.return_value = 0
        with patch("audio.AudioUtilities.SetDefaultDevice") as select:
            with self.assertRaises(ValueError):
                self.audio.select_output("disconnected")
            select.assert_not_called()

    def test_default_uses_multimedia_render(self):
        self.enumerator.GetDefaultAudioEndpoint.return_value.GetId.return_value = "speaker"
        self.assertEqual(self.audio.default_id(), "speaker")
        self.enumerator.GetDefaultAudioEndpoint.assert_called_once_with(
            EDataFlow.eRender.value, ERole.eMultimedia.value
        )
