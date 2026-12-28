"""Making, installing and listing packages."""
import os
import re
from urllib.request import urlopen

import plain
from plain_packages import PACKAGES
from plain_packages.base import PlainError

BIGGEST = 200_000  # characters; a package is a small text file

TEMPLATE = """note: the {name} package
note: teach new words with 'how to', and use 'give back' to return an answer

how to {name}_hello person
    say "Hello " + person + " from {name}"
"""


def check_name(name):
    if not re.fullmatch(plain.NAME, name):
        raise PlainError(f"'{name}' cannot be a package name. Use letters, numbers and _")
    if name in PACKAGES or name in plain.RESERVED:
        raise PlainError(f"'{name}' is already used by Plain. Pick another name.")
    return name


def save(name, source, replace):
    path = os.path.join(plain.LIBRARY, name + ".plain")
    if os.path.exists(path) and not replace:
        raise PlainError(f"You already have '{name}'. Add --replace to overwrite it.")
    os.makedirs(plain.LIBRARY, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(source)
    return path


def new(name):
    path = save(check_name(name), TEMPLATE.format(name=name), False)
    print(f"Made {path}\nOpen it and add your own words. Then in a program write: use {name}")


def fetch(source):
    """Get the text of a package from a file on this computer or an https address."""
    if source.startswith("http://"):
        raise PlainError("Use an https:// address, so nobody can change the package on the way.")
    if not source.startswith("https://"):
        return plain.read_file(source)
    try:
        with urlopen(source, timeout=20) as answer:
            data = answer.read(BIGGEST + 1)
        return data.decode("utf-8-sig")
    except (OSError, ValueError) as problem:
        raise PlainError(f"I could not download it: {problem}")


def install(source, replace=False):
    file_name = re.split(r"[/\\]", source.split("?")[0])[-1]
    if not file_name.endswith(".plain"):
        raise PlainError("A package is a file ending in .plain")
    name = check_name(file_name[:-len(".plain")])
    text = fetch(source)
    if len(text) > BIGGEST:
        raise PlainError("That file is too big to be a package.")
    folder = plain.LIBRARY if source.startswith("https://") else os.path.dirname(
        os.path.abspath(source))
    # Read it through before keeping it. This checks the lines; it runs none of the actions.
    package = plain.Program(text, folder, name, folder)
    path = save(name, text, replace)
    words = [word for word, action in package.actions.items() if action[2] is package]
    print(f"Installed '{name}' in {path}")
    words += [kind for kind, made in package.kinds.items() if made.home is package]
    print(f"It teaches: {', '.join(words) or 'nothing yet'}")
    risky = sorted(package.used & {"files", "web"})
    if risky:
        print(f"Note: it uses {', '.join(risky)}. Read it before you run it, "
              "if you do not trust who made it.")


def show_all():
    print("Built in: " + ", ".join(PACKAGES))
    found = []
    if os.path.isdir(plain.LIBRARY):
        found = sorted(f[:-6] for f in os.listdir(plain.LIBRARY) if f.endswith(".plain"))
    print("Installed: " + (", ".join(found) or "none yet"))
