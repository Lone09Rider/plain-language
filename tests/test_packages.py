import tempfile
import unittest
from unittest.mock import patch

from test_plain import example, output, plain


class Packages(unittest.TestCase):
    def test_math(self):
        source = ("use math, list\nremember m as list of 80, 90, 71\n"
                  "say total of m\nsay average of m rounded\nsay smallest of m\n"
                  "say largest of m\nsay random number from 4 to 4")
        self.assertEqual(output(source), ["241", "80", "71", "90", "4"])

    def test_math_keeps_names_free(self):
        self.assertEqual(output("use math\nremember total as 2\nsay total + 1"), ["3"])

    def test_text(self):
        source = ('use text, list\nremember name as "Asha"\nsay "Hi " + name in capitals\n'
                  'say name in small letters\nsay length of name\n'
                  'remember p as "a,b" split by ","\nsay item number 2 of p\n'
                  'say p joined with " and "')
        self.assertEqual(output(source), ["Hi ASHA", "asha", "4", "b", "a and b"])

    def test_lists_are_copied_and_changed_inside_actions(self):
        source = ('use list\nremember a as empty list\nremember b as a\n'
                  'how to fill\n    add "x" to a\nfill\nsay a\nsay b')
        self.assertEqual(output(source), ["x", "nothing"])

    def test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            source = ('use files, list\nsave list of 1, "two" to "n.txt"\n'
                      'if "n.txt" exists\n    say item number 1 of lines of "n.txt" + 1\n'
                      'say contents of "n.txt"')
            from contextlib import redirect_stdout
            import io
            screen = io.StringIO()
            with redirect_stdout(screen):
                plain.run(source, folder)
            self.assertEqual(screen.getvalue().split(), ["2", "1", "two"])

    def test_time(self):
        with patch("time.sleep") as sleep:
            lines = output("use time\nwait 2 seconds\nsay today\nsay current time")
        sleep.assert_called_once_with(2)
        self.assertRegex(lines[0], r"^\d+ \w+ \d{4}$")
        self.assertRegex(lines[1], r"^\d\d:\d\d$")

    def test_own_action_may_reuse_a_word_if_package_is_not_used(self):
        self.assertEqual(output('how to add x\n    say x\nadd "hi"'), ["hi"])

    def test_examples(self):
        with patch("time.sleep"):
            self.assertIn("Rolling...", example("dice.plain"))
        with tempfile.TemporaryDirectory() as folder:
            import io
            from contextlib import redirect_stdout
            from test_plain import ROOT
            screen = io.StringIO()
            with redirect_stdout(screen):
                plain.run((ROOT / "examples" / "shopping.plain").read_text(), folder)
            self.assertEqual(screen.getvalue().splitlines(),
                             ["APPLES", "MILK", "Don't forget the milk", "Saved 2 things"])


class PackageProblems(unittest.TestCase):
    def test_hints_to_use_the_package(self):
        for source, package in (("say total of x", "use math"), ('add "a" to b', "use list"),
                                ('save 1 to "f"', "use files"), ("wait 1 second", "use time")):
            with self.subTest(source=source):
                with self.assertRaises(plain.PlainError) as caught:
                    output(source)
                self.assertIn(package, caught.exception.message)

    def test_mistakes(self):
        for source in ("use magic", "say 1\nuse math", "use math\nsay total of 5",
                       "use list\nsay item number 1 of empty list", 'use list\nadd 1 to x',
                       'use files\nsay contents of "no-such-file"',
                       'use time\nwait "a" seconds', "use list\nhow to sort\n    say 1"):
            with self.subTest(source=source):
                with self.assertRaises(plain.PlainError):
                    output(source)


if __name__ == "__main__":
    unittest.main()
