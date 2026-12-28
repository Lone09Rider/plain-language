# Contributing to Plain

Ideas, bug reports and pull requests are welcome.

## Where things are

| Folder | What is in it |
|---|---|
| `native/` | plain.exe, written in C (`plain.c`, `packages.c`, `machine.c`) |
| `plain.py`, `plain_packages/` | the Python version of the language |
| `tests/` | tests, including ones that check both versions give the same output |
| `lessons/`, `examples/` | programs written in Plain |
| `book/` | the textbook |

## Build and test

1. Download [w64devkit](https://github.com/skeeto/w64devkit/releases) (64-bit) and unpack it so that
   `tools\gcc\w64devkit\bin\gcc.exe` exists.
2. Build: `native\build.cmd`
3. Test: `python -m unittest discover tests`

## Rules

- Keep it simple: new words should read like plain English.
- A change to the language goes in both the C and the Python version, with a test.
- A new package can be a single `.plain` file. See "Your own packages" in the README.
