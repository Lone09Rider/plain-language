"""Plain: a small programming language written in simple English.

Run a program:    python plain.py examples/hello.plain
Make a package:   python plain.py new greetings
Get a package:    python plain.py install friend/greetings.plain
See packages:     python plain.py packages
Ask the AI:       python plain.py write "greet me by name" hi.plain
Explain a fault:  python plain.py why hi.plain
Make an .exe:     python plain.py build hi.plain
"""
import os
import re
import sys
from collections import ChainMap

from plain_packages import PACKAGES, collect, timing, web
from plain_packages.base import PlainError, Thing, a, is_number, show, to_value


# ---------------------------------------------------------------- expressions

TOKEN = re.compile(r"""\s*(?:("[^"]*")|(\d+(?:\.\d+)?)|([A-Za-z_]\w*)|('s\b|[-+*/(),])|(\S))""")

COMPARISONS = [
    (("is", "not"), lambda a, b: a != b),
    (("is", "more", "than"), lambda a, b: a > b),
    (("is", "less", "than"), lambda a, b: a < b),
    (("is", "at", "least"), lambda a, b: a >= b),
    (("is", "at", "most"), lambda a, b: a <= b),
    (("is",), lambda a, b: a == b),
]

WORDS = {"and", "or", "not", "is", "plus", "minus", "times", "divided", "by", "yes", "no",
         "remainder", "between"}


SENTENCES = collect("SENTENCES")
PREFIX = collect("PREFIX")
POSTFIX = collect("POSTFIX")
PACKAGE_COMPARISONS = collect("COMPARISONS")
QUESTIONS = collect("QUESTIONS")


def tokenize(text, line):
    tokens = []
    for string, number, word, symbol, bad in TOKEN.findall(text.rstrip()):
        if string:
            tokens.append(("text", string[1:-1]))
        elif number:
            tokens.append(("number", float(number) if "." in number else int(number)))
        elif word:
            tokens.append(("word", word))
        elif symbol:
            tokens.append(("symbol", symbol))
        elif bad == '"':
            raise PlainError('A text is missing its closing quote (").', line)
        else:
            raise PlainError(f"I don't understand the symbol {bad}", line)
    return tokens


def add(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return show(a) + show(b)
    return a + b


class Parser:
    """Turns the words of one expression into a function of the variables."""

    def __init__(self, text, line, used=frozenset(), folder="."):
        self.used = used
        self.folder = folder
        self.tokens = tokenize(text, line)
        self.position = 0
        self.line = line
        if not self.tokens:
            raise PlainError("Something is missing at the end of this line.", line)

    def phrase(self, table):
        """If package words come next, take them and return their builder."""
        for words, builders in table.items():
            if self.take(*words):
                for name, builder in builders.items():
                    if name in self.used:
                        return builder
                raise PlainError(f"To use '{' '.join(words)}', add this line at the top: "
                                 f"use {next(iter(builders))}", self.line)
        return None

    def peek(self, offset=0):
        i = self.position + offset
        return self.tokens[i] if i < len(self.tokens) else (None, None)

    def take(self, *words):
        """Consume the given words or symbols if they come next."""
        for offset, word in enumerate(words):
            kind, value = self.peek(offset)
            if kind not in ("word", "symbol") or value != word:
                return False
        self.position += len(words)
        return True

    def whole(self):
        result = self.either()
        self.finish()
        return result

    def several(self):
        """Values separated by commas."""
        results = [self.either()]
        while self.take(","):
            results.append(self.either())
        self.finish()
        return results

    def finish(self):
        if self.position < len(self.tokens):
            extra = self.tokens[self.position][1]
            raise PlainError(f"I did not expect '{extra}' here.", self.line)

    def either(self):
        left = self.both()
        while self.take("or"):
            left = (lambda a, b: lambda v: bool(a(v)) or bool(b(v)))(left, self.both())
        return left

    def both(self):
        left = self.negation()
        while self.take("and"):
            left = (lambda a, b: lambda v: bool(a(v)) and bool(b(v)))(left, self.negation())
        return left

    def negation(self):
        if self.take("not"):
            inner = self.negation()
            return lambda v: not inner(v)
        return self.comparison()

    def kind_question(self, left):
        """is a number, is a text, is a list, is a table, is a Dog"""
        if self.peek() != ("word", "is"):
            return None
        negated = self.peek(1) == ("word", "not")
        skip = 2 if negated else 1
        kind, name = self.peek(skip + 1)
        if self.peek(skip)[1] not in ("a", "an") or kind != "word" or name in WORDS:
            return None
        self.position += skip + 2
        return lambda v: is_a(left(v), name) != negated

    def between(self, left, negated):
        low = self.sum()
        if not self.take("and"):
            raise PlainError("Write it like this: age is between 13 and 19", self.line)
        high = self.sum()
        above = self.binary(lambda x, end: x >= end, lambda v: v[0], lambda v: v[1])
        below = self.binary(lambda x, end: x <= end, lambda v: v[0], lambda v: v[2])

        def inside(variables):
            values = left(variables), low(variables), high(variables)
            return above(values) and below(values)

        return (lambda v: not inside(v)) if negated else inside

    def comparison(self):
        left = self.sum()
        question = self.kind_question(left)
        if question:
            return question
        if self.take("is", "between"):
            return self.between(left, False)
        if self.take("is", "not", "between"):
            return self.between(left, True)
        for words, operation in COMPARISONS:
            if self.take(*words):
                return self.binary(operation, left, self.sum())
        compare = self.phrase(PACKAGE_COMPARISONS)
        if compare:
            return compare(left, self.sum(), self.line)
        question = self.phrase(QUESTIONS)
        if question:
            return question(left, self.line, self.folder)
        return left

    def sum(self):
        left = self.product()
        while True:
            if self.take("+") or self.take("plus"):
                left = self.binary(add, left, self.product())
            elif self.take("-") or self.take("minus"):
                left = self.binary(lambda a, b: a - b, left, self.product())
            else:
                return left

    def value(self):
        """One value with any words that follow it, like: name in capitals"""
        result = self.single()
        while True:
            build = self.phrase(POSTFIX)
            if not build:
                return result
            result = build(self, result)

    def product(self):
        left = self.value()
        while True:
            if self.take("*") or self.take("times"):
                left = self.binary(self.multiply, left, self.value())
            elif self.take("/") or self.take("divided", "by"):
                left = self.binary(lambda a, b: a / b, left, self.value())
            elif self.take("remainder"):
                left = self.binary(remainder, left, self.value())
            else:
                return left

    @staticmethod
    def multiply(a, b):
        if isinstance(a, str) or isinstance(b, str):
            raise TypeError
        return a * b

    def binary(self, operation, left, right):
        line = self.line

        def run(variables):
            a, b = left(variables), right(variables)
            try:
                return operation(a, b)
            except ZeroDivisionError:
                raise PlainError("You cannot divide by zero.", line)
            except TypeError:
                raise PlainError(
                    f'I cannot do that with "{show(a)}" and "{show(b)}". '
                    "These two kinds of value do not work together.", line)

        return run

    def field_name(self):
        kind, name = self.peek()
        if kind != "word":
            raise PlainError("Say which part you mean, like: pet's name", self.line)
        self.position += 1
        return name

    def field(self, source, name):
        line = self.line

        def run(variables):
            return find_field(source(variables), name, line).fields[name]

        return run

    def me(self):
        line = self.line

        def run(variables):
            if "me" not in variables:
                raise PlainError("'me' and 'my' only work inside an action of a kind.", line)
            return variables["me"]

        return run

    def single(self):
        result = self.atom()
        while self.take("'s"):
            result = self.field(result, self.field_name())
        return result

    def atom(self):
        if self.take("my"):
            return self.field(self.me(), self.field_name())
        if self.take("me"):
            return self.me()
        build = self.phrase(PREFIX)
        if build:
            return build(self)
        kind, value = self.peek()
        self.position += 1
        if kind in ("text", "number"):
            return lambda v: value
        if (kind, value) == ("symbol", "-"):
            return self.binary(lambda a, b: a - b, lambda v: 0, self.single())
        if (kind, value) == ("symbol", "("):
            inner = self.either()
            if not self.take(")"):
                raise PlainError("A closing bracket ) is missing.", self.line)
            return inner
        if kind == "word" and value in ("yes", "no"):
            return lambda v: value == "yes"
        if kind == "word" and value not in WORDS:
            line, used = self.line, self.used

            def read(variables):
                if value == "today" and value not in variables and "time" in used:
                    return timing.today()
                if value not in variables:
                    raise PlainError(
                        f"I don't know what '{value}' is. If you meant the word itself, "
                        f'put it in quotes: "{value}"', line)
                return variables[value]

            return read
        raise PlainError("A value is missing or in the wrong place.", self.line)


# ----------------------------------------------------------------- statements

NAME = r"([A-Za-z_]\w*)"
RESERVED = WORDS | {"say", "ask", "remember", "change", "if", "otherwise",
                    "repeat", "how", "use", "note", "give", "my", "me"}

# Packages written in Plain are looked for beside the program, then here.
LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "packages")


class GiveBack(PlainError):
    """Carries the answer of an action back to the line that asked for it."""

    def __init__(self, value, line):
        super().__init__("'give back' only works inside 'how to'.", line)
        self.value = value


class Stop(PlainError):
    """Leaves the loop."""


class Skip(PlainError):
    """Goes on to the next round of the loop."""


SIGNALS = (GiveBack, Stop, Skip)


class Kind:
    """A description of a sort of thing: what it has and what it can do."""

    def __init__(self, name, parent_name, home, line):
        self.name, self.parent_name, self.home, self.line = name, parent_name, home, line
        self.parent = None
        self.has = []      # (name, starting value or None)
        self.actions = {}  # name -> (parameter names, body)

    def family(self):
        """The oldest parent first, this kind last."""
        return (self.parent.family() if self.parent else []) + [self]

    def all_has(self):
        found = {}
        for kind in self.family():
            for name, start in kind.has:
                found[name] = (start, kind.home)
        return found

    def find(self, name):
        for kind in reversed(self.family()):
            if name in kind.actions:
                return kind, kind.actions[name]
        return None


def is_a(value, word):
    if word == "number":
        return is_number(value)
    if word in ("text", "list", "table"):
        return isinstance(value, {"text": str, "list": list, "table": dict}[word])
    return isinstance(value, Thing) and any(k.name == word for k in value.kind.family())


def remainder(left, right):
    if isinstance(left, str) or isinstance(right, str):
        raise TypeError
    return left % right


def find_field(thing, name, line):
    if not isinstance(thing, Thing):
        raise PlainError(f'"{show(thing)}" has no \'{name}\'. Only things made from a kind do.',
                         line)
    if name not in thing.fields:
        raise PlainError(f"{a(thing.kind.name).capitalize()} has no '{name}'. It has: "
                         f"{', '.join(thing.fields) or 'nothing'}.", line)
    return thing


def check_name(name, line):
    if name in RESERVED:
        raise PlainError(f"'{name}' is a word Plain already uses. Pick another name.", line)
    return name


def read_lines(source):
    """Return (line number, indentation, text) for every line that does something."""
    lines = []
    for number, raw in enumerate(source.splitlines(), 1):
        raw = raw.expandtabs(4)
        text = raw.strip()
        if not text or text == "note" or text.startswith(("note ", "note:")):
            continue
        lines.append((number, len(raw) - len(raw.lstrip()), text))
    return lines


class Program:
    def __init__(self, source, folder=".", name=None, found=None, loaded=None):
        self.folder = folder           # where the program's files are read and saved
        self.name = name               # set when this is a package
        self.found = found or folder   # where to look for the packages it uses
        self.loaded = {} if loaded is None else loaded
        self.globals = {}
        self.used = set()
        self.teaching = False  # true while reading the lines of a 'how to'
        self.site = None  # the web page, if the program makes one
        self.said = None  # where 'say' goes while a web page is working
        self.loops = {}   # the current item of each 'for each'
        self.lines = read_lines(source)
        self.index = 0
        self.actions = {}  # name -> (parameter names, body, where it was written)
        self.calls = []    # (name, number of values, line)
        self.kinds = {}    # name -> Kind
        self.makes = []    # (kind name, number of values, line)
        self.loop_depth = 0
        self.method_of = None  # the Kind whose action is being read
        if name:
            self.check_package_lines()
        self.body = self.block(self.lines[0][1]) if self.lines else []
        if self.index < len(self.lines):
            raise PlainError("This line's spacing does not match any line above.",
                             self.lines[self.index][0])
        self.check_calls()

    def parser(self, text, line):
        return Parser(text, line, self.used, self.folder)

    @staticmethod
    def check_name(name, line):
        return check_name(name, line)

    def use(self, number, indent, rest):
        earlier = self.lines[:self.index - 1]
        if indent != self.lines[0][1] or not all(t.startswith("use ") for _, _, t in earlier):
            raise PlainError("Put all 'use' lines at the very top of your program.", number)
        for name in (part.strip() for part in rest.split(",")):
            if name in PACKAGES:
                self.used.add(name)
            else:
                self.borrow(name, number)

    def borrow(self, name, number):
        """Learn every action of a package written in Plain."""
        package = self.load(name, number)
        for word, action in package.actions.items():
            if action[2] is not package:
                continue  # the package only borrowed it itself
            if word in self.actions and self.actions[word][2] is not package:
                raise PlainError(f"Two packages both teach '{word}'.", number)
            self.actions[word] = action
        for word, kind in package.kinds.items():
            if kind.home is not package:
                continue
            if word in self.kinds and self.kinds[word].home is not package:
                raise PlainError(f"Two packages both teach the kind '{word}'.", number)
            self.kinds[word] = kind

    def load(self, name, number):
        if name in self.loaded:
            if self.loaded[name] is None:
                raise PlainError(f"Package '{name}' ends up using itself.", number)
            return self.loaded[name]
        path = find_package(name, self.found) if re.fullmatch(NAME, name) else None
        if not path:
            raise PlainError(f"There is no package called '{name}'. Built in: "
                             f"{', '.join(PACKAGES)}. To add one: "
                             f"python plain.py install {name}.plain", number)
        self.loaded[name] = None
        try:
            package = Program(read_file(path), self.folder, name,
                              os.path.dirname(path), self.loaded)
            package.execute(package.body, package.globals)  # its 'remember' lines
        except PlainError as error:
            raise inside_package(error, name, number)
        self.loaded[name] = package
        return package

    def check_package_lines(self):
        """A package only teaches: nothing in it runs just because you use it."""
        for number, spaces, text in self.lines:
            allowed = ("use ", "how to ", "remember ", "kind ")
            if spaces == self.lines[0][1] and not text.startswith(allowed):
                raise PlainError("A package may only have 'use', 'remember', 'how to' and "
                                 "'kind' at the left edge.", number)

    def check_calls(self):
        for name, count, line in self.calls:
            if name not in self.actions:
                raise PlainError(f"I don't know how to '{name}'.", line)
            wanted = len(self.actions[name][0])
            if count != wanted:
                raise PlainError(f"'{name}' needs {wanted} value(s), but got {count}.", line)
        self.check_kinds()

    def check_kinds(self):
        for kind in list(self.kinds.values()):
            seen, current = {kind.name}, kind
            while current.parent_name and not current.parent:
                parent = self.kinds.get(current.parent_name)
                if not parent:
                    raise PlainError(f"There is no kind called '{current.parent_name}'.",
                                     current.line)
                if parent.name in seen:
                    raise PlainError(f"'{kind.name}' cannot be its own parent.", current.line)
                seen.add(parent.name)
                current.parent = parent
                current = parent
        for name, count, line in self.makes:
            if name not in self.kinds:
                raise PlainError(f"There is no kind called '{name}'.", line)
            has = self.kinds[name].all_has()
            needed = [n for n, (start, _) in has.items() if start is None]
            if not len(needed) <= count <= len(has):
                raise PlainError(f"{a(name).capitalize()} needs {len(needed)} value(s)"
                                 f"{': ' + ', '.join(needed) if needed else ''}. "
                                 f"You gave {count}.", line)

    def block(self, indent):
        statements = []
        while self.index < len(self.lines):
            number, spaces, text = self.lines[self.index]
            if spaces < indent:
                break
            if spaces > indent:
                raise PlainError("This line is pushed in too far.", number)
            self.index += 1
            statement = self.statement(number, indent, text)
            if statement:
                statements.append(statement)
        return statements

    def inner_block(self, number, indent):
        if self.index >= len(self.lines) or self.lines[self.index][1] <= indent:
            raise PlainError("The lines that belong under this one are missing. "
                             "Push them in with 4 spaces.", number)
        return self.block(self.lines[self.index][1])

    def loop_block(self, number, indent):
        self.loop_depth += 1
        body = self.inner_block(number, indent)
        self.loop_depth -= 1
        return body

    def own_action(self, word):
        return any(t.split()[:3] == ["how", "to", word] for _, _, t in self.lines)

    def statement(self, number, indent, text):
        word, _, rest = text.partition(" ")
        rest = rest.strip()

        # A program's own action may use any of the newer words as its name.
        newer = word in ("try", "stop", "skip", "fail", "while", "choose", "when") \
            and not self.own_action(word)

        if newer and text in ("stop", "skip"):
            if not self.loop_depth:
                raise PlainError(f"'{text}' only works inside a loop.", number)
            return (text, number)

        if newer and text == "try":
            return self.attempt(number, indent)

        if newer and word == "fail":
            if not rest.startswith("with "):
                raise PlainError('Write it like this: fail with "Not enough money"', number)
            return ("fail", self.parser(rest[len("with "):], number).whole(), number)

        if newer and word == "while":
            test = self.parser(rest, number).whole()
            return ("while", test, self.loop_block(number, indent))

        if word == "count" and re.match(rf"{NAME}\s+from\s", rest):
            return self.counting(number, indent, rest)

        if newer and word == "choose":
            return self.choose(number, indent, rest)

        if newer and word == "when":
            raise PlainError("'when' only works under 'choose'.", number)

        if word == "kind":
            match = re.fullmatch(rf"{NAME}(?:\s+is\s+an?\s+{NAME})?", rest)
            if match:
                return self.new_kind(number, indent, match[1], match[2])

        if word == "make" and not self.own_action("make"):
            return self.making(number, rest)

        if word == "tell" and not self.own_action("tell"):
            return self.telling(number, rest)

        if word == "say":
            value = self.parser(rest, number).whole()
            return ("say", value)

        if word == "ask":
            match = re.fullmatch(rf"(.+?)\s+and call it\s+{NAME}", rest)
            if not match:
                raise PlainError('Write it like this: ask "Your question?" and call it answer',
                                 number)
            return ("ask", self.parser(match[1], number).whole(), check_name(match[2], number))

        if word in ("remember", "change"):
            joiner = "as" if word == "remember" else "to"
            match = re.fullmatch(rf"{NAME}\s+{joiner}\s+(.+)", rest)
            if not match and word == "change" and (rest.startswith("my ") or "'s " in rest):
                return self.changing_part(number, rest)
            if not match:
                raise PlainError(f"Write it like this: {word} score {joiner} 10", number)
            return (word, check_name(match[1], number), self.parser(match[2], number).whole(), number)

        if word == "if":
            if rest.startswith("it fails"):
                raise PlainError("'if it fails' must come right after a 'try' block.", number)
            return self.condition(number, indent, rest)

        if text.startswith("otherwise"):
            raise PlainError("'otherwise' must come right after an 'if' block.", number)

        if word == "repeat":
            if not rest.endswith(" times"):
                raise PlainError("Write it like this: repeat 3 times", number)
            count = self.parser(rest[:-len(" times")], number).whole()
            return ("repeat", count, self.loop_block(number, indent), number)

        if text.startswith("how to "):
            return self.action(number, indent, text[len("how to "):])

        if word == "use":
            return self.use(number, indent, rest)

        if word == "give":
            if not rest.startswith("back "):
                raise PlainError("Write it like this: give back total", number)
            if not self.teaching:
                raise PlainError("'give back' only works inside 'how to'.", number)
            return ("give", self.parser(rest[len("back "):], number).whole(), number)

        if word in SENTENCES:
            for name, build in SENTENCES[word].items():
                if name in self.used:
                    return build(self, number, indent, rest)
            if not self.own_action(word):
                raise PlainError(f"To use '{word}', add this line at the top: "
                                 f"use {next(iter(SENTENCES[word]))}", number)

        if not re.fullmatch(NAME, word):
            raise PlainError("I don't understand this line.", number)
        result = None
        match = re.fullmatch(rf"(?:(.*?)\s+)?and call it\s+{NAME}", rest)
        if match:
            rest, result = match[1] or "", check_name(match[2], number)
        values = self.parser(rest, number).several() if rest else []
        self.calls.append((word, len(values), number))
        return ("call", word, values, number, self.actions, result)

    def condition(self, number, indent, rest):
        test = self.parser(rest, number).whole()
        then = self.inner_block(number, indent)
        other = []
        if self.index < len(self.lines):
            next_number, spaces, text = self.lines[self.index]
            if spaces == indent and text == "otherwise":
                self.index += 1
                other = self.inner_block(next_number, indent)
            elif spaces == indent and text.startswith("otherwise if "):
                self.index += 1
                other = [self.condition(next_number, indent, text[len("otherwise if "):])]
        return ("if", test, then, other)

    def attempt(self, number, indent):
        body = self.inner_block(number, indent)
        if self.index < len(self.lines):
            line, spaces, text = self.lines[self.index]
            match = re.fullmatch(rf"if it fails(?:\s+and call it\s+{NAME})?", text)
            if spaces == indent and match:
                self.index += 1
                name = check_name(match[1], line) if match[1] else None
                return ("try", body, name, self.inner_block(line, indent))
        raise PlainError("After a 'try' block, write 'if it fails'.", number)

    def counting(self, number, indent, rest):
        name, _, tail = rest.partition(" ")
        check_name(name, number)
        parser = self.parser(tail.strip()[len("from "):], number)
        first = parser.either()
        if not parser.take("to"):
            raise PlainError("Write it like this: count i from 1 to 10", number)
        last = parser.either()
        step = parser.either() if parser.take("by") else (lambda v: 1)
        parser.finish()
        return ("count", name, first, last, step, self.loop_block(number, indent), number)

    def choose(self, number, indent, rest):
        value = self.parser(rest, number).whole()
        ways, other = [], []
        inner = self.lines[self.index][1] if self.index < len(self.lines) else indent
        while inner > indent and self.index < len(self.lines) and self.lines[self.index][1] == inner:
            line, _, text = self.lines[self.index]
            self.index += 1
            if text.startswith("when "):
                choices = self.parser(text[len("when "):], line).several()
                ways.append((choices, self.inner_block(line, inner)))
            elif text == "otherwise" and ways:
                other = self.inner_block(line, inner)
                break
            else:
                raise PlainError("Under 'choose', write 'when ...' lines, and 'otherwise' "
                                 "last if you want it.", line)
        if not ways:
            raise PlainError("Under 'choose', write 'when ...' lines, pushed in by 4 spaces.",
                             number)
        return ("choose", value, ways, other)

    def new_kind(self, number, indent, name, parent):
        if indent != self.lines[0][1]:
            raise PlainError("'kind' must start at the left edge.", number)
        check_name(name, number)
        if name in ("number", "text", "list", "table") or name in self.kinds:
            raise PlainError(f"There is already a kind called '{name}'.", number)
        kind = self.kinds[name] = Kind(name, parent, self, number)
        deeper = self.index < len(self.lines) and self.lines[self.index][1] > indent
        if not deeper:
            if not parent:
                raise PlainError("Under a kind, write its 'has' and 'how to' lines, pushed in "
                                 "by 4 spaces.", number)
            return None
        inner = self.lines[self.index][1]
        while self.index < len(self.lines) and self.lines[self.index][1] > indent:
            line, spaces, text = self.lines[self.index]
            if spaces != inner:
                raise PlainError("This line's spacing does not match the lines above.", line)
            self.index += 1
            if text.startswith("has "):
                self.has_line(kind, line, text[len("has "):])
            elif text.startswith("how to "):
                word, parameters = self.header(line, text[len("how to "):])
                if word in kind.actions:
                    raise PlainError(f"You already taught {a(name)} how to '{word}'.", line)
                self.teaching, self.method_of = True, kind
                loops, self.loop_depth = self.loop_depth, 0
                kind.actions[word] = (parameters, self.inner_block(line, inner))
                self.teaching, self.method_of, self.loop_depth = False, None, loops
            else:
                raise PlainError("Inside a kind, write only 'has' and 'how to' lines.", line)
        return None

    def has_line(self, kind, number, rest):
        match = re.fullmatch(rf"{NAME}\s+as\s+(.+)", rest)
        if match:
            names, start = [match[1]], self.parser(match[2], number).whole()
        else:
            names, start = [n.strip() for n in rest.split(",")], None
        for name in names:
            if not re.fullmatch(NAME, name):
                raise PlainError("Write it like this: has name, age", number)
            check_name(name, number)
            if any(name == known for known, _ in kind.has):
                raise PlainError(f"'{name}' is listed twice.", number)
            kind.has.append((name, start))

    def making(self, number, rest):
        match = re.fullmatch(rf"{NAME}(?:\s+(.*?))??\s+and call it\s+{NAME}", rest)
        if not match:
            raise PlainError('Write it like this: make Dog "Tommy" and call it pet', number)
        values = self.parser(match[2], number).several() if match[2] else []
        self.makes.append((match[1], len(values), number))
        return ("make", match[1], values, check_name(match[3], number), self.kinds, number)

    def telling(self, number, rest):
        result = None
        match = re.fullmatch(rf"(.*?)\s+and call it\s+{NAME}", rest)
        if match:
            rest, result = match[1], check_name(match[2], number)
        parent = re.match(r"parent\s+to\s", rest)
        parser = self.parser(rest, number)
        if parent:
            if not (self.method_of and self.method_of.parent_name):
                raise PlainError("'tell parent' only works inside a kind that has a parent.",
                                 number)
            parser.position += 1
            target = None
        else:
            target = parser.either()
        if not parser.take("to"):
            raise PlainError("Write it like this: tell pet to speak", number)
        name = parser.field_name()
        values = parser.several() if parser.position < len(parser.tokens) else []
        return ("tell", target, name, values, result, number)

    def changing_part(self, number, rest):
        parser = self.parser(rest, number)
        if parser.take("my"):
            thing, part = parser.me(), parser.field_name()
        else:
            thing = parser.atom()
            if not parser.take("'s"):
                raise PlainError("Write it like this: change pet's age to 4", number)
            part = parser.field_name()
        while parser.take("'s"):
            thing, part = parser.field(thing, part), parser.field_name()
        if not parser.take("to"):
            raise PlainError("Write it like this: change pet's age to 4", number)
        return ("set", thing, part, parser.whole(), number)

    def header(self, number, header):
        """The name and the value names of a 'how to' line."""
        match = re.fullmatch(rf"{NAME}(?:\s+(.+))?", header)
        if not match:
            raise PlainError("Write it like this: how to greet someone", number)
        name = check_name(match[1], number)
        parameters = [p.strip() for p in match[2].split(",")] if match[2] else []
        for parameter in parameters:
            if not re.fullmatch(NAME, parameter):
                raise PlainError("Separate the names with commas: how to introduce name, city",
                                 number)
            check_name(parameter, number)
        return name, parameters

    def action(self, number, indent, header):
        if indent != self.lines[0][1]:
            raise PlainError("'how to' must start at the left edge.", number)
        name, parameters = self.header(number, header)
        if self.used & set(SENTENCES.get(name, ())):
            raise PlainError(f"'{name}' is already used by a package. Pick another name.", number)
        if name in self.actions:
            owner = self.actions[name][2]
            if owner is not self:
                raise PlainError(f"Package '{owner.name}' already teaches '{name}'. "
                                 "Pick another name.", number)
            raise PlainError(f"You already taught me how to '{name}'.", number)
        self.teaching = True
        loops, self.loop_depth = self.loop_depth, 0
        self.actions[name] = (parameters, self.inner_block(number, indent), self)
        self.teaching, self.loop_depth = False, loops
        return None

    # ------------------------------------------------------------- running

    def run(self):
        self.execute(self.body, self.globals)

    def execute(self, statements, variables):
        for statement in statements:
            kind = statement[0]
            if kind == "say":
                self.say(show(statement[1](variables)))
            elif kind == "ask":
                if self.said is not None:
                    raise PlainError("A web page cannot use 'ask'. Use: "
                                     'input "Your name" and call it name')
                variables[statement[2]] = self.ask(show(statement[1](variables)))
            elif kind == "remember":
                variables[statement[1]] = copy(statement[2](variables))
            elif kind == "change":
                self.change(statement, variables)
            elif kind == "if":
                self.execute(statement[2] if statement[1](variables) else statement[3],
                             variables)
            elif kind == "repeat":
                count = statement[1](variables)
                if not isinstance(count, int) or count < 0:
                    raise PlainError("'repeat' needs a whole number, like 3.", statement[3])
                for _ in range(count):
                    if not self.round(statement[2], variables):
                        break
            elif kind == "give":
                raise GiveBack(copy(statement[1](variables)), statement[2])
            elif kind == "do":
                statement[1](self, variables)
            elif kind == "call":
                self.call(statement, variables)
            elif kind == "while":
                while statement[1](variables):
                    if not self.round(statement[2], variables):
                        break
            elif kind == "count":
                self.count(statement, variables)
            elif kind == "stop":
                raise Stop("'stop' only works inside a loop.", statement[1])
            elif kind == "skip":
                raise Skip("'skip' only works inside a loop.", statement[1])
            elif kind == "choose":
                value = statement[1](variables)
                for choices, body in statement[2]:
                    if any(value == choice(variables) for choice in choices):
                        self.execute(body, variables)
                        break
                else:
                    self.execute(statement[3], variables)
            elif kind == "try":
                try:
                    self.execute(statement[1], variables)
                except SIGNALS:
                    raise
                except PlainError as error:
                    if statement[2]:
                        variables[statement[2]] = error.message
                    self.execute(statement[3], variables)
            elif kind == "fail":
                raise PlainError(show(statement[1](variables)), statement[2])
            elif kind == "make":
                self.make(statement, variables)
            elif kind == "tell":
                self.tell(statement, variables)
            elif kind == "set":
                _, thing, part, value, line = statement
                find_field(thing(variables), part, line).fields[part] = copy(value(variables))

    def round(self, body, variables):
        """One turn of a loop. False means: leave the loop."""
        try:
            self.execute(body, variables)
        except Skip:
            pass
        except Stop:
            return False
        return True

    def count(self, statement, variables):
        _, name, first, last, step, body, line = statement
        numbers = first(variables), last(variables), step(variables)
        if not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
            raise PlainError("'count' needs whole numbers.", line)
        start, end, size = numbers
        if size <= 0:
            raise PlainError("The number after 'by' must be more than 0.", line)
        way = 1 if end >= start else -1  # count down when the first number is bigger
        for number in range(start, end + way, size * way):
            variables[name] = self.loops[name] = number
            if not self.round(body, variables):
                break
        self.loops.pop(name, None)

    def make(self, statement, variables):
        _, name, values, result, kinds, line = statement
        kind = kinds[name]
        has = kind.all_has()
        order = sorted(has, key=lambda part: has[part][0] is not None)  # needed ones first
        given = dict(zip(order, (copy(value(variables)) for value in values)))
        thing = Thing(kind)
        for part, (start, home) in has.items():
            thing.fields[part] = given[part] if part in given else copy(start(home.globals))
        variables[result] = thing

    def say(self, words):
        if self.said is None:
            print(words, flush=True)
        else:
            self.said.append(words)

    def change(self, statement, variables):
        _, name, value, line = statement
        if name not in variables:
            raise PlainError(f"I don't know '{name}' yet. Use 'remember' first.", line)
        new = copy(value(variables))
        # Inside an action, change the outside value if the action has none of its own.
        if isinstance(variables, ChainMap) and name not in variables.maps[0]:
            variables = variables.maps[-1]
        variables[name] = new

    def call(self, statement, variables):
        _, name, values, line, actions, result = statement
        parameters, body, home = actions[name]
        inside = ChainMap({}, home.globals)  # own values first, then outside ones
        for parameter, value in zip(parameters, values):
            inside[parameter] = value(variables)
        self.perform(name, body, home, inside, line, result, variables)

    def tell(self, statement, variables):
        _, target, name, values, result, line = statement
        if target is None:  # tell parent to ...
            thing, start = variables["me"], variables[" kind"].parent
        else:
            thing = target(variables)
            if not isinstance(thing, Thing):
                raise PlainError(f'I can only tell a thing made from a kind, not "{show(thing)}".',
                                 line)
            start = thing.kind
        found = start.find(name)
        if not found:
            raise PlainError(f"{a(start.name).capitalize()} does not know how to '{name}'.", line)
        kind, (parameters, body) = found
        if len(values) != len(parameters):
            raise PlainError(f"'{name}' needs {len(parameters)} value(s), "
                             f"but got {len(values)}.", line)
        inside = ChainMap({"me": thing, " kind": kind}, kind.home.globals)
        for parameter, value in zip(parameters, values):
            inside[parameter] = value(variables)
        self.perform(name, body, kind.home, inside, line, result, variables)

    def perform(self, name, body, home, inside, line, result, variables):
        answer = None
        try:
            self.execute(body, inside)
        except GiveBack as given:
            answer = given.value
        except PlainError as error:
            raise inside_package(error, home.name, line) if home.name else error
        except RecursionError:
            raise PlainError(f"'{name}' keeps calling itself and never stops.", line)
        if result:
            if answer is None:
                raise PlainError(f"'{name}' did not give anything back.", line)
            variables[result] = answer

    @staticmethod
    def ask(question):
        try:
            answer = input(question + " ").strip()
        except EOFError:
            raise PlainError("I asked a question but got no answer.")
        return to_value(answer)


def copy(value):
    """Remembering a list makes a new list, not a second name for the old one."""
    return list(value) if isinstance(value, list) else value


def inside_package(error, name, line):
    """Point at the line in your program, and say where in the package it went wrong."""
    where = f", line {error.line}" if error.line else ""
    return PlainError(f"(in package '{name}'{where}) {error.message}", line)


def find_package(name, folder):
    for place in (folder, os.path.join(folder, "packages"), LIBRARY):
        path = os.path.join(place, name + ".plain")
        # A package found beside itself must be a package, not any program.
        if os.path.isfile(path) and (place != folder or os.path.basename(folder) == "packages"):
            return path
    return None


def read_file(path):
    try:
        with open(path, encoding="utf-8-sig") as file:
            return file.read()
    except (OSError, UnicodeDecodeError) as problem:
        raise PlainError(f"I cannot open {path}: {problem}")


def run(source, folder="."):
    program = Program(source, folder)
    program.run()
    return program


def run_file(path, open_browser):
    program = run(read_file(path), os.path.dirname(os.path.abspath(path)))
    if program.site:
        web.serve(program.site, open_browser)


def main(arguments):
    open_browser = "--no-browser" not in arguments
    replace = "--replace" in arguments
    arguments = [a for a in arguments if a not in ("--no-browser", "--replace")]
    try:
        if arguments[:1] == ["install"] and len(arguments) == 2:
            manage.install(arguments[1], replace)
        elif arguments[:1] == ["new"] and len(arguments) == 2:
            manage.new(arguments[1])
        elif arguments == ["packages"]:
            manage.show_all()
        elif arguments[:1] == ["write"] and len(arguments) in (2, 3):
            helper.write(*arguments[1:])
        elif arguments[:1] == ["why"] and len(arguments) == 2:
            helper.why(arguments[1])
        elif arguments[:1] == ["build"] and len(arguments) == 2:
            print(f"Built {compiler.build(arguments[1])}")
        elif len(arguments) == 1:
            run_file(arguments[0], open_browser)
        else:
            print(__doc__.strip())
            return 2
    except PlainError as error:
        where = f" on line {error.line}" if error.line else ""
        print(f"Problem{where}: {error.message}")
        return 1
    except OSError as problem:
        print(f"Problem: {problem}")
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 1
    return 0


if __name__ == "__main__":
    # One copy of this file only, so that plain_manage sees the same classes.
    sys.modules["plain"] = sys.modules["__main__"]
    import plain_compiler as compiler
    import plain_helper as helper
    import plain_manage as manage
    sys.exit(main(sys.argv[1:]))
else:
    import plain_compiler as compiler
    import plain_helper as helper
    import plain_manage as manage
