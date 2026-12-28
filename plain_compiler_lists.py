"""Lists and tables ('use list') for the compiler.

Both are one block of memory: how many are in it, how much room it has, the
items (a table's keys) and, for a table, the values. A list value only points
at its block, so every name that holds the list sees the same one.
"""
import re
from contextlib import contextmanager

import plain
from plain_packages.base import PlainError

LIST, TABLE = 7, 8   # the next kinds of value after those in plain_compiler

# Places in the block.
COUNT, ROOM, ITEMS, VALUES = range(4)


class Lists:
    """The part of Builder that knows about lists and tables."""

    # ------------------------------------------------------------- helpers

    @contextmanager
    def turns(self, count):
        """A loop inside a runtime function: the number goes 0, 1, 2, ..."""
        start = self.at.block
        check = self.at.append_basic_block("turn")
        inside = self.at.append_basic_block("turn.body")
        after = self.at.append_basic_block("turn.done")
        self.at.branch(check)
        self.at.position_at_end(check)
        number = self.at.phi(self.int)
        number.add_incoming(self.int(0), start)
        self.at.cbranch(self.at.icmp_signed("<", number, count), inside, after)
        self.at.position_at_end(inside)
        yield number
        number.add_incoming(self.at.add(number, self.int(1)), self.at.block)
        self.at.branch(check)
        self.at.position_at_end(after)

    def block(self, value):
        return self.at.bitcast(self.words(value), self.block_type.as_pointer())

    def field_of(self, block, field):
        return self.at.gep(block, [self.int(0), self.int(field)])

    def count_of(self, value):
        return self.at.load(self.field_of(self.block(value), COUNT))

    def entry(self, value, number, field=ITEMS):
        items = self.at.load(self.field_of(self.block(value), field))
        return self.at.gep(items, [number])

    def bytes_for(self, count, kind):
        one = self.at.gep(self.null(kind.as_pointer()), [self.int(1)])
        return self.at.mul(self.at.ptrtoint(one, self.size),
                           self.at.zext(count, self.size))

    def say_no(self, wrong, line, *parts):
        """Fail with a message made of fixed words and values.

        A value is only written out once something has gone wrong: doing it
        every time would write out the whole list on every 'add'.
        """
        with self.at.if_then(wrong, likely=False):
            words = [part if isinstance(part, str) else self.run("show", part)
                     for part in parts]
            self.run("fail", self.sentence(*words), line)

    def copied(self, value):
        """Remembering a list makes a new list, not a second name for the old one."""
        return self.run("copy", value) if "list" in self.used else value

    # ------------------------------------------- functions for lists

    def write_lists(self):
        value, string, whole = self.value_type, self.string, self.int
        self.block_type = self.ir.LiteralStructType(
            [whole, whole, value.as_pointer(), value.as_pointer()])
        self.function("same", self.bit, [value, value])  # maths and 'is' need these early
        self.function("both_lists", value, [value, value])
        self.function("keys", value, [value, whole])
        self.function("letters", value, [value])

    def finish_lists(self):
        value, string, whole = self.value_type, self.string, self.int
        line_type = whole

        kind, = self.define("new_block", value, [whole])
        size = self.bytes_for(self.int(1), self.block_type)
        memory = self.call("calloc", string, [self.size, self.size], self.size(1), size)
        self.at.ret(self.make(kind, self.number(1), memory))

        # Add one entry at the end. A list ignores the second value.
        holder, item, other = self.define("push", self.nothing, [value, value, value])
        block = self.block(holder)
        count = self.count_of(holder)
        room = self.at.load(self.field_of(block, ROOM))
        with self.at.if_then(self.at.icmp_signed("==", count, room)):
            bigger = self.at.add(self.at.mul(room, whole(2)), whole(4))
            self.at.store(bigger, self.field_of(block, ROOM))
            for field in (ITEMS, VALUES):
                old = self.at.bitcast(self.at.load(self.field_of(block, field)), string)
                new = self.call("realloc", string, [string, self.size], old,
                                self.bytes_for(bigger, value))
                self.at.store(self.at.bitcast(new, value.as_pointer()),
                              self.field_of(block, field))
        self.at.store(item, self.entry(holder, count))
        self.at.store(other, self.entry(holder, count, VALUES))
        self.at.store(self.at.add(count, whole(1)), self.field_of(block, COUNT))
        self.at.ret_void()

        holder, place = self.define("remove_at", self.nothing, [value, whole])
        last = self.at.sub(self.count_of(holder), whole(1))
        with self.turns(self.at.sub(last, place)) as turn:
            here = self.at.add(place, turn)
            after = self.at.add(here, whole(1))
            for field in (ITEMS, VALUES):
                moved = self.at.load(self.entry(holder, after, field))
                self.at.store(moved, self.entry(holder, here, field))
        self.at.store(last, self.field_of(self.block(holder), COUNT))
        self.at.ret_void()

        # Where `wanted` is among the items (a table's keys), or -1.
        holder, wanted = self.define("index_of", whole, [value, value])
        with self.turns(self.count_of(holder)) as turn:
            item = self.at.load(self.entry(holder, turn))
            found = self.run("truth", self.run("is==", item, wanted, whole(0)))
            with self.at.if_then(found):
                self.at.ret(turn)
        self.at.ret(whole(-1))

        first, second = self.define("same", self.bit, [value, value])
        different = self.at.icmp_signed("!=", self.kind(first), self.kind(second))
        with self.at.if_then(different):
            self.at.ret(self.bit(0))
        count = self.count_of(first)
        with self.at.if_then(self.at.icmp_signed("!=", count, self.count_of(second))):
            self.at.ret(self.bit(0))
        with self.at.if_then(self.is_kind(first, LIST)):
            with self.turns(count) as turn:
                a = self.at.load(self.entry(first, turn))
                b = self.at.load(self.entry(second, turn))
                equal = self.run("truth", self.run("is==", a, b, whole(0)))
                with self.at.if_then(self.at.not_(equal)):
                    self.at.ret(self.bit(0))
            self.at.ret(self.bit(1))
        with self.turns(count) as turn:
            key = self.at.load(self.entry(first, turn))
            place = self.run("index_of", second, key)
            with self.at.if_then(self.at.icmp_signed("<", place, whole(0))):
                self.at.ret(self.bit(0))
            a = self.at.load(self.entry(first, turn, VALUES))
            b = self.at.load(self.entry(second, place, VALUES))
            equal = self.run("truth", self.run("is==", a, b, whole(0)))
            with self.at.if_then(self.at.not_(equal)):
                self.at.ret(self.bit(0))
        self.at.ret(self.bit(1))

        given, = self.define("copy", value, [value])
        with self.at.if_then(self.at.not_(self.is_kind(given, LIST))):
            self.at.ret(given)
        new = self.run("new_block", whole(LIST))
        with self.turns(self.count_of(given)) as turn:
            item = self.at.load(self.entry(given, turn))
            self.run("push", new, item, item)
        self.at.ret(new)

        first, second = self.define("both_lists", value, [value, value])
        new = self.run("copy", first)
        with self.turns(self.count_of(second)) as turn:
            item = self.at.load(self.entry(second, turn))
            self.run("push", new, item, item)
        self.at.ret(new)

        # How a list or a table is said: every piece first, then joined once.
        given, = self.define("show_block", string, [value])
        count = self.count_of(given)
        with self.at.if_then(self.at.icmp_signed("==", count, whole(0))):
            self.at.ret(self.text("nothing"))
        pieces = self.at.bitcast(
            self.space(self.bytes_for(count, string)), string.as_pointer())
        total = self.at.alloca(self.size)
        self.at.store(self.size(1), total)
        table = self.is_kind(given, TABLE)
        with self.turns(count) as turn:
            item = self.at.load(self.entry(given, turn))
            said = self.run("show", item)
            start = self.at.block
            with self.at.if_then(table):
                held = self.at.load(self.entry(given, turn, VALUES))
                pair = self.sentence(said, ": ", self.run("show", held))
                end = self.at.block
            piece = self.at.phi(string)
            piece.add_incoming(said, start)
            piece.add_incoming(pair, end)
            self.at.store(piece, self.at.gep(pieces, [turn]))
            longer = self.at.add(self.length(piece), self.size(2))
            self.at.store(self.at.add(self.at.load(total), longer), total)
        result = self.space(self.at.load(total))
        spot = self.at.alloca(string)
        self.at.store(result, spot)
        with self.turns(count) as turn:
            with self.at.if_then(self.at.icmp_signed(">", turn, whole(0))):
                here = self.at.load(spot)
                self.call("strcpy", string, [string, string], here, self.text(", "))
                self.at.store(self.at.gep(here, [whole(2)]), spot)
            piece = self.at.load(self.at.gep(pieces, [turn]))
            here = self.at.load(spot)
            self.call("strcpy", string, [string, string], here, piece)
            self.at.store(self.at.gep(here, [self.length(piece)]), spot)
        self.at.ret(result)

        given, line = self.define("need_list", self.nothing, [value, line_type])
        self.say_no(self.at.not_(self.is_kind(given, LIST)), line,
                    'I need a list here, but got "', given, '".')
        self.at.ret_void()

        given, line = self.define("need_table", self.nothing, [value, line_type])
        self.say_no(self.at.not_(self.is_kind(given, TABLE)), line,
                    'I need a table here, but got "', given, '".')
        self.at.ret_void()

        given, line = self.define("need_key", self.nothing, [value, line_type])
        fine = self.is_kind(given, *self.key_kinds)
        self.say_no(self.at.not_(fine), line, "A table finds things by a text or a number.")
        self.at.ret_void()

        holder, wanted, line = self.define("has", value, [value, value, line_type])
        with self.at.if_then(self.is_kind(holder, TABLE)):
            self.run("need_key", wanted, line)
        with self.at.if_then(self.is_kind(holder, LIST, TABLE)):
            place = self.run("index_of", holder, wanted)
            self.at.ret(self.yes_or_no(self.at.icmp_signed(">=", place, whole(0))))
        inside = self.call("strstr", string, [string, string],
                           self.run("show", holder), self.run("show", wanted))
        self.at.ret(self.yes_or_no(
            self.at.icmp_unsigned("!=", inside, self.null(string))))

        position, holder, line = self.define("item", value, [value, value, line_type])
        self.run("need_list", holder, line)
        count = self.count_of(holder)
        number = self.num(position)
        whole_number = self.is_kind(position, *self.whole_kinds)
        low = self.at.fcmp_ordered("<", number, self.number(1))
        high = self.at.fcmp_ordered(">", number, self.at.sitofp(count, self.double))
        wrong = self.at.or_(self.at.not_(whole_number), self.at.or_(low, high))
        with self.at.if_then(wrong, likely=False):
            self.run("fail", self.sentence(
                "There is no item number ", self.run("show", position), ". The list has ",
                self.run("number_text", self.at.sitofp(count, self.double)), "."), line)
        place = self.at.sub(self.at.fptosi(number, whole), whole(1))
        self.at.ret(self.at.load(self.entry(holder, place)))

        key, table, line = self.define("value_for", value, [value, value, line_type])
        self.run("need_key", key, line)
        self.run("need_table", table, line)
        place = self.run("index_of", table, key)
        self.say_no(self.at.icmp_signed("<", place, whole(0)), line,
                    'The table has nothing for "', key, '".')
        self.at.ret(self.at.load(self.entry(table, place, VALUES)))

        given, = self.define("how_long", value, [value])
        with self.at.if_then(self.is_kind(given, LIST, TABLE)):
            self.at.ret(self.make(WHOLE_KIND, self.at.sitofp(self.count_of(given), self.double)))
        words = self.run("show", given)
        letters = self.at.alloca(whole)
        self.at.store(whole(0), letters)
        size = self.at.trunc(self.length(words), whole)
        with self.turns(size) as turn:
            byte = self.at.load(self.at.gep(words, [turn]))
            top = self.at.and_(byte, self.byte(0xC0))
            starts = self.at.icmp_unsigned("!=", top, self.byte(0x80))
            more = self.at.add(self.at.load(letters), self.at.zext(starts, whole))
            self.at.store(more, letters)
        self.at.ret(self.make(WHOLE_KIND, self.at.sitofp(self.at.load(letters), self.double)))

        item, target, line = self.define("add_to", self.nothing, [value, value, line_type])
        self.run("need_list", target, line)
        self.run("push", target, item, item)
        self.at.ret_void()

        item, target, line = self.define("remove_from", self.nothing,
                                         [value, value, line_type])
        with self.at.if_then(self.is_kind(target, TABLE)):
            self.run("need_key", item, line)
            place = self.run("index_of", target, item)
            self.say_no(self.at.icmp_signed("<", place, whole(0)), line,
                        '"', item, '" is not in the table.')
            self.run("remove_at", target, place)
            self.at.ret_void()
        self.run("need_list", target, line)
        place = self.run("index_of", target, item)
        self.say_no(self.at.icmp_signed("<", place, whole(0)), line,
                    '"', item, '" is not in the list.')
        self.run("remove_at", target, place)
        self.at.ret_void()

        item, key, table, line = self.define("put_in", self.nothing,
                                             [value, value, value, line_type])
        self.say_no(self.at.not_(self.is_kind(table, TABLE)), line,
                    "I can only put things in a table. Start with: "
                    "remember prices as empty table")
        kept = self.run("copy", item)
        self.run("need_key", key, line)
        place = self.run("index_of", table, key)
        with self.at.if_then(self.at.icmp_signed("<", place, whole(0))):
            self.run("push", table, key, kept)
            self.at.ret_void()
        self.at.store(kept, self.entry(table, place, VALUES))
        self.at.ret_void()

        self.write_sort()

        # What 'for each' goes through: a copy, so the loop may change the list.
        given, line = self.define("snapshot", value, [value, line_type])
        with self.at.if_then(self.is_kind(given, LIST)):
            self.at.ret(self.run("copy", given))
        with self.at.if_then(self.is_kind(given, TABLE)):
            self.at.ret(self.run("keys", given, line))
        with self.at.if_then(self.is_kind(given, self.text_kind)):
            self.at.ret(self.run("letters", given))
        self.run("need_list", given, line)
        self.at.ret(given)

        given, line = self.define("keys", value, [value, line_type])
        self.run("need_table", given, line)
        new = self.run("new_block", whole(LIST))
        with self.turns(self.count_of(given)) as turn:
            key = self.at.load(self.entry(given, turn))
            self.run("push", new, key, key)
        self.at.ret(new)

        given, = self.define("letters", value, [value])
        new = self.run("new_block", whole(LIST))
        words = self.words(given)
        size = self.at.trunc(self.length(words), whole)
        start = self.at.alloca(whole)
        self.at.store(whole(0), start)
        with self.turns(size) as turn:
            after = self.at.add(turn, whole(1))
            top = self.at.and_(self.at.load(self.at.gep(words, [after])), self.byte(0xC0))
            ends = self.at.icmp_unsigned("!=", top, self.byte(0x80))
            with self.at.if_then(ends):
                first = self.at.load(start)
                wide = self.at.zext(self.at.sub(after, first), self.size)
                letter = self.call("calloc", string, [self.size, self.size],
                                   self.at.add(wide, self.size(1)), self.size(1))
                self.call("memcpy", string, [string, string, self.size],
                          letter, self.at.gep(words, [first]), wide)
                item = self.make(self.text_kind, text=letter)
                self.run("push", new, item, item)
                self.at.store(after, start)
        self.at.ret(new)

    def write_sort(self):
        value, string, whole = self.value_type, self.string, self.int

        # qsort calls this with two places in the list.
        left, right = self.define("in_order", whole, [string, string])
        a = self.at.load(self.at.bitcast(left, value.as_pointer()))
        b = self.at.load(self.at.bitcast(right, value.as_pointer()))
        with self.at.if_then(self.is_kind(a, self.text_kind)):
            self.at.ret(self.order(self.words(a), self.words(b)))
        more = self.at.zext(self.at.fcmp_ordered(">", self.num(a), self.num(b)), whole)
        less = self.at.zext(self.at.fcmp_ordered("<", self.num(a), self.num(b)), whole)
        self.at.ret(self.at.sub(more, less))
        compare = self.module.globals["in_order"]

        given, line = self.define("sort_list", self.nothing, [value, whole])
        self.run("need_list", given, line)
        count = self.count_of(given)
        with self.at.if_then(self.at.icmp_signed("<", count, whole(2))):
            self.at.ret_void()
        first = self.at.load(self.entry(given, whole(0)))
        texts = self.is_kind(first, self.text_kind)
        with self.turns(count) as turn:
            item = self.at.load(self.entry(given, turn))
            text = self.is_kind(item, self.text_kind)
            number = self.is_kind(item, *self.number_kinds)
            fine = self.at.select(texts, text, number)
            self.say_no(self.at.not_(fine), line,
                        "I cannot sort a list that mixes text and numbers.")
            self.stop_if(self.is_kind(item, self.big_kind), self.too_big, line)
        items = self.at.bitcast(self.at.load(self.field_of(self.block(given), ITEMS)), string)
        sorter = self.function("qsort", self.nothing,
                               [string, self.size, self.size, compare.type])
        each = self.bytes_for(whole(1), value)
        self.at.call(sorter, [items, self.at.zext(count, self.size), each, compare])
        self.at.ret_void()

    # --------------------------------------------------------- expressions

    def list_value(self, parser):
        """The words that 'use list' adds in front of a value, if they come next."""
        line = self.int(parser.line)
        for words, kind in ((("empty", "list"), LIST), (("empty", "table"), TABLE)):
            if parser.take(*words):
                return self.run("new_block", self.int(kind))
        if parser.take("list", "of"):
            items = [self.either(parser)]
            while parser.take(","):
                items.append(self.either(parser))
            new = self.run("new_block", self.int(LIST))
            for item in items:
                self.run("push", new, item, item)
            return new
        if parser.take("item", "number"):
            position = self.sum(parser)
            parser.take("of")
            return self.run("item", position, self.single(parser), line)
        if parser.take("value", "for"):
            key = self.sum(parser)
            parser.take("in")
            return self.run("value_for", key, self.single(parser), line)
        if parser.take("keys", "of"):
            return self.run("keys", self.single(parser), line)
        if parser.take("length", "of"):
            return self.run("how_long", self.single(parser))
        return None

    # ---------------------------------------------------------- statements

    def list_line(self, word, rest, body, number):
        """add, remove, sort, put and for each"""
        line = self.int(number)
        if word in ("add", "remove"):
            parser = self.parser(rest, number)
            item = self.either(parser)
            parser.take("to" if word == "add" else "from")
            self.run("add_to" if word == "add" else "remove_from",
                     item, self.single(parser), line)
        elif word == "put":
            parser = self.parser(rest, number)
            value = self.either(parser)
            parser.take("for")
            key = self.sum(parser)
            parser.take("in")
            self.run("put_in", value, key, self.single(parser), line)
        elif word == "sort":
            if re.fullmatch(plain.NAME, rest):
                target = self.at.load(self.find(
                    rest, number, f"I don't know '{rest}' yet. Start with: "
                                  f"remember {rest} as empty list"))
            else:
                target = self.single(self.parser(rest, number))
            self.run("sort_list", target, line)
        else:
            match = re.fullmatch(rf"each\s+({plain.NAME[1:-1]})\s+in\s+(.+)", rest)
            if not match:
                raise PlainError("Write it like this: for each item in shopping", number)
            items = self.run("snapshot", self.value(match[2], number), line)
            count = self.at.sitofp(self.count_of(items), self.double)

            def turn(current):
                place = self.at.fptosi(current, self.int)
                self.keep(match[1], self.at.load(self.entry(items, place)))

            self.counted(self.number(0), self.number(1),
                         lambda done: self.at.fcmp_ordered("<", done, count), body, turn)


WHOLE_KIND = 1  # the same as plain_compiler.WHOLE
