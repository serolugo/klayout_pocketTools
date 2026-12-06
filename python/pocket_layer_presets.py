"""Named layer presets: snapshots of the Layers panel (visibility, order,
groups, colors and styles) saved as KLayout .lyp files, one folder per
technology, and applied again with one click."""

import re
from pathlib import Path

import pya

FOLDER = "pocket-layer-presets"
# Tests point this at a temporary folder; None means KLayout's data folder.
DIRECTORY = None
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def qt_value(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


def root():
    if DIRECTORY is not None:
        return Path(DIRECTORY)
    return Path(pya.Application.instance().application_data_path()) / FOLDER


def technology(view):
    """The technology of the active layout; presets are kept per technology
    because layer names and numbers belong to it."""
    if view is None:
        return "default"
    cellview = view.active_cellview()
    name = cellview.technology if cellview is not None and cellview.is_valid() else ""
    return name or "default"


def folder(view):
    return root() / safe_name(technology(view))


def safe_name(name):
    name = INVALID.sub("_", str(name)).strip().strip(".")
    return name or "preset"


def path(view, name):
    return folder(view) / (safe_name(name) + ".lyp")


def names(view):
    """Preset names of the view's technology, sorted case-insensitively."""
    directory = folder(view)
    if not directory.is_dir():
        return []
    return sorted((item.stem for item in directory.glob("*.lyp")), key=str.lower)


def save(view, name):
    """Save the current layer list (all tabs) under name; returns the file."""
    if view is None:
        raise RuntimeError("No layout is open.")
    name = str(name).strip()
    if not name:
        raise ValueError("The preset needs a name.")
    target = path(view, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    view.save_layer_props(str(target))
    return target


def apply(view, name):
    """Load a preset: visibility, order, groups and styles come back. Layers of
    the layout that the preset does not list are added at the end, so nothing
    disappears from the panel."""
    if view is None:
        raise RuntimeError("No layout is open.")
    source = path(view, name)
    if not source.is_file():
        raise ValueError("No layer preset named '%s' for %s." % (name, technology(view)))
    view.load_layer_props(str(source), True)
    return source


def delete(view, name):
    target = path(view, name)
    if target.is_file():
        target.unlink()
        return True
    return False


def ask_name(parent, view, suggestion=""):
    """Modal dialog for the preset name; existing names are offered for
    overwriting. Returns the name, or None when cancelled."""
    dialog = pya.QDialog(parent)
    dialog.setWindowTitle("Save Layer Preset")
    layout = pya.QVBoxLayout(dialog)
    label = pya.QLabel("Preset name for the %s technology:" % technology(view), dialog)
    layout.addWidget(label)
    combo = pya.QComboBox(dialog)
    combo.setEditable(True)
    combo.setMinimumWidth(260)
    for item in names(view):
        combo.addItem(item)
    combo.setEditText(suggestion)
    layout.addWidget(combo)
    hint = pya.QLabel("Saves visibility, order, groups and colors of every layer tab.", dialog)
    hint.setStyleSheet("font-size: 11px;")
    layout.addWidget(hint)
    buttons = pya.QDialogButtonBox(dialog)
    buttons.addButton(pya.QDialogButtonBox.Save)
    buttons.addButton(pya.QDialogButtonBox.Cancel)
    buttons.accepted = dialog.accept
    buttons.rejected = dialog.reject
    layout.addWidget(buttons)
    if not dialog.exec_():
        return None
    name = str(qt_value(combo, "currentText")).strip()
    return name or None


def confirm(parent, title, text):
    answer = pya.QMessageBox.question(parent, title, text,
                                      pya.QMessageBox.Yes | pya.QMessageBox.No)
    return int(answer) == int(pya.QMessageBox.Yes)


def contrast_color(amount):
    """The base color moved toward the text color: lighter in dark themes,
    darker in light ones (the same mix as the console input bar)."""
    palette = qt_value(pya.QApplication, "palette")
    base = palette.color(pya.QPalette.Base)
    text = palette.color(pya.QPalette.Text)
    mix = [round(qt_value(base, c) + (qt_value(text, c) - qt_value(base, c)) * amount)
           for c in ("red", "green", "blue")]
    return "#%02x%02x%02x" % tuple(mix)


# Line icons drawn on a 32 px grid, as polylines, in the theme's text color.
ICONS = {
    "trash": [
        [(6, 8), (26, 8)],
        [(12, 8), (12, 4.5), (20, 4.5), (20, 8)],
        [(8.5, 8), (10, 27.5), (22, 27.5), (23.5, 8)],
        [(13.5, 13), (14, 23)],
        [(18.5, 13), (18, 23)],
    ],
    "folder": [
        [(4, 25.5), (4, 7.5), (12, 7.5), (15, 11), (28, 11), (28, 25.5), (4, 25.5)],
        [(4, 15), (28, 15)],
    ],
}


def line_icon(name, color):
    """A monochrome icon in color: follows the theme instead of the
    platform's colored standard icons."""
    pixmap = pya.QPixmap(32, 32)
    pixmap.fill(pya.QColor(0, 0, 0, 0))
    painter = pya.QPainter(pixmap)
    painter.setRenderHint(pya.QPainter.Antialiasing)
    pen = pya.QPen(color)
    pen.setWidthF(2.4)
    pen.setCapStyle(pya.Qt.RoundCap)
    pen.setJoinStyle(pya.Qt.RoundJoin)
    painter.setPen(pen)
    for line in ICONS[name]:
        for (x1, y1), (x2, y2) in zip(line, line[1:]):
            painter.drawLine(pya.QLineF(x1, y1, x2, y2))
    painter.end()
    return pya.QIcon(pixmap)


class BarStyle(pya.QObject):
    """Restyles the presets bar when the theme (palette) changes."""

    EVENTS = None

    def __init__(self, bar):
        super().__init__(bar.bar)
        self.owner = bar
        if BarStyle.EVENTS is None:
            BarStyle.EVENTS = {int(pya.QEvent.PaletteChange), int(pya.QEvent.ApplicationPaletteChange),
                               int(pya.QEvent.Show)}

    def eventFilter(self, watched, event):
        if int(qt_value(event, "type")) in BarStyle.EVENTS:
            self.owner.restyle()
        return False


class PresetBar:
    """Bar under the layer list, styled like the layer search above it: a
    full-width "Layer presets" button whose menu applies a saved preset or
    saves the current layer list, then two square buttons: delete the selected
    preset and open the presets folder."""

    def __init__(self, parent, view):
        self.view = view
        self.last = None
        self.bar = pya.QFrame(parent)
        self.bar.setObjectName("PocketLayerPresetsBar")
        layout = pya.QHBoxLayout(self.bar)
        layout.setContentsMargins(5, 3, 5, 4)
        layout.setSpacing(3)
        # A push button: unlike QToolButton it honours text-align, so the label
        # sits at the left like the search field's placeholder.
        self.button = pya.QPushButton(self.bar)
        self.button.setObjectName("PocketLayerPresets")
        self.button.setToolTip("Layer presets: save and restore visibility, order, groups and colors")
        self.button.setSizePolicy(pya.QSizePolicy.Expanding, pya.QSizePolicy.Fixed)
        self.button.setMinimumHeight(25)
        layout.addWidget(self.button, 1)
        self.delete_button = pya.QToolButton(self.bar)
        self.delete_button.setObjectName("PocketLayerPresetsDelete")
        self.delete_button.clicked = lambda checked=False: self.delete_selected()
        self.folder_button = pya.QToolButton(self.bar)
        self.folder_button.setObjectName("PocketLayerPresetsFolder")
        self.folder_button.setToolTip("Open the presets folder")
        self.folder_button.clicked = lambda checked=False: self.open_folder()
        for square in (self.delete_button, self.folder_button):
            square.setFixedSize(25, 25)
            square.setIconSize(pya.QSize(16, 16))
            layout.addWidget(square)
        self.color = None
        self.style_filter = BarStyle(self)
        self.bar.installEventFilter(self.style_filter)
        self.restyle()
        self.menu = pya.QMenu(self.button)
        self.menu.setObjectName("PocketLayerPresetsMenu")
        self.menu.aboutToShow = self.fill
        self.button.setMenu(self.menu)
        self.fill()
        self.show_label()

    def restyle(self):
        """No borders; the button and the square buttons are a lighter (dark
        themes) or darker (light themes) shade of the panel; the icons are
        drawn in the text color."""
        color = contrast_color(0.14)
        text = qt_value(pya.QApplication, "palette").color(pya.QPalette.Text)
        key = (color, str(text.name()))
        if key == self.color:
            return
        self.color = key
        self.delete_button.setIcon(line_icon("trash", text))
        self.folder_button.setIcon(line_icon("folder", text))
        hover = contrast_color(0.24)
        self.bar.setStyleSheet(
            "QFrame#PocketLayerPresetsBar { background:palette(base); border:0; }"
            "QPushButton#PocketLayerPresets, QToolButton#PocketLayerPresetsDelete,"
            " QToolButton#PocketLayerPresetsFolder { border:0; border-radius:2px; background:%s;"
            " color:palette(text); }"
            "QPushButton#PocketLayerPresets { text-align:left; padding:2px 6px; }"
            "QPushButton#PocketLayerPresets:hover, QToolButton#PocketLayerPresetsDelete:hover,"
            " QToolButton#PocketLayerPresetsFolder:hover { background:%s; }"
            "QPushButton#PocketLayerPresets::menu-indicator { image:none; width:0; }"
            % (color, hover))

    def show_label(self):
        label = "Preset: " + self.last if self.last else "Layer presets"
        self.button.setText(label + "  ▾")
        # Delete acts on the selected preset only.
        self.delete_button.setEnabled(bool(self.last))
        self.delete_button.setToolTip("Delete the layer preset '%s'" % self.last if self.last
                                      else "Delete the selected layer preset (choose one first)")

    def delete_selected(self, ask=True):
        if not self.last:
            return False
        return self.delete(self.last, ask)

    def dispose(self):
        panel_layout = qt_value(qt_value(self.bar, "parent"), "layout")
        if panel_layout is not None:
            panel_layout.removeWidget(self.bar)
        self.bar.setObjectName("PocketLayerPresetsBarDisposed")
        self.bar.hide()
        self.bar.deleteLater()

    def fill(self):
        """Rebuild the menu: the presets of the current technology first."""
        self.menu.clear()
        found = names(self.view)
        if found:
            for name in found:
                action = self.menu.addAction(name)
                action.setCheckable(True)
                action.setChecked(name == self.last)
                action.triggered = lambda checked=False, name=name: self.apply(name)
        else:
            empty = self.menu.addAction("No presets for " + technology(self.view))
            empty.setEnabled(False)
        self.menu.addSeparator()
        save_action = self.menu.addAction("Save Current Layers As…")
        save_action.triggered = lambda checked=False: self.save()

    def message(self, text):
        pya.Application.instance().main_window().message(text, 4000)

    def apply(self, name):
        try:
            apply(self.view, name)
        except (ValueError, RuntimeError) as exc:
            pya.QMessageBox.warning(self.button, "Layer Presets", str(exc))
            return
        self.last = name
        self.show_label()
        self.message("Layer preset '%s' applied." % name)

    def save(self, name=None, ask=True):
        """Save the current layers; asks for a name and before overwriting
        unless ask is False (tests and scripts)."""
        if name is None:
            name = ask_name(self.button, self.view, self.last or "")
            if name is None:
                return None
        exists = safe_name(name) in names(self.view)
        if exists and ask and not confirm(self.button, "Save Layer Preset",
                                          "Replace the layer preset '%s'?" % safe_name(name)):
            return None
        target = save(self.view, name)
        self.last = target.stem
        self.show_label()
        self.message("Layer preset '%s' saved." % target.stem)
        return target

    def delete(self, name, ask=True):
        if ask and not confirm(self.button, "Delete Layer Preset", "Delete the layer preset '%s'?" % name):
            return False
        removed = delete(self.view, name)
        if self.last == name:
            self.last = None
            self.show_label()
        if removed:
            self.message("Layer preset '%s' deleted." % name)
        return removed

    def open_folder(self):
        directory = folder(self.view)
        directory.mkdir(parents=True, exist_ok=True)
        pya.QDesktopServices.openUrl(pya.QUrl.fromLocalFile(str(directory)))
