"""use text"""
from .base import PlainError, need_list, show


def changed(work):
    def build(parser, left):
        return lambda variables: work(show(left(variables)))

    return build


def length(parser):
    source = parser.single()

    def run(variables):
        value = source(variables)
        return len(value if isinstance(value, (list, dict)) else show(value))

    return run


def split_by(parser, left):
    mark, line = parser.single(), parser.line

    def run(variables):
        divider = show(mark(variables))
        if not divider:
            raise PlainError("I cannot split by an empty text.", line)
        return show(left(variables)).split(divider)

    return run


def joined_with(parser, left):
    mark, line = parser.single(), parser.line

    def run(variables):
        items = need_list(left(variables), line)
        return show(mark(variables)).join(show(item) for item in items)

    return run


PREFIX = {("length", "of"): length}

POSTFIX = {
    ("in", "capitals"): changed(str.upper),
    ("in", "small", "letters"): changed(str.lower),
    ("split", "by"): split_by,
    ("joined", "with"): joined_with,
}
