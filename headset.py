import json
import threading
import time

import hid
from PySide6.QtCore import QSettings, QThread, Signal

from audio import AudioController, ROLES


class ArctisReceiver:
    def connected(self) -> bool:
        receivers = [
            device for device in hid.enumerate(0x1038)
            if device["product_id"] in (0x1260, 0x12AD)
            and device["usage_page"] == 0xFF43 and device["usage"] == 0x0202
        ]
        if not receivers:
            return False
        if len(receivers) != 1:
            raise RuntimeError("Plusieurs recepteurs Arctis 7 : detection ambigue.")
        device = hid.device()
        try:
            device.open_path(receivers[0]["path"])
            # Read-only battery query: zero means the wireless headset is offline.
            if device.write(bytes((0x06, 0x18))) <= 0:
                raise OSError("Le recepteur Arctis 7 refuse la requete d'etat.")
            deadline = time.monotonic() + 0.8
            while time.monotonic() < deadline:
                report = device.read(64, 200)
                if len(report) >= 3 and report[:2] == [0x06, 0x18]:
                    if report[2] > 100:
                        raise ValueError("Reponse batterie Arctis 7 invalide.")
                    return report[2] > 0
            # A timeout can be a GG/USB conflict, not proof that the headset is off.
            raise TimeoutError("Le recepteur Arctis 7 ne repond pas (GG ou USB occupe).")
        finally:
            device.close()


class HeadsetMonitor(QThread):
    presence = Signal(bool)
    failure = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stop_event = threading.Event()

    def run(self) -> None:
        receiver = ArctisReceiver()
        candidate = None
        count = 0
        while not self.stop_event.is_set():
            try:
                connected = receiver.connected()
            except (OSError, RuntimeError, ValueError) as error:
                candidate, count = None, 0
                self.failure.emit(str(error))
            else:
                count = count + 1 if connected == candidate else 1
                candidate = connected
                if count >= 2:
                    self.presence.emit(connected)
            self.stop_event.wait(1)

    def stop(self) -> None:
        self.stop_event.set()
        self.wait()


class AutoSwitcher:
    def __init__(self, audio: AudioController, settings: QSettings):
        self.audio = audio
        self.settings = settings
        self.enabled = settings.value("enabled", True, type=bool)
        self.target: str | None = settings.value("target", None)
        raw = settings.value("previous", "")
        self.previous = {}
        if raw:
            stored = json.loads(raw)
            if not isinstance(stored, dict) or set(stored) != {role.name for role in ROLES}:
                raise ValueError("Sauvegarde des sorties automatiques invalide.")
            if any(not isinstance(value, str) or not value for value in stored.values()):
                raise ValueError("Identifiant de sortie sauvegarde invalide.")
            self.previous = {role: stored[role.name] for role in ROLES}
            if not self.target:
                raise ValueError("Sortie Arctis absente de la sauvegarde.")
        self.connected: bool | None = None
        self.engaged = bool(self.previous)

    def save(self) -> None:
        self.settings.setValue("enabled", self.enabled)
        self.settings.setValue("target", self.target or "")
        self.settings.setValue("previous", json.dumps(
            {role.name: value for role, value in self.previous.items()}
        ) if self.previous else "")
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            raise OSError("Impossible de sauvegarder la commutation automatique.")

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.restore()
        self.enabled = enabled
        self.save()
        if enabled and self.connected:
            self.update(True)

    def update(self, connected: bool) -> None:
        self.connected = connected
        if not self.enabled:
            return
        if not connected:
            self.restore()
            return
        if self.engaged:
            return
        if self.previous:
            self.restore()
        state = self.audio.snapshot()
        candidates = [
            output.id for output in state.outputs
            if "arctis 7 game" in output.name.casefold()
        ]
        if len(candidates) != 1:
            raise RuntimeError("La sortie Arctis 7 Game est absente ou ambigue.")
        self.target = candidates[0]
        originals = self.audio.role_outputs()
        if any(value is None for value in originals.values()):
            raise RuntimeError("Une sortie initiale Windows manque : commutation annulee.")
        self.previous = {role: value for role, value in originals.items() if value is not None}
        # Persist before changing Windows so recovery also works after a crash.
        self.save()
        self.audio.select_output(self.target)
        self.engaged = True

    def restore(self) -> None:
        if not self.previous:
            self.engaged = False
            return
        current = self.audio.role_outputs()
        restore = {
            role: original for role, original in self.previous.items()
            if current[role] == self.target and original != self.target
        }
        if restore:
            self.audio.set_role_outputs(restore)
        # A manual change while the headset was on is not overwritten.
        self.previous = {}
        self.engaged = False
        self.save()
