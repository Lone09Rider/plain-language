"""Turns a Plain program into machine code and makes a Windows .exe.

It knows numbers, text, yes/no, say, ask, remember, change, if, otherwise,
repeat, while, count, stop, skip, choose, how to, try, fail with, kinds and the
'list' package. Other packages still run with: python plain.py

A value is kept as three things: what kind it is, its number and its text.
The small functions that work on values are written first, then the program.
"""
import os
import platform
import re

import plain
import plain_linker
from plain_compiler_lists import LIST, TABLE, Lists
from plain_packages.base import PlainError, a

# The kinds of value. NOTHING is a name that has no value yet.
# BIG is a typed answer with too many digits to do maths with.
# A THING is made from a kind; its "text" points at its parts.
NOTHING, WHOLE, DECIMAL, ANSWER, TEXT, BIG, THING = range(7)

LIMIT = 1e15       # beyond this, machine numbers stop being exact
DEEPEST = 1000     # how many actions may be running inside each other
TYPED = 16000      # the longest answer that can be typed
TRIES = 4096       # how many 'try' blocks may be running inside each other

COMPARE = [(("is", "not"), "!="), (("is", "more", "than"), ">"),
           (("is", "less", "than"), "<"), (("is", "at", "least"), ">="),
           (("is", "at", "most"), "<="), (("is",), "==")]

TOO_BIG = "This number is too big for a built program."


def not_yet(what, line):
    return PlainError(f"The compiler cannot build {what} yet. "
                      "Run this program with: python plain.py", line)


class Builder(Lists):
    """Writes the low-level instructions (LLVM) for one program."""

    key_kinds = (WHOLE, DECIMAL, TEXT, BIG)
    number_kinds = (WHOLE, DECIMAL, ANSWER, BIG)
    whole_kinds = (WHOLE, ANSWER)
    text_kind, big_kind, too_big = TEXT, BIG, TOO_BIG

    def __init__(self, ir, kinds, used):
        self.ir = ir
        self.used = used    # the packages asked for with 'use'
        self.kinds = kinds  # name -> plain.Kind, in the order they were written
        self.module = ir.Module(name="plain")
        self.module.triple = "x86_64-pc-windows-msvc"
        self.double = ir.DoubleType()
        self.int = ir.IntType(32)
        self.bit = ir.IntType(1)
        self.byte = ir.IntType(8)
        self.wide = ir.IntType(16)
        self.size = ir.IntType(64)
        self.nothing = ir.VoidType()
        self.string = self.byte.as_pointer()
        self.value_type = ir.LiteralStructType([self.int, self.double, self.string])
        self.at = None     # where the next instruction goes
        self.texts = {}
        self.globals = {}  # name -> place in memory
        self.locals = {}   # the same, for the action being built
        self.actions = {}  # name -> function
        self.loops = []    # (where 'skip' goes, where 'stop' goes, tries), innermost last
        self.trying = 0    # how many 'try' blocks surround the line being built
        self.me = None     # the thing an action of a kind is working for
        self.kind_of_me = None  # the kind that action was written in
        self.methods = {}  # (kind name, action name) -> (function, parameters, body)
        self.own = set()   # every name the program teaches with 'how to'
        # A thing: its kind's number, its kind's name ("a Dog"), then its parts.
        self.thing_type = ir.LiteralStructType(
            [self.int, self.string, ir.ArrayType(self.value_type, 0)])
        self.write_runtime()

    # ------------------------------------------------------------- helpers

    def parser(self, text, line):
        return plain.Parser(text, line, used=self.used)

    def function(self, name, result, arguments, many=False):
        found = self.module.globals.get(name)
        if found is None:
            kind = self.ir.FunctionType(result, arguments, var_arg=many)
            found = self.ir.Function(self.module, kind, name)
        return found

    def call(self, name, result, arguments, *values):
        """Call a function that Windows provides."""
        return self.at.call(self.function(name, result, arguments), list(values))

    def run(self, name, *values):
        """Call one of the functions written below."""
        return self.at.call(self.module.globals[name], list(values))

    def define(self, name, result, arguments):
        """Start writing a function. Returns its arguments."""
        function = self.function(name, result, arguments)
        if name != "start":
            function.linkage = "internal"
        self.at = self.ir.IRBuilder(function.append_basic_block("begin"))
        return function.args

    def number(self, value):
        return self.double(float(value))

    def memory(self, name, kind):
        place = self.ir.GlobalVariable(self.module, kind, name)
        place.linkage = "internal"
        place.initializer = self.ir.Constant(kind, None)
        return place

    def text(self, words):
        """A fixed piece of text stored inside the program."""
        if words not in self.texts:
            data = bytearray(words.encode("utf-8") + b"\0")
            kind = self.ir.ArrayType(self.byte, len(data))
            place = self.memory(f"text.{len(self.texts)}", kind)
            place.global_constant = True
            place.initializer = self.ir.Constant(kind, data)
            self.texts[words] = place
        return self.at.bitcast(self.texts[words], self.string)

    def null(self, kind):
        return self.ir.Constant(kind, None)

    def make(self, kind, number=None, text=None):
        value = self.ir.Constant(self.value_type, self.ir.Undefined)
        kind = self.int(kind) if isinstance(kind, int) else kind
        value = self.at.insert_value(value, kind, 0)
        value = self.at.insert_value(value, self.number(0) if number is None else number, 1)
        return self.at.insert_value(value, self.null(self.string) if text is None else text, 2)

    def kind(self, value):
        return self.at.extract_value(value, 0)

    def num(self, value):
        return self.at.extract_value(value, 1)

    def words(self, value):
        return self.at.extract_value(value, 2)

    def is_kind(self, value, *kinds):
        found = self.bit(0)
        for kind in kinds:
            same = self.at.icmp_signed("==", self.kind(value), self.int(kind))
            found = self.at.or_(found, same)
        return found

    def both_are(self, first, second, kind):
        return self.at.and_(self.is_kind(first, kind), self.is_kind(second, kind))

    def either_is(self, first, second, *kinds):
        return self.at.or_(self.is_kind(first, *kinds), self.is_kind(second, *kinds))

    def space(self, count):
        return self.call("malloc", self.string, [self.size], count)

    def length(self, words):
        return self.call("strlen", self.size, [self.string], words)

    def order(self, first, second):
        return self.call("strcmp", self.int, [self.string, self.string], first, second)

    def flush(self):
        self.call("fflush", self.int, [self.string], self.null(self.string))

    def print(self, shape, *values):
        printf = self.function("printf", self.int, [self.string], many=True)
        self.at.call(printf, [self.text(shape), *values])

    def stop_if(self, wrong, message, line):
        with self.at.if_then(wrong, likely=False):
            self.run("fail", self.text(message),
                     self.int(line) if isinstance(line, int) else line)

    # ------------------------------------------- functions every program has

    def write_runtime(self):
        value, string, number = self.value_type, self.string, self.double
        self.write_lists()

        status, = self.define("finish", self.nothing, [self.int])
        self.write_finish(status)

        self.tries = self.memory("tries", self.int)
        self.depth = self.memory("depth", self.int)
        self.problem = self.memory("problem", string)
        self.handlers = self.memory("handlers", self.ir.ArrayType(string, TRIES))
        self.depths = self.memory("depths", self.ir.ArrayType(self.int, TRIES))

        message, line = self.define("fail", self.nothing, [string, self.int])
        self.write_fail(message, line)

        first, second = self.define("join", string, [string, string])
        total = self.at.add(self.length(first), self.length(second))
        joined = self.space(self.at.add(total, self.size(1)))
        self.call("strcpy", string, [string, string], joined, first)
        self.call("strcat", string, [string, string], joined, second)
        self.at.ret(joined)

        given, = self.define("number_text", string, [number])
        self.write_number_text(given)

        self.function("show_thing", string, [value])  # written once the kinds are known
        given, = self.define("show", string, [value])
        with self.at.if_then(self.is_kind(given, THING)):
            self.at.ret(self.run("show_thing", given))
        self.function("show_block", string, [value])  # written with the other list words
        with self.at.if_then(self.is_kind(given, LIST, TABLE)):
            self.at.ret(self.run("show_block", given))
        with self.at.if_then(self.is_kind(given, TEXT, BIG)):
            self.at.ret(self.words(given))
        with self.at.if_then(self.is_kind(given, ANSWER)):
            yes = self.at.fcmp_ordered("!=", self.num(given), self.number(0))
            self.at.ret(self.at.select(yes, self.text("yes"), self.text("no")))
        self.at.ret(self.run("number_text", self.num(given)))

        first, second, line = self.define("cannot", self.nothing, [value, value, self.int])
        message = self.sentence('I cannot do that with "', self.run("show", first), '" and "',
                                self.run("show", second),
                                '". These two kinds of value do not work together.')
        self.run("fail", message, line)
        self.at.ret_void()

        first, second, line = self.define("need_numbers", self.nothing, [value, value, self.int])
        with self.at.if_then(self.either_is(first, second, TEXT, THING, LIST, TABLE),
                             likely=False):
            self.run("cannot", first, second, line)
        self.stop_if(self.either_is(first, second, BIG), TOO_BIG, line)
        self.at.ret_void()

        kind, result, line = self.define("checked", value, [self.int, number, self.int])
        size = self.call("fabs", number, [number], result)
        self.stop_if(self.at.fcmp_unordered(">=", size, self.number(LIMIT)), TOO_BIG, line)
        self.at.ret(self.make(kind, result))

        for name in ("add", "subtract", "multiply", "divide", "modulo"):
            self.write_maths(name)
        for sign in ("==", "!=", ">", "<", ">=", "<="):
            self.write_compare(sign)

        given, = self.define("truth", self.bit, [value])
        with self.at.if_then(self.is_kind(given, TEXT)):
            first_letter = self.at.load(self.words(given))
            self.at.ret(self.at.icmp_unsigned("!=", first_letter, self.byte(0)))
        with self.at.if_then(self.is_kind(given, LIST, TABLE)):  # empty means "no"
            self.at.ret(self.at.icmp_signed("!=", self.count_of(given), self.int(0)))
        self.at.ret(self.at.fcmp_unordered("!=", self.num(given), self.number(0)))

        given, = self.define("thing_id", self.int, [value])
        with self.at.if_then(self.at.not_(self.is_kind(given, THING))):
            self.at.ret(self.int(-1))
        place = self.at.bitcast(self.words(given), self.int.as_pointer())
        self.at.ret(self.at.load(place))

        self.define("read_line", string, [])
        self.write_read_line()

        given, = self.define("understand", value, [string])
        self.write_understand(given)
        self.finish_lists()

    def sentence(self, *parts):
        """Join fixed words and worked-out words into one text."""
        made = None
        for part in parts:
            piece = self.text(part) if isinstance(part, str) else part
            made = piece if made is None else self.run("join", made, piece)
        return made

    def write_fail(self, message, line):
        """Inside 'try', jump back to it. Otherwise say what went wrong and stop."""
        running = self.at.load(self.tries)
        with self.at.if_then(self.at.icmp_signed(">", running, self.int(0))):
            running = self.at.sub(running, self.int(1))
            self.at.store(running, self.tries)
            self.at.store(message, self.problem)
            back = self.at.load(self.at.gep(self.handlers, [self.int(0), running]))
            jump = self.function("longjmp", self.nothing, [self.string, self.int])
            jump.attributes.add("noreturn")
            self.at.call(jump, [back, self.int(1)])
            self.at.unreachable()
        with self.at.if_else(self.at.icmp_signed(">", line, self.int(0))) as (yes, no):
            with yes:
                self.print("Problem on line %d: %s\n", line, message)
            with no:
                self.print("Problem: %s\n", message)
        self.run("finish", self.int(1))
        self.at.ret_void()

    def write_finish(self, status):
        """Stop. If the window was opened just for us, wait so it can be read."""
        self.flush()
        alone = self.at.bitcast(self.space(self.size(8)), self.int.as_pointer())
        count = self.call("GetConsoleProcessList", self.int, [self.int.as_pointer(), self.int],
                          alone, self.int(2))
        with self.at.if_then(self.at.icmp_signed("==", count, self.int(1))):
            self.call("puts", self.int, [self.string], self.text("\nPress Enter to close."))
            self.call("getchar", self.int, [])
        self.call("exit", self.nothing, [self.int], status)
        self.at.ret_void()

    def write_number_text(self, given):
        """Write a number the same way 'say' does."""
        value = self.at.fadd(given, self.number(0))  # turns -0 into 0
        result = self.space(self.size(64))
        arguments = self.memory("arguments", self.ir.ArrayType(self.size, 2))
        string = self.string

        def write(shape, *values):
            for i, item in enumerate(values):
                slot = self.at.gep(arguments, [self.int(0), self.int(i)])
                self.at.store(item, self.at.bitcast(slot, item.type.as_pointer()))
            self.call("__stdio_common_vsprintf", self.int,
                      [self.size, string, self.size, string, string, string],
                      self.size(0x20), result, self.size(64), shape,
                      self.null(string), self.at.bitcast(arguments, string))

        floor = self.call("floor", self.double, [self.double], value)
        with self.at.if_then(self.at.fcmp_ordered("==", value, floor)):
            write(self.text("%.0f"), value)
            self.at.ret(result)
        # Use the fewest digits that still give back the same number.
        size = self.call("fabs", self.double, [self.double], value)
        small = self.at.fcmp_ordered("<", size, self.number(0.0001))
        shape = self.at.select(small, self.text("%.*e"), self.text("%.*f"))
        first = self.at.select(small, self.int(-1), self.int(0))
        start = self.at.block
        loop = self.at.append_basic_block("digits")
        done = self.at.append_basic_block("done")
        self.at.branch(loop)
        self.at.position_at_end(loop)
        places = self.at.phi(self.int)
        places.add_incoming(first, start)
        count = self.at.add(places, self.int(1))
        places.add_incoming(count, loop)
        write(shape, count, value)
        back = self.call("strtod", self.double, [string, string.as_pointer()],
                         result, self.null(string.as_pointer()))
        enough = self.at.or_(self.at.fcmp_ordered("==", back, value),
                             self.at.icmp_signed(">=", count, self.int(25)))
        self.at.cbranch(enough, done, loop)
        self.at.position_at_end(done)
        self.at.ret(result)

    def write_maths(self, name):
        value = self.value_type
        first, second, line = self.define(name, value, [value, value, self.int])
        if name == "add":  # a text joins with anything
            with self.at.if_then(self.either_is(first, second, TEXT)):
                joined = self.run("join", self.run("show", first), self.run("show", second))
                self.at.ret(self.make(TEXT, text=joined))
            with self.at.if_then(self.both_are(first, second, LIST)):
                self.at.ret(self.run("both_lists", first, second))
        self.run("need_numbers", first, second, line)
        a, b = self.num(first), self.num(second)
        if name in ("divide", "modulo"):
            self.stop_if(self.at.fcmp_ordered("==", b, self.number(0)),
                         "You cannot divide by zero.", line)
        if name == "divide":
            kind = self.int(DECIMAL)
        else:
            decimal = self.either_is(first, second, DECIMAL)
            kind = self.at.select(decimal, self.int(DECIMAL), self.int(WHOLE))
        operation = {"add": self.at.fadd, "subtract": self.at.fsub, "multiply": self.at.fmul,
                     "divide": self.at.fdiv, "modulo": self.modulo}[name]
        self.at.ret(self.run("checked", kind, operation(a, b), line))

    def modulo(self, a, b):
        """What is left over. It takes the sign of b, as in the interpreter."""
        left = self.at.frem(a, b)
        below = self.at.fcmp_ordered("<", left, self.number(0))
        other = self.at.fcmp_ordered("<", b, self.number(0))
        wrong = self.at.and_(self.at.fcmp_ordered("!=", left, self.number(0)),
                             self.at.icmp_unsigned("!=", below, other))
        return self.at.select(wrong, self.at.fadd(left, b), left)

    def write_compare(self, sign):
        value = self.value_type
        first, second, line = self.define("is" + sign, value, [value, value, self.int])

        def answer(yes):
            self.at.ret(self.make(ANSWER, self.at.uitofp(yes, self.double)))

        def by_letters():
            order = self.order(self.words(first), self.words(second))
            answer(self.at.icmp_signed(sign, order, self.int(0)))

        with self.at.if_then(self.both_are(first, second, TEXT)):
            by_letters()
        if sign in ("==", "!="):
            with self.at.if_then(self.either_is(first, second, LIST, TABLE)):
                # Lists and tables are equal when they hold the same things.
                with self.at.if_then(self.both_are(first, second, LIST)):
                    same = self.run("same", first, second)
                    answer(same if sign == "==" else self.at.not_(same))
                with self.at.if_then(self.both_are(first, second, TABLE)):
                    same = self.run("same", first, second)
                    answer(same if sign == "==" else self.at.not_(same))
                answer(self.bit(sign == "!="))
            with self.at.if_then(self.either_is(first, second, THING)):
                # A thing is equal only to itself.
                same = self.at.and_(
                    self.both_are(first, second, THING),
                    self.at.icmp_unsigned("==", self.words(first), self.words(second)))
                answer(same if sign == "==" else self.at.not_(same))
            with self.at.if_then(self.both_are(first, second, BIG)):
                by_letters()
            with self.at.if_then(self.either_is(first, second, TEXT, BIG)):
                answer(self.bit(sign == "!="))  # a text is never equal to a number
        else:
            self.run("need_numbers", first, second, line)
        method = self.at.fcmp_unordered if sign == "!=" else self.at.fcmp_ordered
        answer(method(sign, self.num(first), self.num(second)))

    def write_read_line(self):
        """Read one typed line. Gives nothing back when there is no more."""
        line = self.space(self.size(TYPED + 1))
        handle = self.call("GetStdHandle", self.string, [self.int], self.int(-10))
        mode = self.at.bitcast(self.space(self.size(4)), self.int.as_pointer())
        console = self.call("GetConsoleMode", self.int, [self.string, self.int.as_pointer()],
                            handle, mode)
        with self.at.if_then(self.at.icmp_signed("!=", console, self.int(0))):
            # From a keyboard: read it in a way that keeps every language's letters.
            typed = self.at.bitcast(self.space(self.size(8192)), self.wide.as_pointer())
            count = self.at.bitcast(self.space(self.size(4)), self.int.as_pointer())
            self.at.store(self.int(0), count)
            self.call("ReadConsoleW", self.int,
                      [self.string, self.wide.as_pointer(), self.int, self.int.as_pointer(),
                       self.string],
                      handle, typed, self.int(4000), count, self.null(self.string))
            letters = self.at.load(count)
            with self.at.if_then(self.at.icmp_signed("==", letters, self.int(0))):
                self.at.ret(self.null(self.string))
            with self.at.if_then(self.at.icmp_signed("==", self.at.load(typed), self.wide(26))):
                self.at.ret(self.null(self.string))  # Ctrl+Z
            used = self.call("WideCharToMultiByte", self.int,
                             [self.int, self.int, self.wide.as_pointer(), self.int, self.string,
                              self.int, self.string, self.string],
                             self.int(65001), self.int(0), typed, letters, line,
                             self.int(TYPED), self.null(self.string), self.null(self.string))
            self.at.store(self.byte(0), self.at.gep(line, [used]))
            self.at.ret(line)
        # From a file or another program: one letter at a time.
        start = self.at.block
        loop = self.at.append_basic_block("letter")
        keep = self.at.append_basic_block("keep")
        done = self.at.append_basic_block("done")
        self.at.branch(loop)
        self.at.position_at_end(loop)
        length = self.at.phi(self.int)
        length.add_incoming(self.int(0), start)
        letter = self.call("getchar", self.int, [])
        ended = self.at.or_(self.at.icmp_signed("<", letter, self.int(0)),
                            self.at.icmp_signed("==", letter, self.int(10)))
        full = self.at.icmp_signed(">=", length, self.int(TYPED))
        self.at.cbranch(self.at.or_(ended, full), done, keep)
        self.at.position_at_end(keep)
        self.at.store(self.at.trunc(letter, self.byte), self.at.gep(line, [length]))
        length.add_incoming(self.at.add(length, self.int(1)), keep)
        self.at.branch(loop)
        self.at.position_at_end(done)
        nothing = self.at.and_(self.at.icmp_signed("<", letter, self.int(0)),
                               self.at.icmp_signed("==", length, self.int(0)))
        with self.at.if_then(nothing):
            self.at.ret(self.null(self.string))
        self.at.store(self.byte(0), self.at.gep(line, [length]))
        self.at.ret(line)

    def write_understand(self, typed):
        """A typed answer that looks like a number becomes a number."""
        # Cut the spaces from the end, then from the start.
        length = self.length(typed)
        start = self.at.block
        back = self.at.append_basic_block("back")
        look = self.at.append_basic_block("look")
        cut = self.at.append_basic_block("cut")
        front = self.at.append_basic_block("front")
        skip = self.at.append_basic_block("skip")
        ready = self.at.append_basic_block("ready")
        self.at.branch(back)
        self.at.position_at_end(back)
        end = self.at.phi(self.size)
        end.add_incoming(length, start)
        self.at.cbranch(self.at.icmp_signed(">", end, self.size(0)), look, cut)
        self.at.position_at_end(look)
        before = self.at.sub(end, self.size(1))
        last = self.at.load(self.at.gep(typed, [before]))
        end.add_incoming(before, look)
        self.at.cbranch(self.at.icmp_unsigned("<=", last, self.byte(32)), back, cut)
        self.at.position_at_end(cut)
        self.at.store(self.byte(0), self.at.gep(typed, [end]))
        self.at.branch(front)
        self.at.position_at_end(front)
        words = self.at.phi(self.string)
        words.add_incoming(typed, cut)
        first = self.at.load(words)
        space = self.at.and_(self.at.icmp_unsigned("!=", first, self.byte(0)),
                             self.at.icmp_unsigned("<=", first, self.byte(32)))
        self.at.cbranch(space, skip, ready)
        self.at.position_at_end(skip)
        words.add_incoming(self.at.gep(words, [self.int(1)]), skip)
        self.at.branch(front)
        self.at.position_at_end(ready)

        # It is a number only if writing that number gives the same letters back.
        as_text = self.make(TEXT, text=words)
        with self.at.if_then(self.at.icmp_unsigned("==", self.at.load(words), self.byte(0))):
            self.at.ret(as_text)
        stop = self.memory("stop", self.string)
        found = self.call("strtod", self.double, [self.string, self.string.as_pointer()],
                          words, stop)
        after = self.at.load(self.at.load(stop))
        with self.at.if_then(self.at.icmp_unsigned("!=", after, self.byte(0))):
            self.at.ret(as_text)
        size = self.call("fabs", self.double, [self.double], found)
        with self.at.if_then(self.at.fcmp_unordered(">=", size, self.number(LIMIT))):
            minus = self.at.icmp_unsigned("==", self.at.load(words), self.byte(ord("-")))
            digits = self.at.gep(words, [self.at.zext(minus, self.int)])
            run = self.call("strspn", self.size, [self.string, self.string],
                            digits, self.text("0123456789"))
            with self.at.if_then(self.at.icmp_unsigned("==", run, self.length(digits))):
                self.at.ret(self.make(BIG, self.number(1), words))
            self.at.ret(as_text)
        written = self.run("number_text", found)

        def same():
            return self.at.icmp_signed("==", self.order(written, words), self.int(0))

        floor = self.call("floor", self.double, [self.double], found)
        with self.at.if_else(self.at.fcmp_ordered("==", found, floor)) as (whole, part):
            with whole:
                with self.at.if_then(same()):
                    self.at.ret(self.make(WHOLE, found))
                self.call("strcat", self.string, [self.string, self.string],
                          written, self.text(".0"))
                with self.at.if_then(same()):
                    self.at.ret(self.make(DECIMAL, found))
            with part:
                with self.at.if_then(same()):
                    self.at.ret(self.make(DECIMAL, found))
        self.at.ret(as_text)

    # --------------------------------------------------------- expressions

    def value(self, expression, line):
        """Read one whole expression."""
        parser = self.parser(expression, line)
        result = self.either(parser)
        parser.finish()
        return result

    def either(self, parser):
        left = self.both(parser)
        while parser.take("or"):
            left = self.choose(parser, left, self.both, stop_when=True)
        return left

    def both(self, parser):
        left = self.negation(parser)
        while parser.take("and"):
            left = self.choose(parser, left, self.negation, stop_when=False)
        return left

    def yes_or_no(self, yes):
        return self.make(ANSWER, self.at.uitofp(yes, self.double))

    def choose(self, parser, left, read, stop_when):
        """'and' / 'or': only work out the second side when it matters."""
        first = self.run("truth", left)
        start = self.at.block
        more = self.at.append_basic_block("second")
        done = self.at.append_basic_block("chosen")
        if stop_when:
            self.at.cbranch(first, done, more)
        else:
            self.at.cbranch(first, more, done)
        self.at.position_at_end(more)
        second = self.run("truth", read(parser))
        end = self.at.block
        self.at.branch(done)
        self.at.position_at_end(done)
        answer = self.at.phi(self.bit)
        answer.add_incoming(self.bit(stop_when), start)
        answer.add_incoming(second, end)
        return self.yes_or_no(answer)

    def negation(self, parser):
        if parser.take("not"):
            return self.yes_or_no(self.at.not_(self.run("truth", self.negation(parser))))
        return self.comparison(parser)

    def kind_question(self, parser, left):
        """is a number, is a text (the same test as plain.Parser.kind_question)"""
        if parser.peek() != ("word", "is"):
            return None
        negated = parser.peek(1) == ("word", "not")
        skip = 2 if negated else 1
        kind, name = parser.peek(skip + 1)
        if parser.peek(skip)[1] not in ("a", "an") or kind != "word" or name in plain.WORDS:
            return None
        parser.position += skip + 2
        basic = {"number": (WHOLE, DECIMAL, BIG), "text": (TEXT,), "list": (LIST,),
                 "table": (TABLE,)}
        if name in basic:
            found = self.is_kind(left, *basic[name])
        else:  # a kind
            found, number = self.bit(0), self.run("thing_id", left)
            for index, kind in enumerate(self.kinds.values()):
                if any(k.name == name for k in kind.family()):
                    same = self.at.icmp_signed("==", number, self.int(index))
                    found = self.at.or_(found, same)
        return self.yes_or_no(self.at.not_(found) if negated else found)

    def between(self, parser, left):
        low = self.sum(parser)
        if not parser.take("and"):
            raise PlainError("Write it like this: age is between 13 and 19", parser.line)
        high = self.sum(parser)
        line = self.int(parser.line)
        above = self.run("truth", self.run("is>=", left, low, line))
        start = self.at.block
        with self.at.if_then(above):
            below = self.run("truth", self.run("is<=", left, high, line))
            end = self.at.block
        inside = self.at.phi(self.bit)
        inside.add_incoming(self.bit(0), start)
        inside.add_incoming(below, end)
        return inside

    def comparison(self, parser):
        left = self.sum(parser)
        answer = self.kind_question(parser, left)
        if answer:
            return answer
        if parser.take("is", "between"):
            return self.yes_or_no(self.between(parser, left))
        if parser.take("is", "not", "between"):
            return self.yes_or_no(self.at.not_(self.between(parser, left)))
        for words, sign in COMPARE:
            if parser.take(*words):
                return self.run("is" + sign, left, self.sum(parser), self.int(parser.line))
        if "list" in self.used and parser.take("has"):
            return self.run("has", left, self.sum(parser), self.int(parser.line))
        return left

    def sum(self, parser):
        left = self.product(parser)
        while True:
            if parser.take("+") or parser.take("plus"):
                name = "add"
            elif parser.take("-") or parser.take("minus"):
                name = "subtract"
            else:
                return left
            left = self.run(name, left, self.product(parser), self.int(parser.line))

    def product(self, parser):
        left = self.single(parser)
        while True:
            if parser.take("*") or parser.take("times"):
                name = "multiply"
            elif parser.take("/") or parser.take("divided", "by"):
                name = "divide"
            elif parser.take("remainder"):
                name = "modulo"
            else:
                return left
            left = self.run(name, left, self.single(parser), self.int(parser.line))

    def single(self, parser):
        result = self.atom(parser)
        while parser.take("'s"):
            part = parser.field_name()
            result = self.at.load(self.part(result, part, parser.line))
        return result

    def atom(self, parser):
        if parser.take("my"):
            me = self.myself(parser.line)
            return self.at.load(self.part(me, parser.field_name(), parser.line))
        if parser.take("me"):
            return self.myself(parser.line)
        if "list" in self.used:
            found = self.list_value(parser)
            if found is not None:
                return found
        kind, value = parser.peek()
        parser.position += 1
        if kind == "text":
            return self.make(TEXT, text=self.text(value))
        if kind == "number":
            if value >= LIMIT:
                raise PlainError(TOO_BIG, parser.line)
            return self.make(WHOLE if isinstance(value, int) else DECIMAL, self.number(value))
        if value == "-":
            zero = self.make(WHOLE)
            return self.run("subtract", zero, self.single(parser), self.int(parser.line))
        if value == "(":
            result = self.either(parser)
            parser.take(")")
            return result
        if value in ("yes", "no"):
            return self.make(ANSWER, self.number(value == "yes"))
        return self.read(value, parser.line)

    # -------------------------------------------------------------- things

    def myself(self, line):
        if self.me is None:
            self.stop_if(self.bit(1), "'me' and 'my' only work inside an action of a kind.", line)
            return self.make(NOTHING)
        return self.me

    def never(self, message, line):
        """Always a mistake: nothing after this runs."""
        self.run("fail", message, self.int(line))
        self.at.unreachable()

    def part(self, thing, name, line):
        """Where a thing keeps its part called `name`."""
        number = self.run("thing_id", thing)
        with self.at.if_then(self.at.icmp_signed("<", number, self.int(0)), likely=False):
            self.never(self.sentence(
                '"', self.run("show", thing),
                f"\" has no '{name}'. Only things made from a kind do."), line)
        start = self.at.block
        found = self.at.append_basic_block("part.found")
        missing = self.at.append_basic_block("part.missing")
        choice = self.at.switch(number, missing)
        places = []
        for index, kind in enumerate(self.kinds.values()):
            parts = list(kind.all_has())
            block = self.at.append_basic_block("part.kind")
            choice.add_case(self.int(index), block)
            self.at.position_at_end(block)
            if name in parts:
                places.append((parts.index(name), block))
                self.at.branch(found)
            else:
                self.never(self.text(f"{a(kind.name).capitalize()} has no '{name}'. It has: "
                                     f"{', '.join(parts) or 'nothing'}."), line)
        self.at.position_at_end(missing)
        self.at.unreachable()
        self.at.position_at_end(found)
        if not places:  # no kind has it, so this line is never reached
            self.at.unreachable()
            self.at.position_at_end(self.at.append_basic_block("part.never"))
            return self.at.alloca(self.value_type)
        where = self.at.phi(self.int)
        for place, block in places:
            where.add_incoming(self.int(place), block)
        return self.slot(self.words(thing), where)

    def slot(self, memory, place):
        thing = self.at.bitcast(memory, self.thing_type.as_pointer())
        return self.at.gep(thing, [self.int(0), self.int(2), place])

    def write_show_thing(self):
        """A thing is said like: a Dog (name: Tommy, legs: 4)"""
        given, = self.define("brief", self.string, [self.value_type])
        with self.at.if_then(self.is_kind(given, THING)):  # only name a thing inside another
            thing = self.at.bitcast(self.words(given), self.thing_type.as_pointer())
            self.at.ret(self.at.load(self.at.gep(thing, [self.int(0), self.int(1)])))
        self.at.ret(self.run("show", given))

        given, = self.define("show_thing", self.string, [self.value_type])
        number = self.run("thing_id", given)
        unknown = self.at.append_basic_block("unknown")
        choice = self.at.switch(number, unknown)
        for index, kind in enumerate(self.kinds.values()):
            block = self.at.append_basic_block("kind")
            choice.add_case(self.int(index), block)
            self.at.position_at_end(block)
            said = [a(kind.name)]
            for place, part in enumerate(kind.all_has()):
                said.append(f"{', ' if place else ' ('}{part}: ")
                held = self.at.load(self.slot(self.words(given), self.int(place)))
                said.append(self.run("brief", held))
            if len(said) > 1:
                said.append(")")
            self.at.ret(self.sentence(*said))
        self.at.position_at_end(unknown)
        self.at.ret(self.text(""))

    def make_thing(self, rest, number):
        """make Dog "Tommy" and call it pet"""
        match = re.fullmatch(rf"{plain.NAME}(?:\s+(.*?))??\s+and call it\s+{plain.NAME}", rest)
        kind = self.kinds[match[1]]
        index = list(self.kinds).index(kind.name)
        values = []
        if match[2]:
            parser = self.parser(match[2], number)
            values.append(self.either(parser))
            while parser.take(","):
                values.append(self.either(parser))
        has = kind.all_has()
        order = sorted(has, key=lambda name: has[name][0] is not None)  # needed ones first
        given = dict(zip(order, (self.copied(value) for value in values)))
        one = self.at.gep(self.null(self.value_type.as_pointer()), [self.int(1)])
        each = self.at.ptrtoint(one, self.size)
        memory = self.space(self.at.add(self.at.mul(each, self.size(len(has))), self.size(16)))
        thing = self.at.bitcast(memory, self.thing_type.as_pointer())
        self.at.store(self.int(index), self.at.gep(thing, [self.int(0), self.int(0)]))
        self.at.store(self.text(a(kind.name)), self.at.gep(thing, [self.int(0), self.int(1)]))
        # A starting value sees only the outside names, not the ones of this action.
        own, me = self.locals, self.me
        for place, name in enumerate(has):
            if name in given:
                value = given[name]
            else:
                self.locals, self.me = {}, None
                line, expression = self.starts[has_owner(kind, name), name]
                value = self.copied(self.value(expression, line))
                self.locals, self.me = own, me
            self.at.store(value, self.slot(memory, self.int(place)))
        self.keep(match[3], self.make(THING, self.number(1), memory))

    def tell(self, rest, number):
        """tell pet to learn "sit" and call it answer"""
        result = None
        match = re.fullmatch(rf"(.*?)\s+and call it\s+{plain.NAME}", rest)
        if match:
            rest, result = match[1], match[2]
        parent = re.match(r"parent\s+to\s", rest)
        parser = self.parser(rest, number)
        if parent:
            parser.position += 1
            thing = self.me
        else:
            thing = self.either(parser)
        parser.take("to")
        name = parser.field_name()
        count = 0
        if parser.position < len(parser.tokens):
            ahead = self.parser(rest, number)
            ahead.position = parser.position
            count = len(ahead.several())

        def unknown(kind):
            self.never(self.text(f"{a(kind.name).capitalize()} does not know how to '{name}'."),
                       number)

        def wrong_count(wanted):
            self.never(self.text(f"'{name}' needs {wanted} value(s), but got {count}."), number)

        if parent:  # which action is meant is known now
            start = self.kind_of_me.parent
            found = start.find(name)
            if not found or len(found[1][0]) != count:
                unknown(start) if not found else wrong_count(len(found[1][0]))
                self.at.position_at_end(self.at.append_basic_block("after.tell"))
                return
            target = self.methods[found[0].name, name][0]
        else:
            which = self.run("thing_id", thing)
            with self.at.if_then(self.at.icmp_signed("<", which, self.int(0)), likely=False):
                self.never(self.sentence(
                    'I can only tell a thing made from a kind, not "',
                    self.run("show", thing), '".'), number)
            start = self.at.block
            go = self.at.append_basic_block("tell")
            missing = self.at.append_basic_block("tell.missing")
            choice = self.at.switch(which, missing)
            targets = []
            for index, kind in enumerate(self.kinds.values()):
                block = self.at.append_basic_block("tell.kind")
                choice.add_case(self.int(index), block)
                self.at.position_at_end(block)
                found = kind.find(name)
                if not found:
                    unknown(kind)
                elif len(found[1][0]) != count:
                    wrong_count(len(found[1][0]))
                else:
                    targets.append((self.methods[found[0].name, name][0], block))
                    self.at.branch(go)
            self.at.position_at_end(missing)
            self.at.unreachable()
            self.at.position_at_end(go)
            if not targets:  # nothing could answer, so this is never reached
                self.at.unreachable()
                self.at.position_at_end(self.at.append_basic_block("after.tell"))
                return
            target = self.at.phi(targets[0][0].type)
            for function, block in targets:
                target.add_incoming(function, block)
        values = [thing]
        if count:
            values.append(self.either(parser))
            while parser.take(","):
                values.append(self.either(parser))
        self.perform(target, name, values, result, number)

    def change_part(self, rest, number):
        """change pet's age to 4"""
        ahead = self.parser(rest, number)
        if not ahead.take("my"):
            ahead.atom()
        else:
            ahead.field_name()
        while ahead.take("'s"):
            ahead.field_name()
        ahead.take("to")
        parser = self.parser(rest, number)
        parser.position = ahead.position
        value = self.either(parser)  # the new value is worked out first

        parser = self.parser(rest, number)
        if parser.take("my"):
            thing, part = self.myself(number), parser.field_name()
        else:
            thing = self.atom(parser)
            parser.take("'s")
            part = parser.field_name()
        while parser.take("'s"):
            thing = self.at.load(self.part(thing, part, number))
            part = parser.field_name()
        self.at.store(self.copied(value), self.part(thing, part, number))

    # --------------------------------------------------------------- names

    def place(self, name):
        if name not in self.globals:
            self.globals[name] = self.memory(f"var.{name}", self.value_type)
        return self.globals[name]

    def find(self, name, line, message):
        """Where the value of `name` is: the action's own, or else the outside one."""
        place = self.place(name)
        if name in self.locals:
            own = self.locals[name]
            empty = self.is_kind(self.at.load(own), NOTHING)
            place = self.at.select(empty, place, own)
        self.stop_if(self.is_kind(self.at.load(place), NOTHING), message, line)
        return place

    def read(self, name, line):
        return self.at.load(self.find(
            name, line, f"I don't know what '{name}' is. If you meant the word itself, "
                        f'put it in quotes: "{name}"'))

    def keep(self, name, value):
        self.at.store(value, self.locals[name] if name in self.locals else self.place(name))

    # ---------------------------------------------------------- statements

    def program(self, lines):
        edge = lines[0][1] if lines else 0
        self.own = {line[2].split()[2] for line in lines
                    if line[2].startswith("how to ") and len(line[2].split()) > 2}
        self.starts = {}  # (kind name, part) -> (line, how its starting value is written)
        actions = []
        for index, (_, indent, text) in enumerate(lines):
            if indent != edge:
                continue
            if text.startswith("how to "):
                name, parameters = header(text)
                function = self.function("how." + name, self.value_type,
                                         [self.value_type] * len(parameters))
                self.actions[name] = function
                actions.append((function, parameters, lines[index + 1:block_end(lines, index)]))
            elif text.startswith("kind ") and text.split()[1] in self.kinds:
                self.read_kind(text.split()[1], lines[index + 1:block_end(lines, index)])

        self.write_show_thing()
        for function, parameters, body in actions:
            self.action(function, parameters, body)
        for (kind, _), (function, parameters, body) in self.methods.items():
            self.action(function, parameters, body, self.kinds[kind])

        self.locals, self.me = {}, None
        self.define("start", self.nothing, [])
        self.call("SetConsoleOutputCP", self.int, [self.int], self.int(65001))
        self.statements(lines)
        self.run("finish", self.int(0))
        self.at.ret_void()

    def read_kind(self, kind, lines):
        """Note a kind's starting values and name its actions."""
        for index, (number, indent, text) in enumerate(lines):
            if indent != lines[0][1]:
                continue
            if text.startswith("has "):
                match = re.fullmatch(rf"{plain.NAME}\s+as\s+(.+)", text[len("has "):])
                if match:
                    self.starts[kind, match[1]] = (number, match[2])
            else:
                name, parameters = header(text)
                function = self.function(f"do.{kind}.{name}", self.value_type,
                                         [self.value_type] * (len(parameters) + 1))
                body = lines[index + 1:block_end(lines, index)]
                self.methods[kind, name] = (function, parameters, body)

    def action(self, function, parameters, body, kind=None):
        arguments = list(self.define(function.name, self.value_type,
                                     list(function.function_type.args)))
        self.me = arguments.pop(0) if kind else None
        self.kind_of_me = kind
        self.locals = {}
        for own in parameters + names_made(body):
            if own not in self.locals:
                self.locals[own] = self.at.alloca(self.value_type)
                self.at.store(self.null(self.value_type), self.locals[own])
        for parameter, argument in zip(parameters, arguments):
            self.at.store(argument, self.locals[parameter])
        self.statements(body)
        self.at.ret(self.null(self.value_type))  # gave nothing back

    def statements(self, lines):
        """Build the lines of one block. Deeper lines belong to the line above."""
        index = 0
        while index < len(lines):
            end = block_end(lines, index)
            number, _, text = lines[index]
            word, _, rest = text.partition(" ")
            rest = rest.strip()
            # A program's own action may use any of these words as its name.
            newer = (word in ("try", "stop", "skip", "fail", "while", "choose")
                     and word not in self.own)
            if "list" in self.used and word in ("add", "remove", "sort", "put", "for"):
                self.list_line(word, rest, lines[index + 1:end], number)
            elif word == "use":
                pass  # 'use list' was checked before the rest
            elif newer and text in ("stop", "skip"):
                self.leave_loop(text)
            elif newer and text == "try":
                rescue = block_end(lines, end)
                _, _, fails = lines[end]
                match = re.fullmatch(rf"if it fails(?:\s+and call it\s+{plain.NAME})?", fails)
                self.attempt(lines[index + 1:end], match[1], lines[end + 1:rescue], number)
                end = rescue
            elif newer and word == "fail":
                message = self.run("show", self.value(rest[len("with "):], number))
                self.run("fail", message, self.int(number))
            elif word == "kind" and re.fullmatch(
                    rf"{plain.NAME}(?:\s+is\s+an?\s+{plain.NAME})?", rest):
                pass  # already read, before the rest
            elif word == "make" and word not in self.own:
                self.make_thing(rest, number)
            elif word == "tell" and word not in self.own:
                self.tell(rest, number)
            elif word == "change" and not re.fullmatch(rf"{plain.NAME}\s+to\s+(.+)", rest):
                self.change_part(rest, number)
            elif newer and word == "while":
                self.while_loop(rest, lines[index + 1:end], number)
            elif word == "count" and re.match(rf"{plain.NAME}\s+from\s", rest):
                self.count(rest, lines[index + 1:end], number)
            elif newer and word == "choose":
                self.choose_when(rest, lines[index + 1:end], number)
            elif word == "say":
                words = self.run("show", self.value(rest, number))
                self.call("puts", self.int, [self.string], words)
            elif word == "ask":
                self.ask(rest, number)
            elif word == "remember":
                name, _, tail = rest.partition(" ")
                value = self.value(tail.strip().partition(" ")[2], number)
                self.keep(name, self.copied(value))
            elif word == "change":
                name, _, tail = rest.partition(" ")
                place = self.find(name, number,
                                  f"I don't know '{name}' yet. Use 'remember' first.")
                value = self.value(tail.strip().partition(" ")[2], number)
                self.at.store(self.copied(value), place)
            elif word == "if":
                branches = [(number, rest, lines[index + 1:end])]
                other = []
                while end < len(lines) and lines[end][2].startswith("otherwise"):
                    next_end = block_end(lines, end)
                    line, _, header = lines[end]
                    if header == "otherwise":
                        other = lines[end + 1:next_end]
                    else:
                        branches.append((line, header[len("otherwise if "):],
                                         lines[end + 1:next_end]))
                    end = next_end
                self.condition(branches, other)
            elif word == "repeat":
                self.repeat(rest[:-len(" times")], lines[index + 1:end], number)
            elif text.startswith("how to "):
                pass  # already built, before the rest
            elif word == "give":
                answer = self.copied(self.value(rest[len("back "):], number))
                self.leave_tries(self.trying)
                self.at.ret(answer)
                self.at.position_at_end(self.at.append_basic_block("after.give"))
            else:
                self.use_action(word, rest, number)
            index = end

    def ask(self, rest, number):
        match = re.fullmatch(rf"(.+?)\s+and call it\s+{plain.NAME}", rest)
        self.print("%s ", self.run("show", self.value(match[1], number)))
        self.flush()
        typed = self.run("read_line")
        self.stop_if(self.at.icmp_unsigned("==", typed, self.null(self.string)),
                     "I asked a question but got no answer.", 0)
        self.keep(match[2], self.run("understand", typed))

    def use_action(self, name, rest, number):
        match = re.fullmatch(rf"(?:(.*?)\s+)?and call it\s+{plain.NAME}", rest)
        result = None
        if match:
            rest, result = match[1] or "", match[2]
        values = []
        if rest:
            parser = self.parser(rest, number)
            values.append(self.either(parser))
            while parser.take(","):
                values.append(self.either(parser))
        self.perform(self.actions[name], name, values, result, number)

    def perform(self, function, name, values, result, number):
        """Run an action, counting how deep we are."""
        depth = self.depth
        deeper = self.at.add(self.at.load(depth), self.int(1))
        self.stop_if(self.at.icmp_signed(">", deeper, self.int(DEEPEST)),
                     f"'{name}' keeps calling itself and never stops.", number)
        self.at.store(deeper, depth)
        answer = self.at.call(function, values)
        self.at.store(self.at.sub(self.at.load(depth), self.int(1)), depth)
        if result:
            self.stop_if(self.is_kind(answer, NOTHING),
                         f"'{name}' did not give anything back.", number)
            self.keep(result, answer)

    def condition(self, branches, other):
        if not branches:
            self.statements(other)
            return
        number, test, body = branches[0]
        answer = self.run("truth", self.value(test, number))
        with self.at.if_else(answer) as (yes, no):
            with yes:
                self.statements(body)
            with no:
                self.condition(branches[1:], other)

    def repeat(self, expression, body, number):
        given = self.value(expression, number)
        count = self.num(given)
        self.stop_if(self.is_kind(given, BIG), TOO_BIG, number)
        wrong = self.at.or_(self.at.not_(self.is_kind(given, WHOLE, ANSWER)),
                            self.at.fcmp_ordered("<", count, self.number(0)))
        self.stop_if(wrong, "'repeat' needs a whole number, like 3.", number)
        self.counted(self.number(0), self.number(1),
                     lambda done: self.at.fcmp_ordered("<", done, count), body)

    def counted(self, first, step, more, body, turn=None):
        """A loop with a number that moves on by `step` while `more` says so."""
        start = self.at.block
        check = self.at.append_basic_block("loop")
        inside = self.at.append_basic_block("loop.body")
        onward = self.at.append_basic_block("loop.next")
        after = self.at.append_basic_block("loop.done")
        self.at.branch(check)
        self.at.position_at_end(check)
        current = self.at.phi(self.double)
        current.add_incoming(first, start)
        self.at.cbranch(more(current), inside, after)
        self.at.position_at_end(inside)
        if turn:
            turn(current)
        self.loop_body(body, onward, after)
        self.at.position_at_end(onward)
        current.add_incoming(self.at.fadd(current, step), onward)
        self.at.branch(check)
        self.at.position_at_end(after)

    def attempt(self, body, name, rescue, number):
        """'try' and 'if it fails'. A mistake inside jumps back to here."""
        running = self.at.load(self.tries)
        self.stop_if(self.at.icmp_signed(">=", running, self.int(TRIES)),
                     "Too many 'try' blocks are running inside each other.", number)
        slot = self.at.gep(self.handlers, [self.int(0), running])
        with self.at.if_then(self.at.icmp_unsigned(
                "==", self.at.load(slot), self.null(self.string))):
            self.at.store(self.space(self.size(256)), slot)  # room to remember this spot
        self.at.store(self.at.load(self.depth),
                      self.at.gep(self.depths, [self.int(0), running]))
        self.at.store(self.at.add(running, self.int(1)), self.tries)
        mark = self.function("_setjmp", self.int, [self.string, self.string])
        mark.attributes.add("returns_twice")
        jumped = self.at.call(mark, [self.at.load(slot), self.null(self.string)])
        with self.at.if_else(self.at.icmp_signed("==", jumped, self.int(0))) as (first, failed):
            with first:
                self.trying += 1
                self.statements(body)
                self.trying -= 1
                self.leave_tries(1)
            with failed:
                saved = self.at.gep(self.depths, [self.int(0), self.at.load(self.tries)])
                self.at.store(self.at.load(saved), self.depth)
                if name:
                    self.keep(name, self.make(TEXT, text=self.at.load(self.problem)))
                self.statements(rescue)

    def leave_tries(self, count):
        if count:
            self.at.store(self.at.sub(self.at.load(self.tries), self.int(count)), self.tries)

    def loop_body(self, body, onward, after):
        """The lines inside a loop. 'skip' goes onward, 'stop' goes after."""
        self.loops.append((onward, after, self.trying))
        self.statements(body)
        self.loops.pop()
        self.at.branch(onward)

    def leave_loop(self, word):
        onward, after, tries = self.loops[-1]
        self.leave_tries(self.trying - tries)
        self.at.branch(after if word == "stop" else onward)
        self.at.position_at_end(self.at.append_basic_block("after." + word))

    def while_loop(self, test, body, number):
        check = self.at.append_basic_block("while")
        inside = self.at.append_basic_block("while.body")
        after = self.at.append_basic_block("while.done")
        self.at.branch(check)
        self.at.position_at_end(check)
        self.at.cbranch(self.run("truth", self.value(test, number)), inside, after)
        self.at.position_at_end(inside)
        self.loop_body(body, check, after)
        self.at.position_at_end(after)

    def count(self, rest, body, number):
        """count i from 1 to 10 by 2"""
        name, _, tail = rest.partition(" ")
        parser = self.parser(tail.strip()[len("from "):], number)
        first = self.either(parser)
        parser.take("to")
        last = self.either(parser)
        step = self.either(parser) if parser.take("by") else self.make(WHOLE, self.number(1))
        parser.finish()
        given = (first, last, step)
        for value in given:
            self.stop_if(self.is_kind(value, BIG), TOO_BIG, number)
        for value in given:
            self.stop_if(self.at.not_(self.is_kind(value, WHOLE)),
                         "'count' needs whole numbers.", number)
        start, end, size = (self.num(value) for value in given)
        self.stop_if(self.at.fcmp_ordered("<=", size, self.number(0)),
                     "The number after 'by' must be more than 0.", number)
        down = self.at.fcmp_ordered("<", end, start)  # the first number is bigger
        size = self.at.select(down, self.at.fsub(self.number(0), size), size)

        def more(current):
            return self.at.select(down, self.at.fcmp_ordered(">=", current, end),
                                  self.at.fcmp_ordered("<=", current, end))

        self.counted(start, size, more, body,
                     lambda current: self.keep(name, self.make(WHOLE, current)))

    def choose_when(self, rest, lines, number):
        """'choose' with its 'when' lines and maybe 'otherwise'."""
        value = self.value(rest, number)
        done = self.at.append_basic_block("choose.done")
        index = 0
        while index < len(lines):
            end = block_end(lines, index)
            line, _, text = lines[index]
            if text.startswith("when "):
                chosen = self.at.append_basic_block("when.body")
                parser = self.parser(text[len("when "):], line)
                while True:  # work out the next choice only if the last did not match
                    same = self.run("is==", value, self.either(parser), self.int(line))
                    another = self.at.append_basic_block("when.next")
                    self.at.cbranch(self.run("truth", same), chosen, another)
                    self.at.position_at_end(another)
                    if not parser.take(","):
                        break
                nobody = self.at.block
                self.at.position_at_end(chosen)
                self.statements(lines[index + 1:end])
                self.at.branch(done)
                self.at.position_at_end(nobody)
            else:  # otherwise
                self.statements(lines[index + 1:end])
            index = end
        self.at.branch(done)
        self.at.position_at_end(done)


def header(text):
    """The name and the value names of a 'how to' line."""
    name, _, listed = text[len("how to "):].partition(" ")
    return name, [p.strip() for p in listed.split(",")] if listed.strip() else []


def has_owner(kind, part):
    """The kind whose 'has' line gives this part its starting value."""
    for one in reversed(kind.family()):
        if any(name == part for name, _ in one.has):
            return one.name


def names_made(lines):
    """The names that these lines give a value to, not counting 'change'."""
    names = []
    for _, _, text in lines:
        word, _, rest = text.partition(" ")
        if word == "remember":
            names.append(rest.split()[0])
        elif word == "count" and re.match(rf"{plain.NAME}\s+from\s", rest.strip()):
            names.append(rest.split()[0])
        elif word == "for" and re.match(rf"each\s+{plain.NAME}\s+in\s", rest.strip()):
            names.append(rest.split()[1])
        elif word == "if" and rest.startswith("it fails and call it "):
            names.append(rest.split()[-1])
        elif word not in ("say", "change", "if", "otherwise", "repeat", "give"):
            match = re.search(rf"and call it\s+{plain.NAME}$", text)
            if match:
                names.append(match[1])
    return names


def block_end(lines, index):
    """The first line after `index` that is not pushed in further."""
    end = index + 1
    while end < len(lines) and lines[end][1] > lines[index][1]:
        end += 1
    return end


def machine_code(source):
    try:
        from llvmlite import binding, ir
    except ImportError:
        raise PlainError("The compiler needs one extra piece. Run: pip install llvmlite")

    lines = plain.read_lines(source)
    for number, _, text in lines:
        if text.startswith("use "):
            for name in text[len("use "):].split(","):
                if name.strip() != "list":
                    raise not_yet(f"packages other than 'list' (like '{name.strip()}')", number)
    program = plain.Program(source)  # gives the usual messages for mistakes in the program

    builder = Builder(ir, program.kinds, program.used)
    builder.program(lines)

    binding.initialize_native_target()
    binding.initialize_native_asmprinter()
    module = binding.parse_assembly(str(builder.module))
    module.verify()
    target = binding.Target.from_triple(builder.module.triple)
    # No clever rewriting (opt=0): it could ask for functions Windows lacks.
    machine = target.create_target_machine(opt=0, reloc="pic", codemodel="small")
    return machine.emit_object(module)


def build(path):
    """Make an .exe next to the program and return its path."""
    if not path.endswith(".plain"):
        raise PlainError("The file name must end with .plain")
    if os.name != "nt" or platform.machine() != "AMD64":
        raise PlainError("The compiler only works on 64-bit Windows for now.")
    program = plain_linker.link(machine_code(plain.read_file(path)), "start")
    result = path[:-len(".plain")] + ".exe"
    with open(result, "wb") as file:
        file.write(program)
    return result
