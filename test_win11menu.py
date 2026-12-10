"""Windows 11 menu: the package manifest, and the switches never touching what the user set themselves."""
import os
import re
import unittest
from unittest import mock

import make_menu_package
import win11menu

ROOT = os.path.dirname(os.path.abspath(__file__))


class ManifestTest(unittest.TestCase):
    def test_version_has_four_parts(self):
        self.assertEqual(make_menu_package.package_version("1.0.14"), "1.0.14.0")
        self.assertEqual(make_menu_package.package_version("2.1"), "2.1.0.0")

    def test_manifest_is_filled_and_names_the_dll_class(self):
        text = make_menu_package.manifest("1.0.14")
        self.assertIn('Publisher="CN=MxZip"', text)
        self.assertIn('Version="1.0.14.0"', text)
        self.assertNotIn("@", text.split("-->", 1)[1])
        with open(os.path.join(ROOT, "shell", "mxzipshell.cpp"), encoding="utf-8") as f:
            cpp = f.read()
        guid = re.search(r"// \{([0-9A-F-]+)\}: the Windows 11 menu command", cpp).group(1)
        self.assertEqual(text.count(f'"{guid}"'), 3)  # both item types and the COM class
        comments = re.findall(r"<!--(.*?)-->", text, re.S)
        self.assertFalse(any("--" in c for c in comments))  # "--" is not allowed inside an XML comment


class SwitchTest(unittest.TestCase):
    def test_uninstall_keeps_a_classic_menu_the_user_set(self):
        with mock.patch.object(win11menu, "_state", return_value=0), \
                mock.patch.object(win11menu, "installed", return_value=False), \
                mock.patch.object(win11menu, "set_classic") as classic, \
                mock.patch.object(win11menu.winreg, "DeleteKey"):
            win11menu.remove_all()
        classic.assert_not_called()

    def test_uninstall_undoes_the_classic_menu_mxzip_set(self):
        with mock.patch.object(win11menu, "_state", side_effect=lambda n: int(n == "ClassicByMxZip")), \
                mock.patch.object(win11menu, "installed", return_value=False), \
                mock.patch.object(win11menu, "set_classic") as classic, \
                mock.patch.object(win11menu.winreg, "DeleteKey"):
            win11menu.remove_all()
        classic.assert_called_once_with(False, restart=False)

    def test_refresh_never_prompts(self):
        with mock.patch.object(win11menu, "modern_on", return_value=True), \
                mock.patch.object(win11menu, "enable") as enable:
            win11menu.refresh()
        enable.assert_called_once_with(interactive=False)
        with mock.patch.object(win11menu, "modern_on", return_value=False), \
                mock.patch.object(win11menu, "enable") as enable:
            win11menu.refresh()
        enable.assert_not_called()

    def test_untrusted_certificate_without_prompt_fails_quietly(self):
        with mock.patch.object(win11menu, "package_files", return_value=("a.msix", "a.cer", "dir")), \
                mock.patch("mxzip_gui.shell_dll_source", return_value="x.dll"), \
                mock.patch.object(win11menu, "_external_dir", return_value="ext"), \
                mock.patch.object(win11menu, "cert_trusted", return_value=False), \
                mock.patch.object(win11menu, "trust_cert") as trust, \
                mock.patch.object(win11menu, "_powershell") as ps:
            with self.assertRaises(win11menu.MenuError):
                win11menu.enable(interactive=False)
        trust.assert_not_called()
        ps.assert_not_called()

    def test_cli(self):
        with mock.patch.object(win11menu, "enable") as enable, mock.patch.object(win11menu, "disable") as disable:
            self.assertEqual(win11menu.main(["--modern-menu", "on"]), 0)
            self.assertEqual(win11menu.main(["--modern-menu", "off"]), 0)
        enable.assert_called_once_with()
        disable.assert_called_once_with()
        with mock.patch.object(win11menu, "set_classic", side_effect=win11menu.MenuError("x")):
            self.assertEqual(win11menu.main(["--classic-menu", "on"]), 1)


if __name__ == "__main__":
    unittest.main()
