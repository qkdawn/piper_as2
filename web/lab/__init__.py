"""Local simulation and Quest input validation."""


def number(x, low, high):
    if type(x) not in (int, float) or not low <= x <= high:
        raise ValueError("参数超出范围")
    return x
