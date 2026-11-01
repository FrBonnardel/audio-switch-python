from dataclasses import dataclass

from comtypes import COMError
from pycaw.constants import DEVICE_STATE, EDataFlow, ERole
from pycaw.pycaw import AudioUtilities


ROLES = (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications)
ENDPOINT_NOT_FOUND = -2147023728


@dataclass(frozen=True)
class Output:
    id: str
    name: str


@dataclass(frozen=True)
class AudioState:
    outputs: tuple[Output, ...]
    default_id: str | None
    volume: int
    muted: bool


class AudioController:
    def __init__(self):
        self.enumerator = AudioUtilities.GetDeviceEnumerator()

    def default_id(self, role: ERole = ERole.eMultimedia) -> str | None:
        try:
            return self.enumerator.GetDefaultAudioEndpoint(
                EDataFlow.eRender.value, role.value
            ).GetId()
        except COMError as error:
            if error.hresult == ENDPOINT_NOT_FOUND:
                return None
            raise

    def _endpoint(self, device_id: str):
        device = AudioUtilities.CreateDevice(self.enumerator.GetDevice(device_id))
        if device is None:
            raise RuntimeError("La sortie audio n'est plus disponible.")
        return device.EndpointVolume

    def snapshot(self) -> AudioState:
        devices = AudioUtilities.GetAllDevices(
            EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value
        )
        outputs = tuple(sorted(
            (Output(device.id, device.FriendlyName or device.id) for device in devices),
            key=lambda output: (output.name.casefold(), output.id),
        ))
        default_id = self.default_id()
        if default_id is None:
            return AudioState(outputs, None, 0, False)
        endpoint = self._endpoint(default_id)
        return AudioState(
            outputs, default_id,
            round(endpoint.GetMasterVolumeLevelScalar() * 100),
            bool(endpoint.GetMute()),
        )

    def set_volume(self, device_id: str, percent: int) -> None:
        if not 0 <= percent <= 100:
            raise ValueError("Le volume doit etre compris entre 0 et 100.")
        self._endpoint(device_id).SetMasterVolumeLevelScalar(percent / 100, None)

    def set_mute(self, device_id: str, muted: bool) -> None:
        self._endpoint(device_id).SetMute(muted, None)

    def select_output(self, device_id: str) -> None:
        self.set_role_outputs({role: device_id for role in ROLES})

    def role_outputs(self) -> dict[ERole, str | None]:
        return {role: self.default_id(role) for role in ROLES}

    def set_role_outputs(self, outputs: dict[ERole, str]) -> None:
        active = self.enumerator.EnumAudioEndpoints(
            EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value
        )
        active_ids = {
            active.Item(index).GetId() for index in range(active.GetCount())
        }
        if not set(outputs.values()).issubset(active_ids):
            raise ValueError("Cette sortie a ete debranchee. Actualise la liste.")
        for device_id in dict.fromkeys(outputs.values()):
            roles = tuple(role for role, target in outputs.items() if target == device_id)
            AudioUtilities.SetDefaultDevice(device_id, roles=roles)
        if any(self.default_id(role) != device_id for role, device_id in outputs.items()):
            raise RuntimeError(
                "Windows n'a pas applique la sortie a tous les roles audio. "
                "Le changement peut avoir ete partiel."
            )
