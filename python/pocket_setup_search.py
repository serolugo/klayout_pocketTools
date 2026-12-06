"""Search box next to Help that finds options of KLayout's Setup dialog (0.30).

KLayout builds File > Setup once at startup and keeps it hidden. Its page tree
(items_tree) selects pages in pages_stack, so the index is read from the hidden
dialog without showing it. Choosing a result selects that page, opens Setup and
briefly highlights the option.
"""

import html
import re

import pya


SETUP_PATH = "file_menu.setup"
DIALOG_NAME = "setup_form"
HIGHLIGHT_MS = 2500
# Labels that only qualify a neighbouring field.
NOISE = {"...", "or", "pixel", "pixels", "µm", "um", "%", "x", "y", "h", "v", "p"}


def value(obj, name):
    attr = getattr(obj, name)
    return attr() if callable(attr) else attr


def clean(text):
    """Plain, single-line text without HTML or keyboard mnemonics."""
    text = re.sub(r"<[^>]+>", " ", str(text or ""))
    text = html.unescape(text).replace("&&", "\0").replace("&", "").replace("\0", "&")
    text = re.sub(r"\s+", " ", text).strip().rstrip(":").strip()
    return text


def descendants(widget):
    for child in value(widget, "children"):
        yield child
        yield from descendants(child)


def setup_dialog():
    return next((widget for widget in pya.QApplication.topLevelWidgets()
                 if str(value(widget, "objectName")) == DIALOG_NAME), None)


def child_named(parent, name):
    return next((child for child in descendants(parent)
                 if str(value(child, "objectName")) == name), None)


def label_of(widget):
    kind = type(widget).__name__
    if kind.startswith(("QLabel", "QCheckBox", "QRadioButton")):
        return clean(value(widget, "text"))
    if kind.startswith("QGroupBox"):
        return clean(value(widget, "title"))
    return ""


def group_of(widget, page):
    parent = value(widget, "parent")
    while parent is not None and parent != page:
        if type(parent).__name__.startswith("QGroupBox"):
            return clean(value(parent, "title"))
        parent = value(parent, "parent")
    return ""


class Entry:
    def __init__(self, section, page, text, group="", widget=None):
        self.section, self.page, self.text, self.group, self.widget = section, page, text, group, widget

    @property
    def path(self):
        return " › ".join(part for part in (self.section, self.page, self.group)
                          if part and part != self.text)

    @property
    def display(self):
        # Long help paragraphs are searchable but shown shortened.
        text = self.text if len(self.text) <= 70 else self.text[:67].rstrip() + "…"
        return f"{text}  —  {self.path}" if self.path else text


def build_index(dialog=None):
    """Entries for every Setup page and its labelled options."""
    dialog = dialog or setup_dialog()
    if dialog is None:
        raise RuntimeError("No se encontro el dialogo Setup de KLayout.")
    tree, stack = child_named(dialog, "items_tree"), child_named(dialog, "pages_stack")
    if tree is None or stack is None:
        raise RuntimeError("El dialogo Setup no tiene la estructura esperada.")
    previous = value(tree, "currentItem")
    entries, seen = [], set()
    try:
        for i in range(value(tree, "topLevelItemCount")):
            top = tree.topLevelItem(i)
            section = clean(top.text(0))
            for j in range(top.childCount()):
                item = top.child(j)
                page_name = clean(item.text(0))
                tree.setCurrentItem(item)
                page = value(stack, "currentWidget")
                entries.append(Entry(section, page_name, page_name))
                for widget in descendants(page):
                    text = label_of(widget)
                    if len(text) < 3 or text.lower() in NOISE or text.replace(".", "").isdigit():
                        continue
                    key = (section, page_name, text.lower())
                    if key in seen:
                        continue
                    seen.add(key)
                    entries.append(Entry(section, page_name, text, group_of(widget, page), widget))
    finally:
        if previous is not None:
            tree.setCurrentItem(previous)
    return entries


def select_page(dialog, section, page):
    tree = child_named(dialog, "items_tree")
    for i in range(value(tree, "topLevelItemCount")):
        top = tree.topLevelItem(i)
        if clean(top.text(0)) != section:
            continue
        for j in range(top.childCount()):
            if clean(top.child(j).text(0)) == page:
                tree.setCurrentItem(top.child(j))
                return True
    return False


class SetupSearch(pya.QObject):
    WIDTH = 230
    GAP = 14

    def __init__(self, main_window):
        self.menubar = value(main_window, "menuBar")
        super().__init__(self.menubar)
        self.mw = main_window
        self.entries = None
        self.by_display = {}
        self.highlighted = []
        self.disposed = False

        self.edit = pya.QLineEdit(self.menubar)
        self.edit.setObjectName("PocketSetupSearch")
        self.edit.setPlaceholderText("Buscar en Setup…")
        self.edit.setToolTip("Busca opciones de File > Setup por nombre o pagina. "
                             "Enter o clic abre Setup en esa opcion. Esc: limpiar.")
        self.edit.setClearButtonEnabled(True)
        self.edit.setFixedWidth(self.WIDTH)
        self.model = pya.QStringListModel(self.edit)
        self.completer = pya.QCompleter(self.edit)
        self.completer.setModel(self.model)
        self.completer.setCaseSensitivity(pya.Qt.CaseInsensitive)
        self.completer.setFilterMode(pya.Qt.MatchContains)
        self.completer.setMaxVisibleItems(15)
        # Results show "option — section › page"; wider than the box itself.
        value(self.completer, "popup").setMinimumWidth(520)
        self.completer.activated = self.activated
        self.edit.setCompleter(self.completer)
        self.edit.returnPressed = self.open_first
        self.edit.installEventFilter(self)
        self.menubar.installEventFilter(self)

        self.place_timer = pya.QTimer(self)
        self.place_timer.setSingleShot(True)
        self.place_timer.timeout = self.place
        self.wait_timer = pya.QTimer(self)
        self.wait_timer.timeout = self.highlight_when_shown
        self.clear_timer = pya.QTimer(self)
        self.clear_timer.setSingleShot(True)
        self.clear_timer.timeout = self.clear_highlight
        # QCompleter writes the chosen text after activated(); clear afterwards.
        self.reset_timer = pya.QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.timeout = self.reset_edit
        self.pending = None
        self.wait_deadline = 0
        self.place()

    # Placement: right after the Help menu, which KLayout keeps last.
    def help_action(self):
        actions = [action for action in value(self.menubar, "actions") if value(action, "isVisible")]
        named = [action for action in actions if clean(value(action, "text")).lower() == "help"]
        return named[-1] if named else (actions[-1] if actions else None)

    def place(self):
        if self.disposed:
            return
        action = self.help_action()
        if action is None:
            self.edit.hide()
            return
        geometry = self.menubar.actionGeometry(action)
        height = min(value(self.menubar, "height") - 4, max(22, value(value(self.edit, "sizeHint"), "height")))
        self.edit.setFixedHeight(max(18, height))
        x = value(geometry, "right") + self.GAP
        y = (value(self.menubar, "height") - value(self.edit, "height")) // 2
        available = value(self.menubar, "width") - x - 6
        if available < 80:
            self.edit.hide()
            return
        self.edit.setFixedWidth(min(self.WIDTH, available))
        self.edit.move(x, max(0, y))
        self.edit.show()
        self.edit.raise_()

    def schedule_place(self):
        if not self.disposed:
            self.place_timer.start(0)

    def eventFilter(self, watched, event):
        kind = int(value(event, "type"))
        if watched == self.menubar:
            if kind in (int(pya.QEvent.Resize), int(pya.QEvent.Show), int(pya.QEvent.LayoutRequest),
                        int(pya.QEvent.ActionAdded), int(pya.QEvent.ActionRemoved),
                        int(pya.QEvent.ActionChanged), int(pya.QEvent.FontChange)):
                self.schedule_place()
            return False
        if kind == int(pya.QEvent.FocusIn):
            self.refresh_index()
        elif kind == int(pya.QEvent.KeyPress) and int(value(event, "key")) == int(pya.Qt.Key_Escape):
            self.edit.clear()
            return True
        return False

    def refresh_index(self, force=False):
        if self.entries is not None and not force:
            return self.entries
        try:
            self.entries = build_index()
        except RuntimeError as exc:
            self.mw.message("Pocket Setup Search: " + str(exc), 5000)
            self.entries = []
        self.by_display = {}
        for entry in self.entries:
            self.by_display.setdefault(entry.display, entry)
        self.model.setStringList(list(self.by_display))
        return self.entries

    def matches(self, query):
        query = clean(query).lower()
        self.refresh_index()
        if not query:
            return []
        words = query.split()
        return [entry for entry in self.by_display.values()
                if all(word in (entry.text + " " + entry.path).lower() for word in words)]

    def open_first(self):
        text = str(value(self.edit, "text"))
        if not text.strip():
            return False  # Already opened through the completer popup.
        entry = self.by_display.get(text)
        if entry is None:
            found = self.matches(text)
            if not found:
                self.mw.message("Pocket Setup Search: sin coincidencias para '" + text + "'.", 4000)
                return False
            entry = found[0]
        return self.open(entry)

    def activated(self, choice):
        # QCompleter.activated is overloaded (text or model index).
        text = choice if isinstance(choice, str) else value(choice, "data")
        entry = self.by_display.get(str(text))
        if entry is not None:
            self.open(entry)

    def open(self, entry):
        dialog = setup_dialog()
        if dialog is None or not select_page(dialog, entry.section, entry.page):
            # Pages can change (e.g. a plugin loaded later): rebuild once.
            self.refresh_index(force=True)
            dialog = setup_dialog()
            if dialog is None or not select_page(dialog, entry.section, entry.page):
                self.mw.message("Pocket Setup Search: la pagina ya no existe.", 4000)
                return False
        self.reset_edit()
        self.reset_timer.start(0)
        self.pending = entry
        self.wait_deadline = 40  # 40 x 50 ms
        self.wait_timer.start(50)
        # KLayout opens Setup asynchronously, on the page selected above.
        self.mw.menu().action(SETUP_PATH).trigger()
        return True

    def reset_edit(self):
        self.edit.clear()
        self.edit.clearFocus()

    def highlight_when_shown(self):
        dialog = setup_dialog()
        self.wait_deadline -= 1
        if dialog is None or self.wait_deadline <= 0:
            self.wait_timer.stop()
            return
        if not value(dialog, "isVisible"):
            return
        self.wait_timer.stop()
        entry, self.pending = self.pending, None
        if entry is not None and entry.widget is not None:
            self.highlight(entry.widget)

    def highlight(self, widget):
        self.clear_highlight()
        try:
            area = value(widget, "parent")
            while area is not None and not type(area).__name__.startswith("QScrollArea"):
                area = value(area, "parent")
            if area is not None:
                area.ensureWidgetVisible(widget, 40, 40)
            self.highlighted.append((widget, str(value(widget, "styleSheet"))))
            widget.setStyleSheet("background-color: palette(highlight); color: palette(highlighted-text);"
                                 " border-radius: 3px;")
            if not type(widget).__name__.startswith(("QLabel", "QGroupBox")):
                widget.setFocus()
        except RuntimeError:
            return  # The widget was destroyed with its page.
        self.clear_timer.start(HIGHLIGHT_MS)

    def clear_highlight(self):
        for widget, style in self.highlighted:
            try:
                widget.setStyleSheet(style)
            except RuntimeError:
                pass
        self.highlighted = []

    def dispose(self):
        if self.disposed:
            return
        self.disposed = True
        for timer in (self.place_timer, self.wait_timer, self.clear_timer, self.reset_timer):
            timer.stop()
        self.clear_highlight()
        self.menubar.removeEventFilter(self)
        self.edit.removeEventFilter(self)
        self.edit.setObjectName("PocketSetupSearchDisposed")
        self.edit.hide()
        self.edit.deleteLater()
        self.deleteLater()


def install():
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    previous = getattr(pya, "_pocket_setup_search", None)
    if previous is not None:
        previous.dispose()
    search = SetupSearch(main_window)
    pya._pocket_setup_search = search
    return search
