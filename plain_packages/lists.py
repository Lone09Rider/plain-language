"""use list"""
import re

from .base import PlainError, need_list, show
from .texts import length

NAME = r"[A-Za-z_]\w*"


def place(program, text, number):
    """Where a list lives: a name, or something like  my tricks  or  pet's tricks."""
    if not re.fullmatch(NAME, text):
        parser = program.parser(text, number)
        value = parser.single()
        parser.finish()
        return value

    def named(variables):
        if text not in variables:
            raise PlainError(f"I don't know '{text}' yet. Start with: "
                             f"remember {text} as empty list", number)
        return variables[text]

    return named


def empty_table(parser):
    return lambda variables: {}


def check_key(key, line):
    if not isinstance(key, (str, int, float)) or isinstance(key, bool):
        raise PlainError("A table finds things by a text or a number.", line)
    return key


def value_for(parser):
    key = parser.sum()
    if not parser.take("in"):
        raise PlainError('Write it like this: value for "apple" in prices', parser.line)
    source, line = parser.single(), parser.line

    def run(variables):
        table, wanted = source(variables), check_key(key(variables), line)
        if not isinstance(table, dict):
            raise PlainError(f'I need a table here, but got "{show(table)}".', line)
        if wanted not in table:
            raise PlainError(f'The table has nothing for "{show(wanted)}".', line)
        return table[wanted]

    return run


def keys_of(parser):
    source, line = parser.single(), parser.line

    def run(variables):
        table = source(variables)
        if not isinstance(table, dict):
            raise PlainError(f'I need a table here, but got "{show(table)}".', line)
        return list(table)

    return run


def put(program, number, indent, rest):
    parser = program.parser(rest, number)
    value = parser.either()
    if not parser.take("for"):
        raise PlainError('Write it like this: put 40 for "apple" in prices', number)
    key = parser.sum()
    if not parser.take("in"):
        raise PlainError('Write it like this: put 40 for "apple" in prices', number)
    target = parser.single()
    parser.finish()

    def run(running, variables):
        table = target(variables)
        if not isinstance(table, dict):
            raise PlainError("I can only put things in a table. Start with: "
                             "remember prices as empty table", number)
        item = value(variables)
        table[check_key(key(variables), number)] = list(item) if isinstance(item, list) else item

    return ("do", run)


def empty_list(parser):
    return lambda variables: []


def list_of(parser):
    items = [parser.either()]
    while parser.take(","):
        items.append(parser.either())
    return lambda variables: [item(variables) for item in items]


def item_number(parser):
    position = parser.sum()
    if not parser.take("of"):
        raise PlainError("Write it like this: item number 1 of shopping", parser.line)
    source, line = parser.single(), parser.line

    def run(variables):
        items = need_list(source(variables), line)
        number = position(variables)
        if not isinstance(number, int) or not 1 <= number <= len(items):
            raise PlainError(f"There is no item number {show(number)}. "
                             f"The list has {len(items)}.", line)
        return items[number - 1]

    return run


def has(left, right, line):
    def run(variables):
        holder, wanted = left(variables), right(variables)
        if isinstance(holder, dict):
            return check_key(wanted, line) in holder
        if isinstance(holder, list):
            return wanted in holder
        return show(wanted) in show(holder)

    return run


def add_or_remove(verb, joiner):
    def build(program, number, indent, rest):
        parser = program.parser(rest, number)
        value = parser.either()
        if not parser.take(joiner) or parser.peek() == (None, None):
            raise PlainError(f'Write it like this: {verb} "milk" {joiner} shopping', number)
        target = parser.single()
        parser.finish()

        def run(running, variables):
            item, items = value(variables), target(variables)
            if verb == "remove" and isinstance(items, dict):
                if check_key(item, number) not in items:
                    raise PlainError(f'"{show(item)}" is not in the table.', number)
                del items[item]
                return
            items = need_list(items, number)
            if verb == "add":
                items.append(item)
            elif item in items:
                items.remove(item)
            else:
                raise PlainError(f'"{show(item)}" is not in the list.', number)

        return ("do", run)

    return build


def sort(program, number, indent, rest):
    if not rest:
        raise PlainError("Write it like this: sort shopping", number)
    target = place(program, rest, number)

    def run(running, variables):
        items = need_list(target(variables), number)
        try:
            items.sort()
        except TypeError:
            raise PlainError("I cannot sort a list that mixes text and numbers.", number)

    return ("do", run)


def for_each(program, number, indent, rest):
    match = re.fullmatch(rf"each\s+({NAME})\s+in\s+(.+)", rest)
    if not match:
        raise PlainError("Write it like this: for each item in shopping", number)
    name = program.check_name(match[1], number)
    source = program.parser(match[2], number).whole()
    body = program.loop_block(number, indent)

    def run(running, variables):
        items = source(variables)
        if not isinstance(items, (str, dict)):  # letters of a text, names in a table
            need_list(items, number)
        try:
            for item in list(items):
                variables[name] = item
                running.loops[name] = item  # so a button made here remembers its item
                if not running.round(body, variables):
                    break
        finally:
            running.loops.pop(name, None)

    return ("do", run)


SENTENCES = {
    "add": add_or_remove("add", "to"),
    "remove": add_or_remove("remove", "from"),
    "sort": sort,
    "for": for_each,
    "put": put,
}
PREFIX = {("empty", "list"): empty_list, ("list", "of"): list_of,
          ("item", "number"): item_number, ("length", "of"): length,
          ("empty", "table"): empty_table, ("value", "for"): value_for,
          ("keys", "of"): keys_of}
COMPARISONS = {("has",): has}
