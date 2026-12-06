"""Keep Pocket Tools' changes out of KLayout's settings file.

KLayout writes its settings (klayoutrc) when the main window closes. Settings
that Pocket changes only for the session, such as key bindings, are put back
right before that, so removing the package leaves KLayout as it was. Each
start applies them again. The theme's canvas color does the same in
macros/pocket_themes.rb.
"""

import pya


def qt_value(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


class ConfigGuard(pya.QObject):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.mw = main_window
        self.bindings = {}
        self.configs = {}
        self.hooks = []
        self.session = None
        self.timer = pya.QTimer(main_window)
        self.timer.singleShot = True
        self.timer.timeout = self.reapply
        main_window.installEventFilter(self)

    def keep_bindings(self, changes):
        """Remember what KLayout had for these menu paths before Pocket sets
        them. A path that already holds Pocket's value was left there by an
        older Pocket Tools, so KLayout's default is what goes back."""
        current = dict(self.mw.get_key_bindings())
        defaults = dict(self.mw.get_default_key_bindings())
        for path, value in changes.items():
            if path in self.bindings:
                continue
            before = current.get(path)
            if before is None or before == value:
                before = defaults.get(path, "")
            self.bindings[path] = before

    def keep_config(self, name, original):
        self.configs.setdefault(name, original)

    def add_hooks(self, before_close, after_cancel):
        """For state KLayout saves from its own widgets rather than from the
        configuration: before_close puts the widgets back, after_cancel
        restores the session if closing is cancelled."""
        self.hooks.append((before_close, after_cancel))

    def run_hooks(self, index):
        for hook in self.hooks:
            try:
                hook[index]()
            except Exception as exc:
                print("Pocket Tools: %s" % exc)

    def eventFilter(self, watched, event):
        if int(qt_value(event, "type")) == int(pya.QEvent.Close):
            self.before_close()
        return False

    def before_close(self):
        app = pya.Application.instance()
        current = dict(self.mw.get_key_bindings())
        self.session = ({path: current.get(path, "") for path in self.bindings},
                        {name: app.get_config(name) for name in self.configs})
        self.run_hooks(0)
        if self.bindings:
            self.mw.set_key_bindings(dict(self.bindings))
        for name, value in self.configs.items():
            app.set_config(name, value)
        # If closing is cancelled (unsaved layouts), the session goes on.
        self.timer.start(0)

    def reapply(self):
        if self.session is None or not qt_value(self.mw, "visible"):
            return
        bindings, configs = self.session
        self.session = None
        if bindings:
            self.mw.set_key_bindings(bindings)
        app = pya.Application.instance()
        for name, value in configs.items():
            if value is not None:
                app.set_config(name, value)
        self.run_hooks(1)


def guard():
    """The one guard of this KLayout session (kept across module reloads)."""
    existing = getattr(pya, "_pocket_config_guard", None)
    if existing is not None:
        return existing
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    pya._pocket_config_guard = ConfigGuard(main_window)
    return pya._pocket_config_guard
