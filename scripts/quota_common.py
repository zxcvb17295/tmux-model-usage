import math


def is_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))
