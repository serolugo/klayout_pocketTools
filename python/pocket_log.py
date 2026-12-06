"""Activity log, like the command logs of commercial EDA tools.

Records what happens in the KLayout session: menu and toolbar actions (also
when run by their key), edits as they enter the Undo history, layouts and
cells shown, selections, technology changes, status bar messages and the
commands typed in the Pocket consoles. Entries stay in memory for the Log tab
of the Pocket console and are appended to one file per day under
pocket-logs in KLayout's data folder (kept for KEEP_DAYS days).
"""

from collections import deque
import datetime
from pathlib import Path
import time

import pya

FOLDER = "pocket-logs"
# Tests point this at a temporary folder; None means KLayout's data folder.
DIRECTORY = None
KEEP_DAYS = 14
LIMIT = 5000


def qt_value(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


def clean(text):
    """Menu text without its mnemonic (&) and shortcut (after a tab)."""
    text = str(text or "").split("\t")[0]
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").strip()


def folder():
    if DIRECTORY is not None:
        return Path(DIRECTORY)
    return Path(pya.Application.instance().application_data_path()) / FOLDER


def format_entry(entry, with_date=False):
    stamp, category, text = entry
    pattern = "%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S"
    return "%s  %-8s %s" % (time.strftime(pattern, time.localtime(stamp)), category, text)


class ActivityLog(pya.QObject):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.mw = main_window
        self.entries = deque(maxlen=LIMIT)
        self.listeners = []
        self.actions = {}
        self.views = []
        self.last = {}
        self.pending_undo = False
        manager = main_window.manager()
        # Edits made before the log started are not logged as new.
        self.undo_text = manager.transaction_for_undo() if manager is not None else ""
        self.file_day = None
        self.handle = None
        self.disposed = False
        self.prune()

        # KLayout shows its messages in a label of the status bar.
        self.message_label = None
        for child in qt_value(qt_value(main_window, "statusBar"), "children"):
            if str(qt_value(child, "objectName")) == "msg_label":
                self.message_label = child
        self.message_text = ""
        main_window.on_view_created += self.view_created
        main_window.on_view_closed += self.view_closed
        main_window.on_current_view_changed += self.current_view_changed

        self.selection_timer = pya.QTimer(main_window)
        self.selection_timer.singleShot = True
        self.selection_timer.timeout = self.log_selection
        self.timer = pya.QTimer(main_window)
        self.timer.timeout = self.poll
        self.timer.start(400)
        self.scan_count = 0
        self.record("session", "KLayout %s, log started" % pya.Application.instance().version())
        self.scan_actions()
        self.scan_views()

    # -- entries -----------------------------------------------------------

    def record(self, category, text, repeat=True):
        """Add an entry; with repeat False, the same text in a row is skipped."""
        text = " ".join(str(text).split())
        if not text or self.disposed:
            return None
        if not repeat and self.last.get(category) == text:
            return None
        self.last[category] = text
        entry = (time.time(), category, text)
        self.entries.append(entry)
        self.write_file(entry)
        for listener in list(self.listeners):
            try:
                listener(entry)
            except Exception:
                pass
        return entry

    def write_file(self, entry):
        day = time.strftime("%Y-%m-%d", time.localtime(entry[0]))
        try:
            if self.handle is None or day != self.file_day:
                if self.handle is not None:
                    self.handle.close()
                target = folder()
                target.mkdir(parents=True, exist_ok=True)
                self.handle = open(target / ("klayout-%s.log" % day), "a", encoding="utf-8")
                self.file_day = day
            self.handle.write(format_entry(entry, with_date=True) + "\n")
            self.handle.flush()
        except OSError:
            self.handle = None

    def path(self):
        return folder() / ("klayout-%s.log" % time.strftime("%Y-%m-%d"))

    def prune(self):
        """Delete daily files older than KEEP_DAYS."""
        limit = datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)
        try:
            for item in folder().glob("klayout-*.log"):
                try:
                    day = datetime.date.fromisoformat(item.stem[len("klayout-"):])
                except ValueError:
                    continue
                if day < limit:
                    item.unlink()
        except OSError:
            pass

    # -- sources -----------------------------------------------------------

    def scan_actions(self):
        """Hook every action of the menu bar (toolbars and keys use the same
        actions). Menus added later, by macros, are found by the next scan."""
        bar = qt_value(self.mw, "menuBar")
        self.hook_actions(qt_value(bar, "actions"), [])

    def hook_actions(self, actions, trail):
        for action in actions:
            title = clean(qt_value(action, "text"))
            submenu = qt_value(action, "menu")
            if submenu is not None:
                self.hook_actions(qt_value(submenu, "actions"), trail + [title])
                continue
            if not title or id(action) in self.actions:
                continue
            label = " › ".join(trail + [title])
            handler = lambda checked=False, action=action, label=label: self.action_triggered(action, label)
            action.triggered += handler
            self.actions[id(action)] = (action, handler)

    def action_triggered(self, action, label):
        if qt_value(action, "checkable"):
            label += " (on)" if qt_value(action, "checked") else " (off)"
        if label.endswith(("Undo", "Redo")):
            # The Undo history moves back or forward: not a new edit.
            self.pending_undo = True
        self.record("action", label)

    def status_message(self):
        if self.message_label is None:
            return
        text = str(qt_value(self.message_label, "text")).strip()
        if text != self.message_text:
            self.message_text = text
            self.record("message", text, repeat=False)

    def scan_views(self):
        for index in range(qt_value(self.mw, "views")):
            view = self.mw.view(index)
            if any(known is view for known in self.views):
                continue
            self.views.append(view)
            view.on_file_open += lambda view=view: self.file_opened(view)
            view.on_cellview_changed += lambda *args, view=view: self.cell_shown(view)
            view.on_active_cellview_changed += lambda view=view: self.cell_shown(view)
            view.on_selection_changed += lambda: self.selection_timer.start(350)
            view.on_apply_technology += lambda *args, view=view: self.technology(view)

    def view_created(self, *args):
        self.scan_views()

    def view_closed(self, *args):
        self.record("view", "Layout view closed")
        self.views = [self.mw.view(i) for i in range(qt_value(self.mw, "views"))]

    def current_view_changed(self, *args):
        self.scan_views()
        view = self.mw.current_view()
        if view is not None:
            self.record("view", "View: " + str(qt_value(view, "title")), repeat=False)

    @staticmethod
    def cell_text(view):
        cellview = view.active_cellview()
        if cellview is None or not cellview.is_valid():
            return None
        cell = cellview.cell
        name = cell.name if cell is not None else "(no cell)"
        filename = cellview.filename()
        source = Path(filename).name if filename else cellview.name
        return "%s in %s" % (name, source)

    def file_opened(self, view):
        cellview = view.active_cellview()
        if cellview is not None and cellview.is_valid() and cellview.filename():
            self.record("file", "Opened " + cellview.filename())

    def cell_shown(self, view):
        text = self.cell_text(view)
        if text:
            self.record("cell", text, repeat=False)

    def technology(self, view):
        cellview = view.active_cellview()
        if cellview is not None and cellview.is_valid():
            self.record("tech", "Technology " + (cellview.technology or "(default)"), repeat=False)

    def log_selection(self):
        view = self.mw.current_view()
        if view is None:
            return
        size = view.selection_size()
        self.record("select", "%d object%s selected" % (size, "" if size == 1 else "s")
                    if size else "Selection cleared", repeat=False)

    def poll(self):
        if self.disposed:
            return
        manager = self.mw.manager()
        text = manager.transaction_for_undo() if manager is not None else ""
        if text != self.undo_text:
            redo = manager.transaction_for_redo() if manager is not None else ""
            # A new edit clears the redo list; Undo and Redo are logged as actions.
            if text and not redo and not self.pending_undo:
                self.record("edit", text)
            self.undo_text = text
        self.pending_undo = False
        self.status_message()
        self.scan_count += 1
        if self.scan_count % 8 == 0:
            self.scan_actions()

    def dispose(self):
        self.disposed = True
        self.timer.stop()
        self.selection_timer.stop()
        for action, handler in self.actions.values():
            try:
                action.triggered -= handler
            except Exception:
                pass
        self.actions = {}
        if self.handle is not None:
            self.handle.close()
            self.handle = None


def collector():
    """The activity log of this session, created on first use."""
    existing = getattr(pya, "_pocket_log", None)
    if existing is not None and not existing.disposed:
        return existing
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    pya._pocket_log = ActivityLog(main_window)
    return pya._pocket_log


def record(category, text):
    """Log from other Pocket modules; quiet when the log is not running."""
    log = getattr(pya, "_pocket_log", None)
    if log is not None and not log.disposed:
        log.record(category, text)
