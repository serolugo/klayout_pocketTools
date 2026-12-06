"""File > Make Read Only / Make Editable, as in commercial layout editors.

KLayout fixes editing or viewer mode for the whole application when it
starts (-e / -ne). Within editing mode, a layout view can be made read only
by turning its edits off (LayoutView.enable_edits): menus and tools that
change the layout are disabled, and Pocket's own edit commands refuse to run.
Make Editable turns them on again. When KLayout runs in viewer mode, Make
Editable restarts it in editing mode with the open layouts (through the
Pocket console's restart, which asks about unsaved changes first).
"""

import pya

ITEM = "pocket_edit_mode"
# The item goes after Reload; the first valid anchor is used.
ANCHORS = ("file_menu.pull_in", "file_menu.reader_options", "file_menu.save", "file_menu.end")


def qt_value(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


class EditMode:
    def __init__(self, main_window):
        self.mw = main_window
        self.read_only = []
        # Set by the Pocket console: restarts KLayout in editing mode.
        self.restart = None
        self.action = pya.Action()
        self.action.on_triggered = self.toggle
        menu = main_window.menu()
        path = "file_menu." + ITEM
        if menu.is_valid(path):
            menu.delete_item(path)
        anchor = next(name for name in ANCHORS if name.endswith(".end") or menu.is_valid(name))
        menu.insert_item(anchor, ITEM, self.action)
        main_window.on_current_view_changed += self.update
        main_window.on_view_created += self.update
        main_window.on_view_closed += self.view_closed
        self.update()

    def editable_app(self):
        return pya.Application.instance().is_editable()

    def is_read_only(self, view):
        if view is None:
            return False
        return not self.editable_app() or any(known is view for known in self.read_only)

    def update(self, *args):
        view = self.mw.current_view()
        self.action.enabled = view is not None or not self.editable_app()
        if self.is_read_only(view) or (view is None and not self.editable_app()):
            self.action.title = "Make Editable"
            self.action.tool_tip = ("Turn editing on for this layout view" if self.editable_app() else
                                    "KLayout runs in viewer mode: restart it in editing mode")
        else:
            self.action.title = "Make Read Only"
            self.action.tool_tip = "Turn editing off for this layout view"

    def view_closed(self, *args):
        views = [self.mw.view(i) for i in range(qt_value(self.mw, "views"))]
        self.read_only = [view for view in self.read_only if any(view is open_view for open_view in views)]
        self.update()

    def toggle(self):
        view = self.mw.current_view()
        if not self.editable_app():
            self.restart_editable()
        elif view is None:
            return
        elif self.is_read_only(view):
            self.make_editable(view)
        else:
            self.make_read_only(view)
        self.update()

    def make_read_only(self, view):
        if self.is_read_only(view):
            return
        # Leave any edit tool, so nothing is half drawn.
        view.cancel()
        view.switch_mode("select")
        view.enable_edits(False)
        self.read_only.append(view)
        self.notify("Read only: " + str(qt_value(view, "title")))

    def make_editable(self, view):
        if not self.editable_app():
            self.restart_editable()
            return
        view.enable_edits(True)
        self.read_only = [known for known in self.read_only if known is not view]
        self.notify("Editable: " + str(qt_value(view, "title")))

    def restart_editable(self):
        if self.restart is None:
            pya.MessageBox.info("Make Editable", "KLayout runs in viewer mode. Start it with -e "
                                "(or turn on editing mode in File > Setup > Application) to edit.",
                                pya.MessageBox.Ok)
            return
        answer = pya.MessageBox.question(
            "Make Editable",
            "KLayout runs in viewer mode, which is set when it starts.\n\n"
            "Restart it in editing mode? Open layouts are reopened; you are asked about unsaved changes.",
            pya.MessageBox.Yes | pya.MessageBox.No)
        if answer == pya.MessageBox.Yes:
            self.restart()

    def notify(self, text):
        self.mw.message(text, 4000)
        log = getattr(pya, "_pocket_log", None)
        if log is not None and not log.disposed:
            log.record("mode", text)

    def dispose(self):
        try:
            self.mw.on_current_view_changed -= self.update
            self.mw.on_view_created -= self.update
            self.mw.on_view_closed -= self.view_closed
        except Exception:
            pass
        for view in self.read_only:
            try:
                view.enable_edits(True)
            except Exception:
                pass
        self.read_only = []
        menu = self.mw.menu()
        if menu.is_valid("file_menu." + ITEM):
            menu.delete_item("file_menu." + ITEM)


def controller():
    existing = getattr(pya, "_pocket_edit_mode", None)
    if existing is not None:
        return existing
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    pya._pocket_edit_mode = EditMode(main_window)
    return pya._pocket_edit_mode


def is_read_only(view):
    """True when Pocket made this view read only (or KLayout is a viewer)."""
    existing = getattr(pya, "_pocket_edit_mode", None)
    return existing is not None and existing.is_read_only(view)
