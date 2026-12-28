"""Loops, choosing, errors, tables and kinds."""
import unittest

from test_plain import output, plain
from plain_packages.base import PlainError

DOGS = '''use list
use text
kind Animal
    has name
    has legs as 4
    how to speak
        say my name + " makes a sound"
    how to introduce
        say "I am " + my name
        tell me to speak

kind Dog is an Animal
    has tricks as empty list
    how to speak
        say my name + " says woof"
    how to learn trick
        add trick to my tricks
    how to introduce
        tell parent to introduce
        say "I have " + length of my tricks + " tricks"
'''


class Loops(unittest.TestCase):
    def test_while_stop_skip(self):
        source = '''remember n as 0
while n is less than 10
    change n to n + 1
    if n is 2
        skip
    if n is 4
        stop
    say n'''
        self.assertEqual(output(source), ["1", "3"])

    def test_count(self):
        self.assertEqual(output("count i from 1 to 3\n    say i"), ["1", "2", "3"])
        self.assertEqual(output("count i from 10 to 4 by 3\n    say i"), ["10", "7", "4"])

    def test_for_each_text_and_table(self):
        source = '''use list
for each letter in "ab"
    say letter
remember ages as empty table
put 12 for "Ria" in ages
for each name in ages
    say name + " " + value for name in ages'''
        self.assertEqual(output(source), ["a", "b", "Ria 12"])

    def test_stop_in_repeat_and_for_each(self):
        source = '''use list
repeat 5 times
    say "once"
    stop
for each x in list of 1, 2, 3
    if x is 2
        stop
    say x'''
        self.assertEqual(output(source), ["once", "1"])


class Deciding(unittest.TestCase):
    def test_choose(self):
        source = '''count day from 1 to 4
    choose day
        when 1
            say "Monday"
        when 2, 3
            say "middle"
        otherwise
            say "other"'''
        self.assertEqual(output(source), ["Monday", "middle", "middle", "other"])

    def test_between_remainder_kinds_of_value(self):
        source = '''say 15 is between 13 and 19
say 5 is not between 13 and 19
say 17 remainder 5
say 1 is a number
say "1" is a number
say "x" is not a list'''
        self.assertEqual(output(source), ["yes", "yes", "2", "yes", "no", "yes"])

    def test_tables(self):
        source = '''use list
remember p as empty table
put 40 for "apple" in p
put 10 for "banana" in p
say p
say p has "apple"
say keys of p
say length of p
remove "apple" from p
say p'''
        self.assertEqual(output(source),
                         ["apple: 40, banana: 10", "yes", "apple, banana", "2", "banana: 10"])


class Errors(unittest.TestCase):
    def test_try_and_fail(self):
        source = '''how to take amount
    if amount is more than 10
        fail with "too much"
    give back amount
try
    take 50 and call it got
    say got
if it fails and call it problem
    say problem
try
    say 1 / 0
if it fails
    say "no"
say "end"'''
        self.assertEqual(output(source), ["too much", "no", "end"])

    def test_loop_words_pass_through_try(self):
        source = '''repeat 3 times
    try
        stop
    if it fails
        say "wrong"
say "out"'''
        self.assertEqual(output(source), ["out"])


class Kinds(unittest.TestCase):
    def test_make_tell_inherit(self):
        source = DOGS + '''make Dog "Tommy" and call it pet
tell pet to learn "sit"
tell pet to introduce
change pet's name to "Bruno"
say pet's name
say pet's legs
say pet is a Dog
say pet is an Animal
say pet'''
        self.assertEqual(output(source), [
            "I am Tommy", "Tommy says woof", "I have 1 tricks", "Bruno", "4", "yes", "yes",
            "a Dog (name: Bruno, legs: 4, tricks: sit)"])

    def test_each_thing_has_its_own_parts(self):
        source = DOGS + '''make Dog "A" and call it a1
make Dog "B" and call it b1
tell a1 to learn "sit"
say length of a1's tricks
say length of b1's tricks'''
        self.assertEqual(output(source), ["1", "0"])

    def test_give_back_and_things_inside_things(self):
        source = '''kind Account
    has owner
    has money as 0
    how to put_in amount
        change my money to my money + amount
    how to balance
        give back my money
kind Person
    has name, account
make Account "Asha" and call it box
make Person "Asha", box and call it asha
tell asha's account to put_in 50
tell asha's account to balance and call it total
say total
change asha's account's money to 7
say box's money
say asha'''
        self.assertEqual(output(source),
                         ["50", "7", "a Person (name: Asha, account: an Account)"])

    def test_mistakes(self):
        for source, words in [
            ('kind Dog\n    has name\nmake Dog and call it d', "needs 1 value"),
            ('make Cat and call it c', "no kind called"),
            ('kind Dog\n    has name\nmake Dog "a" and call it d\ntell d to fly', "does not know"),
            ('kind Dog\n    has name\nmake Dog "a" and call it d\nsay d\'s age', "has no 'age'"),
            ('kind A is a B\nkind B is a A', "its own parent"),
            ('say my name', "only work inside"),
            ('stop', "inside a loop"),
            ('try\n    say 1', "if it fails"),
            ('choose 1\nsay 1', "when"),
            ('fail with "Stop here"', "Stop here"),
        ]:
            with self.subTest(source=source):
                with self.assertRaises(PlainError) as caught:
                    output(source)
                self.assertIn(words, caught.exception.message)


if __name__ == "__main__":
    unittest.main()
