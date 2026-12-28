"""The AI is replaced by a pretend one here, so no test goes online."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plain
import plain_helper
from plain_packages.base import PlainError


def pretend(*answers):
    """An AI that gives these answers in turn and remembers what it was asked."""
    waiting = list(answers)

    def ai(rules, message, shape=None):
        ai.messages.append(message)
        answer = waiting.pop(0)
        return json.dumps(answer) if isinstance(answer, dict) else answer

    ai.messages = []
    return ai


def lines(program, possible=True):
    return {"possible": possible, "program": program, "note": "Here it is."}


def quietly(action, typed=""):
    output = io.StringIO()
    with contextlib.redirect_stdout(output), mock.patch("builtins.input", return_value=typed):
        action()
    return output.getvalue()


class HelperTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "hi.plain")

    def read(self, path=None):
        with open(path or self.path, encoding="utf-8") as file:
            return file.read()

    def test_saves_only_after_yes(self):
        ai = pretend(lines('say "Hi"'))
        shown = quietly(lambda: plain_helper.write("greet", self.path, ai), typed="no")
        self.assertIn('say "Hi"', shown)
        self.assertFalse(os.path.exists(self.path))

        ai = pretend(lines('say "Hi"'))
        shown = quietly(lambda: plain_helper.write("greet", self.path, ai), typed="yes")
        self.assertEqual(self.read(), 'say "Hi"\n')
        self.assertNotIn("\nHi\n", shown)  # saved, not run

    def test_changing_a_program_keeps_the_old_one(self):
        with open(self.path, "w", encoding="utf-8") as file:
            file.write('say "Hi"\n')
        ai = pretend(lines('say "Hello"'))
        shown = quietly(lambda: plain_helper.write("say hello", self.path, ai), typed="yes")
        self.assertIn('- say "Hi"', shown)
        self.assertIn('+ say "Hello"', shown)
        self.assertEqual(self.read(self.path + ".before"), 'say "Hi"\n')
        self.assertIn('say "Hi"', ai.messages[0])

    def test_wrong_lines_are_sent_back_once(self):
        ai = pretend(lines('print("Hi")'), lines('say "Hi"'))
        quietly(lambda: plain_helper.write("greet", self.path, ai), typed="yes")
        self.assertIn("could not read it", ai.messages[1])
        self.assertEqual(self.read(), 'say "Hi"\n')

        ai = pretend(lines('print("Hi")'), lines('print("Hi")'))
        with self.assertRaises(PlainError):
            quietly(lambda: plain_helper.write("greet", None, ai))

    def test_says_when_plain_cannot_do_it(self):
        ai = pretend(lines("", possible=False))
        quietly(lambda: plain_helper.write("make a phone app", self.path, ai), typed="yes")
        self.assertFalse(os.path.exists(self.path))

    def test_why_explains_only_when_something_goes_wrong(self):
        with open(self.path, "w", encoding="utf-8") as file:
            file.write("say Hello\n")
        ai = pretend("Put quotes around Hello.")
        shown = quietly(lambda: plain_helper.why(self.path, ai))
        self.assertIn("Problem on line 1", shown)
        self.assertIn("Put quotes", shown)
        self.assertIn("1: say Hello", ai.messages[0])

        with open(self.path, "w", encoding="utf-8") as file:
            file.write('say "Hello"\n')
        ai = pretend()
        self.assertIn("Nothing went wrong", quietly(lambda: plain_helper.why(self.path, ai)))
        self.assertEqual(ai.messages, [])

    def test_no_sign_in_gives_a_friendly_message(self):
        import anthropic
        for problem in (anthropic.AnthropicError("no config file"),
                        TypeError("Could not resolve authentication method.")):
            with mock.patch("anthropic.Anthropic", side_effect=problem):
                with self.assertRaises(PlainError) as caught:
                    plain_helper.ask_ai("rules", "hello")
            self.assertIn("sign-in", caught.exception.message)

    def test_hidden_screen_codes_are_removed(self):
        self.assertEqual(plain_helper.clean("a\x1b[2Jb\n"), "a[2Jb\n")


if __name__ == "__main__":
    unittest.main()
