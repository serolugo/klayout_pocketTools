# $autorun

import ast
import math
import base64
import code
import contextlib
import html
import io
import json
import keyword
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import tokenize
import traceback
import uuid

import pya

import pocket_pdk
import pocket_edit
import pocket_log
import pocket_edit_mode


RUBY = "ruby"
PYTHON = "python"
SHELL = "shell"
LOG = "log"
PROMPT_COLOR = "#E5A044"
# One prompt for both tabs; the tab says whether it is Python or Ruby.
PROMPT = "klayout>>"
VERSION = "1.2.2"
RESTART_SESSION = "pocket-restart-session.lys"
# A restored session leaves a maximized window drawn at its normal size, so
# restart also records the real window placement and reapplies it afterwards.
RESTART_WINDOW = "pocket-restart-window.json"

RUBY_BOOTSTRAP = r"""
require 'stringio'

unless defined?($pocket_console_ruby_context)
  $pocket_console_ruby_context = Object.new

  class << $pocket_console_ruby_context
    def mw
      RBA::MainWindow.instance
    end

    def view
      current = mw.current_view
      raise "No layout is open." unless current
      current
    end

    def fit
      view.zoom_fit
      nil
    end

    def run(path)
      filename = File.expand_path(path)
      eval(
        File.read(filename, encoding: "UTF-8"),
        $pocket_console_ruby_binding,
        filename,
        1
      )
    end
  end

  $pocket_console_ruby_binding =
    $pocket_console_ruby_context.instance_eval { binding }
end
"""


def qt_value(obj, name):
    """Admite propiedades y métodos de los bindings de KLayout."""
    value = getattr(obj, name)
    return value() if callable(value) else value


def utf16_length(text):
    # Qt y PowerShell expresan posiciones en unidades UTF-16.
    return len(text.encode("utf-16-le")) // 2


def orange_prompt(text):
    return (
        '<span style="color:'
        + PROMPT_COLOR
        + '; font-weight:bold;">'
        + html.escape(text)
        + "</span>"
    )


class ConsoleClickFocus(pya.QObject):
    """Un clic en el historial o prompt enfoca la entrada."""

    def __init__(self, entry, parent):
        super().__init__(parent)
        self.entry = entry

    def eventFilter(self, watched, event):
        if qt_value(event, "type") == pya.QEvent.MouseButtonRelease:
            if qt_value(event, "button") == pya.Qt.LeftButton:
                self.entry.setFocus()

                # Continuar escribiendo al final del comando.
                text = qt_value(self.entry, "text")
                self.entry.setCursorPosition(utf16_length(text))

        # Mantener el comportamiento normal del widget.
        return False


class ConsoleInput(pya.QPlainTextEdit):
    """Command input one line high; a block of several lines scrolls inside.

    Enter runs the whole text; Shift+Enter starts a new line. It keeps the
    QLineEdit calls the console uses (text, setText, cursorPosition...), with
    positions in UTF-16 units like QLineEdit.
    """

    LINES = 1
    INDENT = "    "

    def __init__(self, parent):
        super().__init__(parent)
        self.setFrameShape(pya.QFrame.NoFrame)
        self.setLineWrapMode(pya.QPlainTextEdit.NoWrap)
        self.setHorizontalScrollBarPolicy(pya.Qt.ScrollBarAlwaysOff)
        # The line bar at the left of the prompt shows the scrolling instead.
        self.setVerticalScrollBarPolicy(pya.Qt.ScrollBarAlwaysOff)
        self.setTabChangesFocus(False)
        # No document margin: the viewport margins place the single visible line.
        qt_value(self, "document").setDocumentMargin(0)
        self.textChanged = self.fit_height
        self.height_changed = None
        self.fit_height()

    # QLineEdit-compatible API.
    def text(self):
        return str(qt_value(self, "toPlainText"))

    def setText(self, text):
        self.setPlainText(str(text))
        self.setCursorPosition(utf16_length(str(text)))

    def cursorPosition(self):
        return int(qt_value(qt_value(self, "textCursor"), "position"))

    def setCursorPosition(self, position):
        cursor = qt_value(self, "textCursor")
        cursor.setPosition(max(0, min(int(position), utf16_length(self.text()))))
        self.setTextCursor(cursor)

    def multiline(self):
        return "\n" in self.text()

    def on_first_line(self):
        return "\n" not in self.text()[:self.python_cursor()]

    def on_last_line(self):
        return "\n" not in self.text()[self.python_cursor():]

    def python_cursor(self):
        """Cursor position as an index into the Python string."""
        text, units = self.text(), self.cursorPosition()
        return len(text.encode("utf-16-le")[:units * 2].decode("utf-16-le", "ignore"))

    def current_line(self):
        text, cursor = self.text(), self.python_cursor()
        return text[text.rfind("\n", 0, cursor) + 1:cursor]

    def new_line(self):
        """Shift+Enter: keep the indentation, one more level after ':' or '{'."""
        line = self.current_line()
        indent = line[:len(line) - len(line.lstrip())]
        if line.rstrip().endswith((":", "{", "(", "[", " do", "|")):
            indent += self.INDENT
        self.insertPlainText("\n" + indent)

    def fit_height(self):
        # Fixed: only the font can change it, never the amount of text.
        spacing = int(qt_value(qt_value(self, "fontMetrics"), "lineSpacing"))
        height = max(18, self.LINES * spacing + 3)
        # Center the line vertically, the same as the prompt label next to it.
        # The viewport is exactly one line (as laid out, with its leading): the
        # next one does not peek in and a single line needs no scrolling.
        first = qt_value(qt_value(self, "document"), "firstBlock")
        line = int(math.ceil(qt_value(self.blockBoundingRect(first), "height"))) or spacing
        # Qt counts a line as shown only with one spare pixel under it.
        line = max(spacing, line) + 1
        top = max(0, (height - line) // 2)
        self.line_top = top
        self.setViewportMargins(3, top, 0, max(0, height - top - line))
        if (height != qt_value(self, "height") or qt_value(self, "minimumHeight") != height
                or getattr(self, "placed_top", None) != top):
            self.placed_top = top
            self.setFixedHeight(height)
            if self.height_changed is not None:
                self.height_changed(height)


class LineBar(pya.QScrollBar):
    """Slim bar at the left of the prompt: it shows up when the input has more
    than one line and its handle follows the line the cursor is on. Dragging
    it moves the cursor to that line."""

    def __init__(self, entry, parent):
        super().__init__(pya.Qt.Vertical, parent)
        self.entry = entry
        self.setObjectName("PocketConsoleLines")
        self.setFixedWidth(6)
        self.setFocusPolicy(pya.Qt.NoFocus)
        self.setCursor(pya.QCursor(pya.Qt.ArrowCursor))
        self.setPageStep(1)
        policy = qt_value(self, "sizePolicy")
        policy.setRetainSizeWhenHidden(True)  # The prompt does not move.
        self.setSizePolicy(policy)
        self.following = False
        entry.cursorPositionChanged = self.follow_cursor
        entry.blockCountChanged = lambda count: self.follow_cursor()
        self.valueChanged = self.move_cursor
        self.follow_cursor()

    def follow_cursor(self):
        lines = int(qt_value(self.entry, "blockCount"))
        line = int(qt_value(qt_value(self.entry, "textCursor"), "blockNumber"))
        self.following = True
        try:
            self.setRange(0, max(0, lines - 1))
            self.setValue(line)
        finally:
            self.following = False
        self.setVisible(lines > 1)

    def move_cursor(self, value):
        if self.following:
            return
        cursor = qt_value(self.entry, "textCursor")
        if int(qt_value(cursor, "blockNumber")) == value:
            return
        block = qt_value(self.entry, "document").findBlockByNumber(value)
        cursor.setPosition(int(qt_value(block, "position")))
        self.entry.setTextCursor(cursor)


def contrast_color(amount=0.14):
    """The base color moved toward the text color: lighter in dark themes,
    darker in light ones."""
    palette = qt_value(pya.QApplication, "palette")
    base = palette.color(pya.QPalette.Base)
    text = palette.color(pya.QPalette.Text)
    mix = [round(qt_value(base, c) + (qt_value(text, c) - qt_value(base, c)) * amount)
           for c in ("red", "green", "blue")]
    return "#%02x%02x%02x" % tuple(mix)


class InputBarStyle(pya.QObject):
    """Keeps the input bar in a contrasting color that follows the theme."""

    EVENTS = None

    def __init__(self, bar, parent):
        super().__init__(parent)
        self.bar = bar
        self.color = None
        if InputBarStyle.EVENTS is None:
            InputBarStyle.EVENTS = {int(pya.QEvent.PaletteChange), int(pya.QEvent.ApplicationPaletteChange),
                                    int(pya.QEvent.Show), int(pya.QEvent.Polish)}
        self.apply()

    def apply(self):
        color = contrast_color()
        if color == self.color:
            return
        self.color = color
        self.bar.setStyleSheet(
            "QWidget#PocketConsoleInput { background: %s; border: 0; }"
            "QWidget#PocketConsoleInput QPlainTextEdit, QWidget#PocketConsoleInput QLabel"
            " { background: %s; border: 0; }"
            "QScrollBar#PocketConsoleLines { background: %s; border: 0; width: 6px; margin: 0; }"
            "QScrollBar#PocketConsoleLines::handle:vertical"
            " { background: %s; border-radius: 3px; min-height: 6px; }"
            "QScrollBar#PocketConsoleLines::add-line, QScrollBar#PocketConsoleLines::sub-line"
            " { height: 0; border: 0; background: none; }"
            "QScrollBar#PocketConsoleLines::add-page, QScrollBar#PocketConsoleLines::sub-page"
            " { background: none; }" % (color, color, contrast_color(0.08), PROMPT_COLOR))

    def eventFilter(self, watched, event):
        if int(qt_value(event, "type")) in InputBarStyle.EVENTS:
            self.apply()
        return False


class ConsoleInputKeys(pya.QObject):
    """Keys of ConsoleInput: Enter runs, history on the first/last line,
    Tab completes a single line and indents inside a block."""

    def __init__(self, entry, handlers, parent):
        super().__init__(parent)
        self.entry = entry
        self.handlers = handlers

    def call(self, name):
        handler = self.handlers.get(name)
        if handler is None:
            return False
        handler()
        return True

    def eventFilter(self, watched, event):
        kind = int(qt_value(event, "type"))
        if kind in (int(pya.QEvent.FontChange), int(pya.QEvent.StyleChange),
                    int(pya.QEvent.Polish), int(pya.QEvent.Show)):
            self.entry.fit_height()  # The stylesheet font arrives after creation.
            return False
        if kind != int(pya.QEvent.KeyPress):
            return False
        key = int(qt_value(event, "key"))
        modifiers = int(qt_value(event, "modifiers"))
        shift = bool(modifiers & int(pya.Qt.ShiftModifier))
        plain = not modifiers & (int(pya.Qt.ControlModifier) | int(pya.Qt.AltModifier))
        if not plain:
            return False
        if key in (int(pya.Qt.Key_Return), int(pya.Qt.Key_Enter)):
            if shift:
                self.entry.new_line()
            else:
                self.call("submit")
            return True
        if key == int(pya.Qt.Key_Up) and self.entry.on_first_line():
            return self.call("up")
        if key == int(pya.Qt.Key_Down) and self.entry.on_last_line():
            return self.call("down")
        if key == int(pya.Qt.Key_Tab) and not shift:
            if self.entry.multiline() or not self.call("tab"):
                self.entry.insertPlainText(ConsoleInput.INDENT)
            return True
        if key == int(pya.Qt.Key_Backtab) or (key == int(pya.Qt.Key_Tab) and shift):
            if self.entry.multiline() or not self.call("backtab"):
                self.dedent()
            return True
        return False

    def dedent(self):
        line = self.entry.current_line()
        remove = min(len(ConsoleInput.INDENT), len(line) - len(line.lstrip(" ")))
        cursor = qt_value(self.entry, "textCursor")
        for _ in range(remove):
            cursor.movePosition(pya.QTextCursor.StartOfLine)
            cursor.deleteChar()
        self.entry.setTextCursor(cursor)


def echo(prefix, command, continuation="... "):
    """A command as shown in the output: one prompt, continuation lines aligned."""
    lines = str(command).split("\n")
    pad = continuation.rjust(len(prefix)) if continuation else " " * len(prefix)
    return "\n".join([prefix + lines[0]] + [pad + line for line in lines[1:]])


class ConsoleEventWake(pya.QObject):
    """Process worker output on the GUI thread when it actually arrives."""

    def __init__(self, console, parent):
        super().__init__(parent)
        self.console = console

    def eventFilter(self, watched, event):
        if qt_value(event, "type") == pya.QEvent.User:
            self.console.poll()
            return True
        return False


# Built-in PowerShell aliases (Get-Alias). "%", "?", "r" and "h" are left out:
# a stray "r" or "h" must not rerun the shell history.
POWERSHELL_ALIASES = frozenset("""
ac asnp cat cd cfs chdir clc clhy cli clp clv cnsn compare copy cp cpi cpp curl
cvpa dbp del diff dir dnsn ebp echo epal epcsv epsn erase etsn exsn fc fhx fl
foreach ft fw gal gbp gc gci gcm gcs gdr ghy gi gjb gl gm gmo gp gps gpv group
gsn gsnp gsv gu gv gwmi history icm iex ihy ii ipal ipcsv ipmo ipsn irm ise iwmi
iwr kill lp ls man md measure mi mount move mp mv nal ndr ni nmo npssc nsn nv ogv
oh popd ps pushd pwd rbp rcjb rcsn rd rdr ren ri rjb rm rmdir rmo rni rnp rp rsn
rsnp rujb rv rvpa rwmi sajb sal saps sasv sbp sc select set shcm si sl sleep sls
sort sp spjb spps spsv start sujb sv swmi tee trcm type wget where wjb write
""".split())
BASH_BUILTINS = frozenset("""
alias bg cd command declare dirs echo export fg hash jobs popd printf pushd pwd
read set source type ulimit umask unalias unset wait
""".split())
# Console words that never go to the shell.
SHELL_EXCLUDED = frozenset(("exit", "quit", "logout", "clear", "cls", "help", "restart", "pdk"))
PYTHON_KEYWORDS = frozenset(keyword.kwlist)
RUBY_KEYWORDS = frozenset("""
alias and begin BEGIN break case class def defined? do else elsif end END ensure
false for if in module next nil not or redo rescue retry return self super then
true undef unless until when while yield __FILE__ __LINE__ __method__
""".split())
SHELL_PATH = re.compile(r"\.{1,2}[\\/]|[A-Za-z]:[\\/]")
SHELL_WORD = re.compile(r"(?:\.{1,2}[\\/]|[A-Za-z]:[\\/])?[\w\-\\/]*[\w](?:\.[\w\-]+)*|[A-Za-z_]")
# After the first word, these make the line code: call, index, attribute,
# assignment (also augmented) or a tuple.
LANGUAGE_FOLLOW = re.compile(r"[(\[.:]|\s*(?:=(?![=~])|(?:\*\*|//|>>|<<|[-+*/%&|^@])=|,)")


# Program lookups on the PATH, like Tcl's auto_execs: kept until PATH changes
# or the entry is older than SHELL_CACHE_SECONDS (a program installed meanwhile).
SHELL_CACHE = {}
SHELL_CACHE_SECONDS = 30


def on_path(word):
    key = (word.lower() if os.name == "nt" else word, os.environ.get("PATH", ""))
    hit = SHELL_CACHE.get(key)
    now = time.monotonic()
    if hit is not None and now - hit[1] < SHELL_CACHE_SECONDS:
        return hit[0]
    found = shutil.which(word) is not None
    SHELL_CACHE[key] = (found, now)
    return found


def is_shell_name(word, cwd):
    """Whether the shell knows this command: a PowerShell alias or cmdlet, a
    Bash builtin, a program on the PATH or a script path."""
    if SHELL_PATH.match(word):
        return (Path(cwd) / word).exists()
    if os.name == "nt":
        if word.lower() in POWERSHELL_ALIASES:
            return True
        if re.fullmatch(r"[A-Za-z]+-[A-Za-z][A-Za-z0-9]*", word):
            return True  # Verb-Noun cmdlet, e.g. Get-ChildItem.
    elif word in BASH_BUILTINS:
        return True
    if "\\" in word or "/" in word:
        return False
    return on_path(word)


def shell_route(text, keywords, defined, cwd, force="!"):
    """The shell command in a line typed in the Python or Ruby tab, or None when the
    line belongs to the language. Like Tcl's unknown: code and names defined in
    the console stay in the language; a known command of the shell goes there.
    A leading force character always sends the line to the shell: "!" in
    Python (as IPython and Yosys), "." in Ruby (as Pry; "!" is negation there)."""
    stripped = text.strip()
    if not stripped or "\n" in stripped:
        return None
    # ".\\script.ps1" and "../tool" are paths, not the "." prefix.
    if stripped.startswith(force) and not (force == "." and stripped[1:2] in (".", "/", "\\")):
        return stripped[1:].strip() or None
    match = SHELL_WORD.match(stripped)
    if not match:
        return None
    word = match.group(0)
    follow = stripped[len(word):]
    if follow and not follow[0].isspace():
        return None
    if LANGUAGE_FOLLOW.match(follow):
        return None
    if not SHELL_PATH.match(word):
        head = re.match(r"\w+", word).group(0)
        if head in keywords or word.lower() in SHELL_EXCLUDED:
            return None
        if re.fullmatch(r"[A-Za-z_]\w*", head) and defined(head):
            return None
    return stripped if is_shell_name(word, cwd) else None


def shell_program(marker):
    """Crear una sesión persistente de PowerShell o Bash."""
    if os.name == "nt":
        executable = (
            shutil.which("pwsh")
            or shutil.which("powershell.exe")
        )

        if not executable:
            raise RuntimeError("PowerShell was not found.")

        bootstrap = r"""
[Console]::InputEncoding = [Text.UTF8Encoding]::new()
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$OutputEncoding = [Console]::OutputEncoding
$ProgressPreference = 'SilentlyContinue'

while ($null -ne ($__pc_line = [Console]::ReadLine())) {
    try {
        $__pc_cmd = [Text.Encoding]::UTF8.GetString(
            [Convert]::FromBase64String($__pc_line)
        )

        # Dot-sourced so variables persist; 2>&1 brings native stderr and
        # PowerShell errors (git's "fatal: ...", missing paths) to the output.
        . ([scriptblock]::Create($__pc_cmd)) 2>&1 |
            ForEach-Object {
                if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { $_ }
            } |
            Out-String -Stream |
            ForEach-Object {
                [Console]::WriteLine($_)
            }
    }
    catch {
        [Console]::WriteLine($_.ToString())
    }
    finally {
        $__pc_path = (Get-Location).Path
        $__pc_encoded = [Convert]::ToBase64String(
            [Text.Encoding]::UTF8.GetBytes($__pc_path)
        )

        [Console]::WriteLine('')
        [Console]::WriteLine('__MARKER__' + $__pc_encoded)
        [Console]::Out.Flush()
    }
}
""".replace("__MARKER__", marker)

        encoded = base64.b64encode(
            bootstrap.encode("utf-16le")
        ).decode("ascii")

        return [
            executable,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            encoded,
        ]

    executable = shutil.which("bash")

    if not executable or not shutil.which("base64"):
        raise RuntimeError("Bash and base64 are required.")

    bootstrap = r"""
while IFS= read -r __pc_line; do
    __pc_cmd=$(printf '%s' "$__pc_line" | base64 --decode)
    eval "$__pc_cmd" </dev/null 2>&1
    printf '\n__MARKER__'
    printf '%s' "$PWD" | base64 | tr -d '\n'
    printf '\n'
done
""".replace("__MARKER__", marker)

    return [
        executable,
        "--noprofile",
        "--norc",
        "-c",
        bootstrap,
    ]


class PocketConsole:
    EDIT_COMMANDS = ("merge", "boxify", "stretch", "move", "union", "intersect",
                     "difference", "reverse-difference", "xor")

    def __init__(self):
        self.mw = pya.Application.instance().main_window()

        self.proc = None
        self.pdk_installing = False
        self.restart_pending = False
        self.shell_busy = False
        self.python_busy = False
        self.more = False
        self.ruby_busy = False
        self.ruby_interpreter = pya.Interpreter.ruby_interpreter()
        if self.ruby_interpreter is not None:
            self.ruby_interpreter.eval_string(RUBY_BOOTSTRAP)

        self.events = queue.Queue(maxsize=2048)
        self.marker = "__POCKET_" + uuid.uuid4().hex + "__"

        self.completion_marker = "__COMPLETE_" + uuid.uuid4().hex + "__"
        self.completion_pending = None
        self.completion_cache = None
        self.pdk_completion_cache = None

        self.histories = {}
        self.positions = {}
        # What was being typed before going up through the history.
        self.drafts = {}
        self.outputs = {}
        self.entries = {}
        self.prompts = {}
        self.click_focus_filters = []
        self.shortcuts = []
        self.pages = {}
        self.tab_titles = {}
        self.console_actions = {}

        self.cwd = self.initial_directory()
        self.shell_name = "PowerShell" if os.name == "nt" else "Bash"

        self.dock = pya.QDockWidget("Pocket Console " + VERSION, self.mw)
        self.dock.setObjectName("PocketConsoleDock")

        body = pya.QWidget(self.dock)
        body.setObjectName("PocketConsoleBody")

        outer = pya.QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.partial_notice = pya.QWidget(body)
        notice_layout = pya.QHBoxLayout(self.partial_notice)
        notice_layout.setContentsMargins(6, 3, 6, 3)
        notice_text = pya.QLabel("Partial is active: moving edges or vertices changes the shape.", self.partial_notice)
        notice_layout.addWidget(notice_text, 1)
        self.partial_exit = pya.QPushButton("Back to Move", self.partial_notice)
        self.partial_exit.clicked = self.leave_partial
        notice_layout.addWidget(self.partial_exit)
        outer.addWidget(self.partial_notice)
        self.partial_notice.hide()

        self.tabs = pya.QTabWidget(body)
        outer.addWidget(self.tabs, 1)

        self.create_tab(PYTHON, "Python", self.execute_python, PROMPT)
        if self.ruby_interpreter is not None:
            self.create_tab(RUBY, "Ruby", self.execute_ruby, PROMPT)

        self.dock.setWidget(body)

        # Colores obtenidos del tema de KLayout.
        self.dock.setStyleSheet("""
            QWidget#PocketConsoleBody,
            QWidget#PocketConsolePage,
            QWidget#PocketConsoleInput {
                background: palette(base);
                color: palette(text);
                border: 0;
                margin: 0;
                padding: 0;
            }

            QTabWidget::pane {
                border: 0;
                margin: 0;
                padding: 0;
                background: palette(base);
            }

            QTabBar::tab {
                background: palette(base);
                color: palette(text);
                border: 0;
                padding: 5px 12px;
            }

            QTabBar::tab:selected {
                border-bottom: 2px solid palette(highlight);
            }

            QTextEdit, QPlainTextEdit, QLineEdit, QLabel {
                background: palette(base);
                color: palette(text);
                font-family: Consolas, monospace;
                font-size: 12px;
                border: 0;
            }

            QLineEdit {
                padding: 0;
                margin: 0;
            }
        """)

        self.mw.addDockWidget(
            pya.Qt.BottomDockWidgetArea,
            self.dock,
        )

        self.namespace = {
            "__name__": "__console__",
            "pya": pya,
            "mw": self.mw,
            "view": self.view,
            "cv": self.cv,
            "run": self.run_script,
            "project": lambda: self.cwd,
            "fit": self.fit,
            "pdk": self.pdk,
            "restart": self.request_restart,
            "install_pdk": lambda name: self.pdk("install", name),
            "bind_fit": self.bind_fit,
            "clear": self.outputs[PYTHON].clear,
            "log": self.show_log_lines,
        }

        self.console = code.InteractiveConsole(self.namespace)

        self.timer = pya.QTimer(self.dock)
        self.timer.timeout = self.poll
        self.wake_filter = ConsoleEventWake(self, self.dock)
        self.dock.installEventFilter(self.wake_filter)

        self.write(PYTHON, "Python ready. help | merge | boxify | stretch | run('file.py') | restart")
        self.write(PYTHON, self.shell_name + " commands (git, dir, cd...) run here too; a leading ! forces one.")

        self.update_shell_prompt()
        status_tab = PYTHON
        if RUBY in self.entries:
            self.write(RUBY, "Ruby ready. fit | mw | view | run('file.rb') | " + self.shell_name
                       + " commands too; a leading . forces one")
        try:
            self.write(status_tab, self.bind_fit())
        except Exception as exc:
            self.write(status_tab, "Could not assign F: " + str(exc))
        self.dock.show()
        self.show_log = True
        self.install_console_menu()
        # The activity log is echoed in the console in front.
        activity = pocket_log.collector()
        if activity is not None:
            activity.listeners.append(self.log_entry)
        # File > Make Editable restarts a viewer-mode KLayout in editing mode.
        edit_mode = pocket_edit_mode.controller()
        if edit_mode is not None:
            edit_mode.restart = lambda: self.restart_klayout(editable=True)
        self.visibility_check = pya.QTimer(self.dock)
        self.visibility_check.setSingleShot(True)
        self.visibility_check.timeout = self.sync_console_visibility
        self.dock.visibilityChanged = self.console_visibility_changed
        # Runs after KLayout restores the restart session (-u) on startup.
        self.window_restore = pya.QTimer(self.dock)
        self.window_restore.setSingleShot(True)
        self.window_restore.timeout = self.restore_restart_window
        self.window_restore.start(0)
        self.entries[status_tab].setFocus()

    def console_visibility_changed(self, visible):
        # Restoring a window state (e.g. the session reopened by restart) hides
        # and shows the dock in one go; decide once that has settled.
        self.visibility_check.start(0)

    def sync_console_visibility(self):
        if qt_value(self.dock, "hidden"):
            # Closing the dock also clears its menu checks, so one click restores it.
            for action in self.console_actions.values():
                action.checked = False
            while qt_value(self.tabs, "count"):
                self.tabs.removeTab(0)
        elif not qt_value(self.tabs, "count"):
            # Shown again with no consoles (e.g. by a window state): show them all.
            for action in self.console_actions.values():
                action.checked = True
            self.toggle_console(PYTHON)

    def update_partial_notice(self):
        view = self.mw.current_view()
        active = view is not None and view.mode_name() == "partial"
        if active == qt_value(self.partial_notice, "hidden"):
            self.partial_notice.setVisible(active)

    def leave_partial(self):
        try:
            message = pocket_edit.execute("move", self.mw.current_view())
        except (ValueError, RuntimeError) as exc:
            message = "[WARNING] " + str(exc)
        self.write(PYTHON, message)
        self.update_partial_notice()

    def install_console_menu(self):
        menu = self.mw.menu()
        root = "pocket_tools"
        # Top-level menu next to Macros; earlier versions placed it under View.
        if menu.is_valid("view_menu.pocket_tools"):
            menu.delete_item("view_menu.pocket_tools")
        if not menu.is_valid(root):
            menu.insert_menu("help_group" if menu.is_valid("help_group") else "end",
                             "pocket_tools", "Pocket Tools")
        branch = root + ".consoles"
        if menu.is_valid(branch):
            menu.delete_item(branch)
        menu.insert_menu(root + ".end", "consoles", "Consoles")
        for key in (PYTHON, RUBY, SHELL):
            if key not in self.pages:
                continue
            action = pya.Action()
            action.title = self.tab_titles[key]
            action.checkable = True
            action.checked = True
            action.on_triggered = lambda key=key: self.toggle_console(key)
            menu.insert_item(branch + ".end", key, action)
            self.console_actions[key] = action
        menu.insert_separator(branch + ".end", "log_separator")
        # The log is always recorded; this only shows it in the console.
        self.log_action = pya.Action()
        self.log_action.title = "Show Log"
        self.log_action.checkable = True
        self.log_action.checked = self.show_log
        self.log_action.on_triggered = self.toggle_log
        menu.insert_item(branch + ".end", LOG, self.log_action)
        self.log_folder_action = pya.Action()
        self.log_folder_action.title = "Open Log Folder"
        self.log_folder_action.on_triggered = self.open_log_folder
        menu.insert_item(branch + ".end", "log_folder", self.log_folder_action)

    def toggle_console(self, key):
        current = qt_value(self.tabs, "currentWidget")
        while qt_value(self.tabs, "count"):
            self.tabs.removeTab(0)
        for name in (PYTHON, RUBY, SHELL):
            action = self.console_actions.get(name)
            if action is not None and action.is_checked():
                self.tabs.addTab(self.pages[name], self.tab_titles[name])
        if not qt_value(self.tabs, "count"):
            self.dock.hide()
            return
        self.dock.show()
        if current is not None and self.tabs.indexOf(current) >= 0:
            self.tabs.setCurrentWidget(current)
        elif self.console_actions[PYTHON].is_checked():
            self.tabs.setCurrentWidget(self.pages[PYTHON])
        qt_value(self.tabs, "currentWidget").show()

    def initial_directory(self):
        current = self.mw.current_view()

        if current is not None:
            cv = current.active_cellview()

            if cv.is_valid():
                filename = cv.filename()

                if filename:
                    parent = Path(filename).resolve().parent
                    if parent.is_dir():
                        return str(parent)

        return str(Path.home())

    def create_tab(self, index, title, execute, initial_prompt):
        page = pya.QWidget(self.tabs)
        page.setObjectName("PocketConsolePage")

        layout = pya.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Área superior: es la única que crece.
        output = pya.QTextEdit(page)
        output.setReadOnly(True)
        output.setFrameShape(pya.QFrame.NoFrame)
        output.setMinimumHeight(40)
        output.setContentsMargins(0, 0, 0, 0)
        output.document.setMaximumBlockCount(3000)
        output.document.setDocumentMargin(4)

        layout.addWidget(output, 1)

        if index == PYTHON:
            self.pdk_progress = pya.QWidget(page)
            progress_layout = pya.QHBoxLayout(self.pdk_progress)
            progress_layout.setContentsMargins(6, 0, 6, 0)
            self.pdk_progress_label = pya.QLabel(self.pdk_progress)
            self.pdk_progress_label.setTextFormat(pya.Qt.PlainText)
            self.pdk_progress_bar = pya.QProgressBar(self.pdk_progress)
            progress_layout.addWidget(self.pdk_progress_label, 1)
            progress_layout.addWidget(self.pdk_progress_bar)
            layout.addWidget(self.pdk_progress)
            self.pdk_progress.hide()

        # Barra inferior: altura fija, fuera del área desplazable.
        input_bar = pya.QWidget(page)
        input_bar.setObjectName("PocketConsoleInput")
        input_bar.setAttribute(pya.Qt.WA_StyledBackground, True)

        input_layout = pya.QHBoxLayout(input_bar)
        input_layout.setContentsMargins(6, 2, 6, 2)
        input_layout.setSpacing(6)

        prompt = pya.QLabel(input_bar)
        prompt.setTextFormat(pya.Qt.RichText)
        prompt.setWordWrap(False)
        prompt.setText(orange_prompt(initial_prompt))

        entry = ConsoleInput(input_bar)
        entry.setObjectName("PocketConsoleEntry")
        lines = LineBar(entry, input_bar)

        input_layout.addWidget(lines, 0)
        input_layout.addWidget(prompt, 0, pya.Qt.AlignTop)
        input_layout.addWidget(entry, 1)

        prompt.setAlignment(pya.Qt.AlignLeft | pya.Qt.AlignTop)

        def fit_bar(height, bar=input_bar, prompt=prompt, lines=lines, entry=entry):
            # The prompt text starts where the input line starts.
            prompt.setContentsMargins(0, entry.line_top, 0, 0)
            prompt.setFixedHeight(height)
            lines.setFixedHeight(height)
            bar.setFixedHeight(height + 4)

        entry.height_changed = fit_bar
        entry.fit_height()
        fit_bar(qt_value(entry, "height"))
        bar_style = InputBarStyle(input_bar, self.dock)
        self.click_focus_filters.append(bar_style)
        input_bar.installEventFilter(bar_style)

        # Stretch cero: esta barra no aumenta de altura.
        layout.addWidget(input_bar, 0)

        keys = {"submit": execute,
                "up": lambda n=index: self.history(n, -1),
                "down": lambda n=index: self.history(n, 1)}
        self.outputs[index] = output
        self.entries[index] = entry
        self.prompts[index] = prompt
        self.histories[index] = []
        self.positions[index] = 0

        click_filter = ConsoleClickFocus(entry, self.dock)
        self.click_focus_filters.append(click_filter)
        qt_value(output, "viewport").installEventFilter(click_filter)
        prompt.installEventFilter(click_filter)
        input_bar.installEventFilter(click_filter)

        self.add_shortcut(
            entry,
            "Ctrl+L",
            lambda n=index: self.outputs[n].clear(),
        )

        # Both consoles also run shell commands; Ctrl+Shift+C ends that session.
        self.add_shortcut(entry, "Ctrl+Shift+C", self.stop_shell)
        if index == PYTHON:
            keys["tab"] = self.complete_python
            entry.setToolTip("help: help | Tab: complete editing commands, restart, PDK and shell"
                             " commands | Shift+Enter: new line | Ctrl+Shift+C: end the shell session")

        elif index == RUBY:
            keys["tab"] = lambda: self.complete_shell(RUBY)
            entry.setToolTip("run('file.rb') | fit | ↑/↓: history | Ctrl+L: clear | Shift+Enter: new line"
                             " | Tab: complete shell commands | Ctrl+Shift+C: end the shell session")

        key_filter = ConsoleInputKeys(entry, keys, self.dock)
        self.click_focus_filters.append(key_filter)
        entry.installEventFilter(key_filter)

        self.tabs.addTab(page, title)
        self.pages[index] = page
        self.tab_titles[index] = title

    def toggle_log(self):
        self.show_log = self.log_action.is_checked()
        if self.show_log:
            self.write_log(self.current_console(), "Log shown here; log('text') lists earlier lines.")

    def current_console(self):
        """The console tab in front (Python when the dock is closed)."""
        current = qt_value(self.tabs, "currentWidget")
        for key, page in self.pages.items():
            if page is current and key in self.outputs:
                return key
        return PYTHON

    def write_log(self, index, line):
        """A log line, dimmed so it stands apart from commands and results."""
        output = self.outputs[index]
        bar = qt_value(output, "verticalScrollBar")
        # Follow new lines only when already at the end (not while reading).
        at_end = qt_value(bar, "value") >= qt_value(bar, "maximum") - 4
        output.append('<pre style="margin:0; white-space:pre-wrap; color:%s;">%s</pre>'
                      % (contrast_color(0.55), html.escape(line)))
        if at_end:
            bar.setValue(qt_value(bar, "maximum"))

    def log_entry(self, entry):
        # Commands typed in the consoles are already there.
        if not self.show_log or entry[1] in self.outputs:
            return
        self.write_log(self.current_console(), pocket_log.format_entry(entry))

    def show_log_lines(self, text="", count=40):
        """log('box'): the last lines of the activity log with every word."""
        activity = getattr(pya, "_pocket_log", None)
        words = str(text).lower().split()
        lines = [pocket_log.format_entry(entry) for entry in (activity.entries if activity is not None else ())]
        shown = [line for line in lines if all(word in line.lower() for word in words)][-int(count):]
        print("\n".join(shown) if shown else "No log lines match.")
        print("Full log: " + str(pocket_log.folder()))

    def open_log_folder(self):
        target = pocket_log.folder()
        target.mkdir(parents=True, exist_ok=True)
        pya.QDesktopServices.openUrl(pya.QUrl.fromLocalFile(str(target)))

    def add_shortcut(self, widget, sequence, callback):
        shortcut = pya.QShortcut(
            pya.QKeySequence(sequence),
            widget,
        )
        shortcut.setContext(pya.Qt.WidgetShortcut)
        shortcut.activated = callback
        self.shortcuts.append(shortcut)

    def write(self, index, text):
        """Añadir al historial y desplazar hasta el final."""
        if index not in self.outputs:
            # Shell output belongs to the console that sent the command.
            index = getattr(self, "shell_owner", PYTHON)
            if index not in self.outputs:
                index = PYTHON
        output = self.outputs[index]

        output.append(
            '<pre style="margin:0; white-space:pre-wrap;">'
            + html.escape(str(text))
            + "</pre>"
        )

        output.moveCursor(pya.QTextCursor.End)
        output.ensureCursorVisible()

    def remember(self, index, command):
        history = self.histories[index]
        log = getattr(pya, "_pocket_log", None)
        if log is not None and command.strip():
            log.record(index, command)

        if command.strip():
            if not history or history[-1] != command:
                history.append(command)

        self.positions[index] = len(history)
        self.drafts_of()[index] = ""

    def drafts_of(self):
        if not hasattr(self, "drafts"):
            self.drafts = {}
        return self.drafts

    def history(self, index, delta):
        history = self.histories[index]
        entry = self.entries[index]
        current = self.positions[index]

        position = max(0, min(len(history), current + delta))
        if position == current:
            return  # Nothing older or newer: keep the input as it is.

        if current == len(history):
            # Leaving the command being written: keep it to come back to.
            self.drafts_of()[index] = entry.text()

        self.positions[index] = position
        entry.setText(
            history[position]
            if position < len(history)
            else self.drafts_of().get(index, "")
        )

    def view(self):
        current = self.mw.current_view()

        if current is None:
            raise RuntimeError("No layout is open.")

        return current

    def cv(self):
        current = self.view().active_cellview()

        if not current.is_valid():
            raise RuntimeError("No cell is active.")

        return current

    def run_script(self, filename):
        path = Path(filename).expanduser()

        if not path.is_absolute():
            path = Path(self.cwd) / path

        path = path.resolve(strict=True)

        with tokenize.open(str(path)) as source:
            compiled = compile(
                source.read(),
                str(path),
                "exec",
            )

        missing = object()
        previous_file = self.namespace.get("__file__", missing)
        previous_path = list(sys.path)

        self.namespace["__file__"] = str(path)
        sys.path.insert(0, str(path.parent))

        try:
            exec(compiled, self.namespace)
        finally:
            sys.path[:] = previous_path

            if previous_file is missing:
                self.namespace.pop("__file__", None)
            else:
                self.namespace["__file__"] = previous_file

    def pdk(self, action=None, name=None, *, source=None):
        if action is None:
            print(pocket_pdk.ascii_table(("Command", "Description"), [
                ("pdk help", "Show this help"),
                ("pdk list", "Show catalog and status"),
                ("pdk status <id>", "Show details and location"),
                ("pdk install <id> [--source <path>]", "Download or import a PDK"),
                ("pdk remove <id>", "Remove the Pocket Tools copy"),
                ("restart / pdk restart", "Restart KLayout (y/n confirmation)"),
            ]))
            print('Also: pdk("list"), pdk("status", "sky130"), restart().')
            return
        if action == "restart":
            if name is not None or source is not None:
                raise ValueError("Syntax: pdk('restart')")
            self.request_restart()
            return
        if action not in ("list", "status", "install", "remove"):
            raise ValueError("Unknown action. Use pdk() to list the commands.")

        app = pya.Application.instance()
        data_dir = Path(app.application_data_path()).resolve()
        search_paths = tuple(Path(path).resolve() for path in app.klayout_path())
        if action == "list":
            print(pocket_pdk.list_table(data_dir, search_paths))
            print("Details: pdk status <id> | Install: pdk install <id>")
            return

        spec = pocket_pdk.source_for(name)
        if action == "status":
            print(pocket_pdk.ascii_table(("Field", "Value"), pocket_pdk.status_details(data_dir, name, search_paths, runtime=pya)))
            return
        if self.pdk_installing:
            print("A PDK operation is already running.")
            return

        if action == "remove" and source is not None:
            raise ValueError("Syntax: pdk('remove', PDK); remove does not accept source.")
        source_dir = Path(source).expanduser().resolve() if source is not None else None
        if action == "install" and spec.get("download") == "local" and source_dir is None:
            print(f"Give source=... with the folder of {spec['local_variant']}.")
            return

        last_progress = [None, 0.0]
        remove_executable = str(qt_value(app, "applicationFilePath")) if action == "remove" else None

        def progress(event):
            now = time.monotonic()
            # No llenar la cola por cada bloque. Los cambios de fase son inmediatos.
            finished = (
                bool(event.get("total"))
                and event.get("completed") == event["total"]
                and event.get("files") == event.get("total_files")
            )
            if event["phase"] != last_progress[0] or now - last_progress[1] >= 0.25 or finished:
                last_progress[:] = [event["phase"], now]
                self.enqueue_event("pdk_progress", event)

        def worker():
            success = True
            try:
                if action == "remove":
                    message = pocket_pdk.remove(data_dir, name, search_paths, progress=progress,
                                                klayout_executable=remove_executable)
                else:
                    message = pocket_pdk.install(
                        data_dir, name, search_paths, source_dir, progress=progress
                    )
            except Exception as exc:
                success = False
                verb = "remove" if action == "remove" else "install"
                message = f"Could not {verb} {name}: {exc}"
            self.enqueue_event("pdk", dict(name=name, action=action, success=success, message=message,
                                           restart=success and "Restart KLayout" in message))

        self.pdk_installing = True
        self.update_pdk_progress({"phase": "prepare"})
        self.timer.start(60)
        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            self.pdk_installing = False
            self.timer.stop()
            self.pdk_progress.hide()
            raise
        print(f"[RUNNING] {action} {name}\nProgress is shown below; you can keep using the console.")

    def request_restart(self):
        if self.pdk_installing:
            print("[WAIT] A PDK operation is running. Restart when it finishes.")
            return
        if self.shell_busy:
            print("[WAIT] A shell command is running. Restart when it finishes.")
            return
        self.restart_pending = True
        print("Restart KLayout now? [y/n]\nKLayout will ask about unsaved changes.")

    def restart_klayout(self, editable=None):
        if self.pdk_installing or self.shell_busy:
            print("[WAIT] Let the running operation finish before restarting.")
            return
        app = pya.Application.instance()
        executable = str(qt_value(app, "applicationFilePath"))
        if not Path(executable).is_file():
            raise RuntimeError("The KLayout executable was not found.")
        arguments = [executable]
        if app.is_editable() if editable is None else editable:
            arguments.append("-e")
        # Closing destroys the views, so record the session first.
        session = self.save_restart_session()
        window = self.save_restart_window()
        if session is not None:
            arguments += ["-u", str(session)]
        # QWidget.close() returns False when the user cancels the save dialog.
        if not self.mw.close():
            print("[CANCELLED] KLayout is still open.")
            self.discard_restart_session(session)
            self.discard_restart_session(window)
            return
        try:
            subprocess.Popen(arguments, cwd=self.cwd)
        except OSError:
            self.discard_restart_session(session)
            self.discard_restart_session(window)
            self.mw.show()
            raise

    def save_restart_session(self):
        """Save open layouts, cells, zoom and layers; None if nothing reopens."""
        views = [self.mw.view(i) for i in range(self.mw.views())]
        files = [view.cellview(i).filename() for view in views for i in range(view.cellviews())]
        if not any(files):
            return None
        if not all(files):
            print("[WARNING] Layouts that were never saved cannot be reopened.")
        path = Path(pya.Application.instance().application_data_path()) / RESTART_SESSION
        try:
            self.mw.save_session(str(path))
        except Exception as exc:
            print("[WARNING] Could not save the session; restarting without reopening: " + str(exc))
            return None
        return path

    def save_restart_window(self):
        """Record the main window placement and whether it is maximized."""
        try:
            path = Path(pya.Application.instance().application_data_path()) / RESTART_WINDOW
            state = int(qt_value(self.mw, "windowState"))
            path.write_text(json.dumps({
                "geometry": base64.b64encode(bytes(qt_value(self.mw, "saveGeometry"))).decode("ascii"),
                "maximized": bool(state & int(pya.Qt.WindowMaximized)),
                "fullscreen": bool(state & int(pya.Qt.WindowFullScreen)),
            }), encoding="utf-8")
        except Exception as exc:
            print("[WARNING] Could not save the window position: " + str(exc))
            return None
        return path

    def restore_restart_window(self):
        """After a restart, reapply the window placement once startup settles."""
        path = Path(pya.Application.instance().application_data_path()) / RESTART_WINDOW
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        finally:
            self.discard_restart_session(path)
        try:
            self.mw.restoreGeometry(base64.b64decode(data["geometry"]))
            # The session leaves the window flagged maximized but sized as a
            # normal window, so showMaximized() alone would do nothing.
            if data.get("fullscreen") or data.get("maximized"):
                self.mw.showNormal()
            if data.get("fullscreen"):
                self.mw.showFullScreen()
            elif data.get("maximized"):
                self.mw.showMaximized()
        except Exception as exc:
            print("Pocket Console: could not restore the window: " + str(exc))
            return False
        return True

    def discard_restart_session(self, session):
        if session is not None:
            try:
                session.unlink()
            except OSError:
                pass

    def dispatch_console(self, command):
        stripped = command.strip()
        if getattr(self, "restart_pending", False):
            self.restart_pending = False
            if stripped.lower() in ("y", "yes", "s", "si", "sí"):
                self.restart_klayout()
                return True
            print("Restart postponed. Use restart when you want to restart.")
            if stripped.lower() in ("", "n", "no"):
                return True
        if stripped == "restart":
            self.request_restart()
            return True
        if stripped in ("help", "pdk help"):
            self.show_help()
            return True
        if stripped in self.EDIT_COMMANDS:
            try:
                print(pocket_edit.execute(stripped, self.mw.current_view()))
                self.update_partial_notice()
            except (ValueError, RuntimeError) as exc:
                print("[WARNING] " + str(exc))
            return True
        return self.dispatch_pdk(command)

    def show_help(self):
        print("Editing commands (on their own in the Python tab):")
        for name, description in pocket_edit.HELP:
            print("  " + name.ljust(20) + description)
        print("A = first click; B = second click with Shift. Same layer and editable cell.")
        print("restart             Restart KLayout (y/n) and reopen the open layouts")
        print("Bindkeys: M Move | K Ruler | S Stretch | E Setup; change them or add commands in Pocket Tools > Bindkeys…")
        print("Plain Python: pya, mw, view(), cv(), fit(), run('file.py'), clear()")
        print("log('words')        Last activity log lines with every word (Consoles > Show Log)")
        print("PDK: Work in progress - experimental, not recommended for now.")
        self.execute_pdk_command()

    def update_pdk_progress(self, event):
        """Solo se llama desde el hilo de la interfaz."""
        phase = event["phase"]
        labels = {
            "prepare": "Preparing PDK…",
            "extract": "Extracting PDK…",
            "copy": "Copying from local folder…",
            "install": "Installing PDK…",
            "remove": "Removing PDK…",
        }
        self.pdk_progress_bar.setRange(0, 0)
        if phase == "download":
            downloaded = event["downloaded"]
            total = event["total"]
            label = f"Downloading PDK: {downloaded / 1048576:.1f} MB"
            if total:
                percent = min(100, int(downloaded * 100 / total))
                label += f" / {total / 1048576:.1f} MB ({percent}%)"
                self.pdk_progress_bar.setRange(0, 100)
                self.pdk_progress_bar.setValue(percent)
        else:
            label = labels[phase]
            total = event.get("total")
            if total:
                percent = min(100, int(event["completed"] * 100 / total))
                self.pdk_progress_bar.setRange(0, 100)
                self.pdk_progress_bar.setValue(percent)
                label += f" {percent}%"
            if "total_files" in event:
                unit = "items" if phase == "remove" else "files"
                label += f" · {event['files']}/{event['total_files']} {unit}"
            if phase in ("extract", "copy") and "completed" in event:
                label += f" · {event['completed'] / 1048576:.1f} MB"
        self.pdk_progress_text = label
        self.animate_pdk_progress(force=True)
        self.pdk_progress.show()

    def animate_pdk_progress(self, force=False):
        """Animate from the UI timer even while the worker waits on a large file."""
        if not self.pdk_installing or not getattr(self, "pdk_progress_text", None):
            return
        now = time.monotonic()
        if force or now - getattr(self, "pdk_spinner_time", 0.0) >= 0.25:
            self.pdk_spinner_time = now
            frame = getattr(self, "pdk_spinner_frame", -1) + 1
            self.pdk_spinner_frame = frame
            self.pdk_progress_label.setText("|/-\\"[frame % 4] + " " + self.pdk_progress_text)

    def dispatch_pdk(self, command):
        """Atajos de texto; las llamadas pdk(...) siguen siendo Python."""
        words = command.split(None, 2)
        if not words or words[0] != "pdk":
            return False
        if len(words) > 1 and words[1] not in ("help", "list", "status", "install", "remove", "restart"):
            return False

        syntax = (
            "Syntax: pdk help | pdk list | pdk status <id> | "
            "pdk install <id> [--source <path>] | pdk remove <id> | pdk restart"
        )
        lexer = shlex.shlex(command, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        # Las barras de las rutas Windows son literales, incluso entre comillas.
        lexer.escape = ""
        try:
            args = list(lexer)[1:]
        except ValueError:
            print(syntax)
            return True

        if args == ["help"]:
            self.execute_pdk_command()
        elif args == ["list"]:
            self.execute_pdk_command("list")
        elif args == ["restart"]:
            self.execute_pdk_command("restart")
        elif (
            len(args) == 2
            and args[0] in ("status", "install", "remove")
            and args[1]
            and not args[1].startswith("--")
        ):
            self.execute_pdk_command(args[0], args[1])
        elif (
            len(args) == 4
            and args[0] == "install"
            and args[1]
            and not args[1].startswith("--")
            and args[2] == "--source"
            and args[3]
            and not args[3].startswith("--")
        ):
            self.execute_pdk_command("install", args[1], source=args[3])
        else:
            print(syntax)
        return True

    def execute_pdk_command(self, *args, **kwargs):
        try:
            self.pdk(*args, **kwargs)
        except (ValueError, OSError, RuntimeError) as exc:
            print(pocket_pdk.ascii_table(("Status", "Detail"), [("ERROR", str(exc))]))

    @staticmethod
    def common_prefix(matches):
        """The longest start shared by every match (case-insensitive, spelled
        as the first match)."""
        first = matches[0]
        size = len(first)
        for match in matches[1:]:
            size = min(size, len(match))
            for index in range(size):
                if first[index].lower() != match[index].lower():
                    size = index
                    break
        return first[:size]

    @staticmethod
    def option_columns(items, width=100):
        """Options in columns, filled down and then across like ls."""
        cell = max(len(item) for item in items) + 2
        columns = max(1, width // cell)
        rows = -(-len(items) // columns)
        lines = []
        for row in range(rows):
            line = "".join(items[index].ljust(cell)
                           for index in range(row, len(items), rows))
            lines.append(line.rstrip())
        return "\n".join(lines)

    def options_width(self, owner):
        """Characters that fit on one line of owner's output."""
        try:
            output = self.outputs[owner]
            metrics = qt_value(output, "fontMetrics")
            pixels = qt_value(qt_value(output, "viewport"), "width")
            return max(20, int(pixels) // max(1, int(qt_value(metrics, "averageCharWidth"))) - 2)
        except Exception:
            return 100

    def show_options(self, owner, items):
        self.write(owner, self.option_columns(list(items), self.options_width(owner)))

    def complete_pdk(self, direction=1):
        """Tab completes like a Unix shell: a single match is completed; with
        several, the start they share is completed and they are listed."""
        if self.more:
            return
        entry = self.entries[PYTHON]
        text = str(qt_value(entry, "text"))
        qt_cursor = int(qt_value(entry, "cursorPosition"))
        cursor = len(text.encode("utf-16-le")[:qt_cursor * 2].decode("utf-16-le"))
        start, end, matches = pocket_pdk.pdk_completion_options(text, cursor)
        # Complete only a standalone command, never a Python expression or
        # arguments. Delegate PDK subcommands and paths to the existing helper.
        if not text[:start].strip() and not text[end:].strip():
            prefix = text[start:cursor].lower()
            options = ("help",) + self.EDIT_COMMANDS + ("restart", "pdk")
            matches = [option for option in options if option.startswith(prefix)]
        matches = list(dict.fromkeys(matches))
        if not matches:
            return
        suffix = text[end:]
        if len(matches) == 1:
            replacement = matches[0] + ("" if suffix else " ")
        else:
            self.show_options(PYTHON, matches)
            replacement = self.common_prefix(matches)
            if len(replacement) <= end - start:
                return
        shown = text[:start] + replacement + suffix
        entry.setText(shown)
        entry.setCursorPosition(utf16_length(shown[:start + len(replacement)]))

    def run_command(self, command):
        """Run a bindkey command as if typed in the Python tab, keeping the user's input."""
        if self.python_busy or self.more or self.restart_pending:
            raise RuntimeError("Finish the pending Python block or y/n question in the console first.")
        # Like Tcl's unknown, shell fallback is for typed lines only: a bound
        # command is Python or a Pocket command, never a program by accident.
        return self.execute_python(command, interactive=False)

    def execute_python(self, command=None, interactive=True):
        if self.python_busy:
            return None

        self.pdk_completion_cache = None
        self.python_busy = True

        if command is None:
            command = qt_value(self.entries[PYTHON], "text")
            self.entries[PYTHON].clear()

        self.remember(PYTHON, command)
        self.write(
            PYTHON,
            echo("... " if self.more else "restart [y/n] >> "
                 if self.restart_pending else PROMPT + " ", command),
        )

        stream = io.StringIO()
        previous_cwd = os.getcwd()
        previous_hook = sys.displayhook

        def display(value):
            if value is not None:
                self.namespace["_"] = value
                print(repr(value))

        try:
            os.chdir(self.cwd)
            sys.displayhook = display

            with contextlib.redirect_stdout(stream):
                with contextlib.redirect_stderr(stream):
                    block = "\n" in command.strip()
                    if self.more:
                        # Lines pasted while a block is pending continue it.
                        for line in command.split("\n"):
                            self.more = self.console.push(line)
                    elif block and not self.restart_pending:
                        self.run_block(command)
                    elif not self.dispatch_console(command):
                        shell = self.shell_command(PYTHON, command) if interactive else None
                        if shell is not None:
                            self.run_shell(PYTHON, shell)
                        elif block:
                            self.run_block(command)
                        else:
                            self.more = self.console.push(command)

        except SystemExit:
            self.console.resetbuffer()
            self.more = False
            self.write(PYTHON, "Use the X to hide the console.")

        except BaseException:
            stream.write(traceback.format_exc())

        finally:
            sys.displayhook = previous_hook

            try:
                os.chdir(previous_cwd)
            finally:
                self.python_busy = False

        output = stream.getvalue().rstrip("\n")
        if output:
            self.write(PYTHON, output)

        self.prompts[PYTHON].setText(orange_prompt(
            "..." if self.more else "restart [y/n] >>" if self.restart_pending else PROMPT
        ))
        return output

    def run_block(self, source):
        """Run several lines at once; echo the value of a final expression."""
        source = source.rstrip()
        try:
            tree = ast.parse(source, "<console>", "exec")
        except (SyntaxError, ValueError, OverflowError):
            self.console.showsyntaxerror("<console>")
            return
        last = tree.body[-1] if tree.body else None
        try:
            if isinstance(last, ast.Expr):
                body = ast.Module(body=tree.body[:-1], type_ignores=[])
                exec(compile(body, "<console>", "exec"), self.namespace)
                expression = ast.Interactive(body=[last])
                exec(compile(expression, "<console>", "single"), self.namespace)
            else:
                exec(compile(tree, "<console>", "exec"), self.namespace)
        except SystemExit:
            raise
        except BaseException:
            self.console.showtraceback()

    def execute_ruby(self):
        if self.ruby_busy:
            return

        index = RUBY
        command = str(qt_value(self.entries[index], "text"))

        if not command.strip():
            return

        self.entries[index].clear()
        self.remember(index, command)
        self.write(index, echo(PROMPT + " ", command))

        if command.strip() == "clear":
            self.outputs[index].clear()
            return

        shell = self.shell_command(RUBY, command)
        if shell is not None:
            self.run_shell(RUBY, shell)
            return

        encoded_command = base64.b64encode(
            command.encode("utf-8")
        ).decode("ascii")

        encoded_directory = base64.b64encode(
            self.cwd.encode("utf-8")
        ).decode("ascii")

        # Capturar puts, print, warn y errores de Ruby.
        # Las variables del usuario persisten en el binding.
        wrapper = r"""
begin
  __pc_output = StringIO.new
  __pc_old_stdout = $stdout
  __pc_old_stderr = $stderr

  begin
    $stdout = __pc_output
    $stderr = __pc_output

    __pc_command = '__COMMAND__'.unpack1('m0').force_encoding('UTF-8')
    __pc_directory = '__DIRECTORY__'.unpack1('m0').force_encoding('UTF-8')

    __pc_result = Dir.chdir(__pc_directory) do
      eval(
        __pc_command,
        $pocket_console_ruby_binding,
        '(Pocket Console)',
        1
      )
    end

    unless __pc_result.nil?
      __pc_output.puts("=> " + __pc_result.inspect)
    end

  rescue Exception => __pc_error
    __pc_output.puts(
      __pc_error.class.to_s + ": " + __pc_error.message
    )
    (__pc_error.backtrace || []).first(5).each do |line|
      __pc_output.puts("  " + line)
    end

  ensure
    $stdout = __pc_old_stdout
    $stderr = __pc_old_stderr
  end

  __pc_output.string
end
"""
        wrapper = (
            wrapper
            .replace("__COMMAND__", encoded_command)
            .replace("__DIRECTORY__", encoded_directory)
        )

        self.ruby_busy = True

        try:
            result = self.ruby_interpreter.eval_expr(wrapper)

            if result:
                self.write(index, str(result).rstrip("\n"))

        except Exception:
            self.write(index, traceback.format_exc())

        finally:
            self.ruby_busy = False

    def update_shell_prompt(self, location=None):
        """The shell's working directory, shared by Python and Ruby, in the title."""
        location = str(location or self.cwd)
        self.dock.setWindowTitle("Pocket Console " + VERSION + " — " + location)

    def ruby_defined(self, name):
        """Whether a name means something in the Ruby console (variable,
        method, constant...)."""
        if self.ruby_interpreter is None:
            return False
        try:
            kind = self.ruby_interpreter.eval_expr(
                "$pocket_console_ruby_binding.eval('defined?(%s)').to_s" % name)
            if isinstance(kind, bytes):  # Ruby strings may arrive as bytes.
                kind = kind.decode("utf-8", "replace")
            return bool(kind)
        except Exception:
            return True  # When in doubt the line stays Ruby.

    def shell_command(self, language, command):
        """The shell command in a line of the Python or Ruby tab, or None."""
        if language == RUBY:
            return shell_route(command, RUBY_KEYWORDS, self.ruby_defined, self.cwd, force=".")
        return shell_route(command, PYTHON_KEYWORDS, lambda name: name in self.namespace, self.cwd)

    def start_shell(self):
        options = (
            {"creationflags": subprocess.CREATE_NO_WINDOW}
            if os.name == "nt"
            else {"start_new_session": True}
        )

        self.proc = subprocess.Popen(
            shell_program(self.marker),
            cwd=self.cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **options,
        )

        process = self.proc
        marker = self.marker
        # Este hilo lee texto y publica avisos en la cola de Qt; los widgets
        # solo se actualizan cuando la interfaz recibe esos avisos.
        def reader():
            try:
                for raw_line in process.stdout:
                    line = raw_line.rstrip("\r\n")

                    if line.startswith(marker):
                        try:
                            location = base64.b64decode(
                                line[len(marker):]
                            ).decode("utf-8")

                            self.enqueue_event("ready", location)

                        except Exception:
                            self.enqueue_event("text", line)

                    else:
                        self.enqueue_event("text", line)

            finally:
                process.stdout.close()

                try:
                    process.stdin.close()
                except OSError:
                    pass

                self.enqueue_event("exit", process.wait())

        threading.Thread(
            target=reader,
            daemon=True,
        ).start()

    def send_shell(self, command):
        if self.proc is None:
            self.start_shell()

        payload = base64.b64encode(command.encode("utf-8")).decode("ascii")
        self.proc.stdin.write(payload + "\n")
        self.proc.stdin.flush()
        self.shell_busy = True

    def run_shell(self, owner, command):
        """Send a command to the shell session; its output goes to owner."""
        self.completion_cache = None
        if self.shell_busy:
            self.write(owner, "A shell command is running. Ctrl+Shift+C ends the session.")
            return
        self.shell_owner = owner
        try:
            self.send_shell(command)
        except Exception:
            self.shell_busy = False
            self.write(owner, traceback.format_exc())

    def apply_completion(self, direction=1):
        """Like a Unix shell: one match is completed; several are listed and
        only the start they all share is completed."""
        cache = self.completion_cache

        if not cache or not cache["matches"]:
            return

        matches = cache["matches"]
        if len(matches) == 1:
            replacement = matches[0]
        else:
            self.show_options(cache["owner"], cache.get("items") or matches)
            replacement = self.common_prefix(matches)
            if utf16_length(replacement) <= cache["length"]:
                return

        original = cache["original"].encode("utf-16-le")
        start = cache["start"] * 2
        end = start + cache["length"] * 2

        text = (
            original[:start]
            + replacement.encode("utf-16-le")
            + original[end:]
        ).decode("utf-16-le")

        cursor = cache["start"] + utf16_length(replacement)

        entry = self.entries[self.completion_owner]
        entry.setText(text)
        entry.setCursorPosition(cursor)

        cache["shown"] = text
        cache["cursor"] = cursor

    def complete_python(self, direction=1):
        """Tab in the Python tab: shell commands complete through PowerShell, the rest
        (editing commands, restart, PDK) as before."""
        if not self.more and self.complete_shell(PYTHON, direction):
            return
        self.complete_pdk(direction)

    def complete_shell(self, owner, direction=1):
        """Complete a shell command typed in owner; False when the line is not one."""
        text = str(qt_value(self.entries[owner], "text"))
        cache = self.completion_cache
        continuing = (cache and cache.get("owner") == owner and text == cache["shown"])
        if not continuing and self.shell_command(owner, text) is None:
            return False
        self.complete_powershell(direction, owner)
        return True

    def complete_powershell(self, direction=1, owner=PYTHON):
        if os.name != "nt" or self.shell_busy:
            return

        entry = self.entries[owner]
        self.completion_owner = owner
        full_text = str(qt_value(entry, "text"))
        full_cursor = int(qt_value(entry, "cursorPosition"))
        # "!" forces the shell; PowerShell completes the text after it.
        offset = len(full_text) - len(full_text.lstrip())
        if full_text[offset:offset + 1] == "!":
            offset += 1
        text = full_text[offset:]
        cursor = max(0, full_cursor - utf16_length(full_text[:offset]))

        self.completion_cache = None

        request = {
            "original": full_text,
            "cursor": full_cursor,
            "direction": direction,
            "offset": utf16_length(full_text[:offset]),
            "owner": owner,
        }

        # Transportar el texto sin problemas de comillas o caracteres especiales.
        encoded_text = base64.b64encode(
            text.encode("utf-8")
        ).decode("ascii")

        ps_command = r"""
& {
    try {
        $__pct_text = [Text.Encoding]::UTF8.GetString(
            [Convert]::FromBase64String('__TEXT__')
        )

        $__pct_result =
            [System.Management.Automation.CommandCompletion]::CompleteInput(
                $__pct_text,
                __CURSOR__,
                $null
            )

        $__pct_data = @{
            start = $__pct_result.ReplacementIndex
            length = $__pct_result.ReplacementLength
            matches = @(
                $__pct_result.CompletionMatches |
                    ForEach-Object { $_.CompletionText }
            )
            items = @(
                $__pct_result.CompletionMatches |
                    ForEach-Object { $_.ListItemText }
            )
        }
    }
    catch {
        $__pct_data = @{
            start = 0
            length = 0
            matches = @()
            error = $_.ToString()
        }
    }

    $__pct_json = ConvertTo-Json -InputObject $__pct_data -Compress
    $__pct_encoded = [Convert]::ToBase64String(
        [Text.Encoding]::UTF8.GetBytes($__pct_json)
    )

    [Console]::WriteLine('__MARKER__' + $__pct_encoded)
}
"""
        ps_command = (
            ps_command
            .replace("__TEXT__", encoded_text)
            .replace("__CURSOR__", str(cursor))
            .replace("__MARKER__", self.completion_marker)
        )

        try:
            self.completion_pending = request
            self.send_shell(ps_command)

        except Exception:
            self.shell_busy = False
            self.completion_pending = None
            self.write(owner, traceback.format_exc())

    def enqueue_event(self, kind, value):
        self.events.put((kind, value))
        pya.QCoreApplication.postEvent(self.dock, pya.QEvent(pya.QEvent.User))

    def poll(self):
        self.update_partial_notice()
        for _ in range(100):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break

            if event == "text":
                if value.startswith(self.completion_marker):
                    request = self.completion_pending

                    try:
                        data = json.loads(
                            base64.b64decode(
                                value[len(self.completion_marker):]
                            ).decode("utf-8")
                        )

                        if data.get("error"):
                            self.write(SHELL, data["error"])
                            continue

                        if request is None:
                            continue

                        entry = self.entries[request["owner"]]

                        # No sobrescribir si escribiste mientras llegaba la respuesta.
                        if (
                            str(qt_value(entry, "text")) != request["original"]
                            or int(qt_value(entry, "cursorPosition"))
                            != request["cursor"]
                        ):
                            continue

                        matches = data.get("matches") or []
                        if isinstance(matches, str):
                            matches = [matches]
                        items = data.get("items") or []
                        if isinstance(items, str):
                            items = [items]
                        if len(items) != len(matches):
                            items = matches
                        # Same completion twice (PowerShell repeats some): once.
                        pairs = list(dict.fromkeys(zip(matches, items)))
                        matches = [match for match, _ in pairs]
                        items = [item for _, item in pairs]

                        start = int(data["start"]) + request["offset"]
                        length = int(data["length"])

                        if (
                            start < 0
                            or length < 0
                            or start + length > utf16_length(request["original"])
                        ):
                            continue

                        self.completion_cache = {
                            "original": request["original"],
                            "start": start,
                            "length": length,
                            "matches": matches,
                            "items": items,
                            "shown": request["original"],
                            "cursor": request["cursor"],
                            "cwd": self.cwd,
                            "owner": request["owner"],
                        }

                        self.apply_completion(request["direction"])

                    except Exception:
                        self.write(SHELL, traceback.format_exc())

                elif value:
                    self.write(SHELL, value)

            elif event == "pdk_progress":
                if self.pdk_installing:
                    self.update_pdk_progress(value)

            elif event == "pdk":
                self.pdk_installing = False
                self.timer.stop()
                self.pdk_progress.hide()
                if isinstance(value, dict):
                    self.write(PYTHON, pocket_pdk.ascii_table(("Field", "Result"), [
                        ("PDK", value["name"]), ("Operation", value["action"]),
                        ("Status", "OK" if value["success"] else "ERROR"),
                        ("Detail", value["message"]),
                    ]))
                    if value["restart"]:
                        self.restart_pending = True
                        self.write(PYTHON, "Restart KLayout now? [y/n]\n"
                                   "Answer after finishing any pending Python block.\n"
                                   "Any other input postpones the restart; you can also use restart.")
                        if not self.more:
                            self.prompts[PYTHON].setText(orange_prompt("restart [y/n] >>"))
                else:
                    self.write(PYTHON, value)

            elif event == "ready":
                self.shell_busy = False
                self.completion_pending = None

                if Path(value).is_dir():
                    self.cwd = value

                self.update_shell_prompt(value)

            elif event == "exit":
                self.proc = None
                self.shell_busy = False
                self.completion_pending = None
                self.completion_cache = None
                self.write(
                    SHELL,
                    "[Session ended. The next command starts a new one.]",
                )

        if self.pdk_installing:
            self.animate_pdk_progress()

    def stop_shell(self):
        process = self.proc

        if process is None or process.poll() is not None:
            return

        # Termina la sesión completa, no emula Ctrl+C.
        if os.name == "nt":
            subprocess.Popen(
                [
                    "taskkill",
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def fit(self):
        self.view().zoom_fit()

    def bind_fit(self):
        mw = self.mw

        defaults = dict(mw.get_default_key_bindings())
        current = dict(mw.get_key_bindings())

        effective = defaults.copy()
        effective.update(current)

        candidates = [
            path
            for path in effective
            if path.split(".")[-1] == "zoom_fit"
        ]

        if not candidates:
            related = [
                path for path in effective
                if "fit" in path.lower()
            ]
            raise RuntimeError(
                "The zoom_fit action was not found. "
                "Related available actions: "
                + repr(related)
            )

        target = next(
            (path for path in candidates if not path.startswith("@")),
            candidates[0],
        )

        # Conservar los demás atajos personalizados.
        updated = current.copy()

        # Liberar F si otra acción la está usando.
        for path, shortcut in effective.items():
            if str(shortcut).strip().upper() == "F" and path != target:
                updated[path] = ""

        updated[target] = "F"
        mw.set_key_bindings(updated)

        return "Fit assigned to F: " + target


# Retirar una instancia anterior en lugar de mostrar código viejo.
previous = getattr(pya, "_pocket_console_v1", None)

if previous is not None:
    if getattr(previous, "pdk_installing", False):
        raise RuntimeError("Wait for the PDK operation to finish.")

    process = getattr(previous, "proc", None)

    if process is not None and process.poll() is None:
        raise RuntimeError(
            "End the previous session with exit, "
            "or restart KLayout before loading this version."
        )

    previous.timer.stop()
    # The old console stops following the activity log.
    activity = getattr(pya, "_pocket_log", None)
    if activity is not None:
        activity.listeners = [listener for listener in activity.listeners
                              if getattr(listener, "__self__", None) is not previous]
    # Hiding the dock would re-sync the menu of the old console.
    for name in ("visibility_check", "window_restore"):
        timer = getattr(previous, name, None)
        if timer is not None:
            timer.stop()
    try:
        previous.dock.visibilityChanged = None
    except (AttributeError, RuntimeError, TypeError):
        pass
    previous.dock.hide()
    previous.mw.removeDockWidget(previous.dock)
    previous.dock.deleteLater()

    pya._pocket_console_v1 = None

pya._pocket_console_v1 = PocketConsole()
