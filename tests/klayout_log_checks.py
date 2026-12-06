"""Run only inside a separate KLayout GUI-capable process, using the offscreen platform."""

import datetime
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import traceback
import unittest

import pya

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
import pocket_log
import pocket_edit
import pocket_edit_mode

app = pya.Application.instance()
mw = app.main_window()


def settle(seconds=0.2):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.process_events()
        time.sleep(0.005)


class ActivityLogChecks(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="pocket-log-")
        pocket_log.DIRECTORY = self.directory
        old = Path(self.directory) / "klayout-2000-01-01.log"
        old.write_text("old\n", encoding="utf-8")
        mw.close_all()
        self.log = pocket_log.collector()
        self.seen = []
        self.log.listeners.append(self.seen.append)

    def tearDown(self):
        self.log.dispose()
        pya._pocket_log = None
        mw.close_all()
        pocket_log.DIRECTORY = None

    def texts(self, category=None):
        return [text for _, kind, text in self.log.entries if category in (None, kind)]

    def test_records_actions_edits_cells_selection_and_messages(self):
        self.assertTrue(self.texts("session")[0].startswith("KLayout "))
        # Old daily files are pruned; today's file gets every entry.
        self.assertFalse((Path(self.directory) / "klayout-2000-01-01.log").exists())

        cellview = mw.create_layout(1)
        view = mw.current_view()
        layout = cellview.layout()
        top = layout.create_cell("TOP")
        cellview.cell = top
        layer = layout.layer(1, 0)
        view.add_missing_layers()
        settle(0.1)
        self.assertTrue(any(text.startswith("TOP in ") for text in self.texts("cell")), self.texts())

        # A menu action, by its QAction (as a key or toolbar button does).
        mw.menu().action("zoom_menu.zoom_fit").trigger()
        self.assertIn("Display › Zoom Fit", self.texts("action"))
        mw.menu().action("edit_menu.mode_menu.box").trigger()
        self.assertTrue(any(text.endswith("Box (on)") for text in self.texts("action")), self.texts("action"))

        # Edits appear as they enter the Undo history; Undo is an action, not an edit.
        view.transaction("Add box")
        top.shapes(layer).insert(pya.Box(0, 0, 100, 100))
        view.commit()
        self.log.poll()
        view.transaction("Stretch box")
        top.shapes(layer).insert(pya.Box(0, 0, 50, 50))
        view.commit()
        self.log.poll()
        self.assertEqual(self.texts("edit"), ["Add box", "Stretch box"])
        mw.menu().action("edit_menu.undo").trigger()
        self.log.poll()
        self.assertEqual(self.texts("edit"), ["Add box", "Stretch box"])
        self.assertTrue(self.texts("action")[-1].endswith("Undo"))

        view.select_all()
        settle(0.5)
        self.assertEqual(self.texts("select")[-1], "1 object selected")

        mw.message("Pocket log check", 1000)
        self.log.poll()
        self.assertIn("Pocket log check", self.texts("message"))

        pocket_log.record("python", "boxify")
        self.assertEqual(self.texts("python"), ["boxify"])
        self.assertEqual(self.seen[-1][1:], ("python", "boxify"))

        # The daily file has the same entries, with the date.
        lines = self.log.path().read_text(encoding="utf-8").splitlines()
        today = datetime.date.today().isoformat()
        self.assertTrue(all(line.startswith(today) for line in lines))
        self.assertTrue(lines[-1].endswith("python   boxify"), lines[-1])
        self.assertTrue(any("edit     Add box" in line for line in lines))

    def test_menus_added_later_are_hooked(self):
        menu = mw.menu()
        action = pya.Action()
        action.title = "Pocket Log Check"
        menu.insert_item("tools_menu.end", "pocket_log_check", action)
        try:
            settle(0.2)
            self.log.scan_actions()
            action.trigger()
            self.assertTrue(any(text.endswith("Pocket Log Check") for text in self.texts("action")),
                            self.texts("action"))
        finally:
            menu.delete_item("tools_menu.pocket_log_check")

    def test_log_in_the_console_in_front(self):
        import contextlib
        import runpy
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        text = lambda key: str(pocket_log.qt_value(console.outputs[key], "toPlainText"))
        try:
            names = [console.tabs.tabText(i) for i in range(pocket_log.qt_value(console.tabs, "count"))]
            self.assertNotIn("Log", names)  # No tab of its own.
            # Pocket Tools > Consoles > Show Log, on by default.
            self.assertEqual(console.log_action.title, "Show Log")
            self.assertTrue(console.log_action.is_checked())
            self.assertTrue(mw.menu().is_valid("pocket_tools.consoles.log"))
            self.assertTrue(mw.menu().is_valid("pocket_tools.consoles.log_folder"))
            # Entries appear in the console in front as they happen.
            console.tabs.setCurrentWidget(console.pages["python"])
            pocket_log.record("action", "Display › Zoom Fit")
            self.assertTrue(text("python").endswith("action   Display › Zoom Fit"), text("python")[-200:])
            # Commands typed in a console are logged, but not echoed again.
            console.remember("python", "boxify")
            self.assertNotIn("python   boxify", text("python"))
            if "ruby" in console.outputs:
                console.tabs.setCurrentWidget(console.pages["ruby"])
                pocket_log.record("edit", "Move")
                self.assertTrue(text("ruby").endswith("edit     Move"), text("ruby")[-200:])
                self.assertNotIn("edit     Move", text("python"))
                console.tabs.setCurrentWidget(console.pages["python"])
            # Show Log off: still recorded, not shown.
            console.log_action.trigger()
            self.assertFalse(console.show_log)
            pocket_log.record("edit", "Move again")
            self.assertNotIn("Move again", text("python"))
            self.assertIn("Move again", self.texts("edit"))
            # log('words') lists earlier lines with every word.
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                console.namespace["log"]("python box")
            self.assertIn("python   boxify", output.getvalue())
            self.assertNotIn("Zoom Fit", output.getvalue())
            console.log_action.trigger()
            self.assertTrue(console.show_log)
        finally:
            console.timer.stop()
            console.dock.hide()

    def test_dispose_stops_logging(self):
        mw.create_layout(1)  # Zoom Fit needs a layout.
        self.log.dispose()
        mw.menu().action("zoom_menu.zoom_fit").trigger()
        self.assertNotIn("Display › Zoom Fit", self.texts("action"))
        self.assertIsNone(pocket_log.record("python", "ignored"))


class EditModeChecks(unittest.TestCase):
    def setUp(self):
        mw.close_all()
        self.mode = pocket_edit_mode.controller()
        self.log = pocket_log.collector()

    def tearDown(self):
        self.mode.dispose()
        pya._pocket_edit_mode = None
        mw.close_all()

    def test_make_read_only_and_editable(self):
        menu = mw.menu()
        self.assertTrue(menu.is_valid("file_menu.pocket_edit_mode"))
        items = list(menu.items("file_menu"))
        if "file_menu.reload" in items and "file_menu.pull_in" in items:
            self.assertEqual(items.index("file_menu.pocket_edit_mode"), items.index("file_menu.pull_in") - 1, items)
        cellview = mw.create_layout(1)
        view = mw.current_view()
        top = cellview.layout().create_cell("TOP")
        cellview.cell = top
        top.shapes(cellview.layout().layer(1, 0)).insert(pya.Box(0, 0, 100, 100))
        view.select_all()
        self.assertEqual(self.mode.action.title, "Make Read Only")

        view.switch_mode("box")
        menu.action("file_menu.pocket_edit_mode").trigger()
        self.assertTrue(pocket_edit_mode.is_read_only(view))
        self.assertEqual(view.mode_name(), "select")
        self.assertEqual(self.mode.action.title, "Make Editable")
        with self.assertRaisesRegex(ValueError, "read only"):
            pocket_edit.execute("boxify", view)
        self.assertIn("Read only: ", [text for _, kind, text in self.log.entries if kind == "mode"][-1])
        # KLayout disables its editing menus for the view.
        self.assertFalse(menu.action("edit_menu.delete").is_enabled())

        # Each view has its own state; a new one starts editable.
        mw.create_layout(1)
        self.assertEqual(self.mode.action.title, "Make Read Only")
        mw.current_view_index = 0
        self.assertEqual(self.mode.action.title, "Make Editable")
        menu.action("file_menu.pocket_edit_mode").trigger()
        self.assertFalse(pocket_edit_mode.is_read_only(view))
        self.assertEqual(self.mode.action.title, "Make Read Only")
        self.assertTrue(menu.action("edit_menu.delete").is_enabled())
        self.assertIn("Editable: ", [text for _, kind, text in self.log.entries if kind == "mode"][-1])

    def test_dispose_gives_views_their_edits_back(self):
        mw.create_layout(1)
        view = mw.current_view()
        self.mode.make_read_only(view)
        self.mode.dispose()
        self.assertFalse(mw.menu().is_valid("file_menu.pocket_edit_mode"))
        self.assertFalse(self.mode.read_only)


output = io.StringIO()
try:
    suite = unittest.TestSuite()
    for case in (ActivityLogChecks, EditModeChecks):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(case))
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
    report = dict(success=result.wasSuccessful(), tests=result.testsRun, output=output.getvalue())
except BaseException:
    report = dict(success=False, output=traceback.format_exc())
finally:
    Path(log_report).write_text(json.dumps(report), encoding="utf-8")
app.exit(0)
