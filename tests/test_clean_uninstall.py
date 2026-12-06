"""Removing Pocket Tools must leave KLayout as it was: settings the package
changes for the session are not left in klayoutrc when KLayout closes."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ("grain.xml", "macros", "pymacros", "python")


def klayout():
    executable = shutil.which("klayout")
    windows_executable = Path.home() / "AppData/Roaming/KLayout/klayout_app.exe"
    if not executable and windows_executable.is_file():
        executable = str(windows_executable)
    return executable


class CleanUninstallTests(unittest.TestCase):
    def run_session(self, home):
        report = home / "report.json"
        if report.exists():
            report.unlink()
        rc = home / "klayoutrc"
        before = rc.stat().st_mtime_ns if rc.exists() else 0
        session = Path(__file__).with_name("klayout_clean_close_session.py")
        process = subprocess.Popen([
            klayout(), "-e", "-rd", "clean_close_report=" + str(report), "-rm", str(session),
        ], env=dict(os.environ, QT_QPA_PLATFORM="offscreen", KLAYOUT_HOME=str(home)),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            # KLayout writes klayoutrc while its main window closes. The
            # offscreen platform may not let the process end afterwards.
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and process.poll() is None:
                if report.exists() and rc.exists() and rc.stat().st_mtime_ns != before:
                    time.sleep(1)
                    break
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=30)
        self.assertTrue(report.is_file(), "the session did not run")
        self.assertNotEqual(rc.stat().st_mtime_ns, before, "KLayout did not write klayoutrc")
        settings = rc.read_text(encoding="utf-8")
        return json.loads(report.read_text(encoding="utf-8")), settings

    @staticmethod
    def setting(settings, name):
        match = re.search("<%s>([^<]*)</%s>" % (name, name), settings)
        return match.group(1) if match else None

    @staticmethod
    def binding(settings, path):
        match = re.search(r"(?:^|;|\n)%s:([^;\n]*)" % re.escape(path), settings)
        return match.group(1).strip("'") if match else None

    def test_klayoutrc_is_clean_after_closing_with_the_package(self):
        if not klayout():
            self.skipTest("KLayout executable not available")
        with TemporaryDirectory(prefix="pocket-clean-") as temporary:
            home = Path(temporary)
            package = home / "salt" / "PocketTools"
            for name in PACKAGE:
                source = ROOT / name
                if source.is_dir():
                    shutil.copytree(source, package / name,
                                    ignore=shutil.ignore_patterns("__pycache__"))
                else:
                    package.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, package / name)
            # Left by an older Pocket Tools: the theme color in KLayout's settings.
            (home / "pocket-theme.txt").write_text("solarized_dark\n", encoding="utf-8")
            (home / "klayoutrc").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n<config>\n'
                " <background-color>#002b36</background-color>\n"
                " <layer-search-as-filter>true</layer-search-as-filter>\n"
                " <layer-search-case-sensitive>false</layer-search-case-sensitive>\n"
                "</config>\n", encoding="utf-8")

            session, settings = self.run_session(home)
            # While the package runs, the theme and the bindkeys are active...
            self.assertEqual(session["session"]["background"].lower(), "#002b36")
            self.assertEqual(session["session"]["move"], "M")
            self.assertEqual(session["session"]["searches"], 1)
            # ...but KLayout's settings file keeps its own values.
            self.assertEqual(self.setting(settings, "background-color"), "auto")
            self.assertEqual(self.setting(settings, "layers-always-show-source"), "false")
            # The native layer filter options the search bar uses are KLayout's again.
            self.assertEqual(self.setting(settings, "layer-search-as-filter"), "false")
            self.assertEqual(self.setting(settings, "layer-search-case-sensitive"), "true")
            self.assertEqual(self.setting(settings, "layer-search-as-expressions"), "true")
            self.assertIn(self.binding(settings, "pocket_tools.tools.move"), ("", None))
            self.assertTrue(session["session"]["guard"])

            # A second start themes again: nothing is lost for the user.
            session, settings = self.run_session(home)
            self.assertEqual(session["session"]["background"].lower(), "#002b36")
            self.assertEqual(session["session"]["move"], "M")
            self.assertEqual(self.setting(settings, "background-color"), "auto")

            # The user's own canvas color survives the theme...
            settings = settings.replace("<background-color>auto<", "<background-color>#123456<")
            (home / "klayoutrc").write_text(settings, encoding="utf-8")
            session, settings = self.run_session(home)
            self.assertEqual(session["session"]["background"].lower(), "#002b36")
            self.assertEqual(self.setting(settings, "background-color"), "#123456")

            # ...and after removing the package KLayout starts with it.
            shutil.rmtree(package)
            session, settings = self.run_session(home)
            self.assertEqual(session["session"]["background"], "#123456")
            self.assertFalse(session["session"]["guard"])
            self.assertIsNone(session["session"]["move"])


if __name__ == "__main__":
    unittest.main()
