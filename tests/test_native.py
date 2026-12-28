"""plain.exe must say the same things as the Python version."""
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request

import test_compiler as cases

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, "native", "plain.exe")


@unittest.skipUnless(os.path.exists(EXE), "build it first: native\\build.cmd")
class NativeTest(unittest.TestCase):
    def assert_same(self, source, typed=""):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "case.plain")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            ran = [subprocess.run(command + [path], input=typed.encode(), capture_output=True,
                                  timeout=30, env=dict(os.environ, PYTHONUTF8="1"))
                   for command in ([EXE], [sys.executable, os.path.join(ROOT, "plain.py")])]
        ours, theirs = [(r.stdout.decode().splitlines(), r.returncode) for r in ran]
        self.assertEqual(ours, theirs)

    def test_programs(self):
        for name in ("PROGRAM", "LOOPS", "CONDITIONS", "INSIDE", "OBJECTS", "TRYING",
                     "LISTS", "TABLES", "SHARED", "MANY"):
            with self.subTest(name):
                self.assert_same(getattr(cases, name))

    def test_typed_answers(self):
        self.assert_same(cases.TYPED, "3\n2.5\nAsha\n07\n-4\n" * 3)

    def test_mistakes(self):
        for source in ("say 1 / 0\n", "say hello\n", 'fail with "no"\n', "stop\n",
                       'ask "Name?" and call it name\n'):
            with self.subTest(source):
                self.assert_same(source)

    def assert_machine_same(self, source):
        """Running as machine code must match reading the program line by line."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "case.plain")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            ran = [subprocess.run([EXE] + extra + [path], capture_output=True, timeout=30)
                   for extra in ([], ["--no-machine"])]
        self.assertEqual(*[(r.stdout, r.returncode) for r in ran])
        return ran[0].stdout.decode().splitlines()

    def test_machine_code(self):
        self.assert_machine_same(
            "count a from -7 to 7\n    count b from -3 to 3\n        if b is not 0\n"
            "            say a remainder b\nsay 7.5 remainder 2\n")
        self.assert_machine_same(
            'remember out as ""\ncount i from 1 to 10\n    if i is 3\n        skip\n'
            '    if i is 7\n        stop\n    repeat 3 times\n        change out to out + i\n'
            '        stop\nsay out\ncount i from 10 to 1 by 3\n    say i\n')
        self.assert_machine_same(
            "how to first limit\n    count i from 1 to 100\n        while yes\n"
            "            if i is limit\n                give back i * 10\n            stop\n"
            "    give back 0\nfirst 4 and call it f\nsay f\n")
        for source in ("remember a as 1\nsay a remainder 0\n", "change zz to 1\n",
                       "remember a as 10\nrepeat 20 times\n    change a to a * 10\n    say a\n",
                       'count i from 1 to "x"\n    say i\n'):
            with self.subTest(source):
                self.assert_machine_same(source)

    def test_machine_code_large_frame(self):
        # Enough values held at once to need more than one page of stack.
        deep = "a + (" * 300 + "a" + ")" * 300
        self.assertEqual(self.assert_machine_same("remember a as 1\nsay " + deep + "\n"), ["301"])

    def test_files_and_time(self):
        self.assert_same('use files, list\nremember things as empty list\nadd "milk" to things\n'
                         'add 12 to things\nsave things to "a.txt"\nsay contents of "a.txt"\n'
                         'for each item in lines of "a.txt"\n    say item\n'
                         'say "a.txt" exists\nsay "b.txt" exists\n')
        self.assert_same("use time\nwait 0 seconds\nsay today\n")
        for source in ('use files\nsay contents of "nope.txt"\n', "use time\nwait -1 seconds\n",
                       "wait 1 seconds\n", "use files\nsave 1\n"):
            with self.subTest(source):
                self.assert_same(source)

    def test_web_page(self):
        source = ('use web\nremember count as 0\npage "Counter"\n    text "Count: " + count\n'
                  '    input "Name" and call it name\n    button "Add"\n        when clicked\n'
                  '            change count to count + 1\n            say "hi " + name\n')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "page.plain")
            with open(path, "w", encoding="utf-8") as file:
                file.write(source)
            ours, theirs = (self.press(command + [path, "--no-browser"]) for command in
                            ([EXE], [sys.executable, "-u", os.path.join(ROOT, "plain.py")]))
        self.assertIn("Count: 1", ours[1])
        self.assertEqual(ours, theirs)

    def press(self, command):
        """The page before and after pressing its button."""
        child = subprocess.Popen(command, stdout=subprocess.PIPE, encoding="utf-8",
                                 env=dict(os.environ, PYTHONUTF8="1"))
        guard = threading.Timer(30, child.kill)
        guard.start()
        try:
            link = re.search(r"http://127\.0\.0\.1:\d+/", child.stdout.readline())[0]
            before = urllib.request.urlopen(link, timeout=10).read().decode()
            fields = dict(re.findall(r'name="(token|drawing)" value="([^"]*)"', before))
            fields.update(box_name="Asha", button="0")
            sent = urllib.parse.urlencode(fields).encode()
            after = urllib.request.urlopen(link, sent, timeout=10).read().decode()
        finally:
            guard.cancel()
            child.kill()
            child.communicate()
        token = r'(name="token" value=")[^"]*'
        return [re.sub(token, r"\1", page) for page in (before, after)]


if __name__ == "__main__":
    unittest.main()
