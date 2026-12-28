"""use math"""
import random

from .base import PlainError, is_number, need_list


def of_numbers(phrase, work):
    def build(parser):
        source, line = parser.single(), parser.line

        def run(variables):
            numbers = need_list(source(variables), line)
            if not all(is_number(n) for n in numbers):
                raise PlainError(f"'{phrase}' needs a list with only numbers.", line)
            if not numbers and phrase != "total of":
                raise PlainError(f"'{phrase}' needs a list that is not empty.", line)
            return work(numbers)

        return run

    return build


def random_number(parser):
    low = parser.sum()
    if not parser.take("to"):
        raise PlainError("Write it like this: random number from 1 to 10", parser.line)
    high, line = parser.sum(), parser.line

    def run(variables):
        a, b = low(variables), high(variables)
        if not (isinstance(a, int) and isinstance(b, int) and a <= b):
            raise PlainError("A random number needs two whole numbers, smaller first.", line)
        return random.randint(a, b)

    return run


def rounded(parser, left):
    line = parser.line

    def run(variables):
        value = left(variables)
        if not is_number(value):
            raise PlainError("Only a number can be rounded.", line)
        return int(value + 0.5) if value >= 0 else -int(0.5 - value)

    return run


PREFIX = {
    ("total", "of"): of_numbers("total of", sum),
    ("average", "of"): of_numbers("average of", lambda n: sum(n) / len(n)),
    ("smallest", "of"): of_numbers("smallest of", min),
    ("largest", "of"): of_numbers("largest of", max),
    ("random", "number", "from"): random_number,
}

POSTFIX = {("rounded",): rounded}
