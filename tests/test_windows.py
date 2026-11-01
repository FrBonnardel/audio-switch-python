from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

import windows


class StartupTests(unittest.TestCase):
    def test_frozen_command_quotes_paths(self):
        with patch.object(windows.sys, "frozen", True, create=True), \
                patch.object(windows.sys, "executable", r"C:\My Apps\AudioSwitchPython.exe"):
            self.assertEqual(windows.startup_command(), '"C:\\My Apps\\AudioSwitchPython.exe"')

    def test_python_command_uses_pythonw_and_absolute_script(self):
        with patch.object(windows.sys, "frozen", False, create=True), \
                patch.object(windows.sys, "executable", r"C:\My Apps\python.exe"), \
                patch.object(Path, "is_file", return_value=True):
            expected = subprocess.list2cmdline([
                r"C:\My Apps\pythonw.exe",
                str(Path(windows.__file__).with_name("app.py")),
            ])
            self.assertEqual(windows.startup_command(), expected)

    def test_missing_registry_value_is_disabled(self):
        with patch.object(windows.winreg, "OpenKey", side_effect=FileNotFoundError):
            self.assertFalse(windows.startup_enabled())

    def test_permission_failure_is_not_silently_ignored(self):
        with patch.object(windows.winreg, "OpenKey", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                windows.startup_enabled()

    def test_startup_writes_only_user_registry(self):
        key = Mock()
        with patch.object(windows.winreg, "CreateKeyEx") as create, \
                patch.object(windows.winreg, "SetValueEx") as write, \
                patch.object(windows, "startup_command", return_value='"app.exe"'), \
                patch.object(windows, "startup_enabled", return_value=True):
            create.return_value.__enter__.return_value = key
            windows.set_startup(True)
            self.assertEqual(create.call_args.args[0], windows.winreg.HKEY_CURRENT_USER)
            write.assert_called_once_with(key, windows.APP_NAME, 0,
                                          windows.winreg.REG_SZ, '"app.exe"')

    def test_verifies_registry_change(self):
        with patch.object(windows.winreg, "CreateKeyEx"), \
                patch.object(windows.winreg, "SetValueEx"), \
                patch.object(windows, "startup_enabled", return_value=False), \
                patch.object(windows, "startup_command", return_value="app.exe"):
            with self.assertRaises(OSError):
                windows.set_startup(True)
