"""Configurable bindkeys for Pocket Tools (KLayout 0.30.12).

Built-in tools (Move, Ruler, Stretch, Setup) and user commands are Pocket
actions under Pocket Tools > Tools (next to Macros), so their keys show in the menu and
in KLayout's own key binding list. A user command is the text typed in the
console's Python tab: a Pocket command such as boxify or a Python line such
as fit(). Applying a key frees it from other actions; the original binding is
restored when Pocket stops using that key.
"""

import json
from pathlib import Path

import pya

import pocket_config
import pocket_edit


ROOT = "pocket_tools"
LEGACY_ROOT = "view_menu.pocket_tools"
TOOLS_MENU = ROOT + ".tools"
DIALOG_ITEM = ROOT + ".bindkeys"
SETUP_PATH = "file_menu.setup"
FILENAME = "pocket-bindkeys.json"
CUSTOM_PREFIX = "custom_"

# (id, menu title, default key, description)
TOOLS = (
    ("move", "Move", "M", "Move whole shapes"),
    ("ruler", "Ruler", "K", "Measuring ruler"),
    ("stretch", "Stretch", "S", "Toggle Partial / Move; Partial changes the shape"),
    ("setup", "Setup", "E", "KLayout preferences (File > Setup)"),
)
DEFAULTS = {tool: key for tool, _, key, _ in TOOLS}
TITLES = {tool: title for tool, title, _, _ in TOOLS}
# Console words that are not Python syntax but are valid Python-tab commands.
CONSOLE_COMMANDS = tuple(name for name, _ in pocket_edit.HELP) + ("help", "restart")


def value(obj, name):
    attr = getattr(obj, name)
    return attr() if callable(attr) else attr


def normalize(text):
    """Return the portable form of the first chord, '' for no key."""
    text = str(text or "").strip()
    if not text:
        return ""
    sequence = pya.QKeySequence(text)
    portable = str(sequence.toString()).split(", ")[0].strip()
    if not portable:
        raise ValueError(f"Invalid shortcut: {text}")
    return portable


def normalize_quiet(text):
    try:
        return normalize(text).upper()
    except ValueError:
        return ""


def check_command(command):
    """Accept console commands and single-line Python; return the stripped text."""
    command = str(command or "").strip()
    if not command:
        raise ValueError("Enter the Python command for each custom row.")
    if "\n" in command:
        raise ValueError("A bindkey runs a single line.")
    if command in CONSOLE_COMMANDS or command == "pdk" or command.startswith("pdk "):
        return command
    try:
        compile(command, "<bindkey>", "exec")
    except SyntaxError as exc:
        raise ValueError(f"Invalid command '{command}': {exc.msg}") from None
    return command


def validate(keys, custom=()):
    """Normalize built-in keys and custom commands; reject duplicate keys."""
    unknown = set(keys) - set(DEFAULTS)
    if unknown:
        raise ValueError("Unknown tool: " + ", ".join(sorted(unknown)))
    keys = {tool: normalize(keys.get(tool, "")) for tool in DEFAULTS}
    custom = [{"command": check_command(item.get("command")), "key": normalize(item.get("key"))}
              for item in custom]
    owners = {}
    entries = [(TITLES[tool], key) for tool, key in keys.items()]
    entries += [(item["command"], item["key"]) for item in custom]
    for title, key in entries:
        if not key:
            continue
        other = owners.get(key.upper())
        if other:
            raise ValueError(f"The key {key} is assigned to both {other} and {title}.")
        owners[key.upper()] = title
    return keys, custom


def conflicts(keys, bindings, own_paths):
    """Other actions that currently use one of the requested keys."""
    wanted = {key.upper() for key in keys if key}
    return {path: shortcut for path, shortcut in bindings.items()
            if path not in own_paths and normalize_quiet(shortcut) in wanted}


def run_command(command, main_window):
    """Run like the Python tab; without the console only edit commands and Python work."""
    console = getattr(pya, "_pocket_console_v1", None)
    if console is not None and hasattr(console, "run_command"):
        output = console.run_command(command)
        return (output or "").strip().splitlines()[-1:] or [""]
    view = main_window.current_view()
    if command in pocket_edit.COMMANDS:
        return [pocket_edit.execute(command, view)]
    if command in CONSOLE_COMMANDS or command.startswith("pdk"):
        raise RuntimeError("This command needs Pocket Console.")
    exec(compile(command, "<bindkey>", "exec"), {"pya": pya, "mw": main_window, "view": view})
    return [""]


class BindkeyManager:
    def __init__(self, main_window):
        self.mw = main_window
        self.path = Path(pya.Application.instance().application_data_path()) / FILENAME
        self.actions = {}
        self.custom_actions = []
        self.dialog = None
        self.warning = None
        self.keys, self.custom, self.released = self.load()
        self.install_menu()
        try:
            self.apply(self.keys, self.custom, save=False)
        except ValueError as exc:
            self.warning = f"Invalid bindkeys settings ({exc}); using the defaults."
            self.apply(DEFAULTS, [], save=False)
        if self.warning:
            print("Pocket Bindkeys: " + self.warning)

    def own_paths(self):
        paths = {TOOLS_MENU + "." + tool for tool in DEFAULTS}
        paths.update(TOOLS_MENU + "." + CUSTOM_PREFIX + str(i) for i in range(len(self.custom_actions)))
        return paths

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            keys = {tool: str(data["keys"].get(tool, DEFAULTS[tool])) for tool in DEFAULTS}
            custom = [{"command": str(item["command"]), "key": str(item.get("key", ""))}
                      for item in data.get("custom", [])]
            released = {str(path): str(key) for path, key in dict(data.get("released", {})).items()}
            return keys, custom, released
        except FileNotFoundError:
            return dict(DEFAULTS), [], {}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.warning = f"Could not read {self.path.name} ({exc}); using the defaults."
            return dict(DEFAULTS), [], {}

    def save(self):
        data = {"version": 2, "keys": self.keys, "custom": self.custom, "released": self.released}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            self.mw.message(f"Pocket Bindkeys: could not save ({exc}).", 6000)

    def install_menu(self):
        menu = self.mw.menu()
        # Top-level menu next to Macros; earlier versions placed it under View.
        if menu.is_valid(LEGACY_ROOT):
            menu.delete_item(LEGACY_ROOT)
        if not menu.is_valid(ROOT):
            menu.insert_menu("help_group" if menu.is_valid("help_group") else "end",
                             "pocket_tools", "Pocket Tools")
        for path in (TOOLS_MENU, DIALOG_ITEM):
            if menu.is_valid(path):
                menu.delete_item(path)
        menu.insert_menu(ROOT + ".end", "tools", "Tools")
        for tool, title, _, description in TOOLS:
            action = pya.Action()
            action.title = title
            action.tool_tip = description
            action.on_triggered = lambda tool=tool: self.trigger(tool)
            menu.insert_item(TOOLS_MENU + ".end", tool, action)
            self.actions[tool] = action
        self.dialog_action = pya.Action()
        self.dialog_action.title = "Bindkeys…"
        self.dialog_action.on_triggered = self.show_dialog
        menu.insert_item(ROOT + ".end", "bindkeys", self.dialog_action)

    def rebuild_custom_menu(self, custom):
        menu = self.mw.menu()
        for i in range(len(self.custom_actions)):
            path = TOOLS_MENU + "." + CUSTOM_PREFIX + str(i)
            if menu.is_valid(path):
                menu.delete_item(path)
        separator = TOOLS_MENU + ".custom_separator"
        if menu.is_valid(separator):
            menu.delete_item(separator)
        self.custom_actions = []
        if custom:
            menu.insert_separator(TOOLS_MENU + ".end", "custom_separator")
        for i, item in enumerate(custom):
            action = pya.Action()
            action.title = item["command"]
            action.tool_tip = "Runs in the Python console: " + item["command"]
            action.on_triggered = lambda command=item["command"]: self.trigger_command(command)
            menu.insert_item(TOOLS_MENU + ".end", CUSTOM_PREFIX + str(i), action)
            self.custom_actions.append(action)

    def apply(self, keys, custom=None, save=True):
        keys, custom = validate(keys, self.custom if custom is None else custom)
        self.rebuild_custom_menu(custom)
        bindings = dict(self.mw.get_key_bindings())
        own = self.own_paths()
        requested = list(keys.values()) + [item["key"] for item in custom]
        wanted = {key.upper() for key in requested if key}
        changes = {}
        # Give back keys Pocket no longer uses, unless the user rebound them.
        for path, original in list(self.released.items()):
            if normalize_quiet(original) not in wanted:
                if path in bindings and not bindings[path]:
                    changes[path] = original
                del self.released[path]
        for path, shortcut in conflicts(requested, bindings, own).items():
            if path in changes:
                continue
            changes[path] = ""
            self.released.setdefault(path, shortcut)
        targets = [(TOOLS_MENU + "." + tool, self.actions[tool], key) for tool, key in keys.items()]
        targets += [(TOOLS_MENU + "." + CUSTOM_PREFIX + str(i), action, item["key"])
                    for i, (action, item) in enumerate(zip(self.custom_actions, custom))]
        for path, _, key in targets:
            changes[path] = key
        # KLayout's own bindings go back when it closes (see pocket_config).
        keeper = pocket_config.guard()
        if keeper is not None:
            keeper.keep_bindings(changes)
        self.mw.set_key_bindings(changes)
        for _, action, key in targets:
            # The binding update covers menu paths; set the action too in case
            # KLayout defers custom items.
            action.shortcut = key
        self.keys, self.custom = keys, custom
        if save:
            self.save()
        return keys, custom

    def reset(self):
        """Restore M/K/S/E; custom commands are kept."""
        return self.apply(DEFAULTS)

    def update_console_notice(self):
        console = getattr(pya, "_pocket_console_v1", None)
        if console is not None:
            try:
                console.update_partial_notice()
            except RuntimeError:
                pass  # The console dock was already destroyed.

    def trigger(self, tool):
        view = self.mw.current_view()
        try:
            if tool == "setup":
                self.mw.menu().action(SETUP_PATH).trigger()
                return
            if view is None:
                raise ValueError("Open a layout first.")
            if tool == "stretch":
                self.mw.message(pocket_edit.execute("stretch", view), 5000)
            else:
                view.switch_mode(tool)
                pocket_edit.focus_canvas(view)
        except (ValueError, RuntimeError) as exc:
            self.mw.message("Pocket Bindkeys: " + str(exc), 5000)
        finally:
            self.update_console_notice()

    def trigger_command(self, command):
        try:
            last = run_command(command, self.mw)[0]
            self.mw.message(command + (": " + last if last else ""), 5000)
        except Exception as exc:
            self.mw.message(f"Pocket Bindkeys: {command}: {exc}", 6000)
        finally:
            self.update_console_notice()

    def show_dialog(self):
        if self.dialog is None:
            self.dialog = BindkeyDialog(self, self.mw)
        self.dialog.load(self.keys, self.custom)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        return self.dialog

    def dispose(self):
        menu = self.mw.menu()
        for path in (TOOLS_MENU, DIALOG_ITEM):
            if menu.is_valid(path):
                menu.delete_item(path)
        if self.dialog is not None:
            self.dialog.hide()
            self.dialog._destroy()
            self.dialog = None
        self.actions.clear()
        self.custom_actions = []


class BindkeyDialog(pya.QDialog):
    def __init__(self, manager, parent):
        super().__init__(parent)
        self.manager = manager
        self.editors = {}
        self.custom_rows = []
        self.loading = False
        self.setObjectName("PocketBindkeysDialog")
        self.setWindowTitle("Pocket Tools · Bindkeys")
        self.setMinimumWidth(560)
        layout = pya.QVBoxLayout(self)
        intro = pya.QLabel(
            "Click a field and press the key. Shortcuts are saved and applied "
            "when KLayout starts. If another action uses the key, it is freed "
            "and restored when Pocket stops using it.", self)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = pya.QGridLayout()
        grid.setHorizontalSpacing(10)
        layout.addLayout(grid)
        for row, (tool, title, default, description) in enumerate(TOOLS):
            label = pya.QLabel(f"<b>{title}</b><br><small>{description}</small>", self)
            label.setTextFormat(pya.Qt.RichText)
            editor = self.key_editor("PocketBindkey_" + tool)
            hint = pya.QLabel("Default: " + default, self)
            grid.addWidget(label, row, 0)
            grid.addWidget(editor, row, 1)
            grid.addWidget(self.clear_button(editor), row, 2)
            grid.addWidget(hint, row, 3)
            grid.setColumnStretch(0, 1)
            self.editors[tool] = editor

        heading = pya.QLabel("<b>Custom commands</b><br><small>The command runs as if you typed "
                             "it in py &gt;&gt;: boxify, xor, fit(), "
                             "run('macro.py')…</small>", self)
        heading.setTextFormat(pya.Qt.RichText)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.custom_box = pya.QVBoxLayout()
        self.custom_box.setSpacing(4)
        layout.addLayout(self.custom_box)
        self.add_button = pya.QPushButton("+ Add command", self)
        self.add_button.clicked = lambda *args: self.add_row(focus=True)
        add_row = pya.QHBoxLayout()
        add_row.addWidget(self.add_button)
        add_row.addStretch(1)
        layout.addLayout(add_row)

        self.status = pya.QLabel(self)
        self.status.setObjectName("PocketBindkeysStatus")
        self.status.setWordWrap(True)
        self.status.setTextFormat(pya.Qt.PlainText)
        layout.addWidget(self.status)

        buttons = pya.QHBoxLayout()
        self.defaults_button = pya.QPushButton("Restore defaults", self)
        self.defaults_button.setToolTip("Back to M/K/S/E; custom commands are kept")
        self.defaults_button.clicked = lambda *args: self.load(DEFAULTS, self.current_custom())
        self.cancel_button = pya.QPushButton("Cancel", self)
        self.cancel_button.clicked = lambda *args: self.reject()
        self.save_button = pya.QPushButton("Save", self)
        self.save_button.setDefault(True)
        self.save_button.clicked = lambda *args: self.save()
        buttons.addWidget(self.defaults_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

    def key_editor(self, name):
        editor = pya.QKeySequenceEdit(self)
        editor.setObjectName(name)
        editor.setMinimumWidth(120)
        editor.keySequenceChanged = lambda *args, editor=editor: self.changed(editor)
        return editor

    def clear_button(self, editor):
        button = pya.QToolButton(self)
        button.setText("×")
        button.setToolTip("No shortcut")
        button.setAutoRaise(True)
        button.clicked = lambda *args, editor=editor: editor.clear()
        return button

    def add_row(self, command="", key="", focus=False):
        widget = pya.QWidget(self)
        row_layout = pya.QHBoxLayout(widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        entry = pya.QLineEdit(widget)
        entry.setPlaceholderText("Command, e.g. boxify or fit()")
        entry.setText(command)
        entry.textChanged = lambda *args: self.refresh()
        editor = self.key_editor("PocketBindkey_custom")
        editor.setKeySequence(pya.QKeySequence(key))
        remove = pya.QPushButton("Remove", widget)
        row = {"widget": widget, "command": entry, "key": editor}
        remove.clicked = lambda *args, row=row: self.remove_row(row)
        row["remove"] = remove
        row_layout.addWidget(entry, 1)
        row_layout.addWidget(editor)
        row_layout.addWidget(self.clear_button(editor))
        row_layout.addWidget(remove)
        self.custom_box.addWidget(widget)
        self.custom_rows.append(row)
        if focus:
            entry.setFocus()
        if not self.loading:
            self.refresh()
        return row

    def remove_row(self, row):
        self.custom_rows.remove(row)
        self.custom_box.removeWidget(row["widget"])
        row["widget"].hide()
        row["widget"].deleteLater()
        self.refresh()

    def load(self, keys, custom=()):
        self.loading = True
        try:
            for tool, editor in self.editors.items():
                editor.setKeySequence(pya.QKeySequence(keys.get(tool, "")))
            for row in list(self.custom_rows):
                self.custom_rows.remove(row)
                self.custom_box.removeWidget(row["widget"])
                row["widget"].hide()
                row["widget"].deleteLater()
            for item in custom:
                self.add_row(item["command"], item["key"])
        finally:
            self.loading = False
        self.refresh()

    @staticmethod
    def key_text(editor):
        return str(value(value(editor, "keySequence"), "toString"))

    def current(self):
        return {tool: self.key_text(editor) for tool, editor in self.editors.items()}

    def current_custom(self):
        return [{"command": str(value(row["command"], "text")), "key": self.key_text(row["key"])}
                for row in self.custom_rows]

    def changed(self, editor):
        if self.loading:
            return
        text = self.key_text(editor)
        first = text.split(", ")[0]
        if first != text:
            # A bindkey is a single key press, not a chord sequence.
            self.loading = True
            try:
                editor.setKeySequence(pya.QKeySequence(first))
            finally:
                self.loading = False
        self.refresh()

    def refresh(self):
        if self.loading:
            return None
        try:
            keys, custom = validate(self.current(), self.current_custom())
        except ValueError as exc:
            self.status.setText("⚠ " + str(exc))
            self.save_button.setEnabled(False)
            return None
        bindings = dict(self.manager.mw.get_key_bindings())
        # Keys Pocket already freed are reported against their original action.
        for path, original in self.manager.released.items():
            if not bindings.get(path):
                bindings[path] = original
        requested = list(keys.values()) + [item["key"] for item in custom]
        taken = conflicts(requested, bindings, self.manager.own_paths())
        if taken:
            lines = [f"{shortcut} will be freed from {path}" for path, shortcut in sorted(taken.items())]
            self.status.setText("On save:\n" + "\n".join(lines))
        else:
            self.status.setText("No conflicts with other actions.")
        self.save_button.setEnabled(True)
        return keys, custom

    def save(self):
        result = self.refresh()
        if result is None:
            return False
        try:
            self.manager.apply(*result)
        except ValueError as exc:
            self.status.setText("⚠ " + str(exc))
            return False
        self.manager.mw.message("Pocket Bindkeys saved.", 3000)
        self.accept()
        return True


def install():
    main_window = pya.Application.instance().main_window()
    if main_window is None:
        return None
    previous = getattr(pya, "_pocket_bindkeys", None)
    if previous is not None:
        previous.dispose()
    manager = BindkeyManager(main_window)
    pya._pocket_bindkeys = manager
    return manager
