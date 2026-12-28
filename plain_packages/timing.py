"""use time"""
import datetime
import re
import time

from .base import PlainError, is_number


def wait(program, number, indent, rest):
    match = re.fullmatch(r"(.+?)\s+seconds?", rest)
    if not match:
        raise PlainError("Write it like this: wait 2 seconds", number)
    amount = program.parser(match[1], number).whole()

    def run(running, variables):
        seconds = amount(variables)
        if not is_number(seconds) or seconds < 0:
            raise PlainError("I can only wait a number of seconds, like 2.", number)
        time.sleep(seconds)

    return ("do", run)


def current_time(parser):
    return lambda variables: datetime.datetime.now().strftime("%H:%M")


def today():
    now = datetime.date.today()
    return f"{now.day} {now:%B} {now.year}"


SENTENCES = {"wait": wait}
PREFIX = {("current", "time"): current_time}
