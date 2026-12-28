"""The AI helper: turns loose English into Plain, and explains problems.

The AI only writes and explains. It never runs anything. You see every line first.
"""
import difflib
import json
import os
import re

import plain
from plain_packages.base import PlainError

MODEL = "claude-opus-5-6"
HERE = os.path.dirname(os.path.abspath(__file__))

SETUP = ("The AI helper needs your own Claude Console sign-in or API key, and each use "
         "costs a little money. See 'The AI helper' in README.md.")

WRITE_RULES = """You help a beginner write programs in Plain, a small language.
Plain is not Python. Use only the sentences in the guide below. Never invent a sentence.
Indent with 4 spaces. Put all 'use' lines at the very top.
If a program is given, return the whole program with the change made, and keep the rest as it was.
If Plain cannot do what is asked, set "possible" to false, leave "program" empty and say why.
In "note", say in one or two short sentences of easy English what you wrote.

THE GUIDE
"""

WHY_RULES = """You help a beginner who wrote a program in Plain, a small language.
Plain is not Python. Use only the sentences in the guide below. Never invent a sentence.
In easy English, say in under 120 words what went wrong and show the corrected line or lines.

THE GUIDE
"""

SHAPE = {
    "type": "object",
    "properties": {
        "possible": {"type": "boolean"},
        "program": {"type": "string"},
        "note": {"type": "string"},
    },
    "required": ["possible", "program", "note"],
    "additionalProperties": False,
}


def guide():
    return plain.read_file(os.path.join(HERE, "README.md"))


def ask_ai(rules, message, shape=None):
    """Send one message to Claude and return the words that come back."""
    try:
        import anthropic
    except ImportError:
        raise PlainError("The AI helper needs one extra piece. Run: pip install anthropic")

    options = {"effort": "medium"}
    if shape:
        options["format"] = {"type": "json_schema", "schema": shape}
    try:
        response = anthropic.Anthropic().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=rules + guide(),
            messages=[{"role": "user", "content": message}],
            output_config=options,
            # If the first model declines, let another one try.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise PlainError("The AI service did not accept your sign-in. " + SETUP)
    except anthropic.RateLimitError:
        raise PlainError("The AI service is busy. Try again in a minute.")
    except anthropic.APIStatusError as error:
        raise PlainError(f"The AI service said no: {error.message}")
    except anthropic.APIConnectionError:
        raise PlainError("I could not reach the AI service. Check your internet.")
    except anthropic.AnthropicError:
        # What is left is a sign-in that is missing or broken.
        raise PlainError(SETUP)
    except TypeError as error:
        # The library raises this one when there is no sign-in at all.
        if "authentication" not in str(error):
            raise
        raise PlainError(SETUP)

    if response.stop_reason != "end_turn":
        raise PlainError("The AI did not finish its answer. Try asking in other words.")
    return "".join(block.text for block in response.content if block.type == "text")


def clean(text):
    """Keep an answer from changing the screen in hidden ways."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", text)


def problem_in(source, folder):
    """Read the program without running it. Return what is wrong, or None."""
    try:
        plain.Program(source, folder)
    except PlainError as error:
        where = f"line {error.line}: " if error.line else ""
        return where + error.message
    return None


def suggest(request, before, folder, ai):
    message = f"What I want: {request}"
    if before.strip():
        message += f"\n\nMy program now:\n{before}"
    for attempt in (1, 2):
        try:
            answer = json.loads(ai(WRITE_RULES, message, SHAPE))
        except ValueError:
            raise PlainError("The AI's answer was not readable. Try again.")
        if not answer["possible"]:
            return None, clean(answer["note"])
        source = clean(answer["program"]).strip("\n") + "\n"
        problem = problem_in(source, folder)
        if not problem:
            return source, clean(answer["note"])
        message += (f"\n\nYou wrote this:\n{source}\nPlain could not read it, {problem}. "
                    "Please correct it.")
    raise PlainError(f"The AI could not write lines that Plain understands ({problem}). "
                     "Try asking for something smaller.")


def show_lines(before, after):
    """Print the program, marking with + and - what is different."""
    if not before.strip():
        for line in after.splitlines():
            print("    " + line)
        return
    for line in difflib.ndiff(before.splitlines(), after.splitlines()):
        if not line.startswith("?"):
            print("  " + line)


def write(request, path=None, ai=ask_ai):
    if path and not path.endswith(".plain"):
        raise PlainError("The file name must end with .plain")
    folder = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    before = plain.read_file(path) if path and os.path.exists(path) else ""

    print("Asking the AI. Your request" + (" and program are" if before else " is")
          + " sent to Anthropic.")
    source, note = suggest(request, before, folder, ai)
    print()
    if source is None:
        print(note)
        return
    show_lines(before, source)
    print("\n" + note)

    used = {word.strip() for line in source.splitlines() if line.startswith("use ")
            for word in line[4:].split(",")}
    if used - set(plain.PACKAGES):
        print("It uses packages you installed. Their actions may read or save files.")
    if "files" in used:
        print("Careful: it can read and save files.")
    if not path:
        print("\nTo save it next time, add a file name at the end of the command.")
        return

    try:
        reply = input(f"\nSave this to {path}? (yes/no) ").strip().lower()
    except EOFError:
        reply = ""
    if reply not in ("yes", "y"):
        print("Nothing was changed.")
        return
    if before:
        with open(path + ".before", "w", encoding="utf-8") as file:
            file.write(before)
        print(f"Your old program is kept in {path}.before")
    with open(path, "w", encoding="utf-8") as file:
        file.write(source)
    print(f"Saved. Nothing has run yet. To run it: python plain.py {path}")


def why(path, ai=ask_ai):
    """Run a program, and if it goes wrong, explain the problem."""
    source = plain.read_file(path)
    try:
        plain.run(source, os.path.dirname(os.path.abspath(path)))
    except PlainError as error:
        where = f" on line {error.line}" if error.line else ""
        print(f"Problem{where}: {error.message}")
        print("\nAsking the AI. Your program is sent to Anthropic.\n")
        numbered = "\n".join(f"{n}: {line}" for n, line in enumerate(source.splitlines(), 1))
        print(clean(ai(WHY_RULES, f"My program:\n{numbered}\n\nThe problem{where}: "
                                  f"{error.message}")))
        return
    print("\nNothing went wrong.")
