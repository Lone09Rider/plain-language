import io
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import plain


def output(source, *answers):
    screen = io.StringIO()
    with redirect_stdout(screen), patch("builtins.input", side_effect=answers):
        plain.run(source)
    return screen.getvalue().splitlines()


def example(name, *answers):
    return output((ROOT / "examples" / name).read_text(encoding="utf-8"), *answers)


class Examples(unittest.TestCase):
    def test_hello(self):
        self.assertEqual(example("hello.plain", "Asha"),
                         ["Hello Asha", "You can vote"] + ["Welcome"] * 3)

    def test_greet(self):
        self.assertEqual(example("greet.plain"),
                         ["Good morning, Asha", "Good morning, Ravi"])

    def test_marks(self):
        self.assertEqual(example("marks.plain", "80", "90", "70"),
                         ["Your average is 80", "Excellent"])
        self.assertEqual(example("marks.plain", "10", "20", "30")[-1], "Try again")


class Language(unittest.TestCase):
    def test_maths_order(self):
        self.assertEqual(output("say 2 + 3 times 4\nsay (2 + 3) * 4"), ["14", "20"])

    def test_change_inside_action_reaches_outside(self):
        source = ("remember score as 1\nhow to bump\n    change score to score + 1\n"
                  "how to twice\n    bump\n    bump\n    say score\ntwice\nsay score")
        self.assertEqual(output(source), ["3", "3"])

    def test_action_values_stay_inside(self):
        source = ("remember x as 1\nhow to try x\n    change x to 5\n"
                  "    remember y as 2\ntry 9\nsay x")
        self.assertEqual(output(source), ["1"])

    def test_answer_with_leading_zero_stays_text(self):
        self.assertEqual(output('ask "Code?" and call it c\nsay c', "007"), ["007"])
        self.assertEqual(output('ask "Name?" and call it c\nsay c + 1', "nan"), ["nan1"])


class Problems(unittest.TestCase):
    def problem(self, source):
        with self.assertRaises(plain.PlainError) as caught:
            output(source)
        return caught.exception

    def test_missing_quotes(self):
        error = self.problem("say Hello")
        self.assertEqual(error.line, 1)
        self.assertIn('"Hello"', error.message)

    def test_common_mistakes(self):
        for source in ('say "oops', "print 1", "say 1 / 0", 'say 5 - "a"',
                       "if yes\nsay 1", "otherwise", "remember say as 1",
                       "how to loop\n    loop\nloop", "say 1 2", "say"):
            with self.subTest(source=source):
                self.problem(source)


if __name__ == "__main__":
    unittest.main()
