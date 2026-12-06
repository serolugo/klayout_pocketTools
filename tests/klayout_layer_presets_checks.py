"""Run only inside a separate KLayout GUI-capable process, using the offscreen platform."""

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
import pocket_layer_presets as presets
import pocket_layer_search as search

app = pya.Application.instance()
mw = app.main_window()


def settle(seconds=0.2):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.process_events()
        time.sleep(0.005)


def snapshot(view):
    """(depth, name, source, visible) for every node, groups included, in order."""
    rows = []
    iterator = view.begin_layers()
    while not iterator.at_end():
        depth, parent = 0, iterator.parent()
        while not parent.is_null():
            depth, parent = depth + 1, parent.parent()
        node = iterator.current()
        source = node.source if not node.has_children() else ""
        rows.append((depth, node.name, source, node.visible))
        iterator.next()
    return rows


class LayerPresetChecks(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="pocket-presets-")
        presets.DIRECTORY = self.directory
        mw.close_all()
        self.cv = mw.create_layout(1)
        self.view = mw.current_view()
        for number in (1, 2, 3, 4):
            self.cv.layout().layer(number, 0)
        self.view.add_missing_layers()
        for node, name in zip(self.view.each_layer(), ("poly", "met1", "met2", "via1")):
            node.name = name
        settle(0.05)

    def tearDown(self):
        manager = getattr(pya, "_pocket_layer_search", None)
        if manager is not None:
            manager.dispose()
            pya._pocket_layer_search = None
        mw.close_all()
        presets.DIRECTORY = None
        settle(0.03)

    def arrange(self):
        """Group met1 and met2, hide via1 and move poly to the end."""
        view = self.view
        nodes = {node.name: node.dup() for node in view.each_layer()}
        view.clear_layers()
        group = pya.LayerPropertiesNode()
        group.name = "metals"
        group.add_child(nodes["met1"])
        group.add_child(nodes["met2"])
        view.insert_layer(view.end_layers(), group)
        nodes["via1"].visible = False
        view.insert_layer(view.end_layers(), nodes["via1"])
        view.insert_layer(view.end_layers(), nodes["poly"])
        settle(0.05)

    def test_save_and_apply_keep_visibility_order_and_groups(self):
        self.arrange()
        wanted = snapshot(self.view)
        self.assertEqual([row[1] for row in wanted], ["metals", "met1", "met2", "via1", "poly"])
        self.assertEqual([row[0] for row in wanted], [0, 1, 1, 0, 0])
        presets.save(self.view, "routing")
        self.assertEqual(presets.names(self.view), ["routing"])
        self.assertTrue((Path(self.directory) / "default" / "routing.lyp").is_file())

        # Back to the flat default list, everything visible.
        self.view.clear_layers()
        self.view.add_missing_layers()
        self.assertNotEqual(snapshot(self.view), wanted)
        presets.apply(self.view, "routing")
        settle(0.05)
        self.assertEqual(snapshot(self.view), wanted)

    def test_layers_missing_from_the_preset_are_added_not_lost(self):
        self.arrange()
        presets.save(self.view, "routing")
        self.cv.layout().layer(5, 0)
        self.view.clear_layers()
        self.view.add_missing_layers()
        presets.apply(self.view, "routing")
        sources = [row[2] for row in snapshot(self.view)]
        self.assertTrue(any(source.startswith("5/0") for source in sources), sources)
        self.assertEqual([row[1] for row in snapshot(self.view)][:5], ["metals", "met1", "met2", "via1", "poly"])

    def test_names_per_technology_overwrite_delete_and_errors(self):
        presets.save(self.view, "a/b:c")  # Unsafe characters become "_".
        presets.save(self.view, "Zeta")
        presets.save(self.view, "alpha")
        self.assertEqual(presets.names(self.view), ["a_b_c", "alpha", "Zeta"])
        presets.save(self.view, "alpha")  # Saving again overwrites.
        self.assertEqual(presets.names(self.view), ["a_b_c", "alpha", "Zeta"])
        self.assertTrue(presets.delete(self.view, "alpha"))
        self.assertFalse(presets.delete(self.view, "alpha"))
        with self.assertRaises(ValueError):
            presets.apply(self.view, "alpha")
        with self.assertRaises(ValueError):
            presets.save(self.view, "   ")
        # Another technology sees its own presets only.
        tech = pya.Technology.create_technology("pocket_preset_tech")
        try:
            self.cv.technology = "pocket_preset_tech"
            self.assertEqual(presets.names(self.view), [])
            presets.save(self.view, "tech only")
            self.assertEqual(presets.names(self.view), ["tech only"])
            self.cv.technology = ""
            self.assertNotIn("tech only", presets.names(self.view))
        finally:
            pya.Technology.remove_technology("pocket_preset_tech")

    def test_apply_is_one_undo_step(self):
        self.arrange()
        presets.save(self.view, "routing")
        self.view.clear_layers()
        self.view.add_missing_layers()
        flat = snapshot(self.view)
        presets.apply(self.view, "routing")
        mw.cm_undo()
        settle(0.05)
        self.assertEqual(snapshot(self.view), flat)

    def test_presets_bar_under_the_layer_list(self):
        manager = search.install()
        controller = next(iter(manager.controllers.values()))
        button = controller.presets_bar
        self.assertEqual(str(presets.qt_value(button.button, "objectName")), "PocketLayerPresets")
        # Its own bar in the Layers panel, below the layer tree.
        panel_layout = presets.qt_value(controller.panel, "layout")
        bar_index = panel_layout.indexOf(button.bar)
        self.assertGreater(bar_index, 0)
        self.assertEqual(panel_layout.indexOf(controller.bar), 0)
        mw.show()
        settle(0.2)
        tree_bottom = controller.tree.mapTo(controller.panel, pya.QPoint(0, presets.qt_value(controller.tree, "height"))).y
        bar_top = presets.qt_value(button.bar, "y")
        self.assertGreaterEqual(bar_top, tree_bottom - 1, (bar_top, tree_bottom))
        self.assertEqual(str(presets.qt_value(button.button, "text")), "Layer presets  ▾")
        # Nothing selected: nothing to delete.
        self.assertFalse(presets.qt_value(button.delete_button, "enabled"))
        self.assertFalse(button.delete_selected(ask=False))

        def entries():
            button.fill()
            return [str(presets.qt_value(action, "text")) for action in presets.qt_value(button.menu, "actions")]

        self.assertIn("No presets for default", entries())
        self.arrange()
        wanted = snapshot(self.view)
        button.save("routing", ask=False)
        self.assertEqual(button.last, "routing")
        self.assertEqual(str(presets.qt_value(button.button, "text")), "Preset: routing  ▾")
        menu = entries()
        self.assertEqual(menu[0], "routing")
        self.assertIn("Save Current Layers As…", menu)
        self.assertNotIn("Delete", menu)
        # Delete and Open Folder are square buttons at the right of the bar.
        for square in (button.delete_button, button.folder_button):
            self.assertIs(presets.qt_value(square, "parent"), button.bar)
            self.assertEqual(presets.qt_value(square, "width"), presets.qt_value(square, "height"))
            self.assertGreater(presets.qt_value(square, "x"), presets.qt_value(button.button, "x"))
        self.assertLess(presets.qt_value(button.delete_button, "x"), presets.qt_value(button.folder_button, "x"))
        self.assertTrue(presets.qt_value(button.delete_button, "enabled"))
        self.assertIn("'routing'", str(presets.qt_value(button.delete_button, "toolTip")))
        self.assertIsNone(presets.qt_value(button.delete_button, "menu"))
        # Monochrome icons in the theme's text color.
        text = presets.qt_value(pya.QApplication, "palette").color(pya.QPalette.Text)
        for square in (button.delete_button, button.folder_button):
            image = presets.qt_value(square, "icon").pixmap(32, 32).toImage()
            colors, opaque = set(), 0
            for y in range(presets.qt_value(image, "height")):
                for x in range(presets.qt_value(image, "width")):
                    pixel = image.pixelColor(x, y)
                    if presets.qt_value(pixel, "alpha") > 200:
                        opaque += 1
                        colors.add(tuple(presets.qt_value(pixel, c) for c in ("red", "green", "blue")))
            self.assertGreater(opaque, 20)
            ink = [presets.qt_value(text, c) for c in ("red", "green", "blue")]
            for color in colors:
                for got, want in zip(color, ink):
                    self.assertLessEqual(abs(got - want), 6, colors)
        # No border; a shade of the panel that follows the theme.
        sheet = str(presets.qt_value(button.bar, "styleSheet"))
        self.assertIn("background:" + presets.contrast_color(0.14), sheet)
        self.assertNotIn("solid", sheet)
        # Choosing the preset in the menu applies it.
        self.view.clear_layers()
        self.view.add_missing_layers()
        button.last = None
        button.fill()
        presets.qt_value(button.menu, "actions")[0].trigger()
        settle(0.05)
        self.assertEqual(snapshot(self.view), wanted)
        self.assertEqual(button.last, "routing")
        button.fill()
        self.assertTrue(presets.qt_value(presets.qt_value(button.menu, "actions")[0], "checked"))
        # The trash button deletes the selected preset.
        self.assertTrue(button.delete_selected(ask=False))
        self.assertIsNone(button.last)
        self.assertFalse(presets.qt_value(button.delete_button, "enabled"))
        self.assertIn("No presets for default", entries())
        self.assertEqual(str(presets.qt_value(button.button, "text")), "Layer presets  ▾")
        # Disposing the layer search also removes the presets bar.
        manager.dispose()
        pya._pocket_layer_search = None
        settle(0.05)
        self.assertEqual(panel_layout.indexOf(button.bar), -1)


class LiveOutput(io.StringIO):
    pass


output = LiveOutput()
try:
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(LayerPresetChecks))
    report = dict(success=result.wasSuccessful(), tests=result.testsRun, output=output.getvalue())
except BaseException:
    report = dict(success=False, output=traceback.format_exc())
finally:
    Path(layer_presets_report).write_text(json.dumps(report), encoding="utf-8")
app.exit(0)
