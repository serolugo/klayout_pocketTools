"""Native Windows/GUI API checks; launched in a separate, isolated KLayout."""
import io
from collections import Counter
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import time
import traceback
import unittest
import xml.etree.ElementTree as ET

import pya

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
import pocket_edit as edit

app = pya.Application.instance()
mw = app.main_window()


class ReleaseChecks(unittest.TestCase):
    def test_drc_status_colors_are_rendered(self):
        # Windows Qt's offscreen platform does not discover system fonts.
        # Load one explicitly so pixel assertions include real text glyphs.
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeui.ttf"
        if font.is_file():
            self.assertGreaterEqual(pya.QFontDatabase.addApplicationFont(str(font)), 0)
            pya.QApplication.setFont(pya.QFont("Segoe UI", 10))
        ruby = pya.Interpreter.ruby_interpreter()
        if ruby is None:
            self.skipTest("Ruby unavailable")
        ruby.eval_string((ROOT / "macros/pocket_themes.rb").read_text(encoding="utf-8"))
        rdb_index = self.view.create_rdb("DRC states")
        database = self.view.rdb(rdb_index)
        cell = database.create_cell("TOP")
        clean = database.create_category("clean_rule")
        failing = database.create_category("failing_rule")
        waived = database.create_category("waived_rule")
        database.create_item(cell, failing).add_value(pya.DBox(0, 0, 1, 1))
        item = database.create_item(cell, waived)
        item.add_value(pya.DBox(2, 0, 3, 1))
        item.add_tag(database.tag_id("waived"))
        self.view.show_rdb(rdb_index, self.cv.index())
        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            app.process_events()
            time.sleep(0.01)
        tree = next(w for w in pya.QApplication.allWidgets()
                    if edit.value(w, "objectName") == "directory_tree")
        tree.expandAll()
        model = edit.value(tree, "model")
        def find(label, parent=pya.QModelIndex()):
            for row in range(model.rowCount(parent)):
                index = model.index(row, 0, parent)
                if str(model.data(index, int(pya.Qt.DisplayRole))) == label:
                    return index
                result = find(label, index)
                if result is not None:
                    return result
        indices = {label: find(label) for label in ("clean_rule", "failing_rule", "waived_rule")}
        self.assertTrue(all(index is not None for index in indices.values()), repr(indices))
        # "Show All" may be off by default; make empty categories visible.
        for index in indices.values():
            tree.setRowHidden(edit.value(index, "row"), edit.value(index, "parent"), False)
        tree.setColumnWidth(0, 300)
        tree.expandAll()
        edit.value(tree, "window").show()
        def rendered_color(index, color=0x00c000):
            tree.doItemsLayout()
            tree.scrollTo(index)
            rect = tree.visualRect(index)
            self.assertTrue(rect.isValid(), repr((model.data(index, 0), edit.value(index, "row"),
                tree.isRowHidden(edit.value(index, "row"), edit.value(index, "parent")),
                model.data(edit.value(index, "parent"), 0))))
            viewport = edit.value(tree, "viewport")
            offset = edit.value(viewport, "pos")
            rect = rect.translated(offset)
            image = edit.value(tree.grab(), "toImage")
            width, height = edit.value(image, "width"), edit.value(image, "height")
            scale = edit.value(image, "devicePixelRatio")
            pixels = Counter(image.pixel(x, y) & 0xffffff
                             for y in range(max(0, int(rect.top * scale)), min(height, int((rect.bottom + 1) * scale)))
                             for x in range(max(0, int(rect.left * scale)), min(width, int((rect.right + 1) * scale))))
            return pixels[color]
        for theme in ("dark", "graphite", "solarized_dark", "light", "solarized_light"):
            ruby.eval_string("PocketThemes.apply('" + theme + "')")
            tree.clearSelection()
            for label in ("clean_rule", "waived_rule"):
                index = indices[label]
                self.assertGreater(rendered_color(index), 0, (theme, label))
                tree.setCurrentIndex(index)
                # Selection must remain readable, and deselecting restores green.
                self.assertTrue(edit.value(tree, "selectionModel").isSelected(index))
                self.assertGreater(rendered_color(index, 0xffffff), 0, (theme, label, "selected"))
                tree.clearSelection()
                self.assertGreater(rendered_color(index), 0, (theme, label, "deselected"))
            self.assertEqual(rendered_color(indices["failing_rule"]), 0, theme)

        # Exercise the native Qt hierarchy used by Salt without making network
        # requests or touching installed packages. A black model foreground
        # must be corrected here, while DRC foregrounds above remain native.
        salt = pya.QDialog(mw)
        salt.setObjectName("SaltManagerDialog")
        layout = pya.QVBoxLayout(salt)
        listing = pya.QTreeWidget(salt)
        listing.setHeaderHidden(True)
        layout.addWidget(listing)
        item = pya.QTreeWidgetItem(["Pocket Tools package"])
        item.setForeground(0, pya.QBrush(pya.QColor("#000000")))
        listing.addTopLevelItem(item)
        salt.resize(420, 140)
        salt.show()
        try:
            for theme, color in (("dark", 0xeeeeee), ("graphite", 0xf1f2f3),
                                 ("solarized_dark", 0xd2dddd), ("light", 0x20242a),
                                 ("solarized_light", 0x344c56)):
                ruby.eval_string("PocketThemes.apply('" + theme + "')")
                listing.clearSelection()
                image = edit.value(listing.grab(), "toImage")
                count = sum((image.pixel(x, y) & 0xffffff) == color
                            for y in range(edit.value(image, "height"))
                            for x in range(edit.value(image, "width")))
                self.assertGreater(count, 0, (theme, "Salt foreground"))
                listing.setCurrentItem(item)
                selected = edit.value(listing.grab(), "toImage")
                count = sum((selected.pixel(x, y) & 0xffffff) == 0xffffff
                            for y in range(edit.value(selected, "height"))
                            for x in range(edit.value(selected, "width")))
                self.assertGreater(count, 0, (theme, "Salt selected foreground"))
        finally:
            salt.hide()
            salt.deleteLater()

    def test_drc_description_contrast(self):
        ruby = pya.Interpreter.ruby_interpreter()
        if ruby is None:
            self.skipTest("Ruby unavailable")
        ruby.eval_string((ROOT / "macros/pocket_themes.rb").read_text(encoding="utf-8"))
        rdb_index = self.view.create_rdb("Theme contrast test")
        self.view.show_rdb(rdb_index, self.cv.index())
        panels = []
        for widget in pya.QApplication.allWidgets():
            if edit.value(widget, "objectName") != "info_text":
                continue
            parent = edit.value(widget, "parent")
            while parent is not None and edit.value(parent, "objectName") not in ("MarkerBrowserPage", "MarkerBrowserDialog"):
                parent = edit.value(parent, "parent")
            if parent is not None:
                panels.append(widget)
        self.assertTrue(panels, "Native DRC Info panel not found")
        panel = panels[0]
        original = edit.value(panel, "toHtml")
        html = ('<p style="color:blue; font-weight:bold">Width violation</p>'
                '<p style="color:red">Error</p><p style="color:gray">Comment</p>'
                '<a href="show-snapshot">Snapshot</a>')
        def color_at(text):
            cursor = panel.document.find(text)
            color = edit.value(edit.value(edit.value(cursor, "charFormat"), "foreground"), "color")
            return edit.value(color, "name")
        try:
            for theme, target in (("dark", "#8dbdf5"), ("graphite", "#a6c8f2"),
                                  ("solarized_dark", "#85c6ee"), ("light", "#0000ff"),
                                  ("solarized_light", "#0000ff")):
                panel.setHtml(html)
                ruby.eval_string("PocketThemes.apply('" + theme + "')")
                self.assertEqual(color_at("Width violation"), target)
                self.assertEqual(color_at("Error"), "#ff0000")
                self.assertEqual(color_at("Comment"), "#808080")
                self.assertTrue(edit.value(edit.value(panel.document.find("Snapshot"), "charFormat"), "isAnchor"))
            ruby.eval_string("PocketThemes.apply('dark')")
            self.assertEqual(color_at("Width violation"), "#8dbdf5")
            ruby.eval_string("PocketThemes.apply('light')")
            self.assertEqual(color_at("Width violation"), "#0000ff")
            ruby.eval_string("PocketThemes.apply('dark')")
            panel.setHtml(html.replace("Width violation", "New violation"))
            # No timer tick or event-loop iteration: the native text update
            # must already have the readable foreground before its first paint.
            ruby.eval_string("raise PocketThemes.instance_variable_get(:@drc_error) if PocketThemes.instance_variable_get(:@drc_error)")
            self.assertEqual(color_at("New violation"), "#8dbdf5")
            for i in range(5):
                panel.setHtml(html.replace("Width violation", "Violation " + str(i)))
                self.assertEqual(color_at("Violation " + str(i)), "#8dbdf5")
            self.assertGreaterEqual(edit.value(edit.value(panel.document.find("Violation 4"), "charFormat"), "fontWeight"), pya.QFont.Bold)
        finally:
            panel.setHtml(original)

    def setUp(self):
        mw.close_all()
        self.cv = mw.create_layout(1)
        self.view = mw.current_view()
        self.layout = self.cv.layout()
        self.cell = self.layout.create_cell("TOP")
        self.cv.cell = self.cell
        self.layer = self.layout.layer(1, 0)
        self.view.add_missing_layers()

    def tearDown(self):
        mw.close_all()

    def insert(self, geometry, layer=None):
        return self.cell.shapes(self.layer if layer is None else layer).insert(geometry)

    def select(self, shapes, seq=None):
        objects = []
        for i, shape in enumerate(shapes):
            obj = pya.ObjectInstPath()
            obj.top = self.cell.cell_index()
            obj.cv_index = self.cv.index()
            obj.shape = shape
            obj.layer = shape.layer
            obj.seq = i if seq is None else seq[i]
            objects.append(obj)
        self.view.object_selection = objects
        for obj in self.view.object_selection:
            self.assertTrue(edit.editable_shape(obj, self.view, self.cv, self.cell) is not None,
                repr(dict(cv_index=obj.cv_index, cv=self.cv.index(), source=obj.source,
                    cell=self.cell.cell_index(), valid=obj.is_valid(self.view),
                    shape_valid=obj.shape.is_valid(), owner=obj.shape.cell.cell_index(),
                    layer=obj.layer, shape_layer=obj.shape.layer,
                    array=obj.shape.is_array_member(), instance=obj.is_cell_inst())))
        self.assertEqual(sorted(obj.seq for obj in self.view.object_selection),
                         sorted(range(len(shapes)) if seq is None else seq))

    def region(self):
        return pya.Region(self.cell.shapes(self.layer)).merged()

    def undo(self):
        mw.call_menu("cm_undo")

    def test_boxify_geometry_and_undo(self):
        rect = pya.Polygon(pya.Box(0, 0, 100, 100))
        redundant = pya.Polygon([pya.Point(200, 0), pya.Point(200, 50),
            pya.Point(200, 100), pya.Point(250, 100), pya.Point(300, 100),
            pya.Point(300, 0)], True)
        self.assertGreater(redundant.num_points_hull(), 4)
        ell = pya.Polygon([pya.Point(0, 0), pya.Point(0, 100), pya.Point(50, 100),
            pya.Point(50, 50), pya.Point(100, 50), pya.Point(100, 0)])
        hole = rect.dup()
        hole.insert_hole([pya.Point(25, 25), pya.Point(75, 25),
                          pya.Point(75, 75), pya.Point(25, 75)])
        diamond = pya.Polygon([pya.Point(0, 50), pya.Point(50, 100),
                              pya.Point(100, 50), pya.Point(50, 0)])
        zero = pya.Polygon([pya.Point(0, 0), pya.Point(10, 0), pya.Point(20, 0)], True)
        for polygon, expected in ((rect, True), (redundant, True), (ell, False),
                                  (hole, False), (diamond, False), (zero, False)):
            self.assertEqual(edit.rectangle_box(polygon) is not None, expected)
        shapes = [self.insert(poly) for poly in (rect, redundant, ell, hole, diamond)]
        shapes[0].set_property("test", "preserve")
        shapes += [self.insert(pya.Box(400, 0, 450, 50)),
                   self.insert(pya.Text("skip", pya.Trans()))]
        self.select(shapes)
        before = self.region()
        self.assertEqual(edit.boxify(self.view), "boxify: 2 converted; 5 skipped.")
        boxes = [s for s in self.cell.shapes(self.layer).each() if s.is_box()]
        self.assertEqual(len(boxes), 3)
        self.assertTrue(any(s.property("test") == "preserve" for s in boxes))
        self.assertTrue((before ^ self.region()).is_empty())
        self.undo()
        self.assertEqual(sum(s.is_polygon() for s in self.cell.shapes(self.layer).each()), 5)
        self.assertTrue((before ^ self.region()).is_empty())

    def pair(self, reverse=False, tie=False, disjoint=False):
        self.cell.shapes(self.layer).clear()
        a = pya.Box(0, 0, 100, 100)
        b = pya.Box(200 if disjoint else 50, 0, 300 if disjoint else 150, 100)
        shapes = [self.insert(a), self.insert(b)]
        self.select(shapes, [0, 0] if tie else [1, 0] if reverse else [0, 1])
        return pya.Region(a), pya.Region(b)

    def test_booleans_order_and_undo(self):
        for operation in ("union", "intersect", "difference", "reverse-difference", "xor"):
            for reverse in (False, True):
                with self.subTest(operation=operation, reverse=reverse):
                    a, b = self.pair(reverse=reverse)
                    if reverse:
                        a, b = b, a
                    expected = {"union": a | b, "intersect": a & b,
                        "difference": a - b, "reverse-difference": b - a, "xor": a ^ b}[operation]
                    edit.boolean(self.view, operation)
                    self.assertTrue((self.region() ^ expected).is_empty())
                    self.undo()
                    self.assertEqual(self.cell.shapes(self.layer).size(), 2)
                    self.assertTrue((self.region() ^ (a | b)).is_empty())

    def test_ties_empty_and_invalid(self):
        for operation in ("difference", "reverse-difference"):
            self.pair(tie=True)
            before = self.region()
            with self.assertRaisesRegex(ValueError, "Shift"):
                edit.boolean(self.view, operation)
            self.assertTrue((before ^ self.region()).is_empty())
            self.assertEqual(self.cell.shapes(self.layer).size(), 2)
        for operation in ("union", "intersect", "xor"):
            a, b = self.pair(tie=True)
            edit.boolean(self.view, operation)
            expected = {"union": a | b, "intersect": a & b, "xor": a ^ b}[operation]
            self.assertTrue((self.region() ^ expected).is_empty())
        self.pair(disjoint=True)
        self.assertIn("empty result", edit.boolean(self.view, "intersect"))
        self.assertEqual(self.cell.shapes(self.layer).size(), 2)
        other = self.layout.layer(2, 0)
        a = self.insert(pya.Box(0, 0, 10, 10))
        b = self.insert(pya.Box(0, 0, 10, 10), other)
        self.select([a, b])
        with self.assertRaisesRegex(ValueError, "same layer"):
            edit.boolean(self.view, "union")

    def test_merge_and_stretch(self):
        self.assertIn("empty selection", edit.execute("merge", self.view))
        edit.execute("stretch", self.view)
        self.assertEqual(self.view.mode_name(), "partial")
        edit.execute("stretch", self.view)
        self.assertEqual(self.view.mode_name(), "move")
        edit.execute("stretch", self.view)
        edit.execute("move", self.view)
        self.assertEqual(self.view.mode_name(), "move")
        a, b = self.pair()
        edit.execute("merge", self.view)
        self.assertEqual(self.cell.shapes(self.layer).size(), 1)
        self.assertTrue((self.region() ^ (a | b)).is_empty())
        self.undo()
        self.assertEqual(self.cell.shapes(self.layer).size(), 2)

    def test_instances_and_other_cells_are_skipped(self):
        child = self.layout.create_cell("CHILD")
        child_shape = child.shapes(self.layer).insert(pya.Polygon(pya.Box(0, 0, 100, 100)))
        instance = self.cell.insert(pya.CellInstArray(child.cell_index(), pya.Trans()))
        obj = pya.ObjectInstPath()
        obj.top = self.cell.cell_index()
        obj.cv_index = self.cv.index()
        obj.append_path(pya.InstElement(instance))
        obj.layer = self.layer
        obj.shape = child_shape
        self.assertTrue(obj.is_valid(self.view))
        self.assertIsNone(edit.editable_shape(obj, self.view, self.cv, self.cell))
        inst_path = pya.ObjectInstPath()
        inst_path.top = self.cell.cell_index()
        inst_path.cv_index = self.cv.index()
        inst_path.append_path(pya.InstElement(instance))
        self.assertTrue(inst_path.is_cell_inst())
        polygon = self.insert(pya.Polygon(pya.Box(200, 0, 300, 100)))
        self.select([polygon])
        self.view.object_selection = list(self.view.object_selection) + [obj, inst_path]
        self.assertEqual(edit.boxify(self.view), "boxify: 1 converted; 2 skipped.")
        self.assertTrue(child_shape.is_polygon())
        self.view.object_selection = [obj, inst_path]
        with self.assertRaisesRegex(ValueError, "editable"):
            edit.boolean(self.view, "union")

    def test_bindkeys_tools_dialog_and_persistence(self):
        import pocket_bindkeys as keys
        runpy.run_path(str(ROOT / "pymacros/pocket_keys.py"))
        manager = pya._pocket_bindkeys
        try:
            manager.reset()
            menu = mw.menu()
            self.assertTrue(menu.is_valid(keys.DIALOG_ITEM))
            self.assertTrue(menu.is_valid(keys.SETUP_PATH))
            bindings = dict(mw.get_key_bindings())
            expected = {"move": "M", "ruler": "K", "stretch": "S", "setup": "E"}
            for tool, key in expected.items():
                self.assertEqual(bindings[keys.TOOLS_MENU + "." + tool], key)
                self.assertTrue(menu.is_valid(keys.TOOLS_MENU + "." + tool))
            others = [path for path, key in bindings.items()
                      if key.upper() in expected.values() and path not in manager.own_paths()]
            self.assertEqual(others, [])
            # Tools: S toggles Partial/Move, K ruler, M move.
            modes = []
            for tool in ("stretch", "ruler", "move", "stretch", "stretch"):
                manager.actions[tool].trigger()
                modes.append(self.view.mode_name())
            self.assertEqual(modes, ["partial", "ruler", "move", "partial", "move"])
            # A conflicting key is freed and given back when Pocket stops using it.
            self.assertEqual(bindings["zoom_menu.select_current_cell"], "Ctrl+S")
            manager.apply(dict(expected, stretch="Ctrl+S"))
            self.assertEqual(dict(mw.get_key_bindings())["zoom_menu.select_current_cell"], "")
            self.assertEqual(manager.released, {"zoom_menu.select_current_cell": "Ctrl+S"})
            manager.reset()
            self.assertEqual(dict(mw.get_key_bindings())["zoom_menu.select_current_cell"], "Ctrl+S")
            self.assertEqual(manager.released, {})
            with self.assertRaisesRegex(ValueError, "Move and Stretch"):
                manager.apply(dict(expected, move="S"))
            # Dialog: duplicates block saving; chords keep only the first key.
            dialog = manager.show_dialog()
            dialog.editors["move"].setKeySequence(pya.QKeySequence("S"))
            self.assertFalse(dialog.save_button.enabled)
            self.assertIn("Move and Stretch", dialog.status.text)
            dialog.editors["move"].setKeySequence(pya.QKeySequence("Shift+M, X"))
            self.assertEqual(dialog.current()["move"], "Shift+M")
            dialog.editors["setup"].clear()
            self.assertTrue(dialog.save_button.enabled)
            self.assertTrue(dialog.save())
            self.assertTrue(dialog.hidden)
            self.assertEqual(manager.actions["move"].shortcut, "Shift+M")
            self.assertEqual(manager.actions["setup"].shortcut, "")
            saved = json.loads(manager.path.read_text(encoding="utf-8"))
            self.assertEqual(saved["keys"]["move"], "Shift+M")
            # Reloading the autorun macro reads the saved keys without duplicating menus.
            runpy.run_path(str(ROOT / "pymacros/pocket_keys.py"))
            manager = pya._pocket_bindkeys
            self.assertEqual(manager.keys, dict(expected, move="Shift+M", setup=""))
            dialog = manager.show_dialog()
            dialog.defaults_button.click()
            self.assertEqual(dialog.current(), expected)
            dialog.reject()
        finally:
            manager.reset()

    def test_bindkeys_custom_commands(self):
        import pocket_bindkeys as keys
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        runpy.run_path(str(ROOT / "pymacros/pocket_keys.py"))
        manager = pya._pocket_bindkeys
        try:
            manager.apply(keys.DEFAULTS, [{"command": "boxify", "key": "Ctrl+S"},
                                          {"command": "hits = [1]", "key": "Shift+H"},
                                          {"command": "reverse-difference", "key": ""}])
            bindings = dict(mw.get_key_bindings())
            self.assertEqual(bindings[keys.TOOLS_MENU + ".custom_0"], "Ctrl+S")
            self.assertEqual(bindings[keys.TOOLS_MENU + ".custom_1"], "Shift+H")
            self.assertEqual(bindings["zoom_menu.select_current_cell"], "")
            # Commands run in py >> without touching what the user is typing.
            self.insert(pya.Polygon(pya.Box(0, 0, 10, 10)))
            self.select(list(self.cell.shapes(self.layer).each()))
            console.entries["python"].setText("typing")
            manager.custom_actions[0].trigger()
            manager.custom_actions[1].trigger()
            self.assertEqual(console.namespace["hits"], [1])
            self.assertEqual(edit.value(console.entries["python"], "text"), "typing")
            self.assertTrue(all(s.is_box() for s in self.cell.shapes(self.layer).each()))
            self.assertIn("klayout>> boxify", edit.value(console.outputs["python"], "toPlainText"))
            # A pending multiline block is never fed a bindkey command.
            console.entries["python"].setText("for i in range(2):")
            console.execute_python()
            manager.custom_actions[1].trigger()
            self.assertTrue(console.more)
            console.entries["python"].setText("")
            console.execute_python()
            for bad, message in (("for x in", "Invalid command"), ("", "Enter the Python"),
                                 ("fit()", "Move and fit")):
                with self.assertRaisesRegex(ValueError, message):
                    manager.apply(keys.DEFAULTS, [{"command": bad, "key": "M" if bad == "fit()" else "J"}])
            # Dialog: add, edit and remove rows; menus follow the saved list.
            dialog = manager.show_dialog()
            self.assertEqual([row["command"] for row in dialog.current_custom()],
                             ["boxify", "hits = [1]", "reverse-difference"])
            row = dialog.add_row()
            self.assertFalse(dialog.save_button.enabled)
            row["command"].setText("xor")
            row["key"].setKeySequence(pya.QKeySequence("X"))
            self.assertTrue(dialog.save_button.enabled)
            dialog.remove_row(dialog.custom_rows[1])
            dialog.defaults_button.click()
            self.assertEqual(len(dialog.custom_rows), 3)
            self.assertTrue(dialog.save())
            self.assertEqual([item["command"] for item in manager.custom],
                             ["boxify", "reverse-difference", "xor"])
            self.assertEqual(mw.menu().action(keys.TOOLS_MENU + ".custom_2").title, "xor")
            self.assertFalse(mw.menu().is_valid(keys.TOOLS_MENU + ".custom_3"))
            runpy.run_path(str(ROOT / "pymacros/pocket_keys.py"))
            manager = pya._pocket_bindkeys
            self.assertEqual(manager.custom[2], {"command": "xor", "key": "X"})
        finally:
            manager.apply(keys.DEFAULTS, [])
            self.assertEqual(dict(mw.get_key_bindings())["zoom_menu.select_current_cell"], "Ctrl+S")
            console.timer.stop()
            console.dock.hide()

    def test_restart_session_reopens_layout_cell_and_zoom(self):
        import tempfile
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        try:
            with tempfile.TemporaryDirectory() as folder:
                gds = Path(folder) / "chip.gds"
                child = self.layout.create_cell("CHILD")
                child.shapes(self.layer).insert(pya.Box(0, 0, 500, 500))
                self.layout.write(str(gds))
                mw.close_all()
                mw.load_layout(str(gds), 1)
                view = mw.current_view()
                view.active_cellview().cell = view.cellview(0).layout().cell("CHILD")
                view.zoom_box(pya.DBox(0.1, 0.1, 0.3, 0.3))
                session = console.save_restart_session()
                self.assertIsNotNone(session)
                text = session.read_text(encoding="utf-8")
                self.assertIn("chip.gds", text)
                self.assertIn("CHILD", text)
                mw.close_all()
                tabs = console.tabs.count
                mw.restore_session(str(session))
                app.process_events()
                # The restored window state hides and re-shows the dock; the
                # consoles stay listed and checked (regression after restart).
                self.assertFalse(console.dock.hidden)
                self.assertEqual(console.tabs.count, tabs)
                self.assertTrue(all(a.is_checked() for a in console.console_actions.values()))
                console.dock.hide()
                console.dock.show()
                app.process_events()
                self.assertEqual(console.tabs.count, tabs)
                view = mw.current_view()
                self.assertEqual(view.active_cellview().cell_name, "CHILD")
                # KLayout fits the saved area to the current canvas proportions.
                wanted = pya.DBox(0.1, 0.1, 0.3, 0.3)
                restored = view.box()
                self.assertTrue(restored.contains(wanted.p1) and restored.contains(wanted.p2), str(restored))
                # Sub-pixel rounding moves the center slightly with the canvas size.
                self.assertLess(restored.center().distance(wanted.center()), 0.005, str(restored))
                self.assertLess(min(restored.width(), restored.height()), 0.25, str(restored))
                console.discard_restart_session(session)
                self.assertFalse(session.exists())
                # The maximized window comes back maximized after the restart.
                mw.showMaximized()
                app.process_events()
                window = console.save_restart_window()
                self.assertTrue(json.loads(window.read_text(encoding="utf-8"))["maximized"])
                mw.showNormal()
                app.process_events()
                self.assertTrue(console.restore_restart_window())
                app.process_events()
                self.assertTrue(int(edit.value(mw, "windowState")) & int(pya.Qt.WindowMaximized))
                self.assertFalse(window.exists())
                mw.showNormal()
                mw.close_all()
                mw.create_layout(1)
                self.assertIsNone(console.save_restart_session())
        finally:
            console.timer.stop()
            console.dock.hide()

    def test_settings_search_sources_placement_and_open(self):
        import pocket_settings_search as search
        runpy.run_path(str(ROOT / "pymacros/pocket_settings.py"))
        box = pya._pocket_settings_search
        dialog = search.setup_dialog()

        def wait_for(condition, seconds=3):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not condition():
                app.process_events()
                time.sleep(0.02)
            return condition()

        def open_modal(entry, inspect):
            """Open a modal dialog through the box; a timer inspects and closes it."""
            seen, ticks = {}, [0]
            window = entry.source.window()

            def poll():
                ticks[0] += 1
                # A fresh KLAYOUT_HOME shows a tip before the Technology Manager.
                tip = search.top_level("TipDialog")
                if tip is not None and tip.isVisible():
                    tip.accept()
                    return
                if window.isVisible() and (box.highlighted or entry.widget is None or ticks[0] > 20):
                    seen.update(inspect(window))
                    window.reject()
                elif ticks[0] > 60:
                    window.reject()
                else:
                    return
                closer.stop()

            closer = pya.QTimer(mw)
            closer.timeout = poll
            closer.start(50)
            try:
                self.assertTrue(box.open(entry))
                wait_for(lambda: seen or ticks[0] > 60, 5)
            finally:
                closer.stop()
                if window.isVisible():
                    window.reject()
                app.process_events()
            return seen

        try:
            mw.resize(1400, 900)
            mw.show()
            app.process_events()
            box.place()
            # Right after Help in the menu bar, and it survives a menu rebuild.
            help_right = edit.value(box.menubar.actionGeometry(box.help_action()), "right")
            self.assertGreater(box.edit.x, help_right)
            self.assertFalse(box.edit.hidden)
            self.assertEqual(box.edit.placeholderText, "Search commands and settings…")
            action = pya.Action()
            action.title = "probe"
            mw.menu().insert_item("help_menu.end", "pocket_probe", action)
            mw.menu().delete_item("help_menu.pocket_probe")
            app.process_events()
            self.assertFalse(box.edit.hidden)

            self.view.switch_mode("path")
            app.process_events()
            entries = box.refresh_index(force=True)
            counts = Counter(entry.source.title for entry in entries)
            self.assertGreater(counts["Setup"], 100)
            for title in ("Command", "Tool Options", "Reader Options", "Writer Options", "Technology Manager", "Menu"):
                self.assertGreater(counts[title], 0, title)
            displays = [entry.display for entry in entries]
            self.assertIn("Grid  —  Setup › Application", displays)
            self.assertIn("GDS2  —  Reader Options", displays)
            self.assertIn("OASIS  —  Writer Options", displays)
            self.assertIn("(Default)  —  Technology Manager", displays)
            self.assertNotIn("edit_menu.mode_menu.path", [entry.key for entry in entries if entry.source.title == "Menu"])
            self.assertEqual(box.matches("zzzz-no-option"), [])
            # Words match anywhere and in any order; names starting with the query come first.
            self.assertIn(("(Default)", "Writer Options"),
                          [entry.key for entry in box.matches("technology writer manager")])
            self.assertTrue(box.matches("grid")[0].text.lower().startswith("grid"))
            box.show_results("big polygons")
            self.assertTrue(any("Reader Options" in row for row in edit.value(box.model, "stringList")))
            box.edit.clear()

            # Setup: selects the page, shows Setup and highlights the option.
            target = next(entry for entry in box.matches("background color")
                          if entry.trail == ("Display", "Background") and entry.widget)
            box.edit.setText("background color")
            self.assertTrue(box.open(target))
            self.assertTrue(wait_for(lambda: dialog.isVisible() and box.highlighted))
            tree = search.child_named(dialog, "items_tree")
            self.assertEqual(tree.currentItem.text(0), "Background")
            self.assertEqual(search.label_of(box.highlighted[0][0]), "Background color")
            self.assertEqual(box.edit.text, "")
            box.clear_highlight()
            self.assertEqual(target.widget.styleSheet, "")
            dialog.reject()
            app.process_events()

            # Reader Options: modal dialog, opened on the format's tab.
            target = next(entry for entry in box.matches("big polygons")
                          if entry.source.title == "Reader Options" and entry.widget)
            other = target.source.tabs()
            other.setCurrentIndex(edit.value(other, "count") - 1)
            seen = open_modal(target, lambda window: {
                "tab": other.tabText(other.currentIndex),
                "label": search.label_of(box.highlighted[0][0]) if box.highlighted else None})
            self.assertEqual(seen, {"tab": "GDS2", "label": "Big polygons"})
            box.clear_highlight()

            # Technology Manager: its tree is filled on show; the page is selected then.
            target = next(entry for entry in entries if entry.source.title == "Technology Manager"
                          and entry.key == ("(Default)", "Reader Options"))
            seen = open_modal(target, lambda window: {
                "page": search.child_named(window, "tech_tree").currentItem.text(0)})
            self.assertEqual(seen, {"page": "Reader Options"})

            # Tool Options: shows the dock on the tool's tab.
            target = next(entry for entry in box.matches("tool options width")
                          if entry.trail == ("Path",) and entry.text == "Width")
            self.assertTrue(box.open(target, defer=False))
            self.assertTrue(wait_for(lambda: bool(box.highlighted)))
            tabs = target.source.tabs()
            self.assertEqual(tabs.tabText(tabs.currentIndex), "Path")
            self.assertTrue(target.source.window().isVisible())
            box.clear_highlight()

            # Menu options toggle, like clicking them.
            grid = mw.menu().action("view_menu.show_grid")
            before = grid.is_checked()
            target = next(entry for entry in box.refresh_index(force=True)
                          if entry.key == "view_menu.show_grid")
            self.assertEqual(target.trail, ("View", "on" if before else "off"))
            self.assertTrue(box.open(target, defer=False))
            self.assertEqual(grid.is_checked(), not before)
            box.open(target, defer=False)
            self.assertEqual(grid.is_checked(), before)

            # Commands: any menu action runs; tool modes are commands too.
            calls = []
            probe = pya.Action()
            probe.title = "Pocket Probe Command"
            probe.shortcut = "Ctrl+Alt+F9"
            probe.on_triggered = lambda: calls.append(1)
            mw.menu().insert_item("tools_menu.end", "pocket_probe_command", probe)
            try:
                found = box.refresh_index(force=True)
                target = next(entry for entry in found if entry.key == "tools_menu.pocket_probe_command")
                self.assertEqual((target.source.title, target.trail), ("Command", ("Tools",)))
                self.assertEqual(box.matches("probe command tools")[0], target)
                self.assertTrue(target.display.endswith("[Ctrl+Alt+F9]"), target.display)
                self.assertTrue(box.open(target, defer=False))
                self.assertEqual(calls, [1])
            finally:
                mw.menu().delete_item("tools_menu.pocket_probe_command")
            modes = [entry for entry in found if entry.key == "edit_menu.mode_menu.ruler"]
            self.assertEqual([entry.source.title for entry in modes], ["Command"])
            # Pocket Console commands run as if typed in py >>.
            console = getattr(pya, "_pocket_console_v1", None)
            names = [entry.key for entry in found if entry.source.title == "Pocket Console"]
            self.assertIn("boxify", names)
            self.assertIn("restart", names)
            if console is not None:
                target = next(entry for entry in found
                              if entry.source.title == "Pocket Console" and entry.key == "help")
                self.assertTrue(box.open(target, defer=False))
                self.assertIn("Editing commands", edit.value(console.outputs["python"], "toPlainText"))
            # Pocket Tools > Search Commands and Settings… focuses the box (Ctrl+Shift+P).
            self.assertEqual(box.search_action.default_shortcut, "Ctrl+Shift+P")
            self.assertTrue(mw.menu().is_valid("pocket_tools.search"))
            app.process_events()  # Let the reset timer of the last open() run first.
            box.search_action.trigger()
            app.process_events()
            focused = edit.value(pya.QApplication, "focusWidget")
            self.assertEqual(edit.value(focused, "objectName") if focused else None, "PocketSettingsSearch")
        finally:
            if dialog is not None and dialog.isVisible():
                dialog.reject()
            self.view.switch_mode("select")
            app.process_events()
            box.dispose()

    def test_console_multiline_input(self):
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        entry = console.entries["python"]
        mw.show()
        app.process_events()
        entry.setFocus()

        def key(code, modifiers=pya.Qt.NoModifier):
            pya.QApplication.sendEvent(entry, pya.QKeyEvent(pya.QEvent.KeyPress, int(code), modifiers))

        def text():
            return edit.value(entry, "text")

        app.process_events()
        fixed = entry.height
        # The input bar stands out from the output: lighter in dark themes, darker in light ones.
        bar = edit.value(entry, "parent")
        palette = edit.value(pya.QApplication, "palette")
        base = palette.color(pya.QPalette.Base)
        expected = "#%02x%02x%02x" % tuple(round(edit.value(base, c) + (edit.value(palette.color(pya.QPalette.Text), c) - edit.value(base, c)) * 0.14) for c in ("red", "green", "blue"))
        self.assertIn("background: " + expected, bar.styleSheet)
        self.assertNotEqual(expected, edit.value(base, "name"))
        self.assertNotIn("solid", bar.styleSheet)  # No border around the bar.
        metrics = pya.QFontMetrics(edit.value(entry, "font"))
        self.assertLess(fixed, 2 * edit.value(metrics, "lineSpacing") + 8)  # One line high.
        lines = [c for c in edit.value(bar, "children") if edit.value(c, "objectName") == "PocketConsoleLines"][0]
        prompt = console.prompts["python"]
        self.assertFalse(edit.value(lines, "isVisible"))  # A single line: no line bar.
        # The prompt text starts on the same pixel row as the input line.
        line_top = edit.value(entry, "viewport").mapTo(bar, pya.QPoint(0, 0)).y
        prompt_top = edit.value(prompt, "y") + edit.value(edit.value(prompt, "contentsRect"), "top")
        self.assertEqual(line_top, prompt_top)
        self.assertTrue(int(edit.value(prompt, "alignment")) & int(pya.Qt.AlignTop))
        entry.setText("")
        entry.insertPlainText("total = 0")
        key(pya.Qt.Key_Return, pya.Qt.ShiftModifier)
        entry.insertPlainText("for i in range(4):")
        key(pya.Qt.Key_Return, pya.Qt.ShiftModifier)
        # Shift+Enter keeps writing; after ':' the next line is indented.
        self.assertEqual(text(), "total = 0\nfor i in range(4):\n    ")
        entry.insertPlainText("total += i")
        key(pya.Qt.Key_Return, pya.Qt.ShiftModifier)
        key(pya.Qt.Key_Backtab, pya.Qt.ShiftModifier)
        entry.insertPlainText("total")
        self.assertEqual(text(), "total = 0\nfor i in range(4):\n    total += i\ntotal")
        app.process_events()
        self.assertEqual(entry.height, fixed)  # Several lines, same height.
        self.assertTrue(edit.value(lines, "isVisible"))  # The line bar shows there is more.
        self.assertEqual(edit.value(lines, "maximum"), 3)
        # The handle follows the cursor line, and dragging it moves the cursor.
        self.assertEqual(edit.value(lines, "value"), 3)
        key(pya.Qt.Key_Up)
        self.assertEqual(edit.value(lines, "value"), 2)
        lines.setValue(0)
        self.assertTrue(entry.on_first_line())
        entry.moveCursor(pya.QTextCursor.End)
        self.assertEqual(edit.value(lines, "value"), 3)
        self.assertEqual(edit.value(lines, "x") < edit.value(prompt, "x"), True)
        # Enter runs the whole block and echoes the final expression.
        key(pya.Qt.Key_Return)
        self.assertEqual(console.namespace["total"], 6)
        self.assertEqual(text(), "")
        app.process_events()
        self.assertEqual(entry.height, fixed)
        self.assertFalse(edit.value(lines, "isVisible"))
        output = edit.value(console.outputs["python"], "toPlainText")
        self.assertIn("klayout>> total = 0\n      ... for i in range(4):", output)
        self.assertTrue(output.rstrip().endswith("6"), output[-200:])
        # Up on the first line recalls the block; inside it, Up moves the cursor.
        key(pya.Qt.Key_Up)
        block = "total = 0\nfor i in range(4):\n    total += i\ntotal"
        self.assertEqual(text(), block)
        key(pya.Qt.Key_Up)
        self.assertEqual(text(), block)
        self.assertFalse(entry.on_last_line())
        # Errors are reported without stopping the console.
        entry.setText("x = 1\nfor\n")
        console.execute_python()
        self.assertIn("SyntaxError", edit.value(console.outputs["python"], "toPlainText"))
        entry.setText("y = 2\nraise ValueError('boom')")
        console.execute_python()
        self.assertEqual(console.namespace["y"], 2)
        self.assertIn("ValueError: boom", edit.value(console.outputs["python"], "toPlainText"))
        # Lines pasted while a "..." block is pending continue it.
        entry.setText("if True:")
        console.execute_python()
        self.assertTrue(console.more)
        entry.setText("    pasted = 5\n    pasted += 1")
        console.execute_python()
        entry.setText("")
        console.execute_python()
        self.assertFalse(console.more)
        self.assertEqual(console.namespace["pasted"], 6)
        # ↑ keeps the command being written and ↓ brings it back.
        entry.setText("draft = 1")
        key(pya.Qt.Key_Up)
        self.assertNotEqual(text(), "draft = 1")
        key(pya.Qt.Key_Down)
        self.assertEqual(text(), "draft = 1")
        # With nothing older, ↑ leaves the input untouched.
        for _ in range(len(console.histories["python"]) + 2):
            key(pya.Qt.Key_Up)
        oldest = text()
        key(pya.Qt.Key_Up)
        self.assertEqual(text(), oldest)
        for _ in range(len(console.histories["python"]) + 2):
            key(pya.Qt.Key_Down)
        self.assertEqual(text(), "draft = 1")
        entry.setText("")
        if "ruby" in console.entries:
            console.entries["ruby"].setText("a = 2\nb = a * 3\nb")
            console.execute_ruby()
            ruby = edit.value(console.outputs["ruby"], "toPlainText")
            self.assertIn("klayout>> a = 2\n      ... b = a * 3", ruby)
            self.assertIn("=> 6", ruby)

    def test_console_shell_commands_in_python_and_ruby(self):
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        mw.show()
        app.process_events()

        def output(tab):
            return edit.value(console.outputs[tab], "toPlainText")

        def wait_for(tab, text):
            # The output line itself, not the echoed command that contains it;
            # a Path matches a line naming the same directory.
            def found():
                lines = [line.strip() for line in output(tab).split("\n")]
                if isinstance(text, Path):
                    return any(line and Path(line) == text for line in lines)
                return text in lines if not text.startswith("klayout>>") else text in output(tab)
            deadline = time.time() + 20
            while not found() and time.time() < deadline:
                app.process_events()
                time.sleep(0.02)
            while console.shell_busy and time.time() < deadline:
                app.process_events()
                time.sleep(0.02)
            self.assertTrue(found(), output(tab)[-300:])

        try:
            self.assertNotIn("shell", console.pages)
            # Bound commands (bindkeys, search bar) never fall back to the shell.
            console.run_command("echo pocket-not-shell")
            self.assertIsNone(console.proc)
            self.assertIn("SyntaxError", output("python"))
            start = Path(tempfile.mkdtemp(prefix="pocket-shell-"))
            (start / "inner").mkdir()
            console.cwd = str(start)
            # A shell command typed in py >> runs in the shell; output stays in Python.
            console.execute_python("echo pocket-shell-python")
            wait_for("python", "pocket-shell-python")
            self.assertIn("klayout>> echo pocket-shell-python", output("python"))
            # Errors on stderr come back too (git outside a repository).
            if shutil.which("git"):
                console.execute_python("git status")
                wait_for("python", "fatal: not a git repository (or any of the parent directories): .git")
            console.execute_python("Get-Item missing-pocket-path")
            deadline = time.time() + 20
            while "missing-pocket-path' because it does not exist" not in output("python") and time.time() < deadline:
                app.process_events()
                time.sleep(0.02)
            self.assertIn("because it does not exist", output("python"))
            # cd moves the shell, and Python follows it.
            console.execute_python("cd inner")
            wait_for("python", "klayout>> cd inner")
            self.assertEqual(Path(console.cwd), start / "inner")
            console.execute_python("import os; here = os.getcwd()")
            self.assertEqual(Path(console.namespace["here"]), start / "inner")
            title = edit.value(console.dock, "windowTitle")
            self.assertEqual(Path(title.split(" — ", 1)[1]), start / "inner", (os.name, console.shell_name, title))
            # Code and names defined in Python stay in Python.
            console.execute_python("ls = 5")
            console.execute_python("ls - 1")
            self.assertTrue(output("python").rstrip().endswith("4"), output("python")[-200:])
            # "!" forces the shell.
            console.execute_python("!Write-Output forced-shell")
            wait_for("python", "forced-shell")
            if "ruby" in console.entries:
                console.entries["ruby"].setText("echo pocket-shell-ruby")
                console.execute_ruby()
                wait_for("ruby", "pocket-shell-ruby")
                console.entries["ruby"].setText("pwd")
                console.execute_ruby()
                wait_for("ruby", start / "inner")
                self.assertNotIn("NameError", output("ruby"))
                self.assertNotIn("pocket-shell-ruby", output("python"))
                # "." forces the shell in Ruby; "!" stays Ruby negation.
                console.entries["ruby"].setText(".Write-Output dot-forced")
                console.execute_ruby()
                wait_for("ruby", "dot-forced")
                console.entries["ruby"].setText("!nil")
                console.execute_ruby()
                self.assertIn("=> true", output("ruby"))
                console.entries["ruby"].setText("puts 6 * 7")
                console.execute_ruby()
                self.assertIn("42", output("ruby"))
                self.assertEqual(Path(console.cwd), start / "inner")
        finally:
            console.stop_shell()
            console.timer.stop()
            console.dock.hide()

    def test_console_menu_dispatch_multiline_and_version(self):
        namespace = runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        self.assertEqual(namespace["VERSION"], ET.parse(ROOT / "grain.xml").findtext("version"))
        self.assertEqual(console.tabs.tabText(0), "Python")
        self.assertEqual(console.tabs.currentIndex, 0)
        def submit(line):
            console.entries["python"].setText(line)
            console.execute_python()
        console.entries["python"].setText("bo")
        console.entries["python"].setCursorPosition(2)
        console.complete_pdk()
        self.assertEqual(edit.value(console.entries["python"], "text"), "boxify ")
        submit("boxify")
        self.assertEqual(console.histories["python"][-1], "boxify")
        submit("merge = 7")
        self.assertEqual(console.namespace["merge"], 7)
        submit("seen = []")
        submit("for i in range(3):")
        self.assertTrue(console.more)
        submit("    seen.append(i)")
        submit("")
        self.assertFalse(console.more)
        self.assertEqual(console.namespace["seen"], [0, 1, 2])
        submit("help")
        output = edit.value(console.outputs["python"], "toPlainText")
        for command in console.EDIT_COMMANDS:
            self.assertIn(command, output)
        mw.show()
        app.process_events()
        console.entries["python"].setFocus()
        submit("stretch")
        app.process_events()
        self.assertFalse(console.partial_notice.hidden)
        focused = edit.value(pya.QApplication, "focusWidget")
        self.assertIsNotNone(focused)
        self.assertEqual(edit.value(focused, "objectName"), "canvas")
        console.partial_exit.click()
        self.assertEqual(self.view.mode_name(), "move")
        self.assertTrue(console.partial_notice.hidden)
        # Switching modes through the native toolbar is reflected by the timer.
        self.view.switch_mode("partial")
        console.poll()
        self.assertFalse(console.partial_notice.hidden)
        self.view.switch_mode("select")
        console.poll()
        self.assertTrue(console.partial_notice.hidden)
        # Hiding every console empties the dock.
        for action in console.console_actions.values():
            action.trigger()
        self.assertEqual(console.tabs.count, 0)
        self.assertTrue(console.dock.hidden)
        console.console_actions["python"].trigger()
        self.assertFalse(console.dock.hidden)
        self.assertEqual(console.tabs.tabText(0), "Python")
        self.assertEqual(console.namespace["seen"], [0, 1, 2])
        console.dock.close()
        app.process_events()
        self.assertTrue(all(not action.is_checked() for action in console.console_actions.values()))
        console.console_actions["python"].trigger()
        self.assertFalse(console.dock.hidden)
        ruby = pya.Interpreter.ruby_interpreter()
        if ruby is not None:
            ruby.eval_string((ROOT / "macros/pocket_themes.rb").read_text(encoding="utf-8"))
            self.assertTrue(mw.menu().is_valid("pocket_tools.themes"))
            self.assertTrue(mw.menu().is_valid("pocket_tools.consoles"))
            # Top-level, right after Macros, and no longer under View.
            top = mw.menu().items("")
            self.assertEqual(top.index("pocket_tools"), top.index("macros_menu") + 1)
            self.assertFalse(mw.menu().is_valid("view_menu.pocket_tools"))
        console.timer.stop()
        console.dock.hide()
        # The opposite startup order and console reload must preserve Themes.
        runpy.run_path(str(ROOT / "pymacros/pocket_console.py"))
        console = pya._pocket_console_v1
        if ruby is not None:
            self.assertTrue(mw.menu().is_valid("pocket_tools.themes"))
        # The shell lives inside Python and Ruby: no tab of its own.
        expected = ["Python"] + (["Ruby"] if ruby is not None else [])
        self.assertEqual([console.tabs.tabText(i) for i in range(console.tabs.count)], expected)
        self.assertEqual(console.tabs.currentIndex, 0)
        console.timer.stop()
        console.dock.hide()


class LiveOutput(io.StringIO):
    def write(self, text):
        result = super().write(text)
        Path(release_report + ".log").write_text(self.getvalue(), encoding="utf-8")
        return result


output = LiveOutput()
try:
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseChecks))
    report = dict(success=result.wasSuccessful(), tests=result.testsRun, output=output.getvalue())
except BaseException:
    report = dict(success=False, output=traceback.format_exc())
finally:
    Path(release_report).write_text(json.dumps(report), encoding="utf-8")
    app.exit(0)
