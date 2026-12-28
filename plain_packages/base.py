"""Things the translator and every package share."""


class PlainError(Exception):
    def __init__(self, message, line=None):
        super().__init__(message)
        self.message = message
        self.line = line


class Thing:
    """Something made from a kind, like one particular Dog."""

    def __init__(self, kind):
        self.kind = kind
        self.fields = {}

    def __str__(self):
        inside = ", ".join(f"{name}: {brief(value)}" for name, value in self.fields.items())
        return a(self.kind.name) + (f" ({inside})" if inside else "")


def a(word):
    return ("an " if word[0].lower() in "aeiou" else "a ") + word


def brief(value):
    """Inside another thing, a thing is only named, so two friends cannot loop for ever."""
    return a(value.kind.name) if isinstance(value, Thing) else show(value)


def show(value):
    """How a value looks when Plain says it."""
    if value is True:
        return "yes"
    if value is False:
        return "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return ", ".join(show(item) for item in value) or "nothing"
    if isinstance(value, dict):
        return ", ".join(f"{show(k)}: {show(v)}" for k, v in value.items()) or "nothing"
    return str(value)


def to_value(text):
    """Text that looks like a number becomes a number; "007" and "nan" stay as text."""
    for convert in (int, float):
        try:
            if str(convert(text)) == text and text.lstrip("-") not in ("nan", "inf"):
                return convert(text)
        except ValueError:
            pass
    return text


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def need_list(value, line):
    if not isinstance(value, list):
        raise PlainError(f'I need a list here, but got "{show(value)}".', line)
    return value
