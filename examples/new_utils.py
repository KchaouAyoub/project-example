import time

from fastapi import utils

from examples import string_utils


def new_function():
    return "new"
@utils.timer
def another_function():
    time.sleep(0.2)
    time.sleep(0.2)
    return "another"