"""use files

File names are looked for in the same folder as your program.
"""
import os

from .base import PlainError, show, to_value


def reader(split):
    def build(parser):
        name, line, folder = parser.single(), parser.line, parser.folder

        def run(variables):
            file_name = show(name(variables))
            try:
                with open(os.path.join(folder, file_name), encoding="utf-8-sig") as file:
                    text = file.read()
            except (OSError, UnicodeDecodeError):
                raise PlainError(f'I cannot read the file "{file_name}".', line)
            return [to_value(row) for row in text.splitlines()] if split else text

        return run

    return build


def exists(left, line, folder):
    return lambda variables: os.path.isfile(os.path.join(folder, show(left(variables))))


def save(program, number, indent, rest):
    parser = program.parser(rest, number)
    value = parser.either()
    if not parser.take("to"):
        raise PlainError('Write it like this: save shopping to "list.txt"', number)
    name = parser.whole()

    def run(running, variables):
        content, file_name = value(variables), show(name(variables))
        rows = content if isinstance(content, list) else [content]
        try:
            with open(os.path.join(program.folder, file_name), "w", encoding="utf-8") as file:
                file.write("".join(show(row) + "\n" for row in rows))
        except OSError:
            raise PlainError(f'I cannot save the file "{file_name}".', number)

    return ("do", run)


SENTENCES = {"save": save}
PREFIX = {("contents", "of"): reader(False), ("lines", "of"): reader(True)}
QUESTIONS = {("exists",): exists}
