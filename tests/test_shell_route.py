"""Rules that send a line typed in the Python or Ruby tab to the shell."""
import ast
import keyword
import os
from pathlib import Path
import re
import shutil
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAMES = {"POWERSHELL_ALIASES", "BASH_BUILTINS", "SHELL_EXCLUDED", "PYTHON_KEYWORDS",
         "RUBY_KEYWORDS", "SHELL_PATH", "SHELL_WORD", "LANGUAGE_FOLLOW", "is_shell_name", "shell_route",
         "SHELL_CACHE", "SHELL_CACHE_SECONDS", "on_path"}


def load():
    tree = ast.parse((ROOT / "pymacros/pocket_console.py").read_text(encoding="utf-8"))
    nodes = [node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name in NAMES
             or isinstance(node, ast.Assign) and any(getattr(t, "id", None) in NAMES for t in node.targets)]
    namespace = dict(keyword=keyword, os=os, Path=Path, re=re, shutil=shutil, time=time)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<console>", "exec"), namespace)
    return namespace


class ShellRouteTests(unittest.TestCase):
    def setUp(self):
        self.ns = load()
        self.defined = {"clear", "view", "fit", "x", "ls_value"}

    def python(self, text, defined=None):
        names = self.defined if defined is None else defined
        return self.ns["shell_route"](text, self.ns["PYTHON_KEYWORDS"], names.__contains__, str(ROOT))

    def ruby(self, text, defined=()):
        return self.ns["shell_route"](text, self.ns["RUBY_KEYWORDS"], set(defined).__contains__, str(ROOT),
                                      force=".")

    @unittest.skipUnless(os.name == "nt", "PowerShell aliases and cmdlets")
    def test_powershell_commands_go_to_the_shell(self):
        for line in ("ls -la", "dir", "cd ..", "cd C:\\", "Get-ChildItem *.gds", "pwd", "ls *.gds",
                     "echo hello > out.txt", "type README.md"):
            self.assertEqual(self.python(line), line, line)
            self.assertEqual(self.ruby(line), line, line)

    def test_programs_on_the_path_go_to_the_shell(self):
        program = "git" if shutil.which("git") else "python" if shutil.which("python") else None
        if program is None:
            self.skipTest("no known program on PATH")
        self.assertEqual(self.python(program + " --version"), program + " --version")
        self.assertEqual(self.ruby(program + " --version"), program + " --version")

    def test_code_stays_in_the_language(self):
        for line in ("x = 1", "ls = 5", "dir()", "os.getcwd()", "for i in range(3):", "print(1)",
                     "import os", "a, b = 1, 2", "x == 1", "x += 1", "ls[0]", "type(x)",
                     "x - 1", "undefined_name", "1 + 2", "'text'", "dir(x)", "ls: int = 3"):
            self.assertIsNone(self.python(line), line)

    def test_names_defined_in_the_console_win(self):
        if os.name == "nt":
            self.assertEqual(self.python("dir", defined=set()), "dir")  # Builtin dir is not "defined".
        self.assertIsNone(self.python("dir", defined={"dir"}))
        self.assertIsNone(self.python("ls -la", defined={"ls"}))
        self.assertIsNone(self.ruby("ls -la", defined={"ls"}))
        self.assertIsNone(self.ruby("puts 1", defined={"puts"}))
        self.assertIsNone(self.ruby("Dir.pwd"))
        self.assertIsNone(self.ruby("def f"))

    def test_console_words_and_risky_aliases_stay(self):
        for line in ("exit", "quit", "clear", "cls", "help", "restart", "pdk list", "r", "h"):
            self.assertIsNone(self.python(line, defined=set()), line)

    def test_bang_forces_the_shell_and_blocks_never_go(self):
        self.assertEqual(self.python("!x = 1"), "x = 1")
        # Ruby forces the shell with "." (as Pry): "!" is negation there.
        self.assertEqual(self.ruby("  .ls"), "ls")
        self.assertEqual(self.ruby(".x = 1"), "x = 1")
        self.assertIsNone(self.ruby("!ls"))
        self.assertIsNone(self.ruby("!done", defined={"done"}))
        # "./tests" is a path to run, not the "." prefix.
        self.assertEqual(self.ruby("./tests"), "./tests")
        self.assertIsNone(self.python("!"))
        self.assertIsNone(self.python("ls\nls"))
        self.assertIsNone(self.python(""))


    def test_path_lookups_are_cached(self):
        self.ns["SHELL_CACHE"].clear()
        calls = []
        real = shutil.which
        self.ns["shutil"] = type("S", (), {"which": staticmethod(lambda w: calls.append(w) or real(w))})
        for _ in range(3):
            self.ns["on_path"]("pocket-no-such-program")
        self.assertEqual(calls, ["pocket-no-such-program"])
        self.ns["SHELL_CACHE_SECONDS"] = 0  # Expired entries are looked up again.
        self.ns["on_path"]("pocket-no-such-program")
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
