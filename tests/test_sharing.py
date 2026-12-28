import io
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from test_plain import ROOT, plain
import plain_manage


class Folders(unittest.TestCase):
    """Each test gets an empty program folder and an empty package library."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = pathlib.Path(temporary.name)
        (self.folder / "friend").mkdir()
        patcher = patch.object(plain, "LIBRARY", str(self.folder / "library"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, source):
        path = self.folder / "friend" / name
        path.write_text(source, encoding="utf-8")
        return str(path)

    def output(self, source):
        screen = io.StringIO()
        with redirect_stdout(screen):
            plain.run(source, str(self.folder))
        return screen.getvalue().splitlines()

    def install(self, path, replace=False):
        with redirect_stdout(io.StringIO()) as screen:
            plain_manage.install(path, replace)
        return screen.getvalue()

    def test_install_then_use(self):
        said = self.install(self.write("wish.plain",
                            'remember word as "Namaste"\nhow to wish who\n'
                            '    give back word + " " + who'))
        self.assertIn("It teaches: wish", said)
        self.assertEqual(self.output('use wish\nremember word as "mine"\n'
                                     'wish "Asha" and call it line\nsay line\nsay word'),
                         ["Namaste Asha", "mine"])

    def test_new_package_works(self):
        with redirect_stdout(io.StringIO()):
            plain_manage.new("tools")
        self.assertEqual(self.output('use tools\ntools_hello "Ravi"'),
                         ["Hello Ravi from tools"])

    def test_bad_packages_are_not_installed(self):
        for name, source in (("runs.plain", 'say "surprise"'), ("math.plain", ""),
                             ("broken.plain", "how to x\n    say (")):
            with self.subTest(name=name):
                with self.assertRaises(plain.PlainError):
                    self.install(self.write(name, source))
        self.assertFalse((self.folder / "library").exists())

    def test_no_silent_overwrite(self):
        path = self.write("a.plain", "how to x\n    say 1")
        self.install(path)
        with self.assertRaises(plain.PlainError):
            self.install(path)
        self.install(path, replace=True)

    def test_problems(self):
        self.install(self.write("one.plain", "how to go\n    say 1 / 0"))
        self.install(self.write("two.plain", "how to go\n    say 2"))
        for source, words in (("use one\ngo", "in package 'one', line 2"),
                              ("use one, two", "both teach"),
                              ("use one\nhow to go\n    say 1", "already teaches"),
                              ("use nothing_here", "no package"),
                              ("how to x\n    say 1\nx and call it y", "did not give"),
                              ("give back 1", "only works inside")):
            with self.subTest(source=source):
                with self.assertRaises(plain.PlainError) as caught:
                    self.output(source)
                self.assertIn(words, caught.exception.message)

    def test_http_is_refused(self):
        with self.assertRaises(plain.PlainError):
            self.install("http://example.com/x.plain")


class CommandLine(unittest.TestCase):
    def test_example_and_listing(self):
        def command(*words):
            return subprocess.run([sys.executable, "plain.py", *words], cwd=ROOT,
                                  capture_output=True, text=True).stdout
        self.assertEqual(command("examples/bill.plain"),
                         "To pay: 420\nOne box with tax: 210\n")
        self.assertIn("Built in: math", command("packages"))


if __name__ == "__main__":
    unittest.main()
