import ast
import base64
import json
import code
import contextlib
import io
import os
from pathlib import Path
import queue
import shlex
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
import pocket_pdk


class ConsoleUXTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((ROOT / "pymacros/pocket_console.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PocketConsole")
        self.launch = Mock()
        data = TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.app = SimpleNamespace(applicationFilePath=sys.executable, is_editable=lambda: True,
                                   application_data_path=lambda: data.name)
        self.ns = dict(pocket_pdk=pocket_pdk, shlex=shlex, Path=Path, queue=queue,
                       subprocess=SimpleNamespace(Popen=self.launch), PYTHON="python",
                       qt_value=lambda obj, name: getattr(obj, name), orange_prompt=lambda text: text,
                       code=code, contextlib=contextlib, io=io, os=os, sys=sys,
                       RESTART_SESSION="pocket-restart-session.lys",
                       RESTART_WINDOW="pocket-restart-window.json", json=json, base64=base64)
        self.ns["pya"] = SimpleNamespace(Application=SimpleNamespace(instance=lambda: self.app),
                                         Qt=SimpleNamespace(WindowMaximized=2, WindowFullScreen=4))
        shell = {"POWERSHELL_ALIASES", "BASH_BUILTINS", "SHELL_EXCLUDED", "PYTHON_KEYWORDS", "RUBY_KEYWORDS",
                 "SHELL_PATH", "SHELL_WORD", "LANGUAGE_FOLLOW", "is_shell_name", "shell_route",
                 "SHELL_CACHE", "SHELL_CACHE_SECONDS", "on_path"}
        helpers = [n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name in shell | {"echo"}
                   or isinstance(n, ast.Assign) and any(getattr(t, "id", None) in shell for t in n.targets)]
        self.ns.update(RUBY="ruby", PROMPT="klayout>>", keyword=__import__("keyword"), re=__import__("re"), shutil=__import__("shutil"),
                       time=__import__("time"))
        self.ns["ast"] = ast
        exec(compile(ast.Module(body=helpers + [node], type_ignores=[]), "<console>", "exec"), self.ns)
        self.console = self.ns["PocketConsole"].__new__(self.ns["PocketConsole"])
        self.console.pdk_installing = self.console.shell_busy = self.console.more = False
        self.console.restart_pending = False
        self.console.cwd = str(ROOT)
        self.console.mw = SimpleNamespace(close=Mock(return_value=True), show=Mock(),
                                          views=Mock(return_value=0), save_session=Mock(),
                                          windowState=2, saveGeometry=b"geometry")

    def test_restart_requires_yes_and_honors_save_cancellation(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.console.dispatch_console("restart")
            self.launch.assert_not_called()
            self.assertTrue(self.console.restart_pending)
            self.console.dispatch_console("n")
            self.assertFalse(self.console.restart_pending)
            self.launch.assert_not_called()
            self.console.dispatch_console("pdk restart")
            self.console.mw.close.return_value = False
            self.console.dispatch_console("y")
            self.launch.assert_not_called()
            self.console.dispatch_console("restart")
            self.console.mw.close.return_value = True
            self.console.dispatch_console("y")
            self.launch.assert_called_once_with([sys.executable, "-e"], cwd=str(ROOT))

    def test_restart_blocked_while_busy_and_invalid_args_do_not_restart(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.console.pdk_installing = True
            self.console.dispatch_console("restart")
            self.assertFalse(self.console.restart_pending)
            self.console.restart_klayout()
            self.console.pdk_installing = False
            self.console.shell_busy = True
            self.console.dispatch_console("restart")
            self.assertFalse(self.console.restart_pending)
            self.console.shell_busy = False
            self.console.dispatch_console("pdk restart extra")
            self.console.dispatch_console("restart extra")
        self.assertIn("Syntax", output.getvalue())
        self.launch.assert_not_called()
        self.console.mw.close.assert_not_called()

    def test_restart_reopens_saved_layouts_through_a_session(self):
        def view(*names):
            cellviews = [SimpleNamespace(filename=lambda name=name: name) for name in names]
            return SimpleNamespace(cellviews=lambda: len(cellviews), cellview=lambda i: cellviews[i])
        views = [view("C:/designs/chip.gds"), view("")]
        mw = self.console.mw
        mw.views.return_value = len(views)
        mw.view = lambda i: views[i]
        mw.save_session.side_effect = lambda path: Path(path).write_text("session")
        with TemporaryDirectory() as data:
            self.app.application_data_path = lambda: data
            session = Path(data) / "pocket-restart-session.lys"
            window = Path(data) / "pocket-restart-window.json"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                mw.close.return_value = False
                self.console.restart_klayout()
                self.assertFalse(session.exists())  # Cancelled: nothing left behind.
                self.assertFalse(window.exists())
                mw.close.return_value = True
                self.console.restart_klayout()
            self.launch.assert_called_once_with([sys.executable, "-e", "-u", str(session)], cwd=str(ROOT))
            self.assertTrue(session.is_file())
            self.assertIn("never saved", output.getvalue())
            saved = json.loads(window.read_text(encoding="utf-8"))
            self.assertEqual(base64.b64decode(saved["geometry"]), b"geometry")
            self.assertTrue(saved["maximized"])
            self.assertFalse(saved["fullscreen"])
            # The new instance reapplies it once: normal first, then maximized.
            calls = []
            mw.restoreGeometry = lambda geometry: calls.append(("geometry", geometry))
            mw.showNormal = lambda: calls.append("normal")
            mw.showMaximized = lambda: calls.append("maximized")
            mw.showFullScreen = lambda: calls.append("fullscreen")
            self.assertTrue(self.console.restore_restart_window())
            self.assertEqual(calls, [("geometry", b"geometry"), "normal", "maximized"])
            self.assertFalse(window.exists())
            self.assertFalse(self.console.restore_restart_window())
            # Only unsaved layouts: restart without a session.
            self.launch.reset_mock()
            views[:] = [view("")]
            mw.views.return_value = 1
            with contextlib.redirect_stdout(io.StringIO()):
                self.console.restart_klayout()
            self.launch.assert_called_once_with([sys.executable, "-e"], cwd=str(ROOT))

    def test_launcher_failure_restores_the_window(self):
        self.launch.side_effect = OSError("launcher unavailable")
        with self.assertRaises(OSError):
            self.console.restart_klayout()
        self.console.mw.show.assert_called_once()

    def test_invalid_pdk_shows_readable_error_without_traceback(self):
        self.app.application_data_path = lambda: str(ROOT)
        self.app.klayout_path = lambda: []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.console.dispatch_console("pdk status unknown-pdk")
        self.assertIn("ERROR", output.getvalue())
        self.assertIn("Unknown PDK", output.getvalue())
        self.assertNotIn("Traceback", output.getvalue())

    def test_other_python_input_defers_restart_and_multiline_is_unchanged(self):
        console = self.console
        entry = SimpleNamespace(text="", clear=lambda: None)
        console.entries = {"python": entry}
        console.prompts = {"python": SimpleNamespace(setText=lambda text: None)}
        console.histories = {"python": []}
        console.positions = {"python": 0}
        console.namespace = {}
        console.console = code.InteractiveConsole(console.namespace)
        console.python_busy = False
        history = []
        console.write = lambda tab, message: history.append(message)
        def submit(text):
            entry.text = text
            console.execute_python()
        console.restart_pending = True
        submit("answer = 42")
        self.assertFalse(console.restart_pending)
        self.assertEqual(console.namespace["answer"], 42)
        submit('text = """')
        self.assertTrue(console.more)
        console.restart_pending = True
        submit("y")
        submit('"""')
        self.assertEqual(console.namespace["text"], "\ny\n")
        self.assertTrue(console.restart_pending)
        submit("n")
        self.assertFalse(console.restart_pending)
        self.assertIn("restart [y/n] >> n", history)
        self.assertEqual(console.histories["python"][-1], "n")
        self.launch.assert_not_called()

    def test_tables_wrap_and_status_distinguishes_managed_and_external(self):
        table = pocket_pdk.ascii_table(("Field", "Value"), [("Path", "C:/My PDKs/" + "a" * 100), ("Result", "line 1\nline 2")])
        self.assertEqual(len(set(map(len, table.splitlines()))), 1)
        self.assertIn("line 2", table)
        self.assertIn("+", pocket_pdk.ascii_table(("Empty",), []))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            details = dict(pocket_pdk.status_details(root, "sky130"))
            self.assertEqual(details["Status"], "Available")
            spec = pocket_pdk.source_for("sky130")
            managed = root / "salt" / spec["folder"]
            technology = managed / spec["technology"]
            technology.parent.mkdir(parents=True)
            technology.write_text("technology")
            (managed / pocket_pdk.REVISION_FILE).write_text("revision")
            details = dict(pocket_pdk.status_details(root, "sky130"))
            self.assertEqual(details["Status"], "Installed")
            self.assertEqual(details["Path"], str(managed))
            self.assertIn("Installed", pocket_pdk.list_table(root))

    def make_entry(self):
        console = self.console
        entry = SimpleNamespace(text="", cursorPosition=0)
        entry.setText = lambda text: setattr(entry, "text", text)
        entry.setCursorPosition = lambda cursor: setattr(entry, "cursorPosition", cursor)
        console.entries = {"python": entry}
        shown = []
        console.write = lambda tab, text: shown.append(text)
        console.outputs = {}
        self.ns["utf16_length"] = lambda text: len(text.encode("utf-16-le")) // 2

        def complete(text, cursor=None):
            entry.text = text
            entry.cursorPosition = len(text.encode("utf-16-le")) // 2 if cursor is None else cursor
            console.complete_pdk()
            return entry.text
        return entry, shown, complete

    def test_pdk_autocomplete_is_unix_style_and_preserves_existing_arguments(self):
        console = self.console
        entry, shown, complete = self.make_entry()
        self.assertEqual(complete("pd"), "pdk ")
        self.assertEqual(shown, [])  # A single match: nothing listed.
        # Several matches and nothing shared: the line stays, the options are listed.
        self.assertEqual(complete("pdk "), "pdk ")
        for name in ("help", "list", "status", "install", "remove", "restart"):
            self.assertIn(name, shown[-1])
        self.assertEqual(complete("pdk re"), "pdk re")
        self.assertEqual(shown[-1].split(), ["remove", "restart"])
        self.assertEqual(complete("pdk res"), "pdk restart ")
        self.assertEqual(complete("pdk ins"), "pdk install ")
        # Completes only up to where the options stop agreeing.
        shown.clear()
        self.assertEqual(complete("pdk install gf"), "pdk install gf180mcu")
        self.assertEqual(entry.cursorPosition, len("pdk install gf180mcu"))
        self.assertEqual(sorted(shown[-1].split()), ["gf180mcuA", "gf180mcuB", "gf180mcuC", "gf180mcuD"])
        self.assertEqual(complete("pdk install gf180mcuD"), "pdk install gf180mcuD ")
        self.assertEqual(complete("pdk install sky130 --so"), "pdk install sky130 --source ")
        suffix = ' --source "C:\\My PDKs U0001f680"'
        self.assertEqual(complete("pdk install sk130" + suffix, len("pdk install sk")), "pdk install sky130" + suffix)
        for text in ('pdk("install", "sky")', 'pdk install sky130 --source "C:\\My PDKs"'):
            self.assertEqual(complete(text), text)
        console.more = True
        self.assertEqual(complete("pdk sta"), "pdk sta")

    def test_edit_command_autocomplete_and_python_is_preserved(self):
        console = self.console
        entry, shown, complete = self.make_entry()
        for command in ("help",) + console.EDIT_COMMANDS + ("restart",):
            self.assertEqual(complete(command[:3]), command + " ")
        shown.clear()
        self.assertEqual(complete("re"), "re")  # reverse-difference and restart
        self.assertEqual(shown[-1].split(), ["reverse-difference", "restart"])
        self.assertEqual(complete("boxfy", cursor=3), "boxify ")
        for text in ("boxify()", "merge = 1", "print('union')", "obj.merge", "union extra"):
            self.assertEqual(complete(text), text)
        self.assertEqual(complete(""), "")
        self.assertIn("boxify", shown[-1])
        console.more = True
        self.assertEqual(complete("    bo"), "    bo")

    def test_common_prefix_and_option_columns(self):
        cls = self.ns["PocketConsole"]
        self.assertEqual(cls.common_prefix(["Get-ChildItem", "get-childitem2", "Get-Child"]), "Get-Child")
        self.assertEqual(cls.common_prefix(["abc", "xyz"]), "")
        self.assertEqual(cls.common_prefix(["only"]), "only")
        text = cls.option_columns(["a", "bb", "ccc", "dddd", "e"], width=12)
        # Cells of 6 characters, two per line, filled down then across.
        self.assertEqual(text.split("\n"), ["a     dddd", "bb    e", "ccc"])
        self.assertEqual(cls.option_columns(["x" * 30, "y"], width=10).split("\n"), ["x" * 30, "y"])

    def test_shell_completion_lists_and_completes_the_shared_start(self):
        console = self.console
        entry, shown, _ = self.make_entry()
        console.entries["ruby"] = entry
        def tab(original, start, length, matches, items=None):
            entry.text = original
            console.completion_owner = "ruby"
            console.completion_cache = dict(original=original, start=start, length=length,
                                            matches=matches, items=items or matches,
                                            shown=original, cursor=len(original), cwd="", owner="ruby")
            console.apply_completion()
            return entry.text
        self.assertEqual(tab("git sta", 4, 3, ["status"]), "git status")
        self.assertEqual(shown, [])
        self.assertEqual(tab("cd Doc", 3, 3, [".\\Documents", ".\\Docker"], ["Documents", "Docker"]), "cd .\\Doc")
        self.assertEqual(shown[-1].split(), ["Documents", "Docker"])
        self.assertEqual(tab("ls x", 3, 1, ["xa", "yb"]), "ls x")  # Nothing shared: unchanged.
        self.assertEqual(shown[-1].split(), ["xa", "yb"])

if __name__ == "__main__":
    unittest.main()
