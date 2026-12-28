# Plain

A small programming language written in simple English. "Plain" is a working name.

```
repeat 3 times
    say "Hello, World!"
```

Works on 64-bit Windows. To get it:

```bat
git clone https://github.com/Lone09Rider/plain-language.git
cd plain-language
install.cmd
```

Then open a new Command Prompt. Try the [lessons](lessons/README.md), starting with
`plain lessons\01_hello_world.plain`, and the [Chai Corner web app](lessons/web_app/chai_corner.plain):

![Chai Corner](lessons/web_app/screenshots/2_basket.png)

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md). Licensed under [MIT](LICENSE).

New here? Read the textbook: [book/Plain-Textbook.pdf](book/Plain-Textbook.pdf).

## Plain without Python (plain.exe)

`plain.exe` is Plain written in C. To use it you need nothing else: no Python, no other download.

Install it from Command Prompt (CMD), in this folder:

```bat
.\install.cmd
```

Then close that window, open a new Command Prompt, and run any program:

```bat
plain examples\hello.plain
plain build examples\hello.plain
```

`plain build` makes an `.exe` of your program, which runs on its own.

To remove it, delete the folder `%LOCALAPPDATA%\Programs\Plain` and take that folder out of your PATH.

What plain.exe has today: the whole core language (text, numbers, say, ask, decisions, loops,
actions, kinds, lists, tables, try), all the built-in packages (`math`, `text`, `list`, `files`,
`time`, `web`), and your own `.plain` packages.

**It turns your program into machine code.** The first time a group of lines runs, plain.exe writes
the processor's own instructions for it and runs those. Nothing else is needed for this.

- Done directly by the processor: sums with numbers, comparisons, `and` / `or` / `not`,
  `remember`, `change`, `if`, `while`, `repeat`, `count`, `stop`, `skip`, `give back`.
- Still done by the C code inside plain.exe: everything else, such as text, lists, tables, `say`,
  actions, kinds, files and web pages. These are no faster than before.

So loops that mostly count and calculate gain the most (about 3 to 5 times faster in our tests), and
programs that mostly show text gain little. `plain build` still puts your program's text inside the
`.exe`, which makes the machine code when it starts. Windows with an Intel or AMD 64-bit processor.
To run without machine code, add `--no-machine`.

A web program opens its page in your browser; add `--no-browser` to only print the address.

To rebuild plain.exe after changing `native\plain.c`, `native\machine.c` or `native\packages.c`, run `native\build.cmd`
(see [CONTRIBUTING.md](CONTRIBUTING.md) for the C compiler).

## Run a program with Python

```powershell
python plain.py examples\hello.plain
```

## The sentences Plain understands

| You write | What it does |
|---|---|
| `say "Hello"` | shows something |
| `ask "Your name?" and call it name` | asks a question and keeps the answer |
| `remember age as 20` | keeps a value |
| `change age to age + 1` | updates a value |
| `if age is at least 18` | does the indented lines when true |
| `otherwise if ...` / `otherwise` | the other choices |
| `repeat 3 times` | does the indented lines again |
| `how to greet someone` | teaches a new word; use it with `greet "Asha"` |
| `count i from 1 to 10 by 2` | loops with a number; counts down if the first is bigger |
| `while money is more than 0` | loops while true |
| `stop` / `skip` | leaves the loop / goes to the next round |
| `choose x` then `when 1, 2` / `otherwise` | picks by value |
| `try` / `if it fails and call it problem` | handles a problem |
| `fail with "Not enough money"` | reports your own problem |
| `note: ...` | a comment for people |

Compare with `is`, `is not`, `is more than`, `is less than`, `is at least`, `is at most`.
Join choices with `and`, `or`, `not`. Do maths with `+ - * /` or `plus minus times divided by`,
and `remainder`. Also `x is between 1 and 5` and `x is a number` (or `text`, `list`, `table`, a kind).

For several values, use commas: `how to introduce name, city` then `introduce "Asha", "Pune"`.

## Kinds (objects)

```
kind Animal
    has name
    has legs as 4
    how to speak
        say my name + " makes a sound"

kind Dog is an Animal
    how to speak
        tell parent to speak
        say "Woof"

make Dog "Tommy" and call it pet
tell pet to speak
change pet's legs to 3
say pet's legs
```

`kind` starts at the left edge. `make` takes one value for each part without a starting value,
then any others. Inside a kind, `my x` is the thing's own part and `me` is the thing.
Use `tell thing to action 1, 2 and call it r` to get an answer back. Things are shared:
two names for one thing see the same changes. Lists are copied.

## Packages

Put `use` at the very top, for example `use list, math`.

| Package | You write |
|---|---|
| `math` | `total of marks`, `average of marks`, `smallest of marks`, `largest of marks`, `random number from 1 to 6`, `price rounded` |
| `text` | `name in capitals`, `name in small letters`, `length of name`, `line split by ","`, `names joined with " and "` |
| `list` | `empty list`, `list of 1, 2, 3`, `add "milk" to shopping`, `remove "milk" from shopping`, `sort shopping`, `for each thing in shopping`, `shopping has "milk"`, `item number 1 of shopping`, `length of shopping`, `empty table`, `put 40 for "apple" in prices`, `value for "apple" in prices`, `keys of prices` |
| `files` | `save shopping to "list.txt"`, `lines of "list.txt"`, `contents of "list.txt"`, `if "list.txt" exists` |
| `time` | `wait 2 seconds`, `today`, `current time` |
| `web` | `page`, `heading`, `text`, `input`, `button`, `bullets` |

Files are read and saved in the same folder as your program. `save` replaces what the file had.

## Web pages

```
use web

remember clicks as 0

page "My Page"
    heading "Hello"
    text "Clicked " + clicks + " times"
    input "Your name" and call it name
    button "Greet me"
        when clicked
            change clicks to clicks + 1
            say "Hello " + name
```

Run it like any program and your browser opens the page. Press Ctrl+C to stop.
`say` inside a button shows the words on the page. The page is drawn again after each click.

The page works on your own computer only. Putting it on the internet is not possible yet.

## Your own packages

A package is one `.plain` file that teaches new words.

```
remember tax_percent as 5

how to add_tax amount
    give back amount + amount * tax_percent / 100
```

In a program:

```
use bill

add_tax 200 and call it price
say price
```

| To | Run |
|---|---|
| start a new package | `python plain.py new greetings` |
| install a friend's file | `python plain.py install C:\Users\you\Downloads\greetings.plain` |
| install from the internet | `python plain.py install https://.../greetings.plain` |
| see what you have | `python plain.py packages` |

- **To share:** send the `.plain` file, or put it online and send its `https` address.
- Installed packages go in the `packages` folder next to `plain.py`. A `packages` folder next to your program is looked in first.
- At the left edge a package may only have `use`, `remember`, `how to` and `kind`, so nothing runs just because you use it.
- A package's words can still read and save files when you call them. Read a stranger's package before you run it.
- Add `--replace` to install a newer copy. To remove one, delete its file.

## The AI helper

Say what you want in your own words, and the AI writes the Plain lines:

```powershell
python plain.py write "ask my marks and say if I passed" marks_check.plain
```

It shows the lines and asks before saving. It never runs them. Use the same command
on a saved file to change it; the old copy is kept as `.before`.

When a program goes wrong, ask for an explanation. This runs the program first:

```powershell
python plain.py why marks_check.plain
```

To set it up once:

1. `pip install anthropic`
2. Make an account at https://platform.claude.com (separate from a claude.ai plan).
3. Either sign in with `ant auth login` ([get the `ant` tool](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)),
   or create an API key and set it in your terminal as `ANTHROPIC_API_KEY`.

Each use costs a little money on your account. What you type and your program are sent to
Anthropic, so keep passwords and private details out of them. Everything else in Plain
works without the helper.

## Make an .exe

Turn a program into machine code that runs on its own:

```powershell
python plain.py build examples\hello_exe.plain
```

```powershell
examples\hello_exe.exe
```

The compiler knows numbers, text, yes/no, `say`, `ask`, `remember`, `change`, `if`,
`otherwise`, `repeat`, `while`, `count`, `stop`, `skip`, `choose`, `how to`, `try`, `fail with`
and kinds (`make`, `tell`), with `remainder`, `between` and `is a`, plus lists and tables
(`use list`). It does not yet build the other packages (math, text, files, time, web); run those
programs with `python plain.py`.

- It works on 64-bit Windows. Building needs `pip install llvmlite`; running the `.exe`
  needs neither that nor Python.
- Numbers must stay below 1,000,000,000,000,000. A longer number can still be typed and
  said, but not used in maths.
- An action may run inside itself about 1000 deep.
- Very long loops that make or say numbers or text use more and more memory.
- Windows or antivirus software may warn about an `.exe` that is new and not signed.

## Not there yet

A shared online list of packages.

## Rebuild the textbook

Edit `book/book.txt`, then run this (needs `pip install reportlab`). Every example is run as the book is made.

```powershell
python book\make_book.py
```

## Check that Plain works

```powershell
python -m unittest discover tests
```
