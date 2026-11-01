import os
from pathlib import Path
import subprocess
import sys
import winreg


APP_NAME = "AudioSwitchPython"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def data_directory() -> Path:
    directory = Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def startup_command() -> str:
    if getattr(sys, "frozen", False):
        arguments = [sys.executable]
    else:
        interpreter = Path(sys.executable).with_name("pythonw.exe")
        if not interpreter.is_file():
            raise FileNotFoundError("pythonw.exe est introuvable.")
        arguments = [str(interpreter), str(Path(__file__).with_name("app.py"))]
    return subprocess.list2cmdline(arguments)


def startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            command, _ = winreg.QueryValueEx(key, APP_NAME)
    except FileNotFoundError:
        return False
    return command == startup_command()


def set_startup(enabled: bool) -> None:
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
        winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE,
    ) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                return
    if startup_enabled() != enabled:
        raise OSError("Windows n'a pas enregistre le lancement automatique.")
