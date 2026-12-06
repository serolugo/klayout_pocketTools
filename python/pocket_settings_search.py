"""Search box next to Help that finds KLayout commands and settings (0.30).

Commands: every menu action (File > Save As, Edit > Selection > Flatten...)
and the Pocket Console commands (boxify, xor...). Choosing one runs it.

KLayout builds its settings dialogs once at startup and keeps them hidden, so
their options can be indexed without showing them. Sources:

- Setup (File > Setup): every page of the items_tree / pages_stack.
- Reader Options and Writer Options (File menu): one tab per format.
- Technology Manager (Tools menu): the pages of every technology.
- Tool Options: the editor options dock of the current tool.
- Menu: on/off options of the menus (View > Show Grid, Select > Paths...).

Choosing a result opens the dialog on that page, or the dock on that tab, and
briefly highlights the option. A menu option is toggled instead.
"""

import html
import re

import pya


HIGHLIGHT_MS = 2500
# Labels that only qualify a neighbouring field.
NOISE = {"...", "or", "pixel", "pixels", "µm", "um", "%", "x", "y", "h", "v", "p", "micron"}
TECH_PAGES = ("General", "Reader Options", "Writer Options", "Ruby", "Python",
              "2.5d View", "DRC", "LVS", "Connectivity")
MENU_TITLES = {"file_menu": "File", "edit_menu": "Edit", "view_menu": "View",
               "bookmark_menu": "Bookmarks", "zoom_menu": "Display", "tools_menu": "Tools",
               "macros_menu": "Macros", "help_menu": "Help", "pocket_tools": "Pocket Tools"}
# Tool selection: listed as commands, not as on/off settings.
MODE_MENU = "edit_menu.mode_menu."
ROOT = "pocket_tools"
SEARCH_ITEM = ROOT + ".search"
SEARCH_SHORTCUT = "Ctrl+Shift+P"


def value(obj, name):
    attr = getattr(obj, name)
    return attr() if callable(attr) else attr


def clean(text):
    """Plain, single-line text without HTML or keyboard mnemonics."""
    text = re.sub(r"<[^>]+>", " ", str(text or ""))
    text = html.unescape(text).replace("&&", "\0").replace("&", "").replace("\0", "&")
    text = text.split("\t")[0]
    text = re.sub(r"\s+", " ", text).strip().rstrip(":").strip()
    return text


def descendants(widget):
    for child in value(widget, "children"):
        yield child
        yield from descendants(child)


def top_level(name, has_child=None):
    for widget in pya.QApplication.topLevelWidgets():
        if str(value(widget, "objectName")) != name:
            continue
        if has_child is None or child_named(widget, has_child) is not None:
            return widget
    return None


def setup_dialog():
    return top_level("setup_form")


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


def useful(text):
    return (len(text) >= 3 and text.lower() not in NOISE and text[0].isalnum()
            and not text.replace(".", "").isdigit())


def is_visible(widget):
    try:
        return widget is not None and bool(value(widget, "isVisible"))
    except RuntimeError:
        return False


def menu_actions(menu):
    """(path, menu titles, title, action) of every visible menu item."""
    def walk(path, titles):
        for item in menu.items(path):
            if item.startswith("@"):
                continue  # Context menus act on what was clicked.
            action = menu.action(item)
            title = clean(action.title) or MENU_TITLES.get(item, "")
            if menu.is_menu(item):
                yield from walk(item, titles + (title,))
            elif title and action.is_visible():
                yield item, titles, title, action
    return walk("", ())


class Entry:
    def __init__(self, source, trail, text, group="", widget=None, key=None, hint=""):
        self.source, self.trail, self.text = source, tuple(trail), text
        self.group, self.widget, self.key, self.hint = group, widget, key, hint

    @property
    def path(self):
        parts = (self.source.title,) + self.trail + (self.group,)
        return " › ".join(part for part in parts if part and part != self.text)

    @property
    def display(self):
        # Long help paragraphs are searchable but shown shortened.
        text = self.text if len(self.text) <= 70 else self.text[:67].rstrip() + "…"
        shown = f"{text}  —  {self.path}" if self.path else text
        return f"{shown}   [{self.hint}]" if self.hint else shown


def page_entries(source, trail, key, page):
    """The page itself plus its labelled options."""
    entries, seen = [Entry(source, trail, trail[-1], key=key)], {trail[-1].lower()}
    for widget in descendants(page):
        text = label_of(widget)
        if not useful(text) or text.lower() in seen:
            continue
        seen.add(text.lower())
        entries.append(Entry(source, trail, text, group_of(widget, page), widget, key))
    return entries


class Source:
    """A place with settings. Subclasses index it and show one entry."""
    title = ""
    action = None  # Menu path that opens the dialog.

    def __init__(self, main_window):
        self.mw = main_window

    def entries(self):
        return []

    def window(self):
        """The dialog or dock to wait for after show(); None: nothing to wait for."""
        return None

    def prepare(self, entry):
        """Select the page of the entry before showing; False if it is gone."""
        return True

    def show(self, entry):
        self.mw.menu().action(self.action).trigger()

    def after_show(self, entry):
        """Widget to highlight once the window is visible."""
        return entry.widget


class SetupSource(Source):
    title = "Setup"
    action = "file_menu.setup"

    def window(self):
        return setup_dialog()

    def entries(self):
        dialog = self.window()
        if dialog is None:
            return []
        tree, stack = child_named(dialog, "items_tree"), child_named(dialog, "pages_stack")
        if tree is None or stack is None:
            return []
        previous = value(tree, "currentItem")
        entries = []
        try:
            for i in range(value(tree, "topLevelItemCount")):
                top = tree.topLevelItem(i)
                section = clean(top.text(0))
                for j in range(top.childCount()):
                    item = top.child(j)
                    page = clean(item.text(0))
                    tree.setCurrentItem(item)
                    entries += page_entries(self, (section, page), (section, page),
                                            value(stack, "currentWidget"))
        finally:
            if previous is not None:
                tree.setCurrentItem(previous)
        return entries

    def prepare(self, entry):
        dialog = self.window()
        return dialog is not None and select_page(dialog, *entry.key)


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


class TabsSource(Source):
    """A dialog with one tab per file format (Reader/Writer Options)."""

    def __init__(self, main_window, title, action, dialog_name):
        super().__init__(main_window)
        self.title, self.action, self.dialog_name = title, action, dialog_name

    def window(self):
        # Save As has a second dialog with the same name but no options_tab.
        return top_level(self.dialog_name, "options_tab")

    def tabs(self):
        dialog = self.window()
        return None if dialog is None else child_named(dialog, "options_tab")

    def entries(self):
        tabs = self.tabs()
        if tabs is None:
            return []
        entries = []
        for i in range(value(tabs, "count")):
            name = clean(tabs.tabText(i))
            entries += page_entries(self, (name,), name, tabs.widget(i))
        return entries

    def prepare(self, entry):
        tabs = self.tabs()
        if tabs is None:
            return False
        for i in range(value(tabs, "count")):
            if clean(tabs.tabText(i)) == entry.key:
                tabs.setCurrentIndex(i)
                return True
        return False


class TechnologySource(Source):
    """Technology Manager. Its tree is only filled when it is shown."""
    title = "Technology Manager"
    action = "tools_menu.technologies"

    def window(self):
        return top_level("tech_setup_dialog")

    @staticmethod
    def tech_label(name):
        return name or "(Default)"

    def pages(self):
        """Page names from the tree if the dialog was shown already."""
        dialog = self.window()
        tree = None if dialog is None else child_named(dialog, "tech_tree")
        if tree is None or not value(tree, "topLevelItemCount"):
            return list(TECH_PAGES)
        top = tree.topLevelItem(0)
        return [clean(top.child(j).text(0)) for j in range(top.childCount())] or list(TECH_PAGES)

    def entries(self):
        if self.window() is None:
            return []
        pages = self.pages()
        entries = []
        for name in pya.Technology.technology_names():
            tech = self.tech_label(name)
            entries.append(Entry(self, (tech,), tech, key=(tech, None)))
            entries += [Entry(self, (tech, page), page, key=(tech, page)) for page in pages]
        return entries

    def after_show(self, entry):
        tree = child_named(self.window(), "tech_tree")
        tech, page = entry.key
        for i in range(value(tree, "topLevelItemCount")):
            top = tree.topLevelItem(i)
            text = clean(top.text(0))
            if text != tech and not text.startswith(tech + " "):
                continue
            target = top
            for j in range(top.childCount()):
                if page and clean(top.child(j).text(0)) == page:
                    target = top.child(j)
            tree.setCurrentItem(target)
            tree.scrollToItem(target)
            break
        return None


class ToolOptionsSource(Source):
    """The Tool Options dock; its tabs follow the current tool."""
    title = "Tool Options"
    action = "view_menu.show_tool_options"

    def window(self):
        return child_named(self.mw, "eo_dock_widget")

    def tabs(self):
        dock = self.window()
        if dock is None:
            return None
        return next((child for child in descendants(dock)
                     if type(child).__name__.startswith("QTabWidget") and value(child, "count")), None)

    def entries(self):
        tabs = self.tabs()
        if tabs is None:
            return []
        entries = []
        for i in range(value(tabs, "count")):
            name = clean(tabs.tabText(i))
            if name.lower() == "recent":
                continue  # A history list, not settings.
            entries += page_entries(self, (name,), name, tabs.widget(i))
        return entries

    def prepare(self, entry):
        return TabsSource.prepare(self, entry)

    def show(self, entry):
        action = self.mw.menu().action(self.action)
        if not is_visible(self.window()) and action.is_checkable() and not action.is_checked():
            action.trigger()
        dock = self.window()
        dock.show()
        dock.raise_()


class CommandSource(Source):
    """Menu actions (and tool modes). Choosing one runs it, like the menu."""
    title = "Command"

    def entries(self):
        entries = []
        for item, titles, title, action in menu_actions(self.mw.menu()):
            if item == SEARCH_ITEM or (action.is_checkable() and not item.startswith(MODE_MENU)):
                continue
            if not action.is_enabled():
                continue
            shortcut = str(action.effective_shortcut() if hasattr(action, "effective_shortcut")
                           else action.shortcut)
            entries.append(Entry(self, titles, title, key=item, hint=shortcut))
        return entries

    def show(self, entry):
        self.mw.menu().action(entry.key).trigger()


class ConsoleCommandSource(Source):
    """Pocket Console commands; they run as if typed in the Python tab."""
    title = "Pocket Console"

    def entries(self):
        import pocket_bindkeys
        import pocket_edit
        descriptions = dict(pocket_edit.HELP)
        descriptions.update(help="Show the console help",
                            restart="Restart KLayout and reopen the open layouts (asks y/n)")
        return [Entry(self, (descriptions.get(name, ""),), name, key=name)
                for name in pocket_bindkeys.CONSOLE_COMMANDS]

    def show(self, entry):
        import pocket_bindkeys
        try:
            last = pocket_bindkeys.run_command(entry.key, self.mw)
            last = last[-1] if last else ""
            self.mw.message(entry.key + (": " + last if last else ""), 5000)
        except (ValueError, RuntimeError) as exc:
            self.mw.message(f"Pocket Console: {entry.key}: {exc}", 6000)


class MenuSource(Source):
    """On/off options of the menus. Choosing one toggles it."""
    title = "Menu"

    def entries(self):
        return [Entry(self, titles + ("on" if action.is_checked() else "off",), title, key=item)
                for item, titles, title, action in menu_actions(self.mw.menu())
                if action.is_checkable() and not item.startswith(MODE_MENU)]

    def show(self, entry):
        action = self.mw.menu().action(entry.key)
        action.trigger()
        state = "on" if action.is_checked() else "off"
        self.mw.message(f"{' › '.join(entry.trail[:-1] + (entry.text,))}: {state}", 3000)


class SettingsSearch(pya.QObject):
    WIDTH = 260
    GAP = 14

    def __init__(self, main_window):
        self.menubar = value(main_window, "menuBar")
        super().__init__(self.menubar)
        self.mw = main_window
        self.sources = [
            ConsoleCommandSource(main_window),
            CommandSource(main_window),
            MenuSource(main_window),
            SetupSource(main_window),
            ToolOptionsSource(main_window),
            TabsSource(main_window, "Reader Options", "file_menu.reader_options",
                       "load_layout_options_dialog"),
            TabsSource(main_window, "Writer Options", "file_menu.writer_options",
                       "save_layout_options_dialog"),
            TechnologySource(main_window),
        ]
        self.entries = None
        self.by_display = {}
        self.highlighted = []
        self.disposed = False

        self.edit = pya.QLineEdit(self.menubar)
        self.edit.setObjectName("PocketSettingsSearch")
        self.edit.setPlaceholderText("Search commands and settings…")
        self.edit.setToolTip(f"Find any KLayout command (menus, Pocket Console) or setting (Setup, "
                             f"Tool Options, Reader/Writer Options, Technology Manager, menu options). "
                             f"Enter or click runs or opens it. Esc clears. {SEARCH_SHORTCUT}: focus.")
        self.edit.setClearButtonEnabled(True)
        self.edit.setFixedWidth(self.WIDTH)
        self.model = pya.QStringListModel(self.edit)
        self.completer = pya.QCompleter(self.edit)
        self.completer.setModel(self.model)
        # Results are filtered word by word and ranked here, not by QCompleter.
        self.completer.setCompletionMode(pya.QCompleter.UnfilteredPopupCompletion)
        self.completer.setMaxVisibleItems(15)
        # Results show "option — source › page"; wider than the box itself.
        value(self.completer, "popup").setMinimumWidth(560)
        self.completer.activated = self.activated
        self.edit.setCompleter(self.completer)
        self.edit.returnPressed = self.open_first
        self.edit.textEdited = self.show_results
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
        # Dialogs open modally: show them after the completer popup has closed.
        self.show_timer = pya.QTimer(self)
        self.show_timer.setSingleShot(True)
        self.show_timer.timeout = self.show_pending
        self.pending = None
        self.wait_deadline = 0
        self.install_shortcut()
        self.place()

    def install_shortcut(self):
        """Pocket Tools > Search Commands and Settings… ; its key can be changed
        in File > Setup > Key Bindings like any other menu item."""
        menu = self.mw.menu()
        if not menu.is_valid(ROOT):
            menu.insert_menu("help_group" if menu.is_valid("help_group") else "end", ROOT, "Pocket Tools")
        if menu.is_valid(SEARCH_ITEM):
            menu.delete_item(SEARCH_ITEM)
        self.search_action = pya.Action()
        self.search_action.title = "Search Commands and Settings…"
        self.search_action.default_shortcut = SEARCH_SHORTCUT
        self.search_action.on_triggered = self.focus_search
        menu.insert_item(ROOT + ".begin", "search", self.search_action)

    def focus_search(self):
        if self.disposed:
            return
        self.place()
        self.mw.activateWindow()
        self.edit.setFocus(pya.Qt.ShortcutFocusReason)
        self.edit.selectAll()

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
            # Tool Options and menu states change with the tool: index afresh,
            # but not when focus returns from the result list (that would reset
            # the model before the completer reports the chosen result).
            popup = value(self.completer, "popup")
            if not value(popup, "isVisible") and not str(value(self.edit, "text")).strip():
                self.refresh_index(force=True)
        elif kind == int(pya.QEvent.KeyPress) and int(value(event, "key")) == int(pya.Qt.Key_Escape):
            self.edit.clear()
            return True
        return False

    def refresh_index(self, force=False):
        if self.entries is not None and not force:
            return self.entries
        self.entries, failed = [], []
        for source in self.sources:
            try:
                self.entries += source.entries()
            except (RuntimeError, AttributeError) as exc:
                failed.append(f"{source.title} ({exc})")
        if failed:
            self.mw.message("Pocket Search: could not read " + ", ".join(failed), 5000)
        self.by_display = {}
        for entry in self.entries:
            self.by_display.setdefault(entry.display, entry)
        return self.entries

    def show_results(self, text):
        found = self.matches(text)[:200]
        self.model.setStringList([entry.display for entry in found])
        popup = value(self.completer, "popup")
        if found:
            self.completer.complete()
        else:
            popup.hide()

    def matches(self, query):
        query = clean(query).lower()
        self.refresh_index()
        if not query:
            return []
        words = query.split()
        found = [entry for entry in self.by_display.values()
                 if all(word in (entry.text + " " + entry.path).lower() for word in words)]

        def rank(entry):
            text = entry.text.lower()
            return 0 if text.startswith(query) else 1 if query in text else 2

        return sorted(found, key=rank)  # Stable: keeps the source order within a rank.

    def open_first(self):
        text = str(value(self.edit, "text"))
        if not text.strip():
            return False  # Already opened through the completer popup.
        entry = self.by_display.get(text)
        if entry is None:
            found = self.matches(text)
            if not found:
                self.mw.message("Pocket Search: nothing matches '" + text + "'.", 4000)
                return False
            entry = found[0]
        return self.open(entry)

    def activated(self, choice):
        # QCompleter.activated is overloaded (text or model index).
        text = choice if isinstance(choice, str) else value(choice, "data")
        entry = self.by_display.get(str(text))
        if entry is not None:
            self.open(entry)

    def open(self, entry, defer=True):
        """Select the entry's page and show it. Modal dialogs open from a timer
        so the caller (and the completer popup) can finish first."""
        if not entry.source.prepare(entry):
            # Pages can change (e.g. a plugin loaded later): rebuild once.
            self.refresh_index(force=True)
            entry = self.by_display.get(entry.display)
            if entry is None or not entry.source.prepare(entry):
                self.mw.message("Pocket Search: that page no longer exists.", 4000)
                return False
        self.reset_edit()
        self.reset_timer.start(0)
        self.pending = entry
        if defer:
            self.show_timer.start(0)
        else:
            self.show_pending()
        return True

    def show_pending(self):
        entry = self.pending
        if entry is None:
            return
        if entry.source.window() is None:
            self.pending = None
        else:
            self.wait_deadline = 40  # 40 x 50 ms
            self.wait_timer.start(50)
        # May not return until a modal dialog closes; the wait timer runs meanwhile.
        entry.source.show(entry)

    def reset_edit(self):
        self.edit.clear()
        self.edit.clearFocus()

    def highlight_when_shown(self):
        entry = self.pending
        # KLayout may show a tip before the dialog; wait for the user to close it.
        if not is_visible(top_level("TipDialog")):
            self.wait_deadline -= 1
        window = None if entry is None else entry.source.window()
        if window is None or self.wait_deadline <= 0:
            self.wait_timer.stop()
            self.pending = None
            return
        if not is_visible(window):
            return
        self.wait_timer.stop()
        self.pending = None
        widget = entry.source.after_show(entry)
        if widget is not None:
            self.highlight(widget)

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
        for timer in (self.place_timer, self.wait_timer, self.clear_timer, self.reset_timer,
                      self.show_timer):
            timer.stop()
        self.clear_highlight()
        self.menubar.removeEventFilter(self)
        self.edit.removeEventFilter(self)
        menu = self.mw.menu()
        if menu.is_valid(SEARCH_ITEM):
            menu.delete_item(SEARCH_ITEM)
        self.edit.setObjectName("PocketSettingsSearchDisposed")
        self.edit.hide()
        self.edit.deleteLater()
        self.deleteLater()


def install():
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    # Also dispose the box of the former Setup-only module after a reload.
    for name in ("_pocket_settings_search", "_pocket_setup_search"):
        previous = getattr(pya, name, None)
        if previous is not None:
            previous.dispose()
            setattr(pya, name, None)
    search = SettingsSearch(main_window)
    pya._pocket_settings_search = search
    return search
