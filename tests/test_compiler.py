"""Build real .exe files and check they say what `python plain.py` says."""
import importlib.util
import os
import platform
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plain
import plain_compiler
from plain_packages.base import PlainError

CAN_BUILD = (os.name == "nt" and platform.machine() == "AMD64"
             and importlib.util.find_spec("llvmlite") is not None)

PROGRAM = '''remember total as 0
remember n as 1
repeat 5 times
    change total to total + n
    change n to n + 1
say "Total: " + total
say total / 4
say 0.1 + 0.2
say 920 / 99.51
say 2.5 * 4 - 10
say "नमस्ते " + yes
if total is more than 100
    say "big"
otherwise if total is 15 and not no
    say "fifteen"
otherwise
    say "other"
say "apple" is less than "banana"
say no and 1 / 0 is 1
say 10 / (total - 15)
'''

# What a person types, and the program that asks for it.
TYPED = '''remember count as 0
how to greet person
    change count to count + 1
    say "Hello " + person
how to factorial n
    if n is at most 1
        give back 1
    factorial n - 1 and call it rest
    give back n * rest
ask "Your name?" and call it name
greet name
ask "A number?" and call it n
factorial n and call it result
say result
ask "Code?" and call it code
say code
say count
ask "More?" and call it more
'''


LOOPS = '''remember n as 0
while n is less than 10
    change n to n + 1
    if n is 2
        skip
    if n is 6
        stop
    say n
count i from 1 to 3
    say i
count i from 10 to 4 by 3
    say i
count i from 1 to 6 by 2
    repeat 4 times
        if i is 3
            skip
        stop
    if i is 3
        skip
    count j from i to 1
        if j is 2
            stop
        say i + "," + j
say "after " + i
repeat 3 times
    say "once"
    stop
count day from 1 to 5
    choose day
        when 1
            say "Monday"
        when 2, 3
            say "middle"
        when "4", 2 + 2
            say "four"
        otherwise
            say "other"
choose "b"
    when "a", 1 / 1
        say "no"
    when "b", 1 / 0
        say "yes, and 1 / 0 was never worked out"
choose 7
    when 1
        say "nothing matches"
say "end"
'''

CONDITIONS = '''say 15 is between 13 and 19
say 5 is not between 13 and 19
say 13 is between 13 and 13
say "b" is between "a" and "c"
say 17 remainder 5
say (0 - 17) remainder 5
say 17 remainder (0 - 5)
say (0 - 15) remainder 5
say 5.5 remainder 2
say 100 remainder 7 * 3
say 1 is a number
say "1" is a number
say "1" is a text
say yes is a number
say 2.5 is not a number
say 1 is a list
say "x" is not a Dog
remember a as 4
if a remainder 2 is 0 and a is between 1 and 9
    say "even and small"
'''

# 'give back' inside a loop, and an action that takes one of the newer words as its name.
INSIDE = '''remember i as 100
how to first_over limit
    count i from 1 to 100
        if i * i is more than limit
            give back i
    give back 0
how to stop
    say "my own stop"
first_over 50 and call it found
say found
say i
stop
'''


# Kinds, then things made from them.
DOG = '''kind Animal
    has name
    has sound as "..."
    how to speak
        say my name + " says " + my sound
    how to rename new
        change my name to new
        give back me
kind Dog is an Animal
    has sound as "Woof"
    has tricks as 0
    has friend as "none"
    how to speak
        tell parent to speak
        say "and wags"
    how to learn
        change my tricks to my tricks + 1
        give back my tricks
    how to twice
        tell me to learn
        tell me to learn and call it n
        give back n
kind Empty is an Animal
'''

OBJECTS = DOG + '''make Dog "Tommy" and call it pet
make Animal "Cat", "Meow" and call it cat
make Dog "Rex", "Grr", 5, pet and call it rex
make Empty "Nil" and call it e
tell pet to speak
tell cat to speak
tell pet to twice and call it n
say n
say pet
say cat
say rex
say e
say "it is " + rex
say pet is pet
say pet is cat
say pet is not cat
say pet is a Dog
say pet is an Animal
say cat is a Dog
say 4 is a Dog
say rex's friend's name
change rex's friend's name to "Bruno"
say pet's name
tell pet to rename "Max" and call it same
say same's name
say same is pet
if pet's tricks is more than 1
    say "clever"
'''

TRYING = '''remember n as 1
try
    change n to 2
    say 10 / 0
    say "no"
if it fails and call it why
    say why
    say n
try
    fail with "boom " + n
if it fails
    say "caught"
how to risky x
    if x is more than 2
        fail with "too big: " + x
    give back x
how to down x
    down x and call it r
    give back r
repeat 3 times
    count i from 1 to 5
        try
            risky i and call it r
            if i is 2
                skip
            say r
        if it fails and call it m
            say m
            stop
how to early
    try
        give back "early"
    if it fails
        say "x"
count i from 1 to 5000
    early and call it z
say z
try
    try
        fail with "inner"
    if it fails and call it a
        fail with a + " then outer"
if it fails and call it b
    say b
how to forever
    forever
repeat 3 times
    try
        forever
    if it fails and call it m
        say m
try
    say "a" - 1
if it fails and call it m
    say m
fail with "last one"
'''


LISTS = r'''use list
remember x as list of 3, 1, 2
say x
say length of x
say item number 2 of x
add 9 to x
sort x
say x
remove 1 from x
say x
remember y as x
add 100 to y
say x
say y
say empty list
say empty table
say x has 9
say x has 500
say "hello" has "ell"
for each n in x
    if n is 3
        skip
    say n
    add n to x
say x
say x + list of "a"
say x is list of 2, 3, 9, 2, 9
say x is not y
say list of list of 1, 2, empty list, yes, 2.5
if empty list
    say "no"
otherwise
    say "empty is no"
say x is a list
say x is a table
say x is a number
say "total: " + x
say length of "héllo"
for each c in "a€b"
    say c
'''

TABLES = r'''use list
remember p as empty table
put 3 for "apple" in p
put 5 for "pear" in p
put 4 for "apple" in p
put "one" for 1 in p
say p
say value for "apple" in p
say keys of p
say length of p
say p has "pear"
say p has 1.0
for each k in p
    say k + " = " + value for k in p
remember q as p
put 9 for "fig" in q
say p
remove "apple" from p
say q
say p is q
say p is empty table
put list of 1 for "l" in p
add 2 to value for "l" in p
say p
say p is a table
'''

SHARED = r'''use list
how to grow basket
    add "egg" to basket
    give back basket
remember a as list of "milk"
grow a and call it b
add "x" to b
say a
say b
kind Bag
    has items as empty list
    how to take thing
        add thing to my items
    how to tidy
        sort my items
        for each item in my items
            say item
make Bag and call it one
make Bag and call it two
tell one to take "b"
tell one to take "a"
tell one to tidy
say one
say two
say one's items
remember z as one's items
add "c" to z
say one's items
change one's items to z
add "d" to z
say one's items
sort one's items
'''

MANY = r'''use list
remember x as empty list
count i from 1 to 20000
    add i to x
say length of x
remember t as empty table
count i from 1 to 2000
    put i times 2 for i in t
say value for 1500 in t
count i from 1 to 100000
    add i to x
    remove i from x
say length of x
'''

LIST_MISTAKES = r'''use list
remember x as list of 1, 2
remember t as empty table
try
    say item number 3 of x
if it fails and call it why
    say why
try
    say item number 1.5 of x
if it fails and call it why
    say why
try
    say item number 1 of "abc"
if it fails and call it why
    say why
try
    say value for "a" in t
if it fails and call it why
    say why
try
    say value for yes in t
if it fails and call it why
    say why
try
    say keys of x
if it fails and call it why
    say why
try
    remove 7 from x
if it fails and call it why
    say why
try
    remove "z" from t
if it fails and call it why
    say why
try
    add 1 to t
if it fails and call it why
    say why
try
    put 1 for "a" in x
if it fails and call it why
    say why
try
    add "a" to x
    sort x
if it fails and call it why
    say why
try
    say x minus 1
if it fails and call it why
    say why
try
    say x + 1
if it fails and call it why
    say why
try
    for each n in 5
        say n
if it fails and call it why
    say why
say x
say item number 9 of x
'''

@unittest.skipUnless(CAN_BUILD, "needs 64-bit Windows and llvmlite")
class CompilerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a.plain")

    def build(self, source):
        with open(self.path, "w", encoding="utf-8") as file:
            file.write(source)
        return plain_compiler.build(self.path)

    def assert_same(self, source, typed=""):
        """The .exe and the interpreter must say the same and end the same way."""
        done = subprocess.run([self.build(source)], capture_output=True,
                              input=typed.encode("utf-8"), timeout=30)
        ran = subprocess.run([sys.executable, plain.__file__, self.path], capture_output=True,
                             input=typed.encode("utf-8"), timeout=60,
                             env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(done.stdout.decode("utf-8").splitlines(),
                         ran.stdout.decode("utf-8").splitlines(), source)
        self.assertEqual(done.returncode, ran.returncode, source)

    def test_the_exe_says_the_same_as_the_interpreter(self):
        self.assert_same(PROGRAM)

    def test_loops_and_choose(self):
        self.assert_same(LOOPS)

    def test_newer_conditions(self):
        self.assert_same(CONDITIONS)

    def test_loops_inside_actions(self):
        self.assert_same(INSIDE)

    def test_counting_what_was_typed(self):
        source = 'ask "To?" and call it n\ncount i from 1 to n\n    say i\n'
        for typed in ("3\n", "-1\n", "2.0\n", "two\n"):
            self.assert_same(source, typed)
        # Too big for a built program: it says so at once instead of counting.
        done = subprocess.run([self.build(source)], capture_output=True,
                              input=b"9999999999999999999\n", timeout=30)
        self.assertIn(b"too big", done.stdout)

    def test_ask_and_how_to(self):
        self.assert_same(TYPED, "  Asha \n5\n007\n")  # ends with a question nobody answers

    def test_mistakes_found_while_running(self):
        for source in ('how to again n\n    again n + 1\nagain 1\n',
                       'how to quiet\n    say 1\nquiet and call it x\n',
                       'say 1\nsay Hello\n',
                       'say 1\nsay "a" * 2\n',
                       'how to f\n    change z to 1\nf\n',
                       'count i from 1 to 3 by 0\n    say i\n',
                       'count i from "a" to 3\n    say i\n',
                       'say 5 remainder 0\n',
                       'say "a" remainder 2\n',
                       'say "a" is between 1 and 3\n',
                       'say 5 is between 1 and "z"\n',
                       'while x is 1\n    say 1\n'):
            self.assert_same(source)

    def test_kinds_and_things(self):
        self.assert_same(OBJECTS)

    def test_try_and_fail(self):
        self.assert_same(TRYING)

    def test_mistakes_with_things(self):
        made = DOG + 'make Dog "T" and call it p\n'
        for line in ('say p\'s age', 'change p\'s age to 3', 'tell p to fly',
                     'tell p to speak 1, 2', 'tell p to speak and call it r', 'say p - 1'):
            self.assert_same(made + line + "\n")
        for source in ('say me\n', 'say 4\'s age\n', 'tell 4 to speak\n'):
            self.assert_same(source)

    def test_lists(self):
        self.assert_same(LISTS)

    def test_tables(self):
        self.assert_same(TABLES)

    def test_shared_lists(self):
        self.assert_same(SHARED)

    def test_long_lists(self):
        self.assert_same(MANY)

    def test_mistakes_with_lists(self):
        self.assert_same(LIST_MISTAKES)

    def test_says_what_it_cannot_build(self):
        with self.assertRaises(PlainError) as caught:
            self.build('use math\n')
        self.assertIn("packages", caught.exception.message)
        self.assertFalse(os.path.exists(self.path[:-6] + ".exe"))


if __name__ == "__main__":
    unittest.main()
