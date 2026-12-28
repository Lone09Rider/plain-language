"""The packages that come with Plain.

A package is one file that may offer four kinds of words:
  SENTENCES    lines that start with a word, like  add "milk" to shopping
  PREFIX       words before a value,          like  total of marks
  POSTFIX      words after a value,           like  name in capitals
  COMPARISONS  words that answer yes or no,   like  shopping has "milk"
"""
from . import files, lists, maths, texts, timing, web

PACKAGES = {"math": maths, "text": texts, "list": lists, "files": files, "time": timing,
            "web": web}


def collect(kind):
    """Join one kind of words from every package: words -> {package: builder}."""
    found = {}
    for name, module in PACKAGES.items():
        for words, builder in getattr(module, kind, {}).items():
            found.setdefault(words, {})[name] = builder
    return found
